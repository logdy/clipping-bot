"""python -m web <comandă>
  porneste [--port 8800] [--gazda 127.0.0.1]   site-ul (în producție, în spatele Caddy)
  nod-nou NUME                                  token pentru un nod de procesare (afișat o dată)
  curata                                        șterge clipurile > 30 zile, încărcările uitate
  palnie                                        pâlnia de conversie pe 30 de zile
  copie [--folder DIR]                          copia zilnică a bazei (implicit AURA_DATE/copii)"""
import argparse
from pathlib import Path

from . import curatenie, evenimente, lucrari
from .db import Baza
from .setari import din_mediu


def main() -> None:
    ap = argparse.ArgumentParser(prog="web")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("porneste")
    p.add_argument("--port", type=int, default=8800)
    p.add_argument("--gazda", default="127.0.0.1")
    n = sub.add_parser("nod-nou")
    n.add_argument("nume")
    sub.add_parser("curata")
    sub.add_parser("palnie")
    k = sub.add_parser("copie")
    k.add_argument("--folder", type=Path)
    a = ap.parse_args()
    s = din_mediu()
    if a.cmd == "porneste":
        import uvicorn

        from .app import creeaza
        uvicorn.run(creeaza(s), host=a.gazda, port=a.port, proxy_headers=True,
                    forwarded_allow_ips="127.0.0.1", log_level="info")
        return
    baza = Baza(s.date / "aura.db")
    if a.cmd == "nod-nou":
        print(lucrari.nod_nou(baza, a.nume))
    elif a.cmd == "curata":
        print(curatenie.curata(baza, s))
    elif a.cmd == "palnie":
        for pas, nr in evenimente.palnie(baza):
            print(f"{pas:16} {nr}")
    elif a.cmd == "copie":
        print(baza.copie(a.folder or s.date / "copii"))


if __name__ == "__main__":
    main()
