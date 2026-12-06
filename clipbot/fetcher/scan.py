"""Scanare rapida, fara descarcarea videoului: titlu, durata, limba, graficul "Most replayed"
(doar YouTube), subtitrarile (orice site care le are) si, cand e nevoie, volumul pe secunde
dintr-o pista audio mica. Apoi se descarca DOAR secțiunile alese."""
import html
import json
import re
from pathlib import Path

from ..editor import analiza_wow
from .download import (FORMAT, SORTARE, EroareFetch, _inregistreaza, _misiune, inaltime_sursa,
                       optiuni_baza)

VERSIUNE = 2
_CENZURAT = re.compile(r"^_+[.,!?]*$")       # YouTube scrie injuraturile ca "[ __ ]"


def _ydl(url: str, **extra):
    import yt_dlp
    return yt_dlp.YoutubeDL({**optiuni_baza(url), **extra})


def informatii(url: str) -> dict:
    """Datele videoului (fara descarcare). Merge si cu "ytsearch1:text"."""
    try:
        with _ydl(url, skip_download=True) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:  # yt_dlp.utils.DownloadError
        raise EroareFetch(f"Nu pot citi informațiile videoului: {e}") from e
    if info.get("_type") in ("playlist", "multi_video") or info.get("entries"):
        intrari = [e for e in info.get("entries") or [] if e]
        if not intrari:
            raise EroareFetch("Nu am găsit niciun video.")
        info = intrari[0]
        if not info.get("formats") and info.get("url"):
            return informatii(info.get("webpage_url") or info["url"])
    if info.get("is_live"):
        raise EroareFetch("Videoul e live acum. Încearcă după ce se termină transmisiunea.")
    return info


def cauta(text: str, n: int = 8) -> list:
    """Cauta pe YouTube: [{titlu, url, durata, canal, vizualizari}]"""
    with _ydl("ytsearch", extract_flat="in_playlist", skip_download=True) as ydl:
        info = ydl.extract_info(f"ytsearch{n}:{text}", download=False)
    return [{"titlu": e.get("title"), "url": e.get("url") or e.get("webpage_url"),
             "durata": e.get("duration"), "canal": e.get("channel") or e.get("uploader"),
             "vizualizari": e.get("view_count")} for e in info.get("entries") or [] if e]


def cuvinte_json3(date: dict) -> list:
    """Subtitrari YouTube json3 -> [{s, e, t}] (cuvinte aproximative)."""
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
                if parte.startswith("[") or parte.endswith("]") or _CENZURAT.match(parte):
                    continue
                cuvinte.append({"s": t / 1000, "e": max(e, t + 100) / 1000, "t": parte})
    cuvinte.sort(key=lambda w: w["s"])
    return cuvinte


_TIMP = r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})"


def _sec(h, m, s, ms) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def cuvinte_vtt(text: str) -> list:
    """Subtitrari WebVTT sau SRT -> [{s, e, t}]; timpii cuvintelor sunt impartiti egal
    in fiecare replica. Replicile "rulante" (textul anterior repetat) se curata."""
    cuvinte, anterior = [], []
    for bloc in re.split(r"\n\s*\n", text.replace("\r", "")):
        m = re.search(_TIMP + r"\s*-->\s*" + _TIMP, bloc)
        if not m:
            continue
        a, b = _sec(*m.groups()[:4]), _sec(*m.groups()[4:])
        linii = bloc[m.end():].strip().splitlines()
        txt = html.unescape(re.sub(r"<[^>]+>|\{[^}]*\}", "", " ".join(linii)))
        noi = [x for x in txt.split()
               if not (x.startswith("[") or x.endswith("]") or _CENZURAT.match(x))]
        k = 0                       # cat din inceput repeta replica anterioara
        for L in range(min(len(anterior), len(noi)), 0, -1):
            if anterior[-L:] == noi[:L]:
                k = L
                break
        anterior, noi = noi, noi[k:]
        if not noi or b <= a:
            continue
        pas = (b - a) / len(noi)
        cuvinte += [{"s": round(a + i * pas, 3), "e": round(a + (i + 1) * pas, 3), "t": x}
                    for i, x in enumerate(noi)]
    return cuvinte


def limba_video(info: dict, ceruta: str = "auto"):
    """Limba vorbita: cea ceruta, altfel pista "-orig" a subtitrarilor automate YouTube,
    altfel ce declara site-ul. None = o detecteaza Whisper."""
    if ceruta and ceruta != "auto":
        return ceruta
    auto = info.get("automatic_captions") or {}
    orig = [k[:-5] for k in auto if k.endswith("-orig")]
    if orig:
        return orig[0].split("-")[0]
    if info.get("language"):
        return info["language"].split("-")[0]
    subs = [k for k in (info.get("subtitles") or {}) if k not in ("live_chat", "rechat")]
    if len(subs) == 1:
        return subs[0].split("-")[0]
    return None


def _alege_subtitrare(info: dict, limba):
    if not limba:
        return None
    for sursa, cheie in (("manual", "subtitles"), ("automat", "automatic_captions")):
        piste = info.get(cheie) or {}
        chei = [f"{limba}-orig", limba] + sorted(
            k for k in piste if k.split("-")[0] == limba and k not in (limba, f"{limba}-orig"))
        for k in chei:
            for ext in ("json3", "vtt", "srt"):
                for f in piste.get(k) or []:
                    if f.get("ext") == ext and f.get("url"):
                        return sursa, k, f["url"], ext
    return None


def _descarca_audio(url: str, folder: Path, vid: str) -> Path:
    """Cea mai mica pista audio (sau cel mai mic video, daca site-ul nu are audio separat)."""
    gasite = [f for f in folder.glob(f"{vid}.audio.*") if not f.name.endswith(".part")]
    if gasite:
        return gasite[0]
    optiuni = {"format": "wa/ba/w", "outtmpl": str(folder / f"{vid}.audio.%(ext)s"),
               "noprogress": True}
    try:
        with _ydl(url, **optiuni) as ydl:
            ydl.download([url])
    except Exception as e:
        raise EroareFetch(f"Nu pot descărca sunetul pentru scanare: {e}") from e
    gasite = [f for f in folder.glob(f"{vid}.audio.*") if not f.name.endswith(".part")]
    if not gasite:
        raise EroareFetch("Nu găsesc sunetul descărcat pentru scanare.")
    return gasite[0]


def scaneaza(mid: str, url: str, reia: bool = False, limba: str = "auto",
             cu_energie=None) -> dict:
    """cu_energie: True/False, sau None = doar daca lipseste Most replayed ori e gaming."""
    cale_json = _misiune(mid)
    folder = cale_json.parent / "scan"
    folder.mkdir(exist_ok=True)
    index_cale = folder / "_index.json"
    index = json.loads(index_cale.read_text(encoding="utf-8")) if index_cale.exists() else {}
    cache = folder / f"{index.get(url, '_')}.json"
    rezultat = None
    if url in index and cache.exists() and not reia:
        rezultat = json.loads(cache.read_text(encoding="utf-8"))
        if rezultat.get("v") != VERSIUNE:
            rezultat = None
        else:
            rezultat["cuvinte"] = [w for w in rezultat["cuvinte"] if not _CENZURAT.match(w["t"])]
    if rezultat is None:
        info = informatii(url)
        cache = folder / f"{info['id']}.json"
        lb = limba_video(info, limba)
        ales = _alege_subtitrare(info, lb)
        cuvinte = []
        if ales:
            sursa, cheie, sub_url, ext = ales
            try:
                with _ydl(url) as ydl:
                    brut = ydl.urlopen(sub_url).read().decode("utf-8", "replace")
                cuvinte = cuvinte_json3(json.loads(brut)) if ext == "json3" else cuvinte_vtt(brut)
            except Exception as e:  # noqa: BLE001 - subtitrarile sunt optionale
                print(f"   (nu am putut citi subtitrarea: {e})", flush=True)
        rezultat = {
            "v": VERSIUNE, "id": info["id"], "url": info.get("webpage_url") or url,
            "titlu": info.get("title", ""), "durata": info.get("duration") or 0,
            "limba": lb, "canal": info.get("channel") or info.get("uploader") or "",
            "categorii": info.get("categories") or [], "taguri": (info.get("tags") or [])[:30],
            "site": info.get("extractor_key") or "", "heatmap": info.get("heatmap") or [],
            "capitole": info.get("chapters") or [],
            "subtitrare": f"{ales[0]}:{ales[1]}" if ales and cuvinte else None,
            "cuvinte": cuvinte, "energie": None,
        }
    if cu_energie is None:
        cu_energie = not rezultat["heatmap"] or "Gaming" in rezultat["categorii"]
    lunga = rezultat["durata"] > 600
    if cu_energie and lunga and rezultat.get("energie") is None and rezultat["durata"] < 8 * 3600:
        print("   analizez sunetul prosodic (intonație, pauze dramatice, reacții)...", flush=True)
        try:
            cale_aud = _descarca_audio(url, folder, rezultat["id"])
            rezultat["energie"] = analiza_wow.analizeaza_audio_prosodic(cale_aud)
            rezultat["fisier_audio"] = cale_aud.name
        except EroareFetch as e:
            print(f"   (fără analiza sunetului: {e})", flush=True)
            rezultat["energie"] = []
    cache.write_text(json.dumps(rezultat, ensure_ascii=False), encoding="utf-8")
    index[url] = rezultat["id"]
    index_cale.write_text(json.dumps(index, indent=1), encoding="utf-8")
    return rezultat


def descarca_sectiuni(mid: str, scan: dict, sectiuni: list, inaltime_max: int = None) -> list:
    """Descarca doar intervalele [(start, end)] din video. Intoarce caile fisierelor."""
    from yt_dlp.utils import download_range_func
    cale_json = _misiune(mid)
    raw = cale_json.parent / "raw"
    raw.mkdir(exist_ok=True)
    rezultat = []
    h = inaltime_sursa(inaltime_max)
    # sectiunile vechi (1080p) au alt nume: nu se refolosesc la o calitate mai mare
    calitate = f"_{h}p" if h != 1080 else ""
    for a, b in sectiuni:
        a, b = int(max(a, 0)), int(min(b, scan["durata"] or b))
        tinta = raw / f"{scan['id']}_{a:05}-{b:05}{calitate}.mp4"
        if not tinta.exists():
            optiuni = {
                "format": FORMAT.format(h=h),
                "format_sort": SORTARE,
                "merge_output_format": "mp4",
                "download_ranges": download_range_func(None, [(a, b)]),
                "outtmpl": str(tinta.with_suffix(".%(ext)s")),
            }
            try:
                with _ydl(scan["url"], **optiuni) as ydl:
                    ydl.download([scan["url"]])
            except Exception as e:
                raise EroareFetch(f"Descărcarea secțiunii {a}-{b} s a eșuat: {e}") from e
            if not tinta.exists():
                raise EroareFetch(f"Nu găsesc secțiunea descărcată: {tinta.name}")
        rezultat.append(tinta)
    _inregistreaza(cale_json, scan["url"], scan["titlu"], None)
    return rezultat
