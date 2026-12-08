"""Gemini API (Google), nivelul GRATUIT, pentru ce AI-ul local (qwen3:4b) face slab: alegerea
momentelor pe toata transcrierea, clasamentul final cu cadre din clipuri si titlul hook.

Regula de aur ramane cea din llm.py: Gemini NU e obligatoriu. Fara cheie, la limita atinsa
(429) sau la orice eroare, functiile ridica EroareGemini, apelantul revine la fluxul local
(Ollama + reguli), iar `ultima_problema()` spune in site de ce.

Cheia (repo-ul e PUBLIC): din variabila GEMINI_API_KEY sau din fisierul `gemini_key.txt` din
folderul de date (`data/`, ignorat de git; Syncthing il duce si pe celalalt calculator).
Cheia nu se scrie niciodata in loguri, in mesaje de eroare sau in raspunsurile serverului:
pleaca doar in antetul `x-goog-api-key` al cererii catre Google.

Modelele si limitele (verificate in documentatia oficiala pe 7 dec 2026): `gemini-3.5-flash` si
`gemini-3.5-flash-lite` sunt gratuite si primesc imagini; limitele pe minut/zi se vad in AI Studio
(pagina „Rate limit”), se aplica pe proiect si se reseteaza la miezul noptii ora Pacificului.
La nivelul gratuit Google poate folosi continutul trimis (transcriere + cadre) ca sa-si
imbunatateasca produsele (acceptat de utilizator, 7 dec 2026)."""
import base64
import json
import os
import re
import time
import urllib.error
import urllib.request

from ..comun import config

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
# Testat cu o cheie reala (8 dec 2026): 3.5-flash raspunde in ~6 s cu imagini si in romana,
# 3.5-flash-lite in < 1 s; 3.8-flash si 3.7-flash nu raspundeau nici in 200 s, iar 4-hydrogen si
# flash-latest dadeau 503 („high demand”).
MODEL = "gemini-3.5-flash"
MODEL_REZERVA = "gemini-3.5-flash-lite"
PAUZA_MODEL = 10 * 60       # s: un model care s-a blocat (timeout) sau e supraincarcat (503) se ocoleste
FISIER_CHEIE = "gemini_key.txt"
PAUZA_LIMITA = 15 * 60      # s: dupa o limita atinsa pe toate modelele nu mai incercam o vreme

_ultima = {"motiv": "", "mesaj": "", "cand": 0.0, "ok": None}
_blocat_pana = 0.0
_ocolit_pana = {}           # model -> pana cand nu-l mai incercam (timeout / 503)
_gandire_refuzata = set()   # modele care au raspuns 400 la thinkingConfig: nu-l mai trimitem
ultimul_model = ""          # modelul care a raspuns la ultimul apel reusit (se arata pe card)


class EroareGemini(Exception):
    """motiv: "oprit" | "cheie_lipsa" | "cheie_invalida" | "limita" | "blocat" | "eroare"."""

    def __init__(self, motiv: str, mesaj: str):
        super().__init__(mesaj)
        self.motiv = motiv
        self.mesaj = mesaj


MESAJE = {
    "oprit": "Gemini e oprit din config ([gemini] activ = false)",
    "cheie_lipsa": "nu ai pus cheia Gemini (Setări → Cheie Gemini)",
    "cheie_invalida": "cheia Gemini nu e acceptată de Google (verific-o în AI Studio)",
    "limita": "s-a atins limita gratuită Gemini (se resetează zilnic, ~10:00 ora României)",
    "blocat": "Gemini a refuzat textul (filtrul lor de conținut)",
    "eroare": "Gemini nu a răspuns",
}


def setari() -> dict:
    try:
        s = dict(config().get("gemini") or {})
    except Exception:  # noqa: BLE001
        s = {}
    s.setdefault("activ", True)
    s.setdefault("model", MODEL)
    s.setdefault("model_rezerva", MODEL_REZERVA)
    s.setdefault("timeout", 180)
    s.setdefault("temperatura", 0.4)
    s.setdefault("gandire", "minimal")
    if os.environ.get("CLIPBOT_GEMINI", "").strip() == "0":   # comparatia oarba: fluxul fara Gemini
        s["activ"] = False
    return s


def cale_cheie():
    from ..store import folder_date
    return folder_date() / FISIER_CHEIE


def cheie() -> str:
    """Cheia, sau "" daca lipseste. Variabila de mediu are prioritate fata de fisier."""
    k = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if k:
        return k
    try:
        return cale_cheie().read_text(encoding="utf-8-sig").strip().splitlines()[0].strip()
    except (OSError, IndexError):
        return ""


def salveaza_cheie(valoare: str) -> None:
    """Scrie cheia in data/gemini_key.txt (din Studio). "" o sterge."""
    valoare = (valoare or "").strip()
    cale = cale_cheie()
    if not valoare:
        cale.unlink(missing_ok=True)
        return
    if not re.fullmatch(r"[\w\-.]{20,200}", valoare):
        raise ValueError("Cheia nu arată ca o cheie Gemini (copiaz-o întreagă din AI Studio).")
    cale.parent.mkdir(parents=True, exist_ok=True)
    cale.write_text(valoare + "\n", encoding="utf-8")


def ascunde(text: str) -> str:
    """Scoate cheia din orice text (mesaje de eroare, loguri), oricum ar fi ajuns acolo."""
    text = str(text or "")
    k = cheie()
    if k:
        text = text.replace(k, "***")
    return re.sub(r"(key=)[\w\-.]+", r"\1***", text)


def are_cheie() -> bool:
    return bool(cheie())


def disponibil() -> bool:
    """True daca merita incercat: pornit, cu cheie si fara limita atinsa de curand."""
    s = setari()
    return bool(s.get("activ")) and are_cheie() and time.time() >= _blocat_pana


def _noteaza(motiv: str = "", mesaj: str = "", ok: bool = None) -> None:
    _ultima.update(motiv=motiv, mesaj=mesaj, cand=time.time(), ok=ok)


def ultima_problema() -> str:
    """Mesajul pentru site daca ultimul apel Gemini a esuat, altfel ""."""
    if _ultima.get("ok") is False and _ultima.get("motiv"):
        return MESAJE.get(_ultima["motiv"], _ultima["mesaj"])
    return ""


def stare() -> dict:
    """Pentru /api/system: NICIODATA cheia, doar daca exista."""
    s = setari()
    return {"activ": bool(s.get("activ")), "are_cheie": are_cheie(),
            "model": s.get("model"), "model_rezerva": s.get("model_rezerva"),
            "sursa_cheie": "variabila" if os.environ.get("GEMINI_API_KEY") else
            ("fisier" if are_cheie() else ""),
            "problema": ultima_problema()}


def verifica_inainte() -> None:
    """Ridica EroareGemini daca nici nu merita incercat (oprit / fara cheie / limita recenta)."""
    s = setari()
    if not s.get("activ"):
        raise EroareGemini("oprit", MESAJE["oprit"])
    if not are_cheie():
        _noteaza("cheie_lipsa", MESAJE["cheie_lipsa"], False)
        raise EroareGemini("cheie_lipsa", MESAJE["cheie_lipsa"])
    if time.time() < _blocat_pana:
        raise EroareGemini("limita", MESAJE["limita"])


def parte_imagine(jpeg: bytes) -> dict:
    return {"inline_data": {"mime_type": "image/jpeg",
                            "data": base64.b64encode(jpeg).decode("ascii")}}


def _post(model: str, corp: dict, timeout: float) -> dict:
    """Cererea HTTP; separata ca testele sa o poata inlocui."""
    cerere = urllib.request.Request(
        URL.format(model=model), method="POST", data=json.dumps(corp).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": cheie()})
    with urllib.request.urlopen(cerere, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _text_raspuns(r: dict) -> str:
    bloc = (r.get("promptFeedback") or {}).get("blockReason")
    if bloc:
        raise EroareGemini("blocat", f"{MESAJE['blocat']} ({bloc})")
    cand = (r.get("candidates") or [{}])[0]
    parti = ((cand.get("content") or {}).get("parts")) or []
    text = "".join(p.get("text", "") for p in parti if not p.get("thought"))
    if not text and cand.get("finishReason") in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST"):
        raise EroareGemini("blocat", MESAJE["blocat"])
    return text


def _json_din(text: str):
    text = re.sub(r"^```(json)?|```$", "", (text or "").strip(), flags=re.M).strip()
    try:
        return json.loads(text)
    except ValueError:
        m = re.search(r"\{.*\}", text, flags=re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except ValueError:
                return None
    return None


def _corpuri(parti: list, schema: dict, temperatura: float, gandire: str = "", model: str = ""):
    """Variantele cererii, de la cea mai stricta la cea mai simpla: cu schema JSON impusa, doar
    cu "application/json", apoi fara nimic (un API care nu stie un camp raspunde cu 400).
    `gandire` = thinkingConfig.thinkingLevel („minimal”, „low”...; documentatia Gemini 3+): mai
    putina „gandire” = raspuns mai rapid. Daca modelul il refuza (400), aceeasi cerere fara el."""
    baza = {"contents": [{"role": "user", "parts": parti}]}
    cfg = {"temperature": temperatura, "responseMimeType": "application/json"}
    variante = ([{**cfg, "responseJsonSchema": schema}] if schema else []) + [
        cfg, {"temperature": temperatura}]
    for gc in variante:
        if gandire and model not in _gandire_refuzata:
            yield {**baza, "generationConfig": {
                **gc, "thinkingConfig": {"thinkingLevel": str(gandire).upper()}}}
            if model not in _gandire_refuzata:
                continue                    # a mers, sau a picat din alt motiv: varianta urmatoare
        yield {**baza, "generationConfig": gc}


def cheama_json(parti: list, schema: dict = None, eticheta: str = "", temperatura: float = None,
                gandire: str = ""):
    """Un apel Gemini care trebuie sa raspunda in JSON. `parti` = text si imagini (parte_imagine).
    Intoarce dict/list; ridica EroareGemini daca nu se poate (apelantul trece pe fluxul local).
    La limita (429) sau model inexistent (404) se incearca o data modelul de rezerva."""
    global _blocat_pana, ultimul_model
    verifica_inainte()
    s = setari()
    temp = float(s.get("temperatura", 0.4) if temperatura is None else temperatura)
    rezerva = s.get("model_rezerva")
    rezerva = rezerva if isinstance(rezerva, list) else [rezerva]
    toate = [m for m in dict.fromkeys([s.get("model"), *rezerva]) if m]
    acum = time.time()
    # un model care tocmai s-a blocat nu mai costa inca 3 minute la fiecare apel
    modele = [m for m in toate if _ocolit_pana.get(m, 0) <= acum] or toate
    parti = [p if isinstance(p, dict) else {"text": str(p)} for p in parti]
    ultima = EroareGemini("eroare", MESAJE["eroare"])
    limite = 0
    for model in modele:
        for corp in _corpuri(parti, schema, temp, gandire, model):
            try:
                t0 = time.time()
                r = _post(model, corp, float(s.get("timeout", 180)))
                text = _text_raspuns(r)
                date = _json_din(text)
                if date is None:
                    ultima = EroareGemini("eroare", "Gemini a răspuns, dar nu în JSON")
                    continue
                print(f"   Gemini ({model}{', ' + eticheta if eticheta else ''}): "
                      f"{time.time() - t0:.0f} s", flush=True)
                _noteaza(ok=True)
                ultimul_model = model
                return date
            except urllib.error.HTTPError as e:
                cod = e.code
                try:
                    detalii = ascunde(e.read().decode("utf-8", "replace"))[:300]
                except Exception:  # noqa: BLE001
                    detalii = ""
                if cod == 400 and "thinkingConfig" in corp.get("generationConfig", {}) and \
                        re.search(r"think", detalii, re.I):
                    _gandire_refuzata.add(model)  # modelul nu stie nivelul: fara el
                    continue
                if cod == 400 and re.search(r"responseJsonSchema|responseMimeType|Unknown name|"
                                            r"Invalid JSON payload|schema", detalii, re.I):
                    continue                    # campul nu e cunoscut: varianta mai simpla
                if cod == 429 or "RESOURCE_EXHAUSTED" in detalii:
                    limite += 1
                    ultima = EroareGemini("limita", MESAJE["limita"])
                elif cod in (401, 403) or "API_KEY_INVALID" in detalii:
                    _noteaza("cheie_invalida", MESAJE["cheie_invalida"], False)
                    raise EroareGemini("cheie_invalida", MESAJE["cheie_invalida"]) from None
                else:
                    if cod in (500, 502, 503, 504):
                        _ocolit_pana[model] = time.time() + PAUZA_MODEL
                    ultima = EroareGemini("eroare", f"{MESAJE['eroare']} (HTTP {cod}) {detalii}")
                break                           # urmatorul model
            except EroareGemini as e:
                if e.motiv == "blocat":
                    _noteaza("blocat", e.mesaj, False)
                    raise
                ultima = e
                break
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
                if isinstance(e, TimeoutError) or "timed out" in str(e):
                    _ocolit_pana[model] = time.time() + PAUZA_MODEL
                    print(f"   Gemini ({model}) nu răspunde, încerc alt model", flush=True)
                ultima = EroareGemini("eroare", f"{MESAJE['eroare']} ({type(e).__name__})")
                break
    if limite and limite == len(modele):
        _blocat_pana = time.time() + PAUZA_LIMITA
    _noteaza(ultima.motiv, ascunde(ultima.mesaj), False)
    print(f"   Gemini indisponibil: {ascunde(ultima.mesaj)} -> continui cu AI-ul local", flush=True)
    raise EroareGemini(ultima.motiv, ascunde(ultima.mesaj))


def test_cheie() -> dict:
    """Pentru butonul „Testează” din Studio: un apel minuscul."""
    try:
        r = cheama_json(["Răspunde doar cu JSON: {\"ok\": true}"],
                        {"type": "object", "properties": {"ok": {"type": "boolean"}},
                         "required": ["ok"]}, eticheta="test")
        return {"ok": bool(isinstance(r, dict) and r.get("ok")), "mesaj": "Cheia merge ✅"}
    except EroareGemini as e:
        return {"ok": False, "mesaj": MESAJE.get(e.motiv, e.mesaj), "motiv": e.motiv}


def reseteaza() -> None:
    """Pentru teste: uita limita si ultima problema."""
    global _blocat_pana
    _blocat_pana = 0.0
    _ocolit_pana.clear()
    _gandire_refuzata.clear()
    _noteaza()
