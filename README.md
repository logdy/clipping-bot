# Clipping bot

Face clipuri verticale (9:16) din materialele unei misiuni de clipping, cu subtitrări în
română, plus descrierea și hashtagurile. Postarea pe TikTok o faci tu.

## Folosire zilnică
1. Deschide misiunea pe platformă și salvează pagina (Ctrl+S) în `data\inbox`.
2. Dublu-clic pe **2_FA_CLIPURI.bat**: alegi misiunea, lipești linkul unui material din
   lista campaniei (sau Enter pentru cel deja descărcat) și câte clipuri vrei.
3. Se deschide folderul `output` al misiunii:
   - `clip_01.mp4` clipul
   - `clip_01.txt` descrierea cu hashtaguri, gata de copiat
   - `DE_POSTAT.txt` lista clipurilor și ce trebuie verificat
4. Uită-te la clip și citește subtitrarea. Dacă un cuvânt e greșit, corectează-l în
   `clip_01.words.json` (doar textul dintre ghilimele după "t") și rulează:
   `.venv\Scripts\python -m clipbot refa farmos-iuliandemeter 1`

Botul nu descarcă podcastul întreg: citește în câteva secunde subtitrările automate YouTube
și graficul „Most replayed” (ce reiau oamenii cel mai des), alege zonele cu potențial și
descarcă doar ~80 de secunde din fiecare. Un clip durează ~1-2 minute. Rulările următoare
pe același material aleg alte momente. Prima rulare descarcă modelul Whisper (~1,6 GB).

## Instalare (o singură dată)
Dublu-clic pe **1_INSTALEAZA.bat** (Python 3.10, pachete, FFmpeg, Node.js, teste).
Rezultatul e în `jurnal.txt`.

## Cum lucrează
    clipbot\scout       citește misiunea: tarif, buget, durată, reguli, hashtaguri, materiale
    clipbot\fetcher     scanare rapidă (subtitrări YouTube + Most replayed) și descărcarea doar
                        a secțiunilor alese (yt-dlp) în data\missions\<id>\raw
    clipbot\editor      transcriere fină (faster-whisper) corectată cu subtitrarea YouTube,
                        alegerea frazelor, tăierea pauzelor, decupaj pe față (YuNet),
                        subtitrări, randare (FFmpeg)
    clipbot\copywriter  descrierea din prima frază reală a clipului + hashtaguri pe temă

Alegerea momentelor: zonele pe care publicul le reia cel mai des, apoi fraze întregi în
durata din regulile misiunii (cu marjă). O întrebare a gazdei la început e folosită drept
cârlig; clipul nu se termină cu o întrebare și evită intervențiile repetate ale gazdei
(YouTube marchează schimbarea vorbitorului). Pune accent pe temele campaniei, evită
umplutura și exclude politica, religia, jocurile de noroc, reclamele și limbajul vulgar.
Cadrele cu două persoane departate sau fără față apar întregi, pe fundal blurat.

Setările sunt în `config\editor.toml` (model Whisper, număr de clipuri, durată, font,
mărimea și poziția subtitrării).

## Comenzi
    .venv\Scripts\python -m clipbot import                  misiunile din data\inbox
    .venv\Scripts\python -m clipbot lista
    .venv\Scripts\python -m clipbot fetch MISIUNE LINK      sau cale către un fișier video
    .venv\Scripts\python -m clipbot make MISIUNE --clipuri 3
    .venv\Scripts\python -m clipbot refa MISIUNE NUMAR
    .venv\Scripts\python -m unittest discover -s tests -t .

## Limite
- Nu ocolește protecțiile site-urilor; misiunile se importă din pagina salvată.
- Descarcă doar ce îi dai; folosește numai materiale permise de campanie.
- Transcrierea are greșeli ocazionale: citește subtitrarea înainte de postare.
- Nu identifică cine vorbește; verifică să nu postezi doar întrebarea gazdei.

Fontul Montserrat: licența din `assets\fonts\OFL.txt`. Detectorul YuNet: licența MIT din
`assets\models\LICENSE_yunet.txt`.
