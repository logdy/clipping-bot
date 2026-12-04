# AuraClipping Studio (`clipping-bot` — 100% Local)

Face clipuri verticale (9:16) cu subtitrări dinamice, descriere și hashtaguri din orice video:
un link (YouTube, TikTok, Instagram, Twitch, Kick, X, Facebook și orice alt site suportat
de yt-dlp), un fișier video lung de pe calculator (mp4, mkv, mov, avi, webm — fără limită de mărime
și fără copiere dublă pe disc) sau o căutare pe YouTube. 100% local, fără API-uri cloud și fără tokeni.

## 1. Folosire din Site-ul Local (Recomandat)
Dublu-clic pe **`3_PORNESTE_SITE.bat`**:
- Se deschide automat în browser `http://localhost:8765` (și îți arată și linkul Wi-Fi `http://192.168.x.x:8765` ca să intri de pe telefon și să salvezi `.mp4`-urile direct în Galerie).
- **Creează Clipuri:** lipești linkul sau apeși *„Alege de pe PC (Instant)”* pentru videouri locale de orice durată (mod Hibrid Rapid).
- **Motor WOW Multimodal (0–100):** combină prosodia vocii (intonație, pauze dramatice, reacții), dinamica vizuală și analiza narativă/AI local (Qwen3 prin Ollama, 100% offline), fără să mai depindă doar de `Most replayed`.
- **Split-Screen 50/50 automat:** când apar 2 persoane în cadru (podcast/interviu), îi pune automat unul sus și unul jos (`1080×960` fiecare), cu subtitrarea pe linia de mijloc.
- **Split-Screen cu 3 persoane:** la 3 oameni în cadru (vlog, podcast cu mai mulți invitați) folosește 3 panouri egale una sub alta (`1080×640`), deci nimeni nu mai rămâne pe dinafara clipului. Dacă o persoană intră sau iese din cadru în mijlocul unui plan, încadrarea se schimbă singură (netezit, fără sărituri).
- **Clipuri cu context, nu tăiate brusc:** scorul urmărește acum arcul „hook → tensiune → rezolvare”, penalizează oprirea în mijlocul unui gând, pornirea din mijlocul unui gând și finalul pus exact pe climax, și premiază subiectele dezvoltate în profunzime. Coada clipului e măsurată pe sunet (nu se oprește în mijlocul respirației/reacției) și are fade-out scurt. Durata implicită este acum 25–75 s (țintă 45 s) și se poate schimba din `config/editor.toml` sau din câmpul „Durată” din site.
- **Încă clipuri din aceeași sursă:** în Studio, în proiect, butonul **➕ Încă clipuri** de lângă fiecare sursă generează clipuri noi din momente diferite, fără suprapunere cu cele deja făcute. Îl poți apăsa de câte ori vrei.
- **AI local (Qwen3 prin Ollama) ca la OpusClip:** citește transcrierea, alege momentele cu început și final pe idei complete (scoruri Hook / Flux / Valoare), poate urma o cerință scrisă de tine („momentele despre bani”), scrie titlul hook de pe ecran, descrierea și hashtag-urile. Dacă AI-ul nu e instalat, botul merge ca înainte, pe reguli. Instalare: butonul **⚡ Instalează / Activează** din Studio.
- **Subtitrări cu cuvinte-cheie evidențiate** (verde) și cifre; **titlu hook** editabil în editor.
- **Durata:** intervalul scris în site (ex. `40-120`) decide lungimea clipurilor.
- **PC și laptop la zi, automat:** vezi [`SINCRONIZARE_PC_LAPTOP.md`](SINCRONIZARE_PC_LAPTOP.md).
- **Subtitrări mai exacte:** transcrierea fină folosește `large-v3` pentru română și alte limbi non-engleze; textul nu mai e amestecat cu subtitrarea automată YouTube. În editor, cuvintele nesigure au contur portocaliu, iar butonul **🔁 Retranscrie** refă textul unui clip deja făcut.
- **Studio & Editor Rapid:** editezi orice cuvânt din subtitrare direct în pagină, ajustezi începutul/sfârșitul (`±0.2s` / `±0.5s`), schimbi culorile/poziția și re-randezi în câteva secunde (Single-Pass NVENC / x264 rapid).
- **Campanii Farmos & Dicționare B2B:** taburi dedicate direct în interfața web.

## 2. Cum îl pui pe Laptop (fără PC-ul de acasă pornit)
1. Pe laptop, instalează Git (dacă nu e deja: `winget install Git.Git`) și deschide un terminal în folderul dorit:
   `git clone https://github.com/logdy/clipping-bot.git`
   *(Dacă folderul e deja pe laptop, dă doar dublu-clic pe **`ACTUALIZEAZA_DE_PE_GITHUB.bat`**).*
2. Dă dublu-clic o singură dată pe **`1_INSTALEAZA.bat`** (detectează automat placa video `RTX 4050` și activează accelerația CUDA + NVENC).
3. Dă dublu-clic pe **`3_PORNESTE_SITE.bat`**.

## 3. Folosire din consolă (`2_FA_CLIPURI.bat`)
Dublu-clic pe **2_FA_CLIPURI.bat**, alege 1 și lipește linkul, trage fișierul în fereastră
sau scrie ce să caute (de ex. `ishowspeed gta 6`). Poți trage un video direct peste
2_FA_CLIPURI.bat. Din linia de comandă:

    .venv\Scripts\python -m clipbot clip LINK_SAU_FISIER --clipuri 3 --durata 20-45
    .venv\Scripts\python -m clipbot clip "ishowspeed gta 6" --tema gaming
    .venv\Scripts\python -m clipbot cauta "ishowspeed gta 6"

Opțiuni: `--limba auto|ro|en|...`, `--tema auto|general|business|gaming|sport`,
`--incadrare auto|fata|stream|intreg`, `--hashtag "#ceva"`, `--fara-filtre`.
La gaming, o față mică și fixă într-un colț e recunoscută ca facecam: clipul are
facecam-ul sus și jocul jos. Înjurăturile se cenzurează în subtitrare și descriere.

## Misiuni Farmos
1. Deschide misiunea pe platformă și salvează pagina (Ctrl+S) în `data\inbox`.
2. Dublu-clic pe **2_FA_CLIPURI.bat**, alege 2, apoi misiunea; lipești linkul unui material din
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
- La streamurile cu invitați, facecam-ul fix din colț poate fi al invitatului; folosește
  `--incadrare fata` sau `--incadrare intreg` dacă vrei altă încadrare.

Fontul Montserrat: licența din `assets\fonts\OFL.txt`. Detectorul YuNet: licența MIT din
`assets\models\LICENSE_yunet.txt`.
