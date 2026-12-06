"""Combinatia Whisper + subtitrarea YouTube si duelul ascultat care o masoara.

Regula: textul ramane cel Whisper (cu diacritice si punctuatie), iar un cuvant (sau 2-3) se ia de la
YouTube DOAR unde Whisper nu era sigur (p < prag) si YouTube scrie alt cuvant, nu doar aceleasi
litere fara diacritice. Exemplu: „bine alb sau roșu” (p mic pe „bine”) + YouTube „vin alb sau rosu”
-> „vin alb sau roșu”.

Duelul: pe locurile gasite de `verifica`, doar unde combinatia schimba ceva, omul asculta si alege
intre textul botului si textul combinat (aratate ca A/B amestecat, fara sa stie care e care)."""
import json
import random
import re
import time
from pathlib import Path

from .. import store
from . import cauta

PRAG = 0.6
def combina(cuv: list, aliniere, prag: float = PRAG) -> list:
    """Cuvintele clipului cu cuvintele nesigure inlocuite de cele YouTube, cu ACEEASI regula ca in
    bot (`editor.aliniere.bloc_combinat`). Cuvintele luate de la YouTube au "src": "yt"."""
    from ..editor.aliniere import bloc_combinat
    if not aliniere:
        return [dict(w) for w in cuv]
    opcodes, sel = aliniere
    rezultat = []
    for tag, i1, i2, j1, j2 in opcodes:
        nou = bloc_combinat(cuv[i1:i2], sel[j1:j2], prag) if tag == "replace" else None
        rezultat += nou or [dict(w) for w in cuv[i1:i2]]
    return rezultat


def _clip(baza: Path, mid: str, n: int):
    folder = baza / mid
    out = folder / "output"
    rec = (cauta._citeste(out / "clipuri.json", {}) or {}).get(str(n)) or {}
    cuv = cauta._citeste(out / f"clip_{n:02}.words.json", None)
    if isinstance(cuv, dict):
        cuv = cuv.get("cuvinte")
    if not cuv:
        return None, None
    yt = cauta.cuvinte_youtube(folder, rec.get("video_id"))
    return cuv, (cauta.aliniere_youtube(cuv, rec, yt) if yt else None)


def _fereastra(cuv: list, a: float, b: float) -> list:
    return [w for w in cuv if a <= (w["s"] + w["e"]) / 2 <= b]


def _la_fel(a: str, b: str) -> bool:
    return re.sub(r"[^\w]", "", a.lower()) == re.sub(r"[^\w]", "", b.lower())


def pregateste_duel(prag: float = PRAG, data: Path = None) -> dict:
    """Construieste duel.json: locurile unde combinatia schimba textul botului.
    Alegerile deja facute (duel_raspunsuri.json) se pastreaza."""
    data = data or store.DATA
    baza = data / "missions"
    folder = cauta.folder_set(data)
    itemi = cauta._citeste(folder / "itemi.json", []) or []
    if not itemi:
        raise SystemExit("Nu există locuri: rulează întâi 4_VERIFICA_SUBTITRARI.bat "
                         "(poți închide pagina imediat).")
    clipuri, duel = {}, []
    fara_yt = 0
    for x in itemi:
        cheie = (x["misiune"], x["clip"])
        if cheie not in clipuri:
            cuv, al = _clip(baza, *cheie)
            clipuri[cheie] = (cuv, combina(cuv, al, prag) if cuv and al else None)
        cuv, comb = clipuri[cheie]
        if not cuv or comb is None:
            fara_yt += 1
            continue
        vechi = _fereastra(cuv, x["a"], x["b"])
        if not _la_fel(cauta.text(vechi), x["whisper"]):
            continue                           # clipul s-a schimbat de cand s-a gasit locul
        nou = cauta.text(_fereastra(comb, x["a"], x["b"]))
        if _la_fel(nou, x["whisper"]):
            continue
        rnd = random.Random(x["id"])           # aceeasi asezare A/B la fiecare rulare
        bot_e_a = rnd.random() < 0.5
        duel.append({"id": x["id"], "misiune": x["misiune"], "clip": x["clip"], "a": x["a"],
                     "b": x["b"], "audio": x["audio"], "tinta": x["tinta"],
                     "titlu_sursa": x.get("titlu_sursa", ""),
                     "A": x["whisper"] if bot_e_a else nou, "B": nou if bot_e_a else x["whisper"],
                     "bot": "A" if bot_e_a else "B"})
    cauta._scrie(folder / "duel.json", duel)
    return {"locuri": len(itemi), "duel": len(duel), "fara_youtube": fara_yt}


def scor_duel(data: Path = None) -> dict:
    folder = cauta.folder_set(data)
    duel = {d["id"]: d for d in cauta._citeste(folder / "duel.json", []) or []}
    rasp = cauta._citeste(folder / "duel_raspunsuri.json", {}) or {}
    r = {"total": len(duel), "facute": 0, "bot": 0, "combinat": 0, "egal": 0}
    for i, alegere in rasp.items():
        d = duel.get(i)
        if not d:
            continue
        r["facute"] += 1
        ales = alegere.get("ales")
        if ales == "0":
            r["egal"] += 1
        elif ales == d["bot"]:
            r["bot"] += 1
        else:
            r["combinat"] += 1
    return r


def salveaza_alegere(id_item: str, ales, data: Path = None) -> dict:
    folder = cauta.folder_set(data)
    cale = folder / "duel_raspunsuri.json"
    toate = cauta._citeste(cale, {}) or {}
    if ales is None:
        toate.pop(id_item, None)
    else:
        toate[id_item] = {"ales": ales, "timp": int(time.time())}
    cauta._scrie(cale, toate)
    return scor_duel(data)


def rezumat_text(r: dict) -> str:
    return (f"{r['facute']} din {r['total']} alese: textul combinat {r['combinat']}, "
            f"botul {r['bot']}, la fel {r['egal']}")


def scrie_rezultat(data: Path = None) -> Path:
    folder = cauta.folder_set(data) / "rezultate"
    folder.mkdir(parents=True, exist_ok=True)
    cale = folder / (time.strftime("%Y-%m-%d_%H%M") + "_duel_youtube.json")
    cale.write_text(json.dumps(scor_duel(data), ensure_ascii=False, indent=1), encoding="utf-8")
    return cale
