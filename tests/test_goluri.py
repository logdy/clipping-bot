"""A doua trecere de transcriere: completeaza frazele sarite de Whisper (muzica pe fundal,
oameni care vorbesc unii peste altii, vorbire rapida)."""
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("faster_whisper")
import faster_whisper.vad as vad  # noqa: E402

from clipbot.editor import transcriere  # noqa: E402

SR = 16000


def _cuv(t, s, e, p=0.9):
    return {"t": t, "s": s, "e": e, "p": p}


def _zone(monkeypatch, zone):
    monkeypatch.setattr(vad, "get_speech_timestamps",
                        lambda audio, opt=None, **kw: [{"start": int(a * SR), "end": int(b * SR)}
                                                        for a, b in zone])


def test_goluri_gaseste_vorbire_fara_cuvinte(monkeypatch):
    _zone(monkeypatch, [(0.0, 10.0)])
    cuv = [_cuv("a", 0.2, 0.6), _cuv("b", 0.7, 1.0), _cuv("c", 6.0, 6.5), _cuv("d", 9.5, 9.8)]
    assert transcriere.goluri(np.zeros(SR * 10, np.float32), cuv) == [(1.0, 6.0), (6.5, 9.5)]


def test_goluri_ignora_pauzele_scurte_si_ofsetul(monkeypatch):
    _zone(monkeypatch, [(0.0, 3.0)])
    cuv = [_cuv("a", 100.0, 100.9), _cuv("b", 101.3, 102.0), _cuv("c", 102.5, 103.0)]
    assert transcriere.goluri(np.zeros(SR * 3, np.float32), cuv, offset=100.0) == []


class _Model:
    def __init__(self, segmente):
        self.segmente, self.apel = segmente, None

    def transcribe(self, audio, **kw):
        self.apel = kw
        return iter(self.segmente), None


def _seg(text, cuvinte, **kw):
    baza = {"no_speech_prob": 0.1, "avg_logprob": -0.3, "compression_ratio": 1.4}
    baza.update(kw)
    return SimpleNamespace(text=text, words=[SimpleNamespace(word=" " + t, start=s, end=e,
                                                             probability=p)
                                             for t, s, e, p in cuvinte], **baza)


def test_umple_goluri_adauga_doar_cuvinte_sigure_din_gol(monkeypatch):
    _zone(monkeypatch, [(0.0, 8.0)])
    existente = [_cuv("Bună", 50.2, 50.6), _cuv("ziua.", 50.7, 51.0), _cuv("Gata.", 57.0, 57.5)]
    model = _Model([
        _seg(" Și atunci m-a sunat", [("Și", 1.5, 1.7, 0.9), ("atunci", 1.8, 2.2, 0.8),
                                      ("m-a", 2.3, 2.5, 0.2), ("sunat", 2.6, 3.0, 0.7)]),
        _seg(" Mulțumesc pentru vizionare!", [("Mulțumesc", 4.0, 4.5, 0.9)]),
        _seg(" bla", [("bla", 5.0, 5.3, 0.9)], no_speech_prob=0.9),
        _seg(" ziua", [("ziua", 0.75, 1.0, 0.9)]),          # se suprapune cu un cuvant existent
    ])
    rez = transcriere.umple_goluri(model, np.zeros(SR * 8, np.float32), existente, 50.0, "ro", 5)
    assert [w["t"] for w in rez] == ["Bună", "ziua.", "Și", "atunci", "sunat", "Gata."]
    assert rez[2] == {"t": "Și", "s": 51.5, "e": 51.7, "p": 0.9}
    assert model.apel["vad_filter"] is False and model.apel["clip_timestamps"]


def test_umple_goluri_fara_goluri_nu_cheama_modelul(monkeypatch):
    _zone(monkeypatch, [(0.0, 1.0)])
    model = _Model([])
    cuv = [_cuv("da", 0.1, 0.9)]
    assert transcriere.umple_goluri(model, np.zeros(SR, np.float32), cuv, 0.0, "ro", 5) == cuv
    assert model.apel is None


def test_umple_goluri_arunca_buclele_si_reteta(monkeypatch):
    _zone(monkeypatch, [(0.0, 8.0)])
    model = _Model([
        _seg(" din, din, din, din, din.", [("din,", 1.0 + i * 0.2, 1.1 + i * 0.2, 0.95)
                                          for i in range(5)]),
        _seg(" Să vedem la următoarea mea rețetă!", [("Să", 3.0, 3.1, 0.9),
                                                     ("vedem", 3.2, 3.4, 0.9)]),
        _seg(" Hai acasă", [("Hai", 5.0, 5.2, 0.9), ("acasă", 5.3, 5.7, 0.9)]),
    ])
    rez = transcriere.umple_goluri(model, np.zeros(SR * 8, np.float32), [], 0.0, "ro", 5)
    assert [w["t"] for w in rez] == ["Hai", "acasă"]


def test_repetitiv_nu_atinge_vorbirea_reala():
    assert transcriere.repetitiv("din, din, din, din, din.")
    assert not transcriere.repetitiv("Nu, nu. Nu, nu.")
    assert not transcriere.repetitiv("Bă, eram sigur. Bă, eram sigur.")


def test_transcrierea_fina_e_conditionata_pe_textul_anterior(monkeypatch, tmp_path):
    # fara conditionare promptul (diacritice) se pierde dupa primele 30 s si, unde vorbesc
    # mai multi, textul iese fara diacritice/punctuatie
    apeluri = []

    class M:
        def transcribe(self, audio, **kw):
            apeluri.append(kw)
            return iter([]), SimpleNamespace(language="ro", language_probability=1.0)

    monkeypatch.setattr(transcriere, "_obtine_model", lambda p: (M(), {**p, "beam": 5}))
    monkeypatch.setattr(transcriere, "_audio", lambda *a, **k: np.zeros(SR * 5, np.float32))
    monkeypatch.setattr(transcriere.hardware, "profil_whisper",
                        lambda t, rapid=False: {"model": t["model"], "dispozitiv": "cpu",
                                                "tip": "int8", "fire": 1, "beam": 5})
    cfg = {"transcriere": {"model": "large-v3-turbo", "umple_goluri": False}}
    sursa = tmp_path / "a.mp4"
    transcriere.transcrie(sursa, cfg, "ro", prompt="Context.")
    transcriere.transcrie(sursa, cfg, "ro", prompt="Context.", rapid=True)
    assert apeluri[0]["condition_on_previous_text"] is True
    assert apeluri[0]["initial_prompt"] == "Context."
    assert apeluri[1]["condition_on_previous_text"] is False


def test_umple_goluri_ignora_cuvintele_izolate(monkeypatch):
    _zone(monkeypatch, [(0.0, 8.0)])
    model = _Model([_seg(" my", [("my", 2.0, 2.2, 0.9)]),
                    _seg(" Hai acasă", [("Hai", 5.0, 5.2, 0.9), ("acasă", 5.3, 5.7, 0.9)])])
    rez = transcriere.umple_goluri(model, np.zeros(SR * 8, np.float32), [], 0.0, "ro", 5)
    assert [w["t"] for w in rez] == ["Hai", "acasă"]
