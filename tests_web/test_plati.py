"""Checkout, livrarea idempotentă, notificările semnate, reînnoirea, anularea, rambursarea."""
import threading

from tests_web.conftest import eveniment_semnat, logheaza
from web import credite, plati


def _sold(baza, uid=1):
    with baza.citire() as c:
        return credite.sold(c, uid)


def test_fara_acord_nu_se_poate_plati(client, setari):
    logheaza(client, setari)
    r = client.post("/api/plata", json={"plan": "pachet", "acord": False})
    assert r.status_code == 400 and "acord" in r.json()["eroare"]


def test_fara_cont_plata_trimite_la_intrare(client):
    r = client.post("/api/plata", json={"plan": "pro", "acord": True})
    assert r.status_code == 401 and r.json()["urm"].startswith("/intra?urm=/preturi")


def test_pachet_cumparat_cap_coada(client, setari, stripe_sim, baza):
    logheaza(client, setari)
    r = client.post("/api/plata", json={"plan": "pachet", "acord": True})
    assert r.status_code == 200 and r.json()["url"].startswith("https://checkout.stripe.com/")
    params = stripe_sim.create[-1]
    assert params["mode"] == "payment" and params["customer_email"] == "ana@exemplu.ro"
    assert params["customer_creation"] == "always" and params["client_reference_id"] == "1"
    assert params["tax_id_collection"] == {"enabled": True} and "customer_update" not in params
    sid = list(stripe_sim.sesiuni)[-1]
    # întoarcere înainte de plată: nimic
    assert "se confirmă" in client.get(f"/plata/gata?sesiune={sid}").text
    assert _sold(baza)["total"] == 60
    stripe_sim.plateste(sid)
    pag = client.get(f"/plata/gata?sesiune={sid}").text
    assert "Plata a fost primită" in pag and "180 min" in pag
    client.get(f"/plata/gata?sesiune={sid}")          # reîncărcarea paginii nu dă de două ori
    assert _sold(baza)["total"] == 180


def test_livrarea_simultana_din_notificare_si_pagina(client, setari, stripe_sim, baza, app):
    logheaza(client, setari)
    client.post("/api/plata", json={"plan": "pachet", "acord": True})
    sid = list(stripe_sim.sesiuni)[-1]
    stripe_sim.plateste(sid)
    start = threading.Barrier(12)

    def livreaza():
        start.wait()
        plati.livreaza(baza, sid, stripe_sim)

    fire = [threading.Thread(target=livreaza) for _ in range(12)]
    for f in fire:
        f.start()
    for f in fire:
        f.join()
    assert _sold(baza)["total"] == 180


def test_notificare_cu_semnatura_gresita_e_respinsa(client):
    corp, _ = eveniment_semnat("checkout.session.completed", {"id": "cs_test_1"})
    r = client.post("/stripe/webhook", content=corp, headers={"Stripe-Signature": "t=1,v1=abc"})
    assert r.status_code == 400


def test_notificare_veche_e_respinsa(client):
    import stripe
    corp, _ = eveniment_semnat("checkout.session.completed", {"id": "cs_test_1"})
    vechi = stripe.WebhookSignature.generate_signature_header(corp, "whsec_test_secret", timestamp=1)
    assert client.post("/stripe/webhook", content=corp, headers={"Stripe-Signature": vechi}).status_code == 400


def test_abonament_notificari_reinnoire_si_anulare(client, setari, stripe_sim, baza):
    logheaza(client, setari)
    client.post("/api/plata", json={"plan": "creator", "acord": True})
    assert stripe_sim.create[-1]["mode"] == "subscription"
    sid = list(stripe_sim.sesiuni)[-1]
    ses = stripe_sim.plateste(sid)
    corp, sem = eveniment_semnat("checkout.session.completed", {"id": sid}, "evt_1")
    assert client.post("/stripe/webhook", content=corp, headers={"Stripe-Signature": sem}).json()["rezultat"] == "platita"
    assert client.post("/stripe/webhook", content=corp, headers={"Stripe-Signature": sem}).json()["rezultat"] == "deja tratat"
    s = _sold(baza)
    assert (s["abonament"], s["pachet"]) == (300, 60)
    # prima factură vine și ca invoice.paid: aceeași factură, nimic în plus
    fac = {"id": ses["invoice"], "customer": ses["customer"], "subscription": ses["subscription"]}
    corp, sem = eveniment_semnat("invoice.paid", fac)
    client.post("/stripe/webhook", content=corp, headers={"Stripe-Signature": sem})
    assert _sold(baza)["abonament"] == 300
    # a doua lună (forma nouă a facturii: parent.subscription_details): se resetează la 300
    with baza.tranzactie() as c:
        credite.rezerva(c, 1, 250, "L1")
    fac2 = {"id": "in_luna2", "customer": ses["customer"],
            "parent": {"subscription_details": {"subscription": ses["subscription"]}}}
    corp, sem = eveniment_semnat("invoice.paid", fac2)
    assert client.post("/stripe/webhook", content=corp, headers={"Stripe-Signature": sem}).json()["rezultat"] == "minute abonament"
    assert _sold(baza)["abonament"] == 300
    # al doilea abonament e refuzat cât timp primul e activ
    assert client.post("/api/plata", json={"plan": "pro", "acord": True}).status_code == 409
    # anulare la sfârșitul perioadei
    corp, sem = eveniment_semnat("customer.subscription.deleted", stripe_sim.abonamente[ses["subscription"]])
    client.post("/stripe/webhook", content=corp, headers={"Stripe-Signature": sem})
    s = _sold(baza)
    assert (s["abonament"], s["pachet"]) == (0, 60)
    assert "Abonament Creator" not in client.get("/panou").text
    # portalul de abonament
    assert client.post("/api/portal", json={}).json()["url"].startswith("https://billing.stripe.com/")


def test_rambursare_pachet_scade_minutele(client, setari, stripe_sim, baza):
    logheaza(client, setari)
    client.post("/api/plata", json={"plan": "pachet", "acord": True})
    sid = list(stripe_sim.sesiuni)[-1]
    ses = stripe_sim.plateste(sid)
    client.get(f"/plata/gata?sesiune={sid}")
    charge = {"id": "ch_1", "payment_intent": ses["payment_intent"], "amount": 900, "amount_refunded": 900}
    corp, sem = eveniment_semnat("charge.refunded", charge)
    assert client.post("/stripe/webhook", content=corp, headers={"Stripe-Signature": sem}).json()["rezultat"] == "rambursare -120 min"
    assert _sold(baza)["total"] == 60


def test_plan_inexistent(client, setari):
    logheaza(client, setari)
    assert client.post("/api/plata", json={"plan": "gratis-pe-viata", "acord": True}).status_code == 400


def test_sesiune_falsa_la_intoarcere(client):
    assert "invalidă" in client.get("/plata/gata?sesiune=../../x").text


def test_plata_reusita_numarata_o_data(client, setari, baza, stripe_sim):
    """Pagina de succes reîncărcată și notificarea Stripe livrează aceeași plată: pâlnia o
    numără o singură dată."""
    from tests_web.conftest import eveniment_semnat
    logheaza(client, setari)
    client.post("/api/plata", json={"plan": "pachet", "acord": True})
    sid = list(stripe_sim.sesiuni)[-1]
    ses = stripe_sim.plateste(sid)
    for _ in range(3):
        client.get(f"/plata/gata?sesiune={sid}")
    corp, semn = eveniment_semnat("checkout.session.completed", dict(ses))
    client.post("/stripe/webhook", content=corp, headers={"Stripe-Signature": semn})
    with baza.citire() as c:
        n = c.execute("SELECT COUNT(*) FROM evenimente WHERE nume='plata_reusita'").fetchone()[0]
    assert n == 1


def test_a_doua_plata_refoloseste_clientul_stripe_si_cere_denumirea_firmei(client, setari, stripe_sim, baza):
    logheaza(client, setari)
    client.post("/api/plata", json={"plan": "pachet", "acord": True})
    sid = list(stripe_sim.sesiuni)[-1]
    stripe_sim.plateste(sid)
    client.get(f"/plata/gata?sesiune={sid}")
    client.post("/api/plata", json={"plan": "pachet", "acord": True})
    params = stripe_sim.create[-1]
    assert params["customer"].startswith("cus_") and "customer_email" not in params
    assert params["customer_update"] == {"name": "auto"} and params["tax_id_collection"]["enabled"]
