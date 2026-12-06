"""Calitatea imaginii: sursa pana la 4K (fara H.264 fortat, fara HDR), zoom mai mic la split,
accentuare discreta doar cand fata se mareste."""
import yt_dlp

from clipbot.editor import incadrare, montaj
from clipbot.fetcher import download


def _alege(h):
    def f(fid, inalt, vc, dr="SDR"):
        return dict(format_id=fid, url="http://x/" + fid, ext="mp4", height=inalt,
                    width=inalt * 16 // 9, vcodec=vc, acodec="none", dynamic_range=dr,
                    protocol="https", fps=25, tbr=1000)
    fm = [f("137", 1080, "avc1"), f("248", 1080, "vp9"), f("313", 2160, "vp9"),
          f("701", 2160, "av01", "HDR10"),
          dict(format_id="140", url="http://x/a", ext="m4a", acodec="mp4a.40.2", vcodec="none",
               protocol="https", abr=128)]
    info = dict(id="t", title="t", formats=fm, extractor="youtube", extractor_key="Youtube",
                webpage_url="http://x")
    o = {"format": download.FORMAT.format(h=h), "format_sort": download.SORTARE, "quiet": True,
         "simulate": True, "merge_output_format": "mp4"}
    return yt_dlp.YoutubeDL(o).process_ie_result(info, download=False)["format_id"]


def test_ia_4k_sdr_nu_h264_1080():
    assert _alege(2160) == "313+140"      # 4K VP9, nu HDR-ul AV1 si nu H.264 1080p
    assert _alege(1080) == "248+140"      # la aceeasi rezolutie: VP9 inaintea H.264


def test_implicit_2160():
    assert download.inaltime_sursa() == 2160
    assert download.inaltime_sursa(720) == 720


def test_split_mareste_mai_putin_la_1080p():
    w, h = 1920, 1080
    grup = [(500, 80, 1, 400, 90)] * 5          # fata mica, departe
    x, y, cw, ch = incadrare.cutie_split(grup, w, h, 900)
    assert 960 / ch <= 1.6                       # inainte ~1,9


def test_ascutire_doar_la_surse_mici():
    v = {"ascutire": 0.6}
    assert montaj.ascutire_pentru(1080, v) == 0.6
    assert montaj.ascutire_pentru(2160, v) == 0.0
    f = montaj._filtru("crop", 100, 1920, 1080, 1080, 1920, 30, ascutire=0.6)
    assert "unsharp=5:5:0.60" in f
    assert "unsharp" not in montaj._filtru("fit", 0, 1920, 1080, 1080, 1920, 30, ascutire=0.6)
