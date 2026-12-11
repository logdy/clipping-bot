"""Logare fără parolă: codul de 6 cifre trimis pe email. Sesiuni într-un cookie HttpOnly; în baza
de date stă doar amprenta (sha256) tokenului și a codului."""
import hashlib
import hmac
import re
import secrets

from . import credite
from .db import Baza, acum

DURATA_COD = 15 * 60
INCERCARI_COD = 5
DURATA_SESIUNE = 30 * 24 * 3600
_EMAIL = re.compile(r"^[^@\s<>\"']{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$")


class EroareCont(ValueError):
    pass


def _amprenta(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def email_valid(email: str) -> str:
    email = (email or "").strip().lower()
    if not _EMAIL.match(email) or ".." in email:
        raise EroareCont("Adresa de email nu pare corectă.")
    return email


def _limita(c, cheie: str, maxim: int, fereastra: float) -> bool:
    """True = mai e voie. Numără încercările din fereastră (tabelul `limite`)."""
    t = acum()
    c.execute("DELETE FROM limite WHERE ts < ?", (t - 86400,))
    n = c.execute("SELECT COUNT(*) FROM limite WHERE cheie=? AND ts > ?",
                  (cheie, t - fereastra)).fetchone()[0]
    if n >= maxim:
        return False
    c.execute("INSERT INTO limite(cheie, ts) VALUES (?, ?)", (cheie, t))
    return True


def cere_cod(baza: Baza, email: str, ip: str) -> str:
    """Creează un cod nou (cel vechi nu mai e valabil). Limite: 5/oră pe email, 20/oră pe IP."""
    email = email_valid(email)
    with baza.tranzactie() as c:
        if not _limita(c, f"cod-email:{email}", 5, 3600) or not _limita(c, f"cod-ip:{ip}", 20, 3600):
            raise EroareCont("Prea multe coduri cerute. Încearcă din nou peste o oră.")
        c.execute("UPDATE coduri_login SET folosit=1 WHERE email=? AND folosit=0", (email,))
        cod = f"{secrets.randbelow(1_000_000):06d}"
        c.execute("INSERT INTO coduri_login(email, cod_hash, expira, ip, creat) VALUES (?,?,?,?,?)",
                  (email, _amprenta(f"{email}:{cod}"), acum() + DURATA_COD, ip, acum()))
    return cod


def verifica_cod(baza: Baza, email: str, cod: str, minute_gratuite: int) -> tuple:
    """(utilizator_id, e_nou). Un cod greșit consumă o încercare; după 5, codul nu mai merge."""
    email = email_valid(email)
    cod = re.sub(r"\D", "", cod or "")
    gresit = None
    with baza.tranzactie() as c:
        r = c.execute("SELECT id, cod_hash, expira, incercari FROM coduri_login WHERE email=? AND "
                      "folosit=0 ORDER BY id DESC LIMIT 1", (email,)).fetchone()
        if not r or r["expira"] < acum() or r["incercari"] >= INCERCARI_COD:
            raise EroareCont("Codul a expirat. Cere unul nou.")
        if len(cod) != 6 or not hmac.compare_digest(r["cod_hash"], _amprenta(f"{email}:{cod}")):
            # încercarea greșită se salvează (tranzacția se închide normal), abia apoi eroarea
            c.execute("UPDATE coduri_login SET incercari=incercari+1 WHERE id=?", (r["id"],))
            gresit = INCERCARI_COD - r["incercari"] - 1
    if gresit is not None:
        raise EroareCont("Cod greșit." + (f" Mai ai {gresit} încercări." if gresit > 0
                                          else " Cere un cod nou."))
    with baza.tranzactie() as c:
        r = c.execute("SELECT id FROM coduri_login WHERE id=? AND folosit=0", (r["id"],)).fetchone()
        if not r:
            raise EroareCont("Codul a fost deja folosit. Cere unul nou.")
        c.execute("UPDATE coduri_login SET folosit=1 WHERE id=?", (r["id"],))
        u = c.execute("SELECT id FROM utilizatori WHERE email=?", (email,)).fetchone()
        nou = u is None
        if nou:
            uid = c.execute("INSERT INTO utilizatori(email, creat) VALUES (?, ?)",
                            (email, acum())).lastrowid
        else:
            uid = u["id"]
        if minute_gratuite > 0:
            credite.adauga(c, uid, "pachet", minute_gratuite, "gratuit", f"gratuit:{uid}")
    return uid, nou


def sesiune_noua(baza: Baza, uid: int) -> str:
    token = secrets.token_urlsafe(32)
    with baza.tranzactie() as c:
        c.execute("DELETE FROM sesiuni WHERE expira < ?", (acum(),))
        c.execute("INSERT INTO sesiuni(token_hash, utilizator_id, creat, expira) VALUES (?,?,?,?)",
                  (_amprenta(token), uid, acum(), acum() + DURATA_SESIUNE))
    return token


def utilizator(baza: Baza, token: str):
    if not token or len(token) > 100:
        return None
    with baza.citire() as c:
        r = c.execute("SELECT u.* FROM sesiuni s JOIN utilizatori u ON u.id=s.utilizator_id "
                      "WHERE s.token_hash=? AND s.expira > ?", (_amprenta(token), acum())).fetchone()
    return dict(r) if r else None


def iesire(baza: Baza, token: str) -> None:
    if token:
        with baza.tranzactie() as c:
            c.execute("DELETE FROM sesiuni WHERE token_hash=?", (_amprenta(token),))
