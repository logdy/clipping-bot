"""Utilitare comune: FFmpeg, configurare."""
import json
import os
import shutil
import subprocess
from pathlib import Path

RADACINA = Path(__file__).resolve().parent.parent
ASSETS = RADACINA / "assets"


class EroareClip(Exception):
    pass


def _imbina(baza: dict, peste: dict) -> dict:
    """Pune setarile din `peste` peste `baza`, pe sectiuni (nu inlocuieste o sectiune intreaga)."""
    for k, v in peste.items():
        if isinstance(v, dict) and isinstance(baza.get(k), dict):
            _imbina(baza[k], v)
        else:
            baza[k] = v
    return baza


def config() -> dict:
    """config/editor.toml. Variabila CLIPBOT_CONFIG_EXTRA (calea unui alt .toml) schimba doar
    cateva setari peste el; o foloseste nodul de procesare al site-ului (web/nod.toml), ca
    Studio sa ramana neatins."""
    try:
        import tomllib
    except ModuleNotFoundError:
        import tomli as tomllib
    with open(RADACINA / "config" / "editor.toml", "rb") as f:
        cfg = tomllib.load(f)
    extra = os.environ.get("CLIPBOT_CONFIG_EXTRA", "").strip()
    if extra:
        with open(extra, "rb") as f:
            _imbina(cfg, tomllib.load(f))
    return cfg


def ffmpeg(*args, cwd=None) -> str:
    if not shutil.which("ffmpeg"):
        raise EroareClip("Lipsește FFmpeg. Rulează 1_INSTALEAZA.bat.")
    from . import hardware
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", *map(str, args)], cwd=cwd,
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=hardware.flags_proces_fundal())
    if p.returncode:
        raise EroareClip("FFmpeg a eșuat:\n" + p.stderr[-2500:])
    return p.stderr


def info_video(cale: Path) -> dict:
    p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,r_frame_rate,avg_frame_rate:stream_tags=rotate:"
                        "stream_side_data=rotation:format=duration", "-of", "json",
                        str(cale)], capture_output=True, text=True)
    if p.returncode:
        raise EroareClip(f"Nu pot citi {cale.name}: {p.stderr[-500:]}")
    d = json.loads(p.stdout)
    if not d.get("streams"):
        raise EroareClip(f"{cale.name} nu are imagine (e doar audio?).")
    s = d["streams"][0]

    def fps(text):
        try:
            num, den = map(float, (text or "0/0").split("/"))
            return num / den if den else 0.0
        except ValueError:
            return 0.0
    f = fps(s.get("avg_frame_rate"))
    if not 5 <= f <= 120:
        f = fps(s.get("r_frame_rate"))
    f = min(max(f or 30.0, 10.0), 60.0)       # telefoanele dau uneori valori ciudate
    rotatie = int(float((s.get("tags") or {}).get("rotate", 0) or 0))
    for sd in s.get("side_data_list") or []:
        if "rotation" in sd:
            rotatie = int(float(sd["rotation"]))
    w, h = s["width"], s["height"]
    if abs(rotatie) % 180 == 90:              # filmat vertical cu telefonul
        w, h = h, w
    durata = float((d.get("format") or {}).get("duration") or 0)
    return {"w": w, "h": h, "fps": f, "durata": durata}


def energie(cale: Path, rata: int = 8000) -> list:
    """Volumul fiecarei secunde, normalizat 0-1 (0 = liniste obisnuita, 1 = cele mai
    zgomotoase momente: strigate, ras, reactii). Citeste sunetul in flux, merge si pe ore."""
    import numpy as np
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-i", str(cale), "-vn", "-ac", "1",
                          "-ar", str(rata), "-f", "s16le", "-"], stdout=subprocess.PIPE)
    db = []
    while True:
        buf = p.stdout.read(rata * 2)
        if len(buf) < rata:                    # sub o jumatate de secunda: gata
            break
        x = np.frombuffer(buf[:len(buf) // 2 * 2], np.int16).astype(np.float32) / 32768
        db.append(20 * np.log10(np.sqrt(np.mean(x * x)) + 1e-6))
    p.wait()
    if not db:
        return []
    v = np.array(db)
    lo, hi = np.percentile(v, 10), np.percentile(v, 98)
    return [round(float(x), 3) for x in np.clip((v - lo) / max(hi - lo, 1e-3), 0, 1)]
