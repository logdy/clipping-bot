"""Salveaza misiunile ca data/missions/<id>/mission.json."""
import json
import os
from pathlib import Path

from .models import Misiune

RADACINA = Path(__file__).resolve().parent.parent
MISIUNI = RADACINA / "data" / "missions"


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
