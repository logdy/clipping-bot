# Prețurile AuraClipping: de unde vin cifrele

Prețurile stau într-un singur loc: `web/catalog.py`. Le schimbi acolo, rulezi
`python -m web.stripe_setup --verifica` (creează prețul nou în Stripe și mută cheia pe el; clienții
cu abonament vechi rămân pe prețul lor până îl schimbă) și repornești site-ul.

## Ce se vinde

Unitatea e **1 minut de video sursă procesat**, la fel ca la OpusClip, Quso și 2short. Clientul
poate compara direct, iar munca noastră (transcriere + alegere + randare) crește cu durata sursei,
nu cu numărul de clipuri.

| Plan | Preț (cu TVA) | Minute | Cenți/min | Pentru cine |
|---|---|---|---|---|
| Gratuit | 0 | 60, o singură dată | – | oricine vrea să vadă un rezultat pe materialul lui; clipurile au filigran |
| Pachet | 9 € o dată | 120, nu expiră | 7,5 | câteva episoade, fără abonament |
| Creator | 12 €/lună | 300 | 4,0 | un podcast, câteva episoade pe lună |
| **Pro** (recomandat) | 29 €/lună | 1.000 | 2,9 | creatori care postează zilnic |
| Agenție | 69 €/lună | 3.000 + prioritate în coadă | 2,3 | mai mulți clienți |

Minutele din abonament se consumă primele (ele expiră la reînnoire), apoi cele din pachete.

## Concurenții (verificat pe paginile oficiale, 11 dec 2026)

| Serviciu | Plan | Preț | Ce include | Cenți/min |
|---|---|---|---|---|
| OpusClip | Starter / Pro | 15 $ / 29 $ pe lună | pagina nu afișează minutele | – |
| Quso | Lite / Essential / Growth | 29 $ / 39 $ / 49 $ | 100 / 300 / 600 credite (~1 min) | 29 / 13 / 8,2 (în $) |
| 2short.ai | 3 planuri (al doilea = Pro) | 9,90 $ / 19,90 $ / 49,90 $ | 5 h / 15 h / 50 h | 3,3 / 2,2 / 1,7 (în $) |
| Klap | Basic | 29 $/lună | 100 de clipuri | – |

Ce reiese, spus cinstit:
- Față de **OpusClip și Quso** suntem mai ieftini pe minut și prețul e final, în euro, cu TVA inclus.
- **2short.ai e mai ieftin pe minut** (Pro: 2,2 ¢ vs 2,9 ¢ la noi) și spune că știe română.
  Nu concurăm cu ei pe preț, ci pe ce face diferența pentru un creator român:
  1. subtitrări în română corectă, cu diacritice (Whisper large-v3-turbo + condiționare pe context,
     măsurat pe emisiuni reale; vezi CLAUDE.md, „Transcriere”);
  2. alegerea momentelor calibrată pe publicul tânăr din România (bârfă, dramă, „pe limba lor”),
     nu pe un model generic american;
  3. factură de la o firmă românească, plată în euro cu TVA inclus, suport în română.
  Dacă 2short ajunge să fie la fel de bun pe română, prețul Pro trebuie revăzut.

## Cât rămâne din fiecare plată

Comision Stripe pentru carduri standard din SEE: **1,5 % + 1 leu (~0,20 €)**; încă **2 %** dacă
banii se convertesc în lei (de evitat cu un cont bancar în EUR, vezi DE_FACUT_LANSARE.md).
TVA 21 % e inclus în preț.

| Plan | Preț | Fără TVA | Comision Stripe | Rămâne | Rămâne pe minut |
|---|---|---|---|---|---|
| Pachet | 9 € | 7,44 € | 0,34 € | 7,10 € | 5,9 ¢ |
| Creator | 12 € | 9,92 € | 0,38 € | 9,54 € | 3,2 ¢ |
| Pro | 29 € | 23,97 € | 0,64 € | 23,33 € | 2,3 ¢ |
| Agenție | 69 € | 57,02 € | 1,24 € | 55,78 € | 1,9 ¢ |

**Costul nostru pe minut procesat e aproape zero**: placa video a PC-ului lucrează ~6× mai repede
decât timpul real (o oră de emisiune → ~10 min de procesare), adică ~10 s pentru un minut de sursă,
la ~150 W: ~0,0004 kWh, sub **0,0001 €/minut** la curent. Nu plătim API-uri (Whisper, AI-ul și
randarea rulează local; Gemini e oprit pentru clienți).

Costuri fixe: serverul ~5 €/lună, domeniul ~1 €/lună, emailurile 0 € la început (planul gratuit
Resend). **Un singur Pachet pe lună acoperă costurile fixe.**

## Limitele reale (nu banii)

1. **Timpul nodului.** Un PC procesează ~6 ore de sursă pe oră. Pornit 10 ore pe zi: ~3.600
   min/zi, ~100.000 min/lună. Un client Pro care își folosește toate minutele ia 1.000. Primul
   blocaj nu e capacitatea, ci **când e pornit PC-ul**: o lucrare trimisă noaptea așteaptă până
   dimineață. De urmărit pe `/admin/palnie` (lucrări „În coadă”). Când apar clienți constanți:
   al doilea nod (laptopul) sau un calculator dedicat mereu pornit.
2. **Discul serverului.** Un clip real are ~40–60 MB și stă 30 de zile: un client Pro activ ocupă
   ~10 GB. Un VPS de 40 GB ține ~3-4 astfel de clienți; un volum în plus costă puțin.
3. **Contul gratuit.** 60 de minute o dată, cu filigran, o singură lucrare activă și ultimul în
   coadă (după clienții plătitori). Abuzul cu emailuri multiple costă doar timp de nod.

## De ce prețurile astea (ancorare)

- **Pro e planul recomandat** și ancora: același preț ca OpusClip Pro (29), dar în euro final, cu
  1.000 de minute scrise clar. Creator (12 €) există ca să facă Pro să pară evident pentru cine
  postează zilnic (3,3× minutele pentru 2,4× prețul).
- **Pachetul de 9 €** e pentru cine nu vrea abonament. E cel mai scump pe minut (7,5 ¢), intenționat:
  e ușor de cumpărat la paywall (o singură plată, nu expiră), iar cine revine vede că abonamentul
  iese mai ieftin.
- **Agenția** plătește în primul rând pentru **prioritate** (lucrările ei trec primele în coadă) și
  volum.
- Paywall-ul apare exact când clientul a văzut deja clipurile din minutele gratuite și cere o
  lucrare care nu mai încape. Pagina de lucrare îi propune planul care acoperă exact minutele
  lipsă, iar lucrarea pornește singură după plată.

## Când să schimbi prețurile

Abia după primele ~50 de vizitatori care ajung la paywall (`python -m web palnie` sau
`/admin/palnie`):
- mulți ajung la paywall și nu cumpără nimic → testează un Pachet mai mic (ex. 5 € / 60 min);
- aproape toți cumpără Pachet și nu revin → clipurile nu sunt destul de bune; prețul nu e problema;
- clienții Pro își termină minutele înainte de lună → Agenția e următorul pas natural, nu un preț
  mai mic.
