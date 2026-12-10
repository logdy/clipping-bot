"""Titlul hook desenat ca imagine PNG transparenta (Pillow), ca sa poata avea emoji COLOR si
diacritice corecte (libass/ASS nu deseneaza sigur emoji pe Windows). FFmpeg il suprapune peste
clip cu `overlay`, separat de subtitrari.

Partea de emoji (_EMOJI_RE, _load_emoji_font, _split_emoji_runs, _emoji_scale,
_measure_width, _render_emoji_chunk, _draw_mixed) e preluata din OpenShorts, hooks.py —
Copyright (c) 2024 OpenShorts, licenta MIT (textul complet in LICENSES/openshorts-MIT.txt).
Modificari: doar stilul „outline” (text alb cu contur negru, fara cutie: aspectul nativ
TikTok cerut de utilizator), fontul nostru Montserrat, impartirea pe randuri echilibrata,
fara majuscule fortate."""
import re
import subprocess
import sys
from pathlib import Path

from ..comun import ASSETS

FONTURI = ASSETS / "fonts"
ALB, NEGRU = (255, 255, 255), (0, 0, 0)

# Intervalele de cod pentru care Montserrat nu are glife (ar iesi patratele).
_EMOJI_RE = re.compile(
    "["
    "\U0001F000-\U0001FAFF"  # emoticons, symbols, transport, supplemental
    "\U00002600-\U000027BF"  # misc symbols + dingbats
    "\U0001F1E6-\U0001F1FF"  # regional indicators (flags)
    "\U00002B00-\U00002BFF"  # arrows, stars
    "\U0000FE0E\U0000FE0F"   # variation selectors
    "\U0000200D"             # zero-width joiner
    "\U000020E3"             # combining keycap
    "]+"
)

# Fonturi cu emoji color, cautate la rulare (Windows intai: Segoe UI Emoji).
_EMOJI_FONT_CANDIDATES = [
    "C:\\Windows\\Fonts\\seguiemj.ttf",
    "/mnt/c/Windows/Fonts/seguiemj.ttf",
    str(FONTURI / "NotoColorEmoji.ttf"),
    "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
    "/usr/share/fonts/noto-emoji/NotoColorEmoji.ttf",
    "/System/Library/Fonts/Apple Color Emoji.ttc",
]
# NotoColorEmoji se incarca DOAR la marimea lui bitmap; glifele se scaleaza la desenare.
_EMOJI_BITMAP_SIZES = [109, 128, 136, 160, 96, 72, 64, 32]


def asigura_pillow() -> bool:
    """Pillow e in requirements.txt, dar .venv-ul existent nu se reinstaleaza la `git pull`:
    la prima nevoie il instalam singuri (o singura data)."""
    try:
        import PIL  # noqa: F401
        return True
    except ImportError:
        pass
    print("   Instalez Pillow (desenarea titlului cu emoji), o singură dată...", flush=True)
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                        "-q", "pillow"], check=True, timeout=600)
        import PIL  # noqa: F401,F811
        return True
    except Exception:  # noqa: BLE001
        return False


def _load_emoji_font(font_size):
    """(font, marime_nativa) pentru un font cu emoji, sau None."""
    from PIL import ImageFont
    for path in _EMOJI_FONT_CANDIDATES:
        if not Path(path).exists():
            continue
        try:
            return ImageFont.truetype(path, font_size), font_size
        except Exception:  # noqa: BLE001
            pass
        for native in _EMOJI_BITMAP_SIZES:
            try:
                return ImageFont.truetype(path, native), native
            except Exception:  # noqa: BLE001
                continue
    return None


def _split_emoji_runs(text):
    """Imparte textul in bucati (e_emoji, text)."""
    runs = []
    pos = 0
    for m in _EMOJI_RE.finditer(text):
        if m.start() > pos:
            runs.append((False, text[pos:m.start()]))
        runs.append((True, m.group()))
        pos = m.end()
    if pos < len(text):
        runs.append((False, text[pos:]))
    return runs


def _emoji_scale(font, emoji_font):
    efont, native = emoji_font
    target = getattr(font, "size", native)
    return target / float(native) if native else 1.0


def _measure_width(draw, text, font, emoji_font):
    width = 0.0
    for is_emoji, chunk in _split_emoji_runs(text):
        if is_emoji and emoji_font:
            width += (draw.textlength(chunk, font=emoji_font[0])
                      * _emoji_scale(font, emoji_font))
        else:
            width += draw.textlength(chunk, font=font)
    return width


def _render_emoji_chunk(chunk, emoji_font, scale, fill):
    from PIL import Image, ImageDraw
    efont, native = emoji_font
    probe = ImageDraw.Draw(Image.new('RGBA', (1, 1)))
    w = int(probe.textlength(chunk, font=efont))
    if w <= 0:
        return None
    tmp = Image.new('RGBA', (w, int(native * 1.3)), (0, 0, 0, 0))
    d = ImageDraw.Draw(tmp)
    try:
        d.text((0, 0), chunk, font=efont, embedded_color=True)
    except TypeError:
        d.text((0, 0), chunk, font=efont, fill=fill)
    if scale == 1.0:
        return tmp
    return tmp.resize((max(int(w * scale), 1), max(int(tmp.height * scale), 1)), Image.LANCZOS)


def _draw_mixed(img, draw, xy, text, font, emoji_font, fill, outline=None):
    """Deseneaza un rand: textul cu fontul normal (cu contur), emoji cu fontul color."""
    x, y = xy
    stroke_w = outline[1] if outline else 0
    stroke_fill = outline[0] if outline else None
    for is_emoji, chunk in _split_emoji_runs(text):
        if is_emoji and emoji_font:
            scale = _emoji_scale(font, emoji_font)
            rendered = _render_emoji_chunk(chunk, emoji_font, scale, fill)
            if rendered is not None:
                # emoji centrat vertical pe inaltimea literelor mari
                img.alpha_composite(rendered, (int(x), int(y + font.size * 0.08)))
                x += draw.textlength(chunk, font=emoji_font[0]) * scale
        else:
            if stroke_w:
                draw.text((x, y), chunk, font=font, fill=fill,
                          stroke_width=stroke_w, stroke_fill=stroke_fill)
            else:
                draw.text((x, y), chunk, font=font, fill=fill)
            x += draw.textlength(chunk, font=font)


# ------------------------------------------------------------------- al nostru

def cale_font(nume: str = "Montserrat Black") -> Path:
    for cand in (FONTURI / f"{nume.replace(' ', '-')}.ttf", FONTURI / f"{nume}.ttf",
                 FONTURI / "Montserrat-Black.ttf"):
        if cand.exists():
            return cand
    return FONTURI / "Montserrat-ExtraBold.ttf"


def randuri(text: str, latime_max: float, masoara) -> list:
    """Imparte titlul pe randuri cat mai egale (nu un rand lung si unul cu un cuvant)."""
    cuvinte = text.split()
    if not cuvinte:
        return []
    if masoara(text) <= latime_max:
        return [text]
    for n in range(2, len(cuvinte) + 1):
        tinta = masoara(text) / n
        rez, linie = [], []
        for w in cuvinte:
            incercare = " ".join(linie + [w])
            if linie and (masoara(incercare) > latime_max or
                          (masoara(incercare) > tinta * 1.15 and len(rez) < n - 1)):
                rez.append(" ".join(linie))
                linie = [w]
            else:
                linie.append(w)
        rez.append(" ".join(linie))
        if all(masoara(r) <= latime_max for r in rez):
            return rez
    return cuvinte


def deseneaza(text: str, latime_video: int = 1080, marime: int = 38, scale: float = 1.0,
              latime_max: float = 0.86, contur: int = 5, font: str = "Montserrat Black"):
    """PIL.Image RGBA cu titlul (text alb, contur negru, centrat). Nu forteaza majuscule."""
    from PIL import Image, ImageDraw, ImageFont
    fnt = ImageFont.truetype(str(cale_font(font)), max(int(marime * scale), 12))
    emoji_font = _load_emoji_font(fnt.size)
    text = " ".join((text or "").split())
    if emoji_font is None:                       # fara font de emoji: scoatem emoji (nu patratele)
        text = re.sub(r"[ \t]{2,}", " ", _EMOJI_RE.sub("", text)).strip()
    sonda = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    stroke = max(int(contur * scale), 1)
    linii = randuri(text, latime_video * latime_max - 2 * stroke,
                    lambda t: _measure_width(sonda, t, fnt, emoji_font)) or [" "]
    sus, jos = sonda.textbbox((0, 0), "ĂÂÎȘȚăâîșțgjpqy", font=fnt)[1::2]
    inaltime_rand = int((jos - sus) * 1.18)
    latimi = [int(_measure_width(sonda, ln, fnt, emoji_font)) for ln in linii]
    W = max(latimi) + 2 * stroke + 8
    H = inaltime_rand * len(linii) + 2 * stroke + 8
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    for i, (ln, lw) in enumerate(zip(linii, latimi)):
        _draw_mixed(img, draw, ((W - lw) / 2, stroke + 4 - sus + i * inaltime_rand), ln, fnt,
                    emoji_font, fill=ALB, outline=(NEGRU, stroke))
    return img


def salveaza(text: str, cale: Path, **kw) -> tuple:
    """Scrie PNG-ul si intoarce (latime, inaltime) in pixeli."""
    img = deseneaza(text, **kw)
    img.save(cale)
    return img.size
