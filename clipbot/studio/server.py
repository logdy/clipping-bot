"""Server Web Local pentru AuraClipping Studio (fara dependente externe fragile, 100% offline).

Ruleaza pe 0.0.0.0:8765 (accesibil pe PC la http://localhost:8765 si de pe telefon pe Wi-Fi la
http://192.168.x.x:8765), cu suport complet Range (HTTP 206) pentru derulare instantanee a
videourilor pe PC, iPhone si Android."""
import io
import json
import mimetypes
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import uuid
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .. import hardware, liber, store
from ..comun import ASSETS, RADACINA, config
from ..editor import analiza_wow, proces
from ..fetcher import download, scan as scanare
from ..scout.pagina import din_fisier
from ..scout.parser import parseaza

FOLDER_STUDIO = Path(__file__).resolve().parent
FISIER_PROFILE = RADACINA / "data" / "profiles.json"
FOLDER_UPLOADS = RADACINA / "data" / "uploads"

_JOBS_LOCK = threading.Lock()
_JOBS = {}


class _CaptorJurnal(io.TextIOBase):
    """Capteaza print()-urile threadului de lucru in logul jobului activ, afisandu-le si in consola."""
    def __init__(self, original):
        self._orig = original
        self._local = threading.local()

    def leaga_job(self, job_id: str):
        self._local.job_id = job_id

    def dezleaga_job(self):
        self._local.job_id = None

    def write(self, s: str) -> int:
        if self._orig:
            try:
                self._orig.write(s)
            except Exception:  # noqa: BLE001
                pass
        jid = getattr(self._local, "job_id", None)
        if jid and s:
            with _JOBS_LOCK:
                job = _JOBS.get(jid)
                if job is not None:
                    linii = [x.strip() for x in s.splitlines() if x.strip()]
                    if linii:
                        job["log"].extend(linii)
                        job["log"] = job["log"][-120:]
                        job["mesaj"] = linii[-1]
        return len(s)

    def flush(self):
        if self._orig:
            try:
                self._orig.flush()
            except Exception:  # noqa: BLE001
                pass


_CAPTOR = None


def instaleaza_captor():
    global _CAPTOR
    if _CAPTOR is None and not isinstance(sys.stdout, _CaptorJurnal):
        _CAPTOR = _CaptorJurnal(sys.stdout)
        sys.stdout = _CAPTOR


def ip_retea_locala() -> str:
    """Gaseste IP-ul real din reteaua Wi-Fi/LAN (192.168.x.x / 10.x.x.x) fara trafic pe internet."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith(("127.", "169.254.")):
                return ip
    except OSError:
        pass
    return "127.0.0.1"


def citeste_profile() -> list:
    if not FISIER_PROFILE.exists():
        implicit = [
            {
                "id": "default-ro",
                "nume": "Implicit (Română - Dinamic)",
                "glosar": [],
                "hashtaguri": [],
                "incadrare": "auto",
                "stil_subtitrari": {
                    "font": "Montserrat Black",
                    "marime": 82,
                    "y": 1380,
                    "majuscule": True,
                    "culoare_activa": "FFD700",
                },
            }
        ]
        FISIER_PROFILE.parent.mkdir(parents=True, exist_ok=True)
        FISIER_PROFILE.write_text(json.dumps(implicit, indent=2, ensure_ascii=False), encoding="utf-8")
        return implicit
    try:
        return json.loads(FISIER_PROFILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []


def salveaza_profile(lista: list) -> None:
    FISIER_PROFILE.parent.mkdir(parents=True, exist_ok=True)
    FISIER_PROFILE.write_text(json.dumps(lista, indent=2, ensure_ascii=False), encoding="utf-8")


def fonturi_disponibile() -> list:
    gasite = ["Montserrat Black", "Arial", "Impact", "Verdana", "Segoe UI"]
    fld = ASSETS / "fonts"
    if fld.is_dir():
        for f in sorted(fld.glob("*.[ot]tf")):
            nume = f.stem.replace("-", " ").replace("_", " ")
            if nume not in gasite:
                gasite.insert(0, nume)
    return gasite


def porneste_job(titlu: str, functie) -> str:
    instaleaza_captor()
    jid = uuid.uuid4().hex[:10]
    with _JOBS_LOCK:
        _JOBS[jid] = {
            "id": jid,
            "titlu": titlu,
            "status": "activ",
            "procent": 3,
            "mesaj": "Pornesc procesarea...",
            "log": [],
            "rezultat": None,
            "eroare": None,
            "creat": time.time(),
        }

    def actualizeaza_progres(pct: int, msg: str):
        with _JOBS_LOCK:
            if jid in _JOBS:
                _JOBS[jid]["procent"] = max(_JOBS[jid]["procent"], int(pct))
                _JOBS[jid]["mesaj"] = msg

    def worker():
        if _CAPTOR:
            _CAPTOR.leaga_job(jid)
        try:
            rez = functie(actualizeaza_progres)
            with _JOBS_LOCK:
                _JOBS[jid]["status"] = "gata"
                _JOBS[jid]["procent"] = 100
                _JOBS[jid]["rezultat"] = rez
                _JOBS[jid]["mesaj"] = "Finalizat cu succes!"
        except Exception as e:  # noqa: BLE001
            tb = traceback.format_exc()
            print(f"EROARE JOB: {e}\n{tb}", flush=True)
            with _JOBS_LOCK:
                _JOBS[jid]["status"] = "eroare"
                _JOBS[jid]["eroare"] = str(e)
                _JOBS[jid]["mesaj"] = f"Eroare: {e}"
        finally:
            if _CAPTOR:
                _CAPTOR.dezleaga_job()
            hardware.elibereaza_memorie()

    threading.Thread(target=worker, daemon=True).start()
    return jid


def lista_proiecte_cu_clipuri() -> list:
    rezultat = []
    if not store.MISIUNI.is_dir():
        return rezultat
    for cale_m in sorted(store.MISIUNI.glob("*/mission.json"),
                         key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            m = json.loads(cale_m.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        folder = cale_m.parent
        jurnal = folder / "output" / "clipuri.json"
        recs = {}
        if jurnal.exists():
            try:
                recs = json.loads(jurnal.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                recs = {}
        clipuri = []
        for k, r in sorted(recs.items(), key=lambda x: int(x[0])):
            n = int(k)
            mp4 = folder / "output" / f"clip_{n:02}.mp4"
            if not mp4.exists():
                continue
            clipuri.append({
                "numar": n,
                "nume_fisier": mp4.name,
                "url_video": f"/media/{m['id']}/clip_{n:02}.mp4?v={int(mp4.stat().st_mtime)}",
                "url_download": f"/media/{m['id']}/clip_{n:02}.mp4?download=1",
                "marime_mb": round(mp4.stat().st_size / (1024 * 1024), 2),
                **r,
            })
        clipuri.sort(key=lambda c: -(c.get("scor_wow") or (c.get("scor", 0) * 5)))
        rezultat.append({
            "id": m["id"],
            "titlu": m.get("titlu") or m["id"],
            "platforma": m.get("platforma", "liber"),
            "canal": m.get("canal", ""),
            "sursa": m.get("sursa", ""),
            "limba": m.get("limba_detectata") or m.get("limba", "auto"),
            "tema": m.get("tema", "auto"),
            "eur_la_1000": m.get("eur_la_1000"),
            "buget_ramas": m.get("buget_ramas"),
            "durata_min": m.get("durata_min"),
            "durata_max": m.get("durata_max"),
            "hashtaguri": m.get("hashtaguri") or [],
            "materiale": m.get("materiale") or [],
            "modificat": int(cale_m.stat().st_mtime),
            "numar_clipuri": len(clipuri),
            "clipuri": clipuri,
        })
    return rezultat


def alege_fisier_windows() -> str:
    """Deschide fereastra nativa Windows 'Open File' ca sa ia calea directa (Zero-Copy!)."""
    if os.name != "nt":
        return ""
    script = (
        "import tkinter as tk\n"
        "from tkinter import filedialog\n"
        "root = tk.Tk()\n"
        "root.withdraw()\n"
        "root.attributes('-topmost', True)\n"
        "cale = filedialog.askopenfilename(\n"
        "    title='Alege videoul local (fara limita de marime)',\n"
        "    filetypes=[('Fisiere Video', '*.mp4 *.mkv *.mov *.webm *.avi *.ts *.m4v'), ('Toate fisierele', '*.*')]\n"
        ")\n"
        "print(cale, end='')\n"
    )
    p = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return p.stdout.strip()


class StudioHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass  # Pastram consola curata doar pentru logurile video/AI

    def _json(self, date, status: int = 200):
        corp = json.dumps(date, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corp)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corp)

    def _citeste_body_json(self) -> dict:
        lungime = int(self.headers.get("Content-Length") or 0)
        if lungime <= 0:
            return {}
        raw = self.rfile.read(lungime)
        return json.loads(raw.decode("utf-8"))

    def _serveste_fisier(self, cale: Path, descarcare: bool = False):
        if not cale.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Fisier inexistent")
            return
        marime = cale.stat().st_size
        ctype = mimetypes.guess_type(str(cale))[0] or "application/octet-stream"
        antet_range = self.headers.get("Range")

        if antet_range and not descarcare:
            m = re.match(r"bytes=(\d*)-(\d*)", antet_range)
            if m:
                start = int(m.group(1)) if m.group(1) else 0
                end = int(m.group(2)) if m.group(2) else marime - 1
                end = min(end, marime - 1)
                if start >= marime or start > end:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{marime}")
                    self.end_headers()
                    return
                lung = end - start + 1
                self.send_response(HTTPStatus.PARTIAL_CONTENT)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{marime}")
                self.send_header("Content-Length", str(lung))
                self.end_headers()
                with open(cale, "rb") as f:
                    f.seek(start)
                    ramas = lung
                    while ramas > 0:
                        bloc = f.read(min(65536, ramas))
                        if not bloc:
                            break
                        try:
                            self.wfile.write(bloc)
                        except (BrokenPipeError, ConnectionResetError):
                            break
                        ramas -= len(bloc)
                return

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(marime))
        if descarcare:
            nume_sigur = cale.name.replace('"', "")
            self.send_header("Content-Disposition", f'attachment; filename="{nume_sigur}"')
        self.end_headers()
        with open(cale, "rb") as f:
            while True:
                bloc = f.read(65536)
                if not bloc:
                    break
                try:
                    self.wfile.write(bloc)
                except (BrokenPipeError, ConnectionResetError):
                    break

    def do_GET(self):
        parsat = urllib.parse.urlparse(self.path)
        cale_url = parsat.path
        query = urllib.parse.parse_qs(parsat.query)

        if cale_url in ("/", "/index.html"):
            self._serveste_fisier(FOLDER_STUDIO / "index.html")
            return

        if cale_url == "/api/system":
            hw = hardware.rezumat()
            ol_activ, ol_model = analiza_wow.ollama_activ()
            port = self.server.server_address[1]
            ip = ip_retea_locala()
            self._json({
                **hw,
                "ollama_pornit": ol_activ,
                "ollama_model": ol_model,
                "ollama_instalabil": bool(shutil.which("ollama") or shutil.which("winget")),
                "lan_url": f"http://{ip}:{port}",
                "local_url": f"http://localhost:{port}",
                "fonturi": fonturi_disponibile(),
                "config_implicit": config(),
            })
            return

        if cale_url == "/api/jobs":
            with _JOBS_LOCK:
                lista = sorted(_JOBS.values(), key=lambda x: -x["creat"])[:20]
            self._json({"jobs": lista})
            return

        if cale_url == "/api/projects":
            self._json({"projects": lista_proiecte_cu_clipuri()})
            return

        if cale_url == "/api/profiles":
            self._json({"profiles": citeste_profile()})
            return

        m_cuv = re.fullmatch(r"/api/missions/([^/]+)/clips/(\d+)/words", cale_url)
        if m_cuv:
            mid = urllib.parse.unquote(m_cuv.group(1))
            n = int(m_cuv.group(2))
            cale_w = store.MISIUNI / mid / "output" / f"clip_{n:02}.words.json"
            if not cale_w.exists():
                self._json({"eroare": "Subtitrarea nu există."}, 404)
                return
            cuv = json.loads(cale_w.read_text(encoding="utf-8-sig"))
            cale_j = store.MISIUNI / mid / "output" / "clipuri.json"
            rec = {}
            if cale_j.exists():
                rec = json.loads(cale_j.read_text(encoding="utf-8")).get(str(n), {})
            self._json({"cuvinte": cuv, "clip": rec})
            return

        m_media = re.fullmatch(r"/media/([^/]+)/(clip_\d+\.mp4)", cale_url)
        if m_media:
            mid = urllib.parse.unquote(m_media.group(1))
            nume_mp4 = m_media.group(2)
            cale_mp4 = (store.MISIUNI / mid / "output" / nume_mp4).resolve()
            if not str(cale_mp4).startswith(str(store.MISIUNI.resolve())):
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            self._serveste_fisier(cale_mp4, descarcare=(query.get("download") == ["1"]))
            return

        if cale_url == "/api/youtube-search":
            q = (query.get("q") or [""])[0].strip()
            if not q:
                self._json({"rezultate": []})
                return
            try:
                self._json({"rezultate": scanare.cauta(q, 6)})
            except Exception as e:  # noqa: BLE001
                self._json({"eroare": str(e)}, 400)
            return

        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self):
        parsat = urllib.parse.urlparse(self.path)
        cale_url = parsat.path

        if cale_url == "/api/pick-file":
            cale = alege_fisier_windows()
            self._json({"cale": cale})
            return

        if cale_url == "/api/upload":
            FOLDER_UPLOADS.mkdir(parents=True, exist_ok=True)
            q_up = urllib.parse.parse_qs(parsat.query)
            nume_brut = (q_up.get("name") or [self.headers.get("X-Filename") or "video.mp4"])[0]
            lungime = int(self.headers.get("Content-Length") or 0)
            if lungime <= 0:
                self._json({"eroare": "Fișier gol sau lipsă."}, 400)
                return
            nume_curat = re.sub(r"[^\w.\- ]+", "_", Path(nume_brut).name) or "fisier.bin"
            dest = FOLDER_UPLOADS / f"{int(time.time())}_{nume_curat}"
            ramas = lungime
            with open(dest, "wb") as out_f:
                while ramas > 0:
                    bloc = self.rfile.read(min(1024 * 1024, ramas))
                    if not bloc:
                        break
                    out_f.write(bloc)
                    ramas -= len(bloc)
            if dest.suffix.lower() in {".html", ".htm", ".txt"}:
                inbox = RADACINA / "data" / "inbox"
                inbox.mkdir(parents=True, exist_ok=True)
                tinta_in = inbox / nume_curat
                shutil.move(str(dest), str(tinta_in))
                self._json({"cale": str(tinta_in), "inbox": True})
                return
            self._json({"cale": str(dest), "inbox": False})
            return

        try:
            date = self._citeste_body_json()
        except Exception as e:  # noqa: BLE001
            self._json({"eroare": f"JSON invalid: {e}"}, 400)
            return

        if cale_url == "/api/create":
            sursa = (date.get("sursa") or "").strip()
            if not sursa:
                self._json({"eroare": "Introdu un link sau alege un fișier video."}, 400)
                return
            numar = int(date.get("numar") or 3)
            durata = (date.get("durata") or "").strip() or None
            limba = date.get("limba") or "auto"
            tema = date.get("tema") or "auto"
            incadrare_mod = date.get("incadrare") or "auto"
            fara_filtre = bool(date.get("fara_filtre", True))
            cenzura = bool(date.get("cenzura", True))
            hashtaguri = [x.strip() for x in (date.get("hashtaguri") or []) if str(x).strip()]
            glosar = [x.strip() for x in (date.get("glosar") or []) if str(x).strip()]
            stil_sub = date.get("stil_subtitrari") or None

            def actiune(cb):
                cb(4, "Pregătesc sursa video...")
                mid, link = liber.pregateste(
                    sursa, limba=limba, tema=tema, durata=durata,
                    hashtaguri=hashtaguri, incadrare=incadrare_mod,
                    fara_filtre=fara_filtre, glosar=glosar,
                    stil_subtitrari=stil_sub, cenzura=cenzura,
                )
                proces.fa_clipuri(mid, numar=numar, link=link, progres_cb=cb)
                return {"mission_id": mid}

            jid = porneste_job(f"Clipuri din: {Path(sursa).name if Path(sursa).exists() else sursa[:48]}", actiune)
            self._json({"job_id": jid})
            return

        if cale_url == "/api/farmos/import":
            inbox = RADACINA / "data" / "inbox"
            inbox.mkdir(parents=True, exist_ok=True)
            importate = []
            erori = []
            for f in sorted(inbox.glob("*")):
                if f.suffix.lower() not in {".html", ".htm", ".txt"}:
                    continue
                try:
                    linii, linkuri = din_fisier(f)
                    m = parseaza(linii, linkuri, "farmos", str(f))
                    store.salveaza(m)
                    importate.append(m.titlu)
                except Exception as e:  # noqa: BLE001
                    erori.append(f"{f.name}: {e}")
            self._json({"importate": importate, "erori": erori})
            return

        if cale_url == "/api/farmos/run":
            mid = (date.get("mission_id") or "").strip()
            link = (date.get("link") or "").strip() or None
            numar = int(date.get("numar") or 3)
            if not mid:
                self._json({"eroare": "Alege o misiune Farmos."}, 400)
                return

            def actiune_farmos(cb):
                if link and Path(link).is_file():
                    download.copiaza(mid, Path(link))
                    proces.fa_clipuri(mid, numar=numar, link=None, progres_cb=cb)
                else:
                    proces.fa_clipuri(mid, numar=numar, link=link, progres_cb=cb)
                return {"mission_id": mid}

            jid = porneste_job(f"Misiune Farmos: {mid}", actiune_farmos)
            self._json({"job_id": jid})
            return

        m_edit = re.fullmatch(r"/api/missions/([^/]+)/clips/(\d+)/rerender", cale_url)
        if m_edit:
            mid = urllib.parse.unquote(m_edit.group(1))
            n = int(m_edit.group(2))
            cuv_noi = date.get("cuvinte")
            ds = float(date.get("delta_start") or 0.0)
            de = float(date.get("delta_end") or 0.0)
            stil = date.get("stil_subtitrari")
            mod_inc = date.get("mod_incadrare") or None

            def actiune_refa(cb):
                cb(20, f"Re-randez rapid clip_{n:02}.mp4 (Single-Pass)...")
                rec_nou = proces.editeaza_si_refa(
                    mid, n, cuvinte_noi=cuv_noi,
                    delta_start=ds, delta_end=de,
                    stil_subtitrari=stil, mod_incadrare=mod_inc,
                )
                cb(100, "Clip actualizat!")
                return {"mission_id": mid, "numar": n, "clip": rec_nou}

            jid = porneste_job(f"Re-randare clip_{n:02} ({mid})", actiune_refa)
            self._json({"job_id": jid})
            return

        if cale_url == "/api/profiles":
            lista = citeste_profile()
            profil_nou = {
                "id": date.get("id") or f"profil-{uuid.uuid4().hex[:6]}",
                "nume": (date.get("nume") or "Profil Nou").strip(),
                "glosar": [x.strip() for x in (date.get("glosar") or []) if str(x).strip()],
                "hashtaguri": [x.strip() for x in (date.get("hashtaguri") or []) if str(x).strip()],
                "incadrare": date.get("incadrare") or "auto",
                "stil_subtitrari": date.get("stil_subtitrari") or {},
            }
            gasit = False
            for idx, p in enumerate(lista):
                if p["id"] == profil_nou["id"]:
                    lista[idx] = profil_nou
                    gasit = True
                    break
            if not gasit:
                lista.append(profil_nou)
            salveaza_profile(lista)
            self._json({"profiles": lista, "salvat": profil_nou})
            return

        if cale_url == "/api/ai/setup":
            model_dor = date.get("model") or hardware.model_llm_recomandat()

            def actiune_ai(cb):
                if not shutil.which("ollama"):
                    cb(10, "Instalez Ollama local prin winget (fără cont, 100% offline)...")
                    p = subprocess.run(
                        ["winget", "install", "--id", "Ollama.Ollama", "-e",
                         "--accept-source-agreements", "--accept-package-agreements"],
                        capture_output=True, text=True, encoding="utf-8", errors="replace"
                    )
                    cale_implicita = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama"
                    if cale_implicita.is_dir():
                        os.environ["PATH"] = str(cale_implicita) + ";" + os.environ.get("PATH", "")
                    if not shutil.which("ollama") and p.returncode != 0:
                        raise RuntimeError("Nu am putut instala automat Ollama. Îl poți lua de pe ollama.com.")
                cb(35, f"Descarc modelul local {model_dor} (o singură dată)...")
                subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                time.sleep(1.5)
                p2 = subprocess.run(["ollama", "pull", model_dor], capture_output=True,
                                    text=True, encoding="utf-8", errors="replace")
                if p2.returncode != 0:
                    raise RuntimeError(p2.stderr[-500:] or "Eroare la ollama pull")
                return {"model": model_dor}

            jid = porneste_job(f"Activare AI Local ({model_dor})", actiune_ai)
            self._json({"job_id": jid})
            return

        self.send_error(HTTPStatus.NOT_FOUND)

    def do_DELETE(self):
        parsat = urllib.parse.urlparse(self.path)
        m_profil = re.fullmatch(r"/api/profiles/([^/]+)", parsat.path)
        if m_profil:
            pid = urllib.parse.unquote(m_profil.group(1))
            lista = [p for p in citeste_profile() if p["id"] != pid]
            salveaza_profile(lista)
            self._json({"profiles": lista})
            return

        m_clip = re.fullmatch(r"/api/missions/([^/]+)/clips/(\d+)", parsat.path)
        if m_clip:
            mid = urllib.parse.unquote(m_clip.group(1))
            n = int(m_clip.group(2))
            out = store.MISIUNI / mid / "output"
            for ext in (".mp4", ".words.json", ".srt", ".txt"):
                f = out / f"clip_{n:02}{ext}"
                if f.exists():
                    f.unlink()
            jurnal = out / "clipuri.json"
            if jurnal.exists():
                recs = json.loads(jurnal.read_text(encoding="utf-8"))
                recs.pop(str(n), None)
                jurnal.write_text(json.dumps(recs, indent=2, ensure_ascii=False), encoding="utf-8")
            self._json({"ok": True})
            return

        self.send_error(HTTPStatus.NOT_FOUND)


def porneste_server(port: int = 8765, deschide_browser: bool = True) -> None:
    instaleaza_captor()
    srv = None
    for p in range(port, port + 15):
        try:
            srv = ThreadingHTTPServer(("0.0.0.0", p), StudioHandler)
            port = p
            break
        except OSError:
            continue
    if srv is None:
        raise RuntimeError("Nu pot deschide niciun port local între 8765 și 8780.")

    ip = ip_retea_locala()
    url_local = f"http://localhost:{port}"
    url_lan = f"http://{ip}:{port}"
    hw = hardware.rezumat()

    print("=" * 62, flush=True)
    print("  AuraClipping Studio (100% Local - Fără API-uri / Fără Limite)", flush=True)
    print("=" * 62, flush=True)
    print(f"  -> Pe acest PC/Laptop:  {url_local}", flush=True)
    print(f"  -> Pe Telefon (Wi-Fi):  {url_lan}", flush=True)
    print(f"  -> Placă video:         {hw['gpu']} ({hw['vram_mb']} MB VRAM)", flush=True)
    print(f"  -> Whisper / Randare:   {hw['whisper_mod']}  |  {hw['video_encoder']}", flush=True)
    print("=" * 62, flush=True)
    print("  Lasă această fereastră deschisă cât timp folosești site-ul.", flush=True)

    if deschide_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url_local)).start()

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nOpresc serverul AuraClipping Studio...", flush=True)
        srv.server_close()


if __name__ == "__main__":
    porneste_server()
