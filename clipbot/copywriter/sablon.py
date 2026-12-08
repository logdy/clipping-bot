"""Descriere din fraza reala de la inceputul clipului + hashtaguri pe tema, in limba
videoului. Nu inventeaza nimic (fara declaratii sau titluri inselatoare)."""
import re

from ..editor.lexicon import (EN_BUSINESS, EN_GAMING, EN_SPORT, RO_GAMING, TOATE_FILTRELE,
                              cenzureaza, curat, exclus, potrivire, radacini)

_EN = lambda text: radacini(text, prefix=False)  # noqa: E731

# (nume, radacini, hashtaguri, pondere): temele campaniei au prioritate
TEME = {
    "ro": [
        ("imobiliare", radacini("imobiliar apartament chirie chiri casa case teren proprietat "
                                "bloc constru dezvoltator"), ["#imobiliare", "#investitii"], 1.5),
        ("afaceri", radacini("afacer business antreprenor firm compani client profit vanz"),
         ["#antreprenoriat", "#business"], 1.5),
        ("bani", radacini("bani euro salari credit banc investi castig"),
         ["#bani", "#educatiefinanciara"], 1.0),
        ("mentalitate", radacini("vis succes munc mentalit risc esec libertat disciplin reusit "
                                 "lecti viat bucur invat greu oameni"),
         ["#mentalitate", "#motivatie"], 1.2),
        ("fitness", radacini("sala antrenament muschi greutat kg bara piept spate brat forta "
                             "sport fizic serie repetari alerg proteina"),
         ["#sala", "#fitnessromania", "#antrenament"], 1.4),
        ("auto", radacini("masin motor moto cai viteza condus volan bmw audi mercedes "
                          "evacuare turatii"),
         ["#masini", "#autoromania"], 1.3),
        ("poveste", radacini("mama tata copil demisol sarac plans singur amintir adevar "
                             "schimbat povest"),
         ["#povestedeviață", "#autentic"], 1.1),
        ("familie", radacini("copii copil parint famili educati"),
         ["#parenting", "#educatie"], 0.5),
        ("gaming", RO_GAMING, ["#gaming", "#gamerromania"], 1.2),
    ],
    "en": [
        ("gaming", EN_GAMING, ["#gaming", "#gamer"], 1.3),
        ("business", EN_BUSINESS, ["#business", "#entrepreneur"], 1.3),
        ("mindset", _EN("dream* success* work* discipline mindset motivat* life lesson* "
                        "learn* goal* hard"), ["#mindset", "#motivation"], 1.0),
        ("fitness", _EN("gym workout muscle* bench weight* squat* lift* physique training "
                        "strong* rep reps"), ["#gym", "#fitness", "#workout"], 1.3),
        ("cars", _EN("car cars bike engine turbo speed drive* exhaust supercar"),
         ["#cars", "#motorsport"], 1.2),
        ("funny", _EN("funny laugh* lol lmao hilarious joke* bro"), ["#funny", "#comedy"], 0.8),
        ("sport", EN_SPORT, ["#sports", "#football"], 1.0),
    ],
}
GENERALE = {"ro": ["#fyp", "#pentrutine", "#viral"], "en": ["#fyp", "#foryou", "#viral"]}
PODCAST = {"ro": "#podcast", "en": "#podcast"}
FRANCIZE = [  # (regex in titlu, hashtaguri)
    (r"\bgta\s*(6|vi)\b|grand theft auto (6|vi)\b", ["#gta6", "#gtavi"]),
    (r"\bgta\s*(5|v)\b|\bgta\s*rp\b", ["#gta5", "#gtarp"]),
    (r"\bminecraft\b", ["#minecraft"]), (r"\bfortnite\b", ["#fortnite"]),
    (r"\bvalorant\b", ["#valorant"]), (r"\broblox\b", ["#roblox"]),
    (r"\b(ea fc|fifa)\b", ["#eafc", "#fifa"]), (r"\bwarzone|call of duty\b", ["#warzone"]),
    (r"\bcs2|counter.?strike\b", ["#cs2"]), (r"\bleague of legends\b", ["#leagueoflegends"]),
]
ICON = {"gaming": "🎮", "sport": "⚽", "business": "🎙️", "general": "🎬"}
MAX_HASHTAGURI = 5      # TikTok accepta cel mult 5 hashtaguri pe postare
INTREBARI = {"ro": ["Tu ce-ai fi făcut?", "Cine are dreptate aici?", "Voi ce ziceți?"],
             "en": ["What would you have done?", "Who's right here?", "Thoughts?"]}


def _tag(text: str) -> str:
    t = re.sub(r"[^\w]", "", curat(text or ""))
    return f"#{t}" if 3 <= len(t) <= 24 else ""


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


def _limba(m: dict) -> str:
    lb = (m.get("limba_detectata") or m.get("limba") or "ro").split("-")[0]
    return "ro" if lb == "auto" else lb


def hashtaguri(text: str, obligatorii: list, m: dict = None, maxim: int = MAX_HASHTAGURI) -> list:
    m = m or {}
    limba = _limba(m)
    tokens = [curat(x) for x in text.split()]
    liber = m.get("platforma") == "liber"
    scoruri = []
    for nume, rad, tags, pondere in TEME.get(limba, []):
        # la material liber, "gaming" doar daca videoul chiar e de gaming: radacinile lui
        # (frate, bani, masin, castig...) apar in orice conversatie si dadeau #gaming la reality
        if liber and nume == "gaming" and m.get("tema") != "gaming":
            continue
        potrivite = [t for t in tokens if t and potrivire(t, rad)]
        # o tema conteaza doar cu cel putin 2 cuvinte diferite din ea ("casa" singur nu
        # inseamna #imobiliare)
        if len(set(potrivite)) >= 2:
            scoruri.append((len(potrivite) * pondere, tags))
    scoruri.sort(key=lambda x: -x[0])
    rezultat = []
    if liber:
        titlu = (m.get("titlu") or "").lower()
        for regex, tags in FRANCIZE:
            if re.search(regex, titlu):
                rezultat += tags
        rezultat.append(_tag(m.get("canal")))
        if m.get("tema") == "gaming":
            rezultat.append("#gaming")
    for _, tags in scoruri[:1 if liber else 2]:
        rezultat += tags
    if liber:
        rezultat += [_tag(t) for t in (m.get("taguri") or [])[:6]
                     if " " not in t.strip() and not re.fullmatch(r"\d+", t.strip())][:1]
    elif limba in PODCAST:
        rezultat.append(PODCAST[limba])
    generale = GENERALE.get(limba, ["#fyp", "#viral"])[:2]

    def unice(lista):
        vazute, rez = set(), []
        for t in lista:
            if t and t.lower() not in vazute:
                vazute.add(t.lower())
                rez.append(t)
        return rez
    obligatorii = unice(obligatorii)
    loc = max(maxim - len(obligatorii) - len(generale), 0)
    rest = [t for t in unice(rezultat) if t.lower() not in {x.lower() for x in obligatorii}]
    return unice(obligatorii + rest[:loc] + generale)


def sursa_scurta(titlu: str) -> str:
    g = re.search(r"\bla (.+?)\s*:", titlu or "")
    return (g.group(1) if g else (titlu or "").split(":")[0]).strip()


def alege_hashtaguri(obligatorii, specifice=(), reguli=(), limba: str = "ro") -> list:
    """Cel mult MAX_HASHTAGURI: intai cele obligatorii din campanie (exact cum le-a scris
    utilizatorul, chiar daca sunt mai multe decat locurile), apoi cele despre clip (AI), apoi
    temele din reguli, iar cele generale (#fyp) doar daca mai e loc."""
    generale = {g.lower() for g in GENERALE.get(limba, []) + ["#fyp", "#viral", "#foryou"]}
    rez, vazute = [], set()

    def pune(t):
        cheie = curat(t or "").lower()
        if t and cheie and cheie not in vazute:
            vazute.add(cheie)
            rez.append(t if t.startswith("#") else "#" + t)
    for t in obligatorii or []:
        pune(t.strip())
    for t in list(specifice or []) + [x for x in reguli or [] if x.lower() not in generale] + \
            [x for x in reguli or [] if x.lower() in generale]:
        if len(rez) >= MAX_HASHTAGURI:
            break
        pune(t)
    return rez


def _doua_randuri(text: str, limba: str, cheie: str) -> list:
    """[rand de curiozitate, intrebare]: AI-ul local scrie uneori 3 randuri sau fara intrebare."""
    randuri = [" ".join(r.split()) for r in re.split(r"\n+", text or "") if r.strip()]
    intrebari = [r for r in randuri if r.endswith("?")]
    restul = [r for r in randuri if not r.endswith("?")]
    intrebare = intrebari[-1] if intrebari else ""
    if not intrebare:
        lista = INTREBARI.get(limba, INTREBARI["en"])
        intrebare = lista[sum(map(ord, cheie)) % len(lista)]
    primul = restul[0] if restul else (intrebari[0] if len(intrebari) > 1 else "")
    return [r for r in (primul, intrebare) if r]


def descriere(cuvinte: list, misiune: dict, titlu_sursa: str = "", meta_ai: dict = None) -> dict:
    """Descrierea de postare: 1 rand de curiozitate + 1 intrebare pentru comentarii, apoi cel mult
    5 hashtaguri (cele obligatorii din campanie primele). meta_ai = {descriere, hashtaguri} scrise
    de Gemini (descriere_ai) sau de AI-ul local (llm.titlu_descriere). Fara AI: primul rand e
    citatul de inceput al clipului."""
    limba = _limba(misiune)
    text = " ".join(w["t"] for w in cuvinte)
    hook = prima_fraza(cuvinte)
    cenzura = misiune.get("cenzura", misiune.get("platforma") == "liber")
    if cenzura:
        hook = cenzureaza(hook, limba)
    reguli = hashtaguri(text, [], misiune, maxim=20)
    citat = f"„{hook.rstrip('.')}”" if limba == "ro" else f"“{hook.rstrip('.')}”"
    specifice = []
    corp_ai = ((meta_ai or {}).get("descriere") or "").strip()
    if corp_ai:
        corp_ai = cenzureaza(corp_ai, limba) if cenzura else corp_ai
        from ..editor.llm import hashtag_curat
        specifice = [t for t in (hashtag_curat(x) for x in meta_ai.get("hashtaguri") or []) if t]
    linii = _doua_randuri(corp_ai, limba, text) if corp_ai else []
    if len(linii) < 2:                          # fara rand de curiozitate: citatul din clip
        linii = _doua_randuri(f"{citat}\n" + (linii[-1] if linii else ""), limba, text)
    tags = alege_hashtaguri(misiune.get("hashtaguri") or [], specifice, reguli, limba)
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
    tokens = [curat(x) for x in corp.split()]
    exclude = list(misiune.get("exclude") or TOATE_FILTRELE)
    if "vulgar" not in exclude:
        exclude.append("vulgar")          # in descriere nu lasam vulgaritati necenzurate
    motiv = exclus(tokens, _limba(misiune), exclude)
    if motiv:
        probleme.append(f"Cuvânt sensibil ({motiv}) în descriere.")
    if len(re.findall(r"(?<!\w)#\w+", corp)) > MAX_HASHTAGURI:
        probleme.append(f"Peste {MAX_HASHTAGURI} hashtaguri (TikTok acceptă cel mult {MAX_HASHTAGURI}).")
    if len(corp) > 2200:
        probleme.append("Descriere prea lungă.")
    return probleme
