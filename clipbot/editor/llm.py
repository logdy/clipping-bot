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
import re
import shutil
import subprocess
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


def cheama_json(prompt: str, model: str, pastreaza: bool = False, max_tokeni: int = 1400,
                timeout: float = 150.0):
    """Un apel catre LLM care trebuie sa raspunda in JSON. None la orice eroare.
    pastreaza=True tine modelul in VRAM 60 s (pentru apeluri in serie)."""
    s = _setari()
    # "/no_think": Qwen3 raspunde direct, fara lant de ganduri (mai rapid, mai putin VRAM)
    corp = {
        "model": model, "prompt": prompt + "\n/no_think", "format": "json", "stream": False,
        "think": False, "keep_alive": "60s" if pastreaza else 0,
        "options": {"temperature": float(s.get("temperatura", 0.2)),
                    "num_ctx": int(s.get("ctx", 8192)), "num_predict": max_tokeni},
    }
    try:
        brut = _http("/api/generate", corp, timeout=timeout).get("response", "")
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
                      maxim: int = 20, serie_audio: list = None) -> list:
    """Imparte transcrierea in bucati de ~`minute` minute (fraze intregi), cu suprapunere ca
    un moment lung sa nu fie rupt intre doua bucati. Pe materiale foarte lungi pastreaza doar
    cele mai 'aprinse' `maxim` bucati (dupa energia vocii, daca exista)."""
    if not fr:
        return []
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
    if len(bucati) > maxim:
        def cald(bk):
            if not serie_audio:
                return 0.0
            x, y = int(cuvinte[fr[bk[0]][0]]["s"]), int(cuvinte[fr[bk[1]][1]]["e"]) + 1
            seg = serie_audio[x:y]
            return sum(seg) / len(seg) if seg else 0.0
        pastrate = sorted(sorted(bucati, key=cald, reverse=True)[:maxim])
        bucati = pastrate if serie_audio else bucati[::max(len(bucati) // maxim, 1)][:maxim]
    return bucati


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
        "poantă, reacție). Nu opri la mijlocul unui gând și nu opri exact pe punctul culminant.\n"
        "3. O singură idee sau poveste, cu context suficient cât să fie interesantă; preferă "
        "momentele cu emoție, surpriză, informație rară, conflict sau umor.\n"
        "4. Momentele nu se suprapun. Fără politică, religie, reclame.\n"
        f"{cer}\n"
        "Răspunde STRICT în JSON de forma:\n"
        '{"momente":[{"start_id":12,"end_id":31,"hook":0-100,"flux":0-100,"valoare":0-100,'
        '"relevanta":0-100,"titlu":"max 8 cuvinte, în limba transcrierii, fără minciuni",'
        '"motiv":"o propoziție","cuvinte_cheie":["max 6 cuvinte exact din text"]}]}\n'
        "hook = cât de bun e începutul, flux = cât de coerent și captivant curge, valoare = cât "
        "de interesant/util/amuzant e conținutul.\n\nTRANSCRIERE:\n" + "\n".join(linii))


def _ajusteaza(cuvinte: list, fr: list, a: int, b: int, dmin: float, dmax: float):
    """Aduce fereastra de fraze [a..b] in [dmin, dmax] fara sa taie un gand: extinde cu fraze
    daca e prea scurta, retrage finalul (pe fraza inchisa) daca e prea lunga. None = nu se poate."""
    def dur(x, y):
        return cuvinte[fr[y][1]]["e"] - cuvinte[fr[x][0]]["s"]

    while dur(a, b) < dmin and (b + 1 < len(fr) or a > 0):
        if b + 1 < len(fr) and dur(a, b + 1) <= dmax:
            b += 1
        elif a > 0 and dur(a - 1, b) <= dmax:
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


def _int(v, implicit=60) -> int:
    try:
        return int(min(max(float(v), 0), 100))
    except (TypeError, ValueError):
        return implicit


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
                            model, pastreaza=True)
            for m in (r or {}).get("momente") or []:
                try:
                    i0, i1 = int(m["start_id"]), int(m["end_id"])
                except (KeyError, TypeError, ValueError):
                    continue
                if not (a <= i0 <= i1 <= b):
                    continue
                aj = _ajusteaza(cuvinte, fr, i0, i1, dmin, dmax)
                if not aj:
                    continue
                i0, i1 = aj
                hook, flux, val = (_int(m.get("hook")), _int(m.get("flux")), _int(m.get("valoare")))
                scor = 0.35 * hook + 0.30 * flux + 0.35 * val
                if cerinta and cerinta.strip():
                    rel = _int(m.get("relevanta"), 0)
                    if rel < 35:
                        continue
                    scor = 0.7 * rel + 0.3 * scor
                cheie = [str(x).strip() for x in (m.get("cuvinte_cheie") or [])
                         if str(x).strip()][:6]
                gasite.append({
                    "start": cuvinte[fr[i0][0]]["s"], "end": cuvinte[fr[i1][1]]["e"],
                    "scor": round(scor, 1), "hook": hook, "flux": flux, "valoare": val,
                    "titlu": re.sub(r"\s+", " ", str(m.get("titlu") or "")).strip()[:90],
                    "motiv": str(m.get("motiv") or "").strip()[:200], "cuvinte_cheie": cheie,
                })
    finally:
        descarca(model)
    # fara suprapuneri: pastram scorul mai mare; evitam si momentele deja folosite
    gasite.sort(key=lambda x: -x["scor"])
    alese = []
    for m in gasite:
        liber = all(m["end"] + 15 < o[0] or m["start"] > o[1] + 15
                    for o in list(ocupate) + [(x["start"], x["end"]) for x in alese])
        if liber:
            alese.append(m)
    return alese[:max(n, 1)]


# ----------------------------------------------------------------------------------------
# 2. Titlu pe ecran + descriere
# ----------------------------------------------------------------------------------------
def titlu_descriere(text: str, limba: str = "ro", titlu_sursa: str = "", cerinta: str = "",
                    hashtaguri_obligatorii=()) -> dict:
    """{titlu, descriere, hashtaguri, cuvinte_cheie} scrise de LLM pentru un clip, sau None.
    Nu inventeaza fapte: se bazeaza strict pe textul clipului."""
    model = disponibil(afiseaza=False)
    if not model:
        return None
    obligatorii = [h for h in hashtaguri_obligatorii if h]
    prompt = (
        f"Ești social media manager pentru Shorts/Reels/TikTok. Limba clipului: {limba}. "
        "Scrie în aceeași limbă. Pe baza textului de mai jos (și NUMAI pe el, fără să inventezi "
        "fapte, cifre sau citate) creează:\n"
        '- "titlu": titlu de ecran, 3-8 cuvinte, care face curios, fără clickbait fals, fără '
        "emoji, fără ghilimele;\n"
        '- "descriere": 1-2 propoziții scurte pentru postare, cu maxim 2 emoji potrivite, fără '
        "linkuri;\n"
        '- "hashtaguri": 4-6 hashtag-uri relevante (fără spații în ele)'
        + (f', care să includă OBLIGATORIU: {" ".join(obligatorii)}' if obligatorii else "") + ";\n"
        '- "cuvinte_cheie": până la 6 cuvinte EXACT din text care merită evidențiate.\n'
        f'Titlul videoului sursă (context): {titlu_sursa[:120]}\n'
        + (f'Cerința utilizatorului: {cerinta[:160]}\n' if cerinta else "")
        + 'Răspunde STRICT JSON: {"titlu":"","descriere":"","hashtaguri":[""],'
        '"cuvinte_cheie":[""]}\n\nTEXT CLIP:\n' + text[:3500])
    r = cheama_json(prompt, model, pastreaza=False, max_tokeni=500, timeout=90)
    if not isinstance(r, dict) or not str(r.get("titlu") or "").strip():
        return None
    tags = []
    for t in r.get("hashtaguri") or []:
        t = "#" + re.sub(r"[^\w]", "", str(t).lstrip("#"), flags=re.U)
        if len(t) > 1 and t.lower() not in [x.lower() for x in tags]:
            tags.append(t)
    return {
        "titlu": re.sub(r"[\"“”„]", "", str(r["titlu"])).strip()[:80],
        "descriere": re.sub(r"https?://\S+|www\.\S+", "", str(r.get("descriere") or "")).strip()[:300],
        "hashtaguri": tags[:8],
        "cuvinte_cheie": [str(x).strip() for x in (r.get("cuvinte_cheie") or []) if str(x).strip()][:6],
    }
