"""Comparatia oarba: acelasi video trecut prin fluxul VECHI (fara Gemini: AI-ul local + reguli)
si prin fluxul NOU (Gemini), cate N clipuri fiecare, amestecate sub literele A, B, C...
Utilizatorul se uita la fiecare, bifeaza „aș posta” / „n-aș posta” si alege favoritul; abia apoi
pagina arata care clip din ce flux era si scorul.

Fiecare flux ruleaza intr-un folder de date separat (data/comparatii/<data>/vechi si /nou), ca
momentele folosite de unul sa nu le blocheze celuilalt. Sursa descarcata si transcrierea din
fluxul vechi se copiaza la cel nou (nu se descarca de doua ori)."""
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .store import folder_date

PAGINA = Path(__file__).with_name("comparatie.html")
PORT = 8767
FLUXURI = ("vechi", "nou")
NUME_FLUX = {"vechi": "fluxul vechi (fără Gemini)", "nou": "fluxul nou (Gemini)"}


def folder_comparatii() -> Path:
    return folder_date() / "comparatii"


def _ruleaza_flux(flux: str, folder: Path, argumente: list) -> None:
    from .editor import gemini
    env = dict(os.environ, CLIPBOT_DATA=str(folder / flux), PYTHONIOENCODING="utf-8")
    if flux == "vechi":
        env["CLIPBOT_GEMINI"] = "0"
    else:
        env.pop("CLIPBOT_GEMINI", None)
        cheie = gemini.cheie()                 # cheia sta in folderul de date obisnuit
        if cheie:
            env["GEMINI_API_KEY"] = cheie      # doar procesului copil, nu se scrie nicaieri
    print(f"\n===== {NUME_FLUX[flux].upper()} =====", flush=True)
    r = subprocess.run([sys.executable, "-m", "clipbot", "clip", *argumente], env=env)
    if r.returncode:
        raise SystemExit(f"Fluxul {flux} s-a oprit cu eroare (vezi mai sus).")


def _copiaza_sursa(folder: Path) -> None:
    """raw/ si scan/ din fluxul vechi -> fluxul nou (aceeasi misiune), fara output/."""
    for misiune in (folder / "vechi" / "missions").glob("*"):
        tinta = folder / "nou" / "missions" / misiune.name
        for sub in ("raw", "scan"):
            if (misiune / sub).is_dir() and not (tinta / sub).exists():
                shutil.copytree(misiune / sub, tinta / sub)


def _clipuri(folder: Path, flux: str) -> list:
    rez = []
    for jurnal in (folder / flux / "missions").glob("*/output/clipuri.json"):
        recs = json.loads(jurnal.read_text(encoding="utf-8"))
        for n, rec in sorted(recs.items(), key=lambda x: int(x[0])):
            mp4 = jurnal.parent / f"clip_{int(n):02}.mp4"
            if mp4.is_file():
                rez.append({"flux": flux, "fisier": str(mp4.relative_to(folder)),
                            "descriere": rec.get("descriere") or "",
                            "scor_wow": rec.get("scor_wow"), "durata": rec.get("durata"),
                            "titlu_ecran": rec.get("titlu_ecran") or "",
                            "ai_flux": rec.get("ai_flux") or {}})
    return rez


def amesteca(folder: Path, seed: int = None) -> list:
    """Clipurile ambelor fluxuri sub litere A, B, C... in ordine aleatoare (salvata)."""
    toate = _clipuri(folder, "vechi") + _clipuri(folder, "nou")
    random.Random(seed if seed is not None else time.time_ns()).shuffle(toate)
    for i, c in enumerate(toate):
        c["litera"] = chr(ord("A") + i)
    (folder / "comparatie.json").write_text(json.dumps(toate, ensure_ascii=False, indent=2),
                                            encoding="utf-8")
    return toate


def scor(clipuri: list, raspunsuri: dict) -> dict:
    """{flux: {clipuri, as_posta}, favorit: flux|None, verdict: text}."""
    rez = {f: {"clipuri": 0, "as_posta": 0} for f in FLUXURI}
    for c in clipuri:
        rez[c["flux"]]["clipuri"] += 1
        if (raspunsuri.get("posta") or {}).get(c["litera"]) is True:
            rez[c["flux"]]["as_posta"] += 1
    fav = next((c["flux"] for c in clipuri if c["litera"] == raspunsuri.get("favorit")), None)
    v, n = rez["vechi"]["as_posta"], rez["nou"]["as_posta"]
    if n > v:
        verdict = f"Fluxul nou a câștigat: {n} clipuri bune de postat față de {v}."
    elif v > n:
        verdict = f"Fluxul vechi a câștigat: {v} clipuri bune de postat față de {n}."
    else:
        verdict = f"Egal la clipuri bune de postat ({n}–{v})."
    if fav:
        verdict += f" Favoritul tău e din {NUME_FLUX[fav]}."
    return {**rez, "favorit": fav, "verdict": verdict}


class Handler(BaseHTTPRequestHandler):
    folder: Path = None

    def log_message(self, *args):
        pass

    def _trimite(self, cod, corp: bytes, tip: str, extra=()):
        self.send_response(cod)
        self.send_header("Content-Type", tip)
        self.send_header("Content-Length", str(len(corp)))
        self.send_header("Cache-Control", "no-store")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(corp)

    def _json(self, date, cod=200):
        self._trimite(cod, json.dumps(date, ensure_ascii=False).encode("utf-8"),
                      "application/json; charset=utf-8")

    def _date(self):
        clipuri = json.loads((self.folder / "comparatie.json").read_text(encoding="utf-8"))
        rasp_f = self.folder / "raspunsuri.json"
        rasp = json.loads(rasp_f.read_text(encoding="utf-8")) if rasp_f.exists() else {}
        return clipuri, rasp

    def do_GET(self):
        cale = self.path.split("?", 1)[0]
        if cale in ("/", "/index.html"):
            self._trimite(200, PAGINA.read_bytes(), "text/html; charset=utf-8")
        elif cale == "/api/clipuri":
            clipuri, rasp = self._date()
            gata = bool(rasp.get("dezvaluit"))
            # pana la dezvaluire pagina nu primeste nimic care sa spuna fluxul
            vizibil = [{"litera": c["litera"], "descriere": c["descriere"], "durata": c["durata"],
                        **({"flux": c["flux"], "scor_wow": c["scor_wow"], "ai_flux": c["ai_flux"]}
                           if gata else {})} for c in clipuri]
            self._json({"clipuri": vizibil, "raspunsuri": rasp,
                        "scor": scor(clipuri, rasp) if gata else None})
        elif re.fullmatch(r"/video/[A-Z]", cale):
            clipuri, _ = self._date()
            c = next((x for x in clipuri if x["litera"] == cale[-1]), None)
            f = self.folder / c["fisier"] if c else None
            if not f or not f.is_file():
                self._json({"eroare": "lipsă"}, 404)
                return
            self._trimite(200, f.read_bytes(), "video/mp4", [("Accept-Ranges", "none")])
        else:
            self._json({"eroare": "nu există"}, 404)

    def do_POST(self):
        if self.path != "/api/raspunsuri":
            self._json({"eroare": "nu există"}, 404)
            return
        n = int(self.headers.get("Content-Length") or 0)
        try:
            nou = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            self._json({"eroare": "JSON invalid"}, 400)
            return
        clipuri, rasp = self._date()
        litere = {c["litera"] for c in clipuri}
        posta = {k: bool(v) for k, v in (nou.get("posta") or {}).items() if k in litere}
        rasp = {"posta": posta, "favorit": nou.get("favorit") if nou.get("favorit") in litere else None,
                "dezvaluit": bool(nou.get("dezvaluit")) or bool(rasp.get("dezvaluit"))}
        if rasp["dezvaluit"] and (len(posta) < len(litere) or not rasp["favorit"]):
            self._json({"eroare": "Marchează toate clipurile și alege favoritul înainte de scor."}, 400)
            return
        (self.folder / "raspunsuri.json").write_text(json.dumps(rasp, ensure_ascii=False, indent=2),
                                                     encoding="utf-8")
        if rasp["dezvaluit"]:
            print("\n" + scor(clipuri, rasp)["verdict"], flush=True)
        self._json({"ok": True})


def deschide_pagina(folder: Path, port: int = PORT, browser: bool = True) -> None:
    Handler.folder = folder
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}"
    print(f"\nPagina comparației: {url}  (închide fereastra ca să oprești)", flush=True)
    if browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


def ruleaza(sursa: str = None, clipuri: int = 3, durata: str = None, hashtaguri=(),
            persoane=(), reia: str = None, port: int = PORT) -> None:
    if reia:
        folder = Path(reia) if Path(reia).is_dir() else folder_comparatii() / reia
        if not (folder / "comparatie.json").exists():
            raise SystemExit(f"Nu găsesc comparația {folder}.")
        deschide_pagina(folder, port)
        return
    if not sursa:
        raise SystemExit("Dă un link sau un fișier video.")
    from .editor import gemini
    if not gemini.are_cheie():
        print("⚠️ Nu e pusă cheia Gemini: fluxul nou va merge tot pe AI-ul local, deci comparația "
              "nu arată nimic. Pune cheia în Studio (AI → Gemini) și pornește din nou.", flush=True)
        raise SystemExit(1)
    folder = folder_comparatii() / time.strftime("%Y-%m-%d_%H%M%S")
    folder.mkdir(parents=True)
    argumente = [sursa, "--clipuri", str(clipuri)]
    if durata:
        argumente += ["--durata", durata]
    for h in hashtaguri:
        argumente += ["--hashtag", h]
    for p in persoane:
        argumente += ["--persoana", p]
    _ruleaza_flux("vechi", folder, argumente)
    _copiaza_sursa(folder)
    _ruleaza_flux("nou", folder, argumente)
    toate = amesteca(folder)
    print(f"\n{len(toate)} clipuri amestecate (A–{toate[-1]['litera'] if toate else '?'}). "
          f"Comparația e în {folder}", flush=True)
    deschide_pagina(folder, port)
