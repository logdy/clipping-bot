# AuraClipping Studio (`clipping-bot`) — context pentru orice sesiune Claude

Acest fișier există ca să poți continua lucrul de pe ORICE calculator: o sesiune nouă citește
asta și știe unde am rămas. Actualizează-l când se schimbă ceva important.

## Ce este
Alternativă locală, gratuită, la OpusClip: din linkuri (YouTube etc.) sau fișiere video face
clipuri verticale 9:16 cu subtitrări, titlu, descriere și hashtag-uri. Rulează local; singura
excepție (8 dec 2026, cu acordul utilizatorului) e Gemini API pe nivelul GRATUIT, cu revenire pe
fluxul local când lipsește cheia sau s-a atins limita (vezi „Gemini” mai jos).
Interfață: site local (`3_PORNESTE_SITE.bat`, `clipbot/studio/`). Cod în română (nume de
funcții/variabile), comentarii în română. Utilizatorul vorbește română.

## Hardware-ul utilizatorului (țintă)
Lenovo LOQ 15IRX9: i5-13450HX, 24 GB RAM, **RTX 4050 6 GB VRAM**, Windows. Whisper
(large-v3-turbo) și LLM-ul folosesc aceeași placă: **niciodată amândouă încărcate deodată**
(LLM se descarcă cu `keep_alive=0` după folosire).

## Harta codului (`clipbot/`)
- `editor/proces.py` – fluxul: scan → transcriere → alegere momente → randare. `fa_clipuri()`
  poate fi apelat de oricâte ori pe aceeași sursă (momentele deja folosite se exclud).
- `editor/llm.py` – AI local (Ollama + Qwen3): `momente()` (Hook/Flux/Valoare, început/sfârșit pe
  fraze întregi, cerință text opțională), `titlu_descriere()`. Mereu cu fallback pe reguli.
- `editor/selectie.py` – reguli + scor multimodal; `calitate_margini` (nu taie ideea),
  `profunzime`, `alege(preferat=...)` rafinează pe transcrierea fină momentul ales de AI.
- `editor/analiza_wow.py` – prosodie audio, dinamică vizuală, scor narativ.
- `editor/incadrare.py` + `montaj.py` – 9:16: crop 1 om, split2/split3 (2-3 persoane, reevaluat
  în timp), stream (facecam+joc), fit. Subtitrări în `subtitrari.py` (titlu hook, cuvinte-cheie).
- `editor/inceput.py` – început și coadă de clip măsurate pe sunet.
- `studio/server.py` + `studio/index.html` – site-ul local (API `/api/...`).
- `config/editor.toml` – setări (durate, video, subtitrări, `[llm]`).

## Produsul web plătit (`web/`, din 11 dec 2026)
Utilizatorul (are SRL + Stripe, EUR) a cerut un produs plătit „ca OpusClip”, separat de Studio, și
m-a lăsat să decid tot (preț, marketing, tehnic). Model hibrid: **site pe VPS** (conturi, minute,
plăți Stripe, coada) + **nod de procesare pe PC-ul cu GPU** (`web/nod.py`, `9_NOD_PROCESARE.bat`),
care trage lucrări și rulează `clipbot.editor.proces` într-un proces copil, cu date în `data_nod/`
(`CLIPBOT_DATA`) și `web/nod.toml` peste config (`CLIPBOT_CONFIG_EXTRA`, citit în `comun.config`;
fără variabilă Studio e neschimbat). Arhitectura: `web/README.md`. Ce are utilizatorul de făcut
(repo privat, domeniu, VPS, chei Stripe/Resend, contabil): `DE_FACUT_LANSARE.md`. Prețuri:
`web/catalog.py` + `docs_web/PRETURI.md`; marketing: `docs_web/MARKETING.md`. Server: `deploy/`.
- Prețuri: 1 minut de sursă = unitatea. Gratuit 60 min o dată (filigran, o lucrare activă, ultimul
  în coadă), Pachet 9 €/120 min, Creator 12 €/300, Pro 29 €/1.000 (recomandat), Agenție 69 €/3.000 +
  prioritate. Cu TVA 21 % inclus. 2short e mai ieftin pe minut: diferența noastră = română corectă.
- Bani: registru numai-adăugare cu chei unice, `BEGIN IMMEDIATE`, `plati.livreaza` idempotent
  (pagina de succes + webhook). Nu schimba asta fără teste de concurență.
- Gemini e OPRIT pe nod (cheia e pe nivelul gratuit; ar trimite videourile clienților). Doar cu
  `AURA_NOD_GEMINI=1` și cheie plătită.
- Linkuri acceptate doar dacă yt-dlp le recunoaște cu un extractor anume (`web/surse.py`), nu
  generic; nodul verifică și DNS-ul (fără adrese interne).
- Previzualizare locală: `10_VEZI_SITE_PLATIT.bat` (`web/demo.py`, plăți simulate, cod pe pagină,
  nodul real; `Setari.previzualizare` nu se citește din mediu). Revenire: `REVINO_LA_VERSIUNEA_ANTERIOARA.bat`
  (PC, commit `1283bb3` = `main` de dinainte de site) și `deploy/revino_server.sh` (server).
- `web/requirements.txt` are minime compatibile cu Python 3.10 (PC-ul utilizatorului: `.venv-web` se face
  din Python-ul Studio). Minimele 0.167/1.10/0.56 cereau 3.11 și previzualizarea nu pornea (11 dec 2026).
  Verificat pe 3.10 cu exact minimele: 87 de teste, flux în browser, pip-audit curat.
- Teste: `tests_web/` (87, ~5 s; `pip install -r tests_web/requirements.txt`), E2E în browser
  `tests_web/e2e/` (Stripe simulat, nod fals). Lint: `ruff check web tests_web` (config în
  `web/ruff.toml`). Verificat 11 dec 2026: Lighthouse 100 Perf/A11y/BP, axe 0 probleme, flux
  complet desktop + mobil fără erori, procesare reală prin nod (FFmpeg 9). Plata NU a fost
  încercată pe Stripe real: `python -m web.stripe_setup --verifica` cu cheia de test o face.
- Pagina principală arată o schemă etichetată, nu clipuri: nu avem un video cu drepturi. Clipurile
  demo reale (de la utilizator) sunt cea mai mare pârghie de conversie rămasă.

## Decizii luate (nu le relua fără motiv)
- **Durata**: ce scrie utilizatorul în câmpul „Durată” (ex. `40-120`) are prioritate; ținta = mijlocul
  intervalului, iar lungimea o decide ideea (nu o țintă fixă). Valorile din config sunt doar implicite.
- **LLM**: `qwen3:4b` (6 GB VRAM), schimbabil în `[llm] model`. Instalare: butonul din Studio
  (`/api/ai/setup`, winget + `ollama pull`).
- **Vorbitor activ NU se implementează** (utilizatorul nu l-a dorit; la 2-3 persoane se văd toți).
- **Emoji în subtitrări: NU** (libass/Windows nu e sigur). Emoji DA în titlul hook, care e o imagine
  PNG (Pillow + Segoe UI Emoji, rezervă Noto) pusă cu `overlay`, nu text ASS. „Trend” nu se poate offline.
- Titlul hook: vezi „Gemini” mai jos (`[titlu]` în config; `[subtitrari] titlu_ecran = false` îl oprește).
- **Clipurile noi ies FĂRĂ subtitrări arse pe video** (5 dec 2026; titlul hook DA din 8 dec 2026): utilizatorul
  le dublează cu ElevenLabs, care pune propriile subtitrări. `[subtitrari] pe_video = false`; fiecare
  clip nou are `subtitrari_pe_video` în `clipuri.json`. Butonul „➕ Adaugă subtitrări / ➖ Scoate
  subtitrările” de pe card (`/api/missions/<id>/clips/<n>/subtitrari` → `proces.seteaza_subtitrari`)
  re-randează clipul. Fără sursă pe acest calculator (sursele nu se sincronizează PC ↔ laptop) butonul
  „💬 Adaugă subtitrări pe video” (galben) arde subtitrările peste MP4-ul curat
  (`montaj.arde_pe_clip`) și păstrează `clip_XX.curat.mp4`, ca „Scoate” să-l pună la loc; o randare
  din sursă șterge copia. Înainte butonul era ascuns la „Sursă lipsă” (utilizatorul nu-l găsea). Clipurile vechi fără cheie rămân cu subtitrări. `.srt` și `.words.json` se scriu
  oricum (transcrierea contează în continuare pentru alegerea momentelor WOW).
- **WOW = reținere pentru tinerii din România (<25 ani, care dau scroll), doar din conținut**
  (5 dec 2026, cererea utilizatorului). Graficul YouTube „Most replayed” NU contează
  (`[selectie] most_replayed = false`, golit în `proces.mod_rapid`).
  - **Bârfa NU se penalizează** (utilizatorul: românii adoră bârfa, inclusiv despre influenceri).
    O versiune intermediară penaliza „taclalele” calibrat pe OpusClip; utilizatorul a respins-o
    („nu-mi place cum notează OpusClip”). Nu o readuce.
  - `editor/retentie.py`: categorii pe TOT clipul — bârfă (și nume de oameni pomenite), picant
    (flirt, obrăznicii, petrecere), dramă (ceartă, jigniri, înjurături), șoc/miză, poveste personală,
    umor, curiozitate (bucle deschise), „pe limba lor” (frate, sincer, red flag). Hook = orice tip de
    cârlig în primele ~3 s; reținere = început/mijloc/final au fiecare ceva, final cu poantă/reacție,
    fără liniște lungă. Anunțurile de concurs/îndemnurile („postați cu hashtag-ul”) scad scorul.
    Cuvinte ambigue scoase (fără diacritice „hoț”=„hot”, „fundal”, „date”, „duș”).
  - Ponderi: hook .25, conținut .30, reținere .20, voce .15, imagine .10. În `selectie`, întrebările
    și replicile rapide nu se mai penalizează (doar la tema „business”).
  - `RUBRICA_WOW` (publicul țintă + ce punctează) intră în ambele prompturi AI. Prompt lung cu multe
    interdicții => qwen3:4b nota greșit; ține-l scurt. AI-ul mic variază (80 sau 43 pe același text):
    scorul AI se amestecă 50/50 cu regulile; i se cere câte un scor pentru FIECARE fragment, iar
    motivul se păstrează doar dacă nu descrie alt fragment (`motiv_potrivit`; punea „Mercedesul” la toate).
  - Pe texte de test (fără voce/imagine): explicație plictisitoare 42, bârfă 73, premiu Mercedes 76,
    ceartă picantă 79. Etichetele (🍵 🌶️ 🔥 🤯 💔 😂 🧲 📈) se salvează în `etichete_wow` și apar pe card.
  - Studio ordonează implicit după WOW (apoi Hook); opțiuni „Hook” și „Cele mai noi”.
- **„Încă clipuri” dădea „Nu mai găsesc momente noi”** (5 dec 2026; emisiune de 59 min cu 21 de
  clipuri, durată 60-200 s, cerință „fata blondă numită "maya"”). Trei cauze, toate reparate:
  1. qwen3:4b răspunde des cu UN moment (`{"start_id":..}`), nu `{"momente":[..]}`: se pierdeau 10 din
     11 părți. `llm.lista_momente` acceptă toate formele.
  2. `_ajusteaza` lungea momentul la durata minimă doar înainte, peste clipurile făcute. Acum ocolește
     `ocupate` (crește înapoi când înainte e ocupat).
  3. Distanța obligatorie față de clipurile făcute era 15-20 s și ferestrele regulilor de 110 s: nu
     mai încăpea nimic. Acum `selectie.liber` cu `DISTANTA = 3` s peste tot, fereastra se scurtează la
     durata minimă când nu încape, iar selecția fină primește `ocupate` (nu mai poate suprapune).
  Fără AI, numele din cerință (ghilimele / majusculă; „maya” → „maia”, și genitivul „Maiei”) urcă
  zonele în care apar (`chei_cerinta`). Mesajul de eroare spune acum cât din material e folosit.

- **Unelte căutate (5 dec 2026):** (1) Ollama primește forma exactă a JSON-ului (`llm.SCHEMA_MOMENTE`,
  `SCHEMA_TITLU`, `SCHEMA_WOW`, „structured outputs”, Ollama ≥ 0.5); un Ollama vechi care refuză schema
  primește din nou cererea cu `"json"`. Testat cu qwen3:4b: la notarea WOW, fără schemă scria motive
  lungi până la limita de tokeni (JSON tăiat → None), cu schemă se oprește singur. `lista_momente`
  rămâne ca plasă de siguranță. (2) Tăieturile de cameră: `incadrare.DetectorTaieturi` = algoritmul
  AdaptiveDetector din PySceneDetect, rescris (pachetul cere `opencv-python`, care se bate pe Windows cu
  `opencv-python-headless`). Pe un video de test găsește exact tăieturile PySceneDetect; regula veche
  (prag fix) tăia de 12 ori într-o panoramare. Planurile < 1,5 s iau modul vecinilor dacă fețele permit
  (`_netezeste_scurte`), ca la montajul rapid să nu sară crop → split → fit.
- **Acoperire + clasament final** (5 dec 2026, după o recenzie a utilizatorului):
  - AI-ul citește TOATE părțile materialului (`llm.bucati_transcript`): înainte, peste 20 de părți le
    păstra doar pe cele cu vocea cea mai „aprinsă”. Acum părțile se lungesc până la 14 min, iar dacă
    tot sunt prea multe se citesc toate. Regulile nu mai sar primele 90 s / ultimele 45 s.
  - `proces._clasament_final`: TOATE variantele din lista scurtă (numar+3) se descarcă și se transcriu
    fin, se compară (hook, conținut, reținere, final, voce, imagine + o trecere AI pe textul fin) și
    abia apoi se randează cele mai bune. Înainte se randa în ordinea preselecției și se oprea la
    `numar`. Scorurile AI copiate pe clip intră acum în WOW (`_recalculeaza_total`, cu
    `ajustare_wow` = bonusul selecției pentru început/final pe idee întreagă).
  - `retentie.evalueaza_final`: finalul se judecă separat de cuvinte — întrebarea/promisiunea din
    primele ~4 s primește răspuns? se termină cu poantă/reacție? sau rămâne în aer? Numele proprii
    sunt doar indiciu pentru căutare (`nume`), nu mai dau puncte de bârfă.
  - **Comparația AI finală = clasament, nu note.** qwen3:4b copia nota din exemplul promptului
    („0-100” → 0 la toate, „55” → 55), iar amestecat 50/50 trăgea toate clipurile la ~50.
    Acum `rafineaza_cu_llm_local` cere doar ordinea literelor (`note_din_clasament`: locul 1 = 95 …
    ultimul = 40). Fragmentele se arată amestecat (seed fix); literele = poziția în lista arătată,
    traduse prin `prezentare`. Dacă AI-ul întoarce A, B, C… (ordinea primită — testat: o face
    aproape mereu) răspunsul se ignoră și rămân doar regulile. `scoruri_ai_valide` filtrează forma
    veche („rezultate”).
  - Notele AI din prima trecere (hook/valoare pe ~10 min de text) erau ~95/92 la aproape tot și
    ÎNLOCUIAU notele regulilor de pe transcrierea fină: toate variantele ieșeau WOW 99 și clasamentul
    final păstra ordinea preselecției. Acum `proces._amesteca_ai` le amestecă 50/50, iar clasamentul
    sortează după `wow_brut` (fără plafonul de 99).
  - **Bug reparat** (introdus în PR #12): `if chei:` pus între `if bucata:` și `else:` în
    `alege_sectiuni` făcea ca, fără cerință, regulile să noteze doar după voce (scor 0 fără semnal).

- **Recenzie 6 dec 2026:**
  - Fișiere locale cu același nume (`episod.mp4` din foldere diferite) primeau același ID de misiune
    și refoloseau copia din `raw/`. Acum `liber.id_fisier` = `fisier-<nume>-<cod din cale>`; o misiune
    veche `fisier-<nume>` se refolosește doar dacă e din exact același fișier, iar `download.copiaza`
    înlocuiește un `raw/<nume>` care nu e același fișier.
  - Clasamentul AI final (`rafineaza_cu_llm_local`) vedea doar primele 650 de caractere: judeca
    finalul pe text tăiat înainte de poantă. Acum fiecare candidat are `inceput` (~550) și `final`
    (~400, `text_pentru_clasament`), iar promptul cere aceleași 3 criterii (cârlig, conținut, final).
  - `_finalizeaza` ștergea `clip_XX.curat.mp4` înainte de randare; acum doar după o randare reușită.

- **Calitatea imaginii (6 dec 2026, clip split2 „moale” trimis de utilizator):** codarea era bună
  (NVENC ~9 Mbps); cauza era mărirea. Sursa se descărca H.264 (avc1) ≤1080p — cea mai slabă variantă
  YouTube — iar un panou split2 lua ~580×520 px și îl mărea de ~1,9 ori. Acum: `download.FORMAT` ia
  cea mai bună imagine până la `[video] sursa_max = 2160` (yt-dlp preferă AV1 > VP9 > H.264), fără HDR
  (`SORTARE = ["+hdr"]`, HDR la yuv420p iese spălat); secțiunile noi au sufixul `_2160p` în `raw/`
  (cele vechi 1080p nu se refolosesc). `incadrare.PANOU_MIN = 0.60` (era 0.48): zoom ~1,5× la 1080p.
  `montaj.ascutire_pentru`: `unsharp` discret (`[video] ascutire = 0.6`) doar la surse < 1440p și
  nu în „fit”. Netestat încă pe Windows: decodarea AV1 4K (ffmpeg are dav1d, RTX 4050 decodează AV1).

- **Cadre fără nicio persoană (6 dec 2026, campania nouă):** ieșeau „fit” = imaginea 16:9 mică pe un
  fundal estompat urât, în loc să umple ecranul. Acum `incadrare._fara_persoane`: fără fețe (sau fețe în
  < 1/3 din cadre) → „crop” pe centru (ori pe fețele văzute rar), tot ecranul 9:16. Setarea
  `[video] fara_persoane = "crop"` („fit” = vechiul mod). „fit” rămâne la 4+ persoane și la modul
  „intreg”; fundalul lui se face acum la 1/2 din rezoluție cu `gblur` (era 1/4 + `boxblur` → pete).
  Clipurile vechi se repară din editor: Mod încadrare = Auto → re-randare (cere sursa pe calculator).
  - Apoi utilizatorul (crop-ul pe tot ecranul „nu se vede chiar așa bine”, a cerut „zoom out”): modul
    nou **„larg”** e implicit (`[video] fara_persoane = "larg"`): o bucată de ~778 px din 1920 (în loc
    de 606), mărită pe lățimea ecranului, umple `[video] zoom_larg = 0.78` din înălțime (utilizatorul a
    ales între 0.72 și 0.85 după o poză de test); sus/jos fundal estompat din aceeași imagine. Parametrul din plan = centrul (x); lățimea o calculează `montaj`.
  - Utilizatorul a trimis apoi o mașină pe autostradă tot ca „fit” (16:9 mic) într-un clip marcat
    „Split 50/50”. „fit” mai iese doar la 4+ persoane. Cauze posibile: (a) Studio pornit înainte de
    actualizare (serverul nu reîncarcă codul: trebuie închisă fereastra neagră și repornit
    `3_PORNESTE_SITE.bat`); (b) „fețe” false pe mașini (faruri + grilă). Pentru (b): `_decide` cere
    acum ≥3 fețe DEODATĂ (percentila 80 pe cadre) pentru grupul 4+ (altfel „larg”) și ≥2 deodată
    pentru split (altfel o persoană); detecțiile cu scor < `SCOR_PERSOANA = 0.75` nu contează la
    încadrare. Neverificat pe clipul utilizatorului (sursa e pe calculatorul lui).

- **Descriere + hashtaguri (6 dec 2026, cererea utilizatorului):** descrierea AI ieșea rezumat sec
  („Pilot Garage România explică procesul de serviciu…”), hashtagurile cu diacritice și lungi
  („#PilotGarageRomânia”), iar #fyp/#pentrutine cădeau la numărătoare. Acum promptul `llm.titlu_descriere`
  cere 2 rânduri (cârlig fără să dezvăluie finalul + întrebare pentru comentarii, public < 25 ani),
  primește `motiv` = `motiv_wow` al clipului, și 5-6 hashtaguri (2-3 despre subiect, 2-3 teme).
  `llm.hashtag_curat`: fără diacritice (păstrează majusculele), max 24 caractere, fără numere ≥3 cifre.
  `sablon.descriere`: campania (exact) + max 5 AI + teme din reguli + 2 generale, dedup fără diacritice.
  Netestat cu qwen3:4b real (nu e Ollama în cloud). Clipurile vechi: butonul 🔄 de lângă „Salvează”.

- **Mai multe clipuri gata de dublaj din primele 3 (6 dec 2026, după o recenzie):** ideea = să aflăm
  unde se pierde un clip bun (preselecție / clasament / tăieturi) înainte de reparații mari.
  - **Verdicte în Studio:** pe fiecare card ✅ Gata de dublaj / ❌ Moment slab / ✂️ Început / ✂️ Final
    (al doilea clic șterge). Stau în `output/verdicte.json` (nu în `clipuri.json`, ca o rulare să nu le
    șteargă), modul `clipbot/verdicte.py`. Antetul proiectului arată rezumatul + diagnosticul (câte din
    primele 3 ale fiecărei generări, după WOW, sunt gata; unde se pierde mai des);
    `python -m clipbot verdicte` = la fel pe toate proiectele. Utilizatorul NU vrea evaluări lungi de mână:
    verdictul e un clic dat când oricum se uită la clip.
  - **Tăieturi alternative:** din fiecare secțiune ajungea la `_clasament_final` o singură tăietură
    (`selectie.alege(..., 1)`). Acum `alege(alternative=k)` pune în `c["alternative"]` alte tăieturi ale
    aceluiași moment (IoU ≥ 0.5, început sau final diferit cu ≥ 1,5 s), `[selectie] alternative = 1`.
    AI-ul compară cel mult 8 (`MAX_COMPARATE`): rămân toate momentele, locurile rămase merg la cele mai
    bune alternative (`_limiteaza_comparate`). Pe clip se salvează `loc_clasament`, `variante_comparate`,
    `e_alternativa` (pentru diagnostic). Netestat pe emisiune reală.

- **Gemini + titlu hook + descriere + fundal verde (8 dec 2026, cererea utilizatorului):**
  - `editor/gemini.py`: REST v1beta, model în `[gemini] model` (+ `model_rezerva`), verificate în
    documentația oficială (modele gratuite cu imagini). Cheia: `GEMINI_API_KEY` sau
    `<folder date>/gemini_key.txt` (Syncthing o duce pe laptop; `data/` e în .gitignore). **Repo-ul e
    PUBLIC: cheia nu apare în cod, commit, loguri, răspunsuri de server** (`ascunde`, `stare()` fără
    cheie). 429 → modelul de rezervă → pauză 15 min; orice eșec → fluxul local + mesaj pe card
    (`ai_flux`: cine a ales momentele/clasamentul/titlul/descrierea și avertismentele).
    Studio: pastila AI → secțiunea Gemini (Salvează / Testează). `CLIPBOT_GEMINI=0` îl oprește.
    `tests/conftest.py` blochează orice apel real în teste.
  - Momente (`momente_gemini.py`): Gemini citește toată transcrierea cu timpi, propune pe fraze
    întregi (2 s de cârlig, o idee, fără context, final cu poantă; bârfa NU se penalizează; durata,
    cerința, momentele folosite respectate); apoi clasament comparativ pe cele mai bune 8–10 cu 4
    cadre fiecare. Notele lui se amestecă 70/30 cu regulile.
  - Titlul hook (`titlu_hook.py`): 4 cadre + text + lista „Persoane” a misiunii → 5 variante
    (provocare, citat, martor, POV, bârfă), max 10 cuvinte; a doua trecere alege; codul respinge
    orice cifră/sumă/citat/relație/nume care nu reiese din clip. Fără recunoaștere după față: un nume
    doar dacă e în listă ȘI în text/etichetă vizibilă (regula e strictă, poate respinge și locuri).
    Fără Gemini: titlul AI-ului local trecut prin aceeași verificare. Pe video: PNG (`titlu_imagine.py`,
    alb cu contur, fără majuscule forțate), de la primul cadru, fără fade, implicit tot clipul
    (`[titlu] durata = 0`), la ~20% sus mutat ca să nu acopere fețe (și în split2/split3) sau
    subtitrările (`plasare_titlu.py`, fețe YuNet pe clipul deja încadrat). Mărime `[titlu] marime = 38`
    (10 dec 2026: 72 era prea mare, ocupa prea mult din video; utilizatorul a cerut „cam la jumate”).
  - Randarea: întâi `clip_XX.curat.mp4` (fără nimic ars), apoi subtitrări și/sau titlu peste el
    (`_aplica_peste_curat`). Copia curată rămâne: titlu schimbat/„Scoate subtitrările” merg și fără
    sursă. Pe card: variantele (și cele respinse, cu motivul), alt titlu scris de mână, „Variante noi”.
    Se salvează `titlu_variante`, `titlu_stil`, `titlu_ales_de`.
  - Descrierea (`descriere_ai.py`, apoi `sablon.descriere`): 1 rând de curiozitate + 1 întrebare;
    **max 5 hashtaguri** (TikTok), întâi cele obligatorii ale campaniei, apoi cele despre clip, #fyp
    doar dacă mai e loc. Rândul sursei („🎙️ canal”) a dispărut. Aceeași verificare ca la titlu.
  - Reutilizare: OpenShorts (MIT) adaptat în `momente_gemini.py`, `cadre.py`, `titlu_imagine.py`,
    `plasare_titlu.py`, licența în `LICENSES/openshorts-MIT.txt`. NIMIC din `cloud/` al lor, nimic din SupoClip.
  - **Fundal verde** (clip „larg” trimis de utilizator): în benzile de fundal croma U/V = 0 în
    jumătatea dreaptă (verde pur), gri în stânga; imaginea din mijloc corectă. NU se reproduce pe
    FFmpeg 6.1 (aici). Cauza probabilă, neconfirmată: `-hwaccel cuda` + surse AV1/VP9 10 biți pe
    FFmpeg 7. Acum: `format=yuv420p` la intrarea fiecărui filtru + `montaj.culori_stricate` după
    randare (U și V < 12 pe > 2% din cadru) → refacere pe procesor. Detectorul găsește defectul pe
    clipul trimis și nu sare pe verde real. Încadrarea actuală alege „larg” pe cadrele cu mașina
    (split2 doar unde sunt 2 oameni). Descărcarea unui FFmpeg 7 static în cloud a fost refuzată.
  - Dovada: `python -m clipbot compara-fluxuri <link>` (`8_COMPARATIE_OARBA.bat`): 3 clipuri flux
    vechi (fără Gemini) + 3 flux nou, amestecate A–F, „aș posta / n-aș posta” + favorit, scorul după.
  - **Testat real cu cheia utilizatorului (8 dec 2026, din cloud):** `gemini-3.8-flash` și `3.7-flash`
    nu răspundeau nici în 200 s, `gemini-4-hydrogen`/`flash-latest` dădeau 503 → implicit acum
    `gemini-3.5-flash` (imagini + română, ~6 s la o cerere mică) cu rezervă `gemini-3.5-flash-lite`;
    un model cu timeout/5xx se ocolește 10 min (`_ocolit_pana`). Titlul (5 variante + verificare) și
    descrierea au mers: variante bune, a doua trecere a respins un detaliu inventat. Durate: variante
    ~97 s, verificare ~44 s, descriere ~33 s pe clip (Gemini „gândește”; de redus dacă deranjează).
  - **Viteza (8 dec 2026):** documentația oficială (pagina „thinking”) dă pentru Gemini 3+
    `generationConfig.thinkingConfig.thinkingLevel` = MINIMAL/LOW/MEDIUM/HIGH („minimal” = aproape oprit).
    `[gemini] gandire = "minimal"` se trimite la titlu, verificare și descriere (NU la momente/clasament).
    Măsurat cu cheia reală, același clip (variante + verificare + descriere): implicit 196 s și 60 s;
    minimal 5, 13, 20 s; low 5, 9, 10 s; calitate asemănătoare. Un model care refuză câmpul (400 „think”)
    primește aceeași cerere fără el și e ținut minte (`_gandire_refuzata`).
  - Cardul arată ce model a scris titlul (și cine l-a verificat) și descrierea: `ai_flux.titlu_model`,
    `titlu_model_verificare`, `descriere_model` (`gemini.ultimul_model`; la AI-ul local numele lui).
  - `titlu_hook.verifica` respingea greșit „a fost” (rădăcina „fost”), „frate”, „sorry” („sor”),
    „mie” (sumă) și „Mi-a”/„Mie” (nume). Acum relațiile sunt forme întregi de cuvânt (`RELATII`,
    `_relatie`: fostul/fosta, fratele/frații, sora/surori…; „frate” singur = interjecție), „mie” e sumă
    doar în „o mie”, iar pronumele/cuvintele cu cratimă sunt în `COMUNE` (`_comun`). Relația din titlu e
    permisă dacă aceeași relație apare în clip, în orice formă.
  - NETESTAT: momentele Gemini pe o emisiune întreagă, Windows/Segoe emoji, FFmpeg 7/NVENC.

- **Durata și finalul pe subiect (9 dec 2026; „cu 60-200 toate clipurile ies ~70 s și nu se opresc
  când se termină subiectul”).** Cauze, toate reparate:
  1. Durata din formular se pierdea: la „Adaugă în proiect existent” (`target_mid`) și la „Încă clipuri”
     (`/more`) nu se salva în proiect → rămânea cea veche sau implicita din config (25-75).
     Acum `server._seteaza_durata`; cardul „Încă clipuri” are câmp de durată (`moreDur_`), câmpul din
     „Creează” se ține minte (`localStorage durataClipuri`), durata greșită dă eroare pe loc.
     `liber.interval` acceptă „60—200”, „60-200 s”, „60 200”, „60 la 200”, „1-3 min”.
  2. Campaniile (platforma ≠ liber): `_cfg_selectie` făcea `min(75 din config, max cerut − 3)`. Acum
     durata cerută înlocuiește implicitele (cu marja ±2/−3).
  3. Selecția fină prefera clipurile scurte: penalizarea pe întrebări era pe tot clipul (acum pe 45 s)
     și bonusul pentru momentul AI era IoU (un moment propus de 70 s nu se mai putea lungi). Acum bonusul =
     0,7 × cât din momentul AI e cuprins + 0,3 × IoU. Test sintetic: vechiul cod 72,8 s, noul 139,5 s (tot subiectul).
  4. Nimic nu verifica subiectul, doar fraza. `selectie.continuitate_subiect`: rădăcinile (5 litere) cuvintelor
     de conținut din ~20 s dinainte vs ~20 s de după tăietură (cosinus, fără cuvinte generice `_GENERICE`).
     ≥ 0,22 = subiectul continuă (penalizare), ≤ 0,08 = se termină odată cu subiectul (bonus), schimbare clară
     în mijlocul clipului = două subiecte (−6). Granița = minimul local (`continuitate_fraze`, ca TextTiling):
     o frază înainte de graniță pare și ea „schimbată”. Prompturile AI (Gemini + local) cer finalul la
     finalul subiectului, nu la minim. Progresul arată la început durata folosită și de unde vine.
  Pe transcrierea sintetică cu 5 subiecte (`tests/test_durata_subiect.py`) clipurile ies 76–140 s, fiecare
  terminat la schimbarea subiectului. NETESTAT pe emisiune reală: pragurile 0,22/0,08 sunt alese pe text
  sintetic; pe conversații reale (subiecte care alunecă) pot cere ajustare. `retentie._loviri` e partea
  lentă a selecției (regex pe fiecare rădăcină); de optimizat fără să schimbe numărătoarea (rădăcini incluse
  una în alta se numără de două ori acum).

## Transcriere (calitatea subtitrărilor)
- Fin: `large-v3-turbo` pentru toate limbile (`model_alt` în config; codul poate încă alege alt model).
  Transcrierea fină rulează cu `condition_on_previous_text=True` (`[transcriere] conditionare`).
  Pre-scanarea rapidă rămâne pe model mic, fără condiționare.
- **Vorbitori suprapuși (5 dec 2026, testat pe RTX 4050, emisiunea yhqANepf_w8, 5×3,5 min, comparat cu
  subtitrarea YouTube):** cauza subtitrărilor greșite era `condition_on_previous_text=False`. Cu el,
  faster-whisper păstrează promptul (diacritice, titlu) doar în primele 30 s, iar unde vorbesc mai mulți
  modelul trece în stilul subtitrărilor de pe net: fără diacritice și punctuație, cuvinte inventate
  („Doaale, bai… Ba fulso mil”). Scripturile vechi (rtf-auto) foloseau valoarea implicită, True.
  Rezultate: înainte (large-v3, fără condiționare) WER 28,9%, 15% din cuvinte fără diacritice; acum
  (turbo + condiționare) WER 28,9%, 2% fără diacritice, de 2–3 ori mai rapid. NU reveni la `large-v3`:
  cu condiționare sau prompt în fiecare fereastră sare bucăți întregi (o secțiune: 219 din 591 de cuvinte).
  `hotwords` (prompt în fiecare fereastră) a ieșit mai slab decât condiționarea.
- A doua trecere (`umple_goluri`) adăuga mai ales halucinații pe emisiune („la următoarea mea rețetă!”,
  „din, din, din”, cuvinte izolate). Acum se aruncă buclele (`repetitiv`), rețeta (`HALUCINATII`) și
  bucățile de un singur cuvânt.
- Textul rămâne cel Whisper (cu diacritice). Varianta veche, cu cuvintele YouTube luate ori de câte ori
  Whisper avea p < 0.9 (`[transcriere] cuvinte_youtube = false`), rămâne oprită: aducea texte fără
  diacritice și greșeli. De la YouTube se iau timpii, schimbările de vorbitor și, din 6 dec 2026, doar
  cuvintele nesigure prin combinația măsurată (vezi mai jos, `combina_youtube`).
- `.words.json` păstrează `p` (încrederea); editorul colorează cuvintele cu p < 0.6.
- `proces.retranscrie()` + buton „Retranscrie” în editor refac textul unui clip existent (cere sursa).
- `umple_goluri` (`[transcriere] umple_goluri = true`): a doua trecere Whisper, fără VAD, doar pe
  zonele cu vorbire (VAD sensibil) în care nu s-a scris niciun cuvânt. Rezolvă „lipsesc bucăți” la
  emisiuni TV/reality (muzică, oameni care vorbesc peste). `HALUCINATII` scoate „Mulțumesc pentru
  vizionare” etc. din ambele treceri. Titlul videoului intră în promptul Whisper (doar `ro`).
  Test (FLEURS ro + muzică + întreruperi, `large-v3` CPU): WER 15,4% → 11,6%, cuvinte lipsă 35 → 4.
- **Corectura din context** (6 dec 2026, `editor/corectie.py`, `[transcriere] corectie_ai`, OPRITĂ):
  qwen3:4b propune variante pentru frazele cu cuvinte nesigure (p < 0.6), iar Whisper le notează pe
  sunet (`Ascultator.note`, `align` = probabilitatea textului dat). Testat pe CPU (FLEURS ro + voce
  peste + zgomot, 60 de fraze, apoi 60 în grupuri de 6 pentru context): WER neschimbat (42,2 → 42,1).
  De ce: (1) AI-ul mic propune rar ceva util (15–23 din 50–62 de fraze, mai ales retușuri); (2) nota
  Whisper NU e o ureche neutră: preferă textul propriu, așa că a respins o corectură bună
  („înnoatre” → „înoate”, −7,9) și a lăsat să treacă unele proaste. Idei rămase: AI-ul să ALEAGĂ
  dintre variantele lui Whisper (n-best), nu să inventeze; model Whisper reantrenat pe română.
- Separarea vocii cu Demucs (htdemucs) a fost testată și RESPINSĂ: WER 16,7% (artefacte), plus PyTorch.
- **Lanțul vocal remover → separarea vorbitorilor → Whisper** (6 dec 2026, cererea utilizatorului) testat și
  RESPINS. 60 de fraze FLEURS ro + a doua voce peste 40–70% din frază + muzică GTZAN, turbo pe CPU:
  original WER 29,3%; doar vocal remover (UVR-MDX-NET-Voc_FT) 28,8% (diferență în zgomotul măsurării);
  vocal remover + SepFormer (whamr16k) 43,4% (38,1% chiar alegând ideal pista bună); doar SepFormer 47,0%.
  Separarea taie bucăți din vorbitorul principal și lasă artefacte, iar Whisper le aude ca alte cuvinte.
  Whisper e deja antrenat pe voce cu muzică/zgomot, deci vocal removerul nu-i aduce aproape nimic.
- Modele reantrenate pe română (același test, 60 de fraze): IonGrozea/whisper-large-v3-turbo-ro WER 6,7% curat /
  40,9% greu față de turbo 8,9% / 42,3%, dar scrie totul cu litere mici și numerele în litere; netestat pe set mare.
  TransferRapid turbo-ro (27,6%) și readerbench small (18%) sunt mai slabe.
- **Set de test real din clipurile utilizatorului** (6 dec 2026, `clipbot/verificare/`): REGULA de acum
  e să nu schimbăm transcrierea botului până nu avem cifre pe acest set.
  - `4_VERIFICA_SUBTITRARI.bat` = `python -m clipbot verifica`: trece prin toate `missions/*/output/clipuri.json`
    + `clip_XX.words.json` și găsește ferestre de câteva secunde cu cuvinte p < 0.6 sau unde subtitrarea
    YouTube (`scan/<video_id>.json`, există doar pe calculatorul care a scanat sursa) scrie altceva.
    Timp clip → timp material: `clip_la_sursa(t, bucati) + offset_sursa`; alinierea cu YouTube se face
    în 2 pași (decalaj median, apoi fereastra exactă); diferențele doar de diacritice/despărțire nu contează.
    Plus 1 fragment „control” sigur pe clip (p ≥ 0.9), ca să vedem dacă o schimbare strică ce era bun.
    Sunetul se taie din `clip_XX.mp4` (16 kHz WAV, cu ~2 s context) în `data/verificare_transcriere/audio/`.
    Pagina (`127.0.0.1:8766`) redă exact fereastra; omul scrie textul corect → `raspunsuri.json`.
    Locurile verificate rămân înghețate (text + sunet) la o nouă căutare.
  - `5_MASOARA_TRANSCRIEREA.bat` = `python -m clipbot evalueaza-transcriere --model A --model B`:
    WER pe locurile verificate (cu/fără diacritice, fraze perfecte), pe grupuri (încredere mică,
    YouTube diferă, control), față de textul botului și de YouTube. Prompt = PROMPT ro + titlu + textul de
    dinainte (ca în bot); detalii în `verificare_transcriere/rezultate/`. Comparația corectă: modelele între
    ele în aceeași rulare (botul a avut context lung, aici sunt câteva secunde).
  - Model Hugging Face în format transformers (IonGrozea/whisper-large-v3-turbo-ro) se convertește o dată în
    `modele/<nume>-ct2` (float16, `pip install transformers torch` CPU). Repo-ul IonGrozea NU are
    `tokenizer.json`: fără el faster-whisper ia tokenizerul whisper-tiny (alte ID-uri de limbă la v3) →
    îl scriem din tokenizerul modelului.
  - `verifica --alternativa MODEL` pune pe pagină și textul altui model, ca a treia variantă.
  - Utilizatorul NU vrea să verifice sute de bucăți de mână (a făcut 10 din 282). Verdict automat:
    `6_COMPARA_CU_YOUTUBE.bat` = `python -m clipbot compara-youtube` (implicit turbo vs IonGrozea; instalează
    singur transformers+torch pentru conversie). Referința = textul YouTube exact pe bucată
    (`cauta.aliniere_youtube` + `youtube_fereastra`, recalculat din clip, merge pe `itemi.json` vechi), fără
    diacritice. Arată diferența față de YouTube, duelul (unde modelele scriu diferit, cine e mai aproape)
    și duelul doar pe bucățile NEalese după YouTube (cele alese pentru că botul diferea de YouTube
    dezavantajează turbo). Transcrierile se țin în `rezultate/transcrieri_<model>.json`. Orientativ:
    YouTube greșește în română; dacă iese strâns, un duel ascultat de om (A/B/0, doar unde diferă).
  - **Rezultat pe laptop (6 dec 2026, 282 de bucăți, 275 cu YouTube): IonGrozea RESPINS.** Diferență față
    de YouTube (fără diacritice): textul botului 25,1%, turbo pe bucată 36,0%, IonGrozea 41,3%. Duel unde
    diferă (259): turbo 139, IonGrozea 88, egal 32 (pe cele 39 nealese după YouTube: 18–15–6). Pe cele 10
    verificate de om: bot 21,8%, turbo pe bucată 35,8%, IonGrozea 44,1%, YouTube 24,0% (referințele omului
    sunt parțial varianta YouTube aleasă cu tasta 2). IonGrozea scrie numerele în litere, ceea ce îl
    penalizează puțin față de YouTube, dar nu explică diferența. Concluzie: rămâne `large-v3-turbo`.
  - Al doilea rezultat: contextul lung contează mult. Același turbo greșește 36% pe bucăți de câteva
    secunde și 25% în bot (emisiunea întreagă, `conditionare`). Cifrele din `evalueaza-transcriere`/
    `compara-youtube` sunt deci pesimiste; compară doar modelele între ele. IonGrozea n-a fost încercat
    cu context lung (ar cere sursa, adică retranscrierea unui clip).
  - **Combinația Whisper + YouTube** (`verificare/combinare.py`, cererea utilizatorului: YouTube are uneori
    diacritice și pare corect; bot 22% vs YouTube 24% pe cele 10 verificate, dar greșesc în locuri diferite).
    Regula `combina`: textul rămâne Whisper, un bloc de ≤3 cuvinte se ia de la YouTube DOAR unde Whisper are
    p < 0.6 și YouTube scrie alt cuvânt (nu doar fără diacritice); punctuația și majuscula rămân ale lui
    Whisper. Alta decât vechea `aliniere._bloc` (`cuvinte_youtube`, SIGUR = 0.9). Măsurare: `7_DUEL_YOUTUBE.bat`
    = `python -m clipbot duel-youtube`: doar bucățile unde combinația schimbă ceva, A/B amestecat (seed = id),
    cuvintele diferite evidențiate, o tastă pe bucată → `duel_raspunsuri.json`; scorul apare în fereastra
    neagră.
  - **Rezultatul duelului (laptop, 6 dec 2026): 49 din 120 de bucăți ascultate → textul combinat 16, botul 6,
    la fel/amândouă greșite 27** (16 din 22 alegeri clare; din noroc ar ieși ~3% din cazuri). Utilizatorul:
    sunetul e des greu de înțeles chiar și pentru el, deci multe „la fel”. **Combinația e PORNITĂ în bot**:
    `[transcriere] combina_youtube = true`, `combina_prag = 0.6`; regula stă în `aliniere.bloc_combinat`
    (folosită și de `verificare.combinare`), apelată din `aliniere.aliniaza(combina_prag=...)` în
    `proces.mod_rapid` (nu la marginile secțiunii, doar dacă timpul YouTube se potrivește ±1,5 s) și din
    `proces.retranscrie` (`_combina_clip_cu_youtube`, dacă `scan/` există pe calculator). Clipurile existente
    NU au fost schimbate. Cuvintele corectate în editor primesc `p = 1` + `manual` (`marcheaza_corectate`)
    și nu se ating niciodată (înainte editorul păstra p-ul vechi).
  - Recenzie (6 dec 2026): `bloc_combinat` schimba tot blocul (≤3 cuvinte) dacă UN cuvânt era nesigur
    („Maria” p 0.98 → „Mario”). Acum, la același număr de cuvinte, se schimbă doar cuvintele cu p < prag
    (fiecare își păstrează punctuația); la alt număr de cuvinte, blocul se schimbă doar dacă niciun
    cuvânt nu are p ≥ 0.9. Regula e mai prudentă decât cea măsurată în duel (care a câștigat 16–6).
  - `retranscrie`: dacă re-randarea eșuează, `.words.json` vechi se pune la loc (rămânea textul nou
    lângă MP4/.srt vechi).
  - Rămas de făcut: nume proprii/străine („Mykonos” scris ca un cuvânt românesc și de Whisper, și de YouTube).
- Cuvinte englezești în vorbire românească („booty”) rămân greu: se rezolvă cu regula din glosar
  (`botii -> booty`) sau manual în editor.

## Sincronizare PC ↔ laptop
Cod: GitHub (`3_PORNESTE_SITE.bat` face `git pull --ff-only` la pornire). Date (`data/`): Syncthing,
fără `raw`/`scan`/`uploads` (vezi `store.STIGNORE`, scris automat în `data/.stignore`). Locul datelor:
`CLIPBOT_DATA` sau fișierul `.data_dir` (`store.folder_date()`). Ghid pentru utilizator:
`SINCRONIZARE_PC_LAPTOP.md`. Clipurile fără sursă locală au `sursa_ok=false` și editorul e dezactivat.

## Teste
`python -m pytest -q` (Studio și fluxul); site-ul plătit: `python -m pytest -q tests_web`. Două teste de randare (`test_randare_scurta`, `test_randare_split2...`) cer
**FFmpeg 7+** (`-/filter_complex`); pe FFmpeg 6.1 eșuează — nu e o regresie.

## Flux Git
Lucrul se face pe o ramură `claude/...`, utilizatorul unește (merge) PR-ul pe `main`, apoi rulează
`ACTUALIZEAZA_DE_PE_GITHUB.bat`. Nu crea PR fără să ți se ceară.

## Testat real (5 dec 2026, laptopul utilizatorului, RTX 4050, Ollama qwen3:4b)
Rulat cap-coadă de 2 ori `clipbot clip <emisiune 59 min> --clipuri 3` cu `CLIPBOT_DATA` într-un folder
de test: ~10 min pentru 3 clipuri, fără erori; split3 cu fețe reale arată corect. Ce s-a reparat după:
- **Hashtaguri pe temă greșită** (#gaming, #imobiliare la reality show): rădăcinile temelor sunt
  banale (frate, bani, mașin, casa). Acum o temă cere ≥2 cuvinte diferite din ea, iar la material
  liber „gaming” vine doar dacă `tema == "gaming"` (`sablon.hashtaguri`).
- **AI-ul mic copia descrierea câmpului** („Explicație scurtă în română”) și **strica cifrele** în
  titlul de pe ecran („€15.60” în loc de €15,600). `llm.text_sigur()` aruncă textul-model și orice
  titlu/descriere cu un număr (≥2 cifre) care nu apare în text sau în titlul sursei; hashtagurile
  AI cu ≥3 cifre („#156015”) se aruncă. Motivul WOW se cere ca „ce îi va plăcea publicului”.
- **Lucrările din Studio rulau în paralel** (Whisper + AI de 2 ori în 6 GB, același `clipuri.json`):
  acum `server._LUCRU_GREU` le pune la coadă, cu mesajul „În așteptare…”.
- **Data/ora clipurilor:** fiecare clip nou are `creat` (secunde Unix) și `lot` (pornirea rulării) în
  `clipuri.json`; re-randarea/retranscrierea nu le schimbă. Studio arată ora pe fiecare card, „NOU” pe
  ultimul lot (`server.marcheaza_noi`) și ordinea „Cele mai noi” / „Scor WOW”. Clipurile vechi fără
  `creat` arată „modificat <ora MP4>” și se grupează după pauze > 10 min.
- Textul-model venea și din `analiza_wow.rafineaza_cu_llm_local` (exemplul din prompt); filtrat tot cu
  `llm.text_sigur`.
(Fundalul „fit” și încadrarea la tăieturi rapide: vezi mai sus.)
