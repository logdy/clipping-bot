"""Subtitrari ASS: 1-3 cuvinte pe ecran, cuvantul rostit evidentiat. Cuvintele vulgare
se cenzureaza ("s***") cand cfg["subtitrari"]["cenzura"] indica limba."""
import re
from pathlib import Path

from .lexicon import cenzureaza, curat as _normalizeaza


def _cenz(cuvinte: list, cfg: dict) -> list:
    limba = cfg["subtitrari"].get("cenzura")
    if not limba:
        return cuvinte
    return [{**w, "t": cenzureaza(w["t"], limba)} for w in cuvinte]


def _timp(s: float) -> str:
    cs = int(round(max(s, 0) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    sec, cs = divmod(cs, 100)
    return f"{h}:{m:02}:{sec:02}.{cs:02}"


def _bgr(rrggbb: str) -> str:
    return rrggbb[4:6] + rrggbb[2:4] + rrggbb[0:2]


def curata(text: str, majuscule: bool) -> str:
    text = text.replace("’", "'").strip()
    text = re.sub(r"^[\"„“”«»(\[]+|[\"„“”«»)\],;:]+$", "", text)
    text = text.rstrip(".") if not text.endswith("...") else text
    text = text.replace("\\", "").replace("{", "(").replace("}", ")")
    return text.upper() if majuscule else text


def taguri_cheie(cuvinte_cheie: list) -> set:
    """Cuvintele-cheie (de la AI) normalizate: fara diacritice, litere mici, fara punctuatie."""
    chei = set()
    for fraza in cuvinte_cheie or []:
        for x in str(fraza).split():
            x = _normalizeaza(x)
            if len(x) >= 3:
                chei.add(x)
    return chei


def e_cheie(text: str, chei: set, cifre: bool = True) -> bool:
    """Cuvantul merita evidentiat: e cuvant-cheie (potrivire exacta sau pe radacina) sau cifra."""
    t = _normalizeaza(text)
    if not t:
        return False
    if cifre and re.search(r"\d", t):
        return True
    return any(t == k or (len(k) >= 5 and t.startswith(k)) or (len(t) >= 5 and k.startswith(t))
               for k in chei)


def imparte_titlu(text: str, max_car: int = 22) -> str:
    """Titlu pe maxim 2 randuri echilibrate (\\N in ASS)."""
    cuv = text.split()
    if len(text) <= max_car or len(cuv) < 2:
        return text
    cel_mai_bun, scor = 1, 10 ** 9
    for i in range(1, len(cuv)):
        a, b = " ".join(cuv[:i]), " ".join(cuv[i:])
        s = abs(len(a) - len(b))
        if s < scor:
            cel_mai_bun, scor = i, s
    return " ".join(cuv[:cel_mai_bun]) + "\\N" + " ".join(cuv[cel_mai_bun:])


def grupuri(cuvinte: list, max_cuv: int, max_car: int) -> list:
    rezultat, curent = [], []
    for i, w in enumerate(cuvinte):
        curent.append(w)
        lungime = sum(len(x["t"]) + 1 for x in curent)
        urm = cuvinte[i + 1] if i + 1 < len(cuvinte) else None
        rupe = (len(curent) >= max_cuv or lungime >= max_car or re.search(r"[.!?,;:…]$", w["t"])
                or (urm and urm["s"] - w["e"] > 0.35)
                or (urm and lungime + len(urm["t"]) > max_car + 4))
        if rupe or urm is None:
            rezultat.append(curent)
            curent = []
    return rezultat


def scrie(destinatie: Path, cuvinte: list, durata: float, cfg: dict) -> None:
    c = cfg["subtitrari"]
    cuvinte = _cenz(cuvinte, cfg)
    W, H = cfg["video"]["latime"], cfg["video"]["inaltime"]
    activ = _bgr(c["culoare_activa"])
    cheie_col = _bgr(c.get("culoare_cheie") or "00E676")
    chei = taguri_cheie(cfg.get("cuvinte_cheie")) if c.get("cuvinte_cheie", True) else set()
    cifre = bool(c.get("evidentiaza_cifre", True)) and c.get("cuvinte_cheie", True)
    titlu = (cfg.get("titlu_ecran") or "").strip()
    linii = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}",
        "ScaledBorderAndShadow: yes", "WrapStyle: 2", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Sub,{c['font']},{c['marime']},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,"
        "0,0,0,0,100,100,1,0,1,7,3,5,60,60,0,1",
        # titlu hook: text alb pe banda inchisa (aproape opaca), sus, in primele secunde
        f"Style: Titlu,{c['font']},62,&H00FFFFFF,&H00FFFFFF,&H24101010,&H00000000,"
        "0,0,0,0,100,100,0,0,3,12,0,8,70,70,150,1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    if titlu and durata > 1.0:
        txt = imparte_titlu(titlu.replace("{", "(").replace("}", ")"))
        sfarsit_titlu = min(3.8, durata - 0.2)
        linii.append(f"Dialogue: 1,{_timp(0.12)},{_timp(sfarsit_titlu)},Titlu,,0,0,0,,"
                     f"{{\\fad(180,260)}}{txt}")
    grup = grupuri(cuvinte, c["cuvinte_max"], c["caractere_max"])
    for gi, g in enumerate(grup):
        texte = [curata(w["t"], c["majuscule"]) for w in g]
        if not any(texte):
            continue
        sfarsit_grup = grup[gi + 1][0]["s"] if gi + 1 < len(grup) else durata
        sfarsit_grup = min(sfarsit_grup, g[-1]["e"] + 0.6, durata)
        for k, w in enumerate(g):
            a = w["s"] if k else g[0]["s"]
            b = g[k + 1]["s"] if k + 1 < len(g) else sfarsit_grup
            if b <= a:
                continue
            bucati = []
            for i, t in enumerate(texte):
                if not t:
                    continue
                cheie = (chei or cifre) and e_cheie(g[i]["t"], chei, cifre)
                if i == k:
                    marit = "\\fscx112\\fscy112" if cheie else ""
                    bucati.append(f"{{\\c&H{activ}&{marit}}}{t}{{\\c&HFFFFFF&\\fscx100\\fscy100}}")
                elif cheie:
                    bucati.append(f"{{\\c&H{cheie_col}&}}{t}{{\\c&HFFFFFF&}}")
                else:
                    bucati.append(t)
            linii.append(f"Dialogue: 0,{_timp(a)},{_timp(b)},Sub,,0,0,0,,"
                         f"{{\\pos({W // 2},{c['y']})}}" + " ".join(bucati))
    destinatie.write_text("\n".join(linii) + "\n", encoding="utf-8")


def srt(destinatie: Path, cuvinte: list, cfg: dict) -> None:
    """Subtitrare simpla, de verificat sau de incarcat separat."""
    blocuri = grupuri(_cenz(cuvinte, cfg), 7, 42)
    out = []
    for n, g in enumerate(blocuri, 1):
        def ts(s):
            ms = int(round(s * 1000))
            h, ms = divmod(ms, 3600000)
            m, ms = divmod(ms, 60000)
            sec, ms = divmod(ms, 1000)
            return f"{h:02}:{m:02}:{sec:02},{ms:03}"
        out += [str(n), f"{ts(g[0]['s'])} --> {ts(g[-1]['e'])}",
                " ".join(w["t"] for w in g), ""]
    destinatie.write_text("\n".join(out), encoding="utf-8")
