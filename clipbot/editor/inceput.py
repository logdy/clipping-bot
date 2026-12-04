"""Unde incepe clipul: masurat pe sunet, nu ghicit din timpii Whisper.

Inainte, startul era "inceputul primului cuvant dupa Whisper - 0,08 s". Whisper greseste
inceputul cuvintelor cu 0,1-0,4 s, asa ca clipul pornea:
- cu prima silaba taiata, cand Whisper pune cuvantul prea tarziu;
- cu coada cuvantului de dinainte, cand cuvintele sunt legate (cei 0,08 s intrau in el).

Acum FFmpeg scoate exact sunetul din jurul inceputului (atrim pe esantioane; -ss doar
apropie cititul) si se masoara volumul din 10 in 10 ms:
1. Daca inainte de primul cuvant e liniste reala (>= 40 ms, cu 20 dB sub vorbire), clipul
   porneste in liniste, cu 60 ms inainte de momentul in care incepe sa se auda cuvantul.
   Subtitrarea primului cuvant apare atunci, nu cand zice Whisper.
2. Daca nu e liniste (vorbire legata), se taie la granita data de Whisper, in punctul cel
   mai slab din ultimii 50 ms dinaintea ei, deci fara cei 80 ms din cuvantul anterior."""
import subprocess
from pathlib import Path

SR, PAS, CADRU = 16000, 160, 0.01          # plic de volum din 10 in 10 ms


def _plic(sursa: Path, a: float, b: float):
    """Volumul (dB) din 10 in 10 ms al intervalului [a, b] din sursa, exact."""
    import numpy as np
    cauta = max(a - 2.0, 0.0)
    p = subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{cauta:.3f}", "-i", str(sursa), "-vn",
         "-af", f"atrim=start={a - cauta:.4f}:end={b - cauta:.4f}",
         "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True)
    x = np.frombuffer(p.stdout if not p.returncode else b"", np.float32)
    n = len(x) // PAS
    if n < 10:
        return None
    db = 20 * np.log10(np.sqrt(np.mean(x[:n * PAS].reshape(n, PAS) ** 2, axis=1)) + 1e-9)
    return np.convolve(db, np.ones(3) / 3, mode="same")    # netezit pe 30 ms


def inceput_curat(sursa: Path, cuvinte: list, i: int, fps: float):
    """(start, afisare): secunda din sursa, aliniata la cadru, la care incepe clipul si
    momentul la care apare subtitrarea primului cuvant (None = ramane cel de la Whisper).
    Daca sunetul nu se poate citi, intoarce startul vechi."""
    import numpy as np
    s1 = cuvinte[i]["s"]
    vechi = round(max(s1 - 0.08, 0.0) * fps) / fps, None
    lo = max(s1 - 0.45, 0.0)
    if i > 0:
        lo = max(lo, cuvinte[i - 1]["e"] - 0.04)          # nu intram in cuvantul anterior
    db = _plic(sursa, lo, s1 + 0.6)
    if db is None:
        return vechi
    vorbire = float(np.percentile(db, 95))
    if vorbire < -50:                                      # nimic de auzit
        return vechi
    liniste = db < vorbire - 20

    # 1. ultima liniste reala (>= 40 ms) care se termina pana la primul cuvant
    q = min(int(round((s1 + 0.04 - lo) / CADRU)), len(db) - 1)
    while q >= 0:
        if liniste[q]:
            r = q
            while r > 0 and liniste[r - 1]:
                r -= 1
            if q - r + 1 >= 4:
                atac = next((j for j in range(q + 1, len(db)) if not liniste[j]), q + 1)
                t = lo + max(atac - 6, r) * CADRU          # 60 ms inainte de atac
                t = max(round(min(t, s1 - 0.02) * fps) / fps, 0.0)
                afisare = lo + atac * CADRU
                return t, (afisare if t < afisare < s1 else None)
            q = r
        q -= 1

    # 2. vorbire legata: cel mai slab punct din [s1 - 0,05; s1 - 0,01]
    a = max(int(round((s1 - 0.05 - lo) / CADRU)), 0)
    b = max(min(int(round((s1 - 0.01 - lo) / CADRU)), len(db) - 1), a)
    t = lo + (a + int(np.argmin(db[a:b + 1]))) * CADRU
    return max(round(t * fps) / fps, 0.0), None


def coada_curata(sursa: Path, cuvinte: list, j: int, fps: float, maxim: float = 1.1) -> float:
    """Cat dureaza coada clipului dupa ultimul cuvant (secunde), masurata pe sunet.
    Clipul nu se opreste brusc: pastram respiratia / reactia / ecoul de dupa ultima vorba si
    ne oprim in prima liniste reala (>= 90 ms) sau cand urmeaza un cuvant nou. Daca nu se
    poate citi sunetul, intoarce 0,45 s."""
    import numpy as np
    e = cuvinte[j]["e"]
    limita = e + maxim
    if j + 1 < len(cuvinte):
        limita = min(limita, cuvinte[j + 1]["s"] - 0.05)
    if limita - e < 0.15:
        return max(limita - e, 0.1)
    db = _plic(sursa, e - 0.1, limita)
    if db is None:
        return min(0.45, limita - e)
    vorbire = float(np.percentile(db, 90))
    if vorbire < -50:
        return min(0.45, limita - e)
    liniste = db < vorbire - 18
    pas = int(round(0.1 / CADRU))
    start = pas                                   # primele 100 ms sunt cuvantul insusi
    k = start
    while k < len(db):
        if liniste[k]:
            r = k
            while r < len(db) and liniste[r]:
                r += 1
            if r - k >= 9 or r >= len(db):
                return float(min(max((k - pas) * CADRU + 0.22, 0.25), limita - e))
            k = r
        k += 1
    return float(min(0.6, limita - e))
