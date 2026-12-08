"""Descrierea de postare scrisa de Gemini: un rand care starneste curiozitatea (fara sa dea
finalul) + o intrebare pentru comentarii + hashtaguri despre clip. Aceeasi verificare ca la
titlul hook: nimic din descriere nu are voie sa nu reiasa din clip (cifre, sume, citate,
relatii, nume care nu sunt in lista utilizatorului). Fara Gemini: AI-ul local (llm.titlu_descriere)."""
import re

from . import gemini, llm, titlu_hook

MAX_CUVINTE_RAND = 25

SCHEMA = {"type": "object", "properties": {
    "curiozitate": {"type": "string"},
    "intrebare": {"type": "string"},
    "hashtaguri": {"type": "array", "items": {"type": "string"}},
}, "required": ["curiozitate", "intrebare", "hashtaguri"]}


def prompt(text: str, limba: str = "ro", motiv: str = "", persoane=(), titlu_sursa: str = "") -> str:
    return (
        "Scrii descrierea de postare pentru un clip vertical (TikTok/Reels/Shorts). Public: tineri "
        "din România sub 25 de ani care dau scroll. Scrie în limba clipului "
        f"({limba}), natural, ca un om, nu ca un rezumat.\n"
        '- "curiozitate": UN rând (max 20 de cuvinte) care face omul să vrea să vadă clipul până '
        "la capăt. NU dezvălui finalul, NU «X vorbește despre…». Cel mult 1 emoji.\n"
        '- "intrebare": O întrebare scurtă pentru comentarii, la care oricine are o părere '
        "(«tu ce-ai fi făcut?», «cine are dreptate?»).\n"
        '- "hashtaguri": 3 hashtaguri fără diacritice și fără spații, exact despre ce se întâmplă '
        "în clip (subiect, emisiune, temă). Fără #fyp/#viral.\n"
        "REGULI: doar ce reiese din text. Fără cifre, sume, citate sau relații (iubit, soție…) "
        "care nu sunt în text. Nu numi oameni"
        + (f" în afară de: {', '.join(persoane)} (și doar dacă apar în text)" if persoane else "")
        + ".\n"
        + (f"De ce e bun clipul: {motiv[:200]}\n" if motiv else "")
        + (f"Titlul videoului sursă (context): {titlu_sursa[:120]}\n" if titlu_sursa else "")
        + "\nTEXTUL CLIPULUI:\n" + text[:6000])


def _rand(t: str) -> str:
    t = re.sub(r"https?://\S+|www\.\S+", "", str(t or ""))
    t = re.sub(r"#\w+", "", t)                       # hashtagurile stau separat
    return " ".join(t.split()).strip()


def genereaza(text: str, limba: str = "ro", motiv: str = "", persoane=(),
              titlu_sursa: str = "") -> dict:
    """{descriere, hashtaguri, respins} sau EroareGemini. Un rand care nu trece verificarea se
    arunca (descrierea ramane fara el); daca nu ramane niciun rand, `descriere` = ""."""
    r = gemini.cheama_json([prompt(text, limba, motiv, persoane, titlu_sursa)], schema=SCHEMA,
                           eticheta="descriere", gandire=gemini.setari().get("gandire") or "")
    model = gemini.ultimul_model
    if not isinstance(r, dict):
        raise gemini.EroareGemini("eroare", "răspuns fără descriere")
    sursa = f"{text} {titlu_sursa}"
    linii, respins = [], []
    for cheie in ("curiozitate", "intrebare"):
        rand = llm.text_sigur(_rand(r.get(cheie)), sursa)
        ok, de_ce = titlu_hook.verifica(rand, text, persoane, max_cuvinte=MAX_CUVINTE_RAND) \
            if rand else (False, "gol sau cu cifre inventate")
        if ok:
            if cheie == "intrebare" and not rand.endswith("?"):
                rand = rand.rstrip(".!… ") + "?"
            linii.append(rand)
        else:
            respins.append(f"{cheie}: {de_ce}")
    tags = []
    permise = {titlu_hook._fd(x) for p in persoane or [] for x in p.split()}
    nume_clip = {titlu_hook._fd(n) for n in titlu_hook._nume_proprii(text)}
    for t in r.get("hashtaguri") or []:
        t = llm.hashtag_curat(t)
        cheie = titlu_hook._fd(t.lstrip("#")) if t else ""
        if cheie in nume_clip and cheie not in permise:   # #Andrei: om din clip, nu e in lista
            respins.append(f"hashtag {t}: nume care nu e în lista ta")
            continue
        if t and t.lower() not in {x.lower() for x in tags}:
            tags.append(t)
    return {"descriere": "\n".join(linii), "hashtaguri": tags[:5], "respins": respins,
            "model": model}
