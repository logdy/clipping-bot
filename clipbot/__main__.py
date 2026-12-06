"""Comenzi: studio | clip | cauta | import | lista | fetch | make | refa | login | scan"""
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
    st = sub.add_parser("studio", help="pornește site-ul local AuraClipping Studio")
    st.add_argument("--port", type=int, default=8765, help="portul local (implicit 8765)")
    st.add_argument("--fara-browser", action="store_true", help="nu deschide automat browserul")
    c = sub.add_parser("clip", help="clipuri din orice link, fișier video sau căutare")
    c.add_argument("sursa", help="link (YouTube, TikTok, Instagram, Twitch, Kick, X...), "
                                 "cale către un fișier video sau text de căutat pe YouTube")
    c.add_argument("--clipuri", type=int, help="câte clipuri (implicit din config/editor.toml)")
    c.add_argument("--limba", default="auto", help="auto (implicit), ro, en, es, ...")
    c.add_argument("--tema", default="auto",
                   choices=["auto", "general", "business", "gaming", "sport"])
    c.add_argument("--durata", help="durata clipurilor în secunde, de ex. 20-45")
    c.add_argument("--hashtag", action="append", default=[], help="hashtag obligatoriu")
    c.add_argument("--incadrare", default="auto",
                   choices=["auto", "split2", "fata", "stream", "intreg"])
    c.add_argument("--fara-filtre", action="store_true",
                   help="nu exclude politica, religia, jocurile de noroc și reclamele")
    ca = sub.add_parser("cauta", help="caută pe YouTube și arată linkurile")
    ca.add_argument("text")
    ca.add_argument("-n", type=int, default=8)
    i = sub.add_parser("import", help="importă pagini salvate (.html sau .txt)")
    i.add_argument("fisiere", nargs="*", type=Path)
    i.add_argument("--platforma", default="farmos")
    sub.add_parser("lista", help="arată misiunile salvate")
    f = sub.add_parser("fetch", help="descarcă un material al misiunii în raw/")
    f.add_argument("misiune")
    f.add_argument("sursa", help="link (YouTube, Instagram...) sau cale către un fișier video")
    f.add_argument("--inaltime", type=int, default=None,
                   help="calitatea maximă descărcată (implicit [video] sursa_max = 2160)")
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

    if args.cmd == "studio":
        from .studio.server import porneste_server
        porneste_server(port=args.port, deschide_browser=not args.fara_browser)
        return
    if args.cmd == "cauta":
        from .fetcher import scan
        for k, r in enumerate(scan.cauta(args.text, args.n), 1):
            d = int(r["durata"] or 0)
            durata = f"{d // 3600}:{d // 60 % 60:02}:{d % 60:02}" if r["durata"] else "?"
            print(f"{k}. {r['titlu']}\n   {r['canal']} | {durata} | "
                  f"{r['vizualizari'] or '?'} vizualizări\n   {r['url']}")
        return
    if args.cmd == "clip":
        from . import liber
        from .comun import EroareClip
        from .editor import proces
        from .fetcher import download
        try:
            mid, link = liber.pregateste(args.sursa, args.limba, args.tema, args.durata,
                                         args.hashtag, args.incadrare, args.fara_filtre)
            raport = proces.fa_clipuri(mid, args.clipuri, link)
        except (EroareClip, download.EroareFetch, ValueError) as e:
            sys.exit(f"Eroare: {e}")
        print("\n" + raport.read_text(encoding="utf-8"))
        print(f"Clipurile sunt în: {raport.parent}")
        return
    if args.cmd == "lista":
        for d in store.toate():
            afiseaza(d)
        return
    if args.cmd == "import":
        inbox = store.DATA / "inbox"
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
