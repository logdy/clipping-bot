"""LLM local (Ollama + Qwen3), 100% offline, fara cont si fara tokeni.

Ce face (ca la OpusClip, dar pe calculatorul tau):
1. `momente`: citeste transcrierea pe bucati si alege momentele care merg ca clipuri de sine
   statatoare, cu inceput SI sfarsit pe fraze intregi (hook la inceput, idee incheiata la final),
   cu scoruri Hook / Flux / Valoare. Poate urma o cerinta text ("momentele despre bani").
2. `titlu_descriere`: titlu scurt pentru ecran + descriere + hashtaguri pentru postare.

Regula de aur: LLM-ul NU este obligatoriu. Daca Ollama nu ruleaza sau modelul lipseste, toate
functiile intorc None/[] si botul merge mai departe pe reguli (selectie.py), ca inainte.
Placa video e partajata cu Whisper (6 GB), asa ca modelul se descarca din VRAM (keep_alive=0)
imediat ce nu mai e nevoie de el."""
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request

from .. import hardware
from ..comun import config

OLLAMA_URL = "http://127.0.0.1:11434"
PREFERATE = ("qwen3.5", "qwen3", "qwen2.5:7b", "qwen2.5:3b", "qwen2.5", "llama3.2", "llama3.1",
             "mistral")
_avertizat = False


def _setari() -> dict:
    try:
        return config().get("llm", {}) or {}
    except Exception:  # noqa: BLE001
        return {}


def _http(cale: str, date: dict = None, timeout: float = 5.0) -> dict:
    cerere = urllib.request.Request(
        f"{OLLAMA_URL}{cale}", method="POST" if date is not None else "GET",
        data=None if date is None else json.dumps(date).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(cerere, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _modele_instalate(timeout: float = 0.6):
    """Lista de modele daca serverul Ollama raspunde, altfel None."""
    try:
        return [m.get("name", "") for m in _http("/api/tags", timeout=timeout).get("models") or []]
    except Exception:  # noqa: BLE001
        return None


def porneste_server(asteapta: float = 8.0) -> bool:
    """Daca Ollama e instalat dar nu ruleaza, il porneste in fundal."""
    if _modele_instalate() is not None:
        return True
    if not shutil.which("ollama"):
        return False
    try:
        kw = {"creationflags": 0x08000000} if hasattr(subprocess, "CREATE_NO_WINDOW") else {}
        subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, **kw)
    except OSError:
        return False
    t0 = time.time()
    while time.time() - t0 < asteapta:
        if _modele_instalate() is not None:
            return True
        time.sleep(0.4)
    return False


def alege_model(modele: list, dorit: str = "auto"):
    """Modelul de folosit dintre cele instalate (dorit din config > recomandat > preferate)."""
    if not modele:
        return None
    if dorit and dorit != "auto":
        for m in modele:
            if m == dorit or m.startswith(dorit):
                return m
    for preferat in (hardware.model_llm_recomandat(),) + PREFERATE:
        for m in modele:
            if m.startswith(preferat):
                return m
    return modele[0]


def stare(porneste: bool = True) -> tuple:
    """(model, motiv): modelul de folosit sau None + de ce nu merge."""
    if porneste and not porneste_server():
        return None, ("Ollama nu e instalat sau nu pornește. În Studio apasă «Activează AI Local» "
                      "(o singură dată).")
    modele = _modele_instalate(timeout=2.0)
    if modele is None:
        return None, "Ollama nu răspunde."
    model = alege_model(modele, _setari().get("model", "auto"))
    if not model:
        return None, (f"Ollama rulează, dar nu are niciun model. Rulează: "
                      f"ollama pull {hardware.model_llm_recomandat()}")
    return model, ""


def disponibil(afiseaza: bool = True):
    """Modelul de folosit, sau None (si spune o singura data de ce, ca sa nu para ca nu merge)."""
    global _avertizat
    if not _setari().get("activ", True):
        return None
    model, motiv = stare()
    if not model and afiseaza and not _avertizat:
        print(f"   LLM local indisponibil, aleg momentele doar pe reguli. {motiv}", flush=True)
        _avertizat = True
    return model


def descarca(model: str = None) -> None:
    """Elibereaza modelul din VRAM (Whisper are nevoie de placa video)."""
    model = model or alege_model(_modele_instalate() or [], _setari().get("model", "auto"))
    if not model:
        return
    try:
        _http("/api/generate", {"model": model, "prompt": "", "keep_alive": 0}, timeout=10)
    except Exception:  # noqa: BLE001
        pass


def _json_din(text: str):
    """Extrage JSON-ul din raspuns (Qwen3 poate pune <think>...</think> sau text in jur)."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    m = re.search(r"\{.*\}", text, flags=re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except ValueError:
            return None
    return None


def _obiect(campuri: dict, obligatorii=None) -> dict:
    """Schema JSON pentru un obiect (toate campurile obligatorii, implicit)."""
    return {"type": "object", "properties": campuri,
            "required": list(obligatorii if obligatorii is not None else campuri)}


_INT = {"type": "integer"}
_STR = {"type": "string"}
_LISTA_STR = {"type": "array", "items": _STR}

# Forma exacta a raspunsului, impusa de Ollama ("structured outputs", Ollama >= 0.5): modelul
# nu mai poate raspunde cu UN singur moment ({"start_id":..}) in loc de {"momente":[..]}.
SCHEMA_MOMENTE = _obiect({"momente": {"type": "array", "items": _obiect({
    "start_id": _INT, "end_id": _INT, "hook": _INT, "flux": _INT, "valoare": _INT,
    "relevanta": _INT, "titlu": _STR, "motiv": _STR, "cuvinte_cheie": _LISTA_STR,
})}})
SCHEMA_TITLU = _obiect({"titlu": _STR, "descriere": _STR, "hashtaguri": _LISTA_STR,
                        "cuvinte_cheie": _LISTA_STR})
SCHEMA_WOW = _obiect({"rezultate": {"type": "array", "items": _obiect({
    "idx": _INT, "hook": _INT, "continut": _INT, "motiv": _STR})}})

_schema_merge = True   # False dupa ce un Ollama vechi a refuzat o schema (nu mai incercam)



def schema_clasament(litere: str) -> dict:
    """Raspunsul comparatiei finale: ordinea literelor (cel mai bun primul) + cate un motiv."""
    return _obiect({"clasament": {"type": "array", "items": {"type": "string", "enum": list(litere)}},
                    "motive": {"type": "object"}}, ["clasament"])

def cheama_json(prompt: str, model: str, pastreaza: bool = False, max_tokeni: int = 1400,
                timeout: float = 150.0, schema: dict = None):
    """Un apel catre LLM care trebuie sa raspunda in JSON. None la orice eroare.
    pastreaza=True tine modelul in VRAM 60 s (pentru apeluri in serie).
    schema = forma JSON impusa (Ollama >= 0.5); un Ollama vechi care o refuza primeste
    din nou cererea cu "json" simplu."""
    global _schema_merge
    s = _setari()
    # "/no_think": Qwen3 raspunde direct, fara lant de ganduri (mai rapid, mai putin VRAM)
    corp = {
        "model": model, "prompt": prompt + "\n/no_think", "stream": False,
        "format": schema if (schema and _schema_merge) else "json",
        "think": False, "keep_alive": "60s" if pastreaza else 0,
        "options": {"temperature": float(s.get("temperatura", 0.2)),
                    "num_ctx": int(s.get("ctx", 8192)), "num_predict": max_tokeni},
    }
    try:
        brut = _http("/api/generate", corp, timeout=timeout).get("response", "")
    except urllib.error.HTTPError:
        if corp["format"] == "json":
            return None
        _schema_merge = False          # serverul nu stie de scheme: o singura reincercare
        corp["format"] = "json"
        try:
            brut = _http("/api/generate", corp, timeout=timeout).get("response", "")
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None
    return _json_din(brut)


# ----------------------------------------------------------------------------------------
# 1. Momente
# ----------------------------------------------------------------------------------------
def _mmss(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t // 60 % 60:02}:{t % 60:02}" if t >= 3600 else f"{t // 60}:{t % 60:02}"


def bucati_transcript(cuvinte: list, fr: list, minute: float = 7.0, suprapunere: float = 75.0,
                      maxim: int = 20, serie_audio: list = None, minute_max: float = 14.0) -> list:
    """Imparte transcrierea in bucati de ~`minute` minute (fraze intregi), cu suprapunere ca
    un moment lung sa nu fie rupt intre doua bucati. TOATE partile materialului ajung la AI:
    pe materiale foarte lungi bucatile se lungesc (pana la `minute_max`) ca sa ramana ~`maxim`;
    daca tot sunt mai multe, se citesc toate (dureaza mai mult, dar nu se sare nimic).
    Inainte se pastrau doar cele mai "aprinse" 20 dupa energia vocii, iar restul se pierdea.
    `serie_audio` se foloseste abia la evaluarea candidatilor, nu la alegerea partilor."""
    if not fr:
        return []
    total = cuvinte[fr[-1][1]]["e"] - cuvinte[fr[0][0]]["s"]
    pas_min = total / max(maxim, 1) / 60 + suprapunere / 60
    minute = min(max(minute, pas_min), max(minute, minute_max))
    pas = minute * 60
    bucati, a = [], 0
    while a < len(fr):
        t0 = cuvinte[fr[a][0]]["s"]
        b = a
        while b + 1 < len(fr) and cuvinte[fr[b + 1][1]]["e"] - t0 <= pas:
            b += 1
        bucati.append((a, b))
        if b >= len(fr) - 1:
            break
        t_urm = cuvinte[fr[b][1]]["e"] - suprapunere
        a = max(next((i for i in range(a + 1, b + 1) if cuvinte[fr[i][0]]["s"] >= t_urm), b + 1),
                a + 1)
    return bucati


def _rubrica() -> str:
    from .analiza_wow import RUBRICA_WOW
    return RUBRICA_WOW


def _prompt_momente(linii: list, k: int, dmin: float, dmax: float, limba: str,
                    cerinta: str) -> str:
    cer = (f'\nUtilizatorul cere: «{cerinta.strip()}». Alege DOAR momente relevante pentru '
           "cerința asta și dă fiecăruia câmpul \"relevanta\" (0-100). Dacă nimic nu e relevant, "
           'întoarce {"momente": []}.' if cerinta and cerinta.strip() else "")
    return (
        "Ești un editor profesionist de clipuri scurte (Shorts / Reels / TikTok). Primești "
        f"transcrierea (limba: {limba}) unei părți dintr-un video, cu fraze numerotate: "
        "`#id [timp] text`.\n"
        f"Alege până la {k} momente care merg ca clipuri de sine stătătoare, fiecare între "
        f"{int(dmin)} și {int(dmax)} secunde.\nReguli:\n"
        "1. Clipul începe la o frază care se înțelege FĂRĂ context anterior și are un cârlig "
        "(întrebare, afirmație șocantă, promisiune, poveste care pornește) în primele secunde.\n"
        "2. Clipul se termină DUPĂ ce ideea, povestea sau gluma s-a încheiat (concluzie, "
        "poantă, reacție). Nu opri la mijlocul unui gând și nu opri exact pe punctul culminant. "
        "Dacă se vorbește în continuare despre același subiect, include și asta; oprește-te "
        "înainte de alt subiect.\n"
        "3. O singură idee sau poveste, cu context suficient cât să fie interesantă; preferă "
        "momentele cu emoție, surpriză, informație rară, conflict sau umor.\n"
        "4. Momentele nu se suprapun. Fără politică, religie, reclame.\n"
        "5. " + _rubrica() + "\n"
        f"{cer}\n"
        "Răspunde STRICT în JSON de forma:\n"
        '{"momente":[{"start_id":12,"end_id":31,"hook":0-100,"flux":0-100,"valoare":0-100,'
        '"relevanta":0-100,"titlu":"...","motiv":"...","cuvinte_cheie":["..."]}]}\n'
        "hook = cât de bun e începutul, flux = cât de coerent și captivant curge, valoare = cât "
        "de interesant/util/amuzant e conținutul.\n"
        "titlu = max 8 cuvinte, în limba transcrierii, fără minciuni și fără cifre care nu apar "
        "în text. motiv = o propoziție cu ce anume îi va plăcea publicului (nu o critică). "
        "cuvinte_cheie = max 6 cuvinte copiate exact din text.\n\nTRANSCRIERE:\n"
        + "\n".join(linii))


def _ajusteaza(cuvinte: list, fr: list, a: int, b: int, dmin: float, dmax: float,
               ocupate=()):
    """Aduce fereastra de fraze [a..b] in [dmin, dmax] fara sa taie un gand: extinde cu fraze
    daca e prea scurta, retrage finalul (pe fraza inchisa) daca e prea lunga. None = nu se poate.
    Nu se extinde peste clipurile deja facute (`ocupate`): daca inainte e ocupat, creste inapoi."""
    from .selectie import liber

    def dur(x, y):
        return cuvinte[fr[y][1]]["e"] - cuvinte[fr[x][0]]["s"]

    def ok(x, y):
        return liber(cuvinte[fr[x][0]]["s"], cuvinte[fr[y][1]]["e"], ocupate)

    while dur(a, b) < dmin and (b + 1 < len(fr) or a > 0):
        if b + 1 < len(fr) and dur(a, b + 1) <= dmax and ok(a, b + 1):
            b += 1
        elif a > 0 and dur(a - 1, b) <= dmax and ok(a - 1, b):
            a -= 1
        else:
            break
    if dur(a, b) < dmin:
        return None
    while dur(a, b) > dmax and b > a:
        b -= 1
    if dur(a, b) > dmax or dur(a, b) < dmin:
        return None
    # finalul pe fraza inchisa, daca exista una la cel mult 2 fraze inainte
    for x in range(b, max(b - 3, a), -1):
        t = " ".join(w["t"] for w in cuvinte[fr[x][0]:fr[x][1] + 1]).rstrip()
        if re.search(r"[.!?…]$", t) and dur(a, x) >= dmin:
            b = x
            break
    return a, b


# Modelele mici copiaza uneori descrierea campului in loc sa-l completeze
# ("Explicație scurtă în română", "max 8 cuvinte, în limba transcrierii").
_SABLON = re.compile(r"explica[țţt]ie scurt|o propozi[țţt]ie|max(im)? \d+ cuvinte|"
                     r"[îi]n limba (transcrierii|clipului)|f[ăa]r[ăa] minciuni|"
                     r"pl[ăa]cea publicului|^\W*$", re.I)


def _cifre(text: str) -> set:
    """Numerele cu cel putin 2 cifre, fara separatori: '€15,600' -> {'15600'}."""
    return {re.sub(r"[.,\s]", "", x) for x in re.findall(r"\d[\d.,\s]*\d", text or "")}


def text_sigur(generat: str, sursa: str) -> str:
    """Textul scris de AI, sau "" daca e sablonul copiat sau are un numar care nu apare in
    sursa (ex. '€15.60' cand in emisiune e '€15,600'): pe ecran nu punem cifre inventate."""
    generat = (generat or "").strip()
    if not generat or _SABLON.search(generat):
        return ""
    if _cifre(generat) - _cifre(sursa):
        return ""
    return generat


def _int(v, implicit=60) -> int:
    try:
        return int(min(max(float(v), 0), 100))
    except (TypeError, ValueError):
        return implicit


def lista_momente(r) -> list:
    """Raspunsul AI-ului mic vine in mai multe forme: {"momente": [...]}, un singur moment
    {"start_id": ..} sau direct o lista. Inainte se citea doar prima forma si se pierdeau
    aproape toate momentele (10 din 11 parti la o emisiune de o ora)."""
    if isinstance(r, list):
        return [m for m in r if isinstance(m, dict)]
    if not isinstance(r, dict):
        return []
    if "start_id" in r:
        return [r]
    for cheie in ("momente", "moments", "rezultate", "clipuri"):
        if isinstance(r.get(cheie), list):
            return [m for m in r[cheie] if isinstance(m, dict)]
        if isinstance(r.get(cheie), dict):
            return [r[cheie]]
    return []


def momente(cuvinte: list, cfg: dict, n: int, ocupate=(), cerinta: str = "",
            serie_audio: list = None, limba: str = "ro", progres=None) -> list:
    """Momente alese de LLM, cele mai bune primele:
    [{start, end, scor, hook, flux, valoare, titlu, motiv, cuvinte_cheie}] (secunde in sursa).
    Lista goala daca LLM-ul nu e disponibil sau nu a gasit nimic (-> reguli)."""
    from . import selectie
    model = disponibil()
    if not model or not cuvinte:
        return []
    fr = selectie.fraze(cuvinte)
    dmin, dmax = cfg["durata_min"], cfg["durata_max"]
    bucati = bucati_transcript(cuvinte, fr, float(_setari().get("minute_bucata", 7)),
                               serie_audio=serie_audio)
    gasite = []
    try:
        for bi, (a, b) in enumerate(bucati, 1):
            if progres:
                progres(f"   AI local ({model}) citește partea {bi}/{len(bucati)}...")
            linii = []
            for i in range(a, b + 1):
                text = " ".join(w["t"] for w in cuvinte[fr[i][0]:fr[i][1] + 1])
                linii.append(f"#{i} [{_mmss(cuvinte[fr[i][0]]['s'])}] {text[:420]}")
            r = cheama_json(_prompt_momente(linii, max(min(n, 4), 2), dmin, dmax, limba, cerinta),
                            model, pastreaza=True, schema=SCHEMA_MOMENTE)
            for m in lista_momente(r):
                try:
                    i0, i1 = int(m["start_id"]), int(m["end_id"])
                except (KeyError, TypeError, ValueError):
                    continue
                if not (a <= i0 <= i1 <= b):
                    continue
                aj = _ajusteaza(cuvinte, fr, i0, i1, dmin, dmax, ocupate)
                if not aj:
                    continue
                i0, i1 = aj
                hook, flux, val = (_int(m.get("hook")), _int(m.get("flux")), _int(m.get("valoare")))
                if not (hook or flux or val):
                    hook = flux = val = 60      # a copiat "0-100" din exemplu: nota neutra
                scor = 0.35 * hook + 0.30 * flux + 0.35 * val
                if cerinta and cerinta.strip():
                    rel = _int(m.get("relevanta"), 0)
                    if rel < 35:
                        continue
                    scor = 0.7 * rel + 0.3 * scor
                cheie = [str(x).strip() for x in (m.get("cuvinte_cheie") or [])
                         if str(x).strip()][:6]
                text_m = " ".join(w["t"] for w in cuvinte[fr[i0][0]:fr[i1][1] + 1])
                gasite.append({
                    "start": cuvinte[fr[i0][0]]["s"], "end": cuvinte[fr[i1][1]]["e"],
                    "scor": round(scor, 1), "hook": hook, "flux": flux, "valoare": val,
                    "titlu": text_sigur(re.sub(r"\s+", " ", str(m.get("titlu") or "")),
                                        text_m)[:90],
                    "motiv": text_sigur(str(m.get("motiv") or ""), text_m)[:200],
                    "cuvinte_cheie": cheie,
                })
    finally:
        descarca(model)
    # fara suprapuneri: pastram scorul mai mare; evitam si momentele deja folosite
    gasite.sort(key=lambda x: -x["scor"])
    alese = []
    for m in gasite:
        liber = selectie.liber(m["start"], m["end"], list(ocupate) + [(x["start"], x["end"]) for x in alese])
        if liber:
            alese.append(m)
    return alese[:max(n, 1)]


# ----------------------------------------------------------------------------------------
# 2. Titlu pe ecran + descriere
# ----------------------------------------------------------------------------------------
MAX_TAG = 24          # caractere, cu tot cu "#": hashtagurile lungi nu le cauta nimeni


def hashtag_curat(t) -> str:
    """"#PilotGarageRomânia" -> "#PilotGarageRomania": fara diacritice (oamenii cauta fara ele),
    fara spatii/semne; "" daca e prea scurt, prea lung sau un numar ("#156015")."""
    import unicodedata                   # pastreaza majusculele (lexicon.fara_diacritice nu)
    t = "".join(c for c in unicodedata.normalize("NFKD", str(t or ""))
                if not unicodedata.combining(c))
    t = "#" + re.sub(r"[^\w]", "", t.lstrip("#"), flags=re.U)
    if re.search(r"\d{3,}", t) or not 3 <= len(t) <= MAX_TAG:
        return ""
    return t


def titlu_descriere(text: str, limba: str = "ro", titlu_sursa: str = "", cerinta: str = "",
                    hashtaguri_obligatorii=(), motiv: str = "") -> dict:
    """{titlu, descriere, hashtaguri, cuvinte_cheie} scrise de LLM pentru un clip, sau None.
    Nu inventeaza fapte: se bazeaza strict pe textul clipului. `motiv` = de ce a ales botul
    clipul (motivul WOW), ca descrierea sa scoata in fata exact partea interesanta."""
    model = disponibil(afiseaza=False)
    if not model:
        return None
    obligatorii = [h for h in hashtaguri_obligatorii if h]
    # Descrierea veche era un rezumat sec („X explică procesul de...”); acum: carlig + intrebare
    # pentru comentarii, pe limba tinerilor care dau scroll (6 dec 2026, cererea utilizatorului).
    prompt = (
        f"Ești social media manager pentru TikTok/Reels/Shorts, public: tineri din România sub "
        f"25 de ani care dau scroll. Limba clipului: {limba}; scrie în aceeași limbă. Pe baza "
        "textului de mai jos (NUMAI pe el, fără fapte, cifre sau citate inventate) creează:\n"
        '- "titlu": titlu de ecran, 3-8 cuvinte, care face curios, fără clickbait fals, fără '
        "emoji, fără ghilimele; cifrele și sumele exact ca în text;\n"
        '- "descriere": EXACT 2 rânduri scurte. Rândul 1: un cârlig care stârnește curiozitatea, '
        "fără să dezvăluie finalul; NU un rezumat de tipul «X explică/vorbește despre». "
        "Rândul 2: o întrebare scurtă pentru comentarii. Natural, ca un om, maxim 1 emoji, fără "
        "linkuri și fără hashtaguri;\n"
        '- "hashtaguri": 3 hashtag-uri fără diacritice și fără spații, scurte, exact despre '
        "subiectul clipului (nume, locuri, branduri, temă din text); fără #fyp/#viral;\n"
        '- "cuvinte_cheie": până la 6 cuvinte EXACT din text care merită evidențiate.\n'
        f'Titlul videoului sursă (context): {titlu_sursa[:120]}\n'
        + (f"De ce e interesant clipul: {motiv[:160]}\n" if motiv else "")
        + (f'Cerința utilizatorului: {cerinta[:160]}\n' if cerinta else "")
        + 'Răspunde STRICT JSON: {"titlu":"","descriere":"","hashtaguri":[""],'
        '"cuvinte_cheie":[""]}\n\nTEXT CLIP:\n' + text[:3500])
    r = cheama_json(prompt, model, pastreaza=False, max_tokeni=500, timeout=90,
                    schema=SCHEMA_TITLU)
    if not isinstance(r, dict):
        return None
    context = f"{text} {titlu_sursa}"
    r["titlu"] = text_sigur(str(r.get("titlu") or ""), context)
    r["descriere"] = text_sigur(str(r.get("descriere") or ""), context)
    if not r["titlu"] and not r["descriere"]:
        return None
    tags = []
    for t in r.get("hashtaguri") or []:
        t = hashtag_curat(t)
        if t and t.lower() not in [x.lower() for x in tags]:
            tags.append(t)
    descriere = re.sub(r"https?://\S+|www\.\S+", "", r["descriere"])
    descriere = "\n".join(x.strip() for x in descriere.splitlines() if x.strip())
    return {
        "titlu": re.sub(r"[\"“”„]", "", r["titlu"]).strip()[:80],
        "descriere": descriere[:300],
        "hashtaguri": tags[:5],
        "cuvinte_cheie": [str(x).strip() for x in (r.get("cuvinte_cheie") or []) if str(x).strip()][:6],
    }


# ----------------------------------------------------------------------------------------
# 3. Instalare (Ollama + model), cu progres live in jurnalul din Studio
# ----------------------------------------------------------------------------------------
_UNITATI = {"B": 1, "KB": 1e3, "MB": 1e6, "GB": 1e9}


def procent_din_linie(linie: str):
    """Procentul dintr-o linie de progres: '45%' (ollama pull) sau '300 MB / 1.20 GB' (winget)."""
    m = re.search(r"(\d{1,3})\s*%", linie)
    if m and int(m.group(1)) <= 100:
        return int(m.group(1))
    m = re.search(r"([\d.]+)\s*(KB|MB|GB|B)\s*/\s*([\d.]+)\s*(KB|MB|GB|B)", linie)
    if m:
        try:
            a = float(m.group(1)) * _UNITATI[m.group(2)]
            b = float(m.group(3)) * _UNITATI[m.group(4)]
            return int(min(a / b, 1.0) * 100) if b else None
        except (ValueError, ZeroDivisionError):
            return None
    return None


def ruleaza_cu_jurnal(comanda: list, progres=None, pct_min: int = 0, pct_max: int = 0,
                      timeout: float = 3600.0) -> int:
    """Ruleaza o comanda lunga si scrie in jurnalul jobului ce afiseaza (se vede live in Studio).
    Liniile de progres se afiseaza cel mult o data pe secunda. Intoarce codul de iesire."""
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
    p = subprocess.Popen(comanda, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", **kw)
    depasit = []
    timer = threading.Timer(timeout, lambda: (depasit.append(1), p.kill()))
    timer.start()
    ultimul_t, ultima = 0.0, ""
    try:
        for linie in p.stdout:
            linie = linie.strip()
            if len(linie) < 3 or linie == ultima:
                continue
            ultima = linie
            pct = procent_din_linie(linie)
            if pct is not None and progres and pct_max > pct_min:
                progres(pct_min + int((pct_max - pct_min) * pct / 100), linie[:90])
            if time.time() - ultimul_t >= 1.0 or pct == 100:
                print("   " + linie[:160], flush=True)
                ultimul_t = time.time()
        p.wait()
    finally:
        timer.cancel()
    if depasit:
        raise RuntimeError(f"Comanda a durat prea mult și a fost oprită: {' '.join(comanda[:3])}")
    return p.returncode


def _cauta_ollama() -> bool:
    """Gaseste ollama.exe si il pune in PATH-ul acestui proces (dupa instalare nu e inca acolo)."""
    if shutil.which("ollama"):
        return True
    candidate = [os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama"),
                 os.path.join(os.environ.get("ProgramFiles", ""), "Ollama")]
    for d in candidate:
        if os.path.isfile(os.path.join(d, "ollama.exe")):
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
            return True
    return False


def instaleaza(model: str, progres=None) -> dict:
    """Instaleaza Ollama (winget) daca lipseste, porneste serverul si descarca modelul.
    Totul apare live in jurnalul din Studio."""
    cb = progres or (lambda p, m: None)
    if not _cauta_ollama():
        if not shutil.which("winget"):
            raise RuntimeError("Nu găsesc winget pe acest calculator. Instalează manual Ollama de pe "
                               "https://ollama.com/download, apoi apasă din nou «Activează».")
        cb(8, "Instalez Ollama prin winget (~1 GB, poate dura câteva minute)...")
        cod = ruleaza_cu_jurnal(
            ["winget", "install", "--id", "Ollama.Ollama", "-e", "--silent",
             "--disable-interactivity", "--accept-source-agreements", "--accept-package-agreements"],
            cb, 8, 30, timeout=1800)
        if not _cauta_ollama():
            raise RuntimeError(f"Instalarea Ollama nu a reușit (cod {cod}). Instalează manual de pe "
                               "https://ollama.com/download, apoi apasă din nou «Activează».")
    cb(32, "Pornesc serverul Ollama...")
    if not porneste_server(asteapta=25):
        raise RuntimeError("Ollama e instalat, dar nu pornește. Repornește calculatorul sau deschide "
                           "aplicația Ollama din meniul Start, apoi apasă din nou «Activează».")
    if any(m == model or m.startswith(model) for m in (_modele_instalate(2.0) or [])):
        cb(99, f"Modelul {model} e deja instalat.")
        return {"model": model}
    cb(35, f"Descarc modelul {model} (o singură dată, ~2.5 GB)...")
    cod = ruleaza_cu_jurnal(["ollama", "pull", model], cb, 35, 98, timeout=3600)
    if cod != 0 or not any(m.startswith(model) for m in (_modele_instalate(2.0) or [])):
        raise RuntimeError(f"Nu am putut descărca modelul {model} (cod {cod}). Verifică internetul și "
                           "încearcă din nou.")
    return {"model": model}
