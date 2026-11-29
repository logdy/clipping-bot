"""Transcriere cu faster-whisper, cuvant cu cuvant, in orice limba (detectata automat sau
data). Rezultatul se salveaza langa sursa (<nume>.words.json) si poate fi corectat manual;
la rularea urmatoare se refoloseste."""
import json
import subprocess
import time
from functools import lru_cache
from pathlib import Path

from ..comun import EroareClip

DIACRITICE = str.maketrans({"ş": "ș", "ţ": "ț", "Ş": "Ș", "Ţ": "Ț"})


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


@lru_cache(maxsize=1)
def _model(nume: str, dispozitiv: str, tip: str, fire: int):
    from faster_whisper import WhisperModel
    print(f"Încarc modelul Whisper '{nume}' (prima dată se descarcă, ~1,6 GB)...", flush=True)
    return WhisperModel(nume, device=dispozitiv, compute_type=tip, cpu_threads=fire)


PROMPT = {"ro": "Transcriere în limba română, cu diacritice și punctuație corectă."}


def _cache(sursa: Path, start, durata) -> Path:
    if start is None and durata is None:
        return sursa.with_suffix(".words.json")
    a, b = int(start or 0), int((start or 0) + (durata or 0))
    return sursa.with_name(f"{sursa.stem}_{a:05}-{b:05}.words.json")


def citeste(cache: Path):
    """(cuvinte, limba) dintr-un fisier .words.json (si formatul vechi, lista simpla)."""
    date = json.loads(cache.read_text(encoding="utf-8-sig"))
    if isinstance(date, list):
        return unifica(date), None
    return unifica(date["cuvinte"]), date.get("limba")


def transcrie(sursa: Path, cfg: dict, limba: str = None, start: float = None,
              durata: float = None, prompt: str = None):
    """(cuvinte, limba). Cu start/durata transcrie doar acea bucata din fisier (timpii raman
    relativi la start). limba None/"auto" = detectata de Whisper pe prima bucata."""
    cache = _cache(sursa, start, durata)
    if cache.exists():
        return citeste(cache)
    t = cfg["transcriere"]
    limba = None if limba in (None, "", "auto") else limba
    if limba is None and t.get("limba") not in (None, "", "auto"):
        limba = t["limba"]
    model = _model(t["model"], t["dispozitiv"], t["tip"], t.get("fire", 0))
    audio = _audio(sursa, start, durata)
    if len(audio) < 1600:
        raise EroareClip(f"{sursa.name}: nu are sunet în intervalul cerut.")
    lungime = len(audio) / 16000
    puncte = _taieturi(audio)
    rezultat, t0 = [], time.time()
    for a, b in zip(puncte, puncte[1:]):
        offset = a / 16000
        indiciu = prompt if prompt is not None else (t.get("prompt") if limba == "ro" else None)
        segmente, info = model.transcribe(
            audio[a:b], language=limba, word_timestamps=True, vad_filter=True,
            beam_size=t.get("beam", 5), condition_on_previous_text=False,
            initial_prompt=indiciu or PROMPT.get(limba))
        if limba is None:
            limba = info.language           # o detectam o data, apoi o pastram
            print(f"   limba detectată: {limba} ({info.language_probability:.0%})", flush=True)
        for s in segmente:
            for w in s.words or []:
                text = w.word.strip().translate(DIACRITICE)
                if text:
                    rezultat.append({"s": round(w.start + offset, 3), "e": round(w.end + offset, 3),
                                     "t": text, "p": round(w.probability, 3)})
        if lungime > 300:
            print(f"  transcris {b / 16000 / 60:.0f} din {lungime / 60:.0f} min "
                  f"({time.time() - t0:.0f} s)", flush=True)
    tmp = cache.with_suffix(".tmp")
    tmp.write_text(json.dumps({"limba": limba, "cuvinte": rezultat}, ensure_ascii=False,
                              indent=0), encoding="utf-8")
    tmp.replace(cache)
    return unifica(rezultat), limba


def cuvinte(sursa: Path, cfg: dict, limba: str = None) -> list:
    return transcrie(sursa, cfg, limba)[0]
