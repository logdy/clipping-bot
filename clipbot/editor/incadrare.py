"""Incadrarea 9:16 a fiecarui cadru (shot), intr-o singura trecere rapida de decodare:
- "crop": decupaj pe fata (1 persoana: podcast solo, vlog, IRL);
- "split2": Split-Screen vertical 50/50 automat cand apar 2 persoane in cadru (sus persoana din
  stanga, jos persoana din dreapta);
- "fit": imaginea intreaga pe fundal blurat (fara fata sau 3+ persoane departate);
- "stream": facecam-ul streamerului sus, jocul jos (fata mica si fixa intr-un colt)."""
import re
import subprocess
from pathlib import Path

import numpy as np

from .. import hardware
from ..comun import ASSETS, EroareClip

MODEL = ASSETS / "models" / "face_detection_yunet_2023mar.onnx"
LATIME_ANALIZA = 640
SUS = 0.40          # cat din inaltimea clipului ia facecam-ul in modul "stream"


def _par(x: float) -> int:
    return int(round(x)) // 2 * 2


def taieturi_scena(sursa: Path, start: float, durata: float, prag: float = 0.12) -> list:
    """Momentele (relative la start) in care camera schimba cadrul (pastrata pt. compatibilitate)."""
    p = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostdin", "-ss", f"{start:.3f}", "-t", f"{durata:.3f}",
         "-i", str(sursa), "-an", "-vf", f"scale=320:-2,select='gt(scene,{prag})',showinfo",
         "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode:
        raise EroareClip("Detectarea scenelor a eșuat:\n" + p.stderr[-1500:])
    return [float(x) for x in re.findall(r"pts_time:([\d.]+)", p.stderr)]


def _cadre(sursa: Path, start: float, durata: float, fps: float, w: int, h: int):
    """Genereaza (timp, imagine BGR) la rezolutie mica intr-un singur stream rapid."""
    hh = int(round(h * LATIME_ANALIZA / w / 2) * 2)
    hw = ["-hwaccel", "cuda"] if hardware.suporta_hwaccel_cuda() else []
    p = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-nostdin", *hw, "-ss", f"{start:.3f}", "-t", f"{durata:.3f}",
         "-i", str(sursa), "-an", "-vf", f"fps={fps},scale={LATIME_ANALIZA}:{hh}",
         "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
    marime = LATIME_ANALIZA * hh * 3
    k = 0
    try:
        while True:
            buf = p.stdout.read(marime)
            if len(buf) < marime:
                break
            yield k / fps, np.frombuffer(buf, np.uint8).reshape(hh, LATIME_ANALIZA, 3)
            k += 1
    finally:
        if p.stdout:
            p.stdout.close()
        p.wait()


def _analizeaza_unic(sursa: Path, start: float, durata: float, w: int, h: int,
                     fps_scena: float = 8.0) -> tuple:
    """O SINGURA decodare a segmentului video extrage simultan:
    1) taieturile de scena (diferenta brusca de cadru + histograma);
    2) detectiile fetelor YuNet la 4 fps.
    Elimina dubla decodare 4K din versiunea veche."""
    import cv2
    detector, detectii, taieturi = None, [], []
    scala = w / LATIME_ANALIZA
    prev_mic = None
    ultimul_cut = -1.0

    for idx, (t, img) in enumerate(_cadre(sursa, start, durata, fps_scena, w, h)):
        mic = img[::4, ::4, 1].astype(np.int16)
        if prev_mic is not None:
            dif = float(np.mean(np.abs(mic - prev_mic)))
            if dif > 27.0 and (t - ultimul_cut) >= 0.35 and 0.3 < t < durata - 0.3:
                taieturi.append(round(t, 3))
                ultimul_cut = t
        prev_mic = mic

        if idx % 2 == 0:    # 4 fps pentru YuNet
            if detector is None:
                detector = cv2.FaceDetectorYN.create(
                    str(MODEL), "", (img.shape[1], img.shape[0]), score_threshold=0.6
                )
            _, gasite = detector.detect(img)
            lista = []
            for f in (gasite if gasite is not None else []):
                x, y, fw, fh, scor = f[0], f[1], f[2], f[3], f[-1]
                if fw * scala >= w * 0.025:
                    lista.append(((x + fw / 2) * scala, fw * scala, float(scor),
                                  (y + fh / 2) * scala, fh * scala))
            detectii.append((t, lista))

    return taieturi, detectii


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
            if fw * scala >= w * 0.025:
                lista.append(((x + fw / 2) * scala, fw * scala, float(scor),
                              (y + fh / 2) * scala, fh * scala))
        rezultat.append((t, lista))
    return rezultat


def facecam(detectii: list, w: int, h: int, W: int = 1080, H: int = 1920):
    """Cauta facecam-ul unui streamer: o fata mica, aproape nemiscata, intr-un colt, prezenta
    in cel putin 40% din cadre. Intoarce [x, y, latime, inaltime] sau None."""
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
            raport = W / (round(H * SUS / 2) * 2)
            cw = min(max(fw * 3.8, w * 0.12), w * 0.5)
            ch = cw / raport
            x = min(max(cx - cw / 2, 0), w - cw)
            y = min(max(cy - ch * 0.5, 0), h - ch)
            return [_par(x), _par(y), _par(cw), _par(ch)]
    return None


def cutie_split(grup: list, w: int, h: int, distanta_x: float = None,
                W: int = 1080, H: int = 1920) -> list:
    """Calculeaza [x, y, cw, ch] pentru o jumatate (1080x960) din Split-Screen 50/50."""
    raport = W / (H / 2)    # 1080 / 960 = 1.125
    cx = float(np.median([f[0] for f in grup]))
    cy = float(np.median([f[3] for f in grup]))
    fh = float(np.median([f[4] for f in grup]))
    ch = min(max(fh * 3.6, h * 0.48), float(h))
    cw = ch * raport
    if distanta_x is not None:
        cw_max = min(float(w), max(distanta_x * 1.25, w * 0.36))
        if cw > cw_max:
            cw = cw_max
            ch = cw / raport
    if cw > w:
        cw = float(w)
        ch = cw / raport
    x = min(max(cx - cw / 2, 0.0), w - cw)
    y = min(max(cy - ch * 0.38, 0.0), h - ch)
    return [_par(x), _par(max(y, 0)), max(_par(cw), 2), max(_par(ch), 2)]


def _acelasi_parametru(mod: str, p1, p2, w: int) -> bool:
    if mod == "crop":
        return abs(p1 - p2) < w * 0.03
    if mod == "split2":
        return abs(p1[0][0] - p2[0][0]) < w * 0.03 and abs(p1[1][0] - p2[1][0]) < w * 0.03
    return p1 == p2


def plan(sursa: Path, start: float, durata: float, w: int, h: int, mod: str = "auto") -> list:
    """Imparte fereastra in cadre: [(inceput, sfarsit, mod, parametru)], relative la start.
    mod:
      - "auto": 1 persoana -> crop 9:16; 2 persoane -> Split-Screen 50/50 ("split2"); altfel "fit"
      - "split2": forteaza Split-Screen 50/50 cand exista 2 persoane (sau stanga/dreapta)
      - "fata" / "crop1": urmareste doar persoana principala (fara split-screen)
      - "stream": facecam sus + joc jos
      - "intreg": mereu imaginea intreaga pe fundal blurat."""
    if mod == "intreg":
        return [(0.0, round(durata, 3), "fit", 0)]
    latime_crop = int(h * 9 / 16) // 2 * 2
    taieturi, detectii = _analizeaza_unic(sursa, start, durata, w, h)

    if mod == "stream" and w > h:
        cam = facecam(detectii, w, h)
        if cam:
            return [(0.0, round(durata, 3), "stream", cam)]

    permite_split2 = mod in ("auto", "split2") and w > h
    doar_unul = mod in ("fata", "crop1")

    limite = [0.0] + taieturi + [durata]
    rezultat = []
    for a, b in zip(limite, limite[1:]):
        if b - a < 0.05:
            continue
        aici = [[f for f in lista if f[1] >= w * 0.035]
                for t, lista in detectii if a <= t < b]
        if not aici and detectii:
            aici = [[f for f in min(detectii, key=lambda d: abs(d[0] - (a + b) / 2))[1]
                     if f[1] >= w * 0.035]]
        toate = [f for lista in aici for f in lista]
        cadre_cu_fata = sum(1 for lista in aici if lista)
        tip_cadru, param = "fit", 0

        if toate and cadre_cu_fata >= max(1, len(aici) // 3):
            # Grupeaza fetele dupa pozitia orizontala (cx, fw, sc, cy, fh)
            grupuri = []
            for f in sorted(toate, key=lambda item: item[0]):
                if grupuri and f[0] - grupuri[-1][-1][0] < w * 0.12:
                    grupuri[-1].append(f)
                else:
                    grupuri.append([f])
            grupuri.sort(key=lambda g: -len(g) * float(np.median([x[1] for x in g])))
            principal = grupuri[0]
            cx = float(np.median([x[0] for x in principal]))

            are_doi = (
                len(grupuri) >= 2
                and len(grupuri[1]) >= 0.45 * len(principal)
                and abs(float(np.median([x[0] for x in grupuri[1]])) - cx) > w * 0.18
            )

            if are_doi and permite_split2 and len(grupuri) == 2:
                # 2 persoane in cadru -> Split-Screen vertical 50/50 (stanga sus, dreapta jos)
                stanga, dreapta = sorted(grupuri[:2],
                                         key=lambda g: float(np.median([x[0] for x in g])))
                dist = abs(float(np.median([x[0] for x in dreapta]))
                           - float(np.median([x[0] for x in stanga])))
                tip_cadru = "split2"
                param = [cutie_split(stanga, w, h, dist), cutie_split(dreapta, w, h, dist)]
            elif (not are_doi or doar_unul) and latime_crop < w:
                tip_cadru = "crop"
                param = int(min(max(cx - latime_crop / 2, 0), w - latime_crop)) // 2 * 2
        elif mod == "split2" and w > h:
            # Daca utilizatorul a cerut explicit Split-Screen pe un cadru larg fara fete clare
            jum_h = _par(h * 0.75)
            jum_w = min(_par(jum_h * (1080 / 960)), _par(w / 2))
            y0 = _par((h - jum_h) / 2)
            tip_cadru = "split2"
            param = [[_par(w * 0.25 - jum_w / 2), y0, jum_w, jum_h],
                     [_par(w * 0.75 - jum_w / 2), y0, jum_w, jum_h]]

        rezultat.append((round(a, 3), round(b, 3), tip_cadru, param))

    unite = []
    for c in rezultat:
        if unite and unite[-1][2] == c[2] and _acelasi_parametru(c[2], unite[-1][3], c[3], w):
            unite[-1] = (unite[-1][0], c[1], c[2], unite[-1][3])
        else:
            unite.append(c)
    return unite
