"""Corecteaza textul Whisper cu subtitrarea YouTube a aceluiasi fragment.
Timpii raman cei de la Whisper. De la YouTube se iau punctuatia (deci frazele si
intrebarile) si cuvintele acolo unde Whisper nu e sigur."""
import difflib
import re
import statistics

from .lexicon import fara_diacritice

PUNCT = re.compile(r"[.,!?…;:]+$")
SIGUR = 0.9


def _norm(t: str) -> str:
    return re.sub(r"[^\w]", "", fara_diacritice(t))


def _cu_punctuatie(baza: str, model: str, model_caz: str = None) -> str:
    """Cuvantul `baza` cu punctuatia din `model` si majuscula initiala din `model_caz`
    (implicit tot `model`), ambele de la YouTube."""
    semn = PUNCT.search(model)
    baza = PUNCT.sub("", baza)
    caz = model_caz or model
    if baza[:1].isalpha() and caz[:1].isalpha():
        baza = (baza[:1].upper() if caz[:1].isupper() else baza[:1].lower()) + baza[1:]
    return baza + (semn.group(0) if semn else "")


def _bloc(ws: list, ys: list, a: list, b: list) -> list:
    """Potriveste cuvant cu cuvant un bloc diferit: aceleasi litere impartite altfel
    ("pregătește-te" / "pregătește te") pastreaza forma Whisper; perechile 1:1 iau
    cuvantul YouTube doar unde Whisper e nesigur."""
    rezultat, i, j = [], 0, 0
    while i < len(ws) and j < len(ys):
        gasit = False
        for k in (2, 3):                 # un cuvant Whisper = k cuvinte YouTube
            if j + k <= len(ys) and a[i] == "".join(b[j:j + k]):
                rezultat.append({**ws[i], "t": _cu_punctuatie(ws[i]["t"], ys[j + k - 1]["t"],
                                                               ys[j]["t"])})
                i, j, gasit = i + 1, j + k, True
                break
            if i + k <= len(ws) and b[j] == "".join(a[i:i + k]):
                prim = {**ws[i], "t": _cu_punctuatie(ws[i]["t"], "", ys[j]["t"])}
                rest = ws[i + 1:i + k - 1] + [
                    {**ws[i + k - 1], "t": _cu_punctuatie(ws[i + k - 1]["t"], ys[j]["t"], "x")}]
                rezultat += [prim] + rest
                i, j, gasit = i + k, j + 1, True
                break
        if not gasit:
            w, y = ws[i], ys[j]
            # cuvantul YouTube doar unde Whisper e nesigur si doar daca nu e de fapt
            # urmatorul cuvant Whisper (YouTube a sarit unul, de ex. o injuratura "[ __ ]")
            urmator = a[i + 1] if i + 1 < len(a) else None
            baza = y["t"] if w.get("p", 1) < SIGUR and urmator != b[j] else w["t"]
            rezultat.append({**w, "t": _cu_punctuatie(baza, y["t"])})
            i, j = i + 1, j + 1
    rezultat += ws[i:]                   # cuvintele ramase doar la Whisper raman
    return rezultat


COMBINA_MAX = 3            # cel mult atatea cuvinte luate de la YouTube dintr-o data
_CEDILA = str.maketrans({"ş": "ș", "ţ": "ț", "Ş": "Ș", "Ţ": "Ț"})


def bloc_combinat(ws: list, ys: list, prag: float):
    """Combinatia Whisper + YouTube pe un bloc diferit (duel ascultat, 6 dec 2026: textul combinat
    16, Whisper 6, la fel 27): cuvintele YouTube inlocuiesc blocul DOAR daca Whisper nu era sigur
    (p < prag), blocul e mic si YouTube scrie alt cuvant (nu aceleasi litere fara diacritice).
    Cuvintele corectate de mana in editor (`manual`) nu se ating niciodata.
    Diacriticele/punctuatia/majuscula raman ale lui Whisper. None = blocul ramane Whisper."""
    if not ws or not ys or len(ws) > COMBINA_MAX or len(ys) > COMBINA_MAX:
        return None
    if any(w.get("manual") for w in ws) or min(w.get("p", 1.0) for w in ws) >= prag:
        return None
    if "".join(_norm(w["t"]) for w in ws) == "".join(_norm(y["t"]) for y in ys):
        return None
    texte = [PUNCT.sub("", y["t"].translate(_CEDILA)) for y in ys]
    if not all(_norm(t) for t in texte):
        return None
    if len(texte) == len(ws):
        # cuvant cu cuvant: doar cele nesigure se schimba; un vecin pe care Whisper l-a auzit
        # sigur ramane al lui (inainte un singur cuvant nesigur schimba tot blocul, ex. „Maria”
        # p 0.98 devenea „Mario”; recenzie 6 dec 2026)
        noi = []
        for w, t in zip(ws, texte):
            if w.get("p", 1.0) >= prag or _norm(t) == _norm(w["t"]):
                noi.append(dict(w))
                continue
            semn = PUNCT.search(w["t"])
            if w["t"][:1].isupper() and t[:1].islower():
                t = t[:1].upper() + t[1:]
            noi.append({**w, "t": t + (semn.group(0) if semn else ""), "src": "yt"})
        return noi if any(n.get("src") == "yt" for n in noi) else None
    if max(w.get("p", 1.0) for w in ws) >= SIGUR:
        return None                         # alt numar de cuvinte si un cuvant sigur in bloc
    s0, e0 = ws[0]["s"], ws[-1]["e"]        # alt numar de cuvinte: timpii se impart egal
    pas = (e0 - s0) / len(texte)
    p_min = min(w.get("p", 1.0) for w in ws)
    noi = [{"s": round(s0 + k * pas, 3), "e": round(s0 + (k + 1) * pas, 3), "t": t, "p": p_min}
           for k, t in enumerate(texte)]
    semn = PUNCT.search(ws[-1]["t"])
    noi[-1]["t"] += semn.group(0) if semn else ""
    if ws[0]["t"][:1].isupper() and noi[0]["t"][:1].islower():
        noi[0]["t"] = noi[0]["t"][:1].upper() + noi[0]["t"][1:]
    return [{**w, "src": "yt"} for w in noi]


def are_punctuatie(cuvinte: list) -> bool:
    """Subtitrarile automate in engleza vin adesea fara punctuatie si cu litere mici;
    atunci textul Whisper (care are punctuatie) e mai bun."""
    return bool(cuvinte) and sum(bool(PUNCT.search(w["t"])) for w in cuvinte) >= 0.03 * len(cuvinte)


def aliniaza(whisper: list, youtube: list, offset: float, marja: float = 10.0,
             limba: str = "ro", cuvinte_youtube: bool = True, combina_prag: float = None):
    """whisper: timpi relativi la fisierul sectiunii; youtube: timpi absoluti in material;
    offset: unde incepe (aproximativ) sectiunea in material.
    combina_prag: cu cuvinte_youtube=False, cuvintele Whisper sub prag se iau totusi de la
    YouTube cand acolo scrie alt cuvant (vezi `bloc_combinat`).
    Intoarce (cuvinte corectate, decalajul real al sectiunii) sau (whisper, None)."""
    if not whisper or not youtube:
        return whisper, None
    sfarsit = offset + whisper[-1]["e"]
    yt, schimbare = [], False
    for w in youtube:
        if not offset - marja <= w["s"] <= sfarsit + marja:
            continue
        if w["t"].startswith(">>"):          # YouTube marcheaza schimbarea vorbitorului
            schimbare = True
        elif _norm(w["t"]):
            yt.append({**w, "v": True} if schimbare else w)
            schimbare = False
    A, B = [_norm(w["t"]) for w in whisper], [_norm(w["t"]) for w in yt]
    sm = difflib.SequenceMatcher(None, A, B, autojunk=False)
    dif = [yt[j + k]["s"] - whisper[i + k]["s"]
           for i, j, n in sm.get_matching_blocks() for k in range(n)]
    if len(dif) < max(8, 0.35 * len(whisper)):
        return whisper, None
    delta = statistics.median(dif)
    if not cuvinte_youtube or not are_punctuatie(yt):
        # pastram textul Whisper; de la YouTube luam schimbarile de vorbitor si, cu combina_prag,
        # cuvintele unde Whisper nu era sigur
        rezultat = []
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            nou = None
            if combina_prag is not None and tag == "replace" and 0 < i1 and i2 < len(whisper) \
                    and abs(yt[j1]["s"] - (whisper[i1]["s"] + delta)) < 1.5:
                # nu la marginile sectiunii (YouTube continua fraza vecina) si doar daca
                # timpii se potrivesc (acelasi loc din material)
                nou = bloc_combinat(whisper[i1:i2], yt[j1:j2], combina_prag)
            if nou:
                rezultat += nou
                continue
            for k, w in enumerate(whisper[i1:i2]):
                y = yt[j1 + k] if tag == "equal" and j1 + k < j2 else None
                rezultat.append({**w, "v": True} if y is not None and y.get("v") else w)
        return rezultat, round(delta, 3)
    rezultat = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        ws, ys = whisper[i1:i2], yt[j1:j2]
        if tag == "equal":
            rezultat += [{**w, "t": _cu_punctuatie(w["t"], y["t"]), **({"v": True} if y.get("v")
                                                                       else {})}
                         for w, y in zip(ws, ys)]
        elif tag == "replace":
            rezultat += _bloc(ws, ys, A[i1:i2], B[j1:j2])
        elif tag == "delete":
            rezultat += ws
        # "insert" (cuvinte doar la YouTube) se ignora: timpii lor nu sunt siguri
    if (limba or "ro").startswith("ro"):
        rezultat = repara_clitice(rezultat)
    return rezultat, round(delta, 3)


SINGURE_DUPA = {"i"}                      # "nu i" -> "nu-i"
SINGURE_INAINTE = {"s", "l", "m", "n"}    # "s ar" -> "s-ar", "l am" -> "l-am"


def repara_clitice(lista: list) -> list:
    rezultat = []
    for w in lista:
        baza = PUNCT.sub("", w["t"]).lower()
        if baza in SINGURE_DUPA and rezultat and not PUNCT.search(rezultat[-1]["t"]):
            rezultat[-1] = {**rezultat[-1], "t": rezultat[-1]["t"] + "-" + w["t"], "e": w["e"]}
        elif rezultat and PUNCT.sub("", rezultat[-1]["t"]).lower() in SINGURE_INAINTE \
                and not PUNCT.search(rezultat[-1]["t"]):
            rezultat[-1] = {**w, "s": rezultat[-1]["s"], "t": rezultat[-1]["t"] + "-" + w["t"]}
        else:
            rezultat.append(w)
    return rezultat
