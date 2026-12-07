"""Cadre JPEG dintr-un video, pentru AI-ul care vede imagini (Gemini): clasamentul final si
titlul hook. Ideea (cateva cadre la o rezolutie lizibila, raspuns la o intrebare concreta) e
preluata din openshorts (hook_grounding.py, MIT); aici cadrele se scot cu FFmpeg, fara OpenCV."""
import subprocess
from pathlib import Path

from .. import hardware


def timpi_uniformi(a: float, b: float, n: int = 4, cu_primul: bool = True) -> list:
    """n momente in [a, b]: primul cadru (cat mai aproape de a) si restul intinse pe clip,
    niciunul in ultima jumatate de secunda (acolo poate fi deja taietura)."""
    if b <= a or n <= 0:
        return []
    durata = b - a
    if cu_primul:
        rest = [a + durata * (i + 0.5) / n for i in range(1, n)]
        timpi = [a + min(0.05, durata / 4)] + rest
    else:
        timpi = [a + durata * (i + 0.5) / n for i in range(n)]
    return [round(min(t, max(b - 0.5, a)), 3) for t in timpi]


def jpeg(cale: Path, t: float, latime: int = 640, filtru: str = "") -> bytes:
    """Un cadru JPEG la secunda t (b"" daca nu se poate). `filtru` = lant FFmpeg aplicat
    inainte de micsorare (ex. incadrarea 9:16 a clipului)."""
    vf = (filtru + "," if filtru else "") + f"scale={int(latime)}:-2"
    try:
        p = subprocess.run(
            ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error",
             "-ss", f"{max(t, 0):.3f}", "-i", str(cale), "-frames:v", "1", "-vf", vf,
             "-q:v", "4", "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
            capture_output=True, timeout=60, creationflags=hardware.flags_proces_fundal())
    except (OSError, subprocess.SubprocessError):
        return b""
    return p.stdout if p.returncode == 0 else b""


def jpeguri(cale: Path, timpi: list, latime: int = 640) -> list:
    return [x for x in (jpeg(cale, t, latime) for t in timpi) if x]
