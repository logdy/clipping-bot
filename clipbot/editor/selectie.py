"""Alege cele mai bune momente: fraze intregi, in durata ceruta, o singura idee,
fara subiectele excluse. Merge in orice limba; listele de cuvinte (lexicon.py) ajuta in
romana si engleza, iar pentru restul conteaza Most replayed, volumul si ritmul."""
import re

from .lexicon import (TOATE_FILTRELE, curat as _curat, exclus, fara_diacritice,  # noqa: F401
                      potrivire as _potrivire, pentru, radacini as _radacini, tema as _tema)

FINAL_FRAZA = re.compile(r"[.!?…]$")

# cum se comporta o tema: streamerii pun intrebari si striga des, podcasturile nu
PROFIL = {
    "gaming": {"penal_intrebare": 3, "cuv_pe_s": 0.7, "exclamatie": 2.0},
    "implicit": {"penal_intrebare": 8, "cuv_pe_s": 1.2, "exclamatie": 0.5},
}


def profil(cfg: dict) -> dict:
    return PROFIL.get(cfg.get("tema"), PROFIL["implicit"])


def _lex(cfg: dict):
    limba = cfg.get("limba") or "ro"
    return limba, pentru(limba), _tema(limba, cfg.get("tema"))


def fraze(cuvinte: list) -> list:
    """Imparte cuvintele in fraze: [(i_start, i_end_inclusiv)]."""
    rezultat, inceput = [], 0
    for i, w in enumerate(cuvinte):
        urm = cuvinte[i + 1] if i + 1 < len(cuvinte) else None
        pauza = urm["s"] - w["e"] if urm else 9
        majuscula = (bool(urm) and urm["t"][:1].isupper() and not re.search(r"[,;:]$", w["t"])
                     and not re.match(r"I(\W|$)", urm["t"]))      # "I" din engleza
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


def evalueaza(cuvinte: list, fr: list, a: int, b: int, cfg: dict):
    """Scor pentru fereastra de fraze fr[a..b]; None daca e exclusa."""
    limba, lex, tema = _lex(cfg)
    pr = profil(cfg)
    i, j = fr[a][0], fr[b][1]
    bucata = cuvinte[i:j + 1]
    tokens = [_curat(w["t"]) for w in bucata]
    if exclus(tokens, limba, cfg.get("exclude", TOATE_FILTRELE)):
        return None
    n = len(bucata)
    durata = durata_efectiva(cuvinte, i, j, cfg)
    texte_fraze = [" ".join(w["t"] for w in cuvinte[x:y + 1]) for x, y in fr[a:b + 1]]
    # "știi?" sau "right?" sunt retorice; intrebarile adevarate au cel putin 4 cuvinte
    intrebari = sum(t.rstrip().endswith("?") and len(t.split()) >= 4 for t in texte_fraze)
    prima = [_curat(w["t"]) for w in cuvinte[fr[a][0]:fr[a][1] + 1]]

    scor = 0.0
    scor += 30 * sum(_potrivire(t, tema) for t in tokens) / max(n, 1)
    scor += 6 * min(sum(_potrivire(t, lex["puternic"]) for t in prima), 2)
    scor -= 8 if prima and _potrivire(prima[0], lex["conectori"]) else 0
    if texte_fraze[-1].rstrip().endswith("?") and len(texte_fraze[-1].split()) >= 3:
        return None                         # nu terminam cu o intrebare
    incepe_cu_intrebare = texte_fraze[0].rstrip().endswith("?") and len(prima) >= 4
    scor += 7 if incepe_cu_intrebare else 0  # intrebarea gazdei = carlig bun
    scor -= pr["penal_intrebare"] * (intrebari - incepe_cu_intrebare)
    scor -= 4 if not re.search(r"[.!]$", texte_fraze[-1].strip()) else 0
    scor += pr["exclamatie"] * min(sum(w["t"].endswith("!") for w in bucata), 3)
    # schimbari de vorbitor (marcate de YouTube): intrebare + raspuns = 1, restul se penalizeaza
    schimbari = sum(1 for w in bucata[1:] if w.get("v"))
    scor -= 4 * max(schimbari - 1, 0)
    scor -= 25 * sum(_potrivire(t, lex["umplutura"]) for t in tokens) / max(n, 1)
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


def _energie(energie: list, a: float, b: float):
    """Cat de "aprinsa" e zona (strigate, ras, reactii), 0-1: mai ales varfurile (cele mai
    zgomotoase 30% din secunde), dar si media. energie[k] = volumul secundei k, 0-1."""
    if not energie:
        return None
    bucata = sorted(energie[int(a):int(b)], reverse=True)
    if not bucata:
        return None
    varf = bucata[:max(1, len(bucata) * 3 // 10)]
    return 0.6 * sum(varf) / len(varf) + 0.4 * sum(bucata) / len(bucata)


def alege_sectiuni(scan: dict, n: int, ocupate=(), lungime: float = 60, margine: float = 10,
                   sari_inceput: float = None, sari_final: float = None,
                   cfg: dict = None) -> list:
    """Trece rapid prin tot materialul (subtitrari, Most replayed, volum) si alege
    secțiunile cu cel mai mare potential. Intoarce [{start, end, scor, caldura, energie}]
    (start/end includ marginea pentru taierea fina)."""
    cfg = cfg or {}
    limba, lex, tema = _lex({**cfg, "limba": cfg.get("limba") or scan.get("limba") or "ro"})
    pr = profil(cfg)
    exclude = cfg.get("exclude", TOATE_FILTRELE)
    cuv, heat, durata = scan.get("cuvinte") or [], scan.get("heatmap") or [], scan["durata"]
    energie = scan.get("energie") or []
    sari_inceput = min(90, durata * 0.06) if sari_inceput is None else sari_inceput
    sari_final = min(45, durata * 0.04) if sari_final is None else sari_final
    lungime = min(lungime, max(durata - sari_inceput - sari_final, 10))
    candidati, t = [], sari_inceput
    while t + lungime <= durata - sari_final + 1e-6:
        a, b = t, t + lungime
        bucata = [w for w in cuv if a <= w["s"] < b]
        tokens = [_curat(w["t"]) for w in bucata]
        caldura = _caldura(heat, a, b)
        aprins = _energie(energie, a, b)
        are_semnal = caldura is not None or aprins is not None
        vorbit = len(bucata) >= lungime * pr["cuv_pe_s"]
        if not exclus(tokens, limba, exclude) and (vorbit or (not cuv and are_semnal)):
            n_cuv = max(len(bucata), 1)
            scor = 40 * sum(_potrivire(x, tema) for x in tokens if x) / n_cuv
            scor += 1.5 * min(sum(_potrivire(x, lex["puternic"]) for x in tokens if x), 4)
            scor -= 30 * sum(_potrivire(x, lex["umplutura"]) for x in tokens if x) / n_cuv
            if cuv:
                scor += 2 * max(min(len(bucata) / lungime - 2.0, 1.0), -1.0)
            if caldura is not None:
                scor += 25 * caldura      # ce reiau oamenii cel mai des
            if aprins is not None:
                scor += (20 if caldura is None else 10) * aprins
            candidati.append({"start": a, "end": b, "scor": round(scor, 2),
                              "caldura": None if caldura is None else round(caldura, 2),
                              "energie": None if aprins is None else round(aprins, 2),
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
