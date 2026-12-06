"""Incadrarea 9:16 a fiecarui cadru (shot), intr-o singura trecere rapida de decodare:
- "crop": decupaj pe fata (1 persoana: podcast solo, vlog, IRL);
- "split2": Split-Screen vertical 50/50 automat cand apar 2 persoane in cadru (sus persoana din
  stanga, jos persoana din dreapta);
- "split3": 3 panouri egale una sub alta cand apar 3 persoane (nimeni nu mai ramane pe dinafara);
- "larg": fara nicio persoana (implicit): o bucata mai lata decat 9:16, marita pe latimea ecranului
  (umple ~78% din inaltime, `[video] zoom_larg`), cu fundal estompat sus si jos; parametrul = centrul;
- "fit": imaginea intreaga pe fundal blurat (4+ persoane, sau fara fata cand
  `fara_persoane = "fit"`);
- "stream": facecam-ul streamerului sus, jocul jos (fata mica si fixa intr-un colt)."""
import re
import subprocess
from pathlib import Path

import numpy as np

from .. import hardware
from ..comun import ASSETS, EroareClip

MODEL = ASSETS / "models" / "face_detection_yunet_2023mar.onnx"
LATIME_ANALIZA = 640
# Fara nicio persoana in cadru (utilizatorul, 6 dec 2026: „fit” era 16:9 mic pe fundal nașpa, iar
# „crop” pe tot ecranul arata prea putin din imagine): "larg" = bucata mai lata, aproape tot ecranul;
# "crop" = tot ecranul 9:16; "fit" = imaginea 16:9 intreaga pe fundal blurat (vechiul mod).
FARA_PERSOANE = "larg"
SCOR_PERSOANA = 0.75   # sub atat o detectie nu conteaza ca persoana la incadrare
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


class DetectorTaieturi:
    """Taieturi de camera, dupa algoritmul AdaptiveDetector din PySceneDetect (BSD-3,
    github.com/Breakthrough/PySceneDetect), rescris aici: pachetul cere `opencv-python`, care pe
    Windows se bate cu `opencv-python-headless` folosit de noi.
    Scorul unui cadru = diferenta medie fata de cadrul anterior in H, S si V. O taietura e un VARF
    fata de vecini (scor / media celor 2+2 cadre din jur >= `prag`), nu doar un scor mare: la o
    panoramare, un zoom sau un blitz scorurile sunt mari si la vecini, deci nu se taie (vechea
    regula cu prag fix taia acolo si incadrarea sarea intre moduri)."""

    def __init__(self, prag: float = 3.0, minim: float = 15.0, latime: int = 2,
                 plan_minim: float = 0.35):
        self.prag, self.minim, self.latime, self.plan_minim = prag, minim, latime, plan_minim
        self._anterior, self._fereastra, self._ultima = None, [], None

    def adauga(self, t: float, img) -> list:
        """Primeste cadrele in ordine; intoarce taieturile confirmate (intarziate cu `latime`)."""
        import cv2
        hsv = cv2.cvtColor(img[::2, ::2], cv2.COLOR_BGR2HSV).astype(np.int16)
        if self._anterior is None:
            self._anterior = hsv
            return []
        scor = float(np.mean(np.abs(hsv - self._anterior)))   # media pe H, S, V (ponderi egale)
        self._anterior = hsv
        if self._ultima is None:
            self._ultima = t
        self._fereastra = (self._fereastra + [(t, scor)])[-(2 * self.latime + 1):]
        if len(self._fereastra) < 2 * self.latime + 1:
            return []
        tc, sc = self._fereastra[self.latime]
        vecini = [x for i, (_, x) in enumerate(self._fereastra) if i != self.latime]
        media = sum(vecini) / len(vecini)
        raport = min(sc / media, 255.0) if media > 1e-5 else (255.0 if sc >= self.minim else 0.0)
        if raport >= self.prag and sc >= self.minim and tc - self._ultima >= self.plan_minim:
            self._ultima = tc
            return [tc]
        return []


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
    1) taieturile de scena (`DetectorTaieturi`: varf de diferenta HSV fata de vecini);
    2) detectiile fetelor YuNet la 4 fps.
    Elimina dubla decodare 4K din versiunea veche."""
    import cv2
    detector, detectii, taieturi = None, [], []
    scala = w / LATIME_ANALIZA
    scene = DetectorTaieturi()

    for idx, (t, img) in enumerate(_cadre(sursa, start, durata, fps_scena, w, h)):
        taieturi += [round(x, 3) for x in scene.adauga(t, img) if 0.3 < x < durata - 0.3]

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


PANOU_MIN = 0.60     # inaltimea minima a unui panou split, ca parte din inaltimea cadrului


def cutie_split(grup: list, w: int, h: int, distanta_x: float = None,
                W: int = 1080, H: int = 1920, panouri: int = 2) -> list:
    """Calculeaza [x, y, cw, ch] pentru un panou (1080 x H/panouri) din Split-Screen:
    50/50 la 2 persoane (1080x960) sau 3 panouri egale la 3 persoane (1080x640)."""
    raport = W / (H / panouri)    # 2 panouri: 1.125; 3 panouri: 1.6875
    cx = float(np.median([f[0] for f in grup]))
    cy = float(np.median([f[3] for f in grup]))
    fh = float(np.median([f[4] for f in grup]))
    # panoul cuprinde macar 60% din inaltimea cadrului (inainte 48%): la o sursa 1080p fata se
    # marea de ~1,9 ori si iesea moale; acum ~1,5 ori (la 4K imaginea se micsoreaza)
    ch = min(max(fh * 3.6, h * PANOU_MIN * (2 / panouri) ** 0.5), float(h))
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


def persoane(aici: list, w: int, prezenta: float = 0.38, separare: float = 0.16) -> list:
    """Persoanele persistente dintr-un plan, ordonate stanga -> dreapta.
    aici = [[(cx, fw, scor, cy, fh), ...] pe fiecare cadru analizat]. O persoana trebuie sa
    apara in >= 38% din cadrele cu fete (altfel e un fals pozitiv: poster, reflexie) si sa fie
    la cel putin 16% din latime de vecina ei (altfel e aceeasi persoana)."""
    toate = [f for lista in aici for f in lista]
    if not toate:
        return []
    grupuri = []
    for f in sorted(toate, key=lambda item: item[0]):
        if grupuri and f[0] - grupuri[-1][-1][0] < w * 0.10:
            grupuri[-1].append(f)
        else:
            grupuri.append([f])
    n_fete = sum(1 for lista in aici if lista)
    tari = [g for g in grupuri if len(g) >= max(2, prezenta * n_fete)]
    if not tari:
        tari = [max(grupuri, key=len)]

    def cx(g):
        return float(np.median([x[0] for x in g]))

    def pondere(g):
        return len(g) * float(np.median([x[1] for x in g]))

    rezultat = []
    for g in sorted(tari, key=cx):
        if rezultat and cx(g) - cx(rezultat[-1]) < w * separare:
            if pondere(g) > pondere(rezultat[-1]):
                rezultat[-1] = g
        else:
            rezultat.append(g)
    return rezultat


def _fara_persoane(toate: list, w: int, latime_crop: int, fara_persoane: str) -> tuple:
    """Cadru fara persoane clare: "larg" (centrul imaginii, sau al fetelor vazute rar), "crop"
    pe tot ecranul sau "fit"."""
    alegere = fara_persoane or FARA_PERSOANE
    if alegere not in ("crop", "larg") or latime_crop >= w:
        return "fit", 0
    cx = float(np.median([f[0] for f in toate])) if toate else w / 2
    if alegere == "larg":
        return "larg", _par(cx)
    return "crop", int(min(max(cx - latime_crop / 2, 0), w - latime_crop)) // 2 * 2


def _decide(aici: list, w: int, h: int, mod: str, latime_crop: int,
            fara_persoane: str = None) -> tuple:
    """Alege incadrarea pentru un grup de cadre analizate: (tip, parametru)."""
    permite_split = mod in ("auto", "split2") and w > h
    doar_unul = mod in ("fata", "crop1")
    toate = [f for lista in aici for f in lista]
    cadre_cu_fata = sum(1 for lista in aici if lista)

    if toate and cadre_cu_fata >= max(1, len(aici) // 3):
        oameni = persoane(aici, w)
        # cati oameni se vad DEODATA intr-un cadru: o „fata” falsa care se misca (fata unei
        # masini: faruri + grila) apare in locuri diferite si parea 2-4 persoane -> split sau
        # imaginea 16:9 mica (utilizatorul, 6 dec 2026: masina pe autostrada iesea „fit”)
        deodata = sorted(len(lista) for lista in aici if lista)
        deodata = deodata[int(len(deodata) * 0.8)] if deodata else 0   # ignora 20% clipiri
        if len(oameni) >= 4 and deodata < 3:
            return _fara_persoane(toate, w, latime_crop, fara_persoane)
        if len(oameni) in (2, 3) and deodata < 2:
            oameni = [max(oameni, key=len)]
        if doar_unul or len(oameni) == 1:
            principal = max(oameni, key=lambda g: len(g) * float(np.median([x[1] for x in g])))
            cx = float(np.median([x[0] for x in principal]))
            if latime_crop < w:
                return "crop", int(min(max(cx - latime_crop / 2, 0), w - latime_crop)) // 2 * 2
        elif permite_split and len(oameni) in (2, 3):
            k = len(oameni)
            centre = [float(np.median([x[0] for x in g])) for g in oameni]
            dist = min(b - a for a, b in zip(centre, centre[1:]))
            return f"split{k}", [cutie_split(g, w, h, dist, panouri=k) for g in oameni]
        # 4+ persoane sau split nepermis: imaginea intreaga, sa incapa toti
        return "fit", 0
    if mod == "split2" and w > h:
        # Split-Screen cerut explicit pe un cadru larg fara fete clare
        jum_h = _par(h * 0.75)
        jum_w = min(_par(jum_h * (1080 / 960)), _par(w / 2))
        y0 = _par((h - jum_h) / 2)
        return "split2", [[_par(w * 0.25 - jum_w / 2), y0, jum_w, jum_h],
                          [_par(w * 0.75 - jum_w / 2), y0, jum_w, jum_h]]
    return _fara_persoane(toate, w, latime_crop, fara_persoane)


FEREASTRA = 3.0     # s: la planurile lungi se re-evalueaza cine e in cadru, din 3 in 3 secunde


def _tronsoane(aici_t: list, a: float, b: float, w: int, h: int, mod: str,
               latime_crop: int, fara_persoane: str = None) -> list:
    """Imparte un plan [a, b) in tronsoane cand numarul de persoane se schimba in timpul lui
    (cineva intra / iese din cadru fara taietura). Netezit: o schimbare de o singura fereastra
    se ignora (clipire a detectorului), ca imaginea sa nu sara. [(a, b, tip, parametru)]"""
    def cadre(x, y):
        return [lista for t, lista in aici_t if x <= t < y]

    if b - a < 2 * FEREASTRA:
        aici = cadre(a, b) or [min(aici_t, key=lambda d: abs(d[0] - (a + b) / 2))[1]] \
            if aici_t else []
        tip, param = _decide(aici, w, h, mod, latime_crop, fara_persoane)
        return [(a, b, tip, param)]
    n = max(int((b - a) // FEREASTRA), 1)
    lim = [a + i * (b - a) / n for i in range(n + 1)]
    etichete = []
    for x, y in zip(lim, lim[1:]):
        aici = cadre(x, y)
        etichete.append(_decide(aici, w, h, mod, latime_crop, fara_persoane)[0] if aici
                        else None)
    for i in range(1, n - 1):
        if etichete[i] != etichete[i - 1] and etichete[i - 1] == etichete[i + 1]:
            etichete[i] = etichete[i - 1]
    rezultat, i = [], 0
    while i < n:
        j = i
        while j + 1 < n and etichete[j + 1] == etichete[i]:
            j += 1
        aici = cadre(lim[i], lim[j + 1])
        tip, param = _decide(aici, w, h, mod, latime_crop, fara_persoane)
        rezultat.append((lim[i], lim[j + 1], tip, param))
        i = j + 1
    return rezultat


def _acelasi_parametru(mod: str, p1, p2, w: int) -> bool:
    if mod in ("crop", "larg"):
        return abs(p1 - p2) < w * 0.03
    if mod in ("split2", "split3"):
        return len(p1) == len(p2) and all(abs(c1[0] - c2[0]) < w * 0.03 for c1, c2 in zip(p1, p2))
    return p1 == p2


PLAN_SCURT = 1.5    # s: la montajul rapid, un plan mai scurt nu schimba singur modul de incadrare


def _netezeste_scurte(rezultat: list, detectii: list, w: int, h: int, mod: str,
                      latime_crop: int, fara_persoane: str = None) -> list:
    """La emisiunile cu taieturi rapide (1-2 s pe plan) fiecare plan isi alegea singur modul,
    din 4-6 detectii, si imaginea sarea crop -> split -> fit -> crop. Un plan scurt ia modul
    vecinilor (cand vecinii sunt de acord intre ei), daca fetele din el permit acel mod; pozitia
    se calculeaza tot din planul lui (camera s-a mutat la taietura)."""
    rez = list(rezultat)
    for i, (a, b, tip, param) in enumerate(rez):
        if b - a >= PLAN_SCURT:
            continue
        vecini = {rez[j][2] for j in (i - 1, i + 1) if 0 <= j < len(rez)}
        if len(vecini) != 1 or tip in vecini:
            continue
        dorit = vecini.pop()
        if dorit == "fit":
            rez[i] = (a, b, "fit", 0)
            continue
        aici = [lista for t, lista in detectii if a <= t < b]
        fortat = {"crop": "fata", "split2": "split2", "split3": "split2"}.get(dorit)
        if not aici or not fortat:
            continue
        tip_nou, param_nou = _decide(aici, w, h, fortat, latime_crop, fara_persoane)
        if tip_nou == dorit:
            rez[i] = (a, b, tip_nou, param_nou)
    return rez


def plan(sursa: Path, start: float, durata: float, w: int, h: int, mod: str = "auto",
         fara_persoane: str = None) -> list:
    """Imparte fereastra in cadre: [(inceput, sfarsit, mod, parametru)], relative la start.
    mod:
      - "auto": 1 persoana -> crop 9:16; 2 -> Split-Screen 50/50 ("split2"); 3 -> "split3";
        4+ -> "fit"; fara fete -> `fara_persoane` ("larg" implicit, "crop" = tot ecranul, "fit")
      - "split2": forteaza Split-Screen (50/50 la 2 persoane, 3 panouri la 3 persoane)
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

    # fetele prea mici (public, fundal) nu conteaza ca persoane, nici cele nesigure (scorul
    # detectorului: fetele reale trec de ~0.85; „fetele” de pe masini/afise stau mai jos)
    detectii = [(t, [f for f in lista if f[1] >= w * 0.035 and f[2] >= SCOR_PERSOANA])
                for t, lista in detectii]
    limite = [0.0] + taieturi + [durata]
    rezultat = []
    for a, b in zip(limite, limite[1:]):
        if b - a < 0.05:
            continue
        for ta, tb, tip_cadru, param in _tronsoane(detectii, a, b, w, h, mod, latime_crop,
                                                   fara_persoane):
            rezultat.append((round(ta, 3), round(tb, 3), tip_cadru, param))
    rezultat = _netezeste_scurte(rezultat, detectii, w, h, mod, latime_crop, fara_persoane)

    unite = []
    for c in rezultat:
        if unite and unite[-1][2] == c[2] and _acelasi_parametru(c[2], unite[-1][3], c[3], w):
            unite[-1] = (unite[-1][0], c[1], c[2], unite[-1][3])
        else:
            unite.append(c)
    return unite
