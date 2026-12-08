"""Comenzi: studio | clip | cauta | import | lista | fetch | make | refa | login | scan |
verifica | evalueaza-transcriere | compara-youtube |
duel-youtube | verdicte"""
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
    c.add_argument("--persoana", action="append", default=[],
                   help="nume pe care titlul/descrierea au voie să-l folosească (se poate repeta)")
    co = sub.add_parser("compara-fluxuri",
                        help="comparație oarbă: fluxul vechi (fără Gemini) vs nou (Gemini) pe "
                             "același video, clipuri amestecate A, B, C...")
    co.add_argument("sursa", nargs="?", help="link sau fișier video")
    co.add_argument("--clipuri", type=int, default=3, help="câte clipuri din fiecare flux (3)")
    co.add_argument("--durata", help="durata clipurilor, de ex. 40-120")
    co.add_argument("--hashtag", action="append", default=[])
    co.add_argument("--persoana", action="append", default=[])
    co.add_argument("--reia", help="redeschide o comparație făcută (numele folderului)")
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
    vf = sub.add_parser("verifica", help="pagina cu cuvintele suspecte din clipuri: asculți și "
                                         "scrii textul corect (set de test pentru transcriere)")
    vf.add_argument("--port", type=int, default=8766)
    vf.add_argument("--prag", type=float, default=0.6,
                    help="cuvintele cu încredere sub prag sunt suspecte (implicit 0.6)")
    vf.add_argument("--misiune", help="doar acest proiect (ID-ul folderului din data/missions)")
    vf.add_argument("--control", type=int, default=1,
                    help="câte fragmente sigure de control pe clip (implicit 1; 0 = fără)")
    vf.add_argument("--alternativa", metavar="MODEL",
                    help="a treia variantă pe pagină, de la alt model Whisper "
                         "(ex. IonGrozea/whisper-large-v3-turbo-ro)")
    vf.add_argument("--fara-browser", action="store_true")
    ev = sub.add_parser("evalueaza-transcriere",
                        help="măsoară modele Whisper pe locurile verificate în pagina „verifica”")
    ev.add_argument("--model", action="append", default=[],
                    help="model de măsurat (se poate repeta); implicit large-v3-turbo")
    ev.add_argument("--fara-context", action="store_true",
                    help="fără textul de dinainte în prompt (implicit e pus, ca în bot)")
    ev.add_argument("--audio-context", action="store_true",
                    help="transcrie și secundele din jur, apoi păstrează doar fereastra")
    ev.add_argument("--beam", type=int, default=5)
    ev.add_argument("--cpu", action="store_true", help="forțează procesorul (fără placa video)")
    cy = sub.add_parser("compara-youtube",
                        help="verdict automat: care model Whisper scrie mai aproape de YouTube")
    cy.add_argument("--model", action="append", default=[],
                    help="implicit: large-v3-turbo și IonGrozea/whisper-large-v3-turbo-ro")
    cy.add_argument("--fara-context", action="store_true")
    cy.add_argument("--beam", type=int, default=5)
    cy.add_argument("--cpu", action="store_true")
    dy = sub.add_parser("duel-youtube",
                        help="asculți și alegi: textul botului sau combinat cu subtitrarea YouTube")
    dy.add_argument("--port", type=int, default=8766)
    dy.add_argument("--prag", type=float, help="cuvintele cu încredere sub prag se pot lua de "
                                                "la YouTube (implicit 0.6)")
    dy.add_argument("--fara-browser", action="store_true")
    sub.add_parser("verdicte", help="ce spun verdictele tale din Studio (✅/❌/✂️): câte clipuri "
                                    "sunt gata de dublaj și unde se pierd cele bune")
    for nume in ("login", "scan"):
        sub.add_parser(nume).add_argument("platforma")
    args = ap.parse_args()

    if args.cmd == "studio":
        from .studio.server import porneste_server
        porneste_server(port=args.port, deschide_browser=not args.fara_browser)
        return
    if args.cmd == "verifica":
        from .verificare import server
        server.porneste(args.port, not args.fara_browser, args.prag, args.misiune, args.control,
                        args.alternativa)
        return
    if args.cmd == "evalueaza-transcriere":
        from .verificare import evaluare
        evaluare.evalueaza(args.model or ["large-v3-turbo"], context=not args.fara_context,
                           beam=args.beam, audio_context=args.audio_context,
                           dispozitiv="cpu" if args.cpu else None)
        return
    if args.cmd == "verdicte":
        from . import verdicte
        print(verdicte.text_rezumat(verdicte.rezumat_tot()))
        return
    if args.cmd == "duel-youtube":
        from .verificare import server
        server.porneste_duel(args.port, not args.fara_browser, args.prag)
        return
    if args.cmd == "compara-youtube":
        from .verificare import evaluare
        evaluare.compara_youtube(
            args.model or ["large-v3-turbo", "IonGrozea/whisper-large-v3-turbo-ro"],
            context=not args.fara_context, beam=args.beam, dispozitiv="cpu" if args.cpu else None)
        return
    if args.cmd == "cauta":
        from .fetcher import scan
        for k, r in enumerate(scan.cauta(args.text, args.n), 1):
            d = int(r["durata"] or 0)
            durata = f"{d // 3600}:{d // 60 % 60:02}:{d % 60:02}" if r["durata"] else "?"
            print(f"{k}. {r['titlu']}\n   {r['canal']} | {durata} | "
                  f"{r['vizualizari'] or '?'} vizualizări\n   {r['url']}")
        return
    if args.cmd == "compara-fluxuri":
        from . import comparatie
        comparatie.ruleaza(args.sursa, args.clipuri, args.durata, args.hashtag, args.persoana,
                           reia=args.reia)
        return
    if args.cmd == "clip":
        from . import liber
        from .comun import EroareClip
        from .editor import proces
        from .fetcher import download
        try:
            mid, link = liber.pregateste(args.sursa, args.limba, args.tema, args.durata,
                                         args.hashtag, args.incadrare, args.fara_filtre,
                                         persoane=args.persoana)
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
