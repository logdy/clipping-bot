"""Fluxurile critice într-un browser adevărat (Chromium), pe desktop și pe telefon:
vizită -> cont (cod pe email) -> lucrare -> clipuri -> paywall -> plată -> minute -> abonament.

Cere serverul pornit cu tests_web.e2e.server_e2e (nod fals, Stripe simulat):
    python -m tests_web.e2e.flux_browser --date DIR --url http://127.0.0.1:8800 --iesire DIR_CAPTURI

Pe fiecare pagină: zero erori în consolă, zero cereri eșuate (în afară de cele așteptate:
401 la /api/eveniment fără cont etc.), fără depășire orizontală. Raportul: raport.json.
"""
import argparse
import json
import os
import re
import subprocess
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

LINK_OK = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
LINK_PAYWALL = "https://www.youtube.com/watch?v=PAYWALL0001"     # 75 min în serverul de test


class Martor:
    """Adună erorile de consolă și de rețea ale unei pagini."""

    def __init__(self, page, nume):
        self.nume, self.erori = nume, []
        page.on("console", lambda m: m.type in ("error", "warning") and self.erori.append(
            f"consola {m.type}: {m.text} ({(m.location or {}).get('url', '')})"))
        page.on("pageerror", lambda e: self.erori.append(f"js: {e}"))
        page.on("requestfailed", lambda r: not _asteptat(r.url, r.failure) and self.erori.append(
            f"retea: {r.url} {r.failure} (pe pagina {page.url})"))
        page.on("response", lambda r: r.status >= 400 and not _asteptat(r.url, r.status)
                and self.erori.append(f"http {r.status}: {r.url}"))


def _asteptat(url, motiv) -> bool:
    # descărcarea clipului (atașament) e întreruptă de browser intenționat; evenimentele de
    # pâlnie pleacă cu keepalive chiar când pagina se schimbă (serverul le primește, verificat
    # în tabelul evenimente), dar Playwright le raportează ca întrerupte; pagina lucrării se
    # reîncarcă singură când se schimbă starea (cu nodul fals, la o secundă după sosire), iar
    # browserul abandonează iconița pe care o cerea pentru pagina veche
    abandon = isinstance(motiv, str) and "ERR_ABORTED" in motiv
    return "descarca=1" in url or (abandon and (".mp4" in url or url.endswith("/api/eveniment")
                                                or "/static/favicon.svg" in url))


def cod_din_email(date: Path, email: str) -> str:
    for _ in range(50):
        cale = date / "site" / "emailuri.log"
        if cale.exists():
            for linie in reversed(cale.read_text(encoding="utf-8").splitlines()):
                d = json.loads(linie)
                if d["catre"] == email and "cod" in d["subiect"].lower():
                    return re.search(r"\b(\d{6})\b", d["text"]).group(1)
        time.sleep(0.1)
    raise AssertionError(f"niciun cod pentru {email}")


def verifica_pagina(page, raport, eticheta, captura: Path):
    # pe telefon emulat, Chrome lărgește fereastra după conținut: comparăm cu lățimea ecranului
    latime = page.evaluate("""() => {
        const taiat = e => { for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) {
            if (['auto', 'scroll', 'hidden', 'clip'].includes(getComputedStyle(p).overflowX)) return true; }
          return false; };
        const vizibile = [...document.querySelectorAll('body *')].filter(e => e.checkVisibility() && !taiat(e));
        return [Math.max(document.documentElement.scrollWidth,
                         ...vizibile.map(e => Math.round(e.getBoundingClientRect().right))), window.innerWidth];
    }""")
    latime[1] = min(latime[1], page.viewport_size["width"])
    if latime[0] > latime[1] + 1:
        raport["probleme"].append(f"{eticheta}: depășire orizontală {latime[0]} > {latime[1]}")
    fara_nume = page.evaluate("""() => [...document.querySelectorAll('button, a[href], input, select')]
        .filter(e => e.checkVisibility())
        .filter(e => {
          const t = (e.innerText || e.value || e.getAttribute('aria-label') || '').trim();
          const l = e.id && document.querySelector(`label[for="${e.id}"]`);
          return !t && !l && !e.closest('label') && e.type !== 'hidden';
        }).map(e => e.outerHTML.slice(0, 80))""")
    if fara_nume:
        raport["probleme"].append(f"{eticheta}: elemente fără nume: {fara_nume}")
    page.screenshot(path=str(captura), full_page=True)
    raport["capturi"].append(captura.name)


def lcp(page) -> float:
    return page.evaluate("""() => new Promise(r => {
        new PerformanceObserver(l => { const e = l.getEntries(); r(e[e.length - 1].startTime); })
          .observe({type: 'largest-contentful-paint', buffered: true});
        setTimeout(() => r(-1), 3000);
    })""")


def intra(page, date, email, de_pe_acasa=True):
    """Din formularul de pe prima pagină (sau /intra) până în panou. Întoarce secundele."""
    t = time.monotonic()
    form = page.locator("form[data-intrare]").first
    form.locator("input[type=email]").fill(email)
    form.locator("[data-pas=email] button[type=submit]").click()
    expect(form.locator("[data-pas=cod]")).to_be_visible()
    form.locator("input[name=cod]").fill(cod_din_email(date, email))   # trimis singur la 6 cifre
    page.wait_for_url(re.compile(r"/panou"))
    return round(time.monotonic() - t, 2)


def sold(page) -> int:
    page.goto("/panou")
    return int(page.locator(".bara-sold .cifra").inner_text())


def lucrare_noua(page, link, clipuri="3"):
    page.goto("/panou")
    page.fill("#link", link)
    page.select_option("#clipuri", clipuri)
    page.click("form[data-lucrare-noua] button[type=submit]")
    page.wait_for_url(re.compile(r"/lucrare/"))
    return page.url.rsplit("/", 1)[1]


def asteapta_stare(page, text, secunde=60):
    expect(page.locator("[data-stare-text]")).to_have_text(text, timeout=secunde * 1000)


def plateste_pe_stripe(page, raport, iesire, eticheta):
    page.wait_for_url(re.compile(r"/_test/stripe/cs_"))
    verifica_pagina(page, raport, f"{eticheta} stripe", iesire / f"{eticheta}_stripe.png")
    page.click("#plateste")
    page.wait_for_url(re.compile(r"/plata/gata"))


def lanseaza(p):
    """Chromium-ul Playwright; dacă versiunea pachetului nu are browserul ei, cel din sistem."""
    try:
        return p.chromium.launch()
    except Exception:
        cale = os.environ.get("E2E_CHROMIUM", "/opt/pw-browsers/chromium")
        return p.chromium.launch(executable_path=cale, args=["--no-sandbox"])


def flux_desktop(p, url, date, iesire, raport):
    br = lanseaza(p)
    ctx = br.new_context(base_url=url, viewport={"width": 1440, "height": 900}, accept_downloads=True)
    ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=url)
    page = ctx.new_page()
    m = Martor(page, "desktop")
    r = raport["desktop"] = {"probleme": [], "capturi": [], "pasi": {}}

    page.goto("/")
    r["pasi"]["lcp_acasa_ms"] = round(lcp(page))
    verifica_pagina(page, r, "acasă", iesire / "d01_acasa.png")
    # cont nou din formularul de pe prima pagină
    r["pasi"]["secunde_pana_in_panou"] = intra(page, date, "desktop@exemplu.ro")
    verifica_pagina(page, r, "panou gol", iesire / "d02_panou_gol.png")
    assert sold(page) == 60, "minutele gratuite"

    # prima lucrare: 20 min, în minutele gratuite
    t = time.monotonic()
    lucrare_noua(page, LINK_OK)
    verifica_pagina(page, r, "lucrare în curs", iesire / "d03_lucrare_in_curs.png")
    asteapta_stare(page, "Gata")
    r["pasi"]["secunde_pana_la_clipuri"] = round(time.monotonic() - t, 1)
    expect(page.locator(".clip-card")).to_have_count(3)
    page.wait_for_function("() => [...document.querySelectorAll('video')].every(v => v.readyState >= 1)",
                           timeout=15000)
    verifica_pagina(page, r, "clipuri gata", iesire / "d04_clipuri_gata.png")
    with page.expect_download() as d:
        page.locator(".clip-card a", has_text="Descarcă").first.click()
    r["pasi"]["descarcare"] = d.value.suggested_filename
    page.locator("[data-copiaza]").first.click()
    r["pasi"]["clipboard"] = page.evaluate("() => navigator.clipboard.readText()")[:40]
    assert sold(page) == 40

    # paywall: 75 min cu 40 rămase
    lucrare_noua(page, LINK_PAYWALL)
    paywall = page.locator("form[data-plata]")
    expect(paywall).to_be_visible(timeout=30000)
    assert page.locator("input[name=plan][value=pachet]").is_checked(), "planul care ajunge e preselectat"
    verifica_pagina(page, r, "paywall", iesire / "d05_paywall.png")
    clicuri = 0
    paywall.locator("input[name=acord]").check()
    clicuri += 1
    paywall.locator("button[type=submit]").click()
    clicuri += 1
    plateste_pe_stripe(page, r, iesire, "d06")
    clicuri += 1
    r["pasi"]["clicuri_de_la_paywall_la_plata"] = clicuri
    verifica_pagina(page, r, "plată primită", iesire / "d07_plata_gata.png")
    expect(page.locator("main")).to_contain_text("+120 min")
    page.goto(page.url)              # reîncărcarea paginii de succes nu dă minutele de două ori
    time.sleep(2)                    # și notificarea Stripe (vine după 1,5 s) nici ea
    page.goto("/panou")
    page.locator(".lista-lucrari a").first.click()
    asteapta_stare(page, "Gata")
    r["pasi"]["sold_dupa_pachet"] = sold(page)
    assert r["pasi"]["sold_dupa_pachet"] == 40 + 120 - 75

    # abonament din pagina de prețuri
    page.goto("/preturi")
    verifica_pagina(page, r, "prețuri", iesire / "d08_preturi.png")
    page.click("[data-alege-plan=pro]")
    conf = page.locator("#confirmare-plata")
    expect(conf).to_be_visible()
    expect(conf.locator("input[name=plan][value=pro]")).to_be_checked()
    conf.locator("input[name=acord]").check()
    conf.locator("button[type=submit]").click()
    plateste_pe_stripe(page, r, iesire, "d09")
    r["pasi"]["sold_dupa_pro"] = sold(page)
    assert r["pasi"]["sold_dupa_pro"] == 85 + 1000
    expect(page.locator(".bara-sold")).to_contain_text("Abonament Pro")
    verifica_pagina(page, r, "panou cu abonament", iesire / "d10_panou_pro.png")
    # fișier încărcat din calculator (bara de încărcare + nodul îl preia de pe site)
    video = iesire / "de_incarcat.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=640x360:d=3",
                    "-f", "lavfi", "-i", "sine=d=3", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(video)], check=True)
    page.click("[data-sursa=fisier]")
    page.set_input_files("#fisier", str(video))
    expect(page.locator("[data-stare-fisier]")).to_contain_text("de_incarcat.mp4")
    page.click("form[data-lucrare-noua] button[type=submit]")
    page.wait_for_url(re.compile(r"/lucrare/"))
    asteapta_stare(page, "Gata")
    expect(page.locator(".clip-card")).to_have_count(5)
    r["pasi"]["fisier_incarcat"] = "ok"
    r["pasi"]["sold_dupa_fisier"] = sold(page)
    assert r["pasi"]["sold_dupa_fisier"] == 1085 - 1
    page.route("https://billing.stripe.com/**", lambda rt: rt.fulfill(status=200, body="portal Stripe"))
    page.click("[data-portal]")
    page.wait_for_url(re.compile(r"billing\.stripe\.com"))
    r["pasi"]["portal"] = "ok"
    page.goto("/panou")
    page.locator("[data-iesire]").first.click()
    page.wait_for_url(re.compile(r"/$|/intra"))
    r["erori"] = m.erori
    br.close()


def flux_mobil(p, url, date, iesire, raport):
    br = lanseaza(p)
    tel = {k: v for k, v in p.devices["iPhone 13"].items() if k != "default_browser_type"}
    ctx = br.new_context(base_url=url, **tel)
    page = ctx.new_page()
    m = Martor(page, "mobil")
    r = raport["mobil"] = {"probleme": [], "capturi": [], "pasi": {}}
    page.goto("/")
    r["pasi"]["lcp_acasa_ms"] = round(lcp(page))
    verifica_pagina(page, r, "acasă", iesire / "m01_acasa.png")
    page.screenshot(path=str(iesire / "m01_acasa_ecran.png"))      # ce vede omul fără scroll
    for cale, nume in (("/preturi", "m02_preturi"), ("/intra", "m03_intra"), ("/termeni", "m04_termeni"),
                       ("/confidentialitate", "m05_confidentialitate"), ("/retur", "m06_retur")):
        page.goto(cale)
        verifica_pagina(page, r, cale, iesire / f"{nume}.png")
    p404 = ctx.new_page()                       # 404 cerut intenționat: pagină fără martor
    assert p404.goto("/nu-exista").status == 404
    verifica_pagina(p404, r, "404", iesire / "m07_404.png")
    p404.close()
    page.goto("/intra")
    r["pasi"]["secunde_pana_in_panou"] = intra(page, date, "mobil@exemplu.ro")
    verifica_pagina(page, r, "panou", iesire / "m08_panou.png")
    lucrare_noua(page, LINK_OK, "5")
    asteapta_stare(page, "Gata")
    expect(page.locator(".clip-card")).to_have_count(5)
    verifica_pagina(page, r, "clipuri", iesire / "m09_clipuri.png")
    lucrare_noua(page, LINK_PAYWALL)
    expect(page.locator("form[data-plata]")).to_be_visible(timeout=30000)
    verifica_pagina(page, r, "paywall", iesire / "m10_paywall.png")
    r["erori"] = m.erori
    br.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8800")
    ap.add_argument("--date", required=True)
    ap.add_argument("--iesire", required=True)
    a = ap.parse_args()
    iesire = Path(a.iesire)
    iesire.mkdir(parents=True, exist_ok=True)
    raport = {}
    with sync_playwright() as p:
        for flux in (flux_desktop, flux_mobil):
            try:
                flux(p, a.url, Path(a.date), iesire, raport)
            except Exception as e:
                raport.setdefault(flux.__name__, {})["exceptie"] = repr(e)[:2000]
    (iesire / "raport.json").write_text(json.dumps(raport, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(raport, indent=2, ensure_ascii=False))
    curat = all(not v.get("exceptie") and not v.get("erori") and not v.get("probleme")
                for v in raport.values())
    raise SystemExit(0 if curat else 1)


if __name__ == "__main__":
    main()
