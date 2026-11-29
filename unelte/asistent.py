"""Asistent pentru folosirea zilnica (pornit din 2_FA_CLIPURI.bat):
1) clipuri din orice link, fisier video sau cautare pe YouTube;
2) misiuni Farmos: importa paginile salvate, descarca materialul, face clipurile.
Un fisier video tras peste 2_FA_CLIPURI.bat porneste direct varianta 1."""
import json
import os
import sys
from pathlib import Path

RADACINA = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RADACINA))
os.chdir(RADACINA)

from clipbot import store  # noqa: E402
from clipbot.comun import EroareClip  # noqa: E402
from clipbot.fetcher import download  # noqa: E402
from clipbot.scout.pagina import din_fisier  # noqa: E402
from clipbot.scout.parser import parseaza  # noqa: E402


class _Tee:
    """Scrie tot ce apare pe ecran si in data/jurnal_clipuri.txt."""
    def __init__(self, flux, cale):
        self.flux, self.f = flux, open(cale, "a", encoding="utf-8")

    def write(self, text):
        self.flux.write(text)
        self.f.write(text)
        self.f.flush()

    def flush(self):
        self.flux.flush()


def intreaba(text: str, implicit: str = "") -> str:
    r = input(f"{text}{f' [{implicit}]' if implicit else ''}: ").strip().strip('"')
    return r or implicit


def importa_inbox() -> None:
    inbox = RADACINA / "data" / "inbox"
    for f in sorted(inbox.glob("*")):
        if f.suffix.lower() not in {".html", ".htm", ".txt"}:
            continue
        try:
            linii, linkuri = din_fisier(f)
            m = parseaza(linii, linkuri, "farmos", str(f))
        except (OSError, ValueError) as e:
            print(f"  Nu pot citi {f.name}: {e}")
            continue
        store.salveaza(m)
        print(f"  Misiune: {m.titlu}  ({m.eur_la_1000} €/1000, buget rămas {m.buget_ramas} €)")


def _deschide(raport) -> None:
    print("\n" + raport.read_text(encoding="utf-8"))
    if os.name == "nt":
        os.startfile(raport.parent)


def orice_sursa(sursa: str = "") -> int:
    from clipbot import liber
    from clipbot.editor import proces
    from clipbot.fetcher import scan
    print("\n== Clipuri din orice sursă ==")
    if not sursa:
        print("Merge cu: link YouTube, TikTok, Instagram, Twitch, Kick, X, Facebook...,")
        print("un fișier video (îl poți trage în fereastră) sau un text de căutat pe YouTube.")
        sursa = intreaba("Link, fișier sau căutare")
    if not sursa:
        print("Nu ai scris nimic.")
        return 1
    if not liber.e_link(sursa) and not Path(sursa).is_file():
        print(f"\nCaut pe YouTube «{sursa}»...")
        rezultate = scan.cauta(sursa, 8)
        if not rezultate:
            print("Nu am găsit nimic.")
            return 1
        for k, r in enumerate(rezultate, 1):
            d = int(r["durata"] or 0)
            print(f"  {k}. {r['titlu']}\n     {r['canal']} | "
                  f"{d // 3600}:{d // 60 % 60:02}:{d % 60:02}")
        sursa = rezultate[int(intreaba("Alege videoul", "1")) - 1]["url"]
    numar = int(intreaba("\nCâte clipuri fac", "3"))
    durata = intreaba("Durata clipurilor în secunde, de ex. 20-45 (Enter = automat)")
    tag = intreaba("Hashtag obligatoriu (Enter dacă nu e cazul)")
    print("   La prima rulare se descarcă modelul Whisper (~1,6 GB), o singură dată.\n")
    try:
        mid, link = liber.pregateste(sursa, durata=durata or None, hashtaguri=[tag] if tag else [])
        _deschide(proces.fa_clipuri(mid, numar, link))
    except (EroareClip, download.EroareFetch, ValueError) as e:
        print("EROARE:", e)
        return 1
    return 0


def misiune_farmos() -> int:
    print("\n== Misiune Farmos ==\n1. Citesc misiunile din data\\inbox")
    importa_inbox()
    misiuni = [d for d in store.toate() if d.get("platforma") != "liber"]
    if not misiuni:
        print("Nu am nicio misiune. Salvează pagina misiunii (Ctrl+S) în data\\inbox.")
        return 1
    for i, d in enumerate(misiuni, 1):
        print(f"   {i}. {d['titlu']}")
    ales = misiuni[int(intreaba("Alege misiunea", "1")) - 1]
    mid = ales["id"]

    d = json.loads((store.MISIUNI / mid / "mission.json").read_text(encoding="utf-8"))
    cu_link = [x for x in d.get("materiale", []) if x.get("url")]
    print("\n2. Material (botul scanează rapid tot materialul și descarcă doar momentele alese)")
    implicit = cu_link[-1]["titlu"][:60] if cu_link else ""
    link = intreaba("Lipește linkul unui material din lista campaniei"
                    + (f" sau Enter pentru «{implicit}»" if implicit else ""))
    if not link and not cu_link and not any(x.get("fisier") for x in d.get("materiale", [])):
        print("Am nevoie de un link.")
        return 1

    numar = int(intreaba("\n3. Câte clipuri fac", "3"))
    print("   La prima rulare se descarcă modelul Whisper (~1,6 GB), o singură dată.\n")
    from clipbot.editor import proces
    try:
        _deschide(proces.fa_clipuri(mid, numar, link or None))
    except (EroareClip, download.EroareFetch) as e:
        print("EROARE:", e)
        return 1
    return 0


def main() -> int:
    import time
    for flux in (sys.stdout, sys.stderr):
        if hasattr(flux, "reconfigure"):
            flux.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout = _Tee(sys.stdout, RADACINA / "data" / "jurnal_clipuri.txt")
    sys.stderr = _Tee(sys.stderr, RADACINA / "data" / "jurnal_clipuri.txt")
    print(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} =====")
    print("== Clipping bot ==")
    if len(sys.argv) > 1:                      # fisier tras peste .bat
        return orice_sursa(" ".join(sys.argv[1:]).strip('"'))
    print("  1. Clipuri din orice link, fișier video sau căutare")
    print("  2. Misiune Farmos (pagina salvată în data\\inbox)")
    return orice_sursa() if intreaba("Alege", "1") != "2" else misiune_farmos()


def _ruleaza() -> int:
    try:
        return main()
    except KeyboardInterrupt:
        return 1
    except Exception:
        import traceback
        traceback.print_exc()
        return 2


if __name__ == "__main__":
    sys.exit(_ruleaza())
