"""Scor de RETENTIE pentru publicul tanar din Romania (sub 25 de ani, care da scroll).

Nu judeca doar inceputul: cauta pe TOT clipul ce tine omul pana la final, ca un marketer:
- barfa / "ceai" despre alti oameni si influenceri (romanii o adora: NU se penalizeaza);
- momente picante, flirt, obraznicii, petrecere;
- drama: cearta, jigniri, gelozie, tradare;
- soc / miza: reactii puternice, premii, bani, surprize;
- umor;
- bucle deschise: o intrebare sau o promisiune care te face sa astepti raspunsul;
- limbajul si temele lor (frate, sincer, red flag, scoala, parinti, telefon).
Plus structura: daca inceputul, mijlocul si finalul au fiecare ceva (nu se "stinge" la mijloc)
si daca are un final cu poanta / reactie.
Totul e local, pe text; vocea si imaginea se adauga separat (analiza_wow)."""
import re

from .lexicon import curat

# radacini fara diacritice (se potrivesc la inceput de cuvant) si expresii (in text)
CATEGORII_RO = {
    "barfa": (
        "barf", "zvon", "auzi", "auzit", "vorbit", "vorbeste", "vorbea", "vorbesc", "a zis", "zicea",
        "a spus", "spunea", "povest", "fals", "fake", "prefacut", "invidi", "se da ", "se crede",
        "fost", "fosta", "despart", "impac", "influencer", "tiktoker", "vlog", "vedet", "celebr",
        "faim", "pe la spate", "intre noi", "sa nu zici", "nu spune", "ce parere ai", "ce-ai vorbit",
        "ai auzit", "stii ce", "ce a zis", "a zis ca", "mi-a zis", "cica", "parca",
    ),
    "picant": (
        "iubit", "iubir", "iubes", "sarut", "pup", "cupl", "crush", "imi place de", "ii place de",
        "frumoas", "sexy", "fierbinte", "corpul", "fundul", "buze", "sanii", "tate", "dezbrac",
        "goal", "pat ", "in pat", "intim", "sex", "virgin", "excit", "atract", "atrag", "seduc",
        "flirt", "agat", "s-a combinat", "amant", "insel", "prima noapte", "intalnire",
        "nunt", "casator", "gravid", "chilot", "sutien", "lenjerie", "bikini", "masaj",
        "te vreau", "dormit cu", "doarme cu", "perver", "rusin", "jenant", "obraznic",
        "petrecer", "beat", "beata", "baut", "shot", "alcool", "vodc", "tequil", "club",
    ),
    "drama": (
        "cearta", "certa", "certat", "urla", "tipa", "jign", "nesimt", "prost", "proast", "idiot",
        "tampit", "ratat", "penibil", "taci", "lasa-ma", "minti", "mincinos", "mincinoas", "tradat",
        "trada", "supar", "plang", "plans", "nervos", "nervi", "enerv", "scandal", "urasc", "ura ",
        "bataie", "lovit", "injur", "umil", "ofens", "razbun", "amenint", "gelos", "geloas",
        "nu ma intereseaza", "dat afara", "elimin", "nu te mai", "cum iti permiti",
        "pula", "pizd", "futu", "muie", "cacat", "rahat", "curv", "dracu",
    ),
    "soc": (
        "doamne", "uau", "wow", "vai", "aoleu", "incredibil", "felicit", "bravo", "socat",
        "nebun", "nu pot sa cred", "ce tare", "pe bune", "serios", "castig", "premi", "masin",
        "bani", "euro", "lei", "milio", "concurs", "pariu", "provoc", "cadou", "pierd", "recompens",
        "secret", "adevar", "niciodat", "imposibil",
    ),
    "poveste": (
        "copilari", "demisol", "sarac", "greu", "fric", "singur", "faliment", "pierdut", "realizat",
        "reusit", "mi-am schimbat", "mi-a schimbat", "depresi", "boal", "spital", "murit", "moart",
        "accident", "abandon", "am crescut", "am plecat de acasa", "datori", "am muncit",
    ),
    "amuzant": (
        "haha", "hihi", "glum", "mor de ras", "ma prapadesc", "comic", "amuzant", "haios",
        "caraghios", "ras ", "rad ", "razi",
    ),
    "bucla": (
        "stai sa vezi", "ghici", "nu o sa crezi", "n-o sa crezi", "sa-ti zic", "sa-ti spun",
        "va spun", "recunoaste", "spune sincer", "ce crezi", "de ce", "cine e", "cine a",
        "ce-ai vorbit", "adevarul e", "stai putin", "ce s-a intamplat",
    ),
    "relatabil": (
        "frate", "bro", "sincer", "cringe", "red flag", "toxic", "vibe", "ghost", "flex", "nasol",
        "smecher", "boss", "liceu", "scoal", "parint", "mama", "tata", "profesor", "salariu",
        "telefon", "tiktok", "insta", "story", "mesaj", "block", "unfollow", "seen",
    ),
}
CATEGORII_EN = {
    "barfa": ("gossip", "rumor", "heard", "she said", "he said", "fake", "ex ", "influencer",
              "behind her back", "behind his back", "tea", "drama"),
    "picant": ("kiss", "crush", "date ", "sexy", "hot", "bed", "naked", "flirt", "cheat",
               "hookup", "girlfriend", "boyfriend", "party", "drunk", "shot"),
    "drama": ("fight", "argue", "yell", "scream", "liar", "stupid", "idiot", "hate", "betray",
              "angry", "cry", "fuck", "shit", "bitch", "how dare"),
    "soc": ("oh my", "wow", "omg", "no way", "insane", "unbelievable", "won", "prize", "money",
            "million", "secret", "never"),
    "poveste": ("childhood", "broke", "poor", "lost", "hospital", "died", "accident", "depress",
                "changed my life", "grew up", "quit"),
    "amuzant": ("haha", "lol", "joke", "funny", "hilarious"),
    "bucla": ("wait for it", "guess", "you won't believe", "let me tell you", "why", "who"),
    "relatabil": ("bro", "honestly", "cringe", "red flag", "toxic", "vibe", "school", "parents"),
}
# indemnuri si regulamente de concurs: nu tin pe nimeni pana la final
INDEMN = ("hashtag", "aboneaz", "abonat", "posteaz", "postat", "like", "link", "descriere",
          "comentari", "urmariti", "distribui", "regulament", "subscribe", "follow", "comment")
ETICHETE = {
    "barfa": "🍵 Bârfă", "picant": "🌶️ Picant", "drama": "🔥 Dramă", "soc": "🤯 Șoc/miză", "poveste": "💔 Poveste",
    "amuzant": "😂 Amuzant", "bucla": "🧲 Curiozitate", "relatabil": "🙋 Pe limba lor",
}
# cat valoreaza o "lovitura" si cat poate aduce maxim fiecare categorie (in punctele de continut)
PONDERI = {"barfa": (4.5, 18), "picant": (6.0, 24), "drama": (5.0, 20), "soc": (5.0, 18),
           "amuzant": (4.0, 12), "poveste": (5.0, 18), "bucla": (5.0, 10), "relatabil": (2.5, 8)}
NU_NUME = {"doamne", "dumnezeu", "da", "nu", "ok", "hai", "deci", "si", "eu", "tu", "el", "ea"}


def _loviri(text: str, radacini: tuple) -> int:
    """De cate ori apar radacinile in text (cuvant care incepe cu radacina / expresie)."""
    return sum(len(re.findall(r"(?<![\w-])" + re.escape(r), text)) for r in radacini)


def _nume_proprii(cuvinte: list) -> int:
    """Nume de oameni pomenite (majuscula in mijlocul frazei): semn clar de barfa."""
    n = 0
    for k in range(1, len(cuvinte)):
        t, prev = cuvinte[k]["t"], cuvinte[k - 1]["t"]
        if t[:1].isupper() and not re.search(r"[.!?]$", prev) and curat(t) not in NU_NUME:
            n += 1
    return n


def analizeaza(cuvinte: list, limba: str = "ro") -> dict:
    """{hook, continut, retentie, categorii, etichete, motive} pentru cuvintele unui clip."""
    if not cuvinte:
        return {"hook": 30, "continut": 30, "retentie": 30, "categorii": {}, "etichete": [],
                "motive": []}
    lb = (limba or "ro").split("-")[0]
    cat_rad = CATEGORII_RO if lb == "ro" else CATEGORII_EN
    t0, t1 = cuvinte[0]["s"], cuvinte[-1]["e"]
    dur = max(t1 - t0, 1.0)
    raw = [w["t"] for w in cuvinte]
    text = " " + " ".join(curat(w) for w in raw) + " "

    loviri = {k: _loviri(text, r) for k, r in cat_rad.items()}
    nume = _nume_proprii(cuvinte) if lb == "ro" else 0
    loviri["barfa"] += min(nume, 4)
    indemn = _loviri(text, INDEMN) >= 2
    if indemn:
        loviri["soc"] = 0   # "premiul" unui concurs de postari e reclama, nu miza

    # --- HOOK: primele ~3 secunde / 12 cuvinte, dar pe orice tip de carlig ---
    inceput = [w for w in cuvinte if w["s"] < t0 + 3.2][:14] or cuvinte[:12]
    text_inc = " " + " ".join(curat(w["t"]) for w in inceput) + " "
    cat_inc = [k for k, r in cat_rad.items() if k != "relatabil" and _loviri(text_inc, r)]
    hook = 44.0 + min(30.0, 11.0 * len(cat_inc))
    prima = " ".join(w["t"] for w in inceput)
    if re.search(r"[!?]", prima):
        hook += 8.0                                    # exclamatie sau intrebare: deschide ceva
    if lb == "ro" and _nume_proprii(inceput):
        hook += 6.0                                    # "Ce-ai vorbit cu Otilia?"
    if curat(raw[0]) in ("si", "deci", "pai", "iar", "and", "so", "well"):
        hook -= 8.0
    if indemn:
        hook -= 10.0
    if inceput[0]["s"] - t0 > 1.2:
        hook -= 6.0

    # --- CONTINUT: cat de "gustos" e tot clipul ---
    continut = 36.0
    for k, (pe_lovitura, maxim) in PONDERI.items():
        continut += min(maxim, pe_lovitura * loviri.get(k, 0))
    if indemn:
        continut -= 22.0

    # --- RETENTIE: are ceva inceputul, mijlocul si finalul? se termina cu poanta/reactie? ---
    def intensitate(a: float, b: float) -> int:
        bucata = [w for w in cuvinte if a <= w["s"] < b]
        if not bucata:
            return 0
        tx = " " + " ".join(curat(w["t"]) for w in bucata) + " "
        n = sum(_loviri(tx, r) for k, r in cat_rad.items() if k != "relatabil")
        n += sum(1 for w in bucata if re.search(r"[!?]$", w["t"]))
        n += sum(1 for w in bucata[1:] if w.get("v"))          # replica noua = ping-pong
        return n

    treimi = [intensitate(t0 + dur * i / 3, t0 + dur * (i + 1) / 3 + (0.01 if i == 2 else 0))
              for i in range(3)]
    retentie = 50.0 + 6.0 * min(sum(treimi), 6)
    if all(treimi):
        retentie += 12.0
    if treimi[1] == 0:
        retentie -= 14.0                                # se stinge la mijloc
    final = " ".join(raw[-8:])
    text_fin = " " + " ".join(curat(w) for w in raw[-8:]) + " "
    if re.search(r"[!]", final) or any(_loviri(text_fin, cat_rad[k])
                                       for k in ("drama", "amuzant", "picant", "soc", "poveste")):
        retentie += 10.0                                # final cu poanta / reactie
    goluri = sum(max(0.0, cuvinte[i + 1]["s"] - cuvinte[i]["e"] - 0.6)
                 for i in range(len(cuvinte) - 1))
    if goluri / dur > 0.25:
        retentie -= 12.0                                # multa liniste: degetul trece mai departe

    etichete = [ETICHETE[k] for k in ("picant", "drama", "barfa", "soc", "poveste", "amuzant", "bucla")
                if loviri.get(k, 0) >= (1 if k in ("picant", "bucla", "amuzant") else 2)]
    if all(treimi) and retentie >= 75:
        etichete.append("📈 Ține până la final")
    motive = []
    if cat_inc:
        motive.append("început cu " + "/".join(ETICHETE[k].split(" ", 1)[1].lower()
                                               for k in cat_inc[:2]))
    top = sorted((k for k in PONDERI if loviri.get(k)), key=lambda k: -loviri[k])[:2]
    if top:
        motive.append(" și ".join(ETICHETE[k].split(" ", 1)[1].lower() for k in top) + " pe tot clipul")
    if all(treimi):
        motive.append("ritm până la final")
    lim = lambda x: int(round(min(max(x, 15.0), 99.0)))  # noqa: E731
    return {"hook": lim(hook), "continut": lim(continut), "retentie": lim(retentie),
            "categorii": {k: v for k, v in loviri.items() if v}, "etichete": etichete,
            "motive": motive, "indemn": indemn}
