"""Teste pentru: final/inceput pe idee completa, profunzime, Split-Screen cu 3 persoane,
coada naturala a clipului si ruta 'inca clipuri din aceeasi sursa'."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from clipbot.editor import inceput, incadrare, montaj, selectie
from clipbot.editor.lexicon import pentru

CFG = {"pauza_max": 0.45, "pastreaza_pauza": 0.12, "durata_min": 8, "durata_max": 40,
       "durata_tinta": 20, "limba": "en", "tema": "general", "exclude": []}


def _cuvinte(fraze, t0=0.0, pas=0.32, pauza=0.9):
    """fraze = [text, ...] -> lista de cuvinte cu timpi; pauza intre fraze."""
    t, rez = t0, []
    for fr in fraze:
        for w in fr.split():
            rez.append({"s": round(t, 3), "e": round(t + pas - 0.04, 3), "t": w})
            t += pas
        t += pauza
    return rez


class TestFinalPeIdeeCompleta(unittest.TestCase):
    def test_nu_se_opreste_in_mijlocul_unui_gand(self):
        fraze = [
            "Nobody told me the truth about this business.",
            "I started with nothing and lost everything twice.",
            "Then I realized the real problem was my own mindset",
            "and that changed my whole life.",
            "That is the lesson I wish somebody gave me earlier.",
            "Anyway let us talk about something completely different now.",
        ]
        cuv = _cuvinte(fraze[:3], pauza=0.9)
        # gandul "...my own mindset / and that changed my whole life." e rupt de o pauza lunga
        cuv += _cuvinte(fraze[3:], t0=cuv[-1]["e"] + 1.7, pauza=0.9)
        fr = selectie.fraze(cuv)
        self.assertEqual(len(fr), 6)
        lex = pentru("en")
        # fereastra care se opreste dupa fraza fara punct (idx 2) vs una care inchide gandul (idx 3)
        p_taiat, _ = selectie.calitate_margini(cuv, fr, 0, 2, lex)
        p_complet, _ = selectie.calitate_margini(cuv, fr, 0, 3, lex)
        self.assertLess(p_taiat, p_complet)

    def test_alege_prefera_fereastra_inchisa(self):
        fraze = ["Nobody told me the truth about this business.",
                 "I started with nothing and lost everything twice.",
                 "Then I realized the real problem was my own mindset",
                 "and that changed my whole life."]
        cuv = _cuvinte(fraze[:3], pauza=0.5)
        cuv += _cuvinte(fraze[3:], t0=cuv[-1]["e"] + 1.7, pauza=0.5)
        # liniste lunga + subiect nou dupa ideea incheiata
        cuv += _cuvinte(["Totally different subject starts right here today."], t0=cuv[-1]["e"] + 3.0)
        alese = selectie.alege(cuv, CFG, 1, sari_inceput=0, sari_final=0)
        self.assertTrue(alese)
        self.assertTrue(alese[0]["text"].rstrip().endswith("life."), alese[0]["text"])

    def test_profunzime_subiect_dezvoltat(self):
        lex = pentru("en")
        adanc = "the market crashed and the market recovered because market buyers trusted the market again".split()
        sarit = "banana rocket window guitar planet mirror ladder whisper candle forest river".split()
        self.assertGreater(selectie.profunzime(adanc * 2, lex), selectie.profunzime(sarit, lex))


class TestSplit3Persoane(unittest.TestCase):
    W, H = 1920, 1080

    def _fete(self, centre, n=12):
        return [[(cx, 150, 0.9, 400, 180) for cx in centre] for _ in range(n)]

    def test_trei_persoane_dau_split3(self):
        tip, param = incadrare._decide(self._fete([300, 960, 1600]), self.W, self.H, "auto", 606)
        self.assertEqual(tip, "split3")
        self.assertEqual(len(param), 3)
        for x, y, cw, ch in param:
            self.assertTrue(0 <= x and x + cw <= self.W and 0 <= y and y + ch <= self.H)
        self.assertTrue(param[0][0] < param[1][0] < param[2][0])   # stanga -> dreapta

    def test_a_treia_persoana_cu_detectie_intermitenta_nu_dispare(self):
        cadre = self._fete([300, 960, 1600])
        for i in range(0, 12, 2):                      # a treia apare doar in jumatate din cadre
            cadre[i] = cadre[i][:2]
        tip, _ = incadrare._decide(cadre, self.W, self.H, "auto", 606)
        self.assertEqual(tip, "split3")

    def test_doua_una_si_patru(self):
        self.assertEqual(incadrare._decide(self._fete([500, 1400]), self.W, self.H, "auto", 606)[0], "split2")
        self.assertEqual(incadrare._decide(self._fete([960]), self.W, self.H, "auto", 606)[0], "crop")
        self.assertEqual(incadrare._decide(self._fete([200, 700, 1200, 1700]), self.W, self.H, "auto", 606)[0], "fit")

    def test_fara_persoane_imagine_lata(self):
        # niciun om in cadru: "larg" pe centru (aproape tot ecranul), nu 16:9 mic pe blur
        self.assertEqual(incadrare._decide([[] for _ in range(12)], self.W, self.H, "auto", 606),
                         ("larg", 960))
        self.assertEqual(incadrare._decide([], self.W, self.H, "auto", 606)[0], "larg")
        # o fata vazuta rar (sub 1/3 din cadre) muta centrul spre ea
        rar = [[] for _ in range(12)]
        rar[0] = [(1500, 150, 0.9, 400, 180)]
        self.assertEqual(incadrare._decide(rar, self.W, self.H, "auto", 606), ("larg", 1500))
        # celelalte variante raman la cerere ([video] fara_persoane)
        tip, x = incadrare._decide(rar, self.W, self.H, "auto", 606, "crop")
        self.assertTrue(tip == "crop" and x <= 1500 <= x + 606)
        self.assertEqual(incadrare._decide([[]] * 12, self.W, self.H, "auto", 606, "fit")[0], "fit")
        tr = incadrare._tronsoane([(t / 8, []) for t in range(80)], 0.0, 10.0, self.W, self.H,
                                  "auto", 606)
        self.assertTrue(tr and all(t[2] == "larg" for t in tr))

    def test_fata_falsa_care_se_misca_nu_e_grup(self):
        # „fata” unei masini (faruri + grila) care traverseaza cadrul: cate UNA pe cadru, in
        # locuri diferite. Inainte: 4+ „persoane” -> imaginea 16:9 mica; acum imagine lata.
        # doua „fete” pe cadru (doua masini), care isi schimba locul de la un cadru la altul
        miscare = [[(x, 120, 0.8, 500, 140) for x in ((200, 1200) if k % 2 else (700, 1700))]
                   for k in range(12)]
        self.assertEqual(len(incadrare.persoane(miscare, self.W)), 4)
        tip, _ = incadrare._decide(miscare, self.W, self.H, "auto", 606)
        self.assertEqual(tip, "larg")
        # doua pozitii alternative, niciodata deodata: nu e split-screen
        doua = [[(400 if k % 2 else 1500, 300, 0.9, 400, 180)] for k in range(12)]
        self.assertEqual(len(incadrare.persoane(doua, self.W)), 2)
        self.assertEqual(incadrare._decide(doua, self.W, self.H, "auto", 606)[0], "crop")
        # un grup real de 4 (toti deodata) ramane imaginea intreaga
        self.assertEqual(incadrare._decide(self._fete([200, 700, 1200, 1700]), self.W, self.H,
                                           "auto", 606)[0], "fit")

    def test_fundal_estompat_lin_si_imagine_lata(self):
        f = montaj._filtru("fit", 0, 1920, 1080, 1080, 1920, 30)
        self.assertIn("gblur", f)
        self.assertNotIn("boxblur", f)
        self.assertIn("scale=540:960", f)
        # larg: 607/0.78 = 778 px din sursa, centrat; la margine nu iese din imagine
        self.assertIn("crop=778:1080:570:0", montaj._filtru("larg", 960, 1920, 1080, 1080, 1920, 30))
        self.assertIn("crop=778:1080:1142:0", montaj._filtru("larg", 1900, 1920, 1080, 1080, 1920, 30))
        self.assertIn("crop=606:1080:", montaj._filtru("larg", 960, 1920, 1080, 1080, 1920, 30,
                                                       zoom=1.0))

    def test_fata_ramane_pe_o_singura_persoana(self):
        tip, _ = incadrare._decide(self._fete([300, 960, 1600]), self.W, self.H, "fata", 606)
        self.assertEqual(tip, "crop")

    def test_persoana_care_intra_in_cadru_schimba_tronsonul(self):
        det = []
        for k in range(0, 160):                        # 20 s la 8 fps, cadre la 0.125 s
            t = k / 8
            lista = [(500, 150, 0.9, 400, 180), (1400, 150, 0.9, 400, 180)]
            if t >= 10:
                lista.append((960, 150, 0.9, 400, 180))
            det.append((t, lista))
        tr = incadrare._tronsoane(det, 0.0, 20.0, self.W, self.H, "auto", 606)
        self.assertEqual([x[2] for x in tr], ["split2", "split3"])
        self.assertAlmostEqual(tr[0][1], 10.0, delta=3.5)

    def test_filtru_split3_si_pozitie_subtitrare(self):
        cutii = incadrare._decide(self._fete([300, 960, 1600]), self.W, self.H, "auto", 606)[1]
        f = montaj._filtru("split3", cutii, self.W, self.H, 1080, 1920, 30)
        self.assertIn("vstack=inputs=3", f)
        cfg = {"video": {"inaltime": 1920}, "subtitrari": {"y": 1380}}
        self.assertEqual(montaj.pozitie_subtitrare([(0, 10, "split3", cutii)], cfg), 1280)

    @unittest.skipUnless(shutil.which("ffmpeg"), "fără FFmpeg")
    def test_graful_ffmpeg_split3_produce_1080x1920(self):
        cutii = incadrare._decide(self._fete([300, 960, 1600]), self.W, self.H, "auto", 606)[1]
        f = montaj._filtru("split3", cutii, self.W, self.H, 1080, 1920, 30,
                           intrare="[0:v]", iesire="[v]")
        with tempfile.TemporaryDirectory() as t:
            out = Path(t) / "o.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=1920x1080:r=30:d=1",
                            "-filter_complex", f, "-map", "[v]", "-c:v", "libx264", "-preset", "ultrafast",
                            str(out)], check=True)
            p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height",
                                "-of", "csv=p=0", str(out)], capture_output=True, text=True)
            self.assertEqual(p.stdout.strip(), "1080,1920")


class TestCoadaNaturala(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg"), "fără FFmpeg")
    def test_coada_se_opreste_in_prima_liniste(self):
        with tempfile.TemporaryDirectory() as t:
            src = Path(t) / "a.wav"
            # 1.3 s ton (cuvantul + reactie), 1.2 s liniste, apoi iar ton
            subprocess.run(["ffmpeg", "-v", "error", "-filter_complex",
                            "sine=f=300:d=1.3[a];anullsrc=r=16000:cl=mono,atrim=0:1.2[s];"
                            "sine=f=300:d=1[b];[a][s][b]concat=n=3:v=0:a=1,aresample=16000",
                            str(src)], check=True)
            if not src.exists():
                self.skipTest("nu am putut genera sunetul de test")
            cuv = [{"s": 0.2, "e": 1.0, "t": "ultim"}, {"s": 2.5, "e": 3.0, "t": "urmator"}]
            coada = inceput.coada_curata(src, cuv, 0, 30)
            self.assertGreaterEqual(coada, 0.25)
            self.assertLessEqual(coada, 1.1)
            self.assertGreater(coada, 0.4)          # include reactia de dupa ultimul cuvant


if __name__ == "__main__":
    unittest.main()


class TestDurataCeruta(unittest.TestCase):
    def test_intervalul_de_pe_site_muta_tinta_la_mijloc(self):
        from clipbot.comun import config
        from clipbot.editor import proces
        s = proces._cfg_selectie(config(), {"platforma": "liber", "durata_min": 40, "durata_max": 120})
        self.assertEqual((s["durata_min"], s["durata_max"]), (40, 120))
        self.assertEqual(s["durata_tinta"], 80)
        self.assertTrue(s["interval_utilizator"])
        gol = proces._cfg_selectie(config(), {"platforma": "liber"})
        self.assertNotIn("interval_utilizator", gol)

    def test_penalizarea_de_durata_are_zona_larga_fara_penalizare(self):
        cuv = _cuvinte(["Nobody told me the truth about this business."] * 40, pauza=0.3)
        fr = selectie.fraze(cuv)
        cfg = {**CFG, "durata_min": 40, "durata_max": 120, "durata_tinta": 80,
               "interval_utilizator": True}
        scoruri = {}
        for dur in (50, 80, 110):
            # prima fereastra de fraze cu durata aproximativa `dur`
            b = next(i for i in range(len(fr))
                     if cuv[fr[i][1]]["e"] - cuv[0]["s"] >= dur)
            scoruri[dur] = selectie.evalueaza(cuv, fr, 0, b, cfg)["scor"]
        # in interiorul zonei de toleranta (80 +- 28) durata nu mai trage scorul in jos
        self.assertAlmostEqual(scoruri[50], scoruri[80], delta=2.5)
