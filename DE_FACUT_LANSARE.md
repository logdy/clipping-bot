# Ce ai de făcut ca AuraClipping să primească clienți plătitori

Codul site-ului e gata și testat (vezi „Ce a fost verificat” la final). Ce urmează cere conturile,
banii sau semnătura ta, deci nu le pot face eu. Ordinea contează: fiecare pas îl folosește pe cel
dinainte. Timp estimat: o după-amiază, plus 1-3 zile de așteptare la Stripe și la domeniu.

Costuri fixe la pornire: ~5 €/lună serverul, ~10 €/an domeniul. Restul (Stripe, emailuri) e la
tranzacție sau gratuit la început.

---

## 0. Vezi site-ul pe calculatorul tău (fără server, fără bani)

După ce unești PR-ul pe `main`: dublu clic pe **`10_VEZI_SITE_PLATIT.bat`**. Prima dată instalează
ce-i trebuie (câteva minute), apoi se deschide site-ul în browser la `http://127.0.0.1:8800`.

- Codul de intrare apare direct pe pagină (pe site-ul adevărat vine pe email).
- Plățile sunt simulate: butonul de plată duce la o pagină „Plată simulată”, nu la Stripe, și nu
  se încasează nimic.
- Clipurile le face PC-ul tău, ca pe site-ul adevărat (nodul pornește singur). Închide Studio
  înainte: amândouă folosesc placa video.
- Datele previzualizării stau în `data_previzualizare/`; proiectele din Studio nu sunt atinse.
- Oprești cu Ctrl+C sau închizând fereastra neagră.

## 1. Fă repo-ul privat (5 minute, înainte de orice altceva)

Codul site-ului cu plăți nu trebuie să fie public.

1. GitHub → repo-ul `clipping-bot` → **Settings** → jos de tot, **Danger Zone** → **Change
   repository visibility** → **Make private**.
2. Pe PC și pe laptop, prima dată când rulează `3_PORNESTE_SITE.bat` sau
   `ACTUALIZEAZA_DE_PE_GITHUB.bat`, Windows îți cere să intri în GitHub (fereastra „Git Credential
   Manager”). Intri o dată, apoi merge ca înainte.

## 2. Domeniul

1. Alege numele. `auraclipping.ro` e propunerea mea; **verifică întâi** că e liber (la orice
   registrar .ro) și că nu există o marcă înregistrată asemănătoare: caută „AuraClipping” pe
   [OSIM](https://www.osim.ro) și [EUIPO eSearch](https://euipo.europa.eu/eSearch/). „Aura” e un
   cuvânt folosit de multe firme; dacă găsești o marcă pe video/software, alege alt nume acum, nu
   după ce ai clienți.
2. Cumpără domeniul (și varianta `www`, vine automat).

## 3. Serverul (VPS)

Site-ul are nevoie de un calculator mereu pornit, cu adresă publică. Nu face procesarea video
(aceea rămâne pe PC-ul tău, pasul 8), deci ajunge cel mai mic server.

1. Ia un VPS cu **Ubuntu 24.04**, 2 GB RAM, ~40 GB disc, în UE (ex. Hetzner, ~5 €/lună). Bifează
   și opțiunea de backup automat dacă e ieftină.
2. La registrarul domeniului, în DNS: înregistrare **A** pentru `@` și pentru `www` → adresa IP
   a serverului.
3. Pe server (terminalul din panoul furnizorului sau `ssh root@IP`):

   ```bash
   git clone https://github.com/logdy/clipping-bot.git /opt/aura/clipping-bot
   ```

   Repo-ul fiind privat, la parolă pui un **token** GitHub, nu parola contului: GitHub → avatar →
   Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate:
   doar repo-ul `clipping-bot`, permisiunea **Contents: Read-only**.

   ```bash
   bash /opt/aura/clipping-bot/deploy/instaleaza_server.sh auraclipping.ro
   ```

   (cu domeniul tău). Scriptul instalează tot, pornește HTTPS-ul și îți spune unde completezi
   cheile: `/etc/aura/aura.env`. Pașii 4–6 îți dau ce scrii acolo.

## 4. Stripe (încasările)

### 4a. Contul

1. În [dashboard.stripe.com](https://dashboard.stripe.com) termină **activarea contului** (datele
   SRL-ului, reprezentantul, contul bancar).
2. **Pune un cont bancar în EUR (IBAN EUR)** pentru plăți. Prețurile sunt în euro; cu cont doar în
   lei, Stripe ia încă **2 %** pentru conversie la fiecare plată (comisionul normal pentru carduri
   din UE e 1,5 % + 1 leu).
3. Settings → **Public details**: numele afișat „AuraClipping”, site-ul, emailul de suport.
   Settings → **Branding**: logo și culoarea (galben `#FFCE1F`), ca pagina de plată să arate ca
   site-ul.

### 4b. Întâi în modul TEST (obligatoriu, 15 minute)

1. Stripe → comută **Test mode** → Developers → API keys → copiază **Secret key** (`sk_test_...`).
2. Pune-o în `/etc/aura/aura.env` la `STRIPE_SECRET_KEY`, apoi pe server:

   ```bash
   cd /opt/aura/clipping-bot && set -a && . /etc/aura/aura.env && set +a && /opt/aura/venv/bin/python -m web.stripe_setup --verifica
   ```

   Creează cele 4 produse (Pachet, Creator, Pro, Agenție) și încearcă câte o pagină de plată
   pentru fiecare, fără să încaseze nimic. Toate liniile trebuie să se termine cu `ok`.
3. Developers → **Webhooks** → Add endpoint:
   - URL: `https://DOMENIUL-TĂU/stripe/webhook`
   - evenimente: `checkout.session.completed`, `checkout.session.async_payment_succeeded`,
     `invoice.paid`, `customer.subscription.created`, `customer.subscription.updated`,
     `customer.subscription.deleted`, `charge.refunded`
   - copiază **Signing secret** (`whsec_...`) în `STRIPE_WEBHOOK_SECRET`.
4. Settings → Billing → **Customer portal**: activează anularea abonamentului (la sfârșitul
   perioadei), schimbarea cardului, istoricul facturilor și **schimbarea planului** între
   Creator / Pro / Agenție.
5. `systemctl restart aura-web`, apoi pe site: cont nou → lucrare → cumpără Pachet cu cardul de
   test `4242 4242 4242 4242`, orice dată viitoare, orice CVC. Minutele trebuie să apară imediat.
   Apoi cumpără Pro, apoi **Abonament și facturi** → anulează. Dacă ceva nu merge:
   `journalctl -u aura-web -n 50`.

### 4c. Trecerea pe LIVE

Repetă 4b.1–4b.4 cu Test mode oprit (cheia `sk_live_...`, un webhook nou pe live cu alt
`whsec_...`). Prima plată reală fă-o tu, cu Pachetul de 9 €, și dă-ți banii înapoi din Stripe
(Payments → Refund): verifici și rambursarea, care scade minutele din cont.

## 5. Emailurile cu codul de intrare

Clienții intră cu un cod primit pe email (fără parole), deci fără email nu intră nimeni.

1. Cont pe [resend.com](https://resend.com) → **Domains** → adaugă domeniul → pune în DNS
   înregistrările pe care ți le arată (durează de la minute la câteva ore).
2. **API Keys** → creează una cu drept de trimitere → în `RESEND_API_KEY`.
3. `AURA_EMAIL_DE` rămâne `"AuraClipping <salut@DOMENIUL-TĂU>"`.

(Alternativă: orice server SMTP, în `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PAROLA`.)

## 6. Datele firmei

În `/etc/aura/aura.env`: `AURA_FIRMA_NUME`, `AURA_FIRMA_CUI`, `AURA_FIRMA_REG` (nr. Registrul
Comerțului), `AURA_FIRMA_ADRESA`, `AURA_EMAIL_CONTACT`. Apar în subsolul fiecărei pagini, în
Termeni și în Politica de retur (sunt obligatorii pentru un magazin online). `AURA_ADMIN_EMAILS` =
emailul tău: vezi pe `/admin/palnie` câți vizitatori ajung la fiecare pas, încasările și dacă nodul
e pornit.

După ce completezi tot: `systemctl restart aura-web`. Dacă lipsește ceva, site-ul nu pornește și
`journalctl -u aura-web -n 30` îți spune exact ce.

## 7. Contabilul și avocatul (înainte de primul client real)

Du-le asta:

- **TVA:** prețurile de pe site **includ TVA 21 %** (9 € = 7,44 € + TVA). Pentru clienți persoane
  fizice din alte țări UE, peste pragul de 10.000 €/an vânzări transfrontaliere se aplică TVA-ul
  țării clientului (**OSS**). Firmele din UE cu cod de TVA valid → taxare inversă. Pe pagina de
  plată clientul poate bifa „Cumpăr ca firmă” și își trece denumirea și codul fiscal; le găsești
  în Stripe la client. **Stripe Tax** (`AURA_STRIPE_TAX=1`) poate calcula TVA-ul automat, dar are
  cost pe tranzacție și cere configurare în Stripe: hotărâți împreună.
- **Facturi:** Stripe trimite chitanța, dar factura fiscală românească (inclusiv **e-Factura**)
  trebuie emisă din programul vostru de facturare (SmartBill, Oblio etc.). Întreabă dacă se poate
  lega automat de Stripe sau se face lunar din exportul Stripe.
- **Avocat:** citiți împreună `/termeni`, `/confidentialitate` și `/retur` de pe site. Puncte de
  verificat: renunțarea la dreptul de retragere pentru conținut digital (bifa de pe pagina de
  plată), GDPR (ce date ținem, 30 de zile pentru clipuri, Stripe și Resend ca împuterniciți),
  răspunderea clientului pentru drepturile asupra videourilor pe care le încarcă.

## 8. Nodul de procesare (PC-ul tău cu placa video)

Site-ul doar primește comenzi; clipurile le face PC-ul tău, ca în Studio. Fără nod pornit,
lucrările clienților stau „În coadă”.

1. Pe server: `cd /opt/aura/clipping-bot && set -a && . /etc/aura/aura.env && set +a && /opt/aura/venv/bin/python -m web nod-nou PC-ACASA`
   → afișează un token (o singură dată; păstrează-l).
2. Pe PC: dublu clic pe **`9_NOD_PROCESARE.bat`** → îți cere adresa site-ului
   (`https://DOMENIUL-TĂU`) și tokenul. Le ține minte în `data_nod/` (nu ajunge pe GitHub).
3. Lasă fereastra deschisă cât vrei să proceseze. **Nu rula Studio și nodul în același timp**:
   amândouă folosesc placa video de 6 GB.
4. Laptopul poate fi al doilea nod (alt token: `nod-nou LAPTOP`).

Gemini e **oprit** pe nod: cheia ta e pe nivelul gratuit, unde Google poate folosi datele trimise,
iar acolo ar ajunge videourile clienților. Pornește-l (`AURA_NOD_GEMINI=1`) doar cu o cheie pe
nivelul plătit, după ce citești termenii Gemini API, și spune-mi înainte: prima pagină și politica
de confidențialitate promit acum că videourile nu pleacă la servicii externe de AI, deci trebuie
schimbate odată cu el. Până atunci, titlurile le face AI-ul local (Ollama), ca în Studio.

## 9. Clipuri demo reale pe prima pagină (cea mai mare pârghie pentru vânzări)

Acum pagina principală arată o schemă (etichetată ca schemă), pentru că nu am niciun video cu
drepturi pe care să-l pot arăta. Un vizitator sceptic crede un clip real mai mult decât orice text.
Fă un episod scurt al tău (sau cere în scris acordul unui creator), trece-l prin site și trimite-mi
episodul + cele mai bune 3 clipuri: le pun pe prima pagină, „înainte → după”.

## 10. Lunar

- Verifică prețurile concurenților din tabelul de pe `/preturi` (data verificării e scrisă acolo)
  și spune-mi dacă s-au schimbat.
- Copiile bazei de date se fac zilnic în `/var/lib/aura/copii/` (ultimele 14). Ține și o copie în
  afara serverului (backupul furnizorului sau, o dată pe săptămână, descarcă folderul).
- Actualizări de cod pe server: `bash /opt/aura/clipping-bot/deploy/actualizeaza_server.sh`.
- Discul: pe `/admin/palnie` vezi cât e ocupat. Un clip real are ~40–60 MB și stă 30 de zile, deci
  un client Pro care își folosește toate minutele ocupă ~10 GB. Peste 80 % (pagina te avertizează),
  mărește discul sau adaugă un volum la furnizorul serverului.

---

## Dacă ceva nu merge: revenirea la versiunea anterioară

**Pe PC (Studio):** dublu clic pe **`REVINO_LA_VERSIUNEA_ANTERIOARA.bat`**. Codul se întoarce la
versiunea de dinainte de site-ul plătit (11 dec 2026); proiectele, clipurile și setările rămân.
Studio pornește ca de obicei, doar că nu se mai actualizează singur (scrie „Nu am putut actualiza
acum”, e normal). Când vrei din nou versiunea nouă: **`INAPOI_LA_VERSIUNEA_NOUA.bat`** (apare
lângă celelalte după revenire).

**Pentru toată lumea (PC, laptop, server):** pe GitHub, la PR-ul unit, butonul **Revert** face un
PR nou care anulează schimbările; îl unești și rulezi `ACTUALIZEAZA_DE_PE_GITHUB.bat`. Sau îmi
scrii „revino” și îl fac eu.

**Pe server:** `actualizeaza_server.sh` face o copie a bazei de date înainte de fiecare actualizare
și, dacă versiunea nouă nu pornește, pune singur la loc versiunea veche. Dacă pornește, dar ceva
nu merge: `bash /opt/aura/clipping-bot/deploy/revino_server.sh` (se întoarce la versiunea de
dinainte de ultima actualizare; clienții, minutele și plățile rămân).

---

## Ce a fost verificat deja (11 dec 2026)

- 87 de teste automate pentru site și nod: plăți livrate o singură dată (12 livrări simultane ale
  aceleiași plăți → minutele intră o dată), notificări Stripe cu semnătură greșită respinse,
  rambursări, anulări, nod căzut, lucrare anulată în timpul procesării, încărcări de fișiere.
- Flux complet în browser, desktop și telefon: pagina principală → cont → lucrare → clipuri →
  descărcare → paywall → plată în 3 clicuri → sold actualizat → abonament → portal. 0 erori.
- Lighthouse 100 la Performance, Accessibility și Best Practices pe toate paginile publice; axe
  (WCAG 2.1 AA): 0 probleme pe 20 de pagini.
- Procesare reală: un video de 3,5 min în română, încărcat pe site, a ieșit în 3 clipuri 9:16 cu
  subtitrări și filigran, prin nod.
- Previzualizarea (`10_VEZI_SITE_PLATIT.bat`, pornită aici pe Linux cu nodul adevărat): cod completat
  pe pagină, un video procesat real, plată simulată cu minutele adăugate, 0 erori.
- Revenirea pe server, într-un server simulat: actualizare bună, revenire, actualizare stricată
  (versiunea veche pusă la loc singură), versiune inexistentă (refuzată). Pe PC, pașii git ai
  `REVINO_LA_VERSIUNEA_ANTERIOARA.bat` au fost încercați pe o copie a repo-ului (datele rămân);
  fișierul `.bat` în sine n-a putut fi rulat aici (nu e Windows).
- Plata a fost testată cu un Stripe simulat, nu cu Stripe-ul real: de aceea pasul 4b e obligatoriu.
