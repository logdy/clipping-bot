"""Alege cele mai bune momente: fraze intregi, 20-60 s dupa taierea pauzelor,
o singura idee, fara subiecte interzise de campanie."""
import re
import unicodedata

FINAL_FRAZA = re.compile(r"[.!?…]$")


def fara_diacritice(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower())
                   if unicodedata.category(c) != "Mn")


def _radacini(text: str) -> list:
    return [fara_diacritice(x) for x in text.split()]


TEMA = _radacini("""imobiliar apartament casa case chirie chiri investit investe investi bani
    euro afacer business antreprenor firm compani angaj salari vis munc mentalit risc
    esec reusit succes libertat credit banc proprietat teren dezvolt client vanz
    vand cumpar profit castig pierd capital clad bloc constru""")
PUTERNIC = _radacini("""niciodata mereu cel cea secret greseal trebuie problem adevar nimeni
    toti singur diferent motiv important regul sfat lectie""")
CONECTORI = _radacini("si deci da pai adica ca iar dar ok bine exact mhm aha")
UMPLUTURA = _radacini("aa aaa aaaa ee eee mm mmm deci adica practic gen")
INTERZIS = {
    "politic": _radacini("politic partid alegeri guvern presedint parlament psd pnl usr aur "
                         "ministr primar senator deputat vot votez"),
    "religie": _radacini("dumnezeu biseric credinta preot rugaciun religi sfant isus"),
    "noroc": _radacini("pariu pariuri cazino casino pacanel loto ruleta betting"),
    "reclama": _radacini("sponsor reducere promo cupon abonati abonea link"),
    "vulgar": _radacini("pula pizd futu fut muie cacat rahat curv dracu"),
}


def _potrivire(cuvant: str, radacini: list) -> bool:
    return any(cuvant.startswith(r) for r in radacini)


def fraze(cuvinte: list) -> list:
    """Imparte cuvintele in fraze: [(i_start, i_end_inclusiv)]."""
    rezultat, inceput = [], 0
    for i, w in enumerate(cuvinte):
        urm = cuvinte[i + 1] if i + 1 < len(cuvinte) else None
        pauza = urm["s"] - w["e"] if urm else 9
        majuscula = bool(urm) and urm["t"][:1].isupper() and not re.search(r"[,;:]$", w["t"])
        vorbitor_nou = bool(urm) and urm.get("v")
        if FINAL_FRAZA.search(w["t"]) or pauza > 1.5 or vorbitor_nou or (majuscula and pauza > 0.3):
            rezultat.append((inceput, i))
            inceput = i + 1
    if inceput < len(cuvinte):
        rezultat.append((inceput, len(cuvinte) - 1))
    return rezultat


def durata_efectiva(cuvinte: list, i: int, j: int, cfg: dict) -> float:
    total = cuvinte[j]["e"] - cuvinte[i]["s"]
    for k in range(i, j):
        pauza = cuvinte[k + 1]["s"] - cuvinte[k]["e"]
        if pauza > cfg["pauza_max"]:
            total -= pauza - cfg["pastreaza_pauza"]
    return total


def _curat(t: str) -> str:
    return fara_diacritice(re.sub(r"[^\w\s-]", "", t))


def evalueaza(cuvinte: list, fr: list, a: int, b: int, cfg: dict):
    """Scor pentru fereastra de fraze fr[a..b]; None daca e exclusa."""
    i, j = fr[a][0], fr[b][1]
    bucata = cuvinte[i:j + 1]
    tokens = [_curat(w["t"]) for w in bucata]
    for motiv, lista in INTERZIS.items():
        if any(_potrivire(t, lista) for t in tokens if t):
            return None
    n = len(bucata)
    durata = durata_efectiva(cuvinte, i, j, cfg)
    texte_fraze = [" ".join(w["t"] for w in cuvinte[x:y + 1]) for x, y in fr[a:b + 1]]
    # "știi?" sau "nu?" sunt retorice; intrebarile gazdei au cel putin 4 cuvinte
    intrebari = sum(t.rstrip().endswith("?") and len(t.split()) >= 4 for t in texte_fraze)
    prima = [_curat(w["t"]) for w in cuvinte[fr[a][0]:fr[a][1] + 1]]

    scor = 0.0
    scor += 30 * sum(_potrivire(t, TEMA) for t in tokens) / max(n, 1)
    scor += 6 * min(sum(_potrivire(t, PUTERNIC) for t in prima), 2)
    scor -= 8 if prima and prima[0] in CONECTORI else 0
    if texte_fraze[-1].rstrip().endswith("?") and len(texte_fraze[-1].split()) >= 3:
        return None                         # nu terminam cu o intrebare
    incepe_cu_intrebare = texte_fraze[0].rstrip().endswith("?") and len(prima) >= 4
    scor += 7 if incepe_cu_intrebare else 0  # intrebarea gazdei = carlig bun
    scor -= 8 * (intrebari - incepe_cu_intrebare)
    scor -= 4 if not re.search(r"[.!]$", texte_fraze[-1].strip()) else 0
    # schimbari de vorbitor (marcate de YouTube): intrebare + raspuns = 1, restul se penalizeaza
    schimbari = sum(1 for w in bucata[1:] if w.get("v"))
    scor -= 4 * max(schimbari - 1, 0)
    scor -= 25 * sum(t in UMPLUTURA for t in tokens) / max(n, 1)
    scor -= 40 * sum(w.get("p", 1) < 0.45 for w in bucata) / max(n, 1)
    scor += 3 if 5 <= len(prima) <= 22 else -3
    scor -= abs(durata - cfg["durata_tinta"]) / 6
    scor += 2 * min(n / max(durata, 1) - 2.0, 1.0)   # vorbire alerta
    return {"i": i, "j": j, "start": cuvinte[i]["s"], "end": cuvinte[j]["e"],
            "durata": round(durata, 1), "scor": round(scor, 2), "intrebari": intrebari,
            "text": " ".join(w["t"] for w in bucata)}


def alege(cuvinte: list, cfg: dict, n: int, ocupate=(), sari_inceput=90, sari_final=60,
          fara_margini: bool = False) -> list:
    """fara_margini: pentru o secțiune taiata din podcast, prima si ultima fraza pot fi
    incomplete, deci nu se folosesc."""
    if not cuvinte:
        return []
    fr = fraze(cuvinte)
    sfarsit = cuvinte[-1]["e"]
    candidati = []
    for a in range(1 if fara_margini else 0, len(fr)):
        if cuvinte[fr[a][0]]["s"] < sari_inceput:
            continue
        for b in range(a, len(fr) - (1 if fara_margini else 0)):
            if cuvinte[fr[b][1]]["e"] > sfarsit - sari_final:
                break
            d = durata_efectiva(cuvinte, fr[a][0], fr[b][1], cfg)
            if d > cfg["durata_max"]:
                break
            if d >= cfg["durata_min"]:
                c = evalueaza(cuvinte, fr, a, b, cfg)
                if c:
                    candidati.append(c)
    candidati.sort(key=lambda c: -c["scor"])
    alese = []
    for c in candidati:
        if all(c["end"] + 20 < o[0] or c["start"] > o[1] + 20 for o in list(ocupate) +
               [(x["start"], x["end"]) for x in alese]):
            alese.append(c)
            if len(alese) == n:
                break
    return sorted(alese, key=lambda c: c["start"])


def intervale(cuvinte: list, i: int, j: int, cfg: dict, fps: float) -> list:
    """Intervalele pastrate (in secunde, aliniate la cadre), fara pauzele lungi."""
    def cadru(t):
        return round(t * fps) / fps

    bucati, inceput = [], cuvinte[i]["s"] - 0.08
    for k in range(i, j):
        pauza = cuvinte[k + 1]["s"] - cuvinte[k]["e"]
        if pauza > cfg["pauza_max"]:
            jum = cfg["pastreaza_pauza"] / 2
            bucati.append((inceput, cuvinte[k]["e"] + jum))
            inceput = cuvinte[k + 1]["s"] - jum
    bucati.append((inceput, cuvinte[j]["e"] + 0.3))
    rezultat = []
    for a, b in bucati:
        a, b = cadru(max(a, 0)), cadru(b)
        if rezultat and a <= rezultat[-1][1]:
            rezultat[-1] = (rezultat[-1][0], max(b, rezultat[-1][1]))
        elif b - a >= 2 / fps:
            rezultat.append((a, b))
    return rezultat


def remapeaza(cuvinte: list, i: int, j: int, bucati: list) -> list:
    """Timpii cuvintelor pe linia de timp a clipului final."""
    rezultat, offset = [], []
    acc = 0.0
    for a, b, *_ in bucati:
        offset.append((a, b, acc))
        acc += b - a
    for w in cuvinte[i:j + 1]:
        for a, b, o in offset:
            if a - 0.01 <= w["s"] <= b:
                s = w["s"] - a + o
                e = min(w["e"], b) - a + o
                rezultat.append({"s": round(s, 3), "e": round(max(e, s + 0.05), 3), "t": w["t"]})
                break
    return rezultat


def _caldura(heatmap: list, a: float, b: float):
    """Media graficului "Most replayed" pe [a, b], normalizata 0-1; None daca lipseste."""
    if not heatmap:
        return None
    valori = [h["value"] for h in heatmap]
    lo, hi = min(valori), max(valori)
    if hi - lo < 1e-6:
        return None
    total = acoperit = 0.0
    for h in heatmap:
        x = max(0.0, min(b, h["end_time"]) - max(a, h["start_time"]))
        total += x * (h["value"] - lo) / (hi - lo)
        acoperit += x
    return total / acoperit if acoperit else None


def alege_sectiuni(scan: dict, n: int, ocupate=(), lungime: float = 60, margine: float = 10,
                   sari_inceput: float = 90, sari_final: float = 45) -> list:
    """Trece rapid prin tot podcastul (subtitrari YouTube + Most replayed) si alege
    secțiunile cu cel mai mare potential. Intoarce [{start, end, scor, motiv}]
    (start/end includ marginea pentru taierea fina)."""
    cuv, heat, durata = scan.get("cuvinte") or [], scan.get("heatmap") or [], scan["durata"]
    candidati, t = [], sari_inceput
    while t + lungime <= durata - sari_final:
        a, b = t, t + lungime
        bucata = [w for w in cuv if a <= w["s"] < b]
        tokens = [_curat(w["t"]) for w in bucata]
        exclus = any(_potrivire(x, lista) for lista in INTERZIS.values() for x in tokens if x)
        caldura = _caldura(heat, a, b)
        if not exclus and (len(bucata) >= lungime * 1.2 or (not cuv and caldura is not None)):
            n_cuv = max(len(bucata), 1)
            scor = 40 * sum(_potrivire(x, TEMA) for x in tokens if x) / n_cuv
            scor += 1.5 * min(sum(_potrivire(x, PUTERNIC) for x in tokens if x), 4)
            scor -= 30 * sum(x in UMPLUTURA for x in tokens) / n_cuv
            scor += 2 * max(min(len(bucata) / lungime - 2.0, 1.0), -1.0)
            if caldura is not None:
                scor += 25 * caldura      # ce reiau oamenii cel mai des
            candidati.append({"start": a, "end": b, "scor": round(scor, 2),
                              "caldura": None if caldura is None else round(caldura, 2),
                              "text": " ".join(w["t"] for w in bucata)})
        t += 5
    candidati.sort(key=lambda c: -c["scor"])
    alese = []
    for c in candidati:
        libere = all(c["end"] + 15 < o[0] or c["start"] > o[1] + 15
                     for o in list(ocupate) + [(x["start"], x["end"]) for x in alese])
        if libere:
            alese.append(c)
            if len(alese) == n:
                break
    return [{**c, "start": max(c["start"] - margine, 0), "end": min(c["end"] + margine, durata)}
            for c in sorted(alese, key=lambda c: c["start"])]
