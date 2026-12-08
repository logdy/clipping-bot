"""Alegerea momentelor si clasamentul final cu Gemini (raspunsuri simulate) + revenirea la
AI-ul local cand Gemini nu poate."""
from unittest import mock

import pytest

from clipbot.editor import gemini, momente_gemini, proces, selectie
from tests.test_llm import CFG, transcript


@pytest.fixture
def gemini_merge(monkeypatch):
    monkeypatch.setattr(gemini, "verifica_inainte", lambda: None)
    monkeypatch.setattr(gemini, "disponibil", lambda: True)


def test_momente_respecta_durata_ocupate_si_fraze(gemini_merge, monkeypatch):
    cuv = transcript(80)                       # ~2.9 s pe fraza
    fr = selectie.fraze(cuv)
    raspuns = {"momente": [
        {"start_id": 2, "end_id": 12, "hook": 90, "o_idee": 80, "fara_context": 85, "final": 80,
         "scor": 88, "titlu": "Bun", "motiv": "Reacția de la final"},
        {"start_id": 40, "end_id": 41, "hook": 70, "o_idee": 70, "fara_context": 70,   # prea scurt
         "final": 70, "scor": 70, "titlu": "Scurt", "motiv": "x"},                    # -> se lungeste
        {"start_id": 900, "end_id": 905, "hook": 99, "o_idee": 99, "fara_context": 99,
         "final": 99, "scor": 99, "titlu": "Inventat", "motiv": "x"},                 # id inexistent
        {"start_id": 60, "end_id": 70, "hook": 95, "o_idee": 95, "fara_context": 95,
         "final": 95, "scor": 95, "titlu": "Ocupat", "motiv": "x"},                   # peste clip facut
    ]}
    prompturi = []

    def chem(parti, schema=None, eticheta=""):
        prompturi.append(parti[0])
        return raspuns
    monkeypatch.setattr(gemini, "cheama_json", chem)
    ocupat = (cuv[fr[58][0]]["s"], cuv[fr[72][1]]["e"])
    rez = momente_gemini.momente(cuv, CFG, 5, ocupate=[ocupat], limba="ro",
                                 reguli=["Fără înjurături"], cerinta="")
    titluri = [m["titlu"] for m in rez]
    assert "Bun" in titluri and "Scurt" in titluri
    assert "Inventat" not in titluri and "Ocupat" not in titluri
    for m in rez:
        assert CFG["durata_min"] <= m["end"] - m["start"] <= CFG["durata_max"]
        assert selectie.liber(m["start"], m["end"], [ocupat])
        assert m["ai"] == "gemini"
    p = prompturi[0]
    # toata transcrierea intr-un singur apel, cu durata, regulile campaniei si zona folosita
    assert "#0 [" in p and f"#{len(fr) - 1} [" in p
    assert "între 20 și 60 secunde" in p and "Fără înjurături" in p
    assert "ZONE DEJA FOLOSITE" in p
    assert "NU se penalizează" in p                       # barfa nu se penalizeaza


def test_cerinta_filtreaza_momentele_nerelevante(gemini_merge, monkeypatch):
    cuv = transcript(80)
    m = {"hook": 90, "o_idee": 90, "fara_context": 90, "final": 90, "scor": 90, "motiv": "x"}
    monkeypatch.setattr(gemini, "cheama_json", lambda *a, **k: {"momente": [
        {**m, "start_id": 2, "end_id": 12, "relevanta": 10, "titlu": "Irelevant"},
        {**m, "start_id": 30, "end_id": 40, "relevanta": 90, "titlu": "Relevant"}]})
    rez = momente_gemini.momente(cuv, CFG, 3, cerinta="momentele cu Maya")
    assert [x["titlu"] for x in rez] == ["Relevant"]


def _variante(n):
    return [{"sursa": None, "c": {"start": i * 100.0, "end": i * 100.0 + 40, "text": f"text {i} " * 20,
                                  "scor_hook": 50, "scor_continut": 50}} for i in range(n)]


def test_clasament_respecta_amestecarea(gemini_merge, monkeypatch):
    variante = _variante(5)
    aratate = []

    def chem(parti, schema=None, eticheta=""):
        # Gemini primeste fragmentele amestecate; alege drept cel mai bun fragmentul cu "text 3"
        for x in parti:
            if isinstance(x, str) and x.startswith("\nFRAGMENT"):
                aratate.append(x)
        lit = next(x[10] for x in aratate if "text 3" in x)
        rest = [x[10] for x in aratate if x[10] != lit]
        return {"clasament": [lit] + rest, "note": [{"id": lit, "primele_2s": 95, "o_idee": 90,
                                                      "fara_context": 90, "final": 90,
                                                      "motiv": "Finalul cu reacția lui"}]}
    monkeypatch.setattr(gemini, "cheama_json", chem)
    momente_gemini.clasament(variante, cu_cadre=False)
    assert variante[3]["c"]["loc_gemini"] == 1
    assert sorted(v["c"]["loc_gemini"] for v in variante) == [1, 2, 3, 4, 5]
    assert variante[3]["c"]["motiv_wow"] == "Finalul cu reacția lui"
    assert variante[3]["c"]["scor_hook"] > 50


def test_clasament_fara_raspuns_valid_ridica(gemini_merge, monkeypatch):
    monkeypatch.setattr(gemini, "cheama_json", lambda *a, **k: {"clasament": ["Z"], "note": []})
    with pytest.raises(gemini.EroareGemini):
        momente_gemini.clasament(_variante(4), cu_cadre=False)


def test_limita_atinsa_revine_la_ai_local(monkeypatch):
    """Fara Gemini (limita), momentele vin de la AI-ul local si clipul tine minte de ce."""
    L = mock.Mock()
    L.scfg = {**CFG, "cerinta": ""}
    L.m = {}
    L.titlu_sursa = ""
    L.ai = {}
    L.ai_esec = lambda etapa, e: proces._Lucru.ai_esec(L, etapa, e)
    monkeypatch.setattr(gemini, "are_cheie", lambda: True)
    monkeypatch.setattr(gemini, "disponibil", lambda: True)
    monkeypatch.setattr(momente_gemini, "momente", mock.Mock(
        side_effect=gemini.EroareGemini("limita", gemini.MESAJE["limita"])))
    local = [{"start": 1, "end": 30, "scor": 70}]
    monkeypatch.setattr(proces.llm, "momente", mock.Mock(return_value=local))
    rez = proces._momente_llm(L, transcript(10), 3, [], None, 30)
    assert rez == local
    assert L.ai["momente"] == "local"
    assert any("limita" in a for a in L.ai["avertismente"])


def test_fara_cheie_spune_clar_si_merge_local(monkeypatch):
    L = mock.Mock()
    L.scfg, L.m, L.titlu_sursa, L.ai = {**CFG, "cerinta": ""}, {}, "", {}
    L.ai_esec = lambda etapa, e: proces._Lucru.ai_esec(L, etapa, e)
    monkeypatch.setattr(proces.llm, "momente", mock.Mock(return_value=[]))
    assert proces._momente_llm(L, transcript(10), 3, [], None, 30) == []
    assert L.ai["momente"] == "reguli"
    assert any("cheia Gemini" in a for a in L.ai["avertismente"])
