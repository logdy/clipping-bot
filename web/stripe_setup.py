"""Creează în Stripe produsele și prețurile din `catalog.PLANURI` (o singură dată pe cont, test
sau live). Idempotent: un preț cu același `lookup_key` și aceeași sumă nu se mai creează; dacă
suma s-a schimbat, se creează unul nou și cheia se mută pe el (`transfer_lookup_key`).

    STRIPE_SECRET_KEY=sk_test_... python -m web.stripe_setup [--verifica]

--verifica: încearcă și câte o sesiune Checkout pe plan, cu parametrii reali (vezi `verifica`).
"""
import os
import sys

import stripe

from . import catalog, plati, setari


def sincronizeaza(cl) -> list:
    rez = []
    for cheie in catalog.ORDINE:
        p = catalog.PLANURI[cheie]
        existente = cl.v1.prices.list(params={"lookup_keys": [p["lookup"]], "limit": 1}).to_dict()
        pret = (existente.get("data") or [None])[0]
        lunar = p["tip"] == "lunar"
        if pret and pret["unit_amount"] == p["pret_centi"] and pret["currency"] == "eur" and pret["active"]:
            rez.append((cheie, pret["id"], "exista"))
            continue
        produs = cl.v1.products.create(params={
            "name": f"AuraClipping {p['nume']}",
            "description": f"{p['minute']} minute de procesare video" + (" pe lună" if lunar else ""),
            "metadata": {"plan": cheie},
        }).to_dict()
        params = {
            "product": produs["id"], "currency": "eur", "unit_amount": p["pret_centi"],
            "lookup_key": p["lookup"], "transfer_lookup_key": True,
            "tax_behavior": "inclusive", "metadata": {"plan": cheie, "minute": str(p["minute"])},
        }
        if lunar:
            params["recurring"] = {"interval": "month"}
        nou = cl.v1.prices.create(params=params).to_dict()
        rez.append((cheie, nou["id"], "creat"))
    return rez


def verifica(cl, s) -> list:
    """Creează pentru fiecare plan o sesiune Checkout cu exact parametrii site-ului (client nou și
    client existent) și o închide imediat: Stripe respinge aici orice parametru greșit, nu la
    primul client. Nu încasează nimic."""
    rez = []
    client_proba = cl.v1.customers.create(params={"email": "verificare@exemplu.ro",
                                                  "metadata": {"verificare": "da"}}).to_dict()
    try:
        for plan in catalog.ORDINE:
            for u in ({"id": 0, "email": "verificare@exemplu.ro"},
                      {"id": 0, "email": "verificare@exemplu.ro", "stripe_client": client_proba["id"]}):
                ses = cl.v1.checkout.sessions.create(params=plati.parametri_sesiune(s, u, plan, cl)).to_dict()
                cl.v1.checkout.sessions.expire(ses["id"])
                rez.append((plan, "client existent" if u.get("stripe_client") else "client nou", "ok"))
    finally:
        cl.v1.customers.delete(client_proba["id"])
    return rez


def main() -> None:
    cheie = os.environ.get("STRIPE_SECRET_KEY", "")
    if not cheie:
        sys.exit("Setează STRIPE_SECRET_KEY (sk_test_... pentru test, sk_live_... pentru live).")
    cl = stripe.StripeClient(cheie)
    for plan, pid, stare in sincronizeaza(cl):
        print(f"{plan:10} {pid}  {stare}")
    if "--verifica" in sys.argv:
        for plan, cine, stare in verifica(cl, setari.din_mediu()):
            print(f"Checkout {plan:10} {cine:16} {stare}")


if __name__ == "__main__":
    main()
