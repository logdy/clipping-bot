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


# ---------------------------------------------------------------------------------------------
# Comparatie automata cu subtitrarea YouTube (fara verificare manuala)
# ---------------------------------------------------------------------------------------------

def adauga_text_youtube(itemi: list, data: Path = None) -> int:
    """Pune pe fiecare loc `youtube_text` = ce scrie subtitrarea YouTube exact pe acea bucata,
    recalculat din clip (merge si pe locurile gasite inainte sa existe campul)."""
    baza = (data or store.DATA) / "missions"
    clipuri = {}
    gasite = 0
    for x in itemi:
        cheie = (x["misiune"], x["clip"])
        if cheie not in clipuri:
            folder = baza / x["misiune"]
            out = folder / "output"
            recs = cauta._citeste(out / "clipuri.json", {}) or {}
            rec = recs.get(str(x["clip"])) or {}
            cuv = cauta._citeste(out / f"clip_{x['clip']:02}.words.json", None)
            if isinstance(cuv, dict):
                cuv = cuv.get("cuvinte")
            yt = cauta.cuvinte_youtube(folder, rec.get("video_id")) if cuv else []
            clipuri[cheie] = (cuv, cauta.aliniere_youtube(cuv, rec, yt) if yt else None)
        cuv, al = clipuri[cheie]
        x["youtube_text"] = None
        if not cuv or not al:
            continue
        idx = [k for k, w in enumerate(cuv) if x["a"] <= (w["s"] + w["e"]) / 2 <= x["b"]]
        if not idx:
            continue
        # aceleasi cuvinte ca atunci cand s-a gasit locul (clipul poate fi retranscris intre timp)
        if normalizeaza(cauta.text(cuv[idx[0]:idx[-1] + 1]), False) != normalizeaza(x["whisper"], False):
            continue
        x["youtube_text"] = cauta.youtube_fereastra(al, idx[0], idx[-1])
        gasite += x["youtube_text"] is not None
    return gasite


def _cu_cache(itemi: list, model: str, context: bool, beam: int, dispozitiv: str) -> list:
    """Transcrierile unui model, tinute minte in rezultate/ (a doua rulare nu mai transcrie)."""
    folder = cauta.folder_set() / "rezultate"
    folder.mkdir(parents=True, exist_ok=True)
    cale = folder / ("transcrieri_" + re.sub(r"[^\w.-]", "_", model)[-60:] + ".json")
    setari = f"context={context},beam={beam}"
    cache = cauta._citeste(cale, {}) or {}
    lipsa = [x for x in itemi if (cache.get(x["id"]) or {}).get("setari") != setari]
    if lipsa:
        print(f"Transcriu {len(lipsa)} bucăți cu {model}...", flush=True)
        for x, t in zip(lipsa, transcrie_itemi(lipsa, model, context, beam,
                                                dispozitiv=dispozitiv)):
            cache[x["id"]] = {"text": t, "setari": setari}
        cauta._scrie(cale, cache)
    else:
        print(f"{model}: transcrierile sunt deja făcute (refolosite).", flush=True)
    return [cache[x["id"]]["text"] for x in itemi]


def _dist_fd(a: str, b: str) -> int:
    return distanta(normalizeaza(a, False), normalizeaza(b, False))


def compara_youtube(modele: list, context: bool = True, beam: int = 5,
                    dispozitiv: str = None) -> dict:
    """Verdict automat: care model scrie mai aproape de subtitrarea YouTube (fara diacritice,
    YouTube nu le are). YouTube greseste si el in romana, deci e orientativ: conteaza mai ales
    duelul (unde modelele scriu diferit, care e mai aproape de YouTube)."""
    folder = cauta.folder_set()
    itemi = cauta._citeste(folder / "itemi.json", []) or []
    if not itemi:
        raise SystemExit("Nu există locuri: rulează întâi 4_VERIFICA_SUBTITRARI.bat "
                         "(poți închide pagina imediat).")
    adauga_text_youtube(itemi)
    cu_yt = [x for x in itemi if x.get("youtube_text")]
    print(f"{len(itemi)} bucăți; la {len(cu_yt)} am textul YouTube exact pe aceeași bucată.\n",
          flush=True)
    if not cu_yt:
        raise SystemExit("Nicio bucată cu subtitrare YouTube pe acest calculator "
                         "(subtitrarea stă în data/missions/<proiect>/scan/, nu se sincronizează).")
    texte = {"bot (textul din clip)": [x["whisper"] for x in cu_yt]}
    for m in modele:
        texte[m] = _cu_cache(cu_yt, m, context, beam, dispozitiv)

    print(f"\nCât de departe e fiecare de YouTube ({len(cu_yt)} bucăți, fără diacritice; "
          "mai mic = mai aproape):")
    raport = {"timp": int(time.time()), "bucati": len(cu_yt), "modele": modele, "scoruri": {}}
    for nume, t in texte.items():
        s = scor([(x["youtube_text"], h) for x, h in zip(cu_yt, t)])
        raport["scoruri"][nume] = s
        print(f"  {nume:<46} diferență {s['wer_fara_diacritice']:>5.1f}%   "
              f"identice cu YouTube {s['perfecte']}/{s['fraze']}")

    duel = None
    if len(modele) >= 2:
        a, b = modele[0], modele[1]
        castiga_a = castiga_b = egal = 0
        exemple = []
        for x, ta, tb in zip(cu_yt, texte[a], texte[b]):
            if normalizeaza(ta, False) == normalizeaza(tb, False):
                continue
            da, db = _dist_fd(x["youtube_text"], ta), _dist_fd(x["youtube_text"], tb)
            if da < db:
                castiga_a += 1
            elif db < da:
                castiga_b += 1
            else:
                egal += 1
            exemple.append({"id": x["id"], "youtube": x["youtube_text"], a: ta, b: tb,
                            "castiga": a if da < db else b if db < da else "egal"})
        total = castiga_a + castiga_b
        duel = {"a": a, "b": b, "castiga_a": castiga_a, "castiga_b": castiga_b, "egal": egal}
        raport["duel"] = {**duel, "exemple": exemple}
        print(f"\nDuel: unde {a} și {b} scriu diferit ({castiga_a + castiga_b + egal} bucăți), "
              "care e mai aproape de YouTube:")
        print(f"  {a:<46} {castiga_a}")
        print(f"  {b:<46} {castiga_b}")
        print(f"  {'la egalitate':<46} {egal}")
        # o parte din bucati au fost alese TOCMAI pentru ca textul botului (turbo) diferea de
        # YouTube: acolo turbo pleaca dezavantajat. Duelul doar pe celelalte e mai cinstit.
        fara = {x["id"] for x in cu_yt if "youtube" not in x["motive"]}
        ex_f = [e for e in exemple if e["id"] in fara]
        if ex_f:
            fa = sum(e["castiga"] == a for e in ex_f)
            fb = sum(e["castiga"] == b for e in ex_f)
            raport["duel_fara_selectie_youtube"] = {"castiga_a": fa, "castiga_b": fb,
                                                    "egal": len(ex_f) - fa - fb}
            print(f"  doar bucățile NEalese după YouTube ({len(ex_f)}, comparație mai cinstită): "
                  f"{a} {fa}, {b} {fb}, egal {len(ex_f) - fa - fb}")
        if total >= 20 and max(castiga_a, castiga_b) >= 2 * min(castiga_a, castiga_b):
            print(f"\nVERDICT: {a if castiga_a > castiga_b else b} câștigă clar "
                  f"({max(castiga_a, castiga_b)} la {min(castiga_a, castiga_b)}).")
        else:
            print("\nVERDICT: strâns (sau prea puține bucăți diferite). Merită duelul ascultat "
                  "(câteva minute) înainte să schimbăm ceva.")

    om = cauta.set_de_test()
    if om:
        pe_id = {x["id"]: k for k, x in enumerate(cu_yt)}
        print(f"\nPe cele {len(om)} bucăți verificate de tine (adevărul, cu diacritice):")
        texte_om = {"bot (textul din clip)": [x["whisper"] for x in om]}
        for m in modele:
            texte_om[m] = [texte[m][pe_id[x["id"]]] if x["id"] in pe_id else None for x in om]
        for nume, t in texte_om.items():
            perechi = [(x["referinta"], h) for x, h in zip(om, t) if h is not None]
            if perechi:
                s = scor(perechi)
                raport["scoruri"][nume + " / om"] = s
                print(f"  {nume:<46} greșit {s['wer']:>5.1f}%   fraze perfecte "
                      f"{s['perfecte']}/{s['fraze']}")
        perechi_yt = [(x["referinta"], cu_yt[pe_id[x["id"]]]["youtube_text"]) for x in om
                      if x["id"] in pe_id]
        if perechi_yt:
            s = scor(perechi_yt)
            print(f"  {'YouTube':<46} greșit {s['wer']:>5.1f}% (fără diacritice "
                  f"{s['wer_fara_diacritice']:.1f}%)   fraze perfecte {s['perfecte']}/{s['fraze']}")
    nume = time.strftime("%Y-%m-%d_%H%M") + "_youtube.json"
    (folder / "rezultate" / nume).write_text(json.dumps(raport, ensure_ascii=False, indent=1),
                                            encoding="utf-8")
    print(f"\nDetaliile sunt în {folder / 'rezultate' / nume}")
    return raport
