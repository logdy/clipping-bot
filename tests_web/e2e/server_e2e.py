"""Site-ul pentru testele în browser: aplicația adevărată, cu Stripe simulat local.

Pagina /_test/stripe/<sesiune> ține locul Checkout-ului Stripe (care cere js.stripe.com, blocat
în mediul de test): la „Plătește” marchează sesiunea plătită, întoarce clientul la success_url
și trimite DUPĂ aceea notificarea semnată la /stripe/webhook (ca în realitate, notificarea poate
veni după pagina de succes; livrarea trebuie să fie o singură dată).

Nodul de test (--nod fals) folosește web.nod.proceseaza cu un pipeline care face clipuri MP4
reale cu FFmpeg; --nod real pornește `python -m web.nod` cu pipeline-ul clipbot adevărat.

    python -m tests_web.e2e.server_e2e --date DIR --port 8800 --nod fals
"""
import argparse
import html
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import uvicorn
from fastapi.responses import HTMLResponse, RedirectResponse

from tests_web.conftest import SECRET_WEBHOOK, StripeSimulat, _Obiect, eveniment_semnat
from web import catalog, lucrari, nod
from web.app import creeaza
from web.setari import Setari


class StripeLocal(StripeSimulat):
    def __init__(self, url):
        super().__init__()
        self.url = url

    def _creeaza(self, params=None):
        o = super()._creeaza(params)
        ses = self.sesiuni[o["id"]]
        ses["url"] = f"{self.url}/_test/stripe/{o['id']}"
        ses["_succes"] = params["success_url"]
        return _Obiect(ses)


PAGINA = """<!DOCTYPE html><html lang="ro"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Plată de test</title><link rel="stylesheet" href="/static/stil.css"></head>
<body><main class="pagina"><div class="cadru cadru-ingust">
<h1>Plată simulată (mediu de test)</h1>
<p>Aici ar fi pagina Stripe Checkout. {produs}: <strong>{suma}</strong>.</p>
<form method="post"><button class="btn btn-principal" type="submit" id="plateste">Plătește {suma}</button></form>
</div></main></body></html>"""


def adauga_stripe_test(app, stripe_sim: StripeLocal, url: str):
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
            corp, semn = eveniment_semnat("checkout.session.completed", dict(ses), f"evt_{sid}")
            cer = urllib.request.Request(f"{url}/stripe/webhook", data=corp.encode(), method="POST",
                                         headers={"Stripe-Signature": semn,
                                                  "Content-Type": "application/json"})
            urllib.request.urlopen(cer, timeout=10).read()

        threading.Thread(target=notificare, daemon=True).start()
        return RedirectResponse(ses["_succes"].replace("{CHECKOUT_SESSION_ID}", sid), 303)


def pipeline_ffmpeg(folder: Path, durata_clip=6):
    """Ce lasă proces.fa_clipuri pe disc, dar fără Whisper: clipuri 9:16 reale, cu sunet."""
    culori = ["0x22272e", "0x0f7b3f", "0x8a5a00", "0x2d3f73", "0x6b1f3a"]

    def rulare(ex, param):
        mid = f"e2e-{ex.lid}"
        out = folder / "missions" / mid / "output"
        out.mkdir(parents=True, exist_ok=True)
        recs = {}
        for n in range(1, int(param["numar"]) + 1):
            ex.trimite(20 + 15 * n, f"Randare clip {n}/{param['numar']} din 01:00 (WOW 80/100)...")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                            f"color=c={culori[n % 5]}:s=540x960:d={durata_clip}:r=30",
                            "-f", "lavfi", "-i", f"sine=f={300 + 60 * n}:d={durata_clip}",
                            "-vf", f"drawbox=x=40:y=700:w=460:h=90:color=0xffce1f@0.9:t=fill,"
                                   f"drawbox=x=40:y=160:w={80 * n}:h=40:color=white@0.8:t=fill",
                            "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                            "-movflags", "+faststart", str(out / f"clip_{n:02}.mp4")], check=True)
            recs[str(n)] = {"titlu_ecran": ["Cum a pierdut primul client", "Ce n-ar face din nou",
                                            "Banii din primul an", "Greșeala de la început",
                                            "Sfatul pentru cei de 20 de ani"][(n - 1) % 5],
                            "descriere": f"Momentul {n} din episod.\nTu ce ai fi făcut?\n#podcast #fyp",
                            "scor_wow": 90 - 4 * n, "durata": float(durata_clip),
                            "motiv_wow": "Începe cu o întrebare și se termină cu răspunsul."}
        (out / "clipuri.json").write_text(json.dumps(recs, ensure_ascii=False), encoding="utf-8")
        return {"mid": mid, "gata": True}
    return rulare


def nod_fals(url: str, token: str, folder: Path, durate: dict):
    """Ia lucrările ca un nod adevărat; durata sursei vine din `durate` (link -> secunde)."""
    site = nod.Site(url, token)
    nod.verifica_link = lambda u: u                                    # fără rețea în test
    nod.durata_link = lambda u: (durate.get(u, 20 * 60), f"Episodul de test ({u[-6:]})")

    def bucla():
        while True:
            try:
                lu = site.revendica()
                if lu:
                    nod.proceseaza(site, lu, folder, pipeline_ffmpeg(folder))
                    continue
            except Exception as e:
                print("nod fals:", e, flush=True)
            time.sleep(1)
    threading.Thread(target=bucla, daemon=True).start()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--port", type=int, default=8800)
    ap.add_argument("--nod", choices=["fals", "real", "niciunul"], default="fals")
    a = ap.parse_args()
    url = f"http://127.0.0.1:{a.port}"
    date = Path(a.date)
    s = Setari(mod="dev", url=url, date=date / "site", stripe_cheie="sk_test_simulat",
               stripe_webhook=SECRET_WEBHOOK, minute_gratuite=60)
    stripe_sim = StripeLocal(url)
    app = creeaza(s, stripe_cl=stripe_sim)
    adauga_stripe_test(app, stripe_sim, url)
    token = lucrari.nod_nou(app.state.baza, "e2e")
    (date / "nod_token.txt").write_text(token, encoding="utf-8")
    # linkul de paywall din flux_browser are 75 min (peste cele 60 gratuite); restul 20 min
    durate = {"https://www.youtube.com/watch?v=PAYWALL0001": 75 * 60,
              **json.loads(os.environ.get("E2E_DURATE", "{}"))}
    if a.nod == "fals":
        nod_fals(url, token, date / "nod", durate)
    elif a.nod == "real":
        env = {**os.environ, "AURA_SITE": url, "AURA_NOD_TOKEN": token,
               "AURA_NOD_DATE": str(date / "nod")}
        threading.Timer(2, lambda: subprocess.Popen([sys.executable, "-m", "web.nod"], env=env)).start()
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
