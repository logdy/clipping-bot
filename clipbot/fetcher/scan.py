"""Scanare rapida, fara descarcarea videoului: titlu, durata, graficul "Most replayed"
(heatmap) si subtitrarile automate YouTube cu timpi pe cuvant. Apoi descarca DOAR
secțiunile alese."""
import json
from pathlib import Path

from .. import store
from .download import EroareFetch, _inregistreaza, _js_runtimes, _misiune

LIMBI = ("ro", "ro-RO", "ro-orig")


def _ydl(**extra):
    import yt_dlp
    optiuni = {"quiet": True, "no_warnings": True, "noplaylist": True,
               "js_runtimes": _js_runtimes(), "retries": 5, **extra}
    return yt_dlp.YoutubeDL(optiuni)


def cuvinte_json3(date: dict) -> list:
    """Subtitrari YouTube json3 -> [{s, e, t}] (cuvinte aproximative, fara punctuatie)."""
    cuvinte = []
    for ev in date.get("events", []):
        segs = ev.get("segs") or []
        t0 = ev.get("tStartMs", 0)
        sfarsit_ev = t0 + ev.get("dDurationMs", 0)
        bucati = [(t0 + s.get("tOffsetMs", 0), s.get("utf8", "")) for s in segs]
        bucati = [(t, x.strip()) for t, x in bucati if x.strip() and x.strip() != "\n"]
        for k, (t, text) in enumerate(bucati):
            e = bucati[k + 1][0] if k + 1 < len(bucati) else min(sfarsit_ev, t + 800)
            for parte in text.split():
                if parte.startswith("[") or parte.endswith("]"):
                    continue
                cuvinte.append({"s": t / 1000, "e": max(e, t + 100) / 1000, "t": parte})
    cuvinte.sort(key=lambda w: w["s"])
    return cuvinte


def _alege_subtitrare(info: dict):
    for sursa, cheie in (("manual", "subtitles"), ("automat", "automatic_captions")):
        piste = info.get(cheie) or {}
        for limba in LIMBI:
            for f in piste.get(limba) or []:
                if f.get("ext") == "json3":
                    return sursa, limba, f["url"]
    return None, None, None


def scaneaza(mid: str, url: str, reia: bool = False) -> dict:
    cale_json = _misiune(mid)
    folder = cale_json.parent / "scan"
    folder.mkdir(exist_ok=True)
    index_cale = folder / "_index.json"
    index = json.loads(index_cale.read_text(encoding="utf-8")) if index_cale.exists() else {}
    if url in index and (folder / f"{index[url]}.json").exists() and not reia:
        return json.loads((folder / f"{index[url]}.json").read_text(encoding="utf-8"))
    with _ydl(skip_download=True) as ydl:
        try:
            info = ydl.extract_info(url, download=False)
        except Exception as e:  # yt_dlp.utils.DownloadError
            raise EroareFetch(f"Nu pot citi informațiile videoului: {e}") from e
        cache = folder / f"{info['id']}.json"
        tip, limba, sub_url = _alege_subtitrare(info)
        cuvinte = []
        if sub_url:
            cuvinte = cuvinte_json3(json.loads(ydl.urlopen(sub_url).read().decode("utf-8")))
    rezultat = {
        "id": info["id"], "url": info.get("webpage_url") or url, "titlu": info.get("title", ""),
        "durata": info.get("duration") or 0, "heatmap": info.get("heatmap") or [],
        "capitole": info.get("chapters") or [], "subtitrare": f"{tip}:{limba}" if tip else None,
        "cuvinte": cuvinte,
    }
    cache.write_text(json.dumps(rezultat, ensure_ascii=False), encoding="utf-8")
    index[url] = info["id"]
    index_cale.write_text(json.dumps(index, indent=1), encoding="utf-8")
    return rezultat


def descarca_sectiuni(mid: str, scan: dict, sectiuni: list, inaltime_max: int = 1080) -> list:
    """Descarca doar intervalele [(start, end)] din video. Intoarce caile fisierelor."""
    from yt_dlp.utils import download_range_func
    cale_json = _misiune(mid)
    raw = cale_json.parent / "raw"
    raw.mkdir(exist_ok=True)
    rezultat = []
    for a, b in sectiuni:
        a, b = int(max(a, 0)), int(min(b, scan["durata"] or b))
        tinta = raw / f"{scan['id']}_{a:05}-{b:05}.mp4"
        if not tinta.exists():
            optiuni = {
                "format": (f"bv*[height<={inaltime_max}][vcodec^=avc1]+ba[ext=m4a]/"
                           f"bv*[height<={inaltime_max}]+ba/b[height<={inaltime_max}]/b"),
                "merge_output_format": "mp4",
                "download_ranges": download_range_func(None, [(a, b)]),
                "outtmpl": str(tinta.with_suffix(".%(ext)s")),
            }
            try:
                with _ydl(**optiuni) as ydl:
                    ydl.download([scan["url"]])
            except Exception as e:
                raise EroareFetch(f"Descărcarea secțiunii {a}-{b} s a eșuat: {e}") from e
            if not tinta.exists():
                raise EroareFetch(f"Nu găsesc secțiunea descărcată: {tinta.name}")
        rezultat.append(tinta)
    _inregistreaza(cale_json, scan["url"], scan["titlu"], None)
    return rezultat
