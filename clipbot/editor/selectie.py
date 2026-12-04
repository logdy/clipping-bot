"""Alege cele mai bune momente: fraze intregi, in durata ceruta, o singura idee,
fara subiectele excluse. Integreaza motorul multimodal WOW (prosodie audio + dinamica vizuala +
structura narativa + AI local Ollama Qwen 2.5 cand e activ), fara sa mai depinda doar de
Most replayed."""
import re

from . import analiza_wow
from .lexicon import (TOATE_FILTRELE, curat as _curat, exclus, fara_diacritice,  # noqa: F401
                      potrivire as _potrivire, pentru, radacini as _radacini, tema as _tema)

FINAL_FRAZA = re.compile(r"[.!?…]$")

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
                     and not re.match(r"I(\W|$)", urm["t"]))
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


def _gap(cuvinte: list, fr: list, x: int, y: int) -> float:
    """Pauza (s) intre sfarsitul frazei x si inceputul frazei y."""
    return cuvinte[fr[y][0]]["s"] - cuvinte[fr[x][1]]["e"]


def calitate_margini(cuvinte: list, fr: list, a: int, b: int, lex: dict,
                     serie_audio: list = None) -> tuple:
    """Cat de 'curat' incepe si se termina fereastra de fraze fr[a..b]: (puncte, motive).
    Penalizeaza taierea in mijlocul unui gand (urmatoarea fraza continua ideea), pornirea
    din mijlocul unui gand si finalul pus exact pe varful emotional (fara rezolvare/reactie).
    Recompenseaza inchiderea naturala (punct + pauza) si arcul tensiune -> rezolvare."""
    puncte, motive = 0.0, []
    ultim = " ".join(w["t"] for w in cuvinte[fr[b][0]:fr[b][1] + 1]).rstrip()
    inchis = bool(FINAL_FRAZA.search(ultim))

    if b + 1 < len(fr):
        gap = _gap(cuvinte, fr, b, b + 1)
        urm = _curat(cuvinte[fr[b + 1][0]]["t"])
        continua = _potrivire(urm, lex["conectori"]) and gap < 1.2
        urm_minuscula = cuvinte[fr[b + 1][0]]["t"][:1].islower()
        if not inchis and (gap < 0.9 or (urm_minuscula and gap < 2.5)):
            puncte -= 14                      # gandul continua: taiere in mijloc de idee
        elif continua:
            puncte -= 7                       # "... Dar / Si / But" dupa final = ideea nu s-a incheiat
        elif inchis and gap >= 0.7:
            puncte += 4
            motive.append("final natural, idee încheiată")
        elif inchis:
            puncte += 1.5

    if a > 0:
        gap = _gap(cuvinte, fr, a - 1, a)
        precedent = " ".join(w["t"] for w in cuvinte[fr[a - 1][0]:fr[a - 1][1] + 1]).rstrip()
        prima_minuscula = cuvinte[fr[a][0]]["t"][:1].islower()
        if not FINAL_FRAZA.search(precedent) and (gap < 0.9 or (prima_minuscula and gap < 2.5)):
            puncte -= 10                      # incepe din mijlocul unui gand

    if serie_audio:
        t0, t1 = cuvinte[fr[a][0]]["s"], cuvinte[fr[b][1]]["e"]
        ia, ib = max(int(t0), 0), min(int(t1) + 1, len(serie_audio))
        seg = serie_audio[ia:ib]
        if len(seg) >= 6:
            varf = max(range(len(seg)), key=lambda k: seg[k])
            pozitie = varf / (len(seg) - 1)
            ultimele = len(seg) - 1 - varf
            if ultimele <= 1 and seg[varf] > 0.55 and b + 1 < len(fr):
                puncte -= 10                  # clipul se opreste exact pe climax
            elif 0.3 <= pozitie <= 0.88 and seg[varf] > 0.5:
                prim = seg[:max(len(seg) // 3, 1)]
                ridicat = sum(prim) / len(prim) < 0.8 * seg[varf]
                puncte += 6 if ridicat else 3
                motive.append("tensiune care crește spre un punct culminant, cu rezolvare")
    return puncte, motive


def profunzime(tokens: list, lex: dict) -> float:
    """0..1: cat de mult 'sta' fereastra pe un subiect (cuvinte de continut repetate) in loc
    sa sara de la una la alta. Ideile dezvoltate sunt mai interesante decat replicile izolate."""
    continut = [t for t in tokens if len(t) >= 5 and not _potrivire(t, lex["umplutura"])
                and not _potrivire(t, lex["conectori"])]
    if len(continut) < 8:
        return 0.0
    freq = {}
    for t in continut:
        cheie = t[:6]
        freq[cheie] = freq.get(cheie, 0) + 1
    repetate = sum(c for c in freq.values() if c >= 2)
    diversitate = len(freq) / len(continut)
    return min(1.0, repetate / (0.45 * len(continut))) * (0.6 + 0.4 * min(diversitate * 1.6, 1.0))


def evalueaza(cuvinte: list, fr: list, a: int, b: int, cfg: dict,
              serie_audio: list = None, serie_vizual: list = None,
              caldura: float = None):
    """Scor multimodal pentru fereastra de fraze fr[a..b]; None daca e exclusa."""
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
    intrebari = sum(t.rstrip().endswith("?") and len(t.split()) >= 4 for t in texte_fraze)
    prima = [_curat(w["t"]) for w in cuvinte[fr[a][0]:fr[a][1] + 1]]

    if texte_fraze[-1].rstrip().endswith("?") and len(texte_fraze[-1].split()) >= 3:
        return None

    scor_baza = 0.0
    scor_baza += 25 * sum(_potrivire(t, tema) for t in tokens) / max(n, 1)
    scor_baza += 5 * min(sum(_potrivire(t, lex["puternic"]) for t in prima), 2)
    scor_baza -= 8 if prima and _potrivire(prima[0], lex["conectori"]) else 0
    incepe_cu_intrebare = texte_fraze[0].rstrip().endswith("?") and len(prima) >= 4
    scor_baza += 7 if incepe_cu_intrebare else 0
    scor_baza -= pr["penal_intrebare"] * (intrebari - incepe_cu_intrebare)
    scor_baza -= 4 if not re.search(r"[.!]$", texte_fraze[-1].strip()) else 0
    scor_baza += pr["exclamatie"] * min(sum(w["t"].endswith("!") for w in bucata), 3)
    schimbari = sum(1 for w in bucata[1:] if w.get("v"))
    scor_baza -= 4 * max(schimbari - 1, 0)
    scor_baza -= 25 * sum(_potrivire(t, lex["umplutura"]) for t in tokens) / max(n, 1)
    scor_baza -= 40 * sum(w.get("p", 1) < 0.45 for w in bucata) / max(n, 1)
    scor_baza += 3 if 5 <= len(prima) <= 22 else -3
    # Preferinta de durata: in jurul tintei nu penalizam deloc (o zona larga cand intervalul e
    # cerut de utilizator), ca lungimea sa fie data de idee, nu trasa spre o valoare fixa.
    toleranta = (cfg["durata_max"] - cfg["durata_min"]) * (0.35 if cfg.get("interval_utilizator") else 0.1)
    scor_baza -= max(abs(durata - cfg["durata_tinta"]) - toleranta, 0) / 6
    scor_baza += 2 * min(n / max(durata, 1) - 2.0, 1.0)

    cand = {
        "i": i, "j": j,
        "start": cuvinte[i]["s"], "end": cuvinte[j]["e"],
        "durata": round(durata, 1),
        "intrebari": intrebari,
        "text": " ".join(w["t"] for w in bucata),
    }
    analiza_wow.imbogateste_candidat(
        cand, bucata, limba=limba,
        serie_audio=serie_audio, serie_vizual=serie_vizual, caldura=caldura
    )
    # Combina scorul structural de fraza cu scorul WOW multimodal
    cand["scor"] = round(0.45 * scor_baza + 0.55 * cand["scor"], 2)
    cand["scor_wow"] = int(round(min(max(cand["scor_wow"] + scor_baza * 0.6, 10), 99)))

    # Context si profunzime: clipul trebuie sa inceapa si sa se termine pe o idee completa
    q, motive_q = calitate_margini(cuvinte, fr, a, b, lex, serie_audio)
    adanc = profunzime(tokens, lex)
    if adanc >= 0.55:
        q += 5 * adanc
        motive_q.append("subiect dezvoltat în profunzime")
    cand["scor"] = round(cand["scor"] + 0.5 * q, 2)
    cand["scor_wow"] = int(round(min(max(cand["scor_wow"] + 0.6 * q, 10), 99)))
    cand["scor_context"] = int(round(min(max(60 + 2.5 * q, 5), 99)))
    if motive_q:
        cand["motiv_wow"] = " + ".join(
            [cand.get("motiv_wow", "")] + [m for m in motive_q if m not in cand.get("motiv_wow", "")]
        ).strip(" +")
    return cand


def alege(cuvinte: list, cfg: dict, n: int, ocupate=(), sari_inceput=90, sari_final=60,
          fara_margini: bool = False, serie_audio: list = None,
          serie_vizual: list = None, cu_llm: bool = False) -> list:
    """Alege cele mai captivante n momente complete din cuvinte."""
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
                c = evalueaza(cuvinte, fr, a, b, cfg,
                              serie_audio=serie_audio, serie_vizual=serie_vizual)
                if c:
                    candidati.append(c)
    candidati.sort(key=lambda c: -c["scor"])
    if cu_llm and candidati:
        # Pre-selectam candidatii ne-suprapusi inainte de a-i trimite la LLM-ul local
        pre = []
        for c in candidati:
            if all(c["end"] + 15 < o[0] or c["start"] > o[1] + 15
                   for o in list(ocupate) + [(x["start"], x["end"]) for x in pre]):
                pre.append(c)
                if len(pre) >= max(n * 2 + 2, 6):
                    break
        pre = analiza_wow.rafineaza_cu_llm_local(pre, limba=cfg.get("limba") or "ro")
        candidati = pre

    alese = []
    for c in candidati:
        if all(c["end"] + 20 < o[0] or c["start"] > o[1] + 20 for o in list(ocupate) +
               [(x["start"], x["end"]) for x in alese]):
            alese.append(c)
            if len(alese) == n:
                break
    return sorted(alese, key=lambda c: c["start"])


def intervale(cuvinte: list, i: int, j: int, cfg: dict, fps: float, coada: float = None) -> list:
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
    bucati.append((inceput, cuvinte[j]["e"] + (coada if coada is not None else 0.3)))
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
    return analiza_wow.fereastra_medie(energie, a, b)


def alege_sectiuni(scan: dict, n: int, ocupate=(), lungime: float = None, margine: float = None,
                   sari_inceput: float = None, sari_final: float = None,
                   cfg: dict = None, cu_llm: bool = False) -> list:
    """Trece prin tot materialul si alege sectiunile cu cel mai mare scor WOW multimodal
    (continut narativ + prosodie audio + dinamica vizuala, cu Most replayed doar ca mic tie-break)."""
    cfg = cfg or {}
    # Fereastra de scor ~ durata dorita a clipului; marginile oferă context in plus de o parte
    # si de alta, ca selectia fina sa poata extinde clipul pana la o idee incheiata.
    if lungime is None:
        lungime = min(max(cfg.get("durata_tinta", 40) + 10, 50), 110)
    if margine is None:
        margine = max(24, 0.25 * cfg.get("durata_max", 75))
    limba, lex, tema = _lex({**cfg, "limba": cfg.get("limba") or scan.get("limba") or "ro"})
    pr = profil(cfg)
    exclude = cfg.get("exclude", TOATE_FILTRELE)
    cuv, heat, durata = scan.get("cuvinte") or [], scan.get("heatmap") or [], scan["durata"]
    energie = scan.get("energie") or []
    vizual = scan.get("vizual") or []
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
        dinamic_viz = _energie(vizual, a, b)
        are_semnal = caldura is not None or aprins is not None or dinamic_viz is not None
        vorbit = len(bucata) >= lungime * pr["cuv_pe_s"]

        if not exclus(tokens, limba, exclude) and (vorbit or (not cuv and are_semnal)):
            n_cuv = max(len(bucata), 1)
            scor_lex = 32 * sum(_potrivire(x, tema) for x in tokens if x) / n_cuv
            scor_lex += 1.5 * min(sum(_potrivire(x, lex["puternic"]) for x in tokens if x), 4)
            scor_lex -= 28 * sum(_potrivire(x, lex["umplutura"]) for x in tokens if x) / n_cuv
            if cuv:
                scor_lex += 2 * max(min(len(bucata) / lungime - 2.0, 1.0), -1.0)

            cand = {
                "start": a, "end": b,
                "caldura": None if caldura is None else round(caldura, 2),
                "energie": None if aprins is None else round(aprins, 2),
                "vizual": None if dinamic_viz is None else round(dinamic_viz, 2),
                "text": " ".join(w["t"] for w in bucata),
            }
            if bucata:
                analiza_wow.imbogateste_candidat(
                    cand, bucata, limba=limba,
                    serie_audio=energie, serie_vizual=vizual, caldura=caldura
                )
                cand["scor"] = round(cand["scor"] + scor_lex * 0.5, 2)
            else:
                # Fara text (doar semnal audio/vizual/heatmap)
                scor_s = 0.0
                if aprins is not None:
                    scor_s += 22.0 * aprins
                if dinamic_viz is not None:
                    scor_s += 14.0 * dinamic_viz
                if caldura is not None:
                    scor_s += 12.0 * caldura
                cand["scor"] = round(scor_s, 2)
                cand["scor_wow"] = int(round(min(max(35 + scor_s * 2.2, 15), 98)))
                cand["motiv_wow"] = "Vârf intens de reacție audio/vizuală"
            candidati.append(cand)
        t += 5

    candidati.sort(key=lambda c: -c["scor"])
    if cu_llm and cuv and candidati:
        pre = []
        for c in candidati:
            if all(c["end"] + 15 < o[0] or c["start"] > o[1] + 15
                   for o in list(ocupate) + [(x["start"], x["end"]) for x in pre]):
                pre.append(c)
                if len(pre) >= max(n * 2 + 2, 6):
                    break
        candidati = analiza_wow.rafineaza_cu_llm_local(pre, limba=limba)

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
