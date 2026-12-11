"""Aplicația pe o bază de date temporară, cu un client Stripe simulat (aceleași metode ca
stripe.StripeClient v17: v1.checkout.sessions.create/retrieve etc.) și notificări semnate cu
algoritmul real Stripe (stripe.WebhookSignature)."""
import json
import re

import pytest
from fastapi.testclient import TestClient

from web import demo, lucrari
from web.app import creeaza
from web.demo import StripeSimulat
from web.setari import Setari

URL = "http://testserver"
SECRET_WEBHOOK = "whsec_test_secret"


def eveniment_semnat(tip: str, obiect: dict, eid: str | None = None) -> tuple:
    return demo.eveniment_semnat(tip, obiect, SECRET_WEBHOOK, eid)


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
