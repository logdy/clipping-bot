# AuraClipping: site-ul plătit (`web/`)

Produs separat de Studio. Studio (`clipbot/studio/`) rămâne unealta locală a proprietarului; site-ul
vinde același flux (`clipbot.editor.proces`) altor oameni.

## Cum e împărțit

```
 client (browser) ──HTTPS──> site pe VPS (web/app.py, FastAPI + SQLite)
                               │  conturi, minute, plăți Stripe, coada de lucrări, clipurile gata
                               │
                 nodul trage lucrări (HTTPS, token) ▲
                               │
 PC-ul cu placa video: web/nod.py  →  python -m web.nod _pipeline  →  clipbot (yt-dlp, Whisper,
                                                                     alegere momente, FFmpeg)
```

- **Site-ul nu procesează video.** Ține conturile, registrul de minute, plățile și coada. Un VPS
  mic ajunge.
- **Nodul** (`web/nod.py`, pornit cu `9_NOD_PROCESARE.bat`) rulează pe PC-ul cu GPU, cu IP de
  acasă (YouTube blochează IP-urile de datacenter). Cere o lucrare (`/nod/revendica`, lease 10
  min, prelungit la fiecare progres), află durata, rezervă minutele (`/durata`, 402 dacă nu
  ajung), rulează fluxul într-un proces copil (îl poate opri la anulare), pune filigranul pe
  clipurile gratuite, le urcă și raportează. Datele lui stau în `data_nod/`, separat de Studio;
  setările lui peste `config/editor.toml` sunt în `web/nod.toml` (subtitrări arse pe video).
- Clientul vede doar mesaje sigure (`mesaj_pentru_client`, `eroare_pentru_client`): fără căi,
  fără ieșirea FFmpeg, fără minusurile din motivul WOW.

## Banii

- Unitatea: 1 minut de sursă. Planurile: `catalog.py` (motivele: `docs_web/PRETURI.md`).
- `registru`: tabel numai-adăugare; fiecare mișcare are o cheie unică (`cumparare:<sesiune>`,
  `abonament:<factura>`, `rezervare:<lucrare>` …), deci aceeași plată livrată de două ori (pagina
  de succes + webhook, sau reîncercările Stripe) nu dă minute de două ori.
- Toate scrierile: `BEGIN IMMEDIATE` (`db.Baza.tranzactie`), deci verificarea soldului și
  cheltuiala nu se pot intercala. Testat cu 12 livrări simultane.
- `plati.livreaza` e singurul loc care dă minute pentru o plată; îl cheamă și pagina de succes, și
  webhook-ul (`checkout.session.completed`). Reînnoirile vin pe `invoice.paid`; anularea și
  rambursarea scad minutele rămase.
- Lucrările oprite pentru minute (`asteapta_credite`) repornesc singure după plată, fără filigran
  și cu prioritatea de client plătitor (Agenție 2, plătitor 1, gratuit 0).

## Securitate

CSP strict (fără scripturi/stiluri inline), cookie de sesiune `HttpOnly; SameSite=Lax` (+`Secure`
pe https), verificare Origin/Referer la orice scriere, intrare cu cod pe email (fără parole),
limite de încercări, linkuri acceptate doar dacă yt-dlp le recunoaște cu un extractor anume
(`surse.py`) și nu duc spre adrese interne (verificat și pe nod, după DNS), webhook Stripe verificat
cu semnătură și vechime.

## Previzualizare pe calculatorul proprietarului

`10_VEZI_SITE_PLATIT.bat` = `python -m web.demo`: site-ul pe `127.0.0.1:8800`, cu nodul adevărat
(pornit cu Python-ul din `.venv` al Studio) și plăți simulate (`demo.StripeSimulat`, pagina
`/_test/stripe/...`, webhook semnat local). Codul de intrare apare direct pe pagină: câmpul
`Setari.previzualizare` nu se citește din variabile de mediu, deci serverul adevărat nu-l poate
porni. Date separate: `data_previzualizare/`, `.venv-web/`. Studio și previzualizarea nu rulează
deodată (aceeași placă video).

## Revenirea la versiunea anterioară

- PC: `REVINO_LA_VERSIUNEA_ANTERIOARA.bat` trece codul pe commitul de dinainte de site
  (`1283bb3`, eticheta `inainte-de-site-platit`) și lasă `INAPOI_LA_VERSIUNEA_NOUA.bat` pentru
  drumul înapoi (același fișier, ramura aleasă după nume; rulează dintr-o copie din `%TEMP%` pentru
  că `git checkout` îl șterge). Datele nu sunt urmărite de git, deci nu se ating.
- Server: `deploy/actualizeaza_server.sh` copiază baza în `copii/inainte-de-actualizare/`, ține
  minte commitul vechi în `/var/lib/aura/versiunea_anterioara` și, dacă `web.app` nu se încarcă,
  pune singur codul vechi la loc. `deploy/revino_server.sh [commit]` revine (doar codul).

## Rulare locală

```bash
python -m venv .venv-web && .venv-web/bin/pip install -r tests_web/requirements.txt
.venv-web/bin/python -m pytest -q tests_web                 # 87 de teste, ~5 s
.venv-web/bin/ruff check web tests_web                      # configurare în web/ruff.toml
```

Site de probă cu Stripe simulat și nod fals (clipuri colorate făcute cu FFmpeg), fără nicio cheie:

```bash
.venv-web/bin/python -m tests_web.e2e.server_e2e --date /tmp/aura --port 8800 --nod fals
.venv-web/bin/python -m tests_web.e2e.flux_browser --date /tmp/aura --iesire /tmp/capturi
.venv-web/bin/python -m tests_web.e2e.accesibilitate --date /tmp/aura --axe node_modules/axe-core/axe.min.js --iesire /tmp/axe.json
```

`--nod real` pornește nodul adevărat (cere dependențele lui `clipbot` și FFmpeg ≥ 7).

## Comenzi pe server

```
python -m web porneste            site-ul (systemd: deploy/aura-web.service)
python -m web nod-nou NUME        token pentru un nod (afișat o singură dată)
python -m web curata              clipuri > 30 zile, încărcări uitate (zilnic: aura-zilnic.timer)
python -m web copie               copia bazei de date în AURA_DATE/copii (zilnic, ultimele 14)
python -m web palnie              pâlnia de conversie pe 30 de zile
python -m web.stripe_setup [--verifica]   produsele și prețurile în Stripe
```

Instalarea pe server și tot ce ține de conturi și chei: `DE_FACUT_LANSARE.md` și `deploy/`.
