"""Recenzie: surse locale cu acelasi nume (P1), finalul in clasamentul AI (P2),
copia curata la o randare esuata (P3)."""
import json
import os

import pytest

from clipbot import liber
from clipbot.editor import analiza_wow, montaj, proces
from clipbot.editor.montaj import EroareClip
from clipbot.fetcher import download


# ---------- P1 ----------
def test_doua_episod_mp4_din_foldere_diferite_au_id_diferit(tmp_path):
    a, b = tmp_path / "sezon1" / "episod.mp4", tmp_path / "sezon2" / "episod.mp4"
    for f in (a, b):
        f.parent.mkdir()
        f.write_bytes(b"x")
    baza = tmp_path / "misiuni"
    ia, ib = liber.id_fisier(a, baza), liber.id_fisier(b, baza)
    assert ia != ib and ia.startswith("fisier-episod-")
    assert liber.id_fisier(a, baza) == ia            # acelasi fisier -> acelasi ID


def test_misiune_veche_fara_cod_se_refoloseste_doar_pentru_acelasi_fisier(tmp_path):
    a, b = tmp_path / "s1" / "episod.mp4", tmp_path / "s2" / "episod.mp4"
    for f in (a, b):
        f.parent.mkdir()
        f.write_bytes(b"x")
    baza = tmp_path / "misiuni"
    (baza / "fisier-episod").mkdir(parents=True)
    (baza / "fisier-episod" / "mission.json").write_text(json.dumps({"sursa": str(a)}))
    assert liber.id_fisier(a, baza) == "fisier-episod"
    assert liber.id_fisier(b, baza) != "fisier-episod"


def test_copiaza_nu_refoloseste_alt_fisier_cu_acelasi_nume(tmp_path, monkeypatch):
    cale_json = tmp_path / "m" / "mission.json"
    cale_json.parent.mkdir()
    cale_json.write_text(json.dumps({"materiale": []}))
    monkeypatch.setattr(download, "_misiune", lambda mid: cale_json)
    vechi = cale_json.parent / "raw" / "episod.mp4"
    vechi.parent.mkdir()
    vechi.write_bytes(b"VECHI")
    nou = tmp_path / "alt" / "episod.mp4"
    nou.parent.mkdir()
    nou.write_bytes(b"continut nou, alt episod")
    tinta = download.copiaza("m", nou)
    assert tinta.read_bytes() == nou.read_bytes()


# ---------- P2 ----------
def test_clasamentul_vede_si_finalul():
    poanta = "si atunci a zis ca era tot timpul sora lui POANTA"
    text = "Stai sa-ti zic ce s-a intamplat aseara. " + "bla " * 400 + poanta
    r = analiza_wow.text_pentru_clasament(text)
    assert r["inceput"].startswith("Stai sa-ti zic")
    assert r["final"].endswith("POANTA")
    assert len(r["inceput"]) + len(r["final"]) < 1000


def test_text_scurt_intreg():
    r = analiza_wow.text_pentru_clasament("Un text scurt cu final.")
    assert r == {"inceput": "Un text scurt cu final.", "final": "Un text scurt cu final."}


def test_promptul_trimite_finalul(monkeypatch):
    from clipbot.editor import llm
    trimis = {}
    monkeypatch.setattr(llm, "disponibil", lambda: "m")
    monkeypatch.setattr(llm, "cheama_json",
                        lambda prompt, *a, **k: trimis.setdefault("p", prompt) and None)
    cand = [{"text": "inceput " + "x " * 600 + f"FINAL{i}", "start": 0, "end": 60}
            for i in range(3)]
    analiza_wow.rafineaza_cu_llm_local(cand)
    for i in range(3):
        assert f"FINAL{i}" in trimis["p"]


# ---------- P3 ----------
def test_randare_esuata_pastreaza_copia_curata(tmp_path, monkeypatch):
    out = tmp_path / "output"
    out.mkdir()
    (out / "clip_01.mp4").write_bytes(b"cu subtitrari")
    (out / "clip_01.curat.mp4").write_bytes(b"curat")
    (out / "clip_01.words.json").write_text("[]", encoding="utf-8")
    rec = {"fisier_sursa": "x.mp4", "bucati": [[0, 5, "crop", 0]], "meta_ai": {"ok": 1}}
    monkeypatch.setattr(proces, "_rezolva_sursa", lambda *a: tmp_path / "x.mp4")
    monkeypatch.setattr(proces, "info_video", lambda *a: {"fps": 30})
    monkeypatch.setattr(proces, "_cfg_randare", lambda cfg, m, rec: {"subtitrari": {"y": 1}})

    def cade(*a, **k):
        raise EroareClip("ffmpeg a cazut")
    monkeypatch.setattr(montaj, "randeaza", cade)
    with pytest.raises(EroareClip):
        proces._finalizeaza(tmp_path, 1, rec, {}, {})
    assert (out / "clip_01.curat.mp4").read_bytes() == b"curat"
    assert (out / "clip_01.mp4").read_bytes() == b"cu subtitrari"
