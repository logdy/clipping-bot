"""Unde sta titlul hook pe clipul 9:16, ca sa nu acopere fete (nici in split2/split3) si nici
subtitrarile.

Logica de alegere (functiile pure head_box/_covered/face_cost/candidates/choose_y/best_scale)
e preluata din OpenShorts, hook_placement.py — Copyright (c) 2024 OpenShorts, licenta MIT
(textul complet in LICENSES/openshorts-MIT.txt). Modificari fata de original:
- fetele vin din detectorul nostru YuNet (incadrare.fete) rulat pe clipul deja incadrat 9:16,
  nu din MediaPipe (fara dependenta noua, aceleasi fete ca la incadrare);
- benzile de subtitrare se calculeaza din montaj.pozitie_subtitrare (linia dintre panouri la
  split2/split3, `y` din config in rest) si NU se rezerva cand subtitrarile nu sunt arse pe video;
- titlul sta implicit pe TOT clipul, deci fetele se cauta pe tot clipul (mai des la inceput);
- locul preferat (`preferat`) vine din config ([titlu] y), nu e fix la 20%.

Toate inaltimile sunt fractiuni din inaltimea cadrului (0 = marginea de sus)."""

TOP_MARGIN = 0.06       # bara de stare / tab-urile „Following | For you”
BOTTOM_UI = 0.80        # numele contului + descrierea din TikTok / Reels
LEGACY_TOP = 0.20
BANDA_SUBTITRARE = 0.075  # jumatate din inaltimea benzii de subtitrare, in jurul liniei ei

MOVE_PENALTY = 0.05
STEP = 0.005
GOOD_ENOUGH = 0.08
SHRINK_SCALES = (1.0, 0.85, 0.72)


def head_box(face):
    """Caseta fetei (de la sprancene la barbie) crescuta la tot capul: par si frunte deasupra,
    putina barbie dedesubt. (x0, y0, x1, y1) in fractiuni din cadru."""
    x0, y0, x1, y1 = face
    w, h = x1 - x0, y1 - y0
    return (x0 - 0.15 * w, y0 - 0.6 * h, x1 + 0.15 * w, y1 + 0.2 * h)


def _covered(rect, box):
    """Cat din `box` acopera `rect`."""
    ix = min(rect[2], box[2]) - max(rect[0], box[0])
    iy = min(rect[3], box[3]) - max(rect[1], box[1])
    if ix <= 0 or iy <= 0:
        return 0.0
    area = (box[2] - box[0]) * (box[3] - box[1])
    return (ix * iy) / area if area > 0 else 0.0


def face_cost(rect, frames):
    """Media pe cadre a suprafetei de fata acoperite (doua fete pe jumatate = una intreaga)."""
    if not frames:
        return 0.0
    total = 0.0
    for faces in frames:
        total += sum(_covered(rect, head_box(f)) for f in faces or [])
    return total / len(frames)


def benzi_subtitrare(y_subtitrare: float = None, pe_video: bool = True) -> list:
    """Banda (sus, jos) pe care titlul nu are voie sa stea; [] daca subtitrarile nu sunt arse."""
    if not pe_video or y_subtitrare is None:
        return []
    return [(max(y_subtitrare - BANDA_SUBTITRARE, 0.0), min(y_subtitrare + BANDA_SUBTITRARE, 1.0))]


def candidates(box_h, bands, top=TOP_MARGIN, bottom=BOTTOM_UI, step=STEP):
    """Toate pozitiile de sus (fractiuni) care tin caseta in zona sigura si afara din benzi."""
    out = []
    n = int(round((bottom - box_h - top) / step))
    for i in range(n + 1):
        y = round(top + i * step, 4)
        if any(y < b1 and y + box_h > b0 for b0, b1 in bands):
            continue
        out.append(y)
    return out


def choose_y(box_w, box_h, frames, bands, preferred=LEGACY_TOP):
    """(y, cost) pentru o caseta centrata orizontal, sau (None, inf) daca nu incape nicaieri.
    frames = cate o lista de fete (x0, y0, x1, y1) pe fiecare cadru analizat."""
    x0 = (1.0 - box_w) / 2.0
    best = (None, float("inf"))
    for y in candidates(box_h, bands):
        cost = face_cost((x0, y, x0 + box_w, y + box_h), frames)
        score = cost + MOVE_PENALTY * abs(y - preferred)
        if score < best[1] - 1e-9:
            best = (y, score)
    if best[0] is None:
        return best
    y = best[0]
    return y, face_cost((x0, y, x0 + box_w, y + box_h), frames)


def best_scale(measure, frames, bands, scales=SHRINK_SCALES, preferred=LEGACY_TOP):
    """Intai marimea normala; textul se micsoreaza doar daca tot acopera o fata.
    measure(scale) -> (box_w, box_h) in fractiuni. Intoarce (scale, y, cost); y None = nu
    incape nicaieri (apelantul pune titlul la locul preferat)."""
    tried = []
    for scale in scales:
        box_w, box_h = measure(scale)
        y, cost = choose_y(box_w, box_h, frames, bands, preferred)
        if y is not None and cost <= GOOD_ENOUGH:
            return scale, y, cost
        tried.append((cost, -scale, y))
    fits = [t for t in tried if t[2] is not None]
    if not fits:
        return scales[0], None, float("inf")
    cost, neg_scale, y = min(fits)
    return -neg_scale, y, cost


# ---------------------------------------------------------------- pixeli (al nostru)

def fete_pe_clip(clip, durata: float, W: int = 1080, H: int = 1920, n_inceput: int = 4,
                 n_rest: int = 6) -> list:
    """Fetele (x0, y0, x1, y1 in fractiuni) pe cadre din clipul DEJA incadrat 9:16: cateva in
    primele 5 s (acolo se citeste titlul) si restul intinse pe tot clipul (titlul ramane)."""
    from . import incadrare
    timpi = [min(5.0, durata) * (i + 0.5) / n_inceput for i in range(n_inceput)]
    if durata > 6:
        timpi += [5.0 + (durata - 5.0) * (i + 0.5) / n_rest for i in range(n_rest)]
    cadre = []
    for t in timpi:
        try:
            det = incadrare.fete(clip, t, 0.26, W, H, fps=4.0)
        except Exception:  # noqa: BLE001  (fara OpenCV / video stricat: titlul la locul preferat)
            return []
        fete_t = []
        for _, lista in det[:1]:
            for cx, fw, scor, cy, fh in lista:
                if scor >= 0.7:
                    fete_t.append(((cx - fw / 2) / W, (cy - fh / 2) / H,
                                   (cx + fw / 2) / W, (cy + fh / 2) / H))
        cadre.append(fete_t)
    return cadre
