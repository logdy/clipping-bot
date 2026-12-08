"""Defectul „fundal verde” (clip „larg” cu croma zero pe jumatate din fundal): detectorul il
gaseste, nu se declanseaza pe imagini normale/verzi, iar filtrele pun format=yuv420p la intrare."""
import shutil
import subprocess

import pytest

from clipbot.editor import montaj

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="fara FFmpeg")


def _video(cale, vf, sursa="testsrc2=s=540x960:d=2:r=25"):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", sursa, "-vf", vf,
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(cale)], check=True)


def test_detecteaza_croma_zero_pe_jumatate(tmp_path):
    rau = tmp_path / "rau.mp4"
    # ca la clipul utilizatorului: in jumatatea dreapta U=V=0 (verde pur), luma pastrata
    _video(rau, "format=yuv444p,geq=lum='lum(X,Y)':cb='if(gt(X,W/2),0,cb(X,Y))':"
                "cr='if(gt(X,W/2),0,cr(X,Y))',format=yuv420p")
    assert montaj.culori_stricate(rau, 2.0)


def test_nu_se_declanseaza_pe_imagini_normale_sau_iarba(tmp_path):
    bun = tmp_path / "bun.mp4"
    _video(bun, "null")
    assert not montaj.culori_stricate(bun, 2.0)
    verde = tmp_path / "verde.mp4"            # green screen / iarba: verde intens, dar real
    _video(verde, "null", sursa="color=c=0x00FF00:s=540x960:d=2:r=25")
    assert not montaj.culori_stricate(verde, 2.0)


def test_filtrele_incep_cu_format_8_biti():
    for mod, x in (("crop", 100), ("larg", 960), ("fit", 0), ("split2", [(0, 0, 960, 540)] * 2)):
        f = montaj._filtru(mod, x, 1920, 1080, 1080, 1920, 30)
        assert f.startswith("[0:v]format=yuv420p,"), mod
