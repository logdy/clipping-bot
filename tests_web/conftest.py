"""Aplicația pe o bază de date temporară, cu un client Stripe simulat (aceleași metode ca
stripe.StripeClient v17: v1.checkout.sessions.create/retrieve etc.) și notificări semnate cu
algoritmul real Stripe (stripe.WebhookSignature)."""
import itertools
import json
import re
import time
from types import SimpleNamespace

import pytest
import stripe
from fastapi.testclient import TestClient

from web import catalog, lucrari
from web.app import creeaza
from web.setari import Setari

URL = "http://testserver"
SECRET_WEBHOOK = "whsec_test_secret"


class _Obiect(dict):
    def to_dict(self):
        return json.loads(json.dumps(self))


class StripeSimulat:
    def __init__(self):
        self.sesiuni, self.abonamente, self.create = {}, {}, []
        self._n = itertools.count(1)
        s = self
        self.v1 = SimpleNamespace(
            prices=SimpleNamespace(list=self._preturi),
            checkout=SimpleNamespace(sessions=SimpleNamespace(create=self._creeaza, retrieve=self._citeste)),
            subscriptions=SimpleNamespace(retrieve=lambda sid, params=None: _Obiect(s.abonamente[sid])),
            billing_portal=SimpleNamespace(sessions=SimpleNamespace(
                create=lambda params=None: _Obiect(url=f"https://billing.stripe.com/p/{params['customer']}"))),
        )

    def _preturi(self, params=None):
        lk = params["lookup_keys"][0]
        return _Obiect(data=[{"id": f"price_{lk}", "lookup_key": lk}])

    def _creeaza(self, params=None):
        self.create.append(params)
        sid = f"cs_test_{next(self._n)}"
        lk = params["line_items"][0]["price"].removeprefix("price_")
        plan = catalog.dupa_lookup(lk)
        self.sesiuni[sid] = {
            "id": sid, "url": f"https://checkout.stripe.com/c/pay/{sid}", "mode": params["mode"],
            "payment_status": "unpaid", "status": "open",
            "client_reference_id": params["client_reference_id"], "metadata": params["metadata"],
            "customer": params.get("customer"), "amount_total": catalog.PLANURI[plan]["pret_centi"],
            "currency": "eur", "payment_intent": None, "invoice": None, "subscription": None,
            "line_items": {"data": [{"price": {"id": params["line_items"][0]["price"], "lookup_key": lk}}]},
        }
        return _Obiect(self.sesiuni[sid])

    def _citeste(self, sid, params=None):
        if sid not in self.sesiuni:
            raise stripe.InvalidRequestError("No such checkout.session", "id")
        return _Obiect(self.sesiuni[sid])

    def plateste(self, sid: str, client: str = "cus_test_1"):
        """Ce face Stripe când clientul plătește pe pagina Checkout."""
        ses = self.sesiuni[sid]
        n = next(self._n)
        ses.update(payment_status="paid", status="complete", customer=ses["customer"] or client)
        if ses["mode"] == "subscription":
            sub = f"sub_test_{n}"
            ses.update(invoice=f"in_test_{n}", subscription=sub)
            lk = ses["line_items"]["data"][0]["price"]["lookup_key"]
            self.abonamente[sub] = {"id": sub, "customer": ses["customer"], "status": "active",
                                    "metadata": ses["metadata"],
                                    "items": {"data": [{"price": {"lookup_key": lk},
                                                        "current_period_end": int(time.time()) + 30 * 86400}]}}
        else:
            ses["payment_intent"] = f"pi_test_{n}"
        return ses


def eveniment_semnat(tip: str, obiect: dict, eid: str | None = None) -> tuple:
    corp = json.dumps({"id": eid or f"evt_{time.time_ns()}", "type": tip, "data": {"object": obiect}})
    return corp, stripe.WebhookSignature.generate_signature_header(corp, SECRET_WEBHOOK)


@pytest.fixture
def setari(tmp_path):
    return Setari(mod="dev", url=URL, date=tmp_path / "date", stripe_cheie="sk_test_simulat",
                  stripe_webhook=SECRET_WEBHOOK, minute_gratuite=60)


@pytest.fixture
def stripe_sim():
    return StripeSimulat()


@pytest.fixture
def app(setari, stripe_sim):
    return creeaza(setari, stripe_cl=stripe_sim)


@pytest.fixture
def baza(app):
    return app.state.baza


def client_nou(app) -> TestClient:
    return TestClient(app, base_url=URL, headers={"Origin": URL})


@pytest.fixture
def client(app):
    return client_nou(app)


def ultimul_cod(setari, email: str) -> str:
    linii = (setari.date / "emailuri.log").read_text(encoding="utf-8").splitlines()
    for linie in reversed(linii):
        d = json.loads(linie)
        if d["catre"] == email:
            return re.search(r"\b(\d{6})\b", d["text"]).group(1)
    raise AssertionError("niciun cod trimis")


def logheaza(c: TestClient, setari, email: str = "ana@exemplu.ro") -> dict:
    assert c.post("/api/cod", json={"email": email}).status_code == 200
    r = c.post("/api/intra", json={"email": email, "cod": ultimul_cod(setari, email)})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def nod(baza):
    token = lucrari.nod_nou(baza, "pc-test")
    return {"Authorization": f"Bearer {token}"}
