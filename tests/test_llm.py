"""Teste pentru AI-ul local (llm.py) fara Ollama real: raspunsurile modelului sunt simulate."""
import unittest
from unittest import mock

from clipbot.editor import llm, selectie

CFG = {"pauza_max": 0.45, "pastreaza_pauza": 0.12, "durata_min": 20, "durata_max": 60,
       "durata_tinta": 40, "limba": "en", "tema": "general", "exclude": []}


def transcript(n_fraze=60, pas=0.3, cuv=8):
    """n_fraze fraze de cate `cuv` cuvinte, ~2.7 s fiecare, cu punct la final."""
    out, t = [], 0.0
    for f in range(n_fraze):
        for k in range(cuv):
            out.append({"s": round(t, 3), "e": round(t + pas - 0.04, 3),
                        "t": f"cuvant{f}x{k}" + ("." if k == cuv - 1 else "")})
            t += pas
        t += 0.2
    return out


class TestJson(unittest.TestCase):
    def test_json_cu_gandire_qwen3(self):
        brut = '<think>hmm...</think>\n{"momente": [{"start_id": 1}]}'
        self.assertEqual(llm._json_din(brut), {"momente": [{"start_id": 1}]})

    def test_json_cu_text_in_jur_si_gunoi(self):
        self.assertEqual(llm._json_din('Iata: {"a": 1} gata'), {"a": 1})
        self.assertIsNone(llm._json_din("nimic de aici"))


class TestStareFallback(unittest.TestCase):
    def test_fara_ollama_nu_crapa(self):
        with mock.patch.object(llm, "_modele_instalate", return_value=None), \
                mock.patch.object(llm.shutil, "which", return_value=None):
            model, motiv = llm.stare()
        self.assertIsNone(model)
        self.assertIn("Ollama", motiv)
        with mock.patch.object(llm, "stare", return_value=(None, "x")):
            self.assertEqual(llm.momente(transcript(), CFG, 3), [])
            self.assertIsNone(llm.titlu_descriere("text"))

    def test_alege_modelul_din_config_sau_recomandat(self):
        instalate = ["llama3.2:3b", "qwen3:4b", "qwen2.5:7b"]
        self.assertEqual(llm.alege_model(instalate), "qwen3:4b")
        self.assertEqual(llm.alege_model(instalate, "llama3.2"), "llama3.2:3b")
        self.assertIsNone(llm.alege_model([]))


class TestBucati(unittest.TestCase):
    def test_bucati_se_suprapun_si_acopera_tot(self):
        cuv = transcript(200)
        fr = selectie.fraze(cuv)
        b = llm.bucati_transcript(cuv, fr, minute=2, suprapunere=30, maxim=99)
        self.assertGreater(len(b), 3)
        self.assertEqual(b[0][0], 0)
        self.assertEqual(b[-1][1], len(fr) - 1)
        for (a1, b1), (a2, b2) in zip(b, b[1:]):
            self.assertLessEqual(a2, b1)           # suprapunere
            self.assertGreater(a2, a1)             # dar avansam mereu

    def test_materiale_foarte_lungi_se_limiteaza(self):
        cuv = transcript(600)
        fr = selectie.fraze(cuv)
        b = llm.bucati_transcript(cuv, fr, minute=1, suprapunere=10, maxim=5)
        self.assertLessEqual(len(b), 5)


class TestMomente(unittest.TestCase):
    def _ruleaza(self, raspuns, cerinta="", ocupate=(), n=3):
        cuv = transcript(60)
        with mock.patch.object(llm, "disponibil", return_value="qwen3:4b"), \
                mock.patch.object(llm, "cheama_json", return_value=raspuns), \
                mock.patch.object(llm, "descarca") as desc:
            r = llm.momente(cuv, CFG, n, ocupate, cerinta=cerinta, limba="en")
        desc.assert_called()                       # modelul e mereu eliberat din VRAM
        return cuv, r

    def test_momentele_primesc_timpi_din_fraze_si_scor_hook_flux_valoare(self):
        resp = {"momente": [{"start_id": 2, "end_id": 14, "hook": 90, "flux": 80, "valoare": 70,
                             "titlu": "  Un titlu  bun ", "motiv": "ok", "cuvinte_cheie": ["a", "b"]}]}
        cuv, r = self._ruleaza(resp)
        self.assertEqual(len(r), 1)
        m = r[0]
        self.assertAlmostEqual(m["scor"], 0.35 * 90 + 0.30 * 80 + 0.35 * 70, places=1)
        self.assertEqual(m["titlu"], "Un titlu bun")
        self.assertTrue(CFG["durata_min"] <= m["end"] - m["start"] <= CFG["durata_max"])
        fr = selectie.fraze(cuv)
        self.assertAlmostEqual(m["start"], cuv[fr[2][0]]["s"])

    def test_moment_prea_scurt_se_extinde_prea_lung_se_retrage(self):
        cuv = transcript(60)
        fr = selectie.fraze(cuv)
        a, b = llm._ajusteaza(cuv, fr, 5, 6, 20, 60)         # 2 fraze ~ 5 s -> extins
        self.assertGreaterEqual(cuv[fr[b][1]]["e"] - cuv[fr[a][0]]["s"], 20)
        a, b = llm._ajusteaza(cuv, fr, 0, 50, 20, 60)        # ~140 s -> retras
        self.assertLessEqual(cuv[fr[b][1]]["e"] - cuv[fr[a][0]]["s"], 60)

    def test_id_invalid_si_suprapunerile_sunt_ignorate(self):
        resp = {"momente": [
            {"start_id": 999, "end_id": 1000, "hook": 99, "flux": 99, "valoare": 99},
            {"start_id": 2, "end_id": 14, "hook": 80, "flux": 80, "valoare": 80},
            {"start_id": 4, "end_id": 16, "hook": 70, "flux": 70, "valoare": 70},
        ]}
        _, r = self._ruleaza(resp)
        self.assertEqual(len(r), 1)

    def test_cerinta_filtreaza_dupa_relevanta(self):
        resp = {"momente": [
            {"start_id": 2, "end_id": 14, "hook": 50, "flux": 50, "valoare": 50, "relevanta": 90},
            {"start_id": 30, "end_id": 42, "hook": 99, "flux": 99, "valoare": 99, "relevanta": 10},
        ]}
        _, r = self._ruleaza(resp, cerinta="momente despre bani")
        self.assertEqual(len(r), 1)
        self.assertGreater(r[0]["scor"], 60)                 # dominat de relevanta (0.7*90)

    def test_momentele_deja_folosite_se_evita(self):
        cuv = transcript(60)
        fr = selectie.fraze(cuv)
        folosit = (cuv[fr[2][0]]["s"], cuv[fr[14][1]]["e"])
        resp = {"momente": [{"start_id": 2, "end_id": 14, "hook": 80, "flux": 80, "valoare": 80}]}
        _, r = self._ruleaza(resp, ocupate=[folosit])
        self.assertEqual(r, [])


class TestIntegrareSelectie(unittest.TestCase):
    def _scan(self):
        cuv = transcript(120)
        return {"cuvinte": cuv, "heatmap": [], "durata": cuv[-1]["e"] + 5, "energie": [], "vizual": []}

    def test_sectiuni_din_llm_au_prioritate_si_pastreaza_titlul(self):
        sc = self._scan()
        mom = [{"start": 100.0, "end": 140.0, "scor": 90, "hook": 90, "flux": 85, "valoare": 88,
                "titlu": "Titlu AI", "motiv": "Motiv AI", "cuvinte_cheie": ["x"]}]
        r = selectie.alege_sectiuni(sc, 1, cfg=CFG, momente_llm=mom)
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["titlu_llm"], "Titlu AI")
        self.assertEqual(r[0]["preferat"], (100.0, 140.0))
        self.assertLessEqual(r[0]["start"], 100 - 24 + 1e-6)      # margine de context
        self.assertGreaterEqual(r[0]["end"], 140 + 24 - 1e-6)

    def test_daca_llm_da_mai_putine_se_completeaza_cu_reguli(self):
        sc = self._scan()
        mom = [{"start": 100.0, "end": 140.0, "scor": 90, "hook": 90, "flux": 85, "valoare": 88,
                "titlu": "T", "motiv": "M", "cuvinte_cheie": []}]
        r = selectie.alege_sectiuni(sc, 3, cfg=CFG, momente_llm=mom)
        self.assertGreaterEqual(len(r), 2)
        self.assertTrue(any(s.get("preferat") for s in r))

    def test_alege_cu_preferat_ramane_langa_momentul_ales_de_ai(self):
        cuv = transcript(120)
        pref = (200.0, 240.0)
        alese = selectie.alege(cuv, CFG, 1, sari_inceput=0, sari_final=0, preferat=pref)
        self.assertEqual(len(alese), 1)
        self.assertGreaterEqual(alese[0]["iou_llm"], 0.4)
        self.assertGreaterEqual(selectie._iou((alese[0]["start"], alese[0]["end"]), pref), 0.4)


class TestTitluDescriere(unittest.TestCase):
    def test_curata_titlul_hashtagurile_si_linkurile(self):
        r = {"titlu": "“Ce a învățat”", "descriere": "Vezi https://x.ro acum 🔥",
             "hashtaguri": ["bani", "#bani", "mind set", "#"], "cuvinte_cheie": ["bani", " "]}
        with mock.patch.object(llm, "disponibil", return_value="m"), \
                mock.patch.object(llm, "cheama_json", return_value=r):
            d = llm.titlu_descriere("text clip", "ro")
        self.assertEqual(d["titlu"], "Ce a învățat")
        self.assertNotIn("http", d["descriere"])
        self.assertEqual(d["hashtaguri"], ["#bani", "#mindset"])
        self.assertEqual(d["cuvinte_cheie"], ["bani"])

    def test_hashtag_din_cifre_si_titlu_cu_suma_gresita_se_arunca(self):
        r = {"titlu": "Luptă pentru €15.60", "descriere": "Două fete în bunker 🔥",
             "hashtaguri": ["#156015", "#bunker", "#top10"], "cuvinte_cheie": []}
        with mock.patch.object(llm, "disponibil", return_value="m"),                 mock.patch.object(llm, "cheama_json", return_value=r):
            d = llm.titlu_descriere("Două fete în bunker", "ro", "Bunker pentru €15,600")
        self.assertEqual(d["titlu"], "")
        self.assertEqual(d["descriere"], "Două fete în bunker 🔥")
        self.assertEqual(d["hashtaguri"], ["#bunker", "#top10"])


if __name__ == "__main__":
    unittest.main()


class TestTitluSiSubtitrari(unittest.TestCase):
    def test_titlu_pe_2_randuri_echilibrate(self):
        from clipbot.editor import subtitrari
        t = subtitrari.imparte_titlu("Cum a pierdut totul de două ori")
        self.assertEqual(t.count("\\N"), 1)
        a, b = t.split("\\N")
        self.assertLess(abs(len(a) - len(b)), 8)
        self.assertEqual(subtitrari.imparte_titlu("Scurt titlu"), "Scurt titlu")

    def test_cuvinte_cheie_si_cifre_se_evidentiaza(self):
        from clipbot.editor import subtitrari
        chei = subtitrari.taguri_cheie(["adevărul", "Bani!"])
        self.assertTrue(subtitrari.e_cheie("adevarul,", chei))
        self.assertTrue(subtitrari.e_cheie("BANI", chei))
        self.assertTrue(subtitrari.e_cheie("180", chei))
        self.assertFalse(subtitrari.e_cheie("180", chei, cifre=False))
        self.assertFalse(subtitrari.e_cheie("despre", chei))

    def test_ass_are_titlu_si_culoare_cheie(self):
        import tempfile
        from pathlib import Path
        from clipbot.comun import config
        from clipbot.editor import subtitrari
        cfg = {**config(), "titlu_ecran": "Un titlu bun", "cuvinte_cheie": ["bani"]}
        cuv = [{"s": i * 0.4, "e": i * 0.4 + 0.35, "t": t} for i, t in enumerate("vorbim despre bani acum".split())]
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "s.ass"
            subtitrari.scrie(f, cuv, 5.0, cfg)
            ass = f.read_text(encoding="utf-8")
        # titlul hook e acum o imagine separata (montaj.arde_pe_clip), nu in subtitrari
        self.assertNotIn(",Titlu,,", ass)
        self.assertNotIn("Un titlu bun", ass)
        self.assertIn("&H76E600&", ass)                       # verde (BGR) pe cuvantul-cheie
        cfg2 = {**cfg, "titlu_ecran": ""}
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "s.ass"
            subtitrari.scrie(f, cuv, 5.0, cfg2)
            self.assertNotIn(",Titlu,,", f.read_text(encoding="utf-8"))


class TestDescriereAi(unittest.TestCase):
    def test_hashtagul_campaniei_ramane_si_descrierea_ai_inlocuieste_citatul(self):
        from clipbot.copywriter import sablon
        cuv = [{"s": 0, "e": 0.3, "t": "Salut."}] * 3
        m = {"platforma": "liber", "limba": "ro", "hashtaguri": ["#campanie"], "cenzura": True}
        d = sablon.descriere(cuv, m, "Titlu sursa", meta_ai={
            "descriere": "O poveste despre bani 💸", "hashtaguri": ["#bani", "#poveste"]})
        self.assertIn("O poveste despre bani", d["descriere"])
        self.assertEqual(d["hashtaguri"][0], "#campanie")
        self.assertIn("#bani", d["hashtaguri"])
        self.assertLessEqual(len(d["hashtaguri"]), sablon.MAX_HASHTAGURI)


    def test_hashtaguri_fara_diacritice_scurte_si_cu_generale(self):
        from clipbot.copywriter import sablon
        self.assertEqual(llm.hashtag_curat("#PilotGarageRomânia"), "#PilotGarageRomania")
        self.assertEqual(llm.hashtag_curat("Bârfă Ș"), "#BarfaS")
        self.assertEqual(llm.hashtag_curat("#ServiciuGarajPilotGarageRomania"), "")  # prea lung
        self.assertEqual(llm.hashtag_curat("#156015"), "")
        cuv = [{"s": 0, "e": 0.3, "t": "Salut."}] * 3
        m = {"platforma": "liber", "limba": "ro", "hashtaguri": ["#Campanie"], "cenzura": True}
        d = sablon.descriere(cuv, m, "Titlu", meta_ai={
            "descriere": "Nu-ți vine să crezi ce găsesc aici 😳\nVoi ați ști?",
            "hashtaguri": ["#mașini", "#masini", "#PilotGarage", "#service", "#auto", "#garaj",
                           "#romania", "#reparatii"]})
        tags = d["hashtaguri"]
        self.assertEqual(tags[0], "#Campanie")
        self.assertIn("#masini", tags)
        self.assertNotIn("#mașini", tags)
        self.assertEqual(len([t for t in tags if t.lower() == "#masini"]), 1)
        self.assertEqual(tags[1:], ["#masini", "#PilotGarage", "#service", "#auto"])  # apoi cele despre clip
        self.assertLessEqual(len(tags), sablon.MAX_HASHTAGURI)
        self.assertIn("Voi ați ști?", d["descriere"])

    def test_promptul_cere_carlig_si_intrebare_si_primeste_motivul(self):
        trimis = {}

        def fals(prompt, *a, **k):
            trimis["p"] = prompt
            return {"titlu": "Ce ascunde garajul", "descriere": "Rândul unu 😳\n\nRândul doi?",
                    "hashtaguri": ["#garaj"], "cuvinte_cheie": []}
        with mock.patch.object(llm, "disponibil", return_value="qwen3:4b"), \
                mock.patch.object(llm, "cheama_json", side_effect=fals):
            d = llm.titlu_descriere("text clip garaj", "ro", motiv="secretul mecanicului")
        self.assertIn("secretul mecanicului", trimis["p"])
        self.assertIn("întrebare", trimis["p"])
        self.assertEqual(d["descriere"], "Rândul unu 😳\nRândul doi?")


class TestInstalare(unittest.TestCase):
    def test_procent_din_ollama_si_winget(self):
        self.assertEqual(llm.procent_din_linie("pulling 6e4c: 45% ▕████ ▏ 1.2 GB/2.6 GB"), 45)
        self.assertEqual(llm.procent_din_linie("  ██████░░░░  300 MB / 1.20 GB"), 25)
        self.assertIsNone(llm.procent_din_linie("Se caută pachetul..."))

    def test_comanda_lunga_ajunge_in_jurnal_si_raporteaza_progres(self):
        import sys
        cod = ("import sys,time\n"
               "for p in (10,50,100):\n"
               "    sys.stdout.write('pulling x: %d%%\\r' % p); sys.stdout.flush(); time.sleep(0.05)\n"
               "print('gata')\n")
        vazute = []
        rc = llm.ruleaza_cu_jurnal([sys.executable, "-c", cod], lambda p, m: vazute.append(p), 35, 98)
        self.assertEqual(rc, 0)
        self.assertEqual(vazute, [35 + 6, 35 + 31, 98])

    def test_timeout_opreste_comanda(self):
        import sys
        with self.assertRaises(RuntimeError):
            llm.ruleaza_cu_jurnal([sys.executable, "-c", "import time; time.sleep(30)"], timeout=0.5)

    def test_fara_winget_mesaj_clar(self):
        with mock.patch.object(llm, "_cauta_ollama", return_value=False), \
                mock.patch.object(llm.shutil, "which", return_value=None):
            with self.assertRaises(RuntimeError) as c:
                llm.instaleaza("qwen3:4b")
        self.assertIn("ollama.com/download", str(c.exception))


class TestFolderDate(unittest.TestCase):
    def test_folder_date_din_variabila_sau_fisier_sau_implicit(self):
        import os
        import tempfile
        from pathlib import Path
        from clipbot import store
        with mock.patch.dict(os.environ, {"CLIPBOT_DATA": ""}):
            self.assertEqual(store.folder_date().name, "data")
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"CLIPBOT_DATA": t}):
            self.assertEqual(store.folder_date(), Path(t))

    def test_stignore_exclude_sursele_si_nu_il_suprascrie(self):
        import tempfile
        from pathlib import Path
        from clipbot import store
        with tempfile.TemporaryDirectory() as t, mock.patch.object(store, "DATA", Path(t) / "d"):
            store.asigura_stignore()
            f = Path(t) / "d" / ".stignore"
            linii = f.read_text(encoding="utf-8").splitlines()
            self.assertIn("raw", linii)
            self.assertIn("scan", linii)
            f.write_text("ale mele\n", encoding="utf-8")
            store.asigura_stignore()
            self.assertEqual(f.read_text(encoding="utf-8"), "ale mele\n")


class TestTranscriereMaiBuna(unittest.TestCase):
    def test_model_large_v3_pentru_romana_turbo_pentru_engleza(self):
        from clipbot.editor import transcriere
        t = {"model": "large-v3-turbo", "model_alt": "large-v3"}
        self.assertEqual(transcriere.alege_model_whisper(t, "ro"), "large-v3")
        self.assertEqual(transcriere.alege_model_whisper(t, None), "large-v3")
        self.assertEqual(transcriere.alege_model_whisper(t, "en"), "large-v3-turbo")
        self.assertEqual(transcriere.alege_model_whisper(t, "ro", rapid=True), "large-v3-turbo")
        self.assertEqual(transcriere.alege_model_whisper({"model": "small"}, "ro"), "small")

    def test_large_v3_pe_6gb_foloseste_int8_float16(self):
        from clipbot import hardware
        with mock.patch.object(hardware, "detecteaza_gpu", return_value={"nume": "RTX", "vram_mb": 6144}), \
                mock.patch.object(hardware, "cuda_disponibil", return_value=(True, {"float16", "int8_float16", "int8"})):
            p = hardware.profil_whisper({"model": "large-v3"})
            turbo = hardware.profil_whisper({"model": "large-v3-turbo"})
        self.assertEqual((p["model"], p["tip"]), ("large-v3", "int8_float16"))
        self.assertEqual(turbo["tip"], "float16")

    def test_textul_whisper_ramane_cand_cuvintele_youtube_sunt_oprite(self):
        from clipbot.editor import aliniere
        w = [{"s": i * 0.4, "e": i * 0.4 + 0.3, "t": t, "p": 0.5} for i, t in enumerate(
            "Păi, vreau să vă spun că ați omorât-o pe Maia, dacă ați zis asta.".split())]
        yt = [{"s": 100 + i * 0.4, "e": 100 + i * 0.4 + 0.3, "t": t} for i, t in enumerate(
            "Păi, greu să vă spun că ati omorat-o pe Maia, daca ati zis asta.".split())]
        cu, _ = aliniere.aliniaza(w, yt, 100, cuvinte_youtube=True)
        fara, _ = aliniere.aliniaza(w, yt, 100, cuvinte_youtube=False)
        self.assertNotEqual([x["t"] for x in cu], [x["t"] for x in w])      # YouTube a stricat textul
        self.assertEqual([x["t"] for x in fara], [x["t"] for x in w])       # Whisper ramane intact

    def test_remapeaza_pastreaza_increderea(self):
        from clipbot.editor import selectie
        cuv = [{"s": 0.0, "e": 0.3, "t": "a", "p": 0.4}, {"s": 0.4, "e": 0.7, "t": "b"}]
        r = selectie.remapeaza(cuv, 0, 1, [(0.0, 1.0, "fit", 0)])
        self.assertEqual(r[0]["p"], 0.4)
        self.assertNotIn("p", r[1])

    def test_retranscrie_inlocuieste_textul_si_pastreaza_taieturile(self):
        import json
        import tempfile
        from pathlib import Path
        from clipbot.editor import proces, transcriere
        with tempfile.TemporaryDirectory() as t:
            folder = Path(t)
            (folder / "output").mkdir()
            src = folder / "raw.mp4"
            src.write_bytes(b"x")
            rec = {"fisier_sursa": "raw.mp4", "bucati": [[10.0, 12.0, "fit", 0], [13.0, 15.0, "fit", 0]]}
            L = mock.MagicMock()
            L.recs, L.folder, L.out, L.limba, L.m, L.cfg, L.glosar, L.prompt = (
                {"1": rec}, folder, folder / "output", "ro", {}, {}, [], "")
            L.jurnal = folder / "output" / "clipuri.json"
            vazute = {}

            def fals(sursa, cfg, limba, **kw):
                vazute.update(kw)
                return [{"s": 1.1, "e": 1.5, "t": "vreau", "p": 0.9},      # la 10.1-10.5 in sursa
                        {"s": 3.2, "e": 3.6, "t": "pai", "p": 0.8}], "ro"  # la 12.2: pauza taiata

            with mock.patch.object(proces, "_Lucru", return_value=L), \
                    mock.patch.object(proces, "info_video", return_value={"durata": 100.0}), \
                    mock.patch.object(proces.transcriere, "transcrie", side_effect=fals), \
                    mock.patch.object(proces.transcriere, "descarca_model"), \
                    mock.patch.object(proces, "_finalizeaza", side_effect=lambda f, n, r, m, c: r), \
                    mock.patch.object(proces, "_raport"):
                proces.retranscrie("m", 1)
            cuv = json.loads((folder / "output" / "clip_01.words.json").read_text(encoding="utf-8"))
        self.assertTrue(vazute["forteaza"])
        self.assertEqual([w["t"] for w in cuv], ["vreau"])        # cuvantul din pauza taiata dispare
        self.assertAlmostEqual(cuv[0]["s"], 0.1, places=2)        # pe linia de timp a clipului
        self.assertEqual(cuv[0]["p"], 0.9)


class TestScorWowAi(unittest.TestCase):
    def test_motivul_copiat_din_exemplu_nu_ajunge_in_clip(self):
        from clipbot.editor import analiza_wow
        cand = [{"start": 0, "end": 40, "text": "Ai mâncat vreodată gumă cu scorțișoară?",
                 "scor_hook": 60, "scor_continut": 60, "motiv_wow": "Vârf audio"},
                {"start": 50, "end": 90, "text": "Eu cred că am încercat, da.",
                 "scor_hook": 60, "scor_continut": 60}]
        r = {"rezultate": [{"idx": 0, "hook": 80, "continut": 80,
                            "motiv": "Explicație scurtă în română"},
                           {"idx": 1, "hook": 70, "continut": 70,
                            "motiv": "Reacția sinceră o să-i amuze pe toți."}]}
        with mock.patch.object(llm, "disponibil", return_value="m"), \
                mock.patch.object(llm, "cheama_json", return_value=r):
            rez = analiza_wow.rafineaza_cu_llm_local(cand)
        motive = {c["start"]: c.get("motiv_wow") for c in rez}
        self.assertEqual(motive[0], "Vârf audio")
        self.assertEqual(motive[50], "Reacția sinceră o să-i amuze pe toți.")
