"""Registrul de minute. Reguli:
- soldul nu se ține într-o coloană care se suprascrie: e SUM(minute) din `registru`, pe tip;
- fiecare scriere are o `cheie` unică: aceeași plată / rezervare / eliberare nu se scrie de două
  ori, oricâte notificări Stripe sau reîncercări ale nodului ar veni;
- verificarea soldului și cheltuiala se fac în aceeași tranzacție `BEGIN IMMEDIATE`, deci două
  cereri simultane nu pot cheltui aceleași minute;
- o lucrare rezervă minutele când nodul află durata sursei și le primește înapoi dacă eșuează.
Minutele de abonament se consumă primele și se resetează la fiecare factură plătită; cele din
pachet (și cele gratuite) nu expiră."""
import math
import sqlite3

from .db import Baza, acum

TIPURI = ("abonament", "pachet")


def minute_pentru(secunde: float) -> int:
    """Cât costă o sursă: minute începute, cel puțin 1."""
    return max(1, math.ceil((secunde or 0) / 60))


def sold(c: sqlite3.Connection, uid: int) -> dict:
    randuri = c.execute("SELECT tip, COALESCE(SUM(minute), 0) s FROM registru "
                        "WHERE utilizator_id=? GROUP BY tip", (uid,)).fetchall()
    s = {t: 0 for t in TIPURI}
    s.update({r["tip"]: int(r["s"]) for r in randuri})
    s["total"] = s["abonament"] + s["pachet"]
    return s


def adauga(c: sqlite3.Connection, uid: int, tip: str, minute: int, motiv: str, cheie: str,
           referinta: str | None = None) -> bool:
    """Scrie un rând; False dacă `cheie` exista deja (operație deja făcută)."""
    if tip not in TIPURI:
        raise ValueError(f"tip necunoscut: {tip}")
    cur = c.execute("INSERT OR IGNORE INTO registru(utilizator_id, tip, minute, motiv, referinta, "
                    "cheie, creat) VALUES (?,?,?,?,?,?,?)",
                    (uid, tip, int(minute), motiv, referinta, cheie, acum()))
    return cur.rowcount == 1


def acorda_gratuit(baza: Baza, uid: int, minute: int) -> bool:
    with baza.tranzactie() as c:
        return adauga(c, uid, "pachet", minute, "gratuit", f"gratuit:{uid}")


def rezervat_pentru(c: sqlite3.Connection, lucrare_id: str) -> int:
    r = c.execute("SELECT COALESCE(SUM(minute), 0) s FROM registru WHERE referinta=? AND "
                  "motiv IN ('rezervare', 'eliberare')", (lucrare_id,)).fetchone()
    return -int(r["s"])


def rezerva(c: sqlite3.Connection, uid: int, minute: int, lucrare_id: str) -> bool:
    """Trebuie apelat ÎN tranzacție. True = minutele sunt rezervate (acum sau deja înainte)."""
    exista = c.execute("SELECT 1 FROM registru WHERE cheie IN (?, ?)",
                       (f"rezervare:{lucrare_id}:abonament",
                        f"rezervare:{lucrare_id}:pachet")).fetchone()
    if exista:
        return True
    s = sold(c, uid)
    if minute <= 0 or s["total"] < minute:
        return False
    din_abonament = min(max(s["abonament"], 0), minute)
    din_pachet = minute - din_abonament
    if din_abonament:
        adauga(c, uid, "abonament", -din_abonament, "rezervare",
               f"rezervare:{lucrare_id}:abonament", lucrare_id)
    if din_pachet:
        adauga(c, uid, "pachet", -din_pachet, "rezervare",
               f"rezervare:{lucrare_id}:pachet", lucrare_id)
    return True


def elibereaza(c: sqlite3.Connection, lucrare_id: str) -> int:
    """Trebuie apelat ÎN tranzacție. Dă înapoi exact ce s-a rezervat; a doua oară nu mai dă."""
    inapoi = 0
    for r in c.execute("SELECT utilizator_id, tip, minute FROM registru WHERE referinta=? AND "
                       "motiv='rezervare'", (lucrare_id,)).fetchall():
        if adauga(c, r["utilizator_id"], r["tip"], -r["minute"], "eliberare",
                  f"eliberare:{lucrare_id}:{r['tip']}", lucrare_id):
            inapoi += -r["minute"]
    return inapoi


def reinnoieste_abonament(c: sqlite3.Connection, uid: int, minute: int, factura: str) -> bool:
    """Trebuie apelat ÎN tranzacție. Minutele de abonament rămase expiră, apoi intră cele noi.
    Idempotent pe factură."""
    if c.execute("SELECT 1 FROM registru WHERE cheie=?", (f"abonament:{factura}",)).fetchone():
        return False
    ramase = sold(c, uid)["abonament"]
    if ramase > 0:
        adauga(c, uid, "abonament", -ramase, "expirare", f"expirare:{factura}", factura)
    return adauga(c, uid, "abonament", minute, "abonament", f"abonament:{factura}", factura)


def a_platit(c: sqlite3.Connection, uid: int) -> bool:
    return c.execute("SELECT 1 FROM registru WHERE utilizator_id=? AND motiv IN "
                     "('cumparare', 'abonament') LIMIT 1", (uid,)).fetchone() is not None


def istoric(c: sqlite3.Connection, uid: int, n: int = 30) -> list:
    return [dict(r) for r in c.execute(
        "SELECT tip, minute, motiv, referinta, creat FROM registru WHERE utilizator_id=? "
        "ORDER BY id DESC LIMIT ?", (uid, n)).fetchall()]
