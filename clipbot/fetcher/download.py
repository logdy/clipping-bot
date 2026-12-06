"""Descarca un material al misiunii (yt-dlp: YouTube, TikTok, Instagram, Twitch, Kick, X,
Facebook si sute de alte site-uri) sau aduce un fisier video local."""
import difflib
import json
import os
import re
import shutil
import unicodedata
from pathlib import Path
from urllib.parse import urlparse

from .. import store

EXT_VIDEO = {".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi", ".flv", ".wmv", ".ts", ".mts",
             ".m2ts", ".mpg", ".mpeg", ".3gp", ".ogv", ".vob", ".mxf", ".gif"}


# Cea mai buna imagine pana la {h} (implicit 2160p, `[video] sursa_max`). Inainte se cerea H.264
# (avc1) pana la 1080p: varianta cea mai slaba de pe YouTube, iar la 9:16 fata decupata se marea de
# ~1,9 ori. yt-dlp prefera singur AV1 > VP9 > H.264 la aceeasi rezolutie.
FORMAT = ("bv*[height<={h}]+ba[ext=m4a]/bv*[height<={h}]+ba/b[height<={h}]/bv*+ba/b")
# HDR convertit la yuv420p iese cu culori spalate: se ia varianta SDR (YouTube o are mereu)
SORTARE = ["+hdr"]


def inaltime_sursa(inaltime_max: int = None) -> int:
    if inaltime_max:
        return int(inaltime_max)
    from ..comun import config
    return int((config().get("video") or {}).get("sursa_max", 2160))


class EroareFetch(Exception):
    pass


def _misiune(mid: str) -> Path:
    cale = store.MISIUNI / mid / "mission.json"
    if not cale.exists():
        raise EroareFetch(f"Nu există misiunea '{mid}'. Rulează întâi: python -m clipbot import")
    return cale


def e_youtube(url: str) -> bool:
    gazda = (urlparse(url).hostname or "").lower()
    return url.startswith("ytsearch") or gazda.endswith(("youtube.com", "youtu.be"))


def _js_runtimes(obligatoriu: bool = True) -> dict:
    """yt-dlp are nevoie de un runtime JavaScript pentru YouTube."""
    gasite = {n: {} for n in ("deno", "node", "bun") if shutil.which(n)}
    if not gasite and obligatoriu:
        raise EroareFetch("Lipsește Node.js sau Deno (necesar pentru YouTube). "
                          "Instalează Node.js LTS: winget install OpenJS.NodeJS.LTS")
    return gasite


class _Liniste:
    """Jurnal pentru yt-dlp: erorile ajung la noi ca exceptii, restul e zgomot
    (inclusiv avertismentul repetat despre Python 3.10)."""
    def debug(self, msg):
        pass

    info = warning = error = debug


def optiuni_baza(url: str) -> dict:
    optiuni = {"quiet": True, "no_warnings": True, "noplaylist": True, "retries": 5,
               "logger": _Liniste()}
    js = _js_runtimes(obligatoriu=e_youtube(url))
    if js:
        optiuni["js_runtimes"] = js
    return optiuni


def _progres():
    ultim = {"p": -10}

    def hook(d):
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                p = int(d["downloaded_bytes"] * 100 / total)
                if p >= ultim["p"] + 10:
                    ultim["p"] = p - p % 10
                    print(f"  descărcat {ultim['p']}% din {Path(d['filename']).name}", flush=True)
        elif d.get("status") == "finished":
            ultim["p"] = -10
    return hook


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFD", (text or "").lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return " ".join(re.findall(r"\w+", text))


def _acelasi_titlu(a: str, b: str) -> bool:
    a, b = _norm(a), _norm(b)
    return bool(a and b) and (a in b or b in a or
                              difflib.SequenceMatcher(None, a, b).ratio() > 0.7)


def _cale_rel_sau_abs(cale_json: Path, fisier: Path) -> str:
    if not fisier:
        return None
    try:
        return fisier.resolve().relative_to(cale_json.parent.resolve()).as_posix()
    except ValueError:
        return fisier.resolve().as_posix()


def _inregistreaza(cale_json: Path, url: str, titlu: str, fisier: Path) -> None:
    date = json.loads(cale_json.read_text(encoding="utf-8"))
    materiale = date.setdefault("materiale", [])
    rel = _cale_rel_sau_abs(cale_json, fisier) if fisier else None
    gasit = next((m for m in materiale if url and m.get("url") == url), None) or \
        next((m for m in materiale if not m.get("url") and _acelasi_titlu(m.get("titlu"), titlu)),
             None)
    if gasit:
        if rel:
            gasit["fisier"] = rel
        if url:
            gasit["url"] = url
    else:
        materiale.append({"titlu": titlu, "url": url or None,
                          **({"fisier": rel} if rel else {})})
    tmp = cale_json.with_suffix(".tmp")
    tmp.write_text(json.dumps(date, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cale_json)


def descarca(mid: str, url: str, inaltime_max: int = None) -> Path:
    import yt_dlp
    cale_json = _misiune(mid)
    if urlparse(url).scheme not in ("http", "https") and not url.startswith("ytsearch"):
        raise EroareFetch(f"Link invalid: {url}")
    raw = cale_json.parent / "raw"
    raw.mkdir(exist_ok=True)
    optiuni = {
        **optiuni_baza(url),
        "format": FORMAT.format(h=inaltime_sursa(inaltime_max)),
        "format_sort": SORTARE,
        "merge_output_format": "mp4",
        "outtmpl": str(raw / "%(id)s.%(ext)s"),
        "restrictfilenames": True,
        "concurrent_fragment_downloads": 4,
        "noprogress": True,
        "progress_hooks": [_progres()],
    }
    try:
        with yt_dlp.YoutubeDL(optiuni) as ydl:
            info = ydl.extract_info(url, download=True)
            if info.get("entries"):                       # cautare: primul rezultat
                info = next(e for e in info["entries"] if e)
            fisier = Path(ydl.prepare_filename(info)).with_suffix(".mp4")
    except yt_dlp.utils.DownloadError as e:
        raise EroareFetch(f"Descărcarea a eșuat: {e}") from e
    if not fisier.exists():
        gasite = sorted(raw.glob(f"{info.get('id')}.*"), key=lambda f: -f.stat().st_size)
        gasite = [f for f in gasite if f.suffix.lower() in EXT_VIDEO]
        fisier = gasite[0] if gasite else fisier
    if not fisier.exists():
        raise EroareFetch(f"Nu găsesc fișierul descărcat: {fisier}")
    _inregistreaza(cale_json, info.get("webpage_url") or url, info.get("title") or fisier.stem,
                   fisier)
    return fisier


def _acelasi_fisier(a: Path, b: Path) -> bool:
    """Hard link spre acelasi fisier (os.link) sau, macar, aceeasi marime si data."""
    try:
        if os.path.samefile(a, b):
            return True
        sa, sb = a.stat(), b.stat()
        return sa.st_size == sb.st_size and int(sa.st_mtime) == int(sb.st_mtime)
    except OSError:
        return False


def copiaza(mid: str, sursa: Path) -> Path:
    cale_json = _misiune(mid)
    sursa = sursa.expanduser().resolve()
    if sursa.suffix.lower() not in EXT_VIDEO or not sursa.is_file():
        raise EroareFetch(f"Nu e un fișier video: {sursa}")
    tinta = cale_json.parent / "raw" / sursa.name
    tinta.parent.mkdir(exist_ok=True)
    if tinta.exists() and not _acelasi_fisier(tinta, sursa):
        # alt fisier cu acelasi nume (ex. alt `episod.mp4`): nu refolosim copia veche
        tinta.unlink()
    if not tinta.exists():
        try:
            os.link(sursa, tinta)          # acelasi disc: fara copie, 0 spatiu in plus
        except OSError:
            # alt disc (ex. D:\ sau stick extern): folosim direct calea originala, fara copiere!
            _inregistreaza(cale_json, "", sursa.stem, sursa)
            return sursa
    _inregistreaza(cale_json, "", sursa.stem, tinta)
    return tinta
