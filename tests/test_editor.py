import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from clipbot.comun import config, info_video
from clipbot.copywriter import sablon
from clipbot.editor import montaj, selectie, subtitrari, transcriere

CFG = {"pauza_max": 0.45, "pastreaza_pauza": 0.12, "durata_min": 20, "durata_max": 60,
       "durata_tinta": 40}


def text_in_cuvinte(text, start=100.0, pauza_fraza=0.8):
    cuv, t = [], start
    for w in text.split():
        cuv.append({"s": round(t, 2), "e": round(t + 0.3, 2), "t": w, "p": 0.9})
        t += 0.38 + (pauza_fraza if w.endswith(".") else 0)
    return cuv


BUN = ("Dacă vrei să faci bani din imobiliare trebuie să înțelegi riscul. "
       "Nimeni nu îți spune adevărul despre credit și despre chirie. "
       "Eu am pornit afacerea cu foarte puțini bani și am învățat din fiecare greșeală. ")


class TestEditor(unittest.TestCase):
    def test_unifica_cratima(self):
        w = transcriere.unifica([{"s": 0, "e": 0.2, "t": "într"}, {"s": 0.2, "e": 0.4, "t": "-un"},
                                 {"s": 0.5, "e": 0.7, "t": "mediu"}])
        self.assertEqual([x["t"] for x in w], ["într-un", "mediu"])

    def test_alege_respecta_durata(self):
        cuv = text_in_cuvinte(BUN * 15)
        alese = selectie.alege(cuv, CFG, 3, sari_inceput=0, sari_final=0)
        self.assertEqual(len(alese), 3)
        for c in alese:
            self.assertTrue(CFG["durata_min"] <= c["durata"] <= CFG["durata_max"])
            self.assertTrue(cuv[c["i"] - 1]["t"].endswith(".") if c["i"] else True)
            self.assertTrue(cuv[c["j"]]["t"].endswith("."))

    def test_exclude_subiecte_interzise(self):
        cuv = text_in_cuvinte((BUN + "Partidul și alegerile nu contează. ") * 15)
        self.assertEqual(selectie.alege(cuv, CFG, 3, sari_inceput=0, sari_final=0), [])

    def test_intervale_taie_pauzele(self):
        cuv = [{"s": 0.0, "e": 1.0, "t": "unu"}, {"s": 3.0, "e": 4.0, "t": "doi."}]
        iv = selectie.intervale(cuv, 0, 1, CFG, 30)
        self.assertEqual(len(iv), 2)
        self.assertLess(sum(b - a for a, b in iv), 2.6)
        for a, b in iv:
            self.assertAlmostEqual(a * 30, round(a * 30), places=6)
        rem = selectie.remapeaza(cuv, 0, 1, iv)
        self.assertEqual(len(rem), 2)
        self.assertLess(rem[1]["s"], 2.0)

    def test_bucati_cu_cadre(self):
        b = montaj.bucati_cu_cadre([(10, 14), (15, 20)], [(0, 3, "crop", 100), (3, 10, "fit", 0)], 10)
        self.assertEqual(b, [(10, 13, "crop", 100), (13, 14, "fit", 0), (15, 20, "fit", 0)])

    def test_subtitrari(self):
        cfg = config()
        cuv = [{"s": 0, "e": 0.4, "t": "Dacă"}, {"s": 0.4, "e": 0.8, "t": "vrei"},
               {"s": 0.8, "e": 1.2, "t": "bani,"}, {"s": 1.3, "e": 1.7, "t": "investește."}]
        with tempfile.TemporaryDirectory() as t:
            cale = Path(t) / "s.ass"
            subtitrari.scrie(cale, cuv, 2.0, cfg)
            text = cale.read_text(encoding="utf-8")
        self.assertIn("DACĂ", text)
        self.assertIn("INVESTEȘTE", text)
        self.assertEqual(text.count("Dialogue:"), 4)
        self.assertIn("\\c&H00D7FF&", text)

    def test_descriere(self):
        cuv = text_in_cuvinte(BUN)
        d = sablon.descriere(cuv, {"hashtaguri": ["#IulianDemeter"]},
                             "The News Man Podcast: „Ori îți construiești visul”")
        self.assertTrue(d["descriere"].startswith("„Dacă vrei să faci bani din imobiliare"))
        self.assertIn("#IulianDemeter", d["hashtaguri"])
        self.assertIn("#imobiliare", d["hashtaguri"])
        # 1 rand de curiozitate (fara AI: citatul) + 1 intrebare, apoi hashtagurile
        self.assertTrue(d["descriere"].split("\n\n")[0].split("\n")[1].endswith("?"))
        self.assertEqual(d["probleme"], [])
        self.assertTrue(sablon.verifica("vezi www.site.ro", {"hashtaguri": ["#IulianDemeter"]}))


class TestScanare(unittest.TestCase):
    def test_json3(self):
        from clipbot.fetcher.scan import cuvinte_json3
        d = {"events": [{"tStartMs": 1000, "dDurationMs": 3000, "segs": [
            {"utf8": "dacă"}, {"utf8": " vrei", "tOffsetMs": 400}]},
            {"tStartMs": 4000, "aAppend": 1, "segs": [{"utf8": "\n"}]}]}
        w = cuvinte_json3(d)
        self.assertEqual([x["t"] for x in w], ["dacă", "vrei"])
        self.assertEqual((w[0]["s"], w[1]["s"]), (1.0, 1.4))

    def test_sectiuni_urmeaza_most_replayed(self):
        cuv = [{"s": t * 0.4, "e": t * 0.4 + 0.3, "t": "bani"} for t in range(7500)]
        heat = [{"start_time": i * 30, "end_time": (i + 1) * 30,
                 "value": 1.0 if i == 50 else 0.1} for i in range(100)]
        r = selectie.alege_sectiuni({"cuvinte": cuv, "heatmap": heat, "durata": 3000}, 2)
        self.assertEqual(len(r), 2)
        self.assertTrue(any(s["start"] <= 1500 and s["end"] >= 1530 for s in r))
        for s in r:
            self.assertLessEqual(s["end"] - s["start"], 100)   # 50 s de scor + 2 x 24 s context

    def test_sectiuni_fara_politica(self):
        cuv = [{"s": t * 0.4, "e": t * 0.4 + 0.3, "t": "partidul"} for t in range(7500)]
        self.assertEqual(selectie.alege_sectiuni({"cuvinte": cuv, "heatmap": [],
                                                  "durata": 3000}, 2), [])


@unittest.skipUnless(shutil.which("ffmpeg"), "fără FFmpeg")
class TestRandare(unittest.TestCase):
    def test_randare_scurta(self):
        cfg = config()
        with tempfile.TemporaryDirectory() as t:
            src = Path(t) / "src.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:r=30:d=5",
                            "-f", "lavfi", "-i", "sine=d=5", "-shortest", "-c:v", "libx264",
                            "-c:a", "aac", str(src)], check=True)
            info = info_video(src)
            bucati = [(0.5, 2.5, "crop", 100), (2.5, 4.5, "fit", 0)]
            cuv = [{"s": 0.1, "e": 0.5, "t": "test"}, {"s": 2.1, "e": 2.6, "t": "ședință."}]
            out = Path(t) / "out.mp4"
            d = montaj.randeaza(src, bucati, cuv, out, cfg, info)
            o = info_video(out)
            pkts = json.loads(subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "a:0",
                 "-show_entries", "packet=pts,duration", "-of", "json", str(out)],
                capture_output=True, text=True, check=True).stdout)["packets"]
        self.assertAlmostEqual(d, 4.0, places=2)
        self.assertEqual((o["w"], o["h"]), (1080, 1920))
        self.assertAlmostEqual(o["durata"], 4.0, delta=0.1)
        # Regresie loudnorm: fara pachete audio corupte (dur=1) sau gauri PTS in primele 3 s
        self.assertGreater(len(pkts), 150)
        for i, p in enumerate(pkts[:-1]):
            self.assertEqual(int(p["duration"]), 1024, f"pachet audio {i} corupt: {p}")
            if i > 0:
                self.assertEqual(int(p["pts"]) - int(pkts[i - 1]["pts"]), 1024)


if __name__ == "__main__":
    unittest.main()


class TestAliniere(unittest.TestCase):
    def test_ia_punctuatia_si_pastreaza_cratima(self):
        from clipbot.editor import aliniere
        w = [{"s": i * 0.5, "e": i * 0.5 + 0.4, "t": t, "p": p} for i, (t, p) in enumerate(
            [("Care", 0.95), ("e", 0.95), ("lecția", 0.95), ("Pregătește-te", 0.95),
             ("rios", 0.3), ("viral", 0.95), ("Toți", 0.9), ("vor", 0.9), ("bine", 0.9)] * 2)]
        yt = [{"s": 100 + i * 0.5, "e": 100 + i * 0.5 + 0.4, "t": t} for i, t in enumerate(
            ["care", "e", "lecția?", "Pregătește", "te", "răspuns", "viral.", "toți", "vor",
             "bine."] * 2)]
        c, delta = aliniere.aliniaza(w, yt, 100)
        texte = [x["t"] for x in c]
        self.assertIsNotNone(delta)
        self.assertIn("lecția?", texte)
        self.assertIn("Pregătește-te", texte)
        self.assertIn("răspuns", texte)
        self.assertIn("toți", texte)
        self.assertIn("bine.", texte)

    def test_fara_potrivire_intoarce_whisper(self):
        from clipbot.editor import aliniere
        w = [{"s": 0, "e": 0.4, "t": "ceva"}]
        self.assertEqual(aliniere.aliniaza(w, [{"s": 50, "e": 51, "t": "altceva"}], 0), (w, None))


class TestClitice(unittest.TestCase):
    def test_repara(self):
        from clipbot.editor.aliniere import repara_clitice
        w = [{"s": i, "e": i + 0.5, "t": t} for i, t in enumerate(
            ["Nu", "i", "destul.", "s", "ar", "putea", "l", "am", "atins."])]
        self.assertEqual([x["t"] for x in repara_clitice(w)],
                         ["Nu-i", "destul.", "s-ar", "putea", "l-am", "atins."])
