"""Nodul de procesare: rulează pe calculatorul cu placă video (acasă), ia lucrările de pe site
și le face cu pipeline-ul clipbot, fără să-l modifice.

De ce acasă: YouTube refuză descărcările de pe IP-uri de server („Sign in to confirm you're not
a bot”), iar transcrierea și randarea au nevoie de placa video. Site-ul (pe un server ieftin)
ține conturile, plățile și coada; nodul cere de lucru prin HTTPS, cu tokenul lui.

Pornire: 9_NOD_PROCESARE.bat (sau `python -m web.nod`). Tokenul se face pe server cu
`python -m web nod-nou NUME`. Datele nodului stau în `data_nod/` (nu în datele Studio-ului).

Procesarea unei lucrări rulează într-un proces separat (`python -m web.nod _pipeline`):
la anulare poate fi oprită pe loc, iar placa video se eliberează după fiecare lucrare.
"""
import argparse
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

RADACINA = Path(__file__).resolve().parent.parent
CONFIG_NOD = Path(__file__).with_name("nod.toml")
PREFIX = "@@NOD "
DURATA_MAX = 4 * 3600          # peste 4 ore: prea lung pentru o singură lucrare
PAUZA_FARA_LUCRU = 10          # secunde între întrebări când coada e goală
PULS = 45                      # secunde între semnalele „încă lucrez” (lease-ul e 600 s)
EXT_SURSA = re.compile(r"\.[a-z0-9]{2,4}")


class EroareSite(Exception):
    """Site-ul nu răspunde (rețea) sau a răspuns cu o eroare neașteptată."""


class Anulata(Exception):
    """Lucrarea a fost anulată de client sau a fost preluată de alt nod."""


class EroareClient(Exception):
    """Eroare cu un mesaj care poate fi arătat clientului."""


# ---------------- legătura cu site-ul ----------------

class Site:
    """Cererile nodului către site. `_cerere` e singurul loc cu rețea (testele îl înlocuiesc)."""

    def __init__(self, url: str, token: str, timeout: int = 60):
        self.url, self.token, self.timeout = url.rstrip("/"), token, timeout

    def _cerere(self, metoda: str, cale: str, corp=None, antete: dict | None = None,
                spre: Path | None = None):
        """(cod, corp_bytes). `corp` poate fi bytes sau un Path (trimis în flux).
        `spre` = scrie răspunsul direct în fișier (surse mari)."""
        antete = {"Authorization": f"Bearer {self.token}", "User-Agent": "AuraClipping-nod/1",
                  **(antete or {})}
        fisier = None
        if isinstance(corp, Path):
            fisier = open(corp, "rb")  # noqa: SIM115 - închis în finally, după trimitere
            antete["Content-Length"] = str(corp.stat().st_size)
            corp = fisier
        # self.url e verificat la pornire: doar https:// (sau localhost la teste)
        cer = urllib.request.Request(self.url + cale, data=corp, headers=antete, method=metoda)  # noqa: S310
        try:
            with urllib.request.urlopen(cer, timeout=self.timeout) as r:  # noqa: S310  # nosec B310
                if spre is not None:
                    tmp = spre.with_suffix(spre.suffix + ".part")
                    with open(tmp, "wb") as f:
                        shutil.copyfileobj(r, f, 1024 * 1024)
                    tmp.replace(spre)
                    return r.status, b""
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except (urllib.error.URLError, OSError) as e:
            raise EroareSite(f"Site-ul nu răspunde: {e}") from e
        finally:
            if fisier:
                fisier.close()

    def _json(self, metoda: str, cale: str, date: dict | None = None):
        corp = json.dumps(date or {}).encode() if metoda != "GET" else None
        cod, raspuns = self._cerere(metoda, cale, corp, {"Content-Type": "application/json"})
        try:
            d = json.loads(raspuns or b"{}")
        except ValueError:
            d = {}
        if cod == 401:
            raise EroareSite("Tokenul nodului nu e valid. Fă unul nou pe server: "
                             "python -m web nod-nou NUME")
        if cod >= 500:
            raise EroareSite(f"Site-ul a răspuns {cod}.")
        return cod, d

    def revendica(self):
        cod, d = self._json("POST", "/nod/revendica")
        if cod != 200:
            raise EroareSite(f"Revendicare: {cod} {d.get('eroare', '')}")
        return d.get("lucrare")

    def durata(self, lid: str, secunde: float, titlu: str) -> int:
        cod, _ = self._json("POST", f"/nod/lucrari/{lid}/durata", {"secunde": secunde, "titlu": titlu})
        return cod

    def progres(self, lid: str, pct: int, mesaj: str) -> int:
        return self._json("POST", f"/nod/lucrari/{lid}/progres", {"pct": pct, "mesaj": mesaj})[0]

    def descarca_sursa(self, lid: str, spre: Path) -> int:
        return self._cerere("GET", f"/nod/lucrari/{lid}/sursa", spre=spre)[0]

    def trimite_clip(self, lid: str, numar: int, cale: Path) -> int:
        cod, _raspuns = self._cerere("PUT", f"/nod/lucrari/{lid}/clipuri/{numar}", cale,
                                    {"Content-Type": "video/mp4"})
        if cod >= 500:
            raise EroareSite(f"Încărcarea clipului {numar}: {cod}")
        return cod

    def gata(self, lid: str, meta: list) -> int:
        return self._json("POST", f"/nod/lucrari/{lid}/gata", {"clipuri": meta})[0]

    def esec(self, lid: str, mesaj: str) -> int:
        return self._json("POST", f"/nod/lucrari/{lid}/esec", {"mesaj": mesaj})[0]


# ---------------- mesaje pentru client ----------------

def mesaj_pentru_client(mesaj: str):
    """Mesajele pipeline-ului sunt pentru Studio (cu nume de fișiere, Gemini, setări).
    Clientul vede doar etapa. None = păstrează mesajul de dinainte."""
    m = re.search(r"Randare clip (\d+)/(\d+)", mesaj)
    if m:
        return f"Montez clipul {m[1]} din {m[2]}..."
    reguli = (("Compar", "Compar variantele și le păstrez pe cele mai bune..."),
              ("WOW", "Caut momentele care țin oamenii pe clip..."),
              ("ranscri", "Transcriu vorbirea..."),
              ("Descarc", "Descarc videoul..."),
              ("Scanez", "Analizez videoul..."),
              ("Analizez", "Analizez videoul..."))
    if mesaj.startswith(" "):           # avertismente interne („   ⚠️ Gemini ...”)
        return None
    for cheie, text in reguli:
        if cheie in mesaj:
            return text
    return None


def eroare_pentru_client(e: BaseException) -> str:
    """Textul arătat clientului când lucrarea eșuează: fără căi, fără ieșirea FFmpeg."""
    if isinstance(e, EroareClient):
        return str(e)
    nume = type(e).__name__
    text = str(e).strip().splitlines()[0] if str(e).strip() else ""
    if nume == "EroareFetch" and text:
        text = re.sub(r"(?i)\b(error|eroare):\s*", "", text)
        text = re.sub(r"\[[^\]]+\]\s*", "", text)          # [youtube] abc123:
        if "Private" in text or "privat" in text:
            return "Videoul e privat. Pune un link public sau încarcă fișierul."
        if "Sign in" in text or "bot" in text:
            return "Platforma nu ne lasă să descărcăm acest video acum. Încearcă din nou mai târziu."
        if "live" in text.lower():
            return text[:200]
        return "Nu am putut descărca videoul din link. Verifică dacă e public sau încarcă fișierul."
    if nume == "EroareClip" and text and not text.startswith("FFmpeg") and "\\" not in text \
            and "/" not in text:
        return text[:300]
    return "Procesarea a eșuat dintr-o eroare internă. Minutele ți-au fost returnate."


# ---------------- pipeline-ul (proces separat) ----------------

def _trimite(d: dict) -> None:
    print(PREFIX + json.dumps(d, ensure_ascii=False), flush=True)


def pipeline(param: dict) -> int:
    """Rulează în procesul copil: pregătește misiunea și face clipurile."""
    from clipbot import liber, store
    from clipbot.editor import proces
    try:
        mid, _ = liber.pregateste(param["sursa"], durata=param["durata"],
                                  cerinta=param.get("cerinta") or "")
        # un proiect rămas de la altă lucrare cu același video: clipurile lui nu se refolosesc
        shutil.rmtree(store.MISIUNI / mid / "output", ignore_errors=True)
        _trimite({"mid": mid})
        proces.fa_clipuri(mid, int(param["numar"]),
                          progres_cb=lambda p, m: _trimite({"pct": int(p), "mesaj": str(m)}))
        _trimite({"gata": True})
        return 0
    except BaseException as e:
        traceback.print_exc()
        _trimite({"eroare": eroare_pentru_client(e)})
        return 1


# ---------------- filigranul (cont gratuit) ----------------

def _png_filigran(latime: int, cale: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont
    text = "Făcut cu AuraClipping"
    marime = max(int(latime * 0.042), 14)
    font = ImageFont.truetype(str(RADACINA / "assets" / "fonts" / "Montserrat-Black.ttf"), marime)
    x0, y0, x1, y1 = font.getbbox(text)
    pad = int(marime * 0.55)
    img = Image.new("RGBA", (x1 - x0 + 2 * pad, y1 - y0 + 2 * pad), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius=pad, fill=(0, 0, 0, 120))
    d.text((pad - x0, pad - y0), text, font=font, fill=(255, 255, 255, 235))
    img.save(cale)


def pune_filigran(intrare: Path, iesire: Path) -> None:
    """Clipurile din minutele gratuite au „Făcut cu AuraClipping” jos, deasupra interfeței
    TikTok/Reels. Re-codare doar a imaginii; sunetul se copiază."""
    from clipbot import hardware
    from clipbot.comun import config, ffmpeg, info_video
    latime = int(info_video(intrare).get("w") or 1080)
    png = iesire.with_suffix(".filigran.png")
    _png_filigran(latime, png)
    filtru = "[0:v][1:v]overlay=(W-w)/2:H*0.835-h/2:format=auto,format=yuv420p[v]"
    cfg_v = config().get("video") or {}
    try:
        for gpu in (None, False):            # NVENC dacă există, altfel (sau la eșec) procesorul
            try:
                ffmpeg("-y", "-i", intrare, "-i", png, "-filter_complex", filtru, "-map", "[v]",
                       "-map", "0:a?", "-c:a", "copy",
                       *hardware.argumente_encodare_video(cfg_v, gpu=gpu),
                       "-movflags", "+faststart", iesire)
                return
            except Exception:
                if gpu is False:
                    raise
    finally:
        png.unlink(missing_ok=True)


# ---------------- o lucrare ----------------

class Executie:
    """O lucrare în curs: progresul trimis site-ului, pulsul, oprirea la anulare."""

    def __init__(self, site: Site, lid: str):
        self.site, self.lid = site, lid
        self.pct, self.mesaj = 2, "Pornesc procesarea..."
        self.anulata = threading.Event()
        self.gata = threading.Event()
        self.proc = None
        self._trimis = 0.0
        self._fir = threading.Thread(target=self._puls, daemon=True)

    def __enter__(self):
        self._fir.start()
        return self

    def __exit__(self, *_):
        self.gata.set()
        self._fir.join(timeout=5)

    def _puls(self):
        while not self.gata.wait(PULS):
            self.trimite(fortat=True)

    def trimite(self, pct: int | None = None, mesaj: str | None = None, fortat: bool = False) -> None:
        if pct is not None:
            self.pct = max(self.pct, min(int(pct), 99))
        if mesaj:
            self.mesaj = mesaj
        if not fortat and time.monotonic() - self._trimis < 2:
            return
        self._trimis = time.monotonic()
        try:
            cod = self.site.progres(self.lid, self.pct, self.mesaj)
        except EroareSite as e:
            print(f"   (progres netrimis: {e})", flush=True)
            return
        if cod in (404, 409):
            self.anulata.set()
            opreste(self.proc)

    def verifica(self):
        if self.anulata.is_set():
            raise Anulata()


def opreste(proc) -> None:
    """Oprește procesul copil cu tot ce a pornit (FFmpeg, Whisper)."""
    if not proc or proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                           check=False)
        else:
            os.killpg(proc.pid, 9)
    except OSError:
        proc.kill()


def comanda_pipeline(param: dict) -> list:
    return [sys.executable, "-u", "-m", "web.nod", "_pipeline", json.dumps(param, ensure_ascii=False)]


def ruleaza_pipeline(ex: Executie, param: dict) -> dict:
    cmd = comanda_pipeline(param)
    extra = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
             else {"start_new_session": True})
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    ex.proc = subprocess.Popen(cmd, cwd=RADACINA, env=env, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                               errors="replace", **extra)
    rez = {}
    try:
        for linie in ex.proc.stdout:
            if not linie.startswith(PREFIX):
                print("   " + linie.rstrip(), flush=True)
                continue
            d = json.loads(linie[len(PREFIX):])
            if "pct" in d:
                ex.trimite(3 + int(max(d["pct"], 0) * 0.87), mesaj_pentru_client(d.get("mesaj") or ""))
            else:
                rez.update(d)
        ex.proc.wait()
    finally:
        opreste(ex.proc)
    ex.verifica()
    if ex.proc.returncode or "eroare" in rez or not rez.get("gata"):
        raise EroareClient(rez.get("eroare") or "Procesarea a eșuat dintr-o eroare internă. "
                                                  "Minutele ți-au fost returnate.")
    return rez


def durata_link(url: str):
    from clipbot.fetcher import scan
    info = scan.informatii(url)
    return float(info.get("duration") or 0), str(info.get("title") or "")


def durata_fisier(cale: Path) -> float:
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                        "default=nw=1:nk=1", str(cale)], capture_output=True, text=True, check=False)
    try:
        return float(p.stdout.strip())
    except ValueError:
        raise EroareClient("Fișierul nu pare un video valid. Încearcă alt format (MP4, MOV, MKV).") from None


def verifica_link(url: str) -> str:
    """A doua verificare, pe nod (rețeaua de acasă): fără adrese interne, nici după DNS, și doar
    platforme cunoscute (extractorul generic ar urma orice redirecționare)."""
    from . import securitate, surse
    try:
        url = securitate.valideaza_link(url, rezolva_dns=True)
    except securitate.LinkInvalid as e:
        raise EroareClient(str(e)) from e
    if not surse.platforma(url):
        raise EroareClient(surse.MESAJ_NERECUNOSCUT)
    return url


def proceseaza(site: Site, lu: dict, folder: Path, pipeline_fn=None) -> str:
    """Face o lucrare cap-coadă. Întoarce starea: gata / asteapta_credite / anulata / esuat."""
    lid = lu["id"]
    pipeline_fn = pipeline_fn or ruleaza_pipeline
    incarcari = folder / "incarcari"
    sursa_locala = None
    mid = None
    print(f"\n=== Lucrarea {lid}: {lu.get('nume') or lu['sursa']} ===", flush=True)
    with Executie(site, lid) as ex:
        try:
            if lu["sursa_tip"] == "link":
                ex.trimite(2, "Citesc linkul...", fortat=True)
                sursa = verifica_link(lu["sursa"])
                secunde, titlu = durata_link(sursa)
            else:
                ext = EXT_SURSA.search(lu["sursa"][-5:])
                incarcari.mkdir(parents=True, exist_ok=True)
                sursa_locala = incarcari / f"{lid}{ext.group(0) if ext else '.mp4'}"
                ex.trimite(2, "Preiau fișierul încărcat...", fortat=True)
                cod = site.descarca_sursa(lid, sursa_locala)
                if cod in (404, 409):
                    raise Anulata() if cod == 409 else EroareClient(
                        "Fișierul încărcat nu mai există. Încarcă-l din nou.")
                if cod != 200:
                    raise EroareSite(f"Descărcarea sursei: {cod}")
                sursa, titlu = str(sursa_locala), ""
                secunde = durata_fisier(sursa_locala)
            if secunde <= 0:
                raise EroareClient("Nu pot afla cât durează videoul. Încearcă alt link sau "
                                   "încarcă fișierul.")
            if secunde > DURATA_MAX:
                raise EroareClient("Videoul are peste 4 ore. Taie-l în bucăți mai mici.")
            cod = site.durata(lid, secunde, titlu)
            if cod == 402:
                print("   Clientul nu are destule minute: lucrarea așteaptă plata.", flush=True)
                return "asteapta_credite"
            if cod in (404, 409):
                raise Anulata()
            if cod != 200:
                raise EroareSite(f"Rezervarea minutelor: {cod}")
            ex.trimite(4, "Analizez videoul...", fortat=True)
            rez = pipeline_fn(ex, {"sursa": sursa, "durata": lu["durata_secunde"],
                                   "numar": int(lu["clipuri"]), "cerinta": lu.get("cerinta") or ""})
            mid = rez["mid"]
            trimise = trimite_clipuri(site, ex, folder / "missions" / mid / "output",
                                      bool(lu.get("filigran")))
            cod = site.gata(lid, trimise)
            if cod in (404, 409):
                raise Anulata()
            if cod != 200:
                raise EroareSite(f"Finalizarea: {cod}")
            print(f"   Gata: {len(trimise)} clipuri trimise.", flush=True)
            return "gata"
        except Anulata:
            print("   Lucrarea a fost anulată (sau preluată de alt nod). O las.", flush=True)
            return "anulata"
        except EroareSite:
            raise                      # rețeaua: lease-ul expiră și lucrarea se reia singură
        except BaseException as e:
            if not isinstance(e, EroareClient):
                traceback.print_exc()
            mesaj = eroare_pentru_client(e)
            print(f"   Eșec: {mesaj}", flush=True)
            with contextlib.suppress(EroareSite):
                site.esec(lid, mesaj)
            if isinstance(e, KeyboardInterrupt):
                raise
            return "esuat"
        finally:
            if sursa_locala:
                sursa_locala.unlink(missing_ok=True)
            if mid:
                shutil.rmtree(folder / "missions" / mid, ignore_errors=True)


# Fluxul notează și ce e rău într-un clip (în Studio ajută la diagnostic); clientul vede doar de ce
# a fost ales, nu și minusurile.
MINUSURI = ("subiectul continuă după final", "schimbă subiectul pe parcurs")


def motiv_pentru_client(motiv: str) -> str:
    parti = [p.strip() for p in (motiv or "").split(" + ")]
    parti = [p for p in parti if p and not any(m in p.lower() for m in MINUSURI)][:3]
    text = " + ".join(parti)
    return text[:1].upper() + text[1:]


def trimite_clipuri(site: Site, ex: Executie, iesire: Path, filigran: bool) -> list:
    try:
        recs = json.loads((iesire / "clipuri.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise EroareClient("Nu am reușit să fac niciun clip din acest video.") from None
    meta, total = [], len(recs)
    for k, (n, rec) in enumerate(sorted(recs.items(), key=lambda x: int(x[0])), 1):
        mp4 = iesire / f"clip_{int(n):02}.mp4"
        if not mp4.is_file():
            continue
        ex.trimite(90 + int(9 * (k - 1) / max(total, 1)), f"Trimit clipul {k} din {total}...")
        ex.verifica()
        de_trimis = mp4
        if filigran:
            de_trimis = mp4.with_suffix(".filigran.mp4")
            pune_filigran(mp4, de_trimis)
        cod = site.trimite_clip(ex.lid, int(n), de_trimis)
        if cod in (404, 409):
            raise Anulata()
        if cod != 200:
            raise EroareSite(f"Clipul {n}: {cod}")
        meta.append({"numar": int(n), "titlu": rec.get("titlu_ecran") or rec.get("hook") or "",
                     "descriere": rec.get("descriere") or "", "scor": rec.get("scor_wow"),
                     "motiv": motiv_pentru_client(rec.get("motiv_wow") or ""),
                     "durata": rec.get("durata")})
    if not meta:
        raise EroareClient("Nu am reușit să fac niciun clip din acest video.")
    return meta


# ---------------- pornirea ----------------

def folder_studio() -> Path:
    """Folderul de date al Studio-ului (aceeași regulă ca clipbot.store.folder_date)."""
    ales = os.environ.get("CLIPBOT_DATA", "").strip()
    fisier = RADACINA / ".data_dir"
    if not ales and fisier.is_file():
        ales = fisier.read_text(encoding="utf-8").strip().strip('"')
    return Path(ales).expanduser() if ales else RADACINA / "data"


def pregateste_mediul(folder: Path) -> None:
    """Înainte de orice import din clipbot: datele nodului separat de Studio, setările de
    client (subtitrări arse) și Gemini doar dacă e pornit explicit."""
    studio = folder_studio()
    os.environ["CLIPBOT_DATA"] = str(folder)
    os.environ["CLIPBOT_CONFIG_EXTRA"] = str(CONFIG_NOD)
    if os.environ.get("AURA_NOD_GEMINI", "").strip() == "1":
        # Gemini pentru clienți plătitori: cere cheie pe nivelul plătit (vezi DE_FACUT_LANSARE.md)
        if not os.environ.get("GEMINI_API_KEY"):
            try:
                cheie = (studio / "gemini_key.txt").read_text(encoding="utf-8-sig").split()[0]
                os.environ["GEMINI_API_KEY"] = cheie
            except (OSError, IndexError):
                pass
    else:
        os.environ["CLIPBOT_GEMINI"] = "0"


def setari_nod(folder: Path) -> tuple:
    """Adresa site-ului și tokenul: din variabile sau din data_nod/nod.json (întrebate o dată)."""
    cale = folder / "nod.json"
    try:
        salvate = json.loads(cale.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        salvate = {}
    url = os.environ.get("AURA_SITE") or salvate.get("site") or ""
    token = os.environ.get("AURA_NOD_TOKEN") or salvate.get("token") or ""
    if not url or not token:
        if not sys.stdin.isatty():
            raise SystemExit("Lipsesc AURA_SITE și AURA_NOD_TOKEN.")
        url = url or input("Adresa site-ului (ex. https://auraclipping.ro): ").strip()
        token = token or input("Tokenul nodului (nod_...): ").strip()
        folder.mkdir(parents=True, exist_ok=True)
        cale.write_text(json.dumps({"site": url, "token": token}), encoding="utf-8")
    if not url.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        raise SystemExit("Adresa site-ului trebuie să fie https:// (tokenul nu pleacă necriptat).")
    return url, token


def bucla(site: Site, folder: Path, o_data: bool = False) -> None:
    pauza = PAUZA_FARA_LUCRU
    print(f"Nodul ascultă la {site.url}. Oprește cu Ctrl+C.", flush=True)
    while True:
        try:
            lu = site.revendica()
            pauza = PAUZA_FARA_LUCRU
            if lu:
                proceseaza(site, lu, folder)
                continue
            if o_data:
                return
        except EroareSite as e:
            print(f"   {e} Încerc din nou în {pauza} s.", flush=True)
            pauza = min(pauza * 2, 300)
        time.sleep(pauza)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["_pipeline"]:
        return pipeline(json.loads(argv[1]))
    ap = argparse.ArgumentParser(prog="python -m web.nod", description=__doc__.splitlines()[0])
    ap.add_argument("--o-data", action="store_true", help="ia lucrările din coadă, apoi se oprește")
    a = ap.parse_args(argv)
    folder = Path(os.environ.get("AURA_NOD_DATE") or RADACINA / "data_nod").expanduser()
    pregateste_mediul(folder)
    url, token = setari_nod(folder)
    try:
        bucla(Site(url, token), folder, a.o_data)
    except KeyboardInterrupt:
        print("\nNod oprit. O lucrare începută se reia singură în câteva minute.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
