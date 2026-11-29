"""Decupare 9:16 pe fata din fiecare cadru (shot). Cadrele cu doua persoane departate
sau fara fata se pun intregi, pe fundal blurat."""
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
    """[(timp, [(cx, latime_fata, scor), ...])] in coordonatele sursei."""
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
            if fw * scala >= w * 0.035:            # ignora fetele foarte mici (fundal)
                lista.append(((x + fw / 2) * scala, fw * scala, float(scor)))
        rezultat.append((t, lista))
    return rezultat


def plan(sursa: Path, start: float, durata: float, w: int, h: int) -> list:
    """Imparte fereastra in cadre: [(inceput, sfarsit, mod, x_decupare)], relative la start."""
    latime_crop = int(h * 9 / 16) // 2 * 2
    limite = [0.0] + [t for t in taieturi_scena(sursa, start, durata) if 0.3 < t < durata - 0.3]
    limite.append(durata)
    detectii = fete(sursa, start, durata, w, h)
    rezultat = []
    for a, b in zip(limite, limite[1:]):
        if b - a < 0.05:
            continue
        aici = [lista for t, lista in detectii if a <= t < b]
        if not aici and detectii:      # cadru foarte scurt: cea mai apropiata proba
            aici = [min(detectii, key=lambda d: abs(d[0] - (a + b) / 2))[1]]
        toate = [f for lista in aici for f in lista]
        cadre_cu_fata = sum(1 for lista in aici if lista)
        mod, x = "fit", 0
        if toate and cadre_cu_fata >= max(1, len(aici) // 3):
            # grupeaza fetele dupa pozitie
            grupuri = []
            for cx, fw, sc in sorted(toate):
                if grupuri and cx - grupuri[-1][-1][0] < w * 0.12:
                    grupuri[-1].append((cx, fw, sc))
                else:
                    grupuri.append([(cx, fw, sc)])
            grupuri.sort(key=lambda g: -len(g) * float(np.median([f[1] for f in g])))
            principal = grupuri[0]
            cx = float(np.median([f[0] for f in principal]))
            doi = (len(grupuri) > 1 and len(grupuri[1]) >= 0.6 * len(principal)
                   and abs(float(np.median([f[0] for f in grupuri[1]])) - cx) > latime_crop * 0.8)
            if not doi:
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
