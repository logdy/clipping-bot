"""Teste pentru clipurile din orice sursa: limbi, teme, scanare, facecam, hashtaguri."""
import unittest

from clipbot import liber
from clipbot.copywriter import sablon
from clipbot.editor import aliniere, incadrare, lexicon, montaj, selectie
from clipbot.fetcher import scan

CFG_EN = {"pauza_max": 0.45, "pastreaza_pauza": 0.12, "durata_min": 15, "durata_max": 45,
          "durata_tinta": 30, "limba": "en", "tema": "gaming",
          "exclude": list(lexicon.FILTRE_LIBER)}


def cuvinte_en(text, start=0.0):
    cuv, t = [], start
    for w in text.split():
        cuv.append({"s": round(t, 2), "e": round(t + 0.25, 2), "t": w, "p": 0.95})
        t += 0.32 + (0.5 if w[-1] in ".!?" else 0)
    return cuv


class TestLexicon(unittest.TestCase):
    def test_engleza_potrivire_exacta(self):
        vulgar = lexicon.pentru("en")["interzis"]["vulgar"]
        self.assertTrue(lexicon.potrivire("shit", vulgar))
        self.assertTrue(lexicon.potrivire("fucking", vulgar))       # prefix cu *
        self.assertFalse(lexicon.potrivire("assume", vulgar))       # "ass" e exact
        self.assertFalse(lexicon.potrivire("class", vulgar))

    def test_cenzura(self):
        self.assertEqual(lexicon.cenzureaza("Bro what the fuck, this shit is crazy!", "en"),
                         "Bro what the f***, this s*** is crazy!")
        self.assertEqual(lexicon.cenzureaza("assume nothing", "en"), "assume nothing")

    def test_oh_my_god_nu_e_religie(self):
        tokens = [lexicon.curat(x) for x in "oh my god jesus that was insane".split()]
        self.assertIsNone(lexicon.exclus(tokens, "en", lexicon.FILTRE_LIBER))

    def test_limba_necunoscuta_fara_liste(self):
        self.assertIsNone(lexicon.exclus(["politica"], "es"))
        self.assertEqual(lexicon.tema("es", "gaming"), [])

    def test_tema_detectata(self):
        self.assertEqual(lexicon.detecteaza_tema("IShowSpeed Plays GTA 6", ["Gaming"]), "gaming")
        self.assertEqual(lexicon.detecteaza_tema("Speed plays GTA VI for the first time"),
                         "gaming")
        self.assertEqual(lexicon.detecteaza_tema("Cum faci bani din imobiliare"), "business")
        self.assertEqual(lexicon.detecteaza_tema("Vlog la mare"), "general")


class TestScan(unittest.TestCase):
    def test_vtt_rulant(self):
        vtt = ("WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nyo chat look at this\n\n"
               "00:00:03.000 --> 00:00:05.000\nyo chat look at this\nbro is crazy\n\n"
               "00:00:05.000 --> 00:00:06.000\n<c>[Music]</c> no way\n")
        cuv = scan.cuvinte_vtt(vtt)
        self.assertEqual([w["t"] for w in cuv],
                         "yo chat look at this bro is crazy no way".split())
        self.assertAlmostEqual(cuv[0]["s"], 1.0)
        self.assertTrue(all(a["s"] <= b["s"] for a, b in zip(cuv, cuv[1:])))

    def test_srt(self):
        srt = "1\n00:00:10,000 --> 00:00:12,000\nHello there.\n\n2\n00:00:12,500 --> 00:00:13,000\nHi!\n"
        self.assertEqual([w["t"] for w in scan.cuvinte_vtt(srt)], ["Hello", "there.", "Hi!"])

    def test_limba_din_pista_orig(self):
        info = {"automatic_captions": {"en": [], "en-orig": [{"ext": "json3", "url": "u1"}],
                                       "ro": [{"ext": "json3", "url": "tradus"}]}}
        self.assertEqual(scan.limba_video(info), "en")
        self.assertEqual(scan._alege_subtitrare(info, "en")[1:3], ("en-orig", "u1"))
        self.assertEqual(scan.limba_video(info, "ro"), "ro")
        self.assertIsNone(scan.limba_video({}))
        self.assertIsNone(scan._alege_subtitrare({}, None))


class TestJson3(unittest.TestCase):
    def test_injuratura_cenzurata_de_youtube_dispare(self):
        date = {"events": [{"tStartMs": 0, "dDurationMs": 2000, "segs": [
            {"utf8": "how do I start this"}, {"utf8": " [ __ ]", "tOffsetMs": 900},
            {"utf8": " rob a store", "tOffsetMs": 1200}]}]}
        self.assertEqual([w["t"] for w in scan.cuvinte_json3(date)],
                         "how do I start this rob a store".split())


class TestTranscriere(unittest.TestCase):
    def test_apostrof_lipit(self):
        from clipbot.editor import transcriere
        w = transcriere.unifica([{"s": 0, "e": 0.2, "t": "y"}, {"s": 0.2, "e": 0.4, "t": "'all"},
                                 {"s": 0.5, "e": 0.7, "t": "bro."}, {"s": 0.8, "e": 0.9, "t": "'"}])
        self.assertEqual([x["t"] for x in w], ["y'all", "bro.", "'"])


class TestAliniere(unittest.TestCase):
    def test_subtitrare_fara_punctuatie_pastreaza_whisper(self):
        whisper = cuvinte_en("Yo, chat. Look at this car! Bro, the cops are coming. "
                             "No way, we gotta go right now. Drive, drive, drive!")
        yt = [{"s": w["s"] + 100, "e": w["e"] + 100,
               "t": w["t"].strip(".,!?").lower()} for w in whisper]
        rez, delta = aliniere.aliniaza(whisper, yt, 100, limba="en")
        self.assertAlmostEqual(delta, 100, places=2)
        self.assertEqual([w["t"] for w in rez], [w["t"] for w in whisper])


    def test_cuvant_sarit_de_youtube_nu_se_dubleaza(self):
        whisper = cuvinte_en("Bro how do I start this shit rob a store and get some cash. " * 4)
        for w in whisper:
            if w["t"] == "shit":
                w["p"] = 0.3
        yt = [{"s": w["s"] + 50, "e": w["e"] + 50, "t": w["t"]} for w in whisper
              if w["t"] != "shit"]
        rez, _ = aliniere.aliniaza(whisper, yt, 50, limba="en")
        text = " ".join(w["t"] for w in rez)
        self.assertNotIn("rob rob", text.lower())


class TestSelectie(unittest.TestCase):
    def test_sectiuni_doar_dupa_volum(self):
        energie = [0.1] * 1200
        for k in range(600, 640):
            energie[k] = 0.95                        # aici striga
        sc = {"durata": 1200, "cuvinte": [], "heatmap": [], "energie": energie}
        alese = selectie.alege_sectiuni(sc, 1, cfg=CFG_EN)
        self.assertEqual(len(alese), 1)
        self.assertTrue(alese[0]["start"] <= 600 and alese[0]["end"] >= 640)

    def test_alege_engleza_fara_subiecte_excluse(self):
        bun = ("Yo chat, look at this car right here! Bro the cops are chasing us so we "
               "gotta drive fast. This game is insane, the graphics look so realistic. "
               "We just robbed the bank and got the money! ")
        rau = ("Who are you voting for in the election, Trump or someone else? "
               "Politics is crazy right now, the election is close. ")
        cuv = cuvinte_en((rau + bun + bun) * 2)
        alese = selectie.alege(cuv, CFG_EN, 1, sari_inceput=0, sari_final=0)
        self.assertEqual(len(alese), 1)
        self.assertNotIn("election", alese[0]["text"].lower())
        self.assertTrue(15 <= alese[0]["durata"] <= 45)

    def test_I_nu_rupe_fraza(self):
        cuv = [{"s": 0, "e": 0.2, "t": "Then"}, {"s": 0.6, "e": 0.8, "t": "I"},
               {"s": 0.9, "e": 1.1, "t": "won."}]
        self.assertEqual(selectie.fraze(cuv), [(0, 2)])


class TestFacecam(unittest.TestCase):
    def test_gaseste_facecam_in_colt(self):
        w, h = 1920, 1080
        det = [(t / 4, [(1700, 80, 0.9, 880, 100)] + ([(900, 200, 0.8, 500, 240)]
                                                       if t % 5 == 0 else []))
               for t in range(40)]
        cam = incadrare.facecam(det, w, h)
        self.assertIsNotNone(cam)
        x, y, cw, ch = cam
        self.assertTrue(x <= 1700 <= x + cw and y <= 880 <= y + ch)
        self.assertTrue(x + cw <= w and y + ch <= h)
        self.assertAlmostEqual(cw / ch, 1080 / 768, delta=0.05)

    def test_fata_mare_centrala_nu_e_facecam(self):
        det = [(t / 4, [(960, 400, 0.9, 500, 450)]) for t in range(40)]
        self.assertIsNone(incadrare.facecam(det, 1920, 1080))

    def test_filtru_si_subtitrare_stream(self):
        f = montaj._filtru("stream", [1500, 700, 400, 284], 1920, 1080, 1080, 1920, 30)
        self.assertIn("vstack", f)
        self.assertIn("crop=400:284:1500:700", f)
        cfg = {"video": {"inaltime": 1920}, "subtitrari": {"y": 1380}}
        self.assertEqual(montaj.pozitie_subtitrare([(0, 10, "stream", [0, 0, 2, 2])], cfg), 768)
        self.assertEqual(montaj.pozitie_subtitrare([(0, 10, "crop", 100)], cfg), 1380)


class TestCopywriter(unittest.TestCase):
    def test_hashtaguri_gaming_engleza(self):
        m = {"platforma": "liber", "limba": "en", "tema": "gaming", "canal": "IShowSpeed",
             "titlu": "IShowSpeed Plays GTA 6 For The First Time", "hashtaguri": [],
             "taguri": ["ishowspeed", "gta 6", "speed"]}
        cuv = cuvinte_en("Bro the cops are chasing me, this shit is crazy! We gotta drive.")
        d = sablon.descriere(cuv, m)
        for tag in ("#gta6", "#ishowspeed", "#gaming", "#fyp"):
            self.assertIn(tag, d["hashtaguri"])
        self.assertIn("s***", d["descriere"])
        self.assertIn("🎮 IShowSpeed", d["descriere"])
        self.assertEqual(d["probleme"], [])
        self.assertLessEqual(len(d["hashtaguri"]), 8)

    def test_hashtag_obligatoriu_primul(self):
        m = {"platforma": "liber", "limba": "en", "tema": "general", "hashtaguri": ["#campanie"]}
        d = sablon.descriere(cuvinte_en("This is how you make money online, trust me."), m)
        self.assertEqual(d["hashtaguri"][0], "#campanie")


class TestLiber(unittest.TestCase):
    def test_interval(self):
        self.assertEqual(liber.interval("15-45"), (15, 45))
        self.assertEqual(liber.interval(None), (None, None))
        with self.assertRaises(ValueError):
            liber.interval("45-15")

    def test_link(self):
        self.assertTrue(liber.e_link("https://www.tiktok.com/@x/video/1"))
        self.assertFalse(liber.e_link("ishowspeed gta 6"))
        self.assertEqual(liber._slug("IShowSpeed: GTA 6 / Ziua 1!"), "ishowspeed-gta-6-ziua-1")


if __name__ == "__main__":
    unittest.main()


class TestHashtaguriFaraFalsuri(unittest.TestCase):
    def test_reality_show_nu_primeste_gaming_sau_imobiliare(self):
        from clipbot.copywriter import sablon
        m = {"platforma": "liber", "limba": "ro", "tema": "general", "canal": "Zbir",
             "titlu": "Doua Concurente Noi Intră în Bunker", "hashtaguri": []}
        text = ("Frate, prefer să am o mașină tare, nu bani. Bă, ești nebun? Unde e casa ta? "
                "Câștigă cine rezistă în bunker.")
        cuv = [{"s": i * 0.3, "e": i * 0.3 + 0.2, "t": t} for i, t in enumerate(text.split())]
        tags = sablon.descriere(cuv, m)["hashtaguri"]
        for gresit in ("#gaming", "#gamerromania", "#imobiliare", "#investitii"):
            self.assertNotIn(gresit, tags)
        self.assertIn("#zbir", tags)


class TestTextAiSigur(unittest.TestCase):
    def test_sablon_copiat_si_cifre_inventate_se_arunca(self):
        from clipbot.editor import llm
        sursa = "Doua Concurente Noi Intră în Bunker pentru €15,600. Avem 29 de întrebări."
        self.assertEqual(llm.text_sigur("Explicație scurtă în română", sursa), "")
        self.assertEqual(llm.text_sigur("Luptă pentru €15.60", sursa), "")
        self.assertEqual(llm.text_sigur("Luptă pentru €15,600", sursa), "Luptă pentru €15,600")
        self.assertEqual(llm.text_sigur("29 de întrebări grele", sursa), "29 de întrebări grele")
        self.assertEqual(llm.text_sigur("3 fete în bunker", sursa), "3 fete în bunker")
