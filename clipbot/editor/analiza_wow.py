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


LITERE = "ABCDEFGH"
TEXT_INCEPUT, TEXT_FINAL = 550, 400   # caractere aratate AI-ului din fiecare capat


def _taie_la_cuvant(text: str, n: int, de_la_final: bool = False) -> str:
    if len(text) <= n:
        return text
    if de_la_final:
        bucata = text[-n:]
        return bucata[bucata.find(" ") + 1:] if " " in bucata[:40] else bucata
    bucata = text[:n]
    return bucata[:bucata.rfind(" ")] if " " in bucata[-40:] else bucata


def text_pentru_clasament(text: str) -> dict:
    """Ce vede AI-ul din fiecare candidat la clasamentul final: inceputul (carligul) SI finalul
    (poanta / reactia). Inainte primea doar primele 650 de caractere si judeca finalul pe un text
    taiat inainte de poanta. Mijlocul se sare doar cand textul e prea lung."""
    text = " ".join((text or "").split())
    if len(text) <= TEXT_INCEPUT + TEXT_FINAL:
        # textul intreg incape; `final` repeta ultimele ~200 de caractere, ca AI-ul sa gaseasca
        # acelasi camp la toti candidatii
        return {"inceput": text, "final": _taie_la_cuvant(text, 200, de_la_final=True)}
    return {"inceput": _taie_la_cuvant(text, TEXT_INCEPUT) + " [...]",
            "final": "[...] " + _taie_la_cuvant(text, TEXT_FINAL, de_la_final=True)}


def note_din_clasament(clasament: list, n: int) -> dict:
    """{idx: nota 40-95} din ordinea data de AI (primul = cel mai bun). Literele lipsa sau
    inventate se ignora; mai putin de 2 litere valide = nu e un clasament."""
    vazute = []
    for x in clasament or []:
        lit = str(x).strip().upper()[:1]
        if lit in LITERE[:n] and lit not in vazute:
            vazute.append(lit)
    if len(vazute) < min(n, 2):
        return {}
    pas = 55.0 / max(len(vazute) - 1, 1)
    return {LITERE.index(l): round(95 - pas * poz) for poz, l in enumerate(vazute)}


def rafineaza_cu_llm_local(candidati: list, limba: str = "ro") -> list:
    """Daca Ollama local are un model instalat, AI-ul COMPARA candidatii intre ei (ii ordoneaza de
    la cel mai bun la cel mai slab) si descarca modelul din VRAM (keep_alive=0).
    Ordonarea, nu notele: qwen3:4b copia notele din exemplul promptului (0 sau 55 la toate), iar
    un clasament nu are ce copia si e exact comparatia de care e nevoie."""
    from . import llm
    model = llm.disponibil()
    if not model or not candidati:
        return candidati

    top = candidati[:8]
    # ordine amestecata (fix, ca rezultatul sa fie repetabil): daca AI-ul intoarce exact ordinea
    # in care le-a primit, nu a comparat nimic si se ignora
    import random
    prezentare = list(range(len(top)))
    random.Random(len(top) * 7919 + sum(len(c.get("text") or "") for c in top)).shuffle(prezentare)
    fragmente = [   # litera = pozitia in lista trimisa (A = primul aratat), nu indexul real
        {"id": LITERE[poz], "durata_s": round(top[idx].get("durata") or
                                              (top[idx]["end"] - top[idx]["start"]), 1),
         **text_pentru_clasament(top[idx].get("text") or "")}
        for poz, idx in enumerate(prezentare)
    ]
    litere = ", ".join(LITERE[:len(top)])
    prompt = (
        "Ești un editor profesionist de Shorts/Reels/TikTok. Compară fragmentele de mai jos, "
        "extrase dintr-un video, și ordonează-le de la cel mai bun la cel mai slab ca potențial "
        "viral/WOW. Judecă FIECARE fragment după aceleași criterii: 1) cârligul din primele "
        "secunde (`inceput`), 2) conținutul (poveste, emoție, surpriză, se înțelege fără "
        "context), 3) finalul (`final`): are poantă, reacție sau răspuns la întrebarea de la "
        "început, sau rămâne în aer? La fragmentele lungi, `[...]` marchează mijlocul sărit. "
        + RUBRICA_WOW + "\n"
        f"Răspunde STRICT în JSON: {{\"clasament\": [toate literele {litere}, în ordine, "
        "cel mai bun primul], \"motive\": {\"<litera>\": \"o propoziție în română cu ce anume "
        "îi va plăcea publicului din acel fragment\"}}\n\n"
        f"Fragmente ({limba}):\n" + json.dumps(fragmente, ensure_ascii=False)
    )
    date = llm.cheama_json(prompt, model, pastreaza=False, max_tokeni=700, timeout=90,
                           schema=llm.schema_clasament(LITERE[:len(top)])) or {}
    try:
        if "clasament" in date:
            note_poz = note_din_clasament(date.get("clasament"), len(top))   # pe pozitii aratate
            ordine = sorted(note_poz, key=lambda k: -note_poz[k])
            if len(top) >= 3 and ordine == list(range(len(ordine))):
                note_poz = {}   # a repetat ordinea primita (A, B, C...): nu a comparat nimic
            note = {prezentare[p]: v for p, v in note_poz.items()}
            motive_ai = {prezentare[LITERE.index(str(k).strip().upper()[:1])]: v
                         for k, v in (date.get("motive") or {}).items()
                         if str(k).strip().upper()[:1] in LITERE[:len(top)]}
        else:   # forma veche {"rezultate": [{idx, hook, continut, motiv}]}
            harta = scoruri_ai_valide(date.get("rezultate") or [], len(top))
            note = {i: (int(r["hook"]), int(r["continut"])) for i, r in harta.items()}
            motive_ai = {i: r.get("motiv") for i, r in harta.items()}
        for idx, c in enumerate(top):
            if idx in note:
                h_llm, c_llm = (note[idx], note[idx]) if isinstance(note[idx], int) else note[idx]
                h_llm, c_llm = min(max(h_llm, 10), 99), min(max(c_llm, 10), 99)
                # AI-ul mic variaza: regulile stabilizeaza (50/50)
                c["scor_hook"] = round(0.5 * c.get("scor_hook", h_llm) + 0.5 * h_llm)
                c["scor_continut"] = round(0.5 * c.get("scor_continut", c_llm) + 0.5 * c_llm)
                c["loc_ai"] = sorted(note, key=lambda k: -(note[k] if isinstance(note[k], int)
                                                           else sum(note[k]))).index(idx) + 1
                _recalculeaza_total(c)
            # modelul mic copiaza uneori exemplul ("Explicație scurtă în română")
            motiv = llm.text_sigur(str(motive_ai.get(idx) or ""), c.get("text") or "")
            alte = [x.get("text") or "" for k, x in enumerate(top) if k != idx]
            if motiv and motiv_potrivit(motiv, c.get("text") or "", alte):
                c["motiv_wow"] = motiv[:160]
        candidati[:8] = top
        candidati.sort(key=lambda x: -x.get("scor_wow", x.get("scor", 0)))
    except (ValueError, KeyError, TypeError, AttributeError):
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


def total_componente(c: dict) -> float:
    """WOW din componente (fara ajustarile structurale ale selectiei)."""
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
    return total


def scoruri_ai_valide(rezultate: list, n: int) -> dict:
    """{idx: rezultat} doar daca AI-ul a dat note reale. Modelul mic copia exemplul din prompt
    ("hook": 0-100 -> 0 la toate) si, amestecat 50/50 cu regulile, tragea toate clipurile la ~50:
    clasamentul final ajungea aleator. Note 0 / lipsa / aceleasi la toate = se ignora AI-ul."""
    harta = {}
    for x in rezultate:
        try:
            idx, h, c = int(x["idx"]), int(x["hook"]), int(x["continut"])
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= idx < n and 1 <= h <= 100 and 1 <= c <= 100:
            harta[idx] = x
    note = {(int(x["hook"]), int(x["continut"])) for x in harta.values()}
    if len(harta) >= 3 and len(note) == 1:
        return {}                     # aceeasi nota peste tot = a copiat exemplul, nu a judecat
    return harta


def _recalculeaza_total(c: dict) -> dict:
    """Refaca WOW-ul dupa ce s-au schimbat componentele (scor AI, voce...). `ajustare_wow` = ce a
    adaugat selectia peste componente (inceput/final pe idee intreaga, potrivirea cu momentul AI),
    ca sa nu se piarda la recalculare."""
    total = total_componente(c) + c.get("ajustare_wow", 0.0)
    c["wow_brut"] = round(total, 1)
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
    c["scor_final"] = nar.get("final", 50)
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
