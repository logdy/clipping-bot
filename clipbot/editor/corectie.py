"""Corectura din context a cuvintelor nesigure ("bine alb sau roșu" -> "vin alb sau roșu").

Whisper greseste mai ales cuvintele scurte, rostite repede sau peste alta voce: aude ceva
asemanator ("bine" in loc de "vin") si nu stie ce inseamna fraza. Cum ar face un corector
uman, in doi pasi:

1. AI-ul local (`llm`) citeste fraza cu cuvintele nesigure marcate, plus ce s-a spus inainte si
   dupa, si propune cateva variante care SUNA la fel si au sens in context.
2. Whisper asculta din nou bucata de sunet si noteaza fiecare varianta (cat de probabil e textul
   pe sunetul acela, "teacher forcing" prin `align`). AI-ul nu poate inventa cuvinte care nu se
   aud: o varianta trece doar daca se potriveste cu sunetul aproape la fel de bine ca textul
   initial (`marja`). Asa AI-ul decide sensul, iar urechea (Whisper) are drept de veto.

Totul e local, pe aceeasi placa: Whisper si AI-ul nu sunt niciodata incarcate deodata
(intai toate propunerile AI, apoi AI-ul se descarca si Whisper verifica)."""
import re

from .lexicon import fara_diacritice

PRAG = 0.6            # cuvintele sub aceasta incredere se verifica (ca in editor)
SFARSIT = re.compile(r"[.!?…]$")


def _norm(t: str) -> str:
    return re.sub(r"[^\w]", "", fara_diacritice(t or ""))


def fraze(cuvinte: list, pauza: float = 0.8, maxim: int = 30) -> list:
    """[(a, b)] indici inclusivi: fraze dupa punctuatie, pauze lungi sau lungime."""
    rez, a = [], 0
    for i, w in enumerate(cuvinte):
        ultim = i == len(cuvinte) - 1
        if (ultim or SFARSIT.search(w["t"]) or i - a + 1 >= maxim
                or cuvinte[i + 1]["s"] - w["e"] > pauza):
            rez.append((a, i))
            a = i + 1
    return rez


def de_verificat(cuvinte: list, prag: float = PRAG) -> list:
    """Frazele care au macar un cuvant nesigur (cu litere; "a", "-o" nu conteaza singure)."""
    return [(a, b) for a, b in fraze(cuvinte)
            if any(cuvinte[i].get("p", 1.0) < prag and len(_norm(cuvinte[i]["t"])) >= 2
                   for i in range(a, b + 1))]


def _text(cuvinte: list, a: int, b: int) -> str:
    return " ".join(w["t"] for w in cuvinte[a:b + 1])


SCHEMA = {"type": "object", "properties": {"variante": {"type": "array", "items": {"type": "string"}}},
          "required": ["variante"]}


def prompt(cuvinte: list, a: int, b: int, prag: float = PRAG, context: float = 20.0,
           subiect: str = "") -> str:
    """Fraza cu cuvintele nesigure intre [ ], plus ~`context` secunde inainte si dupa."""
    t0, t1 = cuvinte[a]["s"] - context, cuvinte[b]["e"] + context
    inainte = " ".join(w["t"] for w in cuvinte[:a] if w["s"] >= t0)
    dupa = " ".join(w["t"] for w in cuvinte[b + 1:] if w["e"] <= t1)
    marcat = " ".join(f"[{w['t']}]" if w.get("p", 1) < prag else w["t"] for w in cuvinte[a:b + 1])
    return (
        "Corectezi o transcriere automată în limba română. Cuvintele între [ ] au fost auzite "
        "nesigur și pot fi greșite: programul a scris un cuvânt care SUNĂ asemănător cu cel spus "
        "(ex.: «bine alb sau roșu» în loc de «vin alb sau roșu»).\n"
        + (f"Despre ce e materialul: {subiect}\n" if subiect else "")
        + f"Înainte: …{inainte[-600:]}\nFraza: {marcat}\nDupă: {dupa[:400]}…\n"
        "Scrie fraza din nou în până la 3 variante, cea mai probabilă prima. Schimbă DOAR "
        "cuvintele dintre [ ], cu cuvinte care sună asemănător și au sens în context; restul "
        "rămâne identic. Fără paranteze. Dacă fraza e deja corectă, scrie-o neschimbată.\n"
        'Răspuns JSON: {"variante": ["..."]}')


def variante_valide(original: list, variante, prag: float = PRAG) -> list:
    """Variantele care schimba doar zona nesigura (+/- un cuvant) si nu rescriu fraza.
    AI-ul mic mai "imbunatateste" si cuvinte sigure sau scurteaza fraza: acelea se arunca."""
    import difflib
    if not isinstance(variante, list):
        return []
    baza = [_norm(w["t"]) for w in original]
    nesigur = [w.get("p", 1) < prag for w in original]
    rez, vazute = [], {" ".join(baza)}
    for v in variante:
        if not isinstance(v, str) or not v.strip():
            continue
        v = re.sub(r"[\[\]]", "", v).strip()
        cuv = [_norm(x) for x in v.split()]
        cheie = " ".join(c for c in cuv if c)
        if cheie in vazute or not cheie:
            continue
        ok = True
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=baza, b=cuv, autojunk=False).get_opcodes():
            if op == "equal":
                continue
            zona = nesigur[max(i1 - 1, 0):min(i2 + 1, len(baza))]
            if not any(zona) or max(i2 - i1, j2 - j1) > 3:
                ok = False
                break
        if ok and abs(len(cuv) - len(baza)) <= 2:
            vazute.add(cheie)
            rez.append(v)
    return rez[:3]


class Ascultator:
    """Whisper ca "ureche": cat de bine se potriveste un text cu o bucata de sunet."""

    def __init__(self, model, limba: str = "ro"):
        from faster_whisper.tokenizer import Tokenizer
        self.model = model
        self.tok = Tokenizer(model.hf_tokenizer, model.model.is_multilingual, task="transcribe",
                             language=limba or "ro")

    def _encoder(self, audio):
        import numpy as np
        from faster_whisper.audio import pad_or_trim
        fe = self.model.feature_extractor
        audio = audio[: fe.n_samples]
        feat = fe(audio)
        cadre = min(feat.shape[-1], fe.nb_max_frames)
        feat = pad_or_trim(feat)
        return self.model.encode(np.ascontiguousarray(feat)), cadre

    def note(self, audio, texte: list) -> list:
        """Suma log-probabilitatilor fiecarui text (cat de "auzit" e) pe aceeasi bucata."""
        import math

        enc, cadre = self._encoder(audio)
        rez = []
        for text in texte:                     # pe rand: encoder-ul are lot 1
            jetoane = self.tok.encode(" " + text.strip())
            r = self.model.model.align(enc, self.tok.sot_sequence, [jetoane], cadre)[0]
            rez.append(sum(math.log(max(p, 1e-9)) for p in r.text_token_probs))
        return rez

    def cuvinte(self, audio, text: str, offset: float) -> list:
        """Cuvintele textului ales, cu timpi si incredere masurate pe sunet."""
        enc, cadre = self._encoder(audio)
        jetoane = self.tok.encode(" " + text.strip())
        gasite = self.model.find_alignment(self.tok, [jetoane], enc, cadre)[0]
        return [{"s": round(offset + float(w["start"]), 3), "e": round(offset + float(w["end"]), 3),
                 "t": w["word"].strip(), "p": round(float(w["probability"]), 3)}
                for w in gasite if w["word"].strip()]


def schimbari(original: str, varianta: str) -> int:
    """Cate cuvinte difera intre doua texte (inlocuite, scoase sau adaugate)."""
    import difflib
    a, b = [_norm(x) for x in original.split()], [_norm(x) for x in varianta.split()]
    return sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in
               difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes() if op != "equal")


def alege(note: list, marja: float, schimb: list = None) -> int:
    """Indicele variantei castigatoare: 0 = textul Whisper; o varianta AI castiga daca sunetul
    o accepta aproape la fel de bine: pierde cel mult `marja` (log-probabilitate) pentru fiecare
    cuvant schimbat. Intre variantele acceptate se alege cea mai buna pe sunet.
    Whisper prefera mereu propriul text (de aceea a ales-o), deci varianta AI pierde aproape
    mereu ceva; conteaza cat."""
    if len(note) < 2:
        return 0
    schimb = schimb or [1] * len(note)
    bune = [i for i in range(1, len(note)) if note[i] >= note[0] - marja * max(schimb[i], 1)]
    return max(bune, key=lambda i: note[i]) if bune else 0


def corecteaza(cuvinte: list, audio, whisper, propune, limba: str = "ro",
               prag: float = PRAG, marja: float = 2.0, sr: int = 16000, offset: float = 0.0,
               subiect: str = "", jurnal: list = None, dupa_ai=None) -> list:
    """Lista de cuvinte corectata. `audio` = sunetul (16 kHz, mono) care incepe la `offset`
    secunde; `propune(prompt) -> dict` = apelul AI (ex. llm.cheama_json cu SCHEMA).
    `whisper` = modelul faster-whisper, o functie care il incarca, sau direct un `Ascultator`.
    Pasul 1 (AI) se face pentru toate frazele, apoi `dupa_ai()` (descarca AI-ul din VRAM) si
    abia apoi pasul 2 (Whisper): nu stau amandoua pe placa video."""
    zone = de_verificat(cuvinte, prag)
    if not zone:
        return cuvinte
    propuneri = []
    for a, b in zone:
        r = propune(prompt(cuvinte, a, b, prag, subiect=subiect)) or {}
        propuneri.append(variante_valide(cuvinte[a:b + 1], r.get("variante"), prag))
    if dupa_ai:
        dupa_ai()
    urechea = whisper if hasattr(whisper, "note") else None
    rez, ultim = [], 0
    for (a, b), var in zip(zone, propuneri):
        if not var:
            continue
        if urechea is None:
            urechea = Ascultator(whisper() if callable(whisper) else whisper, limba)
        t0 = max(cuvinte[a]["s"] - 0.3, offset, (cuvinte[a - 1]["e"] if a else offset))
        t1 = cuvinte[b]["e"] + 0.3
        if b + 1 < len(cuvinte):
            t1 = min(t1, max(cuvinte[b + 1]["s"], cuvinte[b]["e"]))
        bucata = audio[int((t0 - offset) * sr):int((t1 - offset) * sr)]
        if len(bucata) < sr * 0.3 or t1 - t0 > 29:
            continue
        original = _text(cuvinte, a, b)
        note = urechea.note(bucata, [original] + var)
        i = alege(note, marja, [0] + [schimbari(original, v) for v in var])
        if jurnal is not None:
            jurnal.append({"original": original, "variante": var, "note": [round(n, 2) for n in note],
                           "ales": i})
        if i == 0:
            continue
        noi = urechea.cuvinte(bucata, var[i - 1], t0)
        if not noi:
            continue
        rez += cuvinte[ultim:a] + noi
        ultim = b + 1
    return rez + cuvinte[ultim:] if rez else cuvinte
