"""Plăți Stripe: Checkout (pagina găzduită de Stripe), notificări semnate, portalul de abonament.

Livrarea minutelor urmează tiparul din documentația Stripe („Fulfill orders”): o singură funcție,
`livreaza`, apelată și din notificare, și de pe pagina de întoarcere după plată; poate rula de
mai multe ori (și simultan) pentru aceeași sesiune: cheile din registru o fac idempotentă."""
import json

import stripe

from . import catalog, credite, evenimente, lucrari
from .db import Baza, acum
from .setari import Setari


class EroarePlata(RuntimeError):
    def __init__(self, mesaj: str, cod: int = 400):
        super().__init__(mesaj)
        self.cod = cod


def client(s: Setari):
    if not s.stripe_cheie:
        raise EroarePlata("Plățile nu sunt configurate încă.", 503)
    return stripe.StripeClient(s.stripe_cheie, max_network_retries=2)


def _d(obj) -> dict:
    return obj.to_dict() if hasattr(obj, "to_dict") else (obj or {})


def _id(x):
    """Câmpurile Stripe pot fi ID ("cus_...") sau obiect extins."""
    if isinstance(x, dict):
        return x.get("id")
    return x


_PRETURI = {}


def pret_id(cl, lookup: str) -> str:
    if lookup not in _PRETURI:
        rez = _d(cl.v1.prices.list(params={"lookup_keys": [lookup], "active": True, "limit": 1}))
        if not rez.get("data"):
            raise EroarePlata(f"Prețul {lookup} nu există în Stripe (rulează web.stripe_setup).", 503)
        _PRETURI[lookup] = rez["data"][0]["id"]
    return _PRETURI[lookup]


MESAJ_ACORD = ("Ai cerut începerea imediată a serviciului: minutele intră în cont imediat după "
               "plată, iar pentru minutele folosite dreptul de retragere de 14 zile se pierde.")


def porneste(baza: Baza, s: Setari, u: dict, plan: str, acord: bool, cl=None) -> str:
    """Creează sesiunea Checkout și întoarce adresa ei. `acord` = bifa de pe site pentru
    începerea imediată (conținut digital, OUG 34/2014 art. 16 lit. m)."""
    if plan not in catalog.PLANURI:
        raise EroarePlata("Plan necunoscut.")
    if not acord:
        raise EroarePlata("Bifează acordul pentru începerea imediată ca să poți plăti.")
    p = catalog.PLANURI[plan]
    if p["tip"] == "lunar" and u.get("abonament_stare") in ("active", "trialing", "past_due"):
        raise EroarePlata("Ai deja un abonament. Îl schimbi din „Abonament” în panou.", 409)
    cl = cl or client(s)
    ses = _d(cl.v1.checkout.sessions.create(params=parametri_sesiune(s, u, plan, cl)))
    with baza.tranzactie() as c:
        c.execute("INSERT OR IGNORE INTO plati(sesiune, utilizator_id, produs, suma, moneda, stare, "
                  "acord_imediat, creat) VALUES (?,?,?,?,?,?,?,?)",
                  (ses["id"], u["id"], plan, p["pret_centi"], "eur", "creata", acum(), acum()))
    return ses["url"]


def parametri_sesiune(s: Setari, u: dict, plan: str, cl) -> dict:
    """Exact ce primește Stripe la Checkout (folosit și de `stripe_setup --verifica`)."""
    p = catalog.PLANURI[plan]
    lunar = p["tip"] == "lunar"
    meta = {"utilizator": str(u["id"]), "plan": plan}
    params = {
        "mode": "subscription" if lunar else "payment",
        "line_items": [{"price": pret_id(cl, p["lookup"]), "quantity": 1}],
        "client_reference_id": str(u["id"]),
        "metadata": meta,
        "success_url": f"{s.url}/plata/gata?sesiune={{CHECKOUT_SESSION_ID}}",
        "cancel_url": f"{s.url}/preturi?anulat=1",
        "allow_promotion_codes": True,
        "locale": "ro",
        "custom_text": {"submit": {"message": MESAJ_ACORD}},
        # bifa opțională „Cumpăr ca firmă” (denumire + CUI/cod TVA), pentru factura agențiilor
        "tax_id_collection": {"enabled": True},
    }
    if u.get("stripe_client"):
        params["customer"] = u["stripe_client"]
        # Stripe cere voie să pună denumirea firmei pe clientul existent când se colectează CUI-ul
        params["customer_update"] = {"name": "auto", **({"address": "auto"} if s.stripe_taxe else {})}
    else:
        params["customer_email"] = u["email"]
        if not lunar:
            params["customer_creation"] = "always"
    if lunar:
        params["subscription_data"] = {"metadata": meta}
    else:
        params["payment_intent_data"] = {"metadata": meta}
    if s.stripe_taxe:
        params["automatic_tax"] = {"enabled": True}
    return params


def _plan_din_sesiune(ses: dict) -> str:
    for li in ((ses.get("line_items") or {}).get("data") or []):
        lk = (li.get("price") or {}).get("lookup_key")
        if catalog.dupa_lookup(lk or ""):
            return catalog.dupa_lookup(lk)
    return (ses.get("metadata") or {}).get("plan")


def livreaza(baza: Baza, sesiune_id: str, cl) -> dict:
    """Dă minutele pentru o sesiune Checkout plătită. Sigur de apelat de oricâte ori."""
    if not sesiune_id or not sesiune_id.startswith("cs_"):
        raise EroarePlata("Sesiune de plată invalidă.")
    ses = _d(cl.v1.checkout.sessions.retrieve(sesiune_id, params={"expand": ["line_items.data.price"]}))
    if ses.get("payment_status") not in ("paid", "no_payment_required"):
        return {"stare": "neplatita", "minute": 0}
    plan = _plan_din_sesiune(ses)
    if plan not in catalog.PLANURI:
        raise EroarePlata(f"Produs necunoscut în sesiunea {sesiune_id}.", 500)
    uid = int(ses.get("client_reference_id") or (ses.get("metadata") or {}).get("utilizator"))
    p = catalog.PLANURI[plan]
    with baza.tranzactie() as c:
        if not c.execute("SELECT 1 FROM utilizatori WHERE id=?", (uid,)).fetchone():
            raise EroarePlata(f"Utilizator inexistent pentru {sesiune_id}.", 500)
        cust = _id(ses.get("customer"))
        if cust:
            c.execute("UPDATE utilizatori SET stripe_client=? WHERE id=? AND stripe_client IS NULL",
                      (cust, uid))
        c.execute("INSERT OR IGNORE INTO plati(sesiune, utilizator_id, produs, suma, moneda, stare, "
                  "creat) VALUES (?,?,?,?,?,?,?)", (sesiune_id, uid, plan, ses.get("amount_total"),
                                                    ses.get("currency"), "creata", acum()))
        if ses.get("mode") == "subscription":
            factura = _id(ses.get("invoice")) or f"sesiune:{sesiune_id}"
            nou = credite.reinnoieste_abonament(c, uid, p["minute"], factura)
            c.execute("UPDATE utilizatori SET plan=?, abonament_id=?, abonament_stare='active' "
                      "WHERE id=?", (plan, _id(ses.get("subscription")), uid))
        else:
            nou = credite.adauga(c, uid, "pachet", p["minute"], "cumparare",
                                 f"cumparare:{sesiune_id}", sesiune_id)
        c.execute("UPDATE plati SET stare='platita', suma=?, moneda=?, plata_intent=? WHERE sesiune=?",
                  (ses.get("amount_total"), ses.get("currency"), _id(ses.get("payment_intent")),
                   sesiune_id))
        reluate = lucrari.reia_dupa_plata(c, uid)
        sold = credite.sold(c, uid)["total"]
    if nou:     # o singură dată pe plată, oricine a livrat-o (pagina de succes sau notificarea)
        evenimente.inregistreaza(baza, "plata_reusita", None, uid, plan=plan)
    return {"stare": "platita", "nou": nou, "minute": p["minute"], "plan": plan,
            "utilizator_id": uid, "reluate": reluate, "sold": sold}


# ---------- notificări (webhook) ----------

def _plan_din_abonament(sub: dict):
    for it in ((sub.get("items") or {}).get("data") or []):
        lk = (it.get("price") or {}).get("lookup_key")
        if catalog.dupa_lookup(lk or ""):
            return catalog.dupa_lookup(lk)
    return (sub.get("metadata") or {}).get("plan")


def _uid_client(c, client_id: str, meta: dict | None = None):
    r = c.execute("SELECT id FROM utilizatori WHERE stripe_client=?", (client_id,)).fetchone()
    if r:
        return r["id"]
    uid = (meta or {}).get("utilizator")
    if uid and c.execute("SELECT 1 FROM utilizatori WHERE id=?", (int(uid),)).fetchone():
        c.execute("UPDATE utilizatori SET stripe_client=? WHERE id=? AND stripe_client IS NULL",
                  (client_id, int(uid)))
        return int(uid)
    return None


def _factura_platita(baza: Baza, fac: dict, cl) -> str:
    sub_id = _id(fac.get("subscription")) or _id(
        ((fac.get("parent") or {}).get("subscription_details") or {}).get("subscription"))
    if not sub_id:
        return "fara abonament"
    sub = _d(cl.v1.subscriptions.retrieve(sub_id, params={"expand": ["items.data.price"]}))
    plan = _plan_din_abonament(sub)
    if plan not in catalog.PLANURI:
        return "plan necunoscut"
    with baza.tranzactie() as c:
        uid = _uid_client(c, _id(fac.get("customer")), sub.get("metadata"))
        if uid is None:
            raise EroarePlata("Client Stripe necunoscut încă; Stripe va retrimite.", 500)
        credite.reinnoieste_abonament(c, uid, catalog.PLANURI[plan]["minute"], fac["id"])
        c.execute("UPDATE utilizatori SET plan=?, abonament_id=?, abonament_stare=? WHERE id=?",
                  (plan, sub_id, sub.get("status"), uid))
        lucrari.reia_dupa_plata(c, uid)
    return "minute abonament"


def _abonament_schimbat(baza: Baza, sub: dict, sters: bool) -> str:
    with baza.tranzactie() as c:
        uid = _uid_client(c, _id(sub.get("customer")), sub.get("metadata"))
        if uid is None:
            return "client necunoscut"
        if sters:
            ramase = credite.sold(c, uid)["abonament"]
            if ramase > 0:
                credite.adauga(c, uid, "abonament", -ramase, "expirare",
                               f"expirare:{sub['id']}:sfarsit", sub["id"])
            c.execute("UPDATE utilizatori SET plan=NULL, abonament_stare='canceled' WHERE id=? "
                      "AND (abonament_id=? OR abonament_id IS NULL)", (uid, sub["id"]))
            return "abonament încheiat"
        plan = _plan_din_abonament(sub)
        pana = sub.get("current_period_end") or next(
            (it.get("current_period_end") for it in (sub.get("items") or {}).get("data", [])), None)
        c.execute("UPDATE utilizatori SET plan=?, abonament_id=?, abonament_stare=?, abonament_pana=? "
                  "WHERE id=?", (plan, sub["id"], sub.get("status"), pana, uid))
    return "abonament actualizat"


def _rambursare(baza: Baza, ch: dict) -> str:
    pi = _id(ch.get("payment_intent"))
    with baza.tranzactie() as c:
        p = c.execute("SELECT * FROM plati WHERE plata_intent=?", (pi,)).fetchone()
        if not p or p["produs"] not in catalog.PLANURI:
            return "plată necunoscută"
        if catalog.PLANURI[p["produs"]]["tip"] != "o_data":
            return "abonament: minutele se opresc la anulare"
        total = ch.get("amount") or p["suma"] or 1
        fractie = min(1.0, (ch.get("amount_refunded") or 0) / total)
        minute = round(catalog.PLANURI[p["produs"]]["minute"] * fractie)
        if minute:
            credite.adauga(c, p["utilizator_id"], "pachet", -minute, "rambursare",
                           f"rambursare:{ch['id']}:{ch.get('amount_refunded')}", ch["id"])
        c.execute("UPDATE plati SET stare=? WHERE sesiune=?",
                  ("rambursata" if fractie >= 1 else "rambursata_partial", p["sesiune"]))
    return f"rambursare -{minute} min"


def notificare(baza: Baza, s: Setari, corp: bytes, semnatura: str, cl=None) -> str:
    """Verifică semnătura, apoi tratează evenimentul o singură dată (după ID)."""
    if not s.stripe_webhook:
        raise EroarePlata("Notificările Stripe nu sunt configurate.", 503)
    try:
        stripe.WebhookSignature.verify_header(corp.decode("utf-8"), semnatura, s.stripe_webhook,
                                              tolerance=300)
    except (stripe.SignatureVerificationError, UnicodeDecodeError, ValueError) as e:
        raise EroarePlata("Semnătură invalidă.", 400) from e
    ev = json.loads(corp)
    with baza.citire() as c:
        if c.execute("SELECT 1 FROM stripe_evenimente WHERE id=?", (ev["id"],)).fetchone():
            return "deja tratat"
    tip, obj = ev["type"], ev["data"]["object"]
    if tip in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
        rez = livreaza(baza, obj["id"], cl or client(s))["stare"]
    elif tip == "invoice.paid":
        rez = _factura_platita(baza, obj, cl or client(s))
    elif tip in ("customer.subscription.updated", "customer.subscription.created"):
        rez = _abonament_schimbat(baza, obj, sters=False)
    elif tip == "customer.subscription.deleted":
        rez = _abonament_schimbat(baza, obj, sters=True)
    elif tip == "charge.refunded":
        rez = _rambursare(baza, obj)
    else:
        rez = "ignorat"
    with baza.tranzactie() as c:
        c.execute("INSERT OR IGNORE INTO stripe_evenimente(id, tip, primit) VALUES (?,?,?)",
                  (ev["id"], tip, acum()))
    return rez


def portal(s: Setari, u: dict, cl=None) -> str:
    if not u.get("stripe_client"):
        raise EroarePlata("Nu ai încă nicio plată.", 409)
    cl = cl or client(s)
    return _d(cl.v1.billing_portal.sessions.create(
        params={"customer": u["stripe_client"], "return_url": f"{s.url}/panou"}))["url"]
