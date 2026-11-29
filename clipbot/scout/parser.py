"""Extrage datele unei misiuni din textul paginii (format Farmos, in romana)."""
import re
from typing import List, Optional

from ..models import Material, Misiune

NUMAR = r"(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?)"


def numar(text: str) -> float:
    """'2.366' -> 2366.0, '0,45' -> 0.45"""
    return float(text.replace(".", "").replace(",", "."))


def _cauta(model: str, text: str) -> Optional[re.Match]:
    return re.search(model, text, re.IGNORECASE)


def _sectiune(linii: List[str], inceput: str, sfarsit: str) -> List[str]:
    rezultat, activ = [], False
    for l in linii:
        if activ:
            if re.match(sfarsit, l, re.IGNORECASE):
                break
            rezultat.append(l)
        elif re.fullmatch(inceput, l, re.IGNORECASE):
            activ = True
    return rezultat


def parseaza(linii: List[str], linkuri: list, platforma: str = "farmos",
             sursa: str = "") -> Misiune:
    text = "\n".join(linii)
    titlu = next((l for l in linii if re.fullmatch(r"#\w{3,}", l)), None)
    if not titlu:
        raise ValueError("Nu găsesc titlul misiunii (o linie de forma #NumeMisiune).")
    slug = re.sub(r"\W+", "-", titlu.lower()).strip("-")
    m = Misiune(id=f"{platforma}-{slug}", titlu=titlu, platforma=platforma, sursa=sursa)

    for camp, eticheta in (("eur_la_1000", r"La 1\.000 views"),
                           ("plata_min", r"Plat[ăa] minim[ăa] per clip"),
                           ("plata_max", r"Plat[ăa] maxim[ăa] per clip")):
        g = _cauta(eticheta + r"\s*" + NUMAR + r"\s*€", text)
        if g:
            setattr(m, camp, numar(g.group(1)))

    g = _cauta(r"de la " + NUMAR + r" de vizualiz[ăa]ri\s+[șs]i se opre[șs]te la " + NUMAR, text)
    if g:
        m.views_min, m.views_max = int(numar(g.group(1))), int(numar(g.group(2)))
    g = _cauta(r"Buget\s*" + NUMAR + r"\s*€\s*/\s*" + NUMAR + r"\s*€", text)
    if g:
        m.buget_consumat, m.buget_total = numar(g.group(1)), numar(g.group(2))
    g = _cauta(r"[îi]ntre (\d+) [șs]i (\d+) de secunde", text)
    if g:
        m.durata_min, m.durata_max = int(g.group(1)), int(g.group(2))

    m.cerinte = _sectiune(linii, r"Cerin[țt]e", r"(Po[țt]i trimite|Materiale)")
    cerinte = "\n".join(m.cerinte)
    m.hashtaguri = list(dict.fromkeys(re.findall(r"#\w+", cerinte)))
    m.retele = [r for r in ("TikTok", "Instagram", "YouTube")
                if any(l.lower() == r.lower() for l in linii)]

    dupa_url = {e.lower(): u for e, u in linkuri}
    for l in _sectiune(linii, r"Materiale [șs]i referin[țt]e",
                       r"(Orice alt material|Top clipperi)"):
        m.materiale.append(Material(titlu=l, url=dupa_url.get(l.lower())))

    obligatorii = {"tariful": m.eur_la_1000, "bugetul": m.buget_total,
                   "durata": m.durata_max, "cerințele": m.cerinte,
                   "materialele": m.materiale}
    m.avertismente = [f"Nu am putut citi {n}." for n, v in obligatorii.items() if not v]
    if any(x.url is None for x in m.materiale):
        m.avertismente.append("Unele materiale nu au link; completează-l în mission.json.")
    return m
