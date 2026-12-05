# AuraClipping Studio (`clipping-bot`) — context pentru orice sesiune Claude

Acest fișier există ca să poți continua lucrul de pe ORICE calculator: o sesiune nouă citește
asta și știe unde am rămas. Actualizează-l când se schimbă ceva important.

## Ce este
Alternativă locală, gratuită, la OpusClip: din linkuri (YouTube etc.) sau fișiere video face
clipuri verticale 9:16 cu subtitrări, titlu, descriere și hashtag-uri. Fără cloud, fără tokeni.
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

## Decizii luate (nu le relua fără motiv)
- **Durata**: ce scrie utilizatorul în câmpul „Durată” (ex. `40-120`) are prioritate; ținta = mijlocul
  intervalului, iar lungimea o decide ideea (nu o țintă fixă). Valorile din config sunt doar implicite.
- **LLM**: `qwen3:4b` (6 GB VRAM), schimbabil în `[llm] model`. Instalare: butonul din Studio
  (`/api/ai/setup`, winget + `ollama pull`).
- **Vorbitor activ NU se implementează** (utilizatorul nu l-a dorit; la 2-3 persoane se văd toți).
- **Emoji pe ecran în subtitrări: NU** (randarea emoji în libass/Windows nu e sigură). Emoji apar doar
  în descrierea de postare scrisă de AI. „Trend” din OpusClip nu se poate offline.
- Titlul hook pe ecran apare doar dacă AI-ul local e activ (`titlu_ecran` în config).

## Transcriere (calitatea subtitrărilor)
- Fin: `large-v3` (`model_alt`) pentru ORICE limbă în afară de engleză; `large-v3-turbo` doar la engleză.
  Pe 6 GB rulează `int8_float16` (`hardware.profil_whisper`). Pre-scanarea rapidă rămâne pe model mic.
- Textul rămâne cel Whisper (cu diacritice). Cuvintele din subtitrarea YouTube NU se mai folosesc
  (`[transcriere] cuvinte_youtube = false`): erau fără diacritice și greșite în română. De la YouTube
  se iau doar timpii și schimbările de vorbitor.
- `.words.json` păstrează `p` (încrederea); editorul colorează cuvintele cu p < 0.6.
- `proces.retranscrie()` + buton „Retranscrie” în editor refac textul unui clip existent (cere sursa).
- `umple_goluri` (`[transcriere] umple_goluri = true`): a doua trecere Whisper, fără VAD, doar pe
  zonele cu vorbire (VAD sensibil) în care nu s-a scris niciun cuvânt. Rezolvă „lipsesc bucăți” la
  emisiuni TV/reality (muzică, oameni care vorbesc peste). `HALUCINATII` scoate „Mulțumesc pentru
  vizionare” etc. din ambele treceri. Titlul videoului intră în promptul Whisper (doar `ro`).
  Test (FLEURS ro + muzică + întreruperi, `large-v3` CPU): WER 15,4% → 11,6%, cuvinte lipsă 35 → 4.
- Separarea vocii cu Demucs (htdemucs) a fost testată și RESPINSĂ: WER 16,7% (artefacte), plus PyTorch.
- Cuvinte englezești în vorbire românească („booty”) rămân greu: se rezolvă cu regula din glosar
  (`botii -> booty`) sau manual în editor.

## Sincronizare PC ↔ laptop
Cod: GitHub (`3_PORNESTE_SITE.bat` face `git pull --ff-only` la pornire). Date (`data/`): Syncthing,
fără `raw`/`scan`/`uploads` (vezi `store.STIGNORE`, scris automat în `data/.stignore`). Locul datelor:
`CLIPBOT_DATA` sau fișierul `.data_dir` (`store.folder_date()`). Ghid pentru utilizator:
`SINCRONIZARE_PC_LAPTOP.md`. Clipurile fără sursă locală au `sursa_ok=false` și editorul e dezactivat.

## Teste
`python -m pytest -q`. Două teste de randare (`test_randare_scurta`, `test_randare_split2...`) cer
**FFmpeg 7+** (`-/filter_complex`); pe FFmpeg 6.1 eșuează — nu e o regresie.

## Flux Git
Lucrul se face pe o ramură `claude/...`, utilizatorul unește (merge) PR-ul pe `main`, apoi rulează
`ACTUALIZEAZA_DE_PE_GITHUB.bat`. Nu crea PR fără să ți se ceară.

## Nepracticat încă (spune-i utilizatorului)
Încadrarea cu 3 persoane și AI-ul Qwen3 au fost testate doar cu date simulate (fără fețe reale /
fără Ollama în containerul de dezvoltare). Primul test real al utilizatorului e informația cea mai
valoroasă: praguri de detecție fețe, calitatea alegerii momentelor, timpul pe 6 GB VRAM.
