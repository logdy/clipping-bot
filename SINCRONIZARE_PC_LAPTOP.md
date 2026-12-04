# Aceleași proiecte pe PC și pe laptop, automat

Două lucruri se sincronizează, fiecare în felul lui:

| Ce | Cum | Automat? |
|---|---|---|
| **Programul** (codul) | GitHub. `3_PORNESTE_SITE.bat` face singur `git pull` la fiecare pornire. | Da, la pornirea site-ului |
| **Proiectele și clipurile** (`data`) | Syncthing, gratuit, direct între PC și laptop | Da, în fundal |

Sursele descărcate (`raw`) **nu** se sincronizează (sunt mari și se pot descărca din nou). Clipurile
gata, proiectele, descrierile și subtitrările se sincronizează. Pe celălalt calculator, la un clip
fără sursă butonul de editare apare ca „Sursă lipsă”; MP4-ul se poate descărca normal.

## O singură dată, pe fiecare calculator

### 1. Programul cu Git (nu ZIP)
```
winget install --id Git.Git -e
git clone https://github.com/logdy/clipping-bot.git
```
Intră în folderul `clipping-bot`, rulează `1_INSTALEAZA.bat`, apoi pornește `3_PORNESTE_SITE.bat`
**o dată** (creează `data\.stignore`, care exclude sursele din sincronizare). Închide-l.
Dacă ai deja un folder din ZIP, fă un clone nou și copiază în el folderul `data`.

### 2. Syncthing
```
winget install -e --id BillStewart.SyncthingWindowsSetup
```
În installer alege să pornească automat la pornirea Windows. Apoi se deschide `http://127.0.0.1:8384`.

### 3. Legarea celor două calculatoare (o singură dată)
1. Pe PC: **Actions → Show ID** și copiază codul.
2. Pe laptop: **Add Remote Device**, lipește codul PC-ului, salvează. Fă la fel invers (ID-ul laptopului pe PC) sau acceptă cererea care apare.

### 4. Folderul `data`
1. Pe PC: **Add Folder**, la *Folder Path* alege folderul `data` din proiect, la *Sharing* bifează laptopul.
2. Pe laptop apare o cerere: acceptă-o și la cale alege folderul `data` din proiectul de pe laptop (existența lui `.stignore` e deja asigurată din pasul 1).

De acum, ce lucrezi pe unul apare singur pe celălalt.

## Reguli simple
- **Nu rula site-ul pe ambele calculatoare în același timp** și nu-l porni înainte ca Syncthing să
  arate **Up to Date**. Altfel pot apărea fișiere `*.sync-conflict-*`.
- Syncthing sincronizează doar când ambele calculatoare sunt pornite în același timp (în aceeași
  rețea sau cu internet). Lucrezi pe PC, îl lași pornit câteva minute, apoi pornești laptopul.
- Modelele AI (Ollama, Whisper) și mediul Python (`.venv`) se instalează separat pe fiecare calculator.

## Alt loc pentru date
Dacă vrei datele în alt folder (de exemplu pe alt disc), creează în folderul proiectului un fișier
`.data_dir` care conține calea (ex. `D:\AuraDate`), sau setează variabila de mediu `CLIPBOT_DATA`.
