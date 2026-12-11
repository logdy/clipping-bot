# Cum aducem clienți (fără buget, apoi cu puțin buget)

## Poziționarea, într-o frază

**„Clipuri verticale din podcastul tău, cu subtitrări în română corectă. Primele 60 de minute
gratuit.”**

Nu „AI revoluționar”, nu „OpusClip românesc” în reclame (marcă străină, nu ne legăm de ea), ci ce
primește omul: clipuri gata de postat, în română cu diacritice, din materialul lui.

## Cui vindem, în ordinea în care îi abordăm

1. **Podcasturi românești de pe YouTube cu 1.000–100.000 de abonați** care postează rar Shorts sau
   deloc. Au material lung, nu au editor, iar clipurile le aduc abonați. Planul potrivit: Creator
   sau Pro.
2. **Agenții mici de social media** (2–10 oameni) care fac TikTok/Reels pentru clienți. Plătesc
   ore de editare; Agenția (69 €) le înlocuiește o parte. Vor factură pe firmă (pagina de plată
   are „Cumpăr ca firmă”).
3. **Creatori care fac live-uri sau vlog-uri lungi** (gaming, discuții, educație).

Nu țintim pagini care taie emisiunile altora: nu au drepturile, iar Termenii le interzic.

## Ce faci în primele 4 săptămâni (0 €)

### 1. Demonstrația trimisă direct (cel mai eficient; 1 oră pe zi)

1. Fă o listă cu 100 de podcasturi din categoria 1 (YouTube → caută „podcast” + subiect, filtru
   România; notează numele, ultimul episod, emailul din „Despre”).
2. Pentru 5 pe zi: ia ultimul lor episod, fă 3 clipuri **cu Studio pe PC-ul tău** (fără filigran,
   nu-ți consumă nimic) și trimite-le **doar lor**, în privat (email sau mesaj), nu le publica.
3. Mesajul, scurt:
   > Salut, [nume]. Am scos 3 clipuri verticale din episodul „[titlu]”, cu subtitrări în română:
   > [link Google Drive/WeTransfer]. Le poți posta, sunt ale tale. Dacă vrei să le faci singur din
   > fiecare episod, primele 60 de minute pe [domeniu] sunt gratuite.
4. Notează cine răspunde. La 3 zile, un singur mesaj de revenire.

Ce câștigi: omul vede rezultatul pe materialul lui înainte de orice cont. Dacă 3 din 100 devin
clienți Pro, ai 87 €/lună recurent dintr-o lună de mesaje.

### 2. Oferta de lansare

În Stripe → Products → **Coupons**: `LANSARE`, 50 % reducere, **o singură dată** (prima lună sau
primul pachet), maxim 50 de folosiri. Câmpul pentru cod apare deja pe pagina de plată. Îl dai în
mesajele de la punctul 1 și în postări. Reducerea are termen (ex. 30 de zile), ca să decidă.

### 3. Produsul își face singur reclamă

- Clipurile gratuite au filigranul „Făcut cu AuraClipping”: fiecare clip postat de un utilizator
  gratuit e o reclamă.
- Contul tău de TikTok/Instagram/YouTube Shorts: postează clipuri „înainte → după” din materialul
  tău sau al celor care și-au dat acordul în scris, plus scurte „cum am făcut 10 clipuri dintr-un
  podcast de o oră”. 3 postări pe săptămână.

### 4. Comunități

Grupuri românești de Facebook și servere Discord pentru creatori, podcasteri și social media
manageri. Nu posta reclame: răspunde la întrebări („cum fac Shorts din podcast?”, „ce aplicație
pune subtitrări în română?”) și oferă să faci gratuit 3 clipuri din episodul lor. Linkul îl dai
doar când e cerut.

### 5. Agențiile

30 de agenții (Google Maps: „agenție social media” + orașele mari). Email către fondator, cu
calculul lor: „un editor face 10 clipuri dintr-un podcast în ~3-4 ore; aici durează cât procesarea,
iar voi doar alegeți”. Ofertă: o lună Agenție cu `LANSARE`.

## Căutările pe Google (pe termen lung)

Site-ul e deja pregătit tehnic (Lighthouse SEO 100, sitemap, pagini rapide). Ce lipsește e
conținutul. După lansare:
1. Adaugă domeniul în **Google Search Console** și trimite `/sitemap.xml`.
2. După 4–6 săptămâni, vezi ce căutări aduc afișări. Pentru cele care apar, scriem câte o pagină
   (ex. „cum faci clipuri verticale din podcast”, „subtitrări automate în română”), cu exemple
   reale. Nu scriem pagini pe cuvinte ghicite.

## Ce urmărești în fiecare săptămână

`/admin/palnie` (sau `python -m web palnie` pe server) arată, pe 30 de zile, câți oameni unici au
ajuns la fiecare pas:

| Pas | Ce înseamnă | Dacă e mic față de pasul dinainte |
|---|---|---|
| `vizita` | a deschis site-ul | problema e traficul: mai multe mesaje directe (punctul 1) |
| `cod_cerut` | a cerut codul de intrare | prima pagină nu convinge: clipuri demo reale (DE_FACUT_LANSARE.md, pasul 9) |
| `cont_creat` | a intrat în cont | emailul cu codul nu ajunge (spam?): verifică domeniul în Resend |
| `lucrare_creata` | a pornit prima lucrare | panoul nu e clar sau linkul lui nu e acceptat: spune-mi ce link a încercat |
| `paywall_vazut` | a rămas fără minute | normal să fie mic la început; înseamnă că oamenii folosesc gratuitul |
| `checkout_pornit` | a apăsat pe plată | prețul sau planul propus nu se potrivesc: vezi docs_web/PRETURI.md |
| `plata_reusita` | a plătit | ceva în Stripe îl oprește (card, 3D Secure): vezi plățile eșuate în Stripe |

Uită-te și la „Lucrări” pe aceeași pagină: multe **eșuate** înseamnă probleme de procesare (spune-mi),
multe **în coadă** mult timp înseamnă că nodul nu e pornit destul.

## Când apare un buget

Abia după ce mesajele directe aduc primii 5–10 clienți plătitori (ca să știm ce mesaj convinge):
- reclame TikTok/Meta cu clipuri „înainte → după”, către creatori din România, 5–10 €/zi, o
  săptămână de test, măsurat cu pâlnia de mai sus;
- colaborări plătite cu 1–2 podcasteri cunoscuți care chiar folosesc site-ul (un clip „cum îmi fac
  clipurile”).
