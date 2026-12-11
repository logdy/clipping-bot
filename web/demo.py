"""Previzualizarea locală a site-ului plătit, pe calculatorul proprietarului (10_VEZI_SITE_PLATIT.bat).

Site-ul adevărat, cu două diferențe: plata e simulată (nu se încasează nimic, nu trebuie cheie
Stripe) și codul de intrare apare pe ecran (nu trebuie email). Clipurile le face nodul adevărat
(`web.nod`) pe placa video, pornit cu Python-ul lui Studio (`--python-nod`), deci se văd clipuri
reale din linkurile sau fișierele tale. Datele stau în `data_previzualizare/`, separat de Studio
și de site-ul de pe server. Ascultă doar pe 127.0.0.1 (nu e accesibil din rețea).

    python -m web.demo [--port 8800] [--date data_previzualizare] [--python-nod .venv\\Scripts\\python.exe]

Stripe-ul simulat de aici îl folosesc și testele (tests_web), ca să nu existe două variante."""
import argparse
import html
import itertools
import json
import os
import subprocess
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from types import SimpleNamespace

import stripe

from . import catalog, lucrari
from .setari import RADACINA, Setari

SECRET_WEBHOOK = "whsec_previzualizare_locala"  # noqa: S105 (nu e o cheie: doar pe 127.0.0.1)


class _Obiect(dict):
    def to_dict(self):
        return json.loads(json.dumps(self))


class StripeSimulat:
    """Partea din StripeClient pe care o folosește site-ul, ținută în memorie. Cu `url_pagina`,
    Checkout trimite clientul la pagina locală /_test/stripe/<sesiune> (vezi `adauga_plata_simulata`)."""

    def __init__(self, url_pagina: str | None = None):
        self.sesiuni, self.abonamente, self.create = {}, {}, []
        self.url_pagina = url_pagina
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
        url = (f"{self.url_pagina}/_test/stripe/{sid}" if self.url_pagina
               else f"https://checkout.stripe.com/c/pay/{sid}")
        self.sesiuni[sid] = {
            "id": sid, "url": url, "mode": params["mode"],
            "payment_status": "unpaid", "status": "open",
            "client_reference_id": params["client_reference_id"], "metadata": params["metadata"],
            "customer": params.get("customer"), "amount_total": catalog.PLANURI[plan]["pret_centi"],
            "currency": "eur", "payment_intent": None, "invoice": None, "subscription": None,
            "line_items": {"data": [{"price": {"id": params["line_items"][0]["price"], "lookup_key": lk}}]},
            "_succes": params["success_url"],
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
            sfarsit = int(time.time()) + 30 * 86400
            self.abonamente[sub] = {"id": sub, "customer": ses["customer"], "status": "active",
                                    "metadata": ses["metadata"],
                                    "items": {"data": [{"price": {"lookup_key": lk},
                                                        "current_period_end": sfarsit}]}}
        else:
            ses["payment_intent"] = f"pi_test_{n}"
        return ses


def eveniment_semnat(tip: str, obiect: dict, secret: str, eid: str | None = None) -> tuple:
    """Notificare Stripe (webhook) semnată exact ca de Stripe."""
    corp = json.dumps({"id": eid or f"evt_{time.time_ns()}", "type": tip, "data": {"object": obiect}})
    return corp, stripe.WebhookSignature.generate_signature_header(corp, secret)


PAGINA = """<!DOCTYPE html><html lang="ro"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Plată simulată</title><link rel="icon" href="/favicon.ico">
<link rel="stylesheet" href="/static/stil.css"></head>
<body><main class="pagina"><div class="cadru cadru-ingust">
<h1>Plată simulată</h1>
<p>Pe site-ul adevărat, aici e pagina de plată Stripe (card, Apple Pay, Google Pay).
În previzualizare nu se încasează nimic. {produs}: <strong>{suma}</strong>.</p>
<form method="post">
<button class="btn btn-principal" type="submit" id="plateste">Plătește {suma}</button></form>
</div></main></body></html>"""


def adauga_plata_simulata(app, stripe_sim: StripeSimulat, url: str, secret: str) -> None:
    """Pagina care ține locul Checkout-ului: la „Plătește” marchează sesiunea plătită, întoarce
    clientul la pagina de succes și trimite DUPĂ aceea notificarea semnată la /stripe/webhook (ca în
    realitate, notificarea poate veni după pagina de succes; minutele se dau o singură dată)."""
    from fastapi.responses import HTMLResponse, RedirectResponse

    @app.get("/_test/stripe/{sid}", response_class=HTMLResponse)
    def pagina(sid: str):
        ses = stripe_sim.sesiuni[sid]
        plan = catalog.dupa_lookup(ses["line_items"]["data"][0]["price"]["lookup_key"])
        return PAGINA.format(produs=html.escape(catalog.PLANURI[plan]["nume"]),
                             suma=catalog.euro(ses["amount_total"]))

    @app.post("/_test/stripe/{sid}")
    def plateste(sid: str):
        ses = stripe_sim.plateste(sid)

        def notificare():
            time.sleep(1.5)
            corp, semn = eveniment_semnat("checkout.session.completed", dict(ses), secret, f"evt_{sid}")
            cer = urllib.request.Request(  # noqa: S310 (adresa locală a previzualizării)
                f"{url}/stripe/webhook", data=corp.encode(), method="POST",
                headers={"Stripe-Signature": semn, "Content-Type": "application/json"})
            urllib.request.urlopen(cer, timeout=10).read()  # noqa: S310  # nosec B310

        threading.Thread(target=notificare, daemon=True).start()
        return RedirectResponse(ses["_succes"].replace("{CHECKOUT_SESSION_ID}", sid), 303)


def porneste_nodul(python_nod: str, url: str, token: str, folder: Path) -> subprocess.Popen:
    env = {**os.environ, "AURA_SITE": url, "AURA_NOD_TOKEN": token, "AURA_NOD_DATE": str(folder)}
    extra = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
             else {"start_new_session": True})
    return subprocess.Popen([python_nod, "-m", "web.nod"], env=env, cwd=RADACINA.parent, **extra)


def main() -> None:
    import uvicorn

    from . import nod
    from .app import creeaza

    ap = argparse.ArgumentParser(prog="python -m web.demo")
    ap.add_argument("--port", type=int, default=8800)
    ap.add_argument("--date", type=Path, default=RADACINA.parent / "data_previzualizare")
    ap.add_argument("--python-nod", help="Python-ul cu dependențele Studio (fără el nu se fac clipuri)")
    ap.add_argument("--fara-browser", action="store_true")
    a = ap.parse_args()
    url = f"http://127.0.0.1:{a.port}"
    s = Setari(mod="dev", url=url, date=a.date / "site", stripe_cheie="sk_test_previzualizare",
               stripe_webhook=SECRET_WEBHOOK, previzualizare=True)
    stripe_sim = StripeSimulat(url_pagina=url)
    app = creeaza(s, stripe_cl=stripe_sim)
    adauga_plata_simulata(app, stripe_sim, url, SECRET_WEBHOOK)
    procese = []
    if a.python_nod:
        token = lucrari.nod_nou(app.state.baza, "previzualizare")
        # nodul pornește după site, ca prima lui cerere să nu dea de un port închis
        threading.Timer(2, lambda: procese.append(
            porneste_nodul(a.python_nod, url, token, a.date / "nod"))).start()
    if not a.fara_browser:
        threading.Timer(3, webbrowser.open, (url,)).start()
    nodul = ("Nodul face clipurile pe placa video." if a.python_nod
             else "Fără nod: lucrările rămân în coadă.")
    print(f"\n  Previzualizare: {url}\n  Plățile sunt simulate, codul de intrare apare pe ecran."
          f"\n  {nodul}\n  Oprești cu Ctrl+C sau închizând fereastra.\n", flush=True)
    try:
        uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")
    finally:
        for p in procese:
            nod.opreste(p)


if __name__ == "__main__":
    main()
