"""Titlul hook de pe video (prioritatea 2, cererea utilizatorului din 7 dec 2026).

1. Gemini primeste 4 cadre din clip (primul inclus), textul clipului si lista de persoane din
   campanie si scrie 5 variante in stiluri diferite (provocare cu miza, replica citata, reactie
   de martor, POV / scenariu absurd, barfa), max 10 cuvinte, fara sa dea finalul.
2. A doua trecere Gemini alege una si respinge ce nu reiese din clip.
3. `verifica` (in cod, nu pe seama AI-ului) respinge oricum: cifre/sume care nu apar in text,
   citate care nu sunt in transcriere, nume care nu sunt in lista utilizatorului sau nu reies
   din text / dintr-o eticheta vizibila, relatii (iubita, fostul...) care nu apar in text.
Nu se identifica oameni dupa fata: modelul e rugat explicit sa nu o faca, iar un nume trece
doar daca e in lista si apare in text sau intr-o eticheta citita in cadru.

Fara Gemini ramane titlul AI-ului local (qwen3:4b), trecut prin aceeasi verificare."""
import re
import unicodedata

from . import gemini

STILURI = {
    "provocare": "provocare cu miză („tu ai rezista?!” + suma sau miza din clip)",
    "citat": "replică citată exact din clip, între ghilimele „…”",
    "martor": "reacție de martor („ce face asta..”, „nu pot să cred ce zice”)",
    "pov": "POV / scenariu absurd („POV: …”)",
    "barfa": "bârfă („nimeni nu știa că…”, „a zis-o în fața tuturor”)",
}
MAX_CUVINTE = 10

SCHEMA_VARIANTE = {"type": "object", "properties": {
    "etichete_vizibile": {"type": "array", "items": {"type": "string"}},
    "variante": {"type": "array", "items": {"type": "object", "properties": {
        "stil": {"type": "string", "enum": list(STILURI)},
        "text": {"type": "string"},
        "nume_folosite": {"type": "array", "items": {"type": "string"}}},
        "required": ["stil", "text", "nume_folosite"]}}},
    "required": ["etichete_vizibile", "variante"]}

SCHEMA_ALEGERE = {"type": "object", "properties": {
    "verdicte": {"type": "array", "items": {"type": "object", "properties": {
        "index": {"type": "integer"}, "ok": {"type": "boolean"}, "motiv": {"type": "string"}},
        "required": ["index", "ok", "motiv"]}},
    "alegere": {"type": "integer"}}, "required": ["verdicte", "alegere"]}

# relatii intre oameni reali: in titlu doar daca apar in text (radacini fara diacritice)
# Relatii intre oameni, ca FORME DE CUVANT intregi (fara diacritice), nu ca prefixe: prefixele
# prindeau „a fost” (fostul), „frate” (interjectie), „sorry” (sora). „frate” singur e aproape
# mereu interjectie in vorbirea tinerilor; „fratele/fratii” raman relatie.
RELATII = (r"iubit(ul|a|ei|ului|ii|ele)?", r"prieten(ul|a|ei|ului|ii|ele|a lui)?",
           r"so(t|tul|tului|tie|tia|tiei|tii)", r"fost(ul|a|ului|ei|ii|ele)", r"logodn\w*",
           r"amant\w*", r"gravid\w*", r"divort\w*", r"desparti\w*", r"insel\w*",
           r"casator\w*", r"nunt(a|ii|ile)", r"copil\w*", r"frat(ele|elui|ii|i|ior\w*)",
           r"(sora|sorei|sorii|surori|surorile|surorii|surioar\w*)", r"mam(a|ei|ica|ica\w+)",
           r"tat(a|al|ei|alui|ic\w*)", r"cuplu(l|lui)?")
_RELATII_RE = [re.compile(rf"{r}") for r in RELATII]
SUME = ("lei", "euro", "eur", "dolari", "mii", "milion", "milioane", "miliard", "ron", "€", "$")


def _relatie(cuvant: str):
    """Indexul relatiei din RELATII pe care o exprima cuvantul (forma intreaga), sau None."""
    for i, r in enumerate(_RELATII_RE):
        if r.fullmatch(cuvant):
            return i
    return None


def _fd(text: str) -> str:
    """minuscule fara diacritice si fara semne, pentru comparatii."""
    t = "".join(c for c in unicodedata.normalize("NFKD", str(text or "")) if not unicodedata.combining(c))
    return re.sub(r"[^\w€$ ]+", " ", t.lower()).strip()


def _cuvinte(text: str) -> list:
    from .titlu_imagine import _EMOJI_RE
    return [w for w in _EMOJI_RE.sub(" ", text or "").split() if re.search(r"\w", w)]


def _cifre(text: str) -> set:
    return {re.sub(r"[.,\s]", "", x) for x in re.findall(r"\d[\d.,\s]*\d|\d", text or "")}


def _citate(text: str) -> list:
    return [m.strip() for m in re.findall(r"[„\"“«']([^„\"“”«»']{3,})[”\"“»']", text or "") if m.strip()]


def _in_text(fraza: str, text: str) -> bool:
    """Fraza (citatul) apare in transcriere: cuvintele ei, in ordine, intr-o fereastra mica."""
    c = _fd(fraza).split()
    t = _fd(text).split()
    if not c:
        return True
    for i in range(len(t)):
        if t[i] != c[0]:
            continue
        j, k = i, 0
        while j < len(t) and k < len(c) and j - i <= len(c) + 2:
            if t[j] == c[k]:
                k += 1
            j += 1
        if k >= max(len(c) - 1, int(len(c) * 0.85 + 0.5)):
            return True
    return False


# cuvinte obisnuite care apar cu majuscula la inceput de titlu („Ce face asta”)
COMUNE = set("""ce cine cum cand unde de si sau dar nu da tu eu el ea ei ele noi voi asta ala aia
acesta aceasta nimeni nimic toti toate tot toata pov cand cat cate cati pentru cu la in pe din
ai am are au a o un una mai doar chiar uite stai asa omg wow frate sincer bro maine azi ieri
acum apoi atunci aici acolo deci pai ok bine hai vai doamne fata baiat
mi mie mine ti tie tine ii i il l le lui lor ne va se si s m n ma te imi iti isi
fost e este era sunt fi fie sa as ar sorry scuze sincer serios bai""".split())


def _comun(cuvant: str) -> bool:
    """Cuvant obisnuit (si cu cratima: „Mi-a”, „Ți-am”, „Nu-i”), nu un nume."""
    fd = _fd(cuvant)
    return fd in COMUNE or bool(fd) and fd.split()[0] in COMUNE


def _mereu_mari(text: str) -> set:
    """Cuvintele scrise MEREU cu majuscula in clip (si la inceput de propozitie): „Andrei a ras.”"""
    mari, mici = set(), set()
    for w in _cuvinte(text):
        curat = re.sub(r"^[^\w]+|[^\w]+$", "", w)
        if len(curat) < 3:
            continue
        (mari if curat[0].isupper() else mici).add(_fd(curat))
    return {x for x in mari - mici if not _comun(x)}


def _nume_proprii(text: str) -> list:
    """Cuvintele cu majuscula care nu stau la inceput de propozitie (posibile nume)."""
    rez = []
    cuvinte = _cuvinte(text)
    for i, w in enumerate(cuvinte):
        curat = re.sub(r"^[^\w]+|[^\w]+$", "", w)
        if not curat or not curat[0].isupper() or curat.isupper() and len(curat) <= 3:
            continue
        if _comun(curat):
            continue
        inainte = cuvinte[i - 1] if i else ""
        if i == 0 or re.search(r"[.!?:…]$", inainte) or re.match(r"^[„\"“«]", w):
            continue
        rez.append(curat)
    return rez


def verifica(text: str, text_clip: str, persoane=(), etichete=(), nume_folosite=(),
             max_cuvinte: int = MAX_CUVINTE) -> tuple:
    """(ok, motiv). Respinge titlul daca nu reiese din clip. Nu depinde de AI. Aceeasi verificare
    (fara limita de 10 cuvinte) se face si pe descrierea de postare."""
    text = " ".join((text or "").split())
    if not text:
        return False, "gol"
    if len(_cuvinte(text)) > max_cuvinte:
        return False, f"are peste {max_cuvinte} cuvinte"
    sursa = f"{text_clip} {' '.join(etichete or [])}"
    if _cifre(text) - _cifre(sursa):
        return False, "cifră sau sumă care nu apare în clip"
    t_fd, s_fd = _fd(text).split(), _fd(sursa)
    s_cuv = s_fd.split()
    for i, w in enumerate(t_fd):
        # „mie” e suma doar in „o mie” („mie nu-mi pasa” e pronume)
        suma = w in SUME or w == "mie" and i and t_fd[i - 1] in ("o", "1", "una")
        if suma and w not in s_cuv:
            return False, f"sumă („{'o mie' if w == 'mie' else w}”) care nu apare în clip"
    for cit in _citate(text):
        if not _in_text(cit, text_clip):
            return False, "citat care nu e în transcriere"
    permise = {x for p in persoane or [] for x in _fd(p).split()}
    # nume = cuvintele cu majuscula din titlu (nu la inceput de propozitie) + orice cuvant din
    # titlu care e un nume in clip (cu majuscula in mijlocul frazei / in etichete) sau in lista;
    # asa „Maya a zis-o” e verificat si cand numele e primul cuvant
    nume_clip = {_fd(n) for n in _nume_proprii(text_clip)} | {
        x for e in etichete or [] for x in _fd(e).split() if len(x) > 2} | _mereu_mari(text_clip)
    candidati = list(_nume_proprii(text))
    for w in _cuvinte(text):
        curat = re.sub(r"^[^\w]+|[^\w]+$", "", w)
        if curat[:1].isupper() and curat not in candidati and not _comun(curat) and (
                _fd(curat) in permise or _fd(curat) in nume_clip or _pare_persoana(curat, text)):
            candidati.append(curat)
    for nume in candidati:
        n = _fd(nume)
        if n not in s_fd.split():
            return False, f"nume („{nume}”) care nu reiese din clip"
        # nume din clip (cu majuscula in mijlocul frazei sau in etichete) sau folosit ca persoana:
        # doar daca e in lista utilizatorului. Regula e stricta: uneori respinge si un loc
        # („Dubai”), dar nu lasa sa treaca un om numit fara acord.
        if n not in permise and (n in nume_clip or _pare_persoana(nume, text)):
            return False, f"nume („{nume}”) care nu e în lista ta de persoane"
    for nume in nume_folosite or []:          # persoanele pe care AI-ul spune ca le-a numit
        parti_nume = _fd(nume).split()
        if not parti_nume:
            continue
        if not set(parti_nume) & permise:
            return False, f"nume („{nume}”) care nu e în lista ta de persoane"
        if not set(parti_nume) & set(s_fd.split()):
            return False, f"nume („{nume}”) care nu reiese din text sau din etichete"
    relatii_clip = {_relatie(w) for w in s_cuv} - {None}
    for w in t_fd:
        r = _relatie(w)
        if r is not None and r not in relatii_clip:
            return False, f"relație („{w}”) care nu apare în clip"
    return True, ""


def _pare_persoana(nume: str, titlu: str) -> bool:
    """Un nume propriu din titlu e tratat ca persoana daca nu e un loc/brand evident. Fara o lista
    de persoane nu putem sti; cu lista, orice nume propriu care nu e in ea si e urmat/precedat de
    un verb de persoana (zice, a zis, face, plange...) e respins. Restul (Dubai, TikTok) trece."""
    t = _fd(titlu)
    n = _fd(nume)
    return bool(re.search(rf"\b{n}\b\s+(a |i |ii |o |l |le |)?(zis|zice|spune|face|facut|plange|"
                          rf"rade|vrea|stie|iubeste|urla|tipa|recunoaste|minte)|"
                          rf"(lui|cu|si|de la|pe) {n}\b", t))


# ------------------------------------------------------------------------------------------
def prompt_variante(text_clip: str, persoane: list, limba: str, motiv: str = "") -> str:
    lista = ", ".join(p for p in persoane if p) or "(nicio persoană în listă)"
    return (
        "Ești creator de TikTok din România (public sub 25 de ani). Mai jos ai 4 cadre dintr-un "
        "clip, în ordine (primul = primul cadru), și textul spus în clip. Scrie titlul de pe "
        "video (textul care stă deasupra) în 5 variante, câte una în fiecare stil:\n"
        + "\n".join(f"- {k}: {v}" for k, v in STILURI.items()) + "\n"
        "REGULI:\n"
        f"- maxim {MAX_CUVINTE} cuvinte, în limba clipului ({limba}); sună ca un om pe TikTok, nu "
        "ca o reclamă; fără majuscule forțate; 0-2 emoji doar dacă se potrivesc;\n"
        "- NU dezvălui finalul sau poanta; stârnește curiozitatea;\n"
        "- NU inventa: cifrele, sumele, citatele, faptele și relațiile dintre oameni trebuie să "
        "reiasă din text sau din ce se vede în cadre;\n"
        "- NU identifica oamenii după față. Folosești un nume DOAR dacă e în lista de persoane "
        "de mai jos ȘI apare în text sau într-o etichetă scrisă vizibil în cadru (subtitrare de "
        "emisiune, nume pe ecran). Altfel scrii „el”, „ea”, „tipul ăsta”;\n"
        "- `etichete_vizibile` = textele scrise pe care le vezi în cadre (nume, titluri de "
        "emisiune), copiate exact; listă goală dacă nu sunt.\n"
        f"PERSOANE PERMISE: {lista}\n"
        + (f"De ce a fost ales clipul: {motiv[:200]}\n" if motiv else "")
        + f"TEXTUL CLIPULUI:\n{text_clip[:4000]}")


def prompt_alegere(variante: list, text_clip: str, persoane: list, etichete: list) -> str:
    return (
        "Verifici titluri pentru un clip TikTok. Pentru FIECARE variantă spune dacă e ok. "
        "Respinge (ok=false) orice variantă care: inventează fapte, citate, sume sau relații "
        "despre oameni reali care nu reies din textul clipului sau din etichetele vizibile; "
        "folosește un nume care nu e în lista de persoane permise; dă finalul clipului; "
        f"are peste {MAX_CUVINTE} cuvinte; sună a reclamă. Apoi alege (`alegere` = index) "
        "varianta acceptată care ar opri cel mai bine un tânăr din România din scroll.\n"
        f"PERSOANE PERMISE: {', '.join(persoane) or '(niciuna)'}\n"
        f"ETICHETE VIZIBILE ÎN CADRE: {', '.join(etichete) or '(niciuna)'}\n"
        "VARIANTE:\n" + "\n".join(f"{i}. [{v['stil']}] {v['text']}" for i, v in enumerate(variante))
        + f"\n\nTEXTUL CLIPULUI:\n{text_clip[:4000]}")


def genereaza(cadre_jpeg: list, text_clip: str, persoane=(), limba: str = "ro",
              motiv: str = "") -> dict:
    """{"variante": [{text, stil, ok, motiv}], "ales": index|None, "etichete": [...]}
    Ridica gemini.EroareGemini daca Gemini nu poate (apelantul pastreaza titlul local)."""
    persoane = [str(p).strip() for p in persoane or [] if str(p).strip()]
    parti = [gemini.parte_imagine(j) for j in cadre_jpeg[:4]]
    parti.append(prompt_variante(text_clip, persoane, limba, motiv))
    gandire = gemini.setari().get("gandire") or ""   # „minimal”: ~2 s in loc de 30-100 s
    r = gemini.cheama_json(parti, SCHEMA_VARIANTE, eticheta="titlu: 5 variante", temperatura=0.9,
                           gandire=gandire)
    model = gemini.ultimul_model
    etichete = [str(x).strip() for x in (r or {}).get("etichete_vizibile") or [] if str(x).strip()][:12]
    variante = []
    for v in (r or {}).get("variante") or []:
        text = " ".join(str((v or {}).get("text") or "").split()).strip(" \"'")
        if not text or any(x["text"].lower() == text.lower() for x in variante):
            continue
        stil = (v or {}).get("stil") if (v or {}).get("stil") in STILURI else "altul"
        variante.append({"text": text[:120], "stil": stil,
                         "nume": [str(x) for x in (v or {}).get("nume_folosite") or []][:4]})
    if not variante:
        raise gemini.EroareGemini("eroare", "Gemini nu a scris variante de titlu")
    for v in variante:
        ok, de_ce = verifica(v["text"], text_clip, persoane, etichete, v.pop("nume", []))
        v["ok"], v["motiv"] = ok, de_ce
    ales = None
    model_verificare = ""
    try:
        a = gemini.cheama_json([prompt_alegere(variante, text_clip, persoane, etichete)],
                               SCHEMA_ALEGERE, eticheta="titlu: verificare", temperatura=0.1,
                               gandire=gandire)
        model_verificare = gemini.ultimul_model
        for x in (a or {}).get("verdicte") or []:
            i = x.get("index")
            if isinstance(i, int) and 0 <= i < len(variante) and x.get("ok") is False:
                variante[i]["ok"] = False
                variante[i]["motiv"] = variante[i]["motiv"] or str(x.get("motiv") or "respins de verificare")[:120]
        i = (a or {}).get("alegere")
        if isinstance(i, int) and 0 <= i < len(variante) and variante[i]["ok"]:
            ales = i
    except gemini.EroareGemini:
        pass                       # fara a doua trecere: ramane verificarea din cod
    if ales is None:
        ales = next((i for i, v in enumerate(variante) if v["ok"]), None)
    return {"variante": variante, "ales": ales, "etichete": etichete, "model": model,
            "model_verificare": model_verificare}
