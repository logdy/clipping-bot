"""Randarea clipului vertical: bucati (fara pauze) x cadre (decupaj pe fata sau fundal blurat),
apoi lipire, subtitrari si normalizarea volumului."""
import shutil
import tempfile
from pathlib import Path

from ..comun import ASSETS, EroareClip, ffmpeg
from . import subtitrari
from .incadrare import SUS


def bucati_cu_cadre(intervale: list, plan: list, origine: float) -> list:
    """Intersecteaza intervalele pastrate cu cadrele camerei.
    Intoarce [(start_abs, sfarsit_abs, mod, x)]."""
    rezultat = []
    for a, b in intervale:
        for pa, pb, mod, x in plan:
            s, e = max(a, origine + pa), min(b, origine + pb)
            if e - s > 0.02:
                rezultat.append((s, e, mod, x))
    return rezultat


def _par(x: int) -> int:
    return int(x) // 2 * 2


def _filtru(mod: str, x, w: int, h: int, W: int, H: int, fps: float) -> str:
    final = f"setsar=1,fps={fps},format=yuv420p[v]"
    if mod == "crop":
        lc = min(int(h * 9 / 16) // 2 * 2, _par(w))
        return f"[0:v]crop={lc}:{h}:{x}:0,scale={W}:{H}:flags=lanczos,{final}"
    if mod == "stream":
        fx, fy, fw, fh = x
        Hs = round(H * SUS / 2) * 2
        Hj = H - Hs
        jw = min(_par(h * W / Hj), _par(w))          # jocul: decupaj central...
        jx = (w - jw) / 2
        if fx + fw / 2 > w / 2 and fx - jw >= jx - 0.1 * w:
            jx = min(jx, fx - jw)                     # ...mutat putin ca sa nu prinda
        elif fx + fw / 2 <= w / 2 and fx + fw + jw <= w and fx + fw <= jx + 0.1 * w:
            jx = max(jx, fx + fw)                     # facecam-ul si in partea de jos
        jx = _par(max(jx, 0))
        return (f"[0:v]split[a][b];[a]crop={fw}:{fh}:{fx}:{fy},scale={W}:{Hs}:flags=lanczos[sus];"
                f"[b]crop={jw}:{h}:{jx}:0,scale={W}:{Hj}:flags=lanczos[jos];"
                f"[sus][jos]vstack,{final}")
    return (f"[0:v]split[a][b];[a]scale={W // 4}:{H // 4}:force_original_aspect_ratio=increase,"
            f"crop={W // 4}:{H // 4},boxblur=12:2,scale={W}:{H},eq=brightness=-0.12[bg];"
            f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,{final}")


def pozitie_subtitrare(bucati: list, cfg: dict) -> int:
    """In modul "stream" subtitrarea sta pe linia dintre facecam si joc."""
    durate = {}
    for a, b, mod, _ in bucati:
        durate[mod] = durate.get(mod, 0) + b - a
    if durate.get("stream", 0) > 0.5 * sum(durate.values() or [1]):
        return round(cfg["video"]["inaltime"] * SUS / 2) * 2
    return cfg["subtitrari"]["y"]


def randeaza(sursa: Path, bucati: list, cuvinte: list, iesire: Path, cfg: dict,
             info: dict) -> float:
    v = cfg["video"]
    W, H, fps = v["latime"], v["inaltime"], round(info["fps"])
    iesire = iesire.resolve()
    iesire.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="clipbot_") as t:
        temp = Path(t)
        shutil.copytree(ASSETS / "fonts", temp / "fonts")
        lista, total = [], 0.0
        for n, (a, b, mod, x) in enumerate(bucati):
            cadre = max(round((b - a) * fps), 1)
            d = cadre / fps
            bucata = temp / f"b{n:03}.mkv"
            ffmpeg("-y", "-ss", f"{a:.4f}", "-i", sursa, "-t", f"{d:.4f}",
                   "-filter_complex", _filtru(mod, x, info["w"], info["h"], W, H, fps),
                   "-af", f"afade=t=in:d=0.01,afade=t=out:st={max(d - 0.01, 0):.4f}:d=0.01,"
                          f"aresample=48000,apad,atrim=0:{d:.4f}",
                   "-map", "[v]", "-map", "0:a:0", "-frames:v", str(cadre),
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", "14",
                   "-c:a", "pcm_s16le", "-ac", "2", bucata)
            lista.append(f"file '{bucata.name}'")
            total += d
        (temp / "lista.txt").write_text("\n".join(lista) + "\n", encoding="utf-8")
        cfg_sub = {**cfg, "subtitrari": {**cfg["subtitrari"],
                                          "y": pozitie_subtitrare(bucati, cfg)}}
        subtitrari.scrie(temp / "subs.ass", cuvinte, total, cfg_sub)
        partial = iesire.with_name(iesire.stem + ".partial.mp4")
        ffmpeg("-y", "-f", "concat", "-safe", "0", "-i", "lista.txt",
               "-vf", "ass=subs.ass:fontsdir=fonts",
               "-af", f"loudnorm=I={v['lufs']}:TP=-1.5:LRA=11,aresample=48000",
               "-c:v", "libx264", "-preset", v["preset"], "-crf", str(v["crf"]),
               "-pix_fmt", "yuv420p", "-r", str(fps), "-c:a", "aac", "-b:a", "192k",
               "-movflags", "+faststart", partial, cwd=temp)
        if not partial.exists():
            raise EroareClip("Randarea nu a produs fișierul.")
        partial.replace(iesire)
    return round(total, 2)
