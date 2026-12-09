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

from .. import hardware, liber, store, verdicte
from ..comun import ASSETS, RADACINA, config
from ..copywriter import sablon
from ..editor import analiza_wow, gemini, proces
from ..editor.lexicon import FILTRE_LIBER, TOATE_FILTRELE
from ..fetcher import download, scan as scanare
from ..models import Material, Misiune
from ..scout.pagina import din_fisier
from ..scout.parser import parseaza

FOLDER_STUDIO = Path(__file__).resolve().parent
FISIER_PROFILE = store.DATA / "profiles.json"
FOLDER_UPLOADS = store.DATA / "uploads"

_JOBS_LOCK = threading.Lock()
_JOBS = {}
# O singura lucrare grea odata: Whisper si AI-ul local nu incap de doua ori in 6 GB VRAM, iar doua
# lucrari pe aceeasi misiune ar scrie deodata in clipuri.json. Celelalte asteapta la coada.
_LUCRU_GREU = threading.Lock()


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
                        job["log"] = job["log"][-150:]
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
                "project_id": "",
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
        if not _LUCRU_GREU.acquire(blocking=False):
            with _JOBS_LOCK:
                _JOBS[jid]["mesaj"] = "În așteptare: termin întâi lucrarea pornită înainte..."
            _LUCRU_GREU.acquire()
            actualizeaza_progres(3, "Pornesc procesarea...")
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
            _LUCRU_GREU.release()

    threading.Thread(target=worker, daemon=True).start()
    return jid


def _extrage_descriere_si_tags(folder: Path, n: int, r: dict, m: dict) -> tuple:
    """Asigura ca FIECARE clip (inclusiv cele vechi) are descriere_text, hashtaguri si postare_completa."""
    cale_txt = folder / "output" / f"clip_{n:02}.txt"
    cale_w = folder / "output" / f"clip_{n:02}.words.json"
    tags = list(r.get("hashtaguri") or [])
    desc_text = ""

    if cale_txt.exists():
        brut = cale_txt.read_text(encoding="utf-8", errors="replace").strip()
        linii = [ln.strip() for ln in brut.splitlines()]
        # Ultima linie cu #taguri este linia de hashtaguri
        if linii and all(w.startswith("#") for w in linii[-1].split() if w):
            if not tags:
                tags = [w for w in linii[-1].split() if w.startswith("#")]
            desc_text = "\n".join(linii[:-1]).strip()
        else:
            desc_text = brut

    if (not desc_text or not tags) and cale_w.exists():
        try:
            cuv = json.loads(cale_w.read_text(encoding="utf-8-sig"))
            gen = sablon.descriere(cuv, m, r.get("titlu_sursa", ""))
            if not tags:
                tags = gen["hashtaguri"]
            if not desc_text:
                parti_gen = gen["descriere"].rsplit("\n\n", 1)
                desc_text = parti_gen[0].strip()
        except Exception:  # noqa: BLE001
            pass

    if not desc_text:
        desc_text = r.get("hook") or r.get("text") or ""
    if not tags:
        tags = list(m.get("hashtaguri") or ["#fyp", "#viral"])

    postare_completa = (desc_text.strip() + "\n\n" + " ".join(tags)).strip()
    return desc_text, tags, postare_completa


def _timp_clip(r: dict, mp4: Path) -> tuple:
    """(creat, estimat): cand a fost facut clipul. Clipurile vechi (dinainte sa salvam "creat")
    primesc ora ultimei modificari a MP4-ului, marcata ca estimata."""
    if r.get("creat"):
        return int(r["creat"]), False
    return int(mp4.stat().st_mtime), True


def marcheaza_noi(clipuri: list, pauza: int = 600) -> None:
    """Pune "nou"=True pe clipurile din ultimul lot generat: acelasi "lot" ca cel mai nou clip;
    pentru clipurile vechi fara lot, cele facute fara o pauza mai mare de 10 min intre ele
    (un clip se randeaza in 2-5 min; intre doua generari trece de obicei mai mult)."""
    if not clipuri:
        return
    ordine = sorted(clipuri, key=lambda c: (c["creat"], c["numar"]), reverse=True)
    cel_nou = ordine[0]
    if cel_nou.get("lot"):
        for c in clipuri:
            c["nou"] = c.get("lot") == cel_nou["lot"]
        return
    for c in clipuri:
        c["nou"] = False
    anterior = cel_nou["creat"]
    for c in ordine:
        c["nou"] = not c.get("lot") and anterior - c["creat"] <= pauza
        if not c["nou"]:
            break
        anterior = c["creat"]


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
        verd = verdicte.citeste(folder)
        for k, r in sorted(recs.items(), key=lambda x: int(x[0])):
            n = int(k)
            mp4 = folder / "output" / f"clip_{n:02}.mp4"
            if not mp4.exists():
                continue
            desc_text, tags, postare_completa = _extrage_descriere_si_tags(folder, n, r, m)
            creat, estimat = _timp_clip(r, mp4)
            clipuri.append({
                "numar": n,
                "nume_fisier": mp4.name,
                "url_video": f"/media/{m['id']}/clip_{n:02}.mp4?v={int(mp4.stat().st_mtime)}",
                "url_download": f"/media/{m['id']}/clip_{n:02}.mp4?download=1",
                "marime_mb": round(mp4.stat().st_size / (1024 * 1024), 2),
                **r,
                # sursa (raw) nu se sincronizeaza intre calculatoare: fara ea clipul nu se mai poate edita
                "sursa_ok": proces._rezolva_sursa(folder, r.get("fisier_sursa") or "").is_file(),
                # copie fara subtitrari (pusa cand s-au ars subtitrarile fara sursa): se pot scoate
                "are_curat": (folder / "output" / f"clip_{n:02}.curat.mp4").exists(),
                "descriere_text": desc_text,
                "hashtaguri": tags,
                "descriere": postare_completa,
                "creat": creat,
                "creat_estimat": estimat,
                "verdict": (verd.get(k) or {}).get("v"),
            })
        marcheaza_noi(clipuri)
        # cele mai noi primele (site-ul poate sorta si dupa scorul WOW)
        clipuri.sort(key=lambda c: (c["creat"], c["numar"]), reverse=True)
        rez_v = verdicte.rezumat_misiune(folder, recs)
        rezultat.append({
            "id": m["id"],
            "titlu": m.get("titlu") or m["id"],
            "verdicte": rez_v,
            "verdicte_text": verdicte.text_rezumat(rez_v) if rez_v["total"] else "",
            "platforma": m.get("platforma", "liber"),
            "canal": m.get("canal", ""),
            "sursa": m.get("sursa", ""),
            "limba": m.get("limba_detectata") or m.get("limba", "auto"),
            "tema": m.get("tema", "auto"),
            "incadrare": m.get("incadrare", "auto"),
            "eur_la_1000": m.get("eur_la_1000"),
            "buget_ramas": m.get("buget_ramas"),
            "buget_total": m.get("buget_total"),
            "durata_min": m.get("durata_min"),
            "durata_max": m.get("durata_max"),
            "hashtaguri": m.get("hashtaguri") or [],
            "cerinta": m.get("cerinta") or "",
            "persoane": m.get("persoane") or [],
            "glosar": m.get("glosar") or [],
            "cerinte": m.get("cerinte") or [],
            "materiale": m.get("materiale") or [],
            "modificat": int(cale_m.stat().st_mtime),
            "numar_clipuri": len(clipuri),
            "ultimul_clip": max((c["creat"] for c in clipuri), default=None),
            "clipuri_noi": sum(1 for c in clipuri if c.get("nou")),
            "clipuri": clipuri,
        })
    return rezultat


def _adauga_sursa_in_misiune(mid: str, sursa: str) -> str:
    """Inregistreaza un link nou sau un fisier video local intr-o misiune existenta.
    Intoarce link-ul (sau None daca e fisier local)."""
    sursa = sursa.strip().strip('"').strip()
    cale_m = store.MISIUNI / mid / "mission.json"
    if not cale_m.exists():
        raise RuntimeError(f"Nu găsesc proiectul '{mid}'.")
    cale_loc = Path(sursa).expanduser()
    if cale_loc.is_file():
        download.copiaza(mid, cale_loc)
        return None
    date = json.loads(cale_m.read_text(encoding="utf-8"))
    mat = date.setdefault("materiale", [])
    if not any(x.get("url") == sursa for x in mat):
        titlu = sursa
        try:
            info = scanare.informatii(sursa)
            titlu = info.get("title") or sursa
            sursa = info.get("webpage_url") or sursa
        except Exception:  # noqa: BLE001
            pass
        mat.append({"titlu": titlu, "url": sursa})
        tmp = cale_m.with_suffix(".tmp")
        tmp.write_text(json.dumps(date, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(cale_m)
    return sursa


def lista_persoane(valoare) -> list:
    """"Maya, Andrei Pop" sau ["Maya", ...] -> ["Maya", "Andrei Pop"] (fara dubluri)."""
    if isinstance(valoare, str):
        valoare = re.split(r"[,;\n]+", valoare)
    rez = []
    for x in valoare or []:
        x = " ".join(str(x).split())[:60]
        if x and x.lower() not in [r.lower() for r in rez]:
            rez.append(x)
    return rez[:30]


def _seteaza_camp(mid: str, cheie: str, valoare) -> None:
    cale = store.MISIUNI / mid / "mission.json"
    if not cale.exists():
        return
    date = json.loads(cale.read_text(encoding="utf-8"))
    date[cheie] = valoare
    tmp = cale.with_suffix(".tmp")
    tmp.write_text(json.dumps(date, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cale)


def _seteaza_durata(mid: str, durata) -> None:
    """Salveaza in proiect durata ceruta in Studio ("60-200"): fara ea, un proiect existent
    ramanea cu durata veche (sau cea implicita din config, 25-75 s) la clipurile noi."""
    dmin, dmax = liber.interval(durata)
    if dmin and dmax:
        _seteaza_camp(mid, "durata_min", dmin)
        _seteaza_camp(mid, "durata_max", dmax)


def _seteaza_cerinta(mid: str, cerinta: str) -> None:
    """Salveaza in proiect ce momente cauta AI-ul (se aplica la urmatoarele clipuri)."""
    cale = store.MISIUNI / mid / "mission.json"
    if not cale.exists():
        return
    date = json.loads(cale.read_text(encoding="utf-8"))
    date["cerinta"] = cerinta
    tmp = cale.with_suffix(".tmp")
    tmp.write_text(json.dumps(date, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cale)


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


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        """Browserul inchide des conexiunea la jumatate (derulare, schimbare de clip video):
        pe Windows asta da ConnectionAbortedError. Nu e o eroare a botului, deci nu o afisam."""
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)


class StudioHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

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
                        except ConnectionError:      # inclusiv ConnectionAbortedError (Windows 10053)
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
                except ConnectionError:      # inclusiv ConnectionAbortedError (Windows 10053)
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
                # doar DACA exista cheia, niciodata cheia (repo-ul e public, site-ul e pe Wi-Fi)
                "gemini": gemini.stare(),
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
            folder = store.MISIUNI / mid
            cale_w = folder / "output" / f"clip_{n:02}.words.json"
            if not cale_w.exists():
                self._json({"eroare": "Subtitrarea nu există."}, 404)
                return
            cuv = json.loads(cale_w.read_text(encoding="utf-8-sig"))
            cale_j = folder / "output" / "clipuri.json"
            rec = {}
            if cale_j.exists():
                rec = json.loads(cale_j.read_text(encoding="utf-8")).get(str(n), {})
            m_dict = {}
            if (folder / "mission.json").exists():
                m_dict = json.loads((folder / "mission.json").read_text(encoding="utf-8"))
            desc_t, tags, postare = _extrage_descriere_si_tags(folder, n, rec, m_dict)
            self._json({
                "cuvinte": cuv,
                "clip": {**rec, "descriere_text": desc_t, "hashtaguri": tags, "descriere": postare},
            })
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
                inbox = store.DATA / "inbox"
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

        # 1. Creare clipuri din 1 sau MAI MULTE surse (sau adaugare intr-un proiect existent!)
        if cale_url == "/api/create":
            brut_surse = date.get("surse") or date.get("sursa") or ""
            if isinstance(brut_surse, str):
                surse = [ln.strip() for ln in brut_surse.splitlines() if ln.strip()]
            else:
                surse = [str(x).strip() for x in brut_surse if str(x).strip()]
            if not surse:
                self._json({"eroare": "Introdu cel puțin un link sau alege un fișier video."}, 400)
                return

            target_mid = (date.get("target_mission_id") or "").strip() or None
            nume_proiect = (date.get("nume_proiect") or "").strip() or None
            numar = int(date.get("numar") or 3)
            durata = (date.get("durata") or "").strip() or None
            try:
                liber.interval(durata)
            except ValueError as e:
                self._json({"eroare": str(e)}, 400)
                return
            limba = date.get("limba") or "auto"
            tema = date.get("tema") or "auto"
            incadrare_mod = date.get("incadrare") or "auto"
            fara_filtre = bool(date.get("fara_filtre", True))
            cenzura = bool(date.get("cenzura", True))
            hashtaguri = [x.strip() for x in (date.get("hashtaguri") or []) if str(x).strip()]
            glosar = [x.strip() for x in (date.get("glosar") or []) if str(x).strip()]
            stil_sub = date.get("stil_subtitrari") or None
            cerinta = (date.get("cerinta") or "").strip()
            persoane = lista_persoane(date.get("persoane")) if "persoane" in date else None

            def actiune_batch(cb):
                ultim_mid = target_mid
                # Daca avem nume_proiect explicit (sau mai multe linkuri noi fara proiect tinta),
                # putem grupa totul intr-un singur proiect curat!
                if not ultim_mid and (nume_proiect or len(surse) > 1):
                    titlu_gr = nume_proiect or f"Lot {len(surse)} materiale ({time.strftime('%d.%m %H:%M')})"
                    dmin, dmax = liber.interval(durata)
                    tags_fmt = [t if t.startswith("#") else f"#{t}" for t in hashtaguri if t.strip("#")]
                    ultim_mid = "proiect-" + liber._slug(titlu_gr, 32)
                    m_gr = Misiune(
                        id=ultim_mid, titlu=titlu_gr, platforma="liber",
                        durata_min=dmin, durata_max=dmax, hashtaguri=tags_fmt,
                        limba=limba, tema=tema, incadrare=incadrare_mod, cenzura=cenzura,
                        exclude=[] if fara_filtre else list(FILTRE_LIBER),
                        glosar=glosar, stil_subtitrari=stil_sub, cerinta=cerinta,
                    )
                    store.salveaza(m_gr)

                for idx_s, s_curenta in enumerate(surse, 1):
                    baza_pct = int((idx_s - 1) * 100 / len(surse))
                    scala = 1.0 / len(surse)

                    def sub_cb(p, msg, b=baza_pct, sc=scala, k=idx_s):
                        pref = f"[Video {k}/{len(surse)}] " if len(surse) > 1 else ""
                        cb(min(99, b + int(p * sc)), pref + msg)

                    if ultim_mid:
                        if durata:
                            _seteaza_durata(ultim_mid, durata)
                        if cerinta:
                            _seteaza_cerinta(ultim_mid, cerinta)
                        if persoane:
                            _seteaza_camp(ultim_mid, "persoane", persoane)
                        sub_cb(5, f"Adaug sursa: {s_curenta[:55]}...")
                        lnk = _adauga_sursa_in_misiune(ultim_mid, s_curenta)
                        proces.fa_clipuri(ultim_mid, numar=numar, link=lnk, progres_cb=sub_cb)
                    else:
                        sub_cb(5, "Pregătesc sursa video...")
                        mid_nou, lnk = liber.pregateste(
                            s_curenta, limba=limba, tema=tema, durata=durata,
                            hashtaguri=hashtaguri, incadrare=incadrare_mod,
                            fara_filtre=fara_filtre, glosar=glosar,
                            stil_subtitrari=stil_sub, cenzura=cenzura, cerinta=cerinta,
                        )
                        ultim_mid = mid_nou
                        if persoane:
                            _seteaza_camp(mid_nou, "persoane", persoane)
                        proces.fa_clipuri(mid_nou, numar=numar, link=lnk, progres_cb=sub_cb)

                return {"mission_id": ultim_mid}

            eticheta = f"{len(surse)} materiale" if len(surse) > 1 else (
                Path(surse[0]).name if Path(surse[0]).exists() else surse[0][:48]
            )
            jid = porneste_job(f"Clipuri din: {eticheta}", actiune_batch)
            self._json({"job_id": jid})
            return

        # 2. Creare Campanie Farmos / Custom DIRECT DE PE SITE (din text lipit SAU formular manual!)
        if cale_url == "/api/farmos/create":
            text_lipit = (date.get("text_pagina") or "").strip()
            linkuri_extra = [
                ln.strip() for ln in (date.get("linkuri") or "").splitlines() if ln.strip()
            ] if isinstance(date.get("linkuri"), str) else list(date.get("linkuri") or [])

            if text_lipit:
                linii = [ln.strip() for ln in text_lipit.splitlines() if ln.strip()]
                linkuri_gasite = re.findall(r"https?://[^\s<>\"')]+", text_lipit)
                toate_lnk = list(dict.fromkeys(linkuri_gasite + linkuri_extra))
                try:
                    m = parseaza(linii, toate_lnk, "farmos", "creat-din-studio")
                except Exception:  # noqa: BLE001
                    # Fallback flexibil daca textul copiat nu are formatul standard Farmos
                    titlu_fb = (date.get("titlu") or linii[0][:60] or "Campanie Nouă").strip()
                    tags_fb = re.findall(r"#\w+", text_lipit) or ["#campanie"]
                    m = Misiune(
                        id="farmos-" + liber._slug(titlu_fb, 28),
                        titlu=titlu_fb,
                        platforma="farmos",
                        durata_min=20,
                        durata_max=60,
                        hashtaguri=list(dict.fromkeys(tags_fb))[:5],
                        materiale=[Material(titlu=u, url=u) for u in toate_lnk],
                        exclude=list(TOATE_FILTRELE),
                    )
                for u in linkuri_extra:
                    if not any(mat.url == u for mat in m.materiale):
                        m.materiale.append(Material(titlu=u, url=u))
                store.salveaza(m)
                self._json({"ok": True, "mission_id": m.id, "titlu": m.titlu})
                return

            # Creare manuala rapida din formular
            titlu = (date.get("titlu") or "").strip()
            if not titlu:
                self._json({"eroare": "Scrie numele campaniei sau lipește textul ei."}, 400)
                return
            dmin, dmax = liber.interval((date.get("durata") or "20-60").strip())
            raw_tags = date.get("hashtaguri") or []
            if isinstance(raw_tags, str):
                raw_tags = raw_tags.split()
            tags = [t if t.startswith("#") else f"#{t}" for t in raw_tags if str(t).strip("#")]
            eur = float(date["eur_la_1000"]) if date.get("eur_la_1000") not in (None, "") else None
            buget = float(date["buget_total"]) if date.get("buget_total") not in (None, "") else None
            glosar_c = [x.strip() for x in (date.get("glosar") or []) if str(x).strip()]

            mid = "farmos-" + liber._slug(titlu, 30)
            materiale_obj = []
            for u in linkuri_extra:
                materiale_obj.append(Material(titlu=Path(u).name if Path(u).exists() else u, url=u if liber.e_link(u) else None))

            m = Misiune(
                id=mid,
                titlu=titlu,
                platforma="farmos",
                eur_la_1000=eur,
                buget_total=buget,
                buget_consumat=0.0 if buget is not None else None,
                durata_min=dmin or 20,
                durata_max=dmax or 60,
                hashtaguri=tags,
                materiale=materiale_obj,
                incadrare=date.get("incadrare") or "auto",
                glosar=glosar_c,
                exclude=list(TOATE_FILTRELE) if not date.get("fara_filtre") else [],
            )
            store.salveaza(m)
            for u in linkuri_extra:
                if Path(u).expanduser().is_file():
                    download.copiaza(mid, Path(u).expanduser())
            self._json({"ok": True, "mission_id": mid, "titlu": titlu})
            return

        if cale_url == "/api/farmos/import":
            inbox = store.DATA / "inbox"
            inbox.mkdir(parents=True, exist_ok=True)
            importate, erori = [], []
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

        # 3. Adaugare / Editare / Stergere linkuri (materiale) in ORICE campanie sau proiect!
        m_mat = re.fullmatch(r"/api/missions/([^/]+)/materials", cale_url)
        if m_mat:
            mid = urllib.parse.unquote(m_mat.group(1))
            cale_m = store.MISIUNI / mid / "mission.json"
            if not cale_m.exists():
                self._json({"eroare": "Proiect inexistent."}, 404)
                return
            actiune_m = date.get("actiune") or "add"
            disc = json.loads(cale_m.read_text(encoding="utf-8"))
            lista_mat = disc.setdefault("materiale", [])

            if actiune_m == "add":
                brut = date.get("linkuri") or date.get("sursa") or ""
                linii = [x.strip() for x in (brut.splitlines() if isinstance(brut, str) else brut) if str(x).strip()]
                for s in linii:
                    _adauga_sursa_in_misiune(mid, s)
                self._json({"ok": True})
                return

            if actiune_m == "update_url":
                idx = int(date.get("index", -1))
                url_nou = (date.get("url") or "").strip()
                if 0 <= idx < len(lista_mat) and url_nou:
                    if Path(url_nou).expanduser().is_file():
                        f_cop = download.copiaza(mid, Path(url_nou).expanduser())
                        disc = json.loads(cale_m.read_text(encoding="utf-8"))
                        disc["materiale"][idx]["fisier"] = proces._salveaza_cale_sursa(cale_m.parent, f_cop)
                    else:
                        lista_mat[idx]["url"] = url_nou
                    cale_m.write_text(json.dumps(disc, indent=2, ensure_ascii=False), encoding="utf-8")
                self._json({"ok": True})
                return

            if actiune_m == "delete":
                idx = int(date.get("index", -1))
                if 0 <= idx < len(lista_mat):
                    lista_mat.pop(idx)
                    cale_m.write_text(json.dumps(disc, indent=2, ensure_ascii=False), encoding="utf-8")
                self._json({"ok": True})
                return

        # 3b. Inca clipuri din ACEEASI sursa (link sau fisier deja in proiect): momente noi,
        # fara suprapunere cu clipurile deja facute (le evita proces.fa_clipuri prin "ocupate").
        m_more = re.fullmatch(r"/api/missions/([^/]+)/more", cale_url)
        if m_more:
            mid = urllib.parse.unquote(m_more.group(1))
            cale_m = store.MISIUNI / mid / "mission.json"
            if not cale_m.exists():
                self._json({"eroare": "Proiect inexistent."}, 404)
                return
            materiale = json.loads(cale_m.read_text(encoding="utf-8")).get("materiale", [])
            idx = int(date.get("index", len(materiale) - 1))
            if not 0 <= idx < len(materiale):
                self._json({"eroare": "Proiectul nu are nicio sursă."}, 400)
                return
            mat = materiale[idx]
            numar = max(1, min(int(date.get("numar") or 3), 20))
            if (date.get("durata") or "").strip():
                try:
                    liber.interval(date["durata"])
                except ValueError as e:
                    self._json({"eroare": str(e)}, 400)
                    return
                _seteaza_durata(mid, date["durata"])
            if "cerinta" in date:
                _seteaza_cerinta(mid, (date.get("cerinta") or "").strip())
            if "persoane" in date:
                _seteaza_camp(mid, "persoane", lista_persoane(date.get("persoane")))

            def actiune_more(cb):
                proces.fa_clipuri(mid, numar=numar, material=mat, progres_cb=cb)
                return {"mission_id": mid}

            jid = porneste_job(f"Încă {numar} clipuri: {mat.get('titlu') or mid}"[:80], actiune_more)
            self._json({"job_id": jid})
            return

        if cale_url == "/api/farmos/run":
            mid = (date.get("mission_id") or "").strip()
            link = (date.get("link") or "").strip() or None
            toate_linkurile = bool(date.get("toate_linkurile", False))
            numar = int(date.get("numar") or 3)
            if not mid:
                self._json({"eroare": "Alege o campanie."}, 400)
                return

            def actiune_farmos(cb):
                cale_m = store.MISIUNI / mid / "mission.json"
                disc = json.loads(cale_m.read_text(encoding="utf-8"))
                if toate_linkurile:
                    surse_camp = [x.get("url") or x.get("fisier") for x in disc.get("materiale", [])
                                  if x.get("url") or x.get("fisier")]
                    if not surse_camp:
                        raise RuntimeError("Campania nu are niciun link/fișier adăugat încă!")
                    for idx_c, sc_lnk in enumerate(surse_camp, 1):
                        baza = int((idx_c - 1) * 100 / len(surse_camp))
                        sc = 1.0 / len(surse_camp)
                        sub_cb = lambda p, msg, b=baza, s=sc, k=idx_c: cb(
                            min(99, b + int(p * s)), f"[Material {k}/{len(surse_camp)}] {msg}"
                        )
                        if liber.e_link(sc_lnk):
                            proces.fa_clipuri(mid, numar=numar, link=sc_lnk, progres_cb=sub_cb)
                        else:
                            proces.fa_clipuri(mid, numar=numar, link=None, progres_cb=sub_cb)
                    return {"mission_id": mid}

                if link:
                    lnk_rez = _adauga_sursa_in_misiune(mid, link)
                    proces.fa_clipuri(mid, numar=numar, link=lnk_rez, progres_cb=cb)
                else:
                    proces.fa_clipuri(mid, numar=numar, link=None, progres_cb=cb)
                return {"mission_id": mid}

            jid = porneste_job(f"Campanie: {mid}", actiune_farmos)
            self._json({"job_id": jid})
            return

        # Verdictul omului pe clip (✅ gata de dublaj / ❌ moment slab / ✂️ inceput / ✂️ final)
        m_verd = re.fullmatch(r"/api/missions/([^/]+)/clips/(\d+)/verdict", cale_url)
        if m_verd:
            folder = store.MISIUNI / urllib.parse.unquote(m_verd.group(1))
            if not (folder / "mission.json").exists():
                self._json({"eroare": "Proiect inexistent."}, 404)
                return
            try:
                verdicte.salveaza(folder, int(m_verd.group(2)), date.get("verdict") or None)
            except ValueError as e:
                self._json({"eroare": str(e)}, 400)
                return
            r = verdicte.rezumat_misiune(folder)
            self._json({"ok": True, "rezumat": r, "text": verdicte.text_rezumat(r)})
            return

        # 4. Salvare / Regenerare Descriere + Hashtaguri pe un clip
        m_meta = re.fullmatch(r"/api/missions/([^/]+)/clips/(\d+)/meta", cale_url)
        if m_meta:
            mid = urllib.parse.unquote(m_meta.group(1))
            n = int(m_meta.group(2))
            folder = store.MISIUNI / mid
            cale_j = folder / "output" / "clipuri.json"
            cale_txt = folder / "output" / f"clip_{n:02}.txt"
            cale_w = folder / "output" / f"clip_{n:02}.words.json"
            if not cale_j.exists():
                self._json({"eroare": "Jurnal clipuri inexistent."}, 404)
                return
            recs = json.loads(cale_j.read_text(encoding="utf-8"))
            rec = recs.get(str(n))
            if not rec:
                self._json({"eroare": "Clip inexistent."}, 404)
                return
            m_dict = json.loads((folder / "mission.json").read_text(encoding="utf-8"))

            if date.get("regenereaza") and cale_w.exists():
                gen = proces.regenereaza_meta(mid, n)
                recs = json.loads(cale_j.read_text(encoding="utf-8"))
                rec = recs.get(str(n)) or rec
                parti = gen["descriere"].rsplit("\n\n", 1)
                desc_nou = parti[0].strip()
                tags_noi = gen["hashtaguri"]
            else:
                desc_nou = (date.get("descriere_text") or "").strip()
                raw_t = date.get("hashtaguri") or []
                if isinstance(raw_t, str):
                    raw_t = raw_t.split()
                tags_noi = [t if t.startswith("#") else f"#{t}" for t in raw_t if str(t).strip("#")]

            postare_finala = (desc_nou + "\n\n" + " ".join(tags_noi)).strip()
            cale_txt.write_text(postare_finala + "\n", encoding="utf-8")
            rec["descriere"] = postare_finala
            rec["descriere_text"] = desc_nou
            rec["hashtaguri"] = tags_noi
            recs[str(n)] = rec
            cale_j.write_text(json.dumps(recs, indent=2, ensure_ascii=False), encoding="utf-8")
            self._json({"ok": True, "descriere_text": desc_nou, "hashtaguri": tags_noi,
                        "descriere": postare_finala})
            return

        m_retr = re.fullmatch(r"/api/missions/([^/]+)/clips/(\d+)/retranscribe", cale_url)
        if m_retr:
            mid = urllib.parse.unquote(m_retr.group(1))
            n = int(m_retr.group(2))

            def actiune_retr(cb):
                rec_nou = proces.retranscrie(mid, n, progres_cb=cb)
                cb(100, "Text refăcut!")
                return {"mission_id": mid, "numar": n, "clip": rec_nou}

            jid = porneste_job(f"Retranscriere clip_{n:02} ({mid})", actiune_retr)
            self._json({"job_id": jid})
            return

        m_tit = re.fullmatch(r"/api/missions/([^/]+)/clips/(\d+)/titlu(/variante)?", cale_url)
        if m_tit:
            mid = urllib.parse.unquote(m_tit.group(1))
            n = int(m_tit.group(2))
            if m_tit.group(3):
                def actiune_variante(cb):
                    cb(30, f"Cer lui Gemini 5 titluri noi pentru clip_{n:02}...")
                    rec_nou = proces.variante_titlu_noi(mid, n)
                    cb(100, "Variante noi gata!")
                    return {"mission_id": mid, "numar": n, "clip": rec_nou}
                jid = porneste_job(f"Titluri noi clip_{n:02} ({mid})", actiune_variante)
            else:
                text = date.get("text")
                text = None if text is None else str(text)
                stil = date.get("stil") or None
                pe_video = date.get("pe_video")
                pe_video = None if pe_video is None else bool(pe_video)

                def actiune_titlu(cb):
                    cb(20, f"Pun titlul pe clip_{n:02}.mp4...")
                    rec_nou = proces.seteaza_titlu(mid, n, text=text, stil=stil, pe_video=pe_video)
                    cb(100, "Titlu actualizat!")
                    return {"mission_id": mid, "numar": n, "clip": rec_nou}
                jid = porneste_job(f"Titlu clip_{n:02} ({mid})", actiune_titlu)
            self._json({"job_id": jid})
            return

        m_sub = re.fullmatch(r"/api/missions/([^/]+)/clips/(\d+)/subtitrari", cale_url)
        if m_sub:
            mid = urllib.parse.unquote(m_sub.group(1))
            n = int(m_sub.group(2))
            pe_video = bool(date.get("pe_video"))

            def actiune_subtitrari(cb):
                cb(20, (f"Adaug subtitrările pe clip_{n:02}.mp4..." if pe_video
                        else f"Scot subtitrările de pe clip_{n:02}.mp4..."))
                rec_nou = proces.seteaza_subtitrari(mid, n, pe_video)
                cb(100, "Clip actualizat!")
                return {"mission_id": mid, "numar": n, "clip": rec_nou}

            eticheta = "Adaug subtitrări" if pe_video else "Scot subtitrările"
            jid = porneste_job(f"{eticheta} clip_{n:02} ({mid})", actiune_subtitrari)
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
            titlu_e = date.get("titlu_ecran")
            titlu_e = None if titlu_e is None else str(titlu_e)

            def actiune_refa(cb):
                cb(20, f"Re-randez rapid clip_{n:02}.mp4 (Single-Pass)...")
                rec_nou = proces.editeaza_si_refa(
                    mid, n, cuvinte_noi=cuv_noi,
                    delta_start=ds, delta_end=de,
                    stil_subtitrari=stil, mod_incadrare=mod_inc, titlu_ecran=titlu_e,
                )
                cb(100, "Clip actualizat!")
                return {"mission_id": mid, "numar": n, "clip": rec_nou}

            jid = porneste_job(f"Re-randare clip_{n:02} ({mid})", actiune_refa)
            self._json({"job_id": jid})
            return

        if cale_url == "/api/profiles":
            lista = citeste_profile()
            pid = date.get("id") or f"profil-{ liber._slug(date.get('nume') or 'client', 20) }-{uuid.uuid4().hex[:4]}"
            profil_nou = {
                "id": pid,
                "nume": (date.get("nume") or "Profil Nou").strip(),
                "glosar": [x.strip() for x in (date.get("glosar") or []) if str(x).strip()],
                "hashtaguri": [t if t.startswith("#") else f"#{t}"
                               for t in (date.get("hashtaguri") or []) if str(t).strip("#")],
                "incadrare": date.get("incadrare") or "auto",
                "project_id": date.get("project_id") or f"client-{liber._slug(date.get('nume') or pid, 24)}",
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

        if cale_url == "/api/gemini/cheie":
            # cheia intra, nu iese: raspunsul spune doar daca e salvata
            try:
                gemini.salveaza_cheie(str(date.get("cheie") or ""))
            except ValueError as e:
                self._json({"ok": False, "eroare": str(e)}, 400)
                return
            gemini.reseteaza()
            self._json({"ok": True, "gemini": gemini.stare()})
            return

        if cale_url == "/api/gemini/test":
            gemini.reseteaza()
            self._json({**gemini.test_cheie(), "gemini": gemini.stare()})
            return

        if cale_url == "/api/ai/setup":
            model_dor = date.get("model") or hardware.model_llm_recomandat()

            def actiune_ai(cb):
                from ..editor import llm
                return llm.instaleaza(model_dor, cb)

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
            for ext in (".mp4", ".curat.mp4", ".words.json", ".srt", ".txt"):
                f = out / f"clip_{n:02}{ext}"
                if f.exists():
                    f.unlink()
            jurnal = out / "clipuri.json"
            if jurnal.exists():
                recs = json.loads(jurnal.read_text(encoding="utf-8"))
                recs.pop(str(n), None)
                jurnal.write_text(json.dumps(recs, indent=2, ensure_ascii=False), encoding="utf-8")
            if str(n) in verdicte.citeste(out.parent):
                verdicte.salveaza(out.parent, n, None)
            self._json({"ok": True})
            return

        m_proj = re.fullmatch(r"/api/missions/([^/]+)", parsat.path)
        if m_proj:
            mid = urllib.parse.unquote(m_proj.group(1))
            fld = (store.MISIUNI / mid).resolve()
            if fld.is_dir() and str(fld).startswith(str(store.MISIUNI.resolve())):
                shutil.rmtree(fld, ignore_errors=True)
            self._json({"ok": True})
            return

        self.send_error(HTTPStatus.NOT_FOUND)


def porneste_server(port: int = 8765, deschide_browser: bool = True) -> None:
    instaleaza_captor()
    store.asigura_stignore()
    srv = None
    for p in range(port, port + 15):
        try:
            srv = _Server(("0.0.0.0", p), StudioHandler)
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
    if hw.get("nvenc_motiv"):
        print(f"  !! Randarea merge LENT pe procesor: {hw['nvenc_motiv']}", flush=True)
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
