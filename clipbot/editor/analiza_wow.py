"""Motorul Multimodal 'WOW Score (0-100)' — 100% Local, fara API-uri cloud si fara tokeni.

Combina 3 semnale reale ca sa gaseasca cele mai captivante momente (nu doar 'Most replayed'):
1. Audio Prosodic: variatia intonatiei (ZCR/pitch), pauze dramatice + impact, energie vocala
   curata (filtreaza loviturile in masa/microfon);
2. Vizual: dinamica miscarii in cadru, schimbari de actiune/scena si contrast vizual;
3. Semantic: analiza narativa (Hook in primele 3s, poveste personala/emotie, cifre/dovezi,
   rasturnare de situatie) + re-evaluare cu LLM Local prin Ollama (Qwen 2.5 7B/3B) daca e activ,
   cu eliberare automata din VRAM (keep_alive=0)."""
import json
import re
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

from .. import hardware
from .lexicon import curat, fara_diacritice

OLLAMA_URL = "http://127.0.0.1:11434"

# Radacini pentru povesti memorabile, emotie, rasturnari de situatie si carlige (RO + EN)
WOW_POVESTE_RO = (
    "mama", "tata", "copil", "copilar", "demisol", "sarac", "greu", "plans", "fric", "singur",
    "faliment", "pierdut", "castigat", "adevar", "secret", "nimeni", "niciodat", "imposibil",
    "incredibil", "soc", "momentul", "viata", "schimbat", "greseal", "lecti", "jur", "realizat",
    "reusit", "abandon", "mental", "putere", "record", "primul", "ultima", "explod", "nebun",
)
WOW_POVESTE_EN = (
    "mother", "father", "mom", "dad", "kid", "childhood", "broke", "lost", "won", "truth",
    "secret", "nobody", "never", "impossible", "insane", "crazy", "shock", "moment", "changed",
    "mistake", "lesson", "realized", "quit", "mental", "record", "first", "last", "unbelievable",
)
CONTRAST_RO = ("dar", "insa", "totusi", "pana", "fapt", "schimb", "realitate", "problema")
CONTRAST_EN = ("but", "however", "until", "actually", "truth", "instead", "problem", "suddenly")

HOOK_PUTERNIC_RO = (
    "uite", "stii", "nimeni", "niciodat", "secret", "adevar", "greseal",
    "motivul", "singurul", "imagineaza", "asculta", "atentie", "jur",
)
HOOK_PUTERNIC_EN = (
    "look", "watch", "nobody", "never", "biggest", "worst", "best", "when", "if", "how",
    "why", "secret", "truth", "mistake", "reason", "imagine", "listen", "wait",
)


def analizeaza_audio_prosodic(cale: Path, rata: int = 8000) -> list:
    """Intoarce scorul prosodic WOW [0..1] pe fiecare secunda din sursa:
    combina volumul vocii, dinamica intonatiei (variatia ZCR sub-secunda), pauza dramatica
    inainte de accent si filtreaza bubuiturile joase (lovit masa/microfon)."""
    p = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-nostdin", "-i", str(cale),
         "-vn", "-ac", "1", "-ar", str(rata), "-f", "s16le", "-"],
        stdout=subprocess.PIPE
    )
    rms_list, zcr_var_list, claritate_list = [], [], []
    sub = rata // 10    # ferestre de 100 ms

    try:
        while True:
            buf = p.stdout.read(rata * 2)
            if len(buf) < rata:
                break
            x = np.frombuffer(buf[:len(buf) // 2 * 2], np.int16).astype(np.float32) / 32768.0
            rms = float(np.sqrt(np.mean(x * x)) + 1e-6)
            rms_list.append(20.0 * np.log10(rms))

            # Diferenta de ordin 1 masoara energia in frecvente medii-inalte (voce/ras vs bubuit jos)
            dx = np.diff(x)
            hf_rms = float(np.sqrt(np.mean(dx * dx)) + 1e-6)
            claritate_list.append(min(hf_rms / rms, 1.5))

            # Variatia ratei de trecere prin zero (ZCR) pe 10 ferestre a 100 ms = dinamica intonatiei
            n_sub = len(x) // sub
            if n_sub >= 4:
                ferestre = x[:n_sub * sub].reshape(n_sub, sub)
                semne = ferestre >= 0
                zcr = np.mean(semne[:, 1:] != semne[:, :-1], axis=1)
                zcr_var_list.append(float(np.std(zcr)))
            else:
                zcr_var_list.append(0.0)
    finally:
        if p.stdout:
            p.stdout.close()
        p.wait()

    if not rms_list:
        return []

    v_db = np.array(rms_list, dtype=np.float32)
    lo, hi = np.percentile(v_db, 12), np.percentile(v_db, 98)
    vol_norm = np.clip((v_db - lo) / max(hi - lo, 1e-3), 0.0, 1.0)

    z_arr = np.array(zcr_var_list, dtype=np.float32)
    z_hi = max(float(np.percentile(z_arr, 96)), 1e-4)
    intonatie = np.clip(z_arr / z_hi, 0.0, 1.0)

    clar = np.array(claritate_list, dtype=np.float32)
    penalizare_bubuit = np.where(clar < 0.18, 0.45, 1.0)

    # Detectie 'pauza dramatica + explozie vocala': secunda anterioara linistita, secunda curenta vie
    contrast_atac = np.zeros_like(vol_norm)
    if len(vol_norm) > 2:
        contrast_atac[1:] = np.clip(vol_norm[1:] - vol_norm[:-1], 0.0, 1.0)
        contrast_atac[2:] = np.maximum(contrast_atac[2:],
                                       np.clip(vol_norm[2:] - vol_norm[:-2], 0.0, 1.0) * 0.85)

    wow = (0.42 * vol_norm + 0.35 * intonatie + 0.23 * contrast_atac) * penalizare_bubuit
    return [round(float(val), 3) for val in np.clip(wow, 0.0, 1.0)]


def analizeaza_vizual_rapid(cale: Path, durata: float = 0.0) -> list:
    """Intoarce scorul de dinamica vizuala [0..1] pe fiecare secunda (actiune, miscare in cadru,
    schimbari de unghi, gestica). Pe fisiere foarte lungi (>40 min) foloseste decodare ultra-rapida."""
    W_MIC, H_MIC = 160, 90
    hw = ["-hwaccel", "cuda"] if hardware.suporta_hwaccel_cuda() else []
    skip = ["-skip_frame", "nokey"] if durata > 2400 and not hw else []
    p = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-nostdin", *hw, *skip, "-i", str(cale),
         "-an", "-vf", f"fps=1,scale={W_MIC}:{H_MIC}",
         "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
        stdout=subprocess.PIPE
    )
    marime = W_MIC * H_MIC * 3
    prev = None
    miscare = []
    try:
        while True:
            buf = p.stdout.read(marime)
            if len(buf) < marime:
                break
            cadru = np.frombuffer(buf, np.uint8).reshape(H_MIC, W_MIC, 3).astype(np.float32)
            if prev is None:
                miscare.append(0.0)
            else:
                dif = float(np.mean(np.abs(cadru - prev)))
                scor_m = min(dif / 22.0, 1.0) if dif < 48.0 else 0.75
                miscare.append(scor_m)
            prev = cadru
    finally:
        if p.stdout:
            p.stdout.close()
        p.wait()
    if not miscare:
        return []
    arr = np.array(miscare, dtype=np.float32)
    # Netezire usoara pe 3 secunde ca sa surprinda secvente de actiune (ex. o serie la sala)
    if len(arr) >= 3:
        arr = np.convolve(arr, np.array([0.25, 0.5, 0.25], dtype=np.float32), mode="same")
    hi = max(float(np.percentile(arr, 95)), 1e-3)
    return [round(float(x), 3) for x in np.clip(arr / hi, 0.0, 1.0)]


def fereastra_medie(serie: list, a: float, b: float):
    """Scorul unei serii pe secunde in [a, b] (65% varfurile + 35% media)."""
    if not serie:
        return None
    ia, ib = max(int(a), 0), min(int(b) + 1, len(serie))
    bucata = sorted(serie[ia:ib], reverse=True)
    if not bucata:
        return None
    varf = bucata[:max(1, len(bucata) * 3 // 10)]
    return round(0.65 * (sum(varf) / len(varf)) + 0.35 * (sum(bucata) / len(bucata)), 3)


def scor_narativ_local(cuvinte_seg: list, limba: str = "ro") -> dict:
    """Evalueaza calitatea narativa si factorul WOW al textului (0-100), independent de API-uri."""
    if not cuvinte_seg:
        return {"hook": 30, "continut": 30, "motive": []}
    lb = (limba or "ro").split("-")[0]
    raw_words = [w["t"] for w in cuvinte_seg]
    tokens = [curat(t) for t in raw_words if curat(t)]
    text_complet = " ".join(raw_words)
    n = max(len(tokens), 1)

    # 1. Evaluare HOOK (primele ~8 cuvinte / primele 3 secunde)
    primele = tokens[:9]
    hook_rad = HOOK_PUTERNIC_RO if lb == "ro" else HOOK_PUTERNIC_EN
    pov_rad = WOW_POVESTE_RO if lb == "ro" else WOW_POVESTE_EN
    con_rad = CONTRAST_RO if lb == "ro" else CONTRAST_EN

    hook = 48.0
    motive = []
    if any(any(p.startswith(r) for r in hook_rad) for p in primele):
        hook += 22.0
        motive.append("cârlig direct în primele 3s")
    if "?" in " ".join(raw_words[:12]):
        hook += 14.0
        motive.append("întrebare care deschide curiozitatea")
    if any(re.search(r"\d", w) for w in raw_words[:10]):
        hook += 14.0
    if primele and primele[0] in ("si", "deci", "pai", "iar", "and", "so", "well"):
        hook -= 15.0

    # 2. Evaluare CONTINUT WOW (cifre concrete, poveste/emotie, contrast/rasturnare)
    continut = 42.0
    nr_cifre = sum(1 for w in raw_words if re.search(r"\d", w))
    unitati = sum(1 for t in tokens if any(t.startswith(u) for u in (
        "euro", "lei", "ron", "mii", "milio", "kg", "kilogram", "ani", "procent", "ora", "ore",
        "dollar", "million", "thousand", "percent", "years"
    )))
    if nr_cifre or unitati:
        continut += min(18.0, (nr_cifre + unitati) * 7.0)
        motive.append("detalii/cifre concrete")

    lovituri_poveste = sum(1 for t in tokens if any(t.startswith(r) for r in pov_rad))
    if lovituri_poveste:
        continut += min(24.0, lovituri_poveste * 6.5)
        motive.append("poveste/impact emoțional puternic")

    lovituri_contrast = sum(1 for t in tokens if t in con_rad or any(t.startswith(r) for r in con_rad))
    if lovituri_contrast:
        continut += min(12.0, lovituri_contrast * 4.5)
        motive.append("răsturnare de situație/contrast")

    # Ritm de vorbire sanatos si final inchis
    dur = max(cuvinte_seg[-1]["e"] - cuvinte_seg[0]["s"], 1.0)
    cps = n / dur
    if 2.1 <= cps <= 3.9:
        continut += 6.0
    if re.search(r"[.!]$", text_complet.strip()):
        continut += 5.0

    return {
        "hook": int(round(min(max(hook, 15.0), 99.0))),
        "continut": int(round(min(max(continut, 15.0), 99.0))),
        "motive": motive[:3],
    }


def ollama_activ() -> tuple:
    """Verifica in 0.2s daca serverul local Ollama ruleaza si ce model Qwen/Llama are instalat."""
    try:
        req = urllib.request.Request(f"{OLLAMA_URL}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=0.35) as r:
            date = json.loads(r.read().decode("utf-8"))
        modele = [m.get("name", "") for m in date.get("models") or []]
        if not modele:
            return True, None
        tinta = hardware.model_llm_recomandat()
        for preferat in (tinta, "qwen2.5:7b", "qwen2.5:3b", "qwen2.5", "llama3.2", "llama3.1", "mistral"):
            for m in modele:
                if m.startswith(preferat):
                    return True, m
        return True, modele[0]
    except Exception:  # noqa: BLE001
        return False, None


def rafineaza_cu_llm_local(candidati: list, limba: str = "ro") -> list:
    """Daca Ollama local are un model instalat, re-evalueaza semantic top candidati (100% offline)
    si descarca imediat modelul din VRAM la ultimul apel (keep_alive=0)."""
    pornit, model = ollama_activ()
    if not pornit or not model or not candidati:
        return candidati

    top = candidati[:8]
    fragmente = [
        {"idx": idx, "durata_s": round(c.get("durata") or (c["end"] - c["start"]), 1),
         "text": (c.get("text") or "")[:650]}
        for idx, c in enumerate(top)
    ]
    prompt = (
        "Ești un editor profesionist de Shorts/Reels/TikTok. Evaluează următoarele fragmente "
        "extrase dintr-un video și dă fiecăruia un scor de la 0 la 100 pentru potențialul viral/WOW "
        "(cârlig în primele secunde, poveste emoționantă sau șocantă, informație rară/cifre, "
        "claritate fără context extern). Răspunde STRICT în JSON valid de forma:\n"
        '{"rezultate": [{"idx": 0, "hook": 85, "continut": 90, "motiv": "explicație scurtă în română"}]}\n\n'
        f"Fragmente ({limba}):\n" + json.dumps(fragmente, ensure_ascii=False)
    )
    payload = json.dumps({
        "model": model,
        "prompt": prompt,
        "format": "json",
        "stream": False,
        "keep_alive": 0,   # elibereaza 100% din placa video imediat dupa raspuns!
        "options": {"temperature": 0.15, "num_predict": 700},
    }).encode("utf-8")

    try:
        req = urllib.request.Request(
            f"{OLLAMA_URL}/api/generate", data=payload,
            headers={"Content-Type": "application/json"}, method="POST"
        )
        with urllib.request.urlopen(req, timeout=45) as resp:
            brut = json.loads(resp.read().decode("utf-8")).get("response", "{}")
        date = json.loads(brut)
        harta = {int(x["idx"]): x for x in (date.get("rezultate") or []) if "idx" in x}
        for idx, c in enumerate(top):
            if idx in harta:
                r = harta[idx]
                h_llm = min(max(int(r.get("hook", c.get("scor_hook", 65))), 10), 99)
                c_llm = min(max(int(r.get("continut", c.get("scor_continut", 65))), 10), 99)
                c["scor_hook"] = round(0.35 * c.get("scor_hook", h_llm) + 0.65 * h_llm)
                c["scor_continut"] = round(0.35 * c.get("scor_continut", c_llm) + 0.65 * c_llm)
                if r.get("motiv"):
                    c["motiv_wow"] = str(r["motiv"]).strip()[:160]
                _recalculeaza_total(c)
        candidati[:8] = top
        candidati.sort(key=lambda x: -x.get("scor_wow", x.get("scor", 0)))
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, OSError):
        pass
    return candidati


def _recalculeaza_total(c: dict) -> dict:
    hook = c.get("scor_hook", 60)
    cont = c.get("scor_continut", 60)
    aud = c.get("scor_audio", 55)
    viz = c.get("scor_vizual", 55)
    heat = c.get("caldura")
    total = 0.28 * hook + 0.34 * cont + 0.22 * aud + 0.16 * viz
    if heat is not None:
        total = 0.92 * total + 0.08 * (heat * 100.0)   # Most replayed e doar bonus mic optional!
    c["scor_wow"] = int(round(min(max(total, 10.0), 99.0)))
    c["scor"] = round(c["scor_wow"] / 5.0, 2)          # compatibil cu pragul intern (PRAG=3.0)
    return c


def imbogateste_candidat(c: dict, cuvinte_seg: list, limba: str = "ro",
                         serie_audio: list = None, serie_vizual: list = None,
                         caldura: float = None) -> dict:
    """Calculeaza scorurile WOW (0-100) pentru un candidat (audio + vizual + narativ)."""
    nar = scor_narativ_local(cuvinte_seg, limba)
    a_val = fereastra_medie(serie_audio, c["start"], c["end"])
    v_val = fereastra_medie(serie_vizual, c["start"], c["end"])

    c["scor_hook"] = nar["hook"]
    c["scor_continut"] = nar["continut"]
    c["scor_audio"] = int(round(35 + 64 * a_val)) if a_val is not None else 58
    c["scor_vizual"] = int(round(35 + 64 * v_val)) if v_val is not None else 58
    if caldura is not None:
        c["caldura"] = round(caldura, 2)

    motive = list(nar["motive"])
    if a_val is not None and a_val >= 0.62:
        motive.append("intonație/energie vocală intensă")
    if v_val is not None and v_val >= 0.62:
        motive.append("acțiune vizuală dinamică")
    if not motive:
        motive.append("idee completă cu ritm clar")
    c["motiv_wow"] = " + ".join(motive[:3]).capitalize()
    return _recalculeaza_total(c)
