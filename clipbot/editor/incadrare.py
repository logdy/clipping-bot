"""Incadrarea 9:16 a fiecarui cadru (shot):
- "crop": decupaj pe fata (podcast, vlog, IRL);
- "fit": imaginea intreaga pe fundal blurat (doua persoane departate, fara fata);
- "stream": facecam-ul streamerului sus, jocul jos (fata mica si fixa intr-un colt)."""
import re
import subprocess
from pathlib import Path

import numpy as np

from ..comun import ASSETS, EroareClip

MODEL = ASSETS / "models" / "face_detection_yunet_2023mar.onnx"
LATIME_ANALIZA = 640


def taieturi_scena(sursa: Path, start: float, durata: float, prag: float = 0.12) -> list:
    """Momentele (relative la start) in care camera schimba cadrul."""
    p = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostdin", "-ss", f"{start:.3f}", "-t", f"{durata:.3f}",
         "-i", str(sursa), "-an", "-vf", f"scale=320:-2,select='gt(scene,{prag})',showinfo",
         "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode:
        raise EroareClip("Detectarea scenelor a eșuat:\n" + p.stderr[-1500:])
    return [float(x) for x in re.findall(r"pts_time:([\d.]+)", p.stderr)]


def _cadre(sursa: Path, start: float, durata: float, fps: float, w: int, h: int):
    """Genereaza (timp, imagine BGR) la rezolutie mica."""
    hh = int(round(h * LATIME_ANALIZA / w / 2) * 2)
    p = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{start:.3f}", "-t", f"{durata:.3f}",
         "-i", str(sursa), "-an", "-vf", f"fps={fps},scale={LATIME_ANALIZA}:{hh}",
         "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
    marime = LATIME_ANALIZA * hh * 3
    k = 0
    while True:
        buf = p.stdout.read(marime)
        if len(buf) < marime:
            break
        yield k / fps, np.frombuffer(buf, np.uint8).reshape(hh, LATIME_ANALIZA, 3)
        k += 1
    p.wait()


def fete(sursa: Path, start: float, durata: float, w: int, h: int, fps: float = 4.0) -> list:
    """[(timp, [(cx, latime_fata, scor, cy, inaltime_fata), ...])] in coordonatele sursei."""
    import cv2
    detector, rezultat, scala = None, [], w / LATIME_ANALIZA
    for t, img in _cadre(sursa, start, durata, fps, w, h):
        if detector is None:
            detector = cv2.FaceDetectorYN.create(str(MODEL), "", (img.shape[1], img.shape[0]),
                                                 score_threshold=0.6)
        _, gasite = detector.detect(img)
        lista = []
        for f in (gasite if gasite is not None else []):
            x, y, fw, fh, scor = f[0], f[1], f[2], f[3], f[-1]
            if fw * scala >= w * 0.025:            # ignora fetele foarte mici (fundal)
                lista.append(((x + fw / 2) * scala, fw * scala, float(scor),
                              (y + fh / 2) * scala, fh * scala))
        rezultat.append((t, lista))
    return rezultat


SUS = 0.40          # cat din inaltimea clipului ia facecam-ul in modul "stream"


def facecam(detectii: list, w: int, h: int, W: int = 1080, H: int = 1920):
    """Cauta facecam-ul unui streamer: o fata mica, aproape nemiscata, intr-un colt, prezenta
    in cel putin 40% din cadre. Intoarce [x, y, latime, inaltime] (zona de decupat pentru
    partea de sus) sau None."""
    toate = [f for _, lista in detectii for f in lista]
    if not detectii or not toate:
        return None
    grupuri = []
    for f in sorted(toate, key=lambda f: (f[0], f[3])):
        for g in grupuri:
            if abs(f[0] - g[0][0]) < w * 0.04 and abs(f[3] - g[0][3]) < h * 0.06:
                g.append(f)
                break
        else:
            grupuri.append([f])
    for g in sorted(grupuri, key=len, reverse=True):
        if len(g) < 0.4 * len(detectii):
            break
        cx, cy = float(np.median([f[0] for f in g])), float(np.median([f[3] for f in g]))
        fw = float(np.median([f[1] for f in g]))
        colt = (cx < 0.33 * w or cx > 0.67 * w) and (cy < 0.4 * h or cy > 0.6 * h)
        fix = float(np.std([f[0] for f in g])) < w * 0.02
        if fw < 0.12 * w and colt and fix:
            raport = W / (round(H * SUS / 2) * 2)          # latime/inaltime zona de sus
            cw = min(max(fw * 3.8, w * 0.12), w * 0.5)
            ch = cw / raport
            x = min(max(cx - cw / 2, 0), w - cw)
            y = min(max(cy - ch * 0.5, 0), h - ch)        # loc deasupra capului
            return [int(x) // 2 * 2, int(y) // 2 * 2, int(cw) // 2 * 2, int(ch) // 2 * 2]
    return None


def plan(sursa: Path, start: float, durata: float, w: int, h: int, mod: str = "auto") -> list:
    """Imparte fereastra in cadre: [(inceput, sfarsit, mod, parametru)], relative la start.
    mod: "auto" (fata sau fundal blurat), "stream" (permite facecam sus + joc jos),
    "intreg" (mereu imaginea intreaga)."""
    if mod == "intreg":
        return [(0.0, round(durata, 3), "fit", 0)]
    latime_crop = int(h * 9 / 16) // 2 * 2
    detectii = fete(sursa, start, durata, w, h)
    if mod == "stream" and w > h:
        cam = facecam(detectii, w, h)
        if cam:
            return [(0.0, round(durata, 3), "stream", cam)]
    limite = [0.0] + [t for t in taieturi_scena(sursa, start, durata) if 0.3 < t < durata - 0.3]
    limite.append(durata)
    rezultat = []
    for a, b in zip(limite, limite[1:]):
        if b - a < 0.05:
            continue
        aici = [[f for f in lista if f[1] >= w * 0.035]       # fara fetele din fundal
                for t, lista in detectii if a <= t < b]
        if not aici and detectii:      # cadru foarte scurt: cea mai apropiata proba
            aici = [[f for f in min(detectii, key=lambda d: abs(d[0] - (a + b) / 2))[1]
                     if f[1] >= w * 0.035]]
        toate = [f for lista in aici for f in lista]
        cadre_cu_fata = sum(1 for lista in aici if lista)
        mod, x = "fit", 0
        if toate and cadre_cu_fata >= max(1, len(aici) // 3):
            # grupeaza fetele dupa pozitie
            grupuri = []
            for cx, fw, sc, *_ in sorted(toate):
                if grupuri and cx - grupuri[-1][-1][0] < w * 0.12:
                    grupuri[-1].append((cx, fw, sc))
                else:
                    grupuri.append([(cx, fw, sc)])
            grupuri.sort(key=lambda g: -len(g) * float(np.median([f[1] for f in g])))
            principal = grupuri[0]
            cx = float(np.median([f[0] for f in principal]))
            doi = (len(grupuri) > 1 and len(grupuri[1]) >= 0.6 * len(principal)
                   and abs(float(np.median([f[0] for f in grupuri[1]])) - cx) > latime_crop * 0.8)
            if not doi and latime_crop < w:
                mod = "crop"
                x = int(min(max(cx - latime_crop / 2, 0), w - latime_crop)) // 2 * 2
        rezultat.append((round(a, 3), round(b, 3), mod, x))
    # uneste cadrele vecine identice
    unite = []
    for c in rezultat:
        if unite and unite[-1][2] == c[2] and abs(unite[-1][3] - c[3]) < w * 0.03:
            unite[-1] = (unite[-1][0], c[1], c[2], unite[-1][3])
        else:
            unite.append(c)
    return unite
