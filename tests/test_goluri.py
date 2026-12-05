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


def test_motiv_fara_nvenc_driver_vechi():
    from clipbot import hardware
    err = ("[h264_nvenc @ 0x1] Driver does not support the required nvenc API version. "
           "Required: 13.1 Found: 13.0\n[h264_nvenc @ 0x1] The minimum required Nvidia driver "
           "for nvenc is 610.00 or newer")
    assert "610.00" in hardware.motiv_fara_nvenc(err)
    assert hardware.motiv_fara_nvenc("altceva") == ""
