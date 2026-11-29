"""Utilitare comune: FFmpeg, configurare."""
import json
import shutil
import subprocess
from pathlib import Path

RADACINA = Path(__file__).resolve().parent.parent
ASSETS = RADACINA / "assets"


class EroareClip(Exception):
    pass


def config() -> dict:
    try:
        import tomllib
    except ModuleNotFoundError:
        import tomli as tomllib
    with open(RADACINA / "config" / "editor.toml", "rb") as f:
        return tomllib.load(f)


def ffmpeg(*args, cwd=None) -> str:
    if not shutil.which("ffmpeg"):
        raise EroareClip("Lipsește FFmpeg. Rulează 1_INSTALEAZA.bat.")
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", *map(str, args)], cwd=cwd,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode:
        raise EroareClip("FFmpeg a eșuat:\n" + p.stderr[-2500:])
    return p.stderr


def info_video(cale: Path) -> dict:
    p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,r_frame_rate:format=duration", "-of", "json",
                        str(cale)], capture_output=True, text=True)
    if p.returncode:
        raise EroareClip(f"Nu pot citi {cale.name}: {p.stderr[-500:]}")
    d = json.loads(p.stdout)
    s = d["streams"][0]
    num, den = map(int, s["r_frame_rate"].split("/"))
    return {"w": s["width"], "h": s["height"], "fps": num / den,
            "durata": float(d["format"]["duration"])}
