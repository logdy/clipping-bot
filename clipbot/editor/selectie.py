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
    # business/podcast: multe intrebari = interviu fara raspuns. Divertisment (implicit): intrebarile
    # de barfa ("ce-ai vorbit cu ea?") tin oamenii in clip, deci abia se penalizeaza.
    "business": {"penal_intrebare": 8, "cuv_pe_s": 1.2, "exclamatie": 0.5},
    "implicit": {"penal_intrebare": 1.5, "cuv_pe_s": 1.2, "exclamatie": 1.5},
}


# distanta minima (s) intre un clip nou si cele deja facute / alese: clipurile nu au voie sa aiba
# continut comun, dar pot fi apropiate. Inainte era 15-20 s: la o emisiune cu 21 de clipuri nu mai
# incapea nimic ("Nu mai gasesc momente noi").
DISTANTA = 3.0


def liber(a: float, b: float, ocupate, distanta: float = DISTANTA) -> bool:
    """Intervalul [a, b] nu se atinge cu niciunul din `ocupate` (cu `distanta` intre ele)."""
    return all(b + distanta < o[0] or a > o[1] + distanta for o in ocupate)


def chei_cerinta(cerinta: str) -> list:
    """Numele / cuvintele importante din cerinta utilizatorului ("fata blonda numita \"maya\""
    -> ["maia"]): ce e intre ghilimele si cuvintele cu majuscula. Fara diacritice, y->i, ca
    transcrierea scrie numele cum le aude ("Maia")."""
    if not cerinta:
        return []
    alese = re.findall(r'["“„«]([^"”»]+)["”»]', cerinta)
    alese += re.findall(r"(?<=\s)[A-ZĂÂÎȘȚ][\w-]{2,}", cerinta)   # nu primul cuvant
    return sorted({_forma(x) for x in alese if len(_forma(x)) >= 3})


def _forma(t: str) -> str:
    return _curat(t).replace("y", "i").replace("j", "i")


def potriviri_cerinta(cuvinte: list, chei: list) -> int:
    if not chei:
        return 0
    # nume feminine in -a au genitivul in -ei ("Maia" -> "Maiei", "Otilia" -> "Otiliei")
    forme = [k for k in chei] + [k[:-1] + "ei" for k in chei if k.endswith("a")]
    return sum(1 for w in cuvinte if any(_forma(w["t"]).startswith(k) for k in forme))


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


SUBIECT_S = 20.0        # s de vorbire comparate de o parte si de alta a taieturii
SUBIECT_CONTINUA = 0.22  # asemanare >= => acelasi subiect continua dupa taietura
SUBIECT_SCHIMBAT = 0.08  # asemanare <= => dupa taietura incepe altceva
# cuvinte lungi, dar fara subiect (nu spun DESPRE CE se vorbeste)
_GENERICE = {
    "pentru", "foarte", "atunci", "despre", "trebuie", "adica", "acuma", "fiindca", "deoarece",
    "inainte", "dupaia", "dupaaia", "nimic", "nimeni", "fiecare", "cineva", "ceva", "toata",
    "toate", "totul", "tuturor", "aceasta", "acesta", "acestea", "aceste", "acela", "aceea",
    "acolo", "aicea", "altfel", "oricum", "probabil", "practic", "efectiv", "serios", "sincer",
    "chiar", "numai", "decat", "pentr", "putem", "poate", "putea", "trebui", "vreau", "vrea",
    "stiam", "stiu", "spune", "spus", "zice", "zis", "facut", "face", "fost", "avut", "eram",
    "erau", "suntem", "sunteti", "avem", "aveti", "dumneavoastra", "nostru", "noastra", "vostru",
    "because", "about", "there", "their", "would", "could", "should", "really", "think",
    "something", "people", "thing", "things", "going", "right",
}


def _radacini(cuvinte: list, i: int, j: int, lex: dict) -> dict:
    """Radacinile (5 litere) cuvintelor de continut din cuvinte[i..j], cu frecventa."""
    rez = {}
    for w in cuvinte[max(i, 0):j + 1]:
        t = fara_diacritice(_curat(w["t"]))
        if len(t) < 5 or t in _GENERICE or t[:5] in _GENERICE:
            continue
        if _potrivire(t, lex["umplutura"]) or _potrivire(t, lex["conectori"]):
            continue
        rez[t[:5]] = rez.get(t[:5], 0) + 1
    return rez


def _asemanare(x: dict, y: dict):
    """Cosinus intre doua pungi de radacini; None daca una are prea putin continut."""
    if sum(x.values()) < 4 or sum(y.values()) < 4:
        return None
    comun = sum(x[k] * y[k] for k in x.keys() & y.keys())
    norma = (sum(v * v for v in x.values()) * sum(v * v for v in y.values())) ** 0.5
    return comun / norma if norma else 0.0


def continuitate_fraze(cuvinte: list, fr: list, lex: dict, aproape: float = 12.0) -> list:
    """continuitate_subiect la finalul fiecarei fraze (calculat o data pentru toate ferestrele).
    Granita dintre subiecte e minimul local (ca la TextTiling): cu o fraza inainte de ea,
    fereastra de dupa cuprinde deja mult din subiectul urmator si pare si ea "schimbata".
    Daca la cel mult `aproape` secunde mai incolo e un punct clar mai jos, subiectul curent
    inca nu s-a terminat: valoarea urca la pragul de "continua"."""
    brut = [continuitate_subiect(cuvinte, cuvinte[fr[k][1]]["e"], lex) if k + 1 < len(fr) else None
            for k in range(len(fr))]
    rez = list(brut)
    for k, v in enumerate(brut):
        if v is None:
            continue
        t = cuvinte[fr[k][1]]["e"]
        for j in range(k + 1, len(fr)):
            if cuvinte[fr[j][1]]["e"] - t > aproape:
                break
            if brut[j] is not None and brut[j] <= SUBIECT_SCHIMBAT and brut[j] < v - 0.03:
                rez[k] = max(v, SUBIECT_CONTINUA)
                break
    return rez


def continuitate_subiect(cuvinte: list, t: float, lex: dict, sec: float = SUBIECT_S):
    """Cat de mult vorbirea de dupa momentul t continua subiectul de dinainte (0..1, None daca
    nu e destul text de o parte sau de alta). Cuvintele de continut repetate (nume, lucruri,
    actiuni) arata ca se vorbeste in continuare despre acelasi lucru."""
    inainte = [k for k, w in enumerate(cuvinte) if t - sec <= w["s"] and w["e"] <= t + 0.05]
    dupa = [k for k, w in enumerate(cuvinte) if w["s"] >= t - 0.05 and w["e"] <= t + sec]
    if not inainte or not dupa:
        return None
    return _asemanare(_radacini(cuvinte, inainte[0], inainte[-1], lex),
                      _radacini(cuvinte, dupa[0], dupa[-1], lex))


def calitate_margini(cuvinte: list, fr: list, a: int, b: int, lex: dict,
                     serie_audio: list = None, cont: list = None) -> tuple:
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

    # Subiectul: clipul se termina cand se termina discutia despre ceva, nu doar fraza.
    # Daca dupa taietura se vorbeste in continuare despre acelasi lucru, ideea e taiata.
    if cont is None:
        cont = {k: continuitate_subiect(cuvinte, cuvinte[fr[k][1]]["e"], lex)
                for k in {a - 1, b} if 0 <= k < len(fr) - 1}
    if b + 1 < len(fr):
        sim = cont[b]
        if sim is not None and sim >= SUBIECT_CONTINUA:
            puncte -= 4 + 10 * min(sim - SUBIECT_CONTINUA, 0.4)
            motive_taiat = "subiectul continuă după final"
            if motive_taiat not in motive:
                motive.append(motive_taiat)
        elif sim is not None and sim <= SUBIECT_SCHIMBAT:
            puncte += 4
            motive.append("se termină odată cu subiectul")
    if a > 0:
        sim = cont[a - 1]
        if sim is not None and sim >= SUBIECT_CONTINUA + 0.1:
            puncte -= 3                       # porneste in mijlocul unei discutii
    # o singura idee: daca in mijlocul clipului se trece clar la alt subiect, sunt doua clipuri
    if isinstance(cont, list):
        interior = [cont[k] for k in range(a, b) if cont[k] is not None]
        if interior and min(interior) <= SUBIECT_SCHIMBAT:
            puncte -= 6
            motive.append("schimbă subiectul pe parcurs")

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
              caldura: float = None, cont: list = None):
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
    # pe 45 s de clip, ca un clip lung (cu mai multe replici) sa nu piarda doar pentru ca e lung
    scor_baza -= pr["penal_intrebare"] * (intrebari - incepe_cu_intrebare) * min(45 / max(durata, 1), 1)
    scor_baza -= 4 if not re.search(r"[.!]$", texte_fraze[-1].strip()) else 0
    scor_baza += pr["exclamatie"] * min(sum(w["t"].endswith("!") for w in bucata), 3)
    schimbari = sum(1 for w in bucata[1:] if w.get("v"))
    if pr is PROFIL["business"]:
        scor_baza -= 4 * max(schimbari - 1, 0)
    else:
        scor_baza += min(schimbari, 6) * 0.8   # replici rapide intre oameni = ping-pong, tine atentia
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
    q, motive_q = calitate_margini(cuvinte, fr, a, b, lex, serie_audio, cont)
    adanc = profunzime(tokens, lex)
    if adanc >= 0.55:
        q += 5 * adanc
        motive_q.append("subiect dezvoltat în profunzime")
    cand["scor"] = round(cand["scor"] + 0.5 * q, 2)
    cand["scor_wow"] = int(round(min(max(cand["scor_wow"] + 0.6 * q, 10), 99)))
    cand["scor_context"] = int(round(min(max(60 + 2.5 * q, 5), 99)))
    cand["ajustare_wow"] = round(cand["scor_wow"] - analiza_wow.total_componente(cand), 1)
    if motive_q:
        cand["motiv_wow"] = " + ".join(
            [cand.get("motiv_wow", "")] + [m for m in motive_q if m not in cand.get("motiv_wow", "")]
        ).strip(" +")
    return cand


def alege(cuvinte: list, cfg: dict, n: int, ocupate=(), sari_inceput=0, sari_final=0,
          fara_margini: bool = False, serie_audio: list = None,
          serie_vizual: list = None, cu_llm: bool = False, preferat: tuple = None,
          alternative: int = 0) -> list:
    """Alege cele mai captivante n momente complete din cuvinte.
    preferat = (start, end) in secunde: momentul ales de LLM; ferestrele care il acopera
    primesc un bonus mare (granitele se rafineaza pe transcrierea fina, pe fraze intregi).
    alternative = cate taieturi diferite ale ACELUIASI moment se pastreaza in c["alternative"]
    (alt inceput sau alt final), ca sa le compare clasamentul final, nu doar prima."""
    if not cuvinte:
        return []
    fr = fraze(cuvinte)
    sfarsit = cuvinte[-1]["e"]
    cont = continuitate_fraze(cuvinte, fr, _lex(cfg)[1])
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
                              serie_audio=serie_audio, serie_vizual=serie_vizual, cont=cont)
                if c:
                    if preferat:
                        iou = _iou((c["start"], c["end"]), preferat)
                        # Conteaza cat din momentul AI e cuprins, nu sa aiba exact lungimea lui:
                        # altfel un moment propus scurt (70 s) nu se mai putea lungi pana la
                        # finalul subiectului, desi utilizatorul a cerut 60-200 s.
                        potrivire = 0.7 * _acoperire(preferat, (c["start"], c["end"])) + 0.3 * iou
                        c["scor"] = round(c["scor"] + 16 * potrivire, 2)
                        c["scor_wow"] = int(min(c["scor_wow"] + 12 * potrivire, 99))
                        c["ajustare_wow"] = round(c.get("ajustare_wow", 0) + 12 * potrivire, 1)
                        c["iou_llm"] = round(iou, 2)
                    candidati.append(c)
    if preferat:
        langa = [c for c in candidati if c.get("iou_llm", 0) >= 0.25]
        candidati = langa or candidati
    candidati.sort(key=lambda c: -c["scor"])
    if cu_llm and candidati:
        # Pre-selectam candidatii ne-suprapusi inainte de a-i trimite la LLM-ul local
        pre = []
        for c in candidati:
            if liber(c["start"], c["end"], list(ocupate) + [(x["start"], x["end"]) for x in pre]):
                pre.append(c)
                if len(pre) >= max(n * 2 + 2, 6):
                    break
        pre = analiza_wow.rafineaza_cu_llm_local(pre, limba=cfg.get("limba") or "ro")
        candidati = pre

    alese = []
    for c in candidati:
        if liber(c["start"], c["end"], list(ocupate) + [(x["start"], x["end"]) for x in alese]):
            alese.append(c)
            if len(alese) == n:
                break
    if alternative:
        for c in alese:
            c["alternative"] = alte_taieturi(c, candidati, ocupate, alternative)
    return sorted(alese, key=lambda c: c["start"])


ALT_MIN = 1.5      # s: o alta taietura trebuie sa inceapa sau sa se termine macar atat de diferit


def alte_taieturi(c: dict, candidati: list, ocupate, k: int) -> list:
    """Cele mai bune k taieturi ale aceluiasi moment (se suprapun mult cu c), dar cu alt inceput
    sau alt final: daca prima taietura strica poanta, clasamentul final o vede si pe cealalta."""
    vazute, rez = [(c["start"], c["end"])], []
    for x in candidati:
        if len(rez) >= k:
            break
        if x is c or _iou((x["start"], x["end"]), (c["start"], c["end"])) < 0.5:
            continue
        if not liber(x["start"], x["end"], list(ocupate)):
            continue
        if any(abs(x["start"] - a) < ALT_MIN and abs(x["end"] - b) < ALT_MIN for a, b in vazute):
            continue
        vazute.append((x["start"], x["end"]))
        rez.append(x)
    return rez


def _acoperire(a: tuple, b: tuple) -> float:
    """Ce parte din intervalul a e cuprinsa in b (0..1)."""
    inter = max(0.0, min(a[1], b[1]) - max(a[0], b[0]))
    return inter / (a[1] - a[0]) if a[1] > a[0] else 0.0


def _iou(a: tuple, b: tuple) -> float:
    """Cat se suprapun doua intervale de timp (0..1)."""
    inter = max(0.0, min(a[1], b[1]) - max(a[0], b[0]))
    uniune = max(a[1], b[1]) - min(a[0], b[0])
    return inter / uniune if uniune > 0 else 0.0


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
                rezultat.append({"s": round(s, 3), "e": round(max(e, s + 0.05), 3), "t": w["t"],
                                 **({"p": w["p"]} if "p" in w else {})})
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
                   cfg: dict = None, cu_llm: bool = False, momente_llm: list = None) -> list:
    """momente_llm (din llm.momente) au prioritate; daca sunt mai putine decat `n`, restul se
    completeaza cu analiza pe reguli. Fara ele: analiza pe reguli ca inainte.

    Trece prin tot materialul si alege sectiunile cu cel mai mare scor WOW multimodal
    (continut narativ + prosodie audio + dinamica vizuala, cu Most replayed doar ca mic tie-break)."""
    cfg = cfg or {}
    if momente_llm:
        din_llm = _sectiuni_din_llm(scan, momente_llm, n, ocupate, cfg, margine)
        if len(din_llm) >= n:
            return din_llm
        ocup = list(ocupate) + [s["preferat"] for s in din_llm]
        rest = alege_sectiuni(scan, n - len(din_llm), ocup, lungime, margine, sari_inceput,
                              sari_final, cfg, cu_llm)
        return sorted(din_llm + rest, key=lambda s: s["start"])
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
    # tot episodul intra in cautare (si "cold open"-ul de la inceput, adesea cel mai tare moment);
    # reclamele si indemnurile de la final scad oricum din scor (retentie.INDEMN)
    sari_inceput = 0.0 if sari_inceput is None else sari_inceput
    sari_final = 0.0 if sari_final is None else sari_final
    lungime = min(lungime, max(durata - sari_inceput - sari_final, 10))
    candidati, t = [], sari_inceput
    chei = chei_cerinta(cfg.get("cerinta", ""))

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
            if chei:
                # cerinta utilizatorului ("momente cu Maya") fara AI: zonele unde apare numele urca
                cand["potriviri"] = potriviri_cerinta(bucata, chei)
                cand["scor"] = round(cand["scor"] + 6 * min(cand["potriviri"], 3), 2)
            candidati.append(cand)
        t += 5

    candidati.sort(key=lambda c: -c["scor"])
    if cu_llm and cuv and candidati:
        pre = []
        for c in candidati:
            if liber(c["start"], c["end"], list(ocupate) + [(x["start"], x["end"]) for x in pre]):
                pre.append(c)
                if len(pre) >= max(n * 2 + 2, 6):
                    break
        candidati = analiza_wow.rafineaza_cu_llm_local(pre, limba=limba)

    if chei and any(c.get("potriviri") for c in candidati):
        candidati = [c for c in candidati if c.get("potriviri")]
    alese = []
    for c in candidati:
        libere = liber(c["start"], c["end"], list(ocupate) + [(x["start"], x["end"]) for x in alese])
        if libere:
            alese.append(c)
            if len(alese) == n:
                break
    scurt = (cfg.get("durata_min") or 25) + 5
    if not alese and lungime > scurt + 1:
        # materialul e deja plin de clipuri: golurile dintre ele sunt mai scurte decat fereastra
        return alege_sectiuni(scan, n, ocupate, scurt, margine, sari_inceput, sari_final, cfg,
                              cu_llm, None)
    return [{**c, "start": max(c["start"] - margine, 0), "end": min(c["end"] + margine, durata)}
            for c in sorted(alese, key=lambda c: c["start"])]


def _sectiuni_din_llm(scan: dict, momente: list, n: int, ocupate, cfg: dict,
                      margine: float = None) -> list:
    """Transforma momentele alese de LLM in sectiuni (cu margine de context), combinand scorul
    LLM (Hook/Flux/Valoare) cu prosodia vocii si dinamica vizuala masurate pe sunet si imagine."""
    durata = scan["durata"]
    if margine is None:
        margine = max(24, 0.3 * cfg.get("durata_max", 75))
    energie, vizual = scan.get("energie") or [], scan.get("vizual") or []
    heat = scan.get("heatmap") or []
    sectiuni = []
    for m in sorted(momente, key=lambda x: -x["scor"]):
        if not liber(m["start"], m["end"], list(ocupate) + [s["preferat"] for s in sectiuni]):
            continue
        a_val = _energie(energie, m["start"], m["end"])
        v_val = _energie(vizual, m["start"], m["end"])
        caldura = _caldura(heat, m["start"], m["end"])
        a_sc = 35 + 64 * a_val if a_val is not None else 58
        v_sc = 35 + 64 * v_val if v_val is not None else 58
        wow = 0.68 * m["scor"] + 0.20 * a_sc + 0.12 * v_sc
        if caldura is not None:
            wow = 0.94 * wow + 6 * caldura
        wow = int(round(min(max(wow, 15), 99)))
        sectiuni.append({
            "start": max(m["start"] - margine, 0), "end": min(m["end"] + margine, durata),
            "preferat": (m["start"], m["end"]),
            "scor": round(wow / 5.0, 2), "scor_wow": wow,
            "scor_hook": m["hook"], "scor_continut": m["valoare"], "scor_flux": m["flux"],
            "scor_audio": int(round(a_sc)), "scor_vizual": int(round(v_sc)),
            "motiv_wow": m["motiv"] or "Moment ales de AI-ul local",
            "titlu_llm": m["titlu"], "cuvinte_cheie": m["cuvinte_cheie"],
            "caldura": None if caldura is None else round(caldura, 2),
            "energie": None if a_val is None else round(a_val, 2),
            "vizual": None if v_val is None else round(v_val, 2),
            "text": "",
        })
        if len(sectiuni) == n:
            break
    return sorted(sectiuni, key=lambda s: s["start"])
