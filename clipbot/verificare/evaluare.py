"""Masoara un model / o setare Whisper pe setul de test verificat de om (vezi cauta.py).

Fiecare loc verificat are sunetul lui (WAV) si textul corect scris de om. Modelul transcrie din
nou doar acea bucata, iar rezultatul se compara cu textul corect (WER = cuvinte gresite / total).
Pentru comparatie se arata si textul pe care l-a scris botul (in clip) si varianta YouTube.

Nota: botul transcrie emisiunea intreaga, cu textul de dinainte drept context; aici fiecare bucata
are cateva secunde. Ca sa semene cu botul, promptul primeste textul de dinainte din clip
(`--fara-context` il scoate). Comparatia corecta intre modele este pe ACEEASI rulare de aici
(ex. turbo vs. alt model), nu fata de textul botului."""
import json
import re
import time
import wave
from pathlib import Path

from .. import hardware, store
from ..comun import config
from ..editor.lexicon import fara_diacritice
from . import cauta

_CEDILA = str.maketrans({"ş": "ș", "ţ": "ț", "Ş": "Ș", "Ţ": "Ț"})
MODELE_FW = {"tiny", "base", "small", "medium", "large-v1", "large-v2", "large-v3",
             "large-v3-turbo", "turbo", "distil-large-v3"}


def normalizeaza(text: str, diacritice: bool = True) -> list:
    """Cuvintele pentru WER: litere mici, fara punctuatie; „într-un” = „într un”."""
    t = (text or "").translate(_CEDILA).lower()
    t = re.sub(r"[-‐–'’`]", " ", t)
    t = re.sub(r"[^\w\s]", " ", t)
    if not diacritice:
        t = fara_diacritice(t)
    return t.split()


def distanta(ref: list, hyp: list) -> int:
    """Numarul minim de cuvinte inlocuite + sterse + adaugate (Levenshtein pe cuvinte)."""
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h))
        prev = cur
    return prev[-1]


def scor(perechi: list) -> dict:
    """perechi = [(referinta, ipoteza)] -> WER cu diacritice, fara diacritice, fraze perfecte."""
    total = gresit = gresit_fd = perfecte = 0
    for ref, hyp in perechi:
        r, h = normalizeaza(ref), normalizeaza(hyp)
        d = distanta(r, h)
        total += len(r)
        gresit += d
        gresit_fd += distanta(normalizeaza(ref, False), normalizeaza(hyp, False))
        perfecte += d == 0
    return {"fraze": len(perechi), "cuvinte": total,
            "wer": round(100 * gresit / total, 1) if total else None,
            "wer_fara_diacritice": round(100 * gresit_fd / total, 1) if total else None,
            "perfecte": perfecte}


def citeste_wav(cale: Path):
    import numpy as np
    with wave.open(str(cale), "rb") as f:
        sr, n, canale = f.getframerate(), f.getnframes(), f.getnchannels()
        date = np.frombuffer(f.readframes(n), np.int16).astype(np.float32) / 32768.0
    if canale > 1:
        date = date.reshape(-1, canale).mean(axis=1)
    if sr != 16000:
        raise ValueError(f"{cale.name}: {sr} Hz (aștept 16000)")
    return date


def folder_modele() -> Path:
    return store.RADACINA / "modele"


def rezolva_model(nume: str) -> str:
    """Nume faster-whisper ("large-v3-turbo"), folder CTranslate2 sau model Hugging Face.
    Un model Hugging Face in format transformers (ex. IonGrozea/whisper-large-v3-turbo-ro) se
    converteste o singura data in modele/<nume>-ct2 (float16), ca sa ruleze pe placa video."""
    if nume in MODELE_FW or Path(nume, "model.bin").is_file():
        return nume
    tinta = folder_modele() / (re.sub(r"[^\w.-]", "_", nume) + "-ct2")
    if (tinta / "model.bin").is_file():
        return str(tinta)
    if "/" not in nume:
        return nume
    try:
        from huggingface_hub import list_repo_files
        fisiere = set(list_repo_files(nume))
    except Exception as e:  # noqa: BLE001
        raise SystemExit(f"Nu găsesc modelul {nume} pe Hugging Face: {e}") from e
    if "model.bin" in fisiere:          # e deja in format CTranslate2 (faster-whisper)
        return nume
    try:
        from ctranslate2.converters import TransformersConverter
        import transformers  # noqa: F401
        import torch  # noqa: F401
    except ImportError as e:
        raise SystemExit(
            f"{nume} e în format transformers și trebuie convertit o dată pentru faster-whisper.\n"
            "Instalează uneltele de conversie (o singură dată, ~1 GB, doar CPU):\n"
            "  .venv\\Scripts\\python.exe -m pip install transformers torch "
            "--extra-index-url https://download.pytorch.org/whl/cpu\n"
            f"apoi rulează din nou. ({e})") from e
    print(f"Convertesc {nume} în {tinta} (float16, o singură dată, câteva minute)...", flush=True)
    copiaza = [f for f in ("tokenizer.json", "preprocessor_config.json") if f in fisiere]
    tinta.parent.mkdir(parents=True, exist_ok=True)
    TransformersConverter(nume, copy_files=copiaza, load_as_float16=True).convert(
        str(tinta), quantization="float16", force=True)
    if not (tinta / "tokenizer.json").is_file():
        # fara el, faster-whisper ia tokenizerul vechi (whisper-tiny), cu alte numere pentru
        # limbi la large-v3/turbo => text gresit. Il scriu din tokenizerul modelului.
        from transformers import AutoTokenizer
        AutoTokenizer.from_pretrained(nume, use_fast=True).backend_tokenizer.save(
            str(tinta / "tokenizer.json"))
    return str(tinta)


def transcrie_itemi(itemi: list, model_nume: str, context: bool = True, beam: int = 5,
                    audio_context: bool = False, dispozitiv: str = None, progres=print) -> list:
    """Textul modelului pentru fiecare loc. audio_context=True: transcrie tot sunetul (cu cele
    ~3 s de context) si pastreaza cuvintele din fereastra verificata."""
    from ..editor import transcriere
    t = dict(config().get("transcriere") or {})
    if dispozitiv:
        t["dispozitiv"] = dispozitiv
    cale = rezolva_model(model_nume)
    profil = {**hardware.profil_whisper({**t, "model": cale}), "model": cale, "beam": beam}
    model, profil = transcriere._obtine_model(profil)
    folder = cauta.folder_set()
    rezultat, t0 = [], time.time()
    for k, x in enumerate(itemi):
        audio = citeste_wav(folder / x["audio"])
        a, b = x["tinta"]
        prompt = transcriere.PROMPT["ro"]
        if x.get("titlu_sursa"):
            prompt += f" Din: {x['titlu_sursa'][:120]}."
        if context and x.get("context"):
            prompt += " " + x["context"][-300:]
        if audio_context:
            segmente, _ = model.transcribe(audio, language="ro", beam_size=profil["beam"],
                                           vad_filter=False, word_timestamps=True,
                                           condition_on_previous_text=False,
                                           initial_prompt=prompt)
            cuv = [w.word for s in segmente for w in (s.words or [])
                   if a - 0.1 <= (w.start + w.end) / 2 <= b + 0.1]
            text = cauta.text([c.strip() for c in cuv])
        else:
            segmente, _ = model.transcribe(audio[int(a * 16000):int(b * 16000)], language="ro",
                                           beam_size=profil["beam"], vad_filter=False,
                                           condition_on_previous_text=False,
                                           initial_prompt=prompt)
            text = " ".join(s.text.strip() for s in segmente).strip()
        rezultat.append(text.translate(_CEDILA))
        if (k + 1) % 25 == 0:
            progres(f"   {k + 1}/{len(itemi)} ({time.time() - t0:.0f} s)")
    transcriere.descarca_model()
    return rezultat


def _rand(nume: str, s: dict) -> str:
    if not s["fraze"]:
        return f"  {nume:<44} (nimic de măsurat)"
    return (f"  {nume:<44} WER {s['wer']:>5.1f}%   fără diacritice {s['wer_fara_diacritice']:>5.1f}%"
            f"   fraze perfecte {s['perfecte']}/{s['fraze']}")


def evalueaza(modele: list, context: bool = True, beam: int = 5, audio_context: bool = False,
              dispozitiv: str = None) -> dict:
    itemi = cauta.set_de_test()
    if not itemi:
        raise SystemExit("Setul de test e gol: verifică întâi câteva locuri în pagina "
                         "„python -m clipbot verifica”.")
    print(f"Set de test: {len(itemi)} locuri verificate, "
          f"{sum(len(normalizeaza(x['referinta'])) for x in itemi)} cuvinte.\n", flush=True)
    rezultate = {"bot (textul din clip)": [x["whisper"] for x in itemi]}
    for m in modele:
        print(f"Transcriu cu {m}...", flush=True)
        rezultate[m] = transcrie_itemi(itemi, m, context, beam, audio_context, dispozitiv)

    grupuri = {"toate": lambda x: True,
               "încredere mică": lambda x: "incredere" in x["motive"],
               "YouTube diferă": lambda x: "youtube" in x["motive"],
               "control": lambda x: "control" in x["motive"]}
    raport = {"timp": int(time.time()), "fraze": len(itemi), "setari": {
        "context": context, "beam": beam, "audio_context": audio_context}, "scoruri": {}}
    for g, filtru in grupuri.items():
        idx = [k for k, x in enumerate(itemi) if filtru(x)]
        if not idx:
            continue
        print(f"\n{g} ({len(idx)} locuri):")
        cu_yt = [k for k in idx if itemi[k].get("youtube")]
        for nume, texte in rezultate.items():
            s = scor([(itemi[k]["referinta"], texte[k]) for k in idx])
            raport["scoruri"].setdefault(nume, {})[g] = s
            print(_rand(nume, s))
        if cu_yt:
            s = scor([(itemi[k]["referinta"], itemi[k]["youtube"]) for k in cu_yt])
            print(_rand(f"YouTube (doar cele {len(cu_yt)} cu variantă)", s))
    raport["detalii"] = [{"id": x["id"], "referinta": x["referinta"],
                          **{n: t[k] for n, t in rezultate.items()}}
                         for k, x in enumerate(itemi)]
    folder = cauta.folder_set() / "rezultate"
    folder.mkdir(parents=True, exist_ok=True)
    nume = time.strftime("%Y-%m-%d_%H%M") + "_" + "_".join(
        re.sub(r"[^\w.-]", "_", m)[-30:] for m in modele) + ".json"
    (folder / nume).write_text(json.dumps(raport, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nDetaliile (text cu text) sunt în {folder / nume}")
    return raport
