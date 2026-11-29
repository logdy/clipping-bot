"""Comenzi: import | lista | fetch | make | refa | login | scan"""
import argparse
import sys
from pathlib import Path

from . import store
from .scout.pagina import din_fisier
from .scout.parser import parseaza


def afiseaza(d: dict) -> None:
    print(f"\n{d['titlu']}  [{d['id']}]")
    print(f"  tarif: {d['eur_la_1000']} €/1000 | buget rămas: {d['buget_ramas']} €")
    print(f"  views eligibile: {d['views_min']} - {d['views_max']}")
    print(f"  durată: {d['durata_min']}-{d['durata_max']} s | rețele: {', '.join(d['retele'])}")
    print(f"  cerințe: {len(d['cerinte'])} | materiale: {len(d['materiale'])}")
    for a in d["avertismente"]:
        print("  ATENȚIE:", a)


def main() -> None:
    for flux in (sys.stdout, sys.stderr):
        if hasattr(flux, "reconfigure"):
            flux.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="clipbot")
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("import", help="importă pagini salvate (.html sau .txt)")
    i.add_argument("fisiere", nargs="*", type=Path)
    i.add_argument("--platforma", default="farmos")
    sub.add_parser("lista", help="arată misiunile salvate")
    f = sub.add_parser("fetch", help="descarcă un material al misiunii în raw/")
    f.add_argument("misiune")
    f.add_argument("sursa", help="link (YouTube, Instagram...) sau cale către un fișier video")
    f.add_argument("--inaltime", type=int, default=1080)
    mk = sub.add_parser("make", help="face clipurile, descrierile și hashtagurile")
    mk.add_argument("misiune")
    mk.add_argument("--clipuri", type=int, help="câte clipuri (implicit din config/editor.toml)")
    mk.add_argument("--link", help="link către un material din lista campaniei")
    rf = sub.add_parser("refa", help="refă un clip după corectarea subtitrării")
    rf.add_argument("misiune")
    rf.add_argument("numar", type=int)
    for nume in ("login", "scan"):
        sub.add_parser(nume).add_argument("platforma")
    args = ap.parse_args()

    if args.cmd == "lista":
        for d in store.toate():
            afiseaza(d)
        return
    if args.cmd == "import":
        inbox = store.RADACINA / "data" / "inbox"
        fisiere = args.fisiere or sorted(
            p for p in inbox.glob("*") if p.suffix.lower() in {".html", ".htm", ".txt"})
        if not fisiere:
            sys.exit(f"Nu am ce importa. Pune pagina salvată în {inbox}")
        esec = False
        for f in fisiere:
            try:
                linii, linkuri = din_fisier(f)
                m = parseaza(linii, linkuri, args.platforma, str(f))
            except (OSError, ValueError) as e:
                print(f"{f}: {e}")
                esec = True
                continue
            store.salveaza(m)
            afiseaza(m.ca_dict())
        sys.exit(1 if esec else 0)

    if args.cmd == "fetch":
        from .fetcher import download
        try:
            if Path(args.sursa).exists():
                rez = download.copiaza(args.misiune, Path(args.sursa))
            else:
                rez = download.descarca(args.misiune, args.sursa, args.inaltime)
        except download.EroareFetch as e:
            sys.exit(f"Eroare: {e}")
        print(f"Salvat: {rez}")
        return

    if args.cmd in ("make", "refa"):
        from .comun import EroareClip
        from .editor import proces
        from .fetcher import download
        try:
            raport = (proces.fa_clipuri(args.misiune, args.clipuri, args.link) if args.cmd == "make"
                      else proces.refa(args.misiune, args.numar))
        except (EroareClip, download.EroareFetch) as e:
            sys.exit(f"Eroare: {e}")
        print("\n" + raport.read_text(encoding="utf-8"))
        print(f"Clipurile sunt în: {raport.parent}")
        return

    from .scout import web
    try:
        if args.cmd == "login":
            web.login(args.platforma)
        else:
            for m in web.scaneaza(args.platforma):
                store.salveaza(m)
                afiseaza(m.ca_dict())
    except web.Refuz as e:
        sys.exit(f"Oprit: {e}")


if __name__ == "__main__":
    main()
