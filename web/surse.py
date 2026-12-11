"""Ce linkuri primim: doar cele pe care yt-dlp le recunoaște printr-un extractor anume
(YouTube, TikTok, Instagram, Twitch, Vimeo...), verificat fără rețea.

Extractorul „generic” (orice pagină cu un video în ea) e refuzat: ar descărca orice adresă,
inclusiv una care redirecționează spre rețeaua de acasă a nodului de procesare. Pentru un
fișier video oarecare, clientul îl încarcă direct.
"""
from functools import lru_cache

MESAJ_NERECUNOSCUT = ("Nu recunosc site-ul din link. Merg YouTube, TikTok, Instagram, Facebook, "
                      "Twitch, Kick, X, Vimeo și alte platforme video. Dacă ai fișierul, "
                      "încarcă-l direct.")


@lru_cache(maxsize=1)
def _extractoare() -> tuple:
    try:
        from yt_dlp.extractor import gen_extractor_classes
    except ImportError:
        return ()
    return tuple(ie for ie in gen_extractor_classes() if ie.ie_key() != "Generic")


def disponibil() -> bool:
    return bool(_extractoare())


def platforma(url: str):
    """Numele platformei pentru link, sau None dacă doar extractorul generic l-ar lua."""
    for ie in _extractoare():
        try:
            if ie.suitable(url):
                return ie.IE_NAME
        except Exception:  # noqa: S112 - un extractor stricat nu oprește verificarea
            continue
    return None
