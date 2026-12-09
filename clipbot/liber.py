"""Clipuri din orice sursa, fara pagina de misiune: un link (YouTube, TikTok, Instagram,
Twitch, Kick, X, Facebook si orice alt site suportat de yt-dlp), un fisier video de pe
calculator sau un text de cautat pe YouTube."""
import hashlib
import json
import re
import unicodedata
from pathlib import Path

from . import store
from .editor.lexicon import FILTRE_LIBER, detecteaza_tema
from .fetcher import download, scan
from .models import Material, Misiune


def _slug(text: str, n: int = 40) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:n].strip("-") or "video"


def id_fisier(cale: Path, baza: Path = None) -> str:
    """ID-ul misiunii pentru un fisier local. Doua `episod.mp4` din foldere diferite NU au voie
    sa primeasca acelasi ID (importul ar refolosi copia primului din raw/): ID-ul are si un
    cod scurt din calea completa. O misiune veche fara cod ("fisier-episod") se refoloseste
    doar daca a fost facuta din exact acelasi fisier."""
    cale = Path(cale).expanduser().resolve()
    baza = baza or store.MISIUNI
    vechi = "fisier-" + _slug(cale.stem)
    json_vechi = baza / vechi / "mission.json"
    if json_vechi.exists():
        try:
            sursa_veche = json.loads(json_vechi.read_text(encoding="utf-8")).get("sursa") or ""
            if sursa_veche and Path(sursa_veche).expanduser().resolve() == cale:
                return vechi
        except (OSError, ValueError):
            pass
    cod = hashlib.sha1(str(cale).lower().encode("utf-8")).hexdigest()[:8]
    return f"{vechi}-{cod}"


def e_link(text: str) -> bool:
    return bool(re.match(r"https?://", text.strip(), re.I))


def interval(text: str):
    """"15-45" -> (15, 45). Accepta si "60—200", "60 - 200 s", "60-200 sec", "60 200",
    "60 la 200" si minute: "1-3 min" -> (60, 180)."""
    if not text or not str(text).strip():
        return None, None
    t = str(text).strip().lower().replace(",", ".")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:[-–—‒―~/]|la|pana la|până la|\s)\s*"
                     r"(\d+(?:\.\d+)?)\s*(s|sec|secunde|min|minute)?\.?", t)
    if not m:
        raise ValueError(f"Durată invalidă: {text} (exemplu: 20-45)")
    inm = 60 if (m.group(3) or "").startswith("min") else 1
    a, b = int(round(float(m.group(1)) * inm)), int(round(float(m.group(2)) * inm))
    if a >= b:
        raise ValueError(f"Durată invalidă: {text} (exemplu: 20-45)")
    return a, b


def pregateste(sursa: str, limba: str = "auto", tema: str = "auto", durata: str = None,
               hashtaguri=(), incadrare: str = "auto", fara_filtre: bool = False,
               glosar=(), stil_subtitrari: dict = None, cenzura: bool = True,
               cerinta: str = "", persoane=()):
    """Creeaza (sau actualizeaza) misiunea pentru sursa. Intoarce (id, link sau None).
    `persoane` = numele pe care titlul/descrierea au voie sa le foloseasca."""
    sursa = sursa.strip().strip('"').strip()
    dmin, dmax = interval(durata)
    tags = [t if t.startswith("#") else f"#{t}" for t in hashtaguri if t.strip("#")]
    lista_glosar = [g.strip() for g in (glosar or ()) if str(g).strip()]
    comun = dict(platforma="liber", durata_min=dmin, durata_max=dmax, hashtaguri=tags,
                 limba=limba or "auto", incadrare=incadrare or "auto", cenzura=cenzura,
                 exclude=[] if fara_filtre else list(FILTRE_LIBER),
                 glosar=lista_glosar, stil_subtitrari=stil_subtitrari,
                 cerinta=(cerinta or "").strip(),
                 persoane=[p.strip() for p in persoane or () if str(p).strip()])
    cale = Path(sursa).expanduser()
    if cale.is_file():
        if cale.suffix.lower() not in download.EXT_VIDEO:
            raise download.EroareFetch(f"Nu recunosc formatul video: {cale.name}")
        mid = id_fisier(cale)
        m = Misiune(id=mid, titlu=cale.stem, sursa=str(cale.resolve()), **comun,
                    tema=tema if tema != "auto" else detecteaza_tema(cale.stem))
        store.salveaza(m)
        download.copiaza(mid, cale)
        return mid, None
    if not e_link(sursa):
        print(f"Caut pe YouTube: «{sursa}»...", flush=True)
        sursa = "ytsearch1:" + sursa
    info = scan.informatii(sursa)
    url = info.get("webpage_url") or sursa
    titlu = info.get("title") or url
    m = Misiune(id=f"link-{_slug(info.get('extractor_key') or '', 12)}-{_slug(info['id'], 30)}",
                titlu=titlu, sursa=url, materiale=[Material(titlu, url)],
                canal=info.get("channel") or info.get("uploader") or "",
                taguri=(info.get("tags") or [])[:20],
                tema=tema if tema != "auto" else detecteaza_tema(
                    titlu, info.get("categories") or [], info.get("tags") or []),
                **comun)
    store.salveaza(m)
    print(f"Video: {titlu}" + (f" ({m.canal})" if m.canal else ""), flush=True)
    return m.id, url
