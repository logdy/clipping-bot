"""stripe_setup: crearea prețurilor (idempotentă) și verificarea parametrilor Checkout."""
from types import SimpleNamespace

import pytest

from web import catalog, stripe_setup


class _Rez(dict):
    def to_dict(self):
        return dict(self)


class StripeInregistrat:
    """Ține minte apelurile; `cade_la` = numărul sesiunii Checkout la care Stripe ar refuza."""

    def __init__(self, cade_la=None):
        self.sesiuni, self.expirate, self.sterse, self.cade_la = [], [], [], cade_la
        self.v1 = SimpleNamespace(
            customers=SimpleNamespace(create=lambda params: _Rez(id="cus_proba"),
                                      delete=self.sterse.append),
            checkout=SimpleNamespace(sessions=SimpleNamespace(create=self._sesiune,
                                                              expire=self.expirate.append)),
            prices=SimpleNamespace(list=lambda params: _Rez(data=[{"id": "price_" + params["lookup_keys"][0]}])),
        )

    def _sesiune(self, params):
        if self.cade_la is not None and len(self.sesiuni) == self.cade_la:
            raise RuntimeError("Stripe: parametru invalid")
        self.sesiuni.append(params)
        return _Rez(id=f"cs_test_{len(self.sesiuni)}")


def test_verificarea_incearca_fiecare_plan_cu_parametrii_site_ului(setari):
    cl = StripeInregistrat()
    rez = stripe_setup.verifica(cl, setari)
    assert len(rez) == 2 * len(catalog.ORDINE) and all(r[2] == "ok" for r in rez)
    assert cl.expirate == [f"cs_test_{k}" for k in range(1, len(cl.sesiuni) + 1)]
    lunare = [p for p in cl.sesiuni if p["mode"] == "subscription"]
    assert len(lunare) == 2 * sum(catalog.PLANURI[k]["tip"] == "lunar" for k in catalog.ORDINE)
    assert all(p["tax_id_collection"] == {"enabled": True} for p in cl.sesiuni)
    assert any(p.get("customer") == "cus_proba" and p["customer_update"] == {"name": "auto"} for p in cl.sesiuni)
    assert cl.sterse == ["cus_proba"]


def test_clientul_de_proba_se_sterge_si_cand_stripe_refuza(setari):
    cl = StripeInregistrat(cade_la=3)
    with pytest.raises(RuntimeError):
        stripe_setup.verifica(cl, setari)
    assert cl.sterse == ["cus_proba"] and len(cl.expirate) == 3
