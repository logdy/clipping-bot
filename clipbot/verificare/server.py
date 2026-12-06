"""Pagina locala de verificare: http://127.0.0.1:8766 (doar pe acest calculator).
Arata fiecare loc suspect, reda sunetul lui si salveaza textul corect in
data/verificare_transcriere/raspunsuri.json."""
import json
import re
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import cauta

PAGINA = Path(__file__).with_name("pagina.html")
PAGINA_DUEL = Path(__file__).with_name("duel.html")
_SCRIERE = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _trimite(self, cod: int, corp: bytes, tip: str) -> None:
        self.send_response(cod)
        self.send_header("Content-Type", tip)
        self.send_header("Content-Length", str(len(corp)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corp)

    def _json(self, date, cod: int = 200) -> None:
        self._trimite(cod, json.dumps(date, ensure_ascii=False).encode("utf-8"),
                      "application/json; charset=utf-8")

    def do_GET(self):
        cale = self.path.split("?", 1)[0]
        folder = cauta.folder_set()
        if cale in ("/", "/index.html"):
            self._trimite(200, PAGINA.read_bytes(), "text/html; charset=utf-8")
        elif cale == "/duel":
            self._trimite(200, PAGINA_DUEL.read_bytes(), "text/html; charset=utf-8")
        elif cale == "/api/duel":
            self._json({"duel": cauta._citeste(folder / "duel.json", []) or [],
                        "raspunsuri": cauta._citeste(folder / "duel_raspunsuri.json", {}) or {}})
        elif cale == "/api/itemi":
            self._json({"itemi": cauta._citeste(folder / "itemi.json", []) or [],
                        "raspunsuri": cauta._citeste(folder / "raspunsuri.json", {}) or {}})
        elif re.fullmatch(r"/audio/[\w.~-]+\.wav", cale):
            f = folder / "audio" / cale.rsplit("/", 1)[1]
            if f.is_file():
                self._trimite(200, f.read_bytes(), "audio/wav")
            else:
                self._json({"eroare": "lipsă"}, 404)
        else:
            self._json({"eroare": "nu există"}, 404)

    def do_POST(self):
        if self.path == "/api/duel":
            self._alegere_duel()
            return
        if self.path != "/api/raspuns":
            self._json({"eroare": "nu există"}, 404)
            return
        try:
            date = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            id_item = str(date["id"])
        except (ValueError, KeyError):
            self._json({"eroare": "cerere greșită"}, 400)
            return
        raspuns = None if date.get("sterge") else {
            "text": str(date.get("text") or "").strip(), "ales": str(date.get("ales") or "manual")}
        with _SCRIERE:
            toate = cauta.salveaza_raspuns(id_item, raspuns)
        self._json({"ok": True, "verificate": len(toate)})


    def _alegere_duel(self):
        from . import combinare
        try:
            date = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            id_item, ales = str(date["id"]), date.get("ales")
        except (ValueError, KeyError):
            self._json({"eroare": "cerere greșită"}, 400)
            return
        if ales not in ("A", "B", "0", None):
            self._json({"eroare": "alegere necunoscută"}, 400)
            return
        with _SCRIERE:
            r = combinare.salveaza_alegere(id_item, ales)
        print(f"   {combinare.rezumat_text(r)}", flush=True)
        self._json({"ok": True, **r})


def _serveste(port: int, cale: str, deschide: bool, la_final=None) -> None:
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}{cale}"
    print(f"\nPagina: {url}\n(lasă fereastra asta deschisă; Ctrl+C sau închiderea ei oprește "
          "pagina)", flush=True)
    if deschide:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        if la_final:
            la_final()


def porneste_duel(port: int = 8766, deschide: bool = True, prag: float = None) -> None:
    from . import combinare
    print("Pregătesc duelul: unde ar schimba ceva combinația cu subtitrarea YouTube...", flush=True)
    st = combinare.pregateste_duel(prag if prag is not None else combinare.PRAG)
    print(f"   {st['locuri']} bucăți găsite de verificare; combinația schimbă textul în "
          f"{st['duel']} dintre ele.")
    if st["fara_youtube"]:
        print(f"   {st['fara_youtube']} bucăți fără subtitrare YouTube pe acest calculator (sărite).")
    r = combinare.scor_duel()
    if r["facute"]:
        print(f"   deja: {combinare.rezumat_text(r)}")

    def la_final():
        r = combinare.scor_duel()
        print(f"\nREZULTAT: {combinare.rezumat_text(r)}")
        print(f"(salvat și în {combinare.scrie_rezultat()})")
    _serveste(port, "/duel", deschide, la_final)


def adauga_alternativa(model: str, progres=print) -> None:
    """Textul unui al doilea model pentru locurile neverificate, ca a treia varianta pe pagina."""
    from . import evaluare
    folder = cauta.folder_set()
    itemi = cauta._citeste(folder / "itemi.json", []) or []
    raspunsuri = cauta._citeste(folder / "raspunsuri.json", {}) or {}
    de_facut = [x for x in itemi if x["id"] not in raspunsuri
                and (x.get("alternativa") or {}).get("model") != model]
    if not de_facut:
        return
    progres(f"Transcriu {len(de_facut)} locuri și cu {model} (a treia variantă)...")
    texte = evaluare.transcrie_itemi(de_facut, model, progres=progres)
    for x, t in zip(de_facut, texte):
        x["alternativa"] = {"model": model, "text": t}
    cauta._scrie(folder / "itemi.json", itemi)


def porneste(port: int = 8766, deschide: bool = True, prag: float = cauta.PRAG,
             misiune: str = None, control: int = 1, alternativa: str = None) -> None:
    print("Caut cuvintele suspecte în toate clipurile...", flush=True)
    st = cauta.actualizeaza_set(prag=prag, misiune=misiune, control=control)
    print(f"   {st['clipuri']} clipuri din {st['misiuni']} proiecte, {st['cuvinte']} cuvinte; "
          f"subtitrare YouTube găsită pentru {st['cu_youtube']} clipuri.")
    if st["fara_mp4"]:
        print(f"   {st['fara_mp4']} clipuri fără MP4 pe acest calculator (sărite).")
    print(f"   {st['locuri']} locuri de verificat, {st['verificate']} deja verificate.")
    if alternativa:
        adauga_alternativa(alternativa)
    print(f"Răspunsurile se salvează pe loc în {cauta.folder_set() / 'raspunsuri.json'}")
    _serveste(port, "/", deschide)
