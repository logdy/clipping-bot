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
RUBRICA_WOW = (
    "Publicul: tineri din România sub 25 de ani care dau scroll. Judecă TOT fragmentul, nu doar "
    "începutul: cât de mult îi ține până la final. Punctează mult: bârfă și discuții despre alți "
    "oameni sau influenceri, flirt și momente picante sau obraznice, ceartă și dramă, reacții "
    "puternice, umor, surprize, miză (bani, premii), întrebări care te fac să aștepți răspunsul. "
    "Scor mic doar pentru: momente plictisitoare fără emoție, explicații lungi, reclame sau "
    "anunțuri de concurs."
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
    """Hook + continut + retentie (0-100) pe TOT clipul, gandit pentru tinerii din Romania:
    barfa, picant, drama, soc/miza, umor, curiozitate (vezi retentie.py)."""
    from . import retentie
    r = retentie.analizeaza(cuvinte_seg, limba)
    if not cuvinte_seg:
        return r
    lb = (limba or "ro").split("-")[0]
    raw_words = [w["t"] for w in cuvinte_seg]
    tokens = [curat(t) for t in raw_words if curat(t)]
    hook, continut = float(r["hook"]), float(r["continut"])
    hook_rad = HOOK_PUTERNIC_RO if lb == "ro" else HOOK_PUTERNIC_EN
    con_rad = CONTRAST_RO if lb == "ro" else CONTRAST_EN
    if any(any(p.startswith(x) for x in hook_rad) for p in tokens[:9]):
        hook += 6.0
    # numere diferite (aceeasi varsta repetata de 3 ori nu e "detaliu concret")
    nr_cifre = len({re.sub(r"\D", "", w) for w in raw_words if re.search(r"\d", w)})
    continut += min(8.0, nr_cifre * 3.0)
    contrast = sum(1 for t in tokens if t in con_rad or any(t.startswith(x) for x in con_rad))
    continut += min(8.0, contrast * 2.5)                 # ironie / rasturnare
    lim = lambda x: int(round(min(max(x, 15.0), 99.0)))  # noqa: E731
    return {**r, "hook": lim(hook), "continut": lim(continut)}


def ollama_activ() -> tuple:
    """(pornit, model): Ollama ruleaza si ce model se foloseste (vezi llm.py)."""
    from . import llm
    model, _ = llm.stare(porneste=False)
    return (llm._modele_instalate() is not None), model


def rafineaza_cu_llm_local(candidati: list, limba: str = "ro") -> list:
    """Daca Ollama local are un model instalat, re-evalueaza semantic top candidati (100% offline)
    si descarca imediat modelul din VRAM la ultimul apel (keep_alive=0)."""
    from . import llm
    model = llm.disponibil()
    if not model or not candidati:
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
        "claritate fără context extern). " + RUBRICA_WOW + " Răspunde STRICT în JSON valid de forma:\n"
        '{"rezultate": [{"idx": 0, "hook": 0-100, "continut": 0-100, "motiv": "..."}, '
        '{"idx": 1, "hook": 0-100, "continut": 0-100, "motiv": "..."}]}\n'
        f"Pune în listă CÂTE UN obiect pentru FIECARE fragment (idx de la 0 la {len(fragmente) - 1}), "
        "inclusiv pentru cele slabe, cu scor mic.\n"
        "motiv =o propoziție în română cu ce anume îi va plăcea publicului din acel fragment "
        "(nu o critică, nu repeta aceste instrucțiuni).\n\n"
        f"Fragmente ({limba}):\n" + json.dumps(fragmente, ensure_ascii=False)
    )
    from . import llm
    date = llm.cheama_json(prompt, model, pastreaza=False, max_tokeni=700, timeout=60,
                           schema=llm.SCHEMA_WOW)
    try:
        harta = {int(x["idx"]): x for x in ((date or {}).get("rezultate") or []) if "idx" in x}
        for idx, c in enumerate(top):
            if idx in harta:
                r = harta[idx]
                h_llm = min(max(int(r.get("hook", c.get("scor_hook", 65))), 10), 99)
                c_llm = min(max(int(r.get("continut", c.get("scor_continut", 65))), 10), 99)
                c["scor_hook"] = round(0.5 * c.get("scor_hook", h_llm) + 0.5 * h_llm)   # AI-ul mic variaza: regulile stabilizeaza
                c["scor_continut"] = round(0.5 * c.get("scor_continut", c_llm) + 0.5 * c_llm)
                # modelul mic copiaza uneori exemplul ("Explicație scurtă în română")
                motiv = llm.text_sigur(str(r.get("motiv") or ""), c.get("text") or "")
                alte = [x.get("text") or "" for k, x in enumerate(top) if k != idx]
                if motiv and motiv_potrivit(motiv, c.get("text") or "", alte):
                    c["motiv_wow"] = motiv[:160]
                _recalculeaza_total(c)
        candidati[:8] = top
        candidati.sort(key=lambda x: -x.get("scor_wow", x.get("scor", 0)))
    except (ValueError, KeyError, TypeError):
        pass
    return candidati


def _radacini_motiv(text: str) -> set:
    return {curat(w)[:5] for w in text.split() if len(curat(w)) >= 5}


def motiv_potrivit(motiv: str, text: str, alte_texte: list) -> bool:
    """AI-ul mic pune uneori motivul unui fragment la toate ("a castigat Mercedesul" si la barfa):
    motivul trebuie sa aiba cuvinte din fragmentul lui, macar cat din oricare alt fragment."""
    m = _radacini_motiv(motiv)
    propriu = len(m & _radacini_motiv(text))
    # motiv general ("o sa-i amuze pe toti") e ok; respins doar cand descrie alt fragment
    return all(propriu >= len(m & _radacini_motiv(t)) for t in alte_texte)


def _recalculeaza_total(c: dict) -> dict:
    hook = c.get("scor_hook", 60)
    cont = c.get("scor_continut", 60)
    aud = c.get("scor_audio", 55)
    viz = c.get("scor_vizual", 55)
    heat = c.get("caldura")
    ret = c.get("scor_retentie", round(0.5 * hook + 0.5 * cont))
    # tot clipul conteaza: hook 25%, continut 30%, retentie 20%, voce 15%, imagine 10%
    total = 0.25 * hook + 0.30 * cont + 0.20 * ret + 0.15 * aud + 0.10 * viz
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
    c["scor_retentie"] = nar.get("retentie", 50)
    c["etichete_wow"] = nar.get("etichete", [])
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
