"""Clipurile noi ies fara subtitrari arse (dublaj ElevenLabs); butonul din Studio le pune/scoate."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from clipbot.comun import config, info_video
from clipbot.editor import montaj, proces


def _luminozitate(mp4: Path, t: float) -> float:
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(mp4), "-frames:v", "1",
                        "-vf", "scale=108:192,format=gray", "-f", "rawvideo", "-"],
                       capture_output=True, check=True)
    return sum(r.stdout) / max(len(r.stdout), 1)


def test_config_implicit_fara_subtitrari_pe_video():
    assert config()["subtitrari"]["pe_video"] is False


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="fără FFmpeg")
def test_randare_cu_si_fara_subtitrari(tmp_path):
    cfg = config()
    src = tmp_path / "negru.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=1280x720:r=30:d=3",
                    "-f", "lavfi", "-i", "sine=f=440:d=3", "-shortest",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(src)], check=True)
    info = info_video(src)
    bucati = [(0.0, 2.5, "fit", None)]
    cuv = [{"s": 0.1, "e": 2.4, "t": "SUBTITRARE"}]
    rezultat = {}
    for pe_video in (False, True):
        c = {**cfg, "titlu_ecran": "", "subtitrari": {**cfg["subtitrari"], "pe_video": pe_video}}
        out = tmp_path / f"out_{pe_video}.mp4"
        montaj.randeaza(src, bucati, cuv, out, c, info)
        assert (info_video(out)["w"], info_video(out)["h"]) == (1080, 1920)
        rezultat[pe_video] = _luminozitate(out, 1.2)
    assert rezultat[False] < 0.05 < 0.3 < rezultat[True]   # negru curat vs. text alb ars


def test_buton_studio_comuta_si_salveaza(tmp_path, monkeypatch):
    recs = {"3": {"titlu": "x", "creat": 1}}

    class L:
        folder = tmp_path
        jurnal = tmp_path / "clipuri.json"
        m, cfg = {}, {}

        def __init__(self, mid):
            self.recs = recs
            self.out = tmp_path

    primite = []
    monkeypatch.setattr(proces, "_Lucru", L)
    monkeypatch.setattr(proces, "_raport", lambda *a: None)
    sursa = tmp_path / "sursa.mp4"
    sursa.write_bytes(b"x")
    monkeypatch.setattr(proces, "_rezolva_sursa", lambda *a: sursa)
    monkeypatch.setattr(proces, "_finalizeaza",
                        lambda f, n, rec, m, cfg: primite.append(rec["subtitrari_pe_video"]) or rec)
    proces.seteaza_subtitrari("m", 3, True)
    proces.seteaza_subtitrari("m", 3, False)
    assert primite == [True, False]
    salvat = json.loads(L.jurnal.read_text(encoding="utf-8"))
    assert salvat["3"]["subtitrari_pe_video"] is False
    assert salvat["3"]["creat"] == 1
    with pytest.raises(Exception):
        proces.seteaza_subtitrari("m", 9, True)


def test_fara_sursa_arde_peste_clip_si_scoate_inapoi(tmp_path, monkeypatch):
    """Pe calculatorul fara videoul sursa: subtitrarile se ard peste MP4, iar copia curata le
    poate scoate inapoi."""
    out = tmp_path / "output"
    out.mkdir()
    (out / "clip_03.mp4").write_bytes(b"curat")
    (out / "clip_03.words.json").write_text("[]", encoding="utf-8")
    recs = {"3": {"subtitrari_pe_video": False, "bucati": [[0, 5, "crop", 0]], "durata": 5,
                  "fisier_sursa": "raw/lipsa.mp4"}}

    class L:
        folder = tmp_path
        jurnal = tmp_path / "clipuri.json"
        m, cfg = {}, {"subtitrari": {}}

        def __init__(self, mid):
            self.recs = recs
            self.out = out

    monkeypatch.setattr(proces, "_Lucru", L)
    monkeypatch.setattr(proces, "_raport", lambda *a: None)
    monkeypatch.setattr(proces, "_finalizeaza", lambda *a: pytest.fail("nu are sursa"))
    monkeypatch.setattr(proces.montaj, "arde_pe_clip",
                        lambda intrare, cuv, b, d, iesire, cfg, **kw: iesire.write_bytes(b"cu subtitrari"))
    proces.seteaza_subtitrari("m", 3, True)
    assert (out / "clip_03.mp4").read_bytes() == b"cu subtitrari"
    assert (out / "clip_03.curat.mp4").read_bytes() == b"curat"
    proces.seteaza_subtitrari("m", 3, False)
    assert (out / "clip_03.mp4").read_bytes() == b"curat"
    assert recs["3"]["subtitrari_pe_video"] is False
