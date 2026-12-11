"""Coada de lucrări. Ciclul unei lucrări:
in_coada -> in_lucru (un nod a preluat-o, are `lease` 10 min, prelungit la fiecare progres)
  -> asteapta_credite (nodul a aflat durata, iar soldul nu ajunge: nimic consumat)
  -> gata | esuat (minutele rezervate se dau înapoi) | anulat (la fel).
Dacă un nod dispare, lucrarea revine în coadă; după 2 încercări eșuate se oprește."""
import hashlib
import secrets

from . import credite
from .db import Baza, acum

LEASE = 600
INCERCARI_MAX = 2
ACTIVE = ("in_coada", "in_lucru", "asteapta_credite")
DURATE = {"scurte": "20-45", "medii": "30-90", "lungi": "60-180"}
CLIPURI_MAX = 10


class EroareLucrare(ValueError):
    def __init__(self, mesaj: str, cod: int = 400):
        super().__init__(mesaj)
        self.cod = cod


def _id() -> str:
    return secrets.token_urlsafe(9)


def creeaza(baza: Baza, uid: int, sursa_tip: str, sursa: str, nume: str, clipuri: int,
            durata: str, cerinta: str = "") -> str:
    if durata not in DURATE:
        raise EroareLucrare("Alege o durată pentru clipuri.")
    clipuri = int(clipuri)
    if not 1 <= clipuri <= CLIPURI_MAX:
        raise EroareLucrare(f"Poți cere între 1 și {CLIPURI_MAX} clipuri.")
    lid = _id()
    with baza.tranzactie() as c:
        platit = credite.a_platit(c, uid)
        active = c.execute("SELECT COUNT(*) FROM lucrari WHERE utilizator_id=? AND stare IN "
                           "(?, ?, ?)", (uid, *ACTIVE)).fetchone()[0]
        if active >= (3 if platit else 1):
            raise EroareLucrare("Ai deja o lucrare în curs. Așteaptă să se termine sau anuleaz-o."
                                if not platit else "Ai deja 3 lucrări în curs.", 429)
        if credite.sold(c, uid)["total"] <= 0:
            raise EroareLucrare("Nu mai ai minute. Alege un pachet sau un abonament.", 402)
        c.execute("INSERT INTO lucrari(id, utilizator_id, sursa_tip, sursa, nume, clipuri, "
                  "durata_clip, cerinta, stare, mesaj, filigran, prioritate, creat, actualizat) "
                  "VALUES (?,?,?,?,?,?,?,?,'in_coada',?,?,?,?,?)",
                  (lid, uid, sursa_tip, sursa, (nume or "")[:200], clipuri, durata,
                   (cerinta or "")[:300], "În coadă, pornește în curând.", 0 if platit else 1,
                   prioritate(c, uid), acum(), acum()))
    return lid


def _expira_lease(c) -> None:
    t = acum()
    for r in c.execute("SELECT id, incercari FROM lucrari WHERE stare='in_lucru' AND lease < ?",
                       (t,)).fetchall():
        if r["incercari"] >= INCERCARI_MAX:
            credite.elibereaza(c, r["id"])
            c.execute("UPDATE lucrari SET stare='esuat', eroare=?, mesaj=?, nod=NULL, lease=NULL, "
                      "actualizat=? WHERE id=?",
                      ("Nodul nu a mai răspuns.", "Procesarea s-a întrerupt. Minutele au fost "
                       "returnate; încearcă din nou.", t, r["id"]))
        else:
            c.execute("UPDATE lucrari SET stare='in_coada', nod=NULL, lease=NULL, mesaj=?, "
                      "actualizat=? WHERE id=?", ("Reiau procesarea...", t, r["id"]))


def revendica(baza: Baza, nod: str):
    with baza.tranzactie() as c:
        _expira_lease(c)
        r = c.execute("SELECT * FROM lucrari WHERE stare='in_coada' ORDER BY prioritate DESC, "
                      "creat ASC LIMIT 1").fetchone()
        if not r:
            return None
        c.execute("UPDATE lucrari SET stare='in_lucru', nod=?, lease=?, incercari=incercari+1, "
                  "progres=1, mesaj=?, actualizat=? WHERE id=?",
                  (nod, acum() + LEASE, "Pornesc procesarea...", acum(), r["id"]))
        return dict(r)


def _a_nodului(c, lid: str, nod: str):
    r = c.execute("SELECT * FROM lucrari WHERE id=?", (lid,)).fetchone()
    if not r:
        raise EroareLucrare("Lucrare inexistentă.", 404)
    if r["stare"] != "in_lucru" or r["nod"] != nod:
        raise EroareLucrare("Lucrarea nu mai e a acestui nod (anulată sau preluată de altul).", 409)
    return r


def seteaza_durata(baza: Baza, lid: str, nod: str, secunde: float, titlu: str = "") -> dict:
    """Rezervă minutele. {"ok": True} sau {"ok": False, "necesare": n, "sold": s}."""
    with baza.tranzactie() as c:
        r = _a_nodului(c, lid, nod)
        minute = credite.minute_pentru(secunde)
        c.execute("UPDATE lucrari SET durata_sursa=?, minute_necesare=?, nume=COALESCE(NULLIF(?, ''), "
                  "nume), actualizat=? WHERE id=?", (secunde, minute, (titlu or "")[:200], acum(), lid))
        if credite.rezerva(c, r["utilizator_id"], minute, lid):
            c.execute("UPDATE lucrari SET minute_rezervate=?, lease=?, mesaj=? WHERE id=?",
                      (minute, acum() + LEASE, f"Sursa are {minute} min. Caut momentele...", lid))
            return {"ok": True, "minute": minute}
        s = credite.sold(c, r["utilizator_id"])["total"]
        c.execute("UPDATE lucrari SET stare='asteapta_credite', nod=NULL, lease=NULL, progres=0, "
                  "mesaj=? WHERE id=?",
                  (f"Videoul are {minute} min, iar tu mai ai {max(s, 0)} min.", lid))
        return {"ok": False, "necesare": minute, "sold": s, "utilizator_id": r["utilizator_id"]}


def progres(baza: Baza, lid: str, nod: str, pct: int, mesaj: str) -> None:
    with baza.tranzactie() as c:
        _a_nodului(c, lid, nod)
        c.execute("UPDATE lucrari SET progres=?, mesaj=?, lease=?, actualizat=? WHERE id=?",
                  (max(1, min(int(pct), 99)), (mesaj or "")[:200], acum() + LEASE, acum(), lid))


def verifica_nod(baza: Baza, lid: str, nod: str) -> dict:
    with baza.citire() as c:
        return dict(_a_nodului(c, lid, nod))


def adauga_clip(baza: Baza, lid: str, nod: str, numar: int, fisier: str, marime: int) -> None:
    with baza.tranzactie() as c:
        _a_nodului(c, lid, nod)
        c.execute("INSERT INTO clipuri(lucrare_id, numar, fisier, marime, creat) VALUES (?,?,?,?,?) "
                  "ON CONFLICT(lucrare_id, numar) DO UPDATE SET fisier=excluded.fisier, "
                  "marime=excluded.marime", (lid, int(numar), fisier, int(marime), acum()))
        c.execute("UPDATE lucrari SET lease=? WHERE id=?", (acum() + LEASE, lid))


def mesaj_gata(n: int, cerute: int) -> str:
    clipuri = "1 clip" if n == 1 else f"{n} clipuri"
    if n >= cerute:
        return f"{clipuri} gata de postat."
    # mai puține decât a cerut: clientul trebuie să știe de ce, nu să creadă că s-a pierdut ceva
    return (f"{clipuri} din {cerute} cerute: atâtea momente bune am găsit în acest video. "
            "Pentru mai multe, alege clipuri mai scurte.")


def termina(baza: Baza, lid: str, nod: str, meta: list) -> dict:
    with baza.tranzactie() as c:
        r = _a_nodului(c, lid, nod)
        for m in meta:
            c.execute("UPDATE clipuri SET titlu=?, descriere=?, scor=?, motiv=?, durata=? WHERE "
                      "lucrare_id=? AND numar=?", (str(m.get("titlu") or "")[:200],
                                                   str(m.get("descriere") or "")[:2000],
                                                   m.get("scor"), str(m.get("motiv") or "")[:300],
                                                   m.get("durata"), lid, int(m["numar"])))
        n = c.execute("SELECT COUNT(*) FROM clipuri WHERE lucrare_id=?", (lid,)).fetchone()[0]
        if not n:
            raise EroareLucrare("Nu a fost încărcat niciun clip.", 409)
        mesaj = mesaj_gata(n, r["clipuri"])
        c.execute("UPDATE lucrari SET stare='gata', progres=100, mesaj=?, nod=NULL, lease=NULL, "
                  "actualizat=? WHERE id=?", (mesaj, acum(), lid))
        return dict(r)


def esueaza(baza: Baza, lid: str, nod: str, mesaj: str) -> dict:
    with baza.tranzactie() as c:
        r = _a_nodului(c, lid, nod)
        inapoi = credite.elibereaza(c, lid)
        c.execute("DELETE FROM clipuri WHERE lucrare_id=?", (lid,))
        c.execute("UPDATE lucrari SET stare='esuat', eroare=?, mesaj=?, nod=NULL, lease=NULL, "
                  "actualizat=? WHERE id=?",
                  ((mesaj or "")[:500], ((mesaj or "Procesarea a eșuat.")[:160]
                                         + (f" Ți-am returnat {inapoi} min." if inapoi else "")),
                   acum(), lid))
        return dict(r)


def anuleaza(baza: Baza, uid: int, lid: str) -> None:
    with baza.tranzactie() as c:
        r = c.execute("SELECT stare FROM lucrari WHERE id=? AND utilizator_id=?", (lid, uid)).fetchone()
        if not r:
            raise EroareLucrare("Lucrare inexistentă.", 404)
        if r["stare"] not in ACTIVE:
            raise EroareLucrare("Lucrarea s-a terminat deja.", 409)
        credite.elibereaza(c, lid)
        c.execute("UPDATE lucrari SET stare='anulat', mesaj='Anulată de tine. Minutele au fost "
                  "returnate.', nod=NULL, lease=NULL, actualizat=? WHERE id=?", (acum(), lid))


def prioritate(c, uid: int) -> int:
    """Ordinea în coadă: Agenție 2, orice client plătitor 1, contul gratuit 0 (nodul e același,
    deci cei care plătesc nu așteaptă după încercările gratuite)."""
    if not credite.a_platit(c, uid):
        return 0
    u = c.execute("SELECT plan FROM utilizatori WHERE id=?", (uid,)).fetchone()
    return 2 if (u and u["plan"] == "agentie") else 1


def reia_dupa_plata(c, uid: int) -> int:
    """În tranzacție, după o plată: lucrările oprite pentru minute intră iar în coadă, fără
    filigran (clientul a plătit) și cu prioritatea de client plătitor."""
    return c.execute("UPDATE lucrari SET stare='in_coada', mesaj='Plată primită. În coadă...', "
                     "filigran=0, prioritate=?, actualizat=? WHERE utilizator_id=? AND "
                     "stare='asteapta_credite'", (prioritate(c, uid), acum(), uid)).rowcount


def ale_utilizatorului(baza: Baza, uid: int, n: int = 50) -> list:
    with baza.citire() as c:
        lucrari = [dict(r) for r in c.execute(
            "SELECT * FROM lucrari WHERE utilizator_id=? ORDER BY creat DESC LIMIT ?", (uid, n))]
        for lu in lucrari:
            lu["n_clipuri"] = c.execute("SELECT COUNT(*) FROM clipuri WHERE lucrare_id=?",
                                        (lu["id"],)).fetchone()[0]
    return lucrari


def una(baza: Baza, uid: int, lid: str):
    with baza.citire() as c:
        r = c.execute("SELECT * FROM lucrari WHERE id=? AND utilizator_id=?", (lid, uid)).fetchone()
        if not r:
            return None
        lu = dict(r)
        lu["clipuri_gata"] = [dict(x) for x in c.execute(
            "SELECT numar, titlu, descriere, scor, motiv, durata, marime FROM clipuri WHERE lucrare_id=? "
            "ORDER BY COALESCE(scor, 0) DESC, numar", (lid,))]
    return lu


def clip(baza: Baza, uid: int, lid: str, numar: int):
    with baza.citire() as c:
        r = c.execute("SELECT c.* FROM clipuri c JOIN lucrari l ON l.id=c.lucrare_id WHERE "
                      "c.lucrare_id=? AND c.numar=? AND l.utilizator_id=?", (lid, numar, uid)).fetchone()
    return dict(r) if r else None


# ---------- noduri ----------

def _amprenta(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def nod_nou(baza: Baza, nume: str) -> str:
    token = "nod_" + secrets.token_urlsafe(32)
    with baza.tranzactie() as c:
        c.execute("INSERT INTO noduri(nume, token_hash) VALUES (?, ?) ON CONFLICT(nume) DO UPDATE "
                  "SET token_hash=excluded.token_hash", (nume, _amprenta(token)))
    return token


def nod_din_token(baza: Baza, token: str):
    if not token or not token.startswith("nod_"):
        return None
    with baza.tranzactie() as c:
        r = c.execute("SELECT nume FROM noduri WHERE token_hash=?", (_amprenta(token),)).fetchone()
        if r:
            c.execute("UPDATE noduri SET vazut=? WHERE nume=?", (acum(), r["nume"]))
    return r["nume"] if r else None


def noduri_active(baza: Baza, secunde: int = 180) -> int:
    with baza.citire() as c:
        return c.execute("SELECT COUNT(*) FROM noduri WHERE vazut > ?", (acum() - secunde,)).fetchone()[0]


def in_coada_inainte(baza: Baza, lid: str) -> int:
    with baza.citire() as c:
        r = c.execute("SELECT prioritate, creat FROM lucrari WHERE id=?", (lid,)).fetchone()
        if not r:
            return 0
        return c.execute("SELECT COUNT(*) FROM lucrari WHERE stare IN ('in_coada', 'in_lucru') AND "
                         "id != ? AND (prioritate > ? OR (prioritate = ? AND creat < ?))",
                         (lid, r["prioritate"], r["prioritate"], r["creat"])).fetchone()[0]
