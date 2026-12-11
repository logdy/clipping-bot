"""axe-core (WCAG 2.1 AA) pe paginile publice și pe cele cu cont: panou, lucrare cu clipuri,
paywall, plată. Cere serverul tests_web.e2e.server_e2e și axe.min.js (npm i axe-core):

    python -m tests_web.e2e.accesibilitate --date DIR --axe node_modules/axe-core/axe.min.js
"""
import argparse
import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

from tests_web.e2e.flux_browser import LINK_OK, LINK_PAYWALL, asteapta_stare, intra, lanseaza, lucrare_noua


def verifica(page, axe: str) -> list:
    page.add_script_tag(path=axe)
    rez = page.evaluate("""() => axe.run(document, {runOnly: {type: 'tag',
        values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'best-practice']}})""")
    return [{"regula": v["id"], "impact": v["impact"], "noduri": [n["html"][:120] for n in v["nodes"][:3]]}
            for v in rez["violations"]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8800")
    ap.add_argument("--date", required=True)
    ap.add_argument("--axe", required=True)
    ap.add_argument("--iesire", required=True)
    a = ap.parse_args()
    raport = {}
    with sync_playwright() as p:
        br = lanseaza(p)
        for nume, vp in (("desktop", {"width": 1440, "height": 900}), ("mobil", {"width": 390, "height": 844})):
            # bypass_csp doar ca să putem injecta axe; fluxurile normale rulează cu CSP
            ctx = br.new_context(base_url=a.url, viewport=vp, bypass_csp=True)
            page = ctx.new_page()
            for cale in ("/", "/preturi", "/intra", "/termeni", "/confidentialitate", "/retur"):
                page.goto(cale)
                raport[f"{nume} {cale}"] = verifica(page, a.axe)
            page.goto("/intra")
            # cont nou la fiecare rulare: un cont gratuit are o singură lucrare activă
            intra(page, Path(a.date), f"axe-{nume}-{int(time.time())}@exemplu.ro")
            raport[f"{nume} /panou"] = verifica(page, a.axe)
            lucrare_noua(page, LINK_OK)
            asteapta_stare(page, "Gata")
            raport[f"{nume} lucrare gata"] = verifica(page, a.axe)
            lucrare_noua(page, LINK_PAYWALL)
            page.wait_for_selector("form[data-plata]", timeout=30000)
            raport[f"{nume} paywall"] = verifica(page, a.axe)
            page.goto("/preturi")
            page.click("[data-alege-plan=pro]")
            raport[f"{nume} confirmare plan"] = verifica(page, a.axe)
            ctx.close()
        br.close()
    Path(a.iesire).write_text(json.dumps(raport, indent=2, ensure_ascii=False), encoding="utf-8")
    probleme = {k: v for k, v in raport.items() if v}
    print(json.dumps(probleme or {"pagini_verificate": len(raport), "incalcari": 0}, indent=2,
                     ensure_ascii=False))
    raise SystemExit(1 if probleme else 0)


if __name__ == "__main__":
    main()
