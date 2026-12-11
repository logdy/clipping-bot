"""Pâlnia de conversie, măsurată pe server, fără cookie de urmărire (deci fără banner de
consimțământ): vizitatorii anonimi = amprentă zilnică a IP + browser, cu sare care se schimbă
în fiecare zi (nu se pot urmări de pe o zi pe alta)."""
import datetime
import hashlib
import json
import secrets

from .db import Baza, acum

PERMISE_DIN_BROWSER = {"paywall_vazut", "plan_ales", "upload_pornit", "demo_redat"}
PASI = ["vizita", "cod_cerut", "cont_creat", "lucrare_creata", "paywall_vazut",
        "checkout_pornit", "plata_reusita"]
_SARE = {"zi": None, "val": ""}


def vizitator(ip: str, browser: str) -> str:
    zi = datetime.date.today().isoformat()
    if _SARE["zi"] != zi:
        _SARE.update(zi=zi, val=secrets.token_hex(16))
    return hashlib.sha256(f"{_SARE['val']}|{ip}|{browser}".encode()).hexdigest()[:16]


def inregistreaza(baza: Baza, nume: str, viz: str | None = None, uid: int | None = None, **detalii) -> None:
    with baza.tranzactie() as c:
        c.execute("INSERT INTO evenimente(ts, nume, vizitator, utilizator_id, detalii) "
                  "VALUES (?,?,?,?,?)", (acum(), nume[:40], viz, uid,
                                         json.dumps(detalii, ensure_ascii=False)[:500] if detalii else None))


def palnie(baza: Baza, zile: int = 30) -> list:
    """[(pas, vizitatori/utilizatori unici)] pe ultimele `zile` zile."""
    de_la = acum() - zile * 86400
    with baza.citire() as c:
        rez = []
        for pas in PASI:
            n = c.execute("SELECT COUNT(DISTINCT COALESCE(CAST(utilizator_id AS TEXT), vizitator)) "
                          "FROM evenimente WHERE nume=? AND ts>=?", (pas, de_la)).fetchone()[0]
            rez.append((pas, n))
    return rez
