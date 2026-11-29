"""Navigare automata, DOAR pentru platforme care o permit.

Fara mascare a browserului si fara ocolirea protectiilor: la prima verificare
anti-bot, scriptul se opreste.
"""
from pathlib import Path
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

from ..store import RADACINA
from .pagina import din_html
from .parser import parseaza

PROFIL = RADACINA / ".profile"


class Refuz(Exception):
    pass


def incarca_platforma(nume: str) -> dict:
    try:
        import tomllib
    except ModuleNotFoundError:
        import tomli as tomllib
    with open(RADACINA / "config" / "platforms.toml", "rb") as f:
        toate = tomllib.load(f)
    if nume not in toate:
        raise Refuz(f"Platforma '{nume}' nu e în config/platforms.toml.")
    p = toate[nume]
    if p.get("permisiune") is not True:
        raise Refuz("Navigarea automată e oprită pentru această platformă (permisiune = false).")
    return p


def verifica_robots(url: str, cache: dict) -> None:
    u = urlparse(url)
    baza = f"{u.scheme}://{u.netloc}"
    if baza not in cache:
        rp = RobotFileParser(baza + "/robots.txt")
        rp.read()
        cache[baza] = rp
    if not cache[baza].can_fetch("*", url):
        raise Refuz(f"robots.txt nu permite accesul automat la {url}")


def _verifica_blocaj(pagina, raspuns) -> None:
    status = raspuns.status if raspuns else None
    if status in (401, 403, 429, 503) or pagina.locator(
            "iframe[src*='challenges.cloudflare.com'], #challenge-form").count():
        raise Refuz(f"Site-ul blochează accesul sau cere verificare (status {status}). Mă opresc.")


def _context(p, vizibil: bool):
    return p.chromium.launch_persistent_context(str(PROFIL), headless=not vizibil)


def login(nume: str) -> None:
    """Te autentifici manual; sesiunea ramane in .profile (nu o distribui)."""
    from playwright.sync_api import sync_playwright
    cfg = incarca_platforma(nume)
    verifica_robots(cfg["login_url"], {})
    with sync_playwright() as p:
        ctx = _context(p, True)
        try:
            ctx.new_page().goto(cfg["login_url"])
            input("Autentifică-te în fereastră, apoi apasă Enter aici... ")
        finally:
            ctx.close()


def scaneaza(nume: str, limita: int = 10, pauza_ms: int = 5000) -> list:
    from playwright.sync_api import sync_playwright
    cfg, robots, misiuni = incarca_platforma(nume), {}, []
    verifica_robots(cfg["lista_url"], robots)
    with sync_playwright() as p:
        ctx = _context(p, False)
        try:
            pagina = ctx.new_page()

            def deschide(url):
                verifica_robots(url, robots)
                r = pagina.goto(url, wait_until="domcontentloaded")
                _verifica_blocaj(pagina, r)
                pagina.wait_for_selector(cfg["selector_gata"], timeout=30_000)

            deschide(cfg["lista_url"])
            gazda = urlparse(cfg["lista_url"]).netloc
            linkuri = pagina.eval_on_selector_all(
                cfg["selector_link_misiune"], "els => els.map(e => e.href)")
            linkuri = [u for u in dict.fromkeys(linkuri) if urlparse(u).netloc == gazda]
            for url in linkuri[:limita]:
                pagina.wait_for_timeout(pauza_ms)  # ritm rezonabil
                deschide(url)
                linii, gasite = din_html(pagina.content(), url)
                try:
                    misiuni.append(parseaza(linii, gasite, nume, url))
                except ValueError as e:
                    print(f"Sar peste {url}: {e}")
        finally:
            ctx.close()
    return misiuni
