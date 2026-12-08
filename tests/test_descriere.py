"""Descrierea de postare: 1 rand de curiozitate + 1 intrebare, cel mult 5 hashtaguri (cele din
campanie primele), varianta Gemini verificata ca titlul hook."""
import re

import pytest

from clipbot.copywriter import sablon
from clipbot.editor import descriere_ai, gemini

CUV = [{"t": w} for w in "Nu pot să cred ce a făcut Maya la emisiune, frate. A plecat acasă.".split()]


def _tags(corp):
    return re.findall(r"(?<!\w)#\w+", corp)


@pytest.mark.parametrize("obligatorii", [[], ["#campanie"], ["#a1", "#b2", "#c3"]])
def test_maxim_5_hashtaguri_obligatoriile_primele(obligatorii):
    ai = {"descriere": "Nimeni nu se aștepta la asta 😳\nTu ce-ai fi făcut?",
          "hashtaguri": ["#Maya", "#reality", "#drama", "#emisiune", "#plecare", "#fyp"]}
    d = sablon.descriere(CUV, {"limba": "ro", "hashtaguri": obligatorii}, "Emisiune", meta_ai=ai)
    assert len(d["hashtaguri"]) <= 5 and len(_tags(d["descriere"])) <= 5
    assert d["hashtaguri"][:len(obligatorii)] == obligatorii
    assert d["hashtaguri"][len(obligatorii)] == "#Maya"          # apoi cele despre clip
    assert "#fyp" not in d["hashtaguri"]                         # generalele doar daca e loc


def test_mai_multe_obligatorii_decat_locuri_nu_se_pierd():
    obl = [f"#tag{i}" for i in range(7)]
    d = sablon.descriere(CUV, {"limba": "ro", "hashtaguri": obl}, "")
    assert d["hashtaguri"] == obl
    assert any("5 hashtaguri" in p for p in d["probleme"])        # utilizatorul e avertizat


def test_doua_randuri_curiozitate_si_intrebare():
    ai = {"descriere": "Ce a urmat nu se aștepta nimeni\nAl doilea rând\nVoi ce ziceți?", "hashtaguri": []}
    corp = sablon.descriere(CUV, {"limba": "ro"}, "", meta_ai=ai)["descriere"]
    text = corp.split("\n\n")[0].split("\n")
    assert text == ["Ce a urmat nu se aștepta nimeni", "Voi ce ziceți?"]
    fara_ai = sablon.descriere(CUV, {"limba": "ro"}, "")["descriere"].split("\n\n")[0].split("\n")
    assert len(fara_ai) == 2 and fara_ai[0].startswith("„") and fara_ai[1].endswith("?")


def test_gemini_descriere_verificata(monkeypatch):
    monkeypatch.setattr(gemini, "cheama_json", lambda *a, **k: {
        "curiozitate": "A câștigat 90000 de lei și a plecat",          # suma inventata
        "intrebare": "Tu ce-ai fi făcut", "hashtaguri": ["#Maya", "#emisiune", "#drama"]})
    r = descriere_ai.genereaza(" ".join(w["t"] for w in CUV), persoane=[])
    assert r["descriere"] == "Tu ce-ai fi făcut?"
    assert "#Maya" not in r["hashtaguri"] and "#emisiune" in r["hashtaguri"]
    r2 = descriere_ai.genereaza(" ".join(w["t"] for w in CUV), persoane=["Maya"])
    assert "#Maya" in r2["hashtaguri"]


def test_fara_cheie_descrierea_vine_de_la_ai_ul_local(monkeypatch):
    from clipbot.editor import llm, proces
    monkeypatch.setattr(llm, "titlu_descriere", lambda *a, **k: {
        "titlu": "ce face asta", "descriere": "Rând\nÎntrebare?", "hashtaguri": ["#x1x"],
        "cuvinte_cheie": []})
    rec = {}
    proces._meta_ai(rec, CUV, {"limba": "ro"})
    assert rec["meta_ai"]["descriere"] == "Rând\nÎntrebare?" and rec["ai_flux"]["descriere"] == "local"
