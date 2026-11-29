"""Descarca un material al misiunii (yt-dlp) sau copiaza un fisier local."""
import difflib
import json
import re
import shutil
import unicodedata
from pathlib import Path
from urllib.parse import urlparse

from .. import store

EXT_VIDEO = {".mp4", ".mkv", ".webm", ".mov", ".m4v"}


class EroareFetch(Exception):
    pass


def _misiune(mid: str) -> Path:
    cale = store.MISIUNI / mid / "mission.json"
    if not cale.exists():
        raise EroareFetch(f"Nu există misiunea '{mid}'. Rulează întâi: python -m clipbot import")
    return cale


def _js_runtimes() -> dict:
    """yt-dlp are nevoie de un runtime JavaScript pentru YouTube."""
    gasite = {n: {} for n in ("deno", "node", "bun") if shutil.which(n)}
    if not gasite:
        raise EroareFetch("Lipsește Node.js sau Deno (necesar pentru YouTube). "
                          "Instalează Node.js LTS: winget install OpenJS.NodeJS.LTS")
    return gasite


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


def _inregistreaza(cale_json: Path, url: str, titlu: str, fisier: Path) -> None:
    date = json.loads(cale_json.read_text(encoding="utf-8"))
    materiale = date.setdefault("materiale", [])
    rel = fisier.relative_to(cale_json.parent).as_posix() if fisier else None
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


def descarca(mid: str, url: str, inaltime_max: int = 1080) -> Path:
    import yt_dlp
    cale_json = _misiune(mid)
    if urlparse(url).scheme not in ("http", "https"):
        raise EroareFetch(f"Link invalid: {url}")
    raw = cale_json.parent / "raw"
    raw.mkdir(exist_ok=True)
    optiuni = {
        "format": (f"bv*[height<={inaltime_max}][vcodec^=avc1]+ba[ext=m4a]/"
                   f"bv*[height<={inaltime_max}][ext=mp4]+ba[ext=m4a]/"
                   f"bv*[height<={inaltime_max}]+ba/b[height<={inaltime_max}]/b"),
        "merge_output_format": "mp4",
        "outtmpl": str(raw / "%(id)s.%(ext)s"),
        "noplaylist": True,
        "restrictfilenames": True,
        "js_runtimes": _js_runtimes(),
        "retries": 5,
        "concurrent_fragment_downloads": 4,
        "quiet": True,
        "noprogress": True,
        "progress_hooks": [_progres()],
    }
    try:
        with yt_dlp.YoutubeDL(optiuni) as ydl:
            info = ydl.extract_info(url, download=True)
            fisier = Path(ydl.prepare_filename(info)).with_suffix(".mp4")
    except yt_dlp.utils.DownloadError as e:
        raise EroareFetch(f"Descărcarea a eșuat: {e}") from e
    if not fisier.exists():
        raise EroareFetch(f"Nu găsesc fișierul descărcat: {fisier}")
    _inregistreaza(cale_json, url, info.get("title") or fisier.stem, fisier)
    return fisier


def copiaza(mid: str, sursa: Path) -> Path:
    cale_json = _misiune(mid)
    if sursa.suffix.lower() not in EXT_VIDEO or not sursa.is_file():
        raise EroareFetch(f"Nu e un fișier video: {sursa}")
    tinta = cale_json.parent / "raw" / sursa.name
    tinta.parent.mkdir(exist_ok=True)
    if sursa.resolve() != tinta.resolve():
        shutil.copy2(sursa, tinta)
    _inregistreaza(cale_json, "", sursa.stem, tinta)
    return tinta
