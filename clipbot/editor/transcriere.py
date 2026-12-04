"""Transcriere cu faster-whisper, cuvant cu cuvant, in orice limba (detectata automat sau
data). Rezultatul se salveaza langa sursa (<nume>.words.json) si poate fi corectat manual;
la rularea urmatoare se refoloseste. Include mod rapid pentru pre-scanare si suport glosar."""
import json
import re
import subprocess
import time
from pathlib import Path

from .. import hardware
from ..comun import EroareClip

DIACRITICE = str.maketrans({"ş": "ș", "ţ": "ț", "Ş": "Ș", "Ţ": "Ț"})
_MODEL_ACTIV = {"cheie": None, "instanta": None}


def descarca_model() -> None:
    """Elibereaza modelul Whisper din VRAM/RAM inainte de LLM sau randare FFmpeg."""
    if _MODEL_ACTIV["instanta"] is not None:
        _MODEL_ACTIV["instanta"] = None
        _MODEL_ACTIV["cheie"] = None
        hardware.elibereaza_memorie()


def _audio(sursa: Path, start: float = None, durata: float = None):
    import numpy as np
    interval = (["-ss", f"{start:.3f}"] if start else []) + (["-t", f"{durata:.3f}"]
                                                             if durata else [])
    p = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", *interval, "-i", str(sursa), "-vn",
                        "-f", "f32le", "-ac", "1", "-ar", "16000", "-"], capture_output=True)
    if p.returncode:
        raise EroareClip(f"Nu pot extrage sunetul din {sursa.name}")
    return np.frombuffer(p.stdout, np.float32)


def _taieturi(audio, sr: int = 16000, bucata: int = 600, cauta: int = 8) -> list:
    """Puncte de taiere la ~10 min, mutate in cea mai linistita zona din jur."""
    import numpy as np
    puncte, n = [0], len(audio)
    t = bucata * sr
    while t < n - 60 * sr:
        a, b = max(t - cauta * sr, 0), min(t + cauta * sr, n)
        fereastra = audio[a:b]
        pas = sr // 10
        energie = [float(np.sqrt(np.mean(fereastra[k:k + pas] ** 2)))
                   for k in range(0, len(fereastra) - pas, pas)]
        t = a + int(np.argmin(energie)) * pas + pas // 2
        puncte.append(t)
        t += bucata * sr
    puncte.append(n)
    return puncte


def unifica(lista: list) -> list:
    """Lipeste formele rupte de Whisper: 'într' + '-un' -> 'într-un', 'y' + "'all" -> "y'all"."""
    rezultat = []
    for w in lista:
        prev = rezultat[-1]["t"] if rezultat else ""
        lipit = (w["t"].startswith(("-", "'", "’")) and len(w["t"]) > 1
                 and prev[-1:].isalpha()) or prev.endswith("-")
        if lipit and w["s"] - rezultat[-1]["e"] < 0.3:
            prev = rezultat[-1]
            rezultat[-1] = {**prev, "t": prev["t"] + w["t"], "e": w["e"],
                            "p": min(prev.get("p", 1), w.get("p", 1))}
        else:
            rezultat.append(dict(w))
    return rezultat


def parseaza_glosar(intrari) -> tuple:
    """Din lista/text de glosar extrage (termeni_prompt: list[str], inlocuiri: list[(regex, corect)]).
    Accepta linii simple ('TonySaik') sau reguli 'toni saic -> TonySaik'."""
    if not intrari:
        return [], []
    linii = intrari.splitlines() if isinstance(intrari, str) else list(intrari)
    termeni, inlocuiri = [], []
    for linie in linii:
        linie = str(linie).strip()
        if not linie or linie.startswith("#"):
            continue
        if "->" in linie:
            gresit, corect = [x.strip() for x in linie.split("->", 1)]
            if gresit and corect:
                termeni.append(corect)
                inlocuiri.append((gresit, corect))
        else:
            termeni.append(linie)
    return termeni, inlocuiri


def aplica_glosar(cuvinte: list, glosar) -> list:
    """Aplica inlocuirile exacte pe cuvinte (inclusiv expresii din 1-3 cuvinte)."""
    _, inlocuiri = parseaza_glosar(glosar)
    if not inlocuiri or not cuvinte:
        return cuvinte
    rez = [dict(w) for w in cuvinte]
    for gresit, corect in inlocuiri:
        parti = gresit.lower().split()
        k = len(parti)
        if k == 0:
            continue
        i = 0
        nou = []
        while i < len(rez):
            if i + k <= len(rez):
                fereastra = [ re.sub(r"^[^\w]+|[^\w]+$", "", rez[i + j]["t"]).lower()
                              for j in range(k) ]
                if fereastra == parti:
                    prim, ultim = rez[i], rez[i + k - 1]
                    sufix = re.search(r"[.,!?;:…]+$", ultim["t"])
                    txt = corect + (sufix.group(0) if sufix else "")
                    nou.append({**prim, "e": ultim["e"], "t": txt})
                    i += k
                    continue
            nou.append(rez[i])
            i += 1
        rez = nou
    return rez


def _obtine_model(profil: dict):
    from faster_whisper import WhisperModel
    hardware.activeaza_dll_cuda()
    cheie = (profil["model"], profil["dispozitiv"], profil["tip"], profil["fire"])
    if _MODEL_ACTIV["cheie"] == cheie and _MODEL_ACTIV["instanta"] is not None:
        return _MODEL_ACTIV["instanta"], profil
    descarca_model()
    print(f"Încarc modelul Whisper '{profil['model']}' pe {profil['dispozitiv'].upper()} "
          f"({profil['tip']})...", flush=True)
    try:
        m = WhisperModel(profil["model"], device=profil["dispozitiv"],
                         compute_type=profil["tip"], cpu_threads=profil["fire"])
        _MODEL_ACTIV["cheie"] = cheie
        _MODEL_ACTIV["instanta"] = m
        return m, profil
    except Exception as e:  # noqa: BLE001
        if profil["dispozitiv"] == "cuda":
            print(f"   (CUDA indisponibil pentru Whisper: {e}; trec automat pe CPU int8)",
                  flush=True)
            fb = {**profil, "dispozitiv": "cpu", "tip": "int8",
                  "fire": max((hardware.os.cpu_count() or 4) - 2, 2)}
            m = WhisperModel(fb["model"], device="cpu", compute_type="int8",
                             cpu_threads=fb["fire"])
            _MODEL_ACTIV["cheie"] = (fb["model"], "cpu", "int8", fb["fire"])
            _MODEL_ACTIV["instanta"] = m
            return m, fb
        raise


PROMPT = {"ro": "Conversație informală în limba română, vorbire rapidă, cu diacritice și "
                "punctuație corectă. Apar și cuvinte englezești."}


def alege_model_whisper(t: dict, limba, rapid: bool = False) -> str:
    """Modelul Whisper pentru transcrierea fina: `model` (turbo, rapid) doar pentru engleza;
    pentru romana si orice alta limba `model_alt` (large-v3), mult mai exact la vorbire rapida,
    accente si cuvinte rare. Pre-scanarea rapida isi alege singura un model mic."""
    if rapid or (limba or "") == "en":
        return t.get("model") or "large-v3-turbo"
    return t.get("model_alt") or t.get("model") or "large-v3-turbo"


def _cache(sursa: Path, start, durata, rapid: bool = False) -> Path:
    suf = ".rapid.words.json" if rapid else ".words.json"
    if start is None and durata is None:
        return sursa.with_name(sursa.stem + suf)
    a, b = int(start or 0), int((start or 0) + (durata or 0))
    return sursa.with_name(f"{sursa.stem}_{a:05}-{b:05}{suf}")


def citeste(cache: Path):
    """(cuvinte, limba) dintr-un fisier .words.json (si formatul vechi, lista simpla)."""
    date = json.loads(cache.read_text(encoding="utf-8-sig"))
    if isinstance(date, list):
        return unifica(date), None
    return unifica(date["cuvinte"]), date.get("limba")


def transcrie(sursa: Path, cfg: dict, limba: str = None, start: float = None,
              durata: float = None, prompt: str = None, rapid: bool = False,
              glosar=None, forteaza: bool = False):
    """(cuvinte, limba). Cu rapid=True face o pre-scanare rapida a intregului fisier pentru
    detectia momentelor WOW, fara aliniere costisitoare la nivel de cuvant."""
    cache = _cache(sursa, start, durata, rapid=rapid)
    if cache.exists() and not forteaza:
        cuv, lb = citeste(cache)
        return aplica_glosar(cuv, glosar), lb

    t = cfg["transcriere"]
    limba = None if limba in (None, "", "auto") else limba
    if limba is None and t.get("limba") not in (None, "", "auto"):
        limba = t["limba"]

    profil = hardware.profil_whisper({**t, "model": alege_model_whisper(t, limba, rapid)},
                                     rapid=rapid)
    model, profil = _obtine_model(profil)
    audio = _audio(sursa, start, durata)
    if len(audio) < 1600:
        raise EroareClip(f"{sursa.name}: nu are sunet în intervalul cerut.")
    lungime = len(audio) / 16000
    puncte = _taieturi(audio, bucata=900 if rapid else 600)
    termeni_glosar, _ = parseaza_glosar(glosar)

    rezultat, t0 = [], time.time()
    for a, b in zip(puncte, puncte[1:]):
        offset = a / 16000
        indiciu = prompt if prompt is not None else (t.get("prompt") if limba == "ro" else None)
        baza_prompt = indiciu or PROMPT.get(limba) or ""
        if termeni_glosar:
            baza_prompt = (baza_prompt + " Termeni: " + ", ".join(termeni_glosar[:40])).strip()

        segmente, info = model.transcribe(
            audio[a:b],
            language=limba,
            word_timestamps=not rapid,
            vad_filter=True,
            beam_size=profil["beam"],
            condition_on_previous_text=False,
            initial_prompt=baza_prompt or None,
        )
        if limba is None:
            limba = info.language
            print(f"   limba detectată: {limba} ({info.language_probability:.0%})", flush=True)

        for s in segmente:
            if not rapid and s.words:
                for w in s.words:
                    text = w.word.strip().translate(DIACRITICE)
                    if text:
                        rezultat.append({"s": round(w.start + offset, 3),
                                         "e": round(w.end + offset, 3),
                                         "t": text, "p": round(w.probability, 3)})
            else:
                bucati_txt = s.text.strip().translate(DIACRITICE).split()
                if not bucati_txt:
                    continue
                dur_seg = max(s.end - s.start, 0.1)
                pas_cuv = dur_seg / len(bucati_txt)
                for idx, txt in enumerate(bucati_txt):
                    ws = s.start + idx * pas_cuv + offset
                    rezultat.append({"s": round(ws, 3), "e": round(ws + pas_cuv, 3),
                                     "t": txt, "p": 0.85})
        if lungime > 300:
            print(f"  transcris {'rapid ' if rapid else ''}{b / 16000 / 60:.0f} din "
                  f"{lungime / 60:.0f} min ({time.time() - t0:.0f} s)", flush=True)

    tmp = cache.with_suffix(".tmp")
    tmp.write_text(json.dumps({"limba": limba, "cuvinte": rezultat}, ensure_ascii=False,
                              indent=0), encoding="utf-8")
    tmp.replace(cache)
    return aplica_glosar(unifica(rezultat), glosar), limba


def cuvinte(sursa: Path, cfg: dict, limba: str = None) -> list:
    return transcrie(sursa, cfg, limba)[0]
