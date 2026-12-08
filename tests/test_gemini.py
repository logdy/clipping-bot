"""Gemini (nivelul gratuit): fara cheie, la limita atinsa sau la eroare botul revine la fluxul
local; cheia nu apare niciodata in mesaje. Raspunsurile Google sunt simulate."""
import io
import json
import urllib.error
from unittest import mock

import pytest

from clipbot.editor import gemini

CHEIE = "AIzaTestTestTestTestTestTest1234567"
CHEIE_REALA = gemini.cheie       # citita la import, inainte ca testele sa o inlocuiasca


def eroare_http(cod, corp=""):
    return urllib.error.HTTPError("https://generativelanguage.googleapis.com/x", cod, "x", {},
                                  io.BytesIO(corp.encode()))


def raspuns(date):
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(date)}]}}]}


@pytest.fixture
def cu_cheie(monkeypatch):
    monkeypatch.setattr(gemini, "cheie", lambda: CHEIE)


def test_fara_cheie_revine_la_local():
    with pytest.raises(gemini.EroareGemini) as e:
        gemini.cheama_json(["salut"])
    assert e.value.motiv == "cheie_lipsa"
    assert not gemini.disponibil()
    assert "cheia" in gemini.ultima_problema()


def test_oprit_din_config(cu_cheie):
    with mock.patch.object(gemini, "setari", return_value={"activ": False}):
        with pytest.raises(gemini.EroareGemini) as e:
            gemini.cheama_json(["salut"])
    assert e.value.motiv == "oprit"


def test_limita_atinsa_pe_ambele_modele(cu_cheie, monkeypatch):
    apeluri = []

    def post(model, corp, timeout):
        apeluri.append(model)
        raise eroare_http(429, '{"error": {"status": "RESOURCE_EXHAUSTED"}}')
    monkeypatch.setattr(gemini, "_post", post)
    with pytest.raises(gemini.EroareGemini) as e:
        gemini.cheama_json(["salut"])
    assert e.value.motiv == "limita"
    assert apeluri == [gemini.MODEL, gemini.MODEL_REZERVA]   # s-a incercat si rezerva
    assert "limita" in gemini.ultima_problema()
    # o vreme nu mai incercam deloc (nu pierdem timp la fiecare clip)
    assert not gemini.disponibil()
    with pytest.raises(gemini.EroareGemini):
        gemini.cheama_json(["iar"])
    assert len(apeluri) == 2


def test_limita_pe_primul_model_merge_rezerva(cu_cheie, monkeypatch):
    def post(model, corp, timeout):
        if model == gemini.MODEL:
            raise eroare_http(429)
        return raspuns({"ok": True})
    monkeypatch.setattr(gemini, "_post", post)
    assert gemini.cheama_json(["salut"]) == {"ok": True}
    assert gemini.ultima_problema() == ""


def test_cheie_invalida(cu_cheie, monkeypatch):
    monkeypatch.setattr(gemini, "_post", mock.Mock(side_effect=eroare_http(400, "API_KEY_INVALID")))
    with pytest.raises(gemini.EroareGemini) as e:
        gemini.cheama_json(["salut"])
    assert e.value.motiv == "cheie_invalida"


def test_schema_necunoscuta_reincearca_mai_simplu(cu_cheie, monkeypatch):
    corpuri = []

    def post(model, corp, timeout):
        corpuri.append(corp)
        if "responseJsonSchema" in corp["generationConfig"]:
            raise eroare_http(400, 'Invalid JSON payload received. Unknown name "responseJsonSchema"')
        return raspuns({"a": 1})
    monkeypatch.setattr(gemini, "_post", post)
    assert gemini.cheama_json(["x"], {"type": "object"}) == {"a": 1}
    assert len(corpuri) == 2


def test_cheia_nu_apare_in_mesaje(cu_cheie, monkeypatch):
    monkeypatch.setattr(gemini, "_post", mock.Mock(
        side_effect=eroare_http(500, f"eroare interna pentru key={CHEIE} {CHEIE}")))
    with pytest.raises(gemini.EroareGemini) as e:
        gemini.cheama_json(["salut"])
    assert CHEIE not in str(e.value) and CHEIE not in e.value.mesaj
    assert CHEIE not in gemini.ultima_problema()
    assert CHEIE not in json.dumps(gemini.stare())


def test_raspuns_blocat_de_filtru(cu_cheie, monkeypatch):
    monkeypatch.setattr(gemini, "_post", lambda *a: {"promptFeedback": {"blockReason": "OTHER"}})
    with pytest.raises(gemini.EroareGemini) as e:
        gemini.cheama_json(["x"])
    assert e.value.motiv == "blocat"


def test_cheia_salvata_in_folderul_de_date(tmp_path, monkeypatch):
    monkeypatch.setattr(gemini, "cheie", CHEIE_REALA)
    monkeypatch.setenv("CLIPBOT_DATA", str(tmp_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    gemini.salveaza_cheie(CHEIE)
    assert (tmp_path / "gemini_key.txt").read_text().strip() == CHEIE
    assert gemini.cheie() == CHEIE
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaDinVariabilaDinVariabila12345")
    assert gemini.cheie().startswith("AIzaDinVariabila")      # variabila are prioritate
    with pytest.raises(ValueError):
        gemini.salveaza_cheie("scurt")
    gemini.salveaza_cheie("")
    assert not (tmp_path / "gemini_key.txt").exists()


def test_cheia_nu_e_in_git():
    from pathlib import Path
    ignorate = (Path(__file__).resolve().parent.parent / ".gitignore").read_text()
    assert "data/" in ignorate


def test_gandire_minimala_in_cerere_si_modelul_retinut(cu_cheie, monkeypatch):
    corpuri = []

    def post(model, corp, timeout):
        corpuri.append(corp)
        return raspuns({"ok": True})
    monkeypatch.setattr(gemini, "_post", post)
    gemini.cheama_json(["salut"], gandire="minimal")
    assert corpuri[0]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "MINIMAL"}
    assert gemini.ultimul_model == gemini.MODEL
    gemini.cheama_json(["salut"])                       # fara gandire: campul nu se trimite
    assert "thinkingConfig" not in corpuri[1]["generationConfig"]


def test_model_care_refuza_nivelul_de_gandire(cu_cheie, monkeypatch):
    corpuri = []

    def post(model, corp, timeout):
        corpuri.append(corp)
        if "thinkingConfig" in corp["generationConfig"]:
            raise eroare_http(400, '{"error": {"message": "thinking_level is not supported"}}')
        return raspuns({"ok": True})
    monkeypatch.setattr(gemini, "_post", post)
    assert gemini.cheama_json(["salut"], {"type": "object"}, gandire="minimal") == {"ok": True}
    assert "responseJsonSchema" in corpuri[-1]["generationConfig"]   # aceeasi cerere, fara gandire
    n = len(corpuri)
    gemini.cheama_json(["iar"], gandire="minimal")
    assert len(corpuri) == n + 1                         # nu mai incearca nivelul la acest model


def test_gandirea_implicita_e_minimala():
    assert gemini.setari()["gandire"] == "minimal"
