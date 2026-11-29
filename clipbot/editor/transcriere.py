"""Transcriere cu faster-whisper, cuvant cu cuvant. Rezultatul se salveaza langa sursa
(<nume>.words.json) si poate fi corectat manual; la rularea urmatoare se refoloseste."""
import json
import subprocess
import time
from functools import lru_cache
from pathlib import Path

from ..comun import EroareClip

DIACRITICE = str.maketrans({"ş": "ș", "ţ": "ț", "Ş": "Ș", "Ţ": "Ț"})


def _audio(sursa: Path):
    import numpy as np
    p = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(sursa), "-vn", "-f", "f32le",
                        "-ac", "1", "-ar", "16000", "-"], capture_output=True)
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
    """Lipeste formele cu cratima rupte de Whisper: 'într' + '-un' -> 'într-un'."""
    rezultat = []
    for w in lista:
        if rezultat and (w["t"].startswith("-") or rezultat[-1]["t"].endswith("-")) \
                and w["s"] - rezultat[-1]["e"] < 0.3:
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


def cuvinte(sursa: Path, cfg: dict) -> list:
    cache = sursa.with_suffix(".words.json")
    if cache.exists():
        return unifica(json.loads(cache.read_text(encoding="utf-8-sig")))
    t = cfg["transcriere"]
    model = _model(t["model"], t["dispozitiv"], t["tip"], t.get("fire", 0))
    audio = _audio(sursa)
    durata = len(audio) / 16000
    puncte = _taieturi(audio)
    rezultat, start = [], time.time()
    for a, b in zip(puncte, puncte[1:]):
        offset = a / 16000
        segmente, _ = model.transcribe(
            audio[a:b], language=t["limba"], word_timestamps=True, vad_filter=True,
            beam_size=t.get("beam", 5), condition_on_previous_text=False,
            initial_prompt=t.get("prompt") or None)
        for s in segmente:
            for w in s.words or []:
                text = w.word.strip().translate(DIACRITICE)
                if text:
                    rezultat.append({"s": round(w.start + offset, 3), "e": round(w.end + offset, 3),
                                     "t": text, "p": round(w.probability, 3)})
        if durata > 300:
            print(f"  transcris {b / 16000 / 60:.0f} din {durata / 60:.0f} min "
                  f"({time.time() - start:.0f} s)", flush=True)
    tmp = cache.with_suffix(".tmp")
    tmp.write_text(json.dumps(rezultat, ensure_ascii=False, indent=0), encoding="utf-8")
    tmp.replace(cache)
    return unifica(rezultat)
