"""Liste de cuvinte pe limbi si teme.

Fiecare intrare e o radacina comparata cu inceputul cuvantului (fara diacritice).
In engleza, unde radacinile scurte ar prinde cuvinte nevinovate ("ass" -> "assume"),
cuvintele se compara exact, iar "*" la final cere potrivire dupa prefix ("invest*").
Pentru alte limbi nu exista liste: botul se bazeaza pe Most replayed, volum si ritm."""
import re
import unicodedata

TOATE_FILTRELE = ("politic", "religie", "noroc", "reclama", "vulgar")
FILTRE_LIBER = ("politic", "religie", "noroc", "reclama")   # vulgarul doar se cenzureaza


def fara_diacritice(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower())
                   if unicodedata.category(c) != "Mn")


def curat(t: str) -> str:
    return fara_diacritice(re.sub(r"[^\w\s'-]", "", t)).replace("'", "")


def radacini(text: str, prefix: bool = True) -> list:
    """[(radacina, prefix)]"""
    rezultat = []
    for x in text.split():
        x = fara_diacritice(x)
        rezultat.append((x.rstrip("*"), prefix or x.endswith("*")))
    return rezultat


def potrivire(cuvant: str, lista: list) -> bool:
    return any(cuvant.startswith(r) if p else cuvant == r for r, p in lista)


def _en(text: str) -> list:
    return radacini(text, prefix=False)


RO_BUSINESS = radacini("""imobiliar apartament casa case chirie chiri investit investe investi
    bani euro afacer business antreprenor firm compani angaj salari vis munc mentalit risc
    esec reusit succes libertat credit banc proprietat teren dezvolt client vanz vand cumpar
    profit castig pierd capital clad bloc constru""")
RO_GAMING = radacini("""joc jocu jocur gta masin politi politai urmar misiun harta gameplay
    stream chat nivel castig pierd arm impusc condu accident jefu jaf banc bani bossul boss
    nebun incredibil frate bro""")
RO_SPORT = radacini("""meci gol fotbal echip antrenor jucator campion titlu victori infrang
    finala sala antrenament minge""")

EN_BUSINESS = _en("""business money invest* million* billion* compan* startup* entrepreneur*
    rich wealth* profit* sale sales client* customer* estate propert* rent mortgage stock*
    crypto bank* salary career* success* successful fail* risk* deal* brand* market*
    hustle grind""")
EN_GAMING = _en("""game* gaming play* player* gta vi six car cars police cop cops chase*
    wanted star* mission* map drive* driving crash* gun* shoot* boss level* win* won lose
    lost kill* dead die died respawn heist rob* robbery jail cash money bank vice leonida
    lucia jason npc* graphic* realistic insane crazy wild chat stream* speed""")
EN_SPORT = _en("""goal* match* football soccer basketball nba team* coach* champion*
    trophy final* score* ball training gym ronaldo messi""")

LEX = {
    "ro": {
        "teme": {"business": RO_BUSINESS, "gaming": RO_GAMING,
                 "sport": RO_SPORT, "general": RO_BUSINESS},
        "puternic": radacini("""niciodata mereu cel cea secret greseal trebuie problem adevar
            nimeni toti singur diferent motiv important regul sfat lectie"""),
        "conectori": radacini("si deci da pai adica ca iar dar ok bine exact mhm aha"),
        "umplutura": radacini("aa aaa aaaa ee eee mm mmm deci adica practic gen"),
        "interzis": {
            "politic": radacini("politic partid alegeri guvern presedint parlament psd pnl usr "
                                "aur ministr primar senator deputat vot votez"),
            "religie": radacini("dumnezeu biseric credinta preot rugaciun religi sfant isus"),
            "noroc": radacini("pariu pariuri cazino casino pacanel loto ruleta betting"),
            "reclama": radacini("sponsor reducere promo cupon abonati abonea link"),
            "vulgar": radacini("pula pizd futu fut muie cacat rahat curv dracu"),
        },
    },
    "en": {
        "teme": {"business": EN_BUSINESS, "gaming": EN_GAMING, "sport": EN_SPORT,
                 "general": EN_BUSINESS},
        "puternic": _en("""never always nobody everyone everybody secret truth mistake must
            why how biggest best worst craziest insane crazy literally wait bro yo look listen
            chat what"""),
        "conectori": _en("and so but because like um uh yeah okay ok well also then or"),
        "umplutura": _en("um uh uhm erm hmm mhm mm"),
        "interzis": {
            "politic": _en("""politic* election* trump biden kamala harris democrat* republican*
                congress senate senator* vote voting"""),
            "religie": _en("""church bible pray praying prayer religion religious priest pastor
                allah quran"""),
            "noroc": _en("casino* gambl* betting roobet slots poker lottery"),
            "reclama": _en("sponsor* promo discount coupon merch giveaway"),
            "vulgar": _en("""fuck* motherfuck* shit* bullshit bitch* nigga* nigger* cunt*
                dick dicks pussy pussies ass asshole* hoe hoes whore* cock"""),
        },
    },
}
GOL = {"teme": {}, "puternic": [], "conectori": [], "umplutura": [],
       "interzis": {k: [] for k in TOATE_FILTRELE}}


def pentru(limba: str) -> dict:
    return LEX.get((limba or "").split("-")[0], GOL)


def tema(limba: str, nume: str) -> list:
    return pentru(limba)["teme"].get(nume or "general", [])


def exclus(tokens: list, limba: str, exclude=TOATE_FILTRELE):
    """Primul filtru incalcat (de ex. "politic") sau None."""
    interzis = pentru(limba)["interzis"]
    for motiv in exclude:
        lista = interzis.get(motiv) or []
        if any(potrivire(t, lista) for t in tokens if t):
            return motiv
    return None


def cenzureaza(text: str, limba: str) -> str:
    """'shit' -> 's***', pastrand punctuatia."""
    lista = pentru(limba)["interzis"].get("vulgar") or []

    def inlocuieste(m):
        cuv = m.group(0)
        return cuv[0] + "*" * (len(cuv) - 1) if potrivire(curat(cuv), lista) else cuv
    return re.sub(r"[\w']+", inlocuieste, text)


CUVINTE_TEMA = {
    "gaming": ("gaming", "gameplay", "gta", "minecraft", "fortnite", "valorant", "roblox",
               "fifa", "call of duty", "warzone", "cs2", "counter-strike", "league of legends",
               "elden ring", "speedrun", "twitch", "kick"),
    "sport": ("football", "soccer", "nba", "ufc", "fotbal", "meci", "goal"),
    "business": ("podcast", "business", "money", "invest", "entrepreneur", "afaceri", "bani",
                 "antreprenor", "imobiliare", "investitii", "succes"),
}


def detecteaza_tema(titlu: str = "", categorii=(), taguri=()) -> str:
    text = " ".join([titlu or "", *categorii, *taguri]).lower()
    if "Gaming" in categorii:
        return "gaming"
    for nume in ("gaming", "sport", "business"):
        if any(re.search(rf"\b{re.escape(c)}", text) for c in CUVINTE_TEMA[nume]):
            return nume
    return "general"
