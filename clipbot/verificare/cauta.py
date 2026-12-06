"""Gaseste locurile suspecte din toate clipurile: cuvinte cu incredere mica (p < prag) si locurile
unde subtitrarea YouTube a sursei (data/missions/<id>/scan/<video>.json, daca exista pe acest
calculator) scrie altceva decat Whisper. Fiecare loc devine o "fereastra" de cateva secunde, cu
sunetul taiat din clip (16 kHz mono WAV), ca omul sa asculte si sa scrie textul corect."""
import difflib
import json
import random
import re
import statistics
import subprocess
import time
from pathlib import Path

from .. import store
from ..editor.lexicon import fara_diacritice

PRAG = 0.6
LEGARE = 1.5          # doua locuri suspecte mai apropiate de atat (s) intra in aceeasi fereastra
PAUZA = 0.6           # o pauza mai lunga opreste extinderea ferestrei (granita naturala de fraza)
MAX_FEREASTRA = 9.0   # s
CONTEXT_INAINTE, CONTEXT_DUPA = 2.0, 1.0   # sunet in plus pentru "Ascultă cu context"
MAX_BLOC_YT = 6       # blocuri diferite mai lungi = aliniere nesigura, nu le arat
_CENZURAT = re.compile(r"^_+[.,!?]*$")


def folder_set(data: Path = None) -> Path:
    return (data or store.DATA) / "verificare_transcriere"


def norm(t: str) -> str:
    """Pentru comparatie: fara diacritice, fara punctuatie, litere mici."""
    return re.sub(r"[^\w]", "", fara_diacritice(t or ""))


def clip_la_sursa(t: float, bucati: list) -> float:
    """Timpul din clip -> timpul din fisierul sursa (bucatile pastrate, lipite una dupa alta)."""
    acc = 0.0
    for a, b, *_ in bucati:
        if t <= acc + (b - a) + 0.02:
            return a + (t - acc)
        acc += b - a
    a, b, *_ = bucati[-1]
    return b + (t - acc)


def _citeste(cale: Path, implicit=None):
    try:
        return json.loads(cale.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return implicit


def cuvinte_youtube(folder_misiune: Path, video_id: str) -> list:
    """Cuvintele subtitrarii YouTube salvate la scanare (timpi in material), fara marcaje."""
    if not video_id:
        return []
    date = _citeste(folder_misiune / "scan" / f"{video_id}.json", {}) or {}
    rezultat = []
    for w in date.get("cuvinte") or []:
        t = (w.get("t") or "").replace(">>", "").strip()
        if t and not _CENZURAT.match(t) and norm(t):
            rezultat.append({"s": float(w["s"]), "e": float(w.get("e", w["s"])), "t": t})
    return rezultat


def _aliniaza(A: list, yt: list):
    B = [norm(y["t"]) for y in yt]
    return difflib.SequenceMatcher(None, A, B, autojunk=False), B


def aliniere_youtube(cuv: list, rec: dict, yt: list):
    """Alinierea cuvintelor clipului cu subtitrarea YouTube pe aceeasi bucata de material:
    (opcodes difflib, cuvintele YouTube folosite) sau None daca nu se potrivesc sigur."""
    bucati = rec.get("bucati") or []
    if not cuv or not yt or not bucati:
        return None
    offset = float(rec.get("offset_sursa") or 0.0)
    mat = [clip_la_sursa(w["s"], bucati) + offset for w in cuv]
    A = [norm(w["t"]) for w in cuv]

    def fereastra(delta, marja):
        return [y for y in yt if mat[0] + delta - marja <= y["s"] <= mat[-1] + delta + marja]

    # 1) aliniere larga ca sa aflu decalajul real; 2) aliniere stransa pe exact bucata clipului
    sel = fereastra(0.0, 4.0)
    sm, _ = _aliniaza(A, sel)
    dif = [sel[j + k]["s"] - mat[i + k] for i, j, n in sm.get_matching_blocks() for k in range(n)]
    if len(dif) < max(5, 0.3 * len(A)):
        return None
    delta = statistics.median(dif)
    if abs(delta) > 4.0:
        return None
    sel = fereastra(delta, 0.6)
    sm, _ = _aliniaza(A, sel)
    potrivite = sum(n for _, _, n in sm.get_matching_blocks())
    if potrivite < max(5, 0.3 * len(A)):
        return None
    return sm.get_opcodes(), sel


def youtube_fereastra(aliniere, i: int, j: int):
    """Textul YouTube pentru cuvintele clipului i..j (inclusiv), din aliniere; None daca la
    margini YouTube nu se potriveste cuvant cu cuvant (nu stiu exact unde incepe/se termina)."""
    if not aliniere:
        return None
    opcodes, sel = aliniere
    J1 = J2 = None
    for tag, i1, i2, j1, j2 in opcodes:
        if tag == "insert":
            if i < i1 <= j:
                J1 = j1 if J1 is None else min(J1, j1)
                J2 = j2 if J2 is None else max(J2, j2)
            continue
        if i2 <= i or i1 > j:
            continue
        if tag == "equal":
            a, b = j1 + max(i, i1) - i1, j1 + min(j + 1, i2) - i1
        else:
            if i1 < i or i2 > j + 1:
                return None                  # blocul diferit trece peste marginea ferestrei
            a, b = j1, j2
        J1 = a if J1 is None else min(J1, a)
        J2 = b if J2 is None else max(J2, b)
    if J1 is None:
        return None
    return text(sel[J1:J2])


def diferente_youtube(cuv: list, rec: dict, yt: list, aliniere=False) -> dict:
    """Compara textul clipului cu subtitrarea YouTube pe aceeasi bucata de material.
    Intoarce {"blocuri": [(i1, i2, [cuvinte YouTube])], "confirmat": set(indici), "ok": bool}.
    Bloc (i1, i2): cuvintele Whisper cuv[i1:i2] sunt scrise altfel la YouTube (i1 == i2: YouTube
    are cuvinte in plus acolo, adica Whisper poate a sarit ceva)."""
    gol = {"blocuri": [], "confirmat": set(), "ok": False}
    if aliniere is False:
        aliniere = aliniere_youtube(cuv, rec, yt)
    if not aliniere:
        return gol
    opcodes, sel = aliniere
    A = [norm(w["t"]) for w in cuv]
    B = [norm(y["t"]) for y in sel]
    rezultat = {"blocuri": [], "confirmat": set(), "ok": True}
    for tag, i1, i2, j1, j2 in opcodes:
        if tag == "equal":
            rezultat["confirmat"].update(range(i1, i2))
            continue
        if "".join(A[i1:i2]) == "".join(B[j1:j2]):
            continue                                  # "într-un" / "într un": aceleasi litere
        if i2 - i1 > MAX_BLOC_YT or j2 - j1 > MAX_BLOC_YT:
            continue
        if tag == "insert" and (i1 == 0 or i1 == len(A) or j2 - j1 > 3):
            continue                                  # la margini YouTube doar continua fraza
        if tag == "delete":
            # YouTube sare des cuvinte; arat doar unde nici Whisper nu era sigur
            if i2 - i1 > 2 or min(cuv[k].get("p", 1.0) for k in range(i1, i2)) >= 0.9:
                continue
        rezultat["blocuri"].append((i1, i2, [y["t"] for y in sel[j1:j2]]))
    return rezultat


def _ferestre(cuv: list, locuri: list) -> list:
    """locuri = [(i_prim, i_ultim)] (indici de cuvinte suspecte) -> ferestre [(i, j)] extinse cu
    cateva cuvinte de context si unite cand sunt apropiate."""
    locuri = sorted(locuri)
    unite = []
    for i, j in locuri:
        if unite and cuv[i]["s"] - cuv[unite[-1][1]]["e"] < LEGARE:
            unite[-1] = (unite[-1][0], max(unite[-1][1], j))
        else:
            unite.append((i, j))
    rezultat = []
    for i, j in unite:
        # context: 2-4 cuvinte (~1,2 s) de fiecare parte, dar nu peste o pauza
        i0, j0 = i, j
        while (i > 0 and i0 - i < 4 and cuv[i]["s"] - cuv[i - 1]["e"] <= PAUZA
               and cuv[j]["e"] - cuv[i - 1]["s"] <= MAX_FEREASTRA
               and (i0 - i < 2 or cuv[i0]["s"] - cuv[i]["s"] < 1.2)):
            i -= 1
        while (j < len(cuv) - 1 and j - j0 < 4 and cuv[j + 1]["s"] - cuv[j]["e"] <= PAUZA
               and cuv[j + 1]["e"] - cuv[i]["s"] <= MAX_FEREASTRA
               and (j - j0 < 2 or cuv[j]["e"] - cuv[j0]["e"] < 1.2)):
            j += 1
        if rezultat and i <= rezultat[-1][1] + 1:
            rezultat[-1] = (rezultat[-1][0], max(rezultat[-1][1], j))
        else:
            rezultat.append((i, j))
    return rezultat


def _limite(cuv: list, i: int, j: int) -> tuple:
    """Intervalul de sunet al ferestrei: putin inainte/dupa cuvinte, dar fara sa intre in
    cuvantul vecin (granita la jumatatea pauzei)."""
    a = cuv[i]["s"] - 0.3
    if i > 0:
        a = max(a, (cuv[i - 1]["e"] + cuv[i]["s"]) / 2)
    b = cuv[j]["e"] + 0.3
    if j < len(cuv) - 1:
        b = min(b, (cuv[j]["e"] + cuv[j + 1]["s"]) / 2)
    return round(max(a, 0.0), 3), round(b, 3)


def text(cuvinte: list) -> str:
    return " ".join((w["t"] if isinstance(w, dict) else w).strip() for w in cuvinte).strip()


def _control(mid: str, n: int, cuv: list, ocupat: list, numar: int) -> list:
    """Ferestre de control: 5-7 cuvinte sigure (p >= 0.9), departe de locurile suspecte. Arata
    daca o schimbare repara cuvintele nesigure dar le strica pe cele bune."""
    if numar <= 0:
        return []
    lung = 6
    cand = []
    for k in range(0, len(cuv) - lung + 1):
        bucata = cuv[k:k + lung]
        if any(w.get("p", 1.0) < 0.9 for w in bucata):
            continue
        if any(bucata[q + 1]["s"] - bucata[q]["e"] > PAUZA for q in range(lung - 1)):
            continue
        if any(k - 3 <= j and i <= k + lung + 2 for i, j in ocupat):
            continue
        cand.append((k, k + lung - 1))
    alese = []
    rnd = random.Random(f"{mid}/{n}")
    while cand and len(alese) < numar:
        i, j = rnd.choice(cand)
        alese.append((i, j))
        cand = [c for c in cand if c[1] < i - 8 or c[0] > j + 8]
    return alese


def locuri_clip(mid: str, n: int, rec: dict, cuv: list, yt: list, prag: float = PRAG,
                control: int = 1) -> list:
    """Ferestrele suspecte dintr-un clip (+ `control` ferestre sigure), fara sunet."""
    if not cuv:
        return []
    al = aliniere_youtube(cuv, rec, yt)
    dif = diferente_youtube(cuv, rec, yt, al)
    nesigure = {k for k, w in enumerate(cuv) if w.get("p", 1.0) < prag}
    locuri = [(k, k) for k in nesigure]
    for i1, i2, _ in dif["blocuri"]:
        locuri.append((i1, i2 - 1) if i2 > i1 else (max(i1 - 1, 0), min(i1, len(cuv) - 1)))
    itemi = []
    ferestre = _ferestre(cuv, locuri)
    for i, j in sorted(ferestre + _control(mid, n, cuv, ferestre, control)):
        blocuri = [bl for bl in dif["blocuri"] if i <= bl[0] and bl[1] <= j + 1
                   and (bl[1] > bl[0] or i < bl[0] <= j)]
        alt = None
        if blocuri:
            jetoane, k = [], i
            for i1, i2, ys in sorted(blocuri):
                jetoane += [w["t"] for w in cuv[k:i1]] + ys
                k = i2
            jetoane += [w["t"] for w in cuv[k:j + 1]]
            alt = text(jetoane)
        a, b = _limite(cuv, i, j)
        motive = []
        if any(i <= k <= j for k in nesigure):
            motive.append("incredere")
        if blocuri:
            motive.append("youtube")
        if not motive:
            motive.append("control")
        marcate = {k for k in nesigure if i <= k <= j}
        for i1, i2, _ in blocuri:
            marcate.update(range(i1, i2) if i2 > i1 else ())
        inainte = [w["t"] for w in cuv[max(0, i - 40):i]]
        itemi.append({
            "id": f"{mid}~{n:02}~{int(round(a * 10)):05}",
            "misiune": mid, "clip": n,
            "a": a, "b": b,
            "whisper": text(cuv[i:j + 1]),
            "cuvinte": [{"t": w["t"], "p": round(float(w.get("p", 1.0)), 3),
                         **({"suspect": True} if i + k in marcate else {}),
                         **({"yt_ok": True} if i + k in dif["confirmat"] else {})}
                        for k, w in enumerate(cuv[i:j + 1])],
            "youtube": alt,
            "youtube_verificat": dif["ok"],
            "youtube_text": youtube_fereastra(al, i, j),
            "motive": motive,
            "p_min": round(min(float(w.get("p", 1.0)) for w in cuv[i:j + 1]), 3),
            "context": text(inainte),
            "titlu_sursa": rec.get("titlu_sursa", ""),
        })
    return itemi


def cauta(baza: Path = None, prag: float = PRAG, misiune: str = None, control: int = 1) -> tuple:
    """Toate ferestrele suspecte din toate clipurile. Intoarce (itemi, statistici)."""
    baza = baza or store.MISIUNI
    itemi = []
    st = {"misiuni": 0, "clipuri": 0, "cuvinte": 0, "cu_youtube": 0, "fara_mp4": 0}
    for jurnal in sorted(baza.glob("*/output/clipuri.json")):
        folder = jurnal.parent.parent
        mid = folder.name
        if misiune and mid != misiune:
            continue
        recs = _citeste(jurnal, {}) or {}
        if not recs:
            continue
        st["misiuni"] += 1
        cache_yt = {}
        for cheie in sorted(recs, key=lambda k: int(k) if str(k).isdigit() else 0):
            if not str(cheie).isdigit():
                continue
            n, rec = int(cheie), recs[cheie]
            out = folder / "output"
            mp4 = next((p for p in (out / f"clip_{n:02}.mp4", out / f"clip_{n:02}.curat.mp4")
                        if p.is_file()), None)
            cuv = _citeste(out / f"clip_{n:02}.words.json", None)
            if isinstance(cuv, dict):
                cuv = cuv.get("cuvinte")
            if not cuv:
                continue
            if mp4 is None:
                st["fara_mp4"] += 1
                continue
            vid = rec.get("video_id")
            if vid not in cache_yt:
                cache_yt[vid] = cuvinte_youtube(folder, vid)
            st["clipuri"] += 1
            st["cuvinte"] += len(cuv)
            gasite = locuri_clip(mid, n, rec, cuv, cache_yt[vid], prag, control)
            if cache_yt[vid] and any(x["youtube_verificat"] for x in gasite):
                st["cu_youtube"] += 1
            for x in gasite:
                x["mp4"] = mp4.relative_to(baza).as_posix()
                x["creat_clip"] = rec.get("creat")
            itemi += gasite
    return itemi, st


def extrage_audio(mp4: Path, a: float, b: float, tinta: Path) -> None:
    tinta.parent.mkdir(parents=True, exist_ok=True)
    tmp = tinta.with_name(tinta.stem + ".tmp.wav")
    p = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{a:.3f}",
                        "-i", str(mp4), "-t", f"{b - a:.3f}", "-vn", "-ac", "1", "-ar", "16000",
                        "-c:a", "pcm_s16le", str(tmp)], capture_output=True)
    if p.returncode or not tmp.exists():
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg nu a putut taia sunetul din {mp4.name}: "
                           f"{p.stderr.decode('utf-8', 'replace')[-300:]}")
    tmp.replace(tinta)


def nume_audio(item: dict) -> str:
    return re.sub(r"[^\w.-]", "_", item["id"]) + ".wav"


def actualizeaza_set(prag: float = PRAG, data: Path = None, misiune: str = None,
                     control: int = 1, progres=print) -> dict:
    """Cauta din nou locurile suspecte si pregateste sunetul. Itemii deja verificati raman
    neschimbati (cu sunetul lor), ca setul de test sa nu se miste sub picioare."""
    data = data or store.DATA
    baza = data / "missions"
    folder = folder_set(data)
    (folder / "audio").mkdir(parents=True, exist_ok=True)
    vechi = {x["id"]: x for x in (_citeste(folder / "itemi.json", []) or [])}
    raspunsuri = _citeste(folder / "raspunsuri.json", {}) or {}
    noi, st = cauta(baza, prag, misiune, control)
    pastrati = {k: v for k, v in vechi.items() if k in raspunsuri}
    rezultat, erori = [], 0
    for k, x in enumerate(noi):
        if x["id"] in pastrati:
            continue
        x["audio"] = "audio/" + nume_audio(x)
        x["ctx_a"] = round(max(0.0, x["a"] - CONTEXT_INAINTE), 3)
        x["ctx_b"] = round(x["b"] + CONTEXT_DUPA, 3)
        x["tinta"] = [round(x["a"] - x["ctx_a"], 3), round(x["b"] - x["ctx_a"], 3)]
        cale = folder / x["audio"]
        if not cale.exists() or vechi.get(x["id"], {}).get("ctx_a") != x["ctx_a"] \
                or vechi.get(x["id"], {}).get("ctx_b") != x["ctx_b"]:
            try:
                extrage_audio(baza / x["mp4"], x["ctx_a"], x["ctx_b"], cale)
            except RuntimeError as e:
                erori += 1
                progres(f"   {e}")
                continue
        x["gasit"] = vechi.get(x["id"], {}).get("gasit") or int(time.time())
        rezultat.append(x)
        if (k + 1) % 50 == 0:
            progres(f"   sunet pregătit pentru {k + 1} din {len(noi)} locuri...")
    rezultat += list(pastrati.values())
    if misiune:      # celelalte misiuni raman cum erau
        rezultat += [v for v in vechi.values()
                     if v["misiune"] != misiune and v["id"] not in pastrati]
    rezultat.sort(key=lambda x: (x["misiune"], x["clip"], x["a"]))
    ids = {x["id"] for x in rezultat}
    for f in (folder / "audio").glob("*.wav"):      # sunetul locurilor care nu mai exista
        if not any(nume_audio({"id": i}) == f.name for i in ids):
            f.unlink(missing_ok=True)
    _scrie(folder / "itemi.json", rezultat)
    st.update(locuri=len(rezultat), verificate=sum(1 for x in rezultat if x["id"] in raspunsuri),
              erori_audio=erori)
    return st


def _scrie(cale: Path, date) -> None:
    tmp = cale.with_suffix(".tmp")
    tmp.write_text(json.dumps(date, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(cale)


def salveaza_raspuns(id_item: str, raspuns: dict, data: Path = None) -> dict:
    folder = folder_set(data)
    cale = folder / "raspunsuri.json"
    toate = _citeste(cale, {}) or {}
    if raspuns is None:
        toate.pop(id_item, None)
    else:
        toate[id_item] = {**raspuns, "timp": int(time.time())}
    _scrie(cale, toate)
    return toate


def set_de_test(data: Path = None) -> list:
    """Itemii verificati (fara cei marcati „nu se înțelege”), cu textul corect in `referinta`."""
    folder = folder_set(data)
    raspunsuri = _citeste(folder / "raspunsuri.json", {}) or {}
    rezultat = []
    for x in _citeste(folder / "itemi.json", []) or []:
        r = raspunsuri.get(x["id"])
        if r and r.get("ales") != "neclar" and (r.get("text") or "").strip():
            rezultat.append({**x, "referinta": r["text"].strip(), "ales": r.get("ales")})
    return rezultat
