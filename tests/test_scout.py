import unittest
from pathlib import Path
from unittest import mock

from clipbot.scout import web
from clipbot.scout.pagina import din_fisier, din_html
from clipbot.scout.parser import parseaza

EXEMPLU = Path(__file__).with_name("iulian_demeter.txt")


class TestScout(unittest.TestCase):
    def test_text(self):
        m = parseaza(*din_fisier(EXEMPLU))
        self.assertEqual(m.id, "farmos-iuliandemeter")
        self.assertEqual((m.eur_la_1000, m.plata_min, m.plata_max), (0.45, 2.25, 270.0))
        self.assertEqual((m.views_min, m.views_max), (5000, 600000))
        self.assertEqual(m.buget_ramas, 634.0)
        self.assertEqual((m.durata_min, m.durata_max), (20, 60))
        self.assertEqual(m.hashtaguri, ["#IulianDemeter"])
        self.assertEqual((len(m.cerinte), len(m.materiale)), (11, 5))
        self.assertEqual(m.retele, ["TikTok", "Instagram"])

    def test_html_cu_linkuri(self):
        linii = EXEMPLU.read_text(encoding="utf-8").splitlines()
        html = "".join(
            f'<a href="https://x.example/v">{l}</a>' if l.startswith("Radio") else f"<div>{l}</div>"
            for l in linii) + "<script>#Fals</script>"
        m = parseaza(*din_html(html))
        self.assertEqual([x.url for x in m.materiale if x.url], ["https://x.example/v"])
        self.assertEqual(m.buget_total, 3000.0)

    def test_pagina_gresita(self):
        with self.assertRaises(ValueError):
            parseaza(["ceva"], [])

    def test_navigare_oprita_implicit(self):
        with self.assertRaises(web.Refuz):
            web.incarca_platforma("exemplu")

    def test_reimport_pastreaza_descarcarile(self):
        import json, tempfile
        from clipbot import store
        m = parseaza(*din_fisier(EXEMPLU))
        with tempfile.TemporaryDirectory() as t:
            cale = store.salveaza(m, Path(t))
            d = json.loads(cale.read_text(encoding="utf-8"))
            d["materiale"][0].update(url="https://x.example/v", fisier="raw/v.mp4")
            d["materiale"].append({"titlu": "Alt video", "url": "https://y", "fisier": "raw/y.mp4"})
            cale.write_text(json.dumps(d), encoding="utf-8")
            d2 = json.loads(store.salveaza(m, Path(t)).read_text(encoding="utf-8"))
        self.assertEqual(d2["materiale"][0]["fisier"], "raw/v.mp4")
        self.assertEqual(d2["materiale"][-1]["titlu"], "Alt video")
        self.assertEqual(len(d2["materiale"]), 6)

    def test_robots_interzice(self):
        rp = mock.Mock(can_fetch=mock.Mock(return_value=False))
        with self.assertRaises(web.Refuz):
            web.verifica_robots("https://x.example/app", {"https://x.example": rp})


if __name__ == "__main__":
    unittest.main()
