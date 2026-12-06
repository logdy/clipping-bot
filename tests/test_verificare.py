import json
import shutil
import subprocess
from pathlib import Path

import pytest

from clipbot.verificare import cauta, evaluare

FRAZA = ("Și acum ce vrei să bei, bine alb sau roșu, că eu am adus de toate "
         "pentru toată lumea din casă azi seară").split()


def _cuvinte(p_mic=("bine",)):
    cuv, t = [], 0.5
    for w in FRAZA:
        cuv.append({"s": round(t, 3), "e": round(t + 0.3, 3), "t": w,
                    "p": 0.4 if w.strip(",") in p_mic else 0.97})
        t += 0.4
    return cuv


def _youtube(offset):
    # subtitrarea YouTube: fara diacritice, "vin" in loc de "bine", timpi in material
    yt, t = [], offset + 0.5 + 0.1
    for w in FRAZA:
        txt = {"bine": "vin"}.get(w, w)
        yt.append({"s": round(t, 3), "e": round(t + 0.3, 3),
                   "t": txt.replace("ș", "s").replace("ă", "a").replace("ț", "t")})
        t += 0.4
    return yt


def test_clip_la_sursa_peste_bucati():
    bucati = [[10.0, 12.0, "crop", 0], [20.0, 25.0, "crop", 0]]
    assert cauta.clip_la_sursa(1.0, bucati) == 11.0
    assert cauta.clip_la_sursa(3.0, bucati) == 21.0


def test_diferente_youtube_gaseste_cuvantul_gresit():
    cuv = _cuvinte(p_mic=())                  # Whisper chiar sigur pe "bine"
    rec = {"bucati": [[100.0, 120.0, "crop", 0]], "offset_sursa": 500.0}
    dif = cauta.diferente_youtube(cuv, rec, _youtube(600.0))
    assert dif["ok"]
    assert [(i1, i2, ys) for i1, i2, ys in dif["blocuri"]] == [(6, 7, ["vin"])]
    # diacriticele lipsa la YouTube nu sunt diferente
    assert 0 in dif["confirmat"] and 4 in dif["confirmat"]


def test_youtube_din_alta_parte_a_materialului_nu_se_foloseste():
    cuv = _cuvinte()
    rec = {"bucati": [[100.0, 120.0, "crop", 0]], "offset_sursa": 0.0}
    assert not cauta.diferente_youtube(cuv, rec, _youtube(900.0))["ok"]


def test_ferestre_si_variante():
    cuv = _cuvinte()
    rec = {"bucati": [[100.0, 120.0, "crop", 0]], "offset_sursa": 500.0, "titlu_sursa": "Emisiune"}
    itemi = cauta.locuri_clip("m1", 3, rec, cuv, _youtube(600.0), control=1)
    suspecte = [x for x in itemi if "control" not in x["motive"]]
    assert len(suspecte) == 1
    x = suspecte[0]
    assert set(x["motive"]) == {"incredere", "youtube"}
    assert "bine alb sau" in x["whisper"] and "vin alb sau" in x["youtube"]
    assert x["whisper"].split()[0] != "Și"          # context limitat, nu toata fraza
    assert [w["t"] for w in x["cuvinte"] if w.get("suspect")] == ["bine"]
    assert x["a"] < cuv[6]["s"] and x["b"] > cuv[6]["e"]
    assert x["id"].startswith("m1~03~")
    controale = [x for x in itemi if x["motive"] == ["control"]]
    assert len(controale) == 1
    assert all(w["p"] >= 0.9 for w in controale[0]["cuvinte"])


def test_fara_youtube_doar_incredere():
    itemi = cauta.locuri_clip("m", 1, {"bucati": [[0, 20, "crop", 0]]}, _cuvinte(), [], control=0)
    assert len(itemi) == 1 and itemi[0]["motive"] == ["incredere"] and itemi[0]["youtube"] is None


def test_wer_normalizat():
    assert evaluare.normalizeaza("Într-un pahar, vin ALB!") == ["într", "un", "pahar", "vin", "alb"]
    s = evaluare.scor([("vin alb sau roșu", "bine alb sau rosu")])
    assert s["wer"] == 50.0 and s["wer_fara_diacritice"] == 25.0 and s["perfecte"] == 0
    assert evaluare.scor([("a b c", "a b c")])["wer"] == 0.0


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="cere ffmpeg")
def test_set_complet_pe_disc(tmp_path: Path):
    out = tmp_path / "missions" / "liber-abc" / "output"
    scan = out.parent / "scan"
    out.mkdir(parents=True)
    scan.mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=12",
                    "-f", "lavfi", "-i", "color=c=black:s=64x64:d=12", "-shortest",
                    "-c:v", "libx264", "-c:a", "aac", str(out / "clip_01.mp4")], check=True)
    (out / "clip_01.words.json").write_text(json.dumps(_cuvinte(), ensure_ascii=False), "utf-8")
    (out / "clipuri.json").write_text(json.dumps({"1": {
        "video_id": "VID", "bucati": [[100.0, 112.0, "crop", 0]], "offset_sursa": 500.0,
        "titlu_sursa": "Emisiune", "creat": 1}}), "utf-8")
    (scan / "VID.json").write_text(json.dumps({"cuvinte": _youtube(600.0)}), "utf-8")

    st = cauta.actualizeaza_set(data=tmp_path, control=1, progres=lambda m: None)
    assert st["clipuri"] == 1 and st["cu_youtube"] == 1 and st["locuri"] == 2
    folder = cauta.folder_set(tmp_path)
    itemi = json.loads((folder / "itemi.json").read_text("utf-8"))
    x = next(i for i in itemi if "youtube" in i["motive"])
    audio = evaluare.citeste_wav(folder / x["audio"])
    assert abs(len(audio) / 16000 - (x["ctx_b"] - x["ctx_a"])) < 0.1
    assert 0 < x["tinta"][0] < x["tinta"][1]

    cauta.salveaza_raspuns(x["id"], {"text": "vin alb sau roșu", "ales": "manual"}, tmp_path)
    # raspunsul si sunetul raman neschimbate chiar daca clipul se schimba intre timp
    (out / "clip_01.words.json").write_text(json.dumps(_cuvinte(p_mic=())), "utf-8")
    cauta.actualizeaza_set(data=tmp_path, control=0, progres=lambda m: None)
    test = cauta.set_de_test(tmp_path)
    assert [t["referinta"] for t in test] == ["vin alb sau roșu"]
    assert (folder / test[0]["audio"]).is_file()


def test_text_youtube_exact_pe_fereastra():
    cuv = _cuvinte()
    rec = {"bucati": [[100.0, 120.0, "crop", 0]], "offset_sursa": 500.0}
    al = cauta.aliniere_youtube(cuv, rec, _youtube(600.0))
    # cuvintele 4..8: "să bei, bine alb sau" -> la YouTube "sa bei, vin alb sau"
    assert cauta.youtube_fereastra(al, 4, 8) == "sa bei, vin alb sau"
    itemi = cauta.locuri_clip("m", 1, rec, cuv, _youtube(600.0), control=0)
    assert all(x["youtube_text"] and "vin" in x["youtube_text"]
               for x in itemi if "youtube" in x["motive"])
    assert cauta.youtube_fereastra(None, 0, 3) is None


def test_combina_ia_de_la_youtube_doar_cuvantul_nesigur():
    from clipbot.verificare import combinare
    rec = {"bucati": [[100.0, 120.0, "crop", 0]], "offset_sursa": 500.0}
    yt = _youtube(600.0)
    yt[1]["t"] = "acu"            # YouTube greseste si un cuvant sigur: ramane cel Whisper
    cuv = _cuvinte()
    nou = combinare.combina(cuv, cauta.aliniere_youtube(cuv, rec, yt))
    assert cauta.text(nou) == cauta.text(cuv).replace("bine alb", "vin alb")
    assert [w["t"] for w in nou if w.get("src") == "yt"] == ["vin"]
    assert "roșu," in cauta.text(nou) and "acum" in cauta.text(nou)   # diacriticele raman
    sigur = _cuvinte(p_mic=())    # Whisper sigur pe "bine": nu se schimba nimic
    assert cauta.text(combinare.combina(sigur, cauta.aliniere_youtube(sigur, rec, yt))) == \
        cauta.text(sigur)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="cere ffmpeg")
def test_duel_pe_disc(tmp_path: Path):
    from clipbot.verificare import combinare
    out = tmp_path / "missions" / "liber-abc" / "output"
    (out.parent / "scan").mkdir(parents=True)
    out.mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=12",
                    "-c:a", "aac", str(out / "clip_01.mp4")], check=True)
    (out / "clip_01.words.json").write_text(json.dumps(_cuvinte(("bine", "toată")),
                                                       ensure_ascii=False), "utf-8")
    (out / "clipuri.json").write_text(json.dumps({"1": {
        "video_id": "VID", "bucati": [[100.0, 112.0, "crop", 0]], "offset_sursa": 500.0}}), "utf-8")
    (out.parent / "scan" / "VID.json").write_text(json.dumps({"cuvinte": _youtube(600.0)}), "utf-8")
    cauta.actualizeaza_set(data=tmp_path, control=0, progres=lambda m: None)
    st = combinare.pregateste_duel(data=tmp_path)
    assert st["duel"] == 1                      # doar bucata cu "bine" -> "vin"; "toată" e la fel
    d = json.loads((cauta.folder_set(tmp_path) / "duel.json").read_text("utf-8"))[0]
    bot, comb = (d["A"], d["B"]) if d["bot"] == "A" else (d["B"], d["A"])
    assert "bine alb" in bot and "vin alb" in comb
    r = combinare.salveaza_alegere(d["id"], "B" if d["bot"] == "A" else "A", tmp_path)
    assert r == {"total": 1, "facute": 1, "bot": 0, "combinat": 1, "egal": 0}


def test_bot_combina_cuvantul_nesigur_la_transcriere():
    from clipbot.editor import aliniere
    cuv = _cuvinte()                       # timpi relativi la sectiune (incepe la 600 s)
    yt = _youtube(600.0)
    noi, delta = aliniere.aliniaza(cuv, yt, 600, cuvinte_youtube=False, combina_prag=0.6)
    assert delta is not None
    assert cauta.text(noi) == cauta.text(cuv).replace("bine alb", "vin alb")
    # fara combinatie (sau cu setarea oprita) textul ramane exact cel Whisper
    vechi, _ = aliniere.aliniaza(cuv, yt, 600, cuvinte_youtube=False)
    assert cauta.text(vechi) == cauta.text(cuv)
    # un cuvant corectat de mana nu se mai schimba niciodata
    manual = [{**w, "manual": True} if w["t"] == "bine" else w for w in cuv]
    m, _ = aliniere.aliniaza(manual, yt, 600, cuvinte_youtube=False, combina_prag=0.6)
    assert "bine alb" in cauta.text(m)


def test_editorul_marcheaza_cuvintele_corectate():
    from clipbot.editor.proces import marcheaza_corectate
    vechi = [{"s": 0, "e": 1, "t": "bine", "p": 0.4}, {"s": 1, "e": 2, "t": "alb", "p": 0.5}]
    noi = marcheaza_corectate(vechi, [{**vechi[0], "t": "vin"}, dict(vechi[1])])
    assert noi[0]["p"] == 1.0 and noi[0]["manual"] and "manual" not in noi[1] and noi[1]["p"] == 0.5


def test_combinatia_nu_schimba_vecinul_sigur():
    from clipbot.editor.aliniere import bloc_combinat
    ws = [{"s": 0, "e": .3, "t": "Maria", "p": 0.98}, {"s": .3, "e": .6, "t": "bine,", "p": 0.4}]
    nou = bloc_combinat(ws, [{"t": "Mario"}, {"t": "vin"}], 0.6)
    assert [w["t"] for w in nou] == ["Maria", "vin,"]
    assert "src" not in nou[0] and nou[1]["src"] == "yt"
    # alt numar de cuvinte cu un cuvant sigur in bloc: nu se mai ghiceste
    assert bloc_combinat(ws, [{"t": "vin"}], 0.6) is None
    slab = [{**w, "p": 0.4} for w in ws]
    assert [w["t"] for w in bloc_combinat(slab, [{"t": "vin"}], 0.6)] == ["Vin,"]


def test_retranscrierea_esuata_pune_textul_vechi_la_loc(tmp_path: Path, monkeypatch):
    from types import SimpleNamespace
    from clipbot.editor import proces
    out = tmp_path / "output"
    out.mkdir()
    cale = out / "clip_01.words.json"
    cale.write_text('[{"s": 0, "e": 1, "t": "corectat", "p": 1.0, "manual": true}]', "utf-8")
    sursa = tmp_path / "s.mp4"
    sursa.write_bytes(b"x")
    L = SimpleNamespace(recs={"1": {"fisier_sursa": "s.mp4", "bucati": [[0, 5, "crop", 0]]}},
                        folder=tmp_path, out=out, cfg={}, m={}, limba="ro", prompt="", glosar=[],
                        progres=lambda *a: None, actualizeaza=lambda **k: None)
    monkeypatch.setattr(proces, "_Lucru", lambda *a, **k: L)
    monkeypatch.setattr(proces, "_rezolva_sursa", lambda *a: sursa)
    monkeypatch.setattr(proces, "info_video", lambda *a: {"durata": 10})
    monkeypatch.setattr(proces.transcriere, "transcrie",
                        lambda *a, **k: ([{"s": 1, "e": 2, "t": "nou", "p": 0.9}], "ro"))
    monkeypatch.setattr(proces.transcriere, "descarca_model", lambda: None)
    monkeypatch.setattr(proces, "_combina_clip_cu_youtube", lambda L, rec, c: c)

    def esueaza(*a, **k):
        raise proces.EroareClip("ffmpeg a esuat")
    monkeypatch.setattr(proces, "_finalizeaza", esueaza)
    with pytest.raises(proces.EroareClip):
        proces.retranscrie("m", 1)
    assert "corectat" in cale.read_text("utf-8")
