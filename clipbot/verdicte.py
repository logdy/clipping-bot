"""Verdictul omului pe fiecare clip, dat dintr-un clic in Studio, si diagnosticul din ele.

Intrebarea e una singura: „L-ai trimite la dublaj asa cum e?”
  ok      = ✅ gata de dublaj
  moment  = ❌ momentul e slab (problema e la alegerea momentelor / clasament)
  inceput = ✂️ momentul e bun, dar incepe prost (taietura)
  final   = ✂️ momentul e bun, dar finalul strica ideea (taietura)

Verdictele stau separat, in output/verdicte.json (nu in clipuri.json): o rulare care scrie
clipuri.json in acelasi timp nu le poate sterge. Din ele `rezumat` spune cate din primele 3
clipuri ale fiecarei generari erau gata si unde se pierde cel mai des (moment sau taieturi)."""
import json
import time
from pathlib import Path

from . import store

VERDICTE = {
    "ok": "✅ gata de dublaj",
    "moment": "❌ moment slab",
    "inceput": "✂️ început prost",
    "final": "✂️ final prost",
}
PRIMELE = 3          # cate clipuri dintr-o generare conteaza (cele cu WOW-ul cel mai mare)


def _cale(folder: Path) -> Path:
    return Path(folder) / "output" / "verdicte.json"


def citeste(folder: Path) -> dict:
    try:
        date = json.loads(_cale(folder).read_text(encoding="utf-8"))
        return date if isinstance(date, dict) else {}
    except (OSError, ValueError):
        return {}


def salveaza(folder: Path, n: int, verdict) -> dict:
    """verdict = una din VERDICTE sau None (sterge verdictul). Intoarce toate verdictele."""
    if verdict is not None and verdict not in VERDICTE:
        raise ValueError(f"verdict necunoscut: {verdict}")
    toate = citeste(folder)
    if verdict is None:
        toate.pop(str(n), None)
    else:
        toate[str(n)] = {"v": verdict, "timp": int(time.time())}
    cale = _cale(folder)
    cale.parent.mkdir(parents=True, exist_ok=True)
    tmp = cale.with_suffix(".tmp")
    tmp.write_text(json.dumps(toate, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(cale)
    return toate


def _generari(recs: dict) -> dict:
    """{lot: [(n, rec)]}: clipurile facute in aceeasi rulare. Clipurile vechi fara `lot`
    se grupeaza dupa pauze de peste 10 minute intre ele (ca in Studio)."""
    grupe, fara = {}, []
    for k, r in recs.items():
        if not isinstance(r, dict):
            continue
        if r.get("lot") is not None:
            grupe.setdefault(f"lot{r['lot']}", []).append((int(k), r))
        else:
            fara.append((int(k), r))
    fara.sort(key=lambda x: x[1].get("creat") or x[0])
    ultim, idx = None, 0
    for n, r in fara:
        t = r.get("creat")
        if not t or not ultim or t - ultim > 600:
            idx += 1
        grupe.setdefault(f"vechi{idx}", []).append((n, r))
        ultim = t
    return grupe


def rezumat_misiune(folder: Path, recs: dict = None) -> dict:
    folder = Path(folder)
    if recs is None:
        try:
            recs = json.loads((folder / "output" / "clipuri.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            recs = {}
    verd = citeste(folder)
    r = {"total": 0, **{k: 0 for k in VERDICTE}, "primele": 0, "primele_ok": 0,
         "alternative": 0, "alternative_ok": 0}
    for n, v in verd.items():
        if n in recs and v.get("v") in VERDICTE:
            r["total"] += 1
            r[v["v"]] += 1
            if recs[n].get("e_alternativa"):
                r["alternative"] += 1
                r["alternative_ok"] += v["v"] == "ok"
    for clipuri in _generari(recs).values():
        top = sorted(clipuri, key=lambda x: -(x[1].get("scor_wow") or 0))[:PRIMELE]
        for n, _ in top:
            v = (verd.get(str(n)) or {}).get("v")
            if v in VERDICTE:
                r["primele"] += 1
                r["primele_ok"] += v == "ok"
    return r


def aduna(rezumate) -> dict:
    total = {}
    for r in rezumate:
        for k, v in r.items():
            total[k] = total.get(k, 0) + v
    return total


def diagnostic(r: dict) -> str:
    """Unde se pierde cel mai des un clip bun, in cuvinte simple."""
    if not r.get("total"):
        return "Încă niciun verdict. Apasă pe clipuri ✅ / ❌ / ✂️ după ce te uiți la ele."
    taieturi = r.get("inceput", 0) + r.get("final", 0)
    if r["total"] - r.get("ok", 0) == 0:
        return "Toate clipurile judecate sunt gata de dublaj."
    if taieturi > r.get("moment", 0):
        unde = "finalul" if r.get("final", 0) >= r.get("inceput", 0) else "începutul"
        return (f"Momentele sunt bune, dar se pierde la tăieturi (mai des {unde}): de lucrat la "
                "stabilirea începutului și a finalului.")
    if r.get("moment", 0) > taieturi:
        return "Se pierde la alegerea momentelor: de lucrat la preselecție și clasament."
    return "Momentele slabe și tăieturile proaste sunt la egalitate: mai sunt nevoie de verdicte."


def text_rezumat(r: dict) -> str:
    if not r.get("total"):
        return diagnostic(r)
    linii = [f"{r['total']} clipuri judecate: " + ", ".join(
        f"{VERDICTE[k]} {r.get(k, 0)}" for k in VERDICTE)]
    if r.get("primele"):
        linii.append(f"Din primele {PRIMELE} ale fiecărei generări: {r['primele_ok']} din "
                     f"{r['primele']} gata de dublaj ({round(100 * r['primele_ok'] / r['primele'])}%).")
    if r.get("alternative"):
        linii.append(f"Clipuri cu „altă tăietură” aleasă de bot: {r['alternative']}, din care "
                     f"{r['alternative_ok']} gata de dublaj.")
    linii.append(diagnostic(r))
    return "\n".join(linii)


def rezumat_tot(data: Path = None) -> dict:
    baza = (Path(data) if data else store.DATA) / "missions"
    return aduna(rezumat_misiune(f.parent.parent) for f in baza.glob("*/output/clipuri.json"))
