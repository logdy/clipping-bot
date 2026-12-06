"""Taieturile de camera (algoritmul adaptiv din PySceneDetect), planurile scurte de la montajul
rapid si raspunsurile AI-ului cu forma JSON impusa (scheme Ollama)."""
import io
import json
import unittest
import urllib.error
from unittest import mock

import numpy as np

from clipbot.editor import incadrare, llm


def _imagine(culoare, deplasare=0):
    """Cadru 180x320 cu dungi verticale; `deplasare` imita o panoramare a camerei."""
    x = (np.arange(320) + deplasare) // 20 % 2
    img = np.zeros((180, 320, 3), np.uint8)
    img[:] = np.array(culoare, np.uint8)
    img[:, x == 1] //= 3
    return img


class TestTaieturi(unittest.TestCase):
    def _taieturi(self, cadre, fps=8.0):
        det, rez = incadrare.DetectorTaieturi(), []
        for k, img in enumerate(cadre):
            rez += det.adauga(k / fps, img)
        return rez

    def test_taietura_brusca_se_gaseste(self):
        cadre = [_imagine((200, 40, 40))] * 16 + [_imagine((40, 200, 200))] * 16
        self.assertEqual(self._taieturi(cadre), [2.0])

    def test_panoramarea_nu_e_taietura(self):
        # camera se misca mult la fiecare cadru: scorul e mare peste tot, dar nu are varf
        cadre = [_imagine((200, 40, 40), 13 * k) for k in range(40)]
        self.assertEqual(self._taieturi(cadre), [])


class TestPlanuriScurte(unittest.TestCase):
    W, H = 1920, 1080

    def _fete(self, xs, n=4):
        return [(t / 4, [(x, 160, 0.9, 400, 200) for x in xs]) for t in range(n)]

    def test_plan_scurt_ia_modul_vecinilor_cu_pozitia_lui(self):
        det = self._fete([960], 4)          # 0-1 s: o fata, in mijloc
        plan = [(-3.0, 0.0, "crop", 600), (0.0, 1.0, "fit", 0), (1.0, 4.0, "crop", 600)]
        rez = incadrare._netezeste_scurte(plan, det, self.W, self.H, "auto", 606)
        self.assertEqual(rez[1][2], "crop")
        self.assertEqual(rez[1][3], incadrare._decide([l for _, l in det], self.W, self.H,
                                                      "fata", 606)[1])

    def test_plan_scurt_fara_fete(self):
        # fara oameni imaginea umple ecranul (crop pe centru); cu fara_persoane="fit" ramane fit
        plan = [(-3.0, 0.0, "crop", 600), (0.0, 1.0, "fit", 0), (1.0, 4.0, "crop", 600)]
        rez = incadrare._netezeste_scurte(plan, [(0.0, []), (0.5, [])], self.W, self.H,
                                          "auto", 606)
        self.assertEqual(rez[1][2], "fit")      # vecinii sunt crop, iar fara fete nu e crop pe fata
        rez = incadrare._netezeste_scurte(plan, [(0.0, []), (0.5, [])], self.W, self.H,
                                          "auto", 606, "crop")
        self.assertEqual(rez[1][2:], ("crop", (self.W - 606) // 2 // 2 * 2))
        rez = incadrare._netezeste_scurte(plan, [(0.0, []), (0.5, [])], self.W, self.H,
                                          "auto", 606, "fit")
        self.assertEqual(rez[1][2], "fit")

    def test_plan_lung_sau_vecini_diferiti_raman(self):
        det = self._fete([500, 1400])
        lung = [(-3.0, 0.0, "crop", 600), (0.0, 3.0, "split2", []), (3.0, 6.0, "crop", 600)]
        self.assertEqual(incadrare._netezeste_scurte(lung, det, self.W, self.H, "auto", 606),
                         lung)
        diferiti = [(-3.0, 0.0, "crop", 600), (0.0, 1.0, "split2", []), (1.0, 4.0, "fit", 0)]
        self.assertEqual(incadrare._netezeste_scurte(diferiti, det, self.W, self.H, "auto",
                                                     606), diferiti)

    def test_intre_doua_fit_planul_scurt_devine_fit(self):
        plan = [(0.0, 3.0, "fit", 0), (3.0, 4.0, "crop", 600), (4.0, 8.0, "fit", 0)]
        rez = incadrare._netezeste_scurte(plan, [], self.W, self.H, "auto", 606)
        self.assertEqual(rez[1], (3.0, 4.0, "fit", 0))


class TestSchema(unittest.TestCase):
    def setUp(self):
        llm._schema_merge = True

    def tearDown(self):
        llm._schema_merge = True

    def test_schema_ajunge_in_cerere(self):
        cereri = []

        def http(cale, date=None, timeout=5.0):
            cereri.append(date)
            return {"response": '{"momente": []}'}
        with mock.patch.object(llm, "_http", http):
            self.assertEqual(llm.cheama_json("p", "m", schema=llm.SCHEMA_MOMENTE),
                             {"momente": []})
        self.assertEqual(cereri[0]["format"], llm.SCHEMA_MOMENTE)
        self.assertIn("momente", cereri[0]["format"]["required"])

    def test_ollama_vechi_refuza_schema_si_se_reincearca_cu_json(self):
        cereri = []

        def http(cale, date=None, timeout=5.0):
            cereri.append(dict(date))
            if isinstance(date["format"], dict):
                raise urllib.error.HTTPError("u", 400, "bad", {}, io.BytesIO(b""))
            return {"response": '{"titlu": "x"}'}
        with mock.patch.object(llm, "_http", http):
            self.assertEqual(llm.cheama_json("p", "m", schema=llm.SCHEMA_TITLU), {"titlu": "x"})
            llm.cheama_json("p", "m", schema=llm.SCHEMA_TITLU)
        self.assertEqual([c["format"] == "json" for c in cereri], [False, True, True])

    def test_schemele_sunt_json_valid_si_complete(self):
        for schema in (llm.SCHEMA_MOMENTE, llm.SCHEMA_TITLU, llm.SCHEMA_WOW):
            json.dumps(schema)
            self.assertEqual(schema["type"], "object")
        moment = llm.SCHEMA_MOMENTE["properties"]["momente"]["items"]
        self.assertTrue({"start_id", "end_id", "hook", "flux", "valoare"}
                        <= set(moment["required"]))


if __name__ == "__main__":
    unittest.main()
