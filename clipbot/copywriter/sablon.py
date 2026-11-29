"""Descriere din fraza reala de la inceputul clipului + hashtaguri pe tema.
Nu inventeaza nimic (regula campaniei: fara declaratii sau titluri inselatoare)."""
import re

from ..editor.selectie import INTERZIS, _curat, _potrivire, _radacini

# (nume, radacini, hashtaguri, pondere): temele campaniei au prioritate
TEME = [
    ("imobiliare", _radacini("imobiliar apartament chirie chiri casa case teren proprietat bloc "
                             "constru dezvoltator"), ["#imobiliare", "#investitii"], 1.5),
    ("afaceri", _radacini("afacer business antreprenor firm compani client profit vanz"),
     ["#antreprenoriat", "#business"], 1.5),
    ("bani", _radacini("bani euro salari credit banc investi castig"),
     ["#bani", "#educatiefinanciara"], 1.0),
    ("mentalitate", _radacini("vis succes munc mentalit risc esec libertat disciplin reusit "
                              "lecti viat bucur invat greu oameni"),
     ["#mentalitate", "#motivatie"], 1.2),
    ("familie", _radacini("copii copil parint famili educati"), ["#parenting", "#educatie"], 0.5),
]
GENERALE = ["#podcast", "#fyp", "#pentrutine"]
MAX_HASHTAGURI = 8


def prima_fraza(cuvinte: list, max_car: int = 160) -> str:
    bucati = []
    for w in cuvinte:
        bucati.append(w["t"])
        if re.search(r"[.!?…]$", w["t"]) and len(" ".join(bucati)) >= 25:
            break
    text = " ".join(bucati).strip()
    if len(text) > max_car:
        text = text[:max_car].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return text[:1].upper() + text[1:]


def hashtaguri(text: str, obligatorii: list) -> list:
    tokens = [_curat(x) for x in text.split()]
    scoruri = []
    for nume, radacini, tags, pondere in TEME:
        n = sum(_potrivire(t, radacini) for t in tokens if t)
        if n:
            scoruri.append((n * pondere, tags))
    scoruri.sort(key=lambda x: -x[0])
    rezultat = list(dict.fromkeys(obligatorii))
    for _, tags in scoruri[:2]:
        rezultat += tags
    rezultat += GENERALE
    return list(dict.fromkeys(rezultat))[:MAX_HASHTAGURI]


def sursa_scurta(titlu: str) -> str:
    g = re.search(r"\bla (.+?)\s*:", titlu or "")
    return (g.group(1) if g else (titlu or "").split(":")[0]).strip()


def descriere(cuvinte: list, misiune: dict, titlu_sursa: str = "") -> dict:
    text = " ".join(w["t"] for w in cuvinte)
    hook = prima_fraza(cuvinte)
    tags = hashtaguri(text, misiune.get("hashtaguri") or [])
    linii = [f"„{hook.rstrip('.')}”"]
    sursa = sursa_scurta(titlu_sursa)
    if sursa:
        linii.append(f"🎙️ {sursa}")
    corp = "\n".join(linii) + "\n\n" + " ".join(tags)
    return {"descriere": corp, "hook": hook, "hashtaguri": tags,
            "probleme": verifica(corp, misiune)}


def verifica(corp: str, misiune: dict) -> list:
    probleme = []
    if re.search(r"https?://|www\.|\.(ro|com|net)\b", corp, re.I):
        probleme.append("Descrierea conține un link (interzis de campanie).")
    for tag in misiune.get("hashtaguri") or []:
        if tag.lower() not in corp.lower():
            probleme.append(f"Lipsește {tag}.")
    tokens = [_curat(x) for x in corp.split()]
    for motiv, lista in INTERZIS.items():
        if any(_potrivire(t, lista) for t in tokens if t):
            probleme.append(f"Cuvânt sensibil ({motiv}) în descriere.")
    if len(corp) > 2200:
        probleme.append("Descriere prea lungă.")
    return probleme
