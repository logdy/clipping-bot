"""Salveaza misiunile ca data/missions/<id>/mission.json."""
import json
import os
from pathlib import Path

from .models import Misiune

RADACINA = Path(__file__).resolve().parent.parent

# Ce nu se sincronizeaza intre calculatoare (Syncthing, fisierul data/.stignore): sursele
# descarcate sunt foarte mari si se pot descarca din nou; proiectele si clipurile gata raman.
STIGNORE = """// AuraClipping Studio: se sincronizeaza proiectele si clipurile gata, NU sursele mari.
// Sursele descarcate (raw), analizele temporare (scan) si videourile incarcate (uploads) raman
// pe fiecare calculator.
raw
scan
/uploads
*.partial.mp4
*.tmp
"""


def folder_date() -> Path:
    """Unde sunt proiectele si clipurile: variabila CLIPBOT_DATA, sau calea scrisa in fisierul
    .data_dir din folderul proiectului, sau implicit folderul `data`. Util ca sa pui datele intr-un
    folder sincronizat intre PC si laptop."""
    ales = os.environ.get("CLIPBOT_DATA", "").strip()
    fisier = RADACINA / ".data_dir"
    if not ales and fisier.is_file():
        ales = fisier.read_text(encoding="utf-8").strip().strip('"')
    return Path(ales).expanduser() if ales else RADACINA / "data"


DATA = folder_date()
MISIUNI = DATA / "missions"


def asigura_stignore() -> None:
    """Creeaza data/.stignore daca lipseste (Syncthing nu il sincronizeaza intre calculatoare,
    deci fiecare calculator trebuie sa-l aiba)."""
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        cale = DATA / ".stignore"
        if not cale.exists():
            cale.write_text(STIGNORE, encoding="utf-8")
    except OSError:
        pass


def _pastreaza_descarcari(nou: dict, vechi: dict) -> dict:
    """La reimport, nu pierde linkurile si fisierele deja descarcate."""
    dupa_titlu = {m["titlu"]: m for m in vechi.get("materiale", [])}
    for m in nou["materiale"]:
        v = dupa_titlu.pop(m["titlu"], None)
        if v:
            m["url"] = m.get("url") or v.get("url")
            if v.get("fisier"):
                m["fisier"] = v["fisier"]
    nou["materiale"] += [v for v in dupa_titlu.values() if v.get("fisier")]
    return nou


def salveaza(m: Misiune, baza: Path = MISIUNI) -> Path:
    folder = baza / m.id
    (folder / "raw").mkdir(parents=True, exist_ok=True)  # aici pune Fetcher-ul materialele
    tinta = folder / "mission.json"
    date = m.ca_dict()
    if tinta.exists():
        date = _pastreaza_descarcari(date, json.loads(tinta.read_text(encoding="utf-8")))
    tmp = tinta.with_suffix(".tmp")
    tmp.write_text(json.dumps(date, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, tinta)
    return tinta


def toate(baza: Path = MISIUNI) -> list:
    return [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(baza.glob("*/mission.json"))]
