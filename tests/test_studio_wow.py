"""Teste reale pentru noile componente AuraClipping Studio:
- Split-Screen 50/50 la 2 persoane (incadrare + randare Single-Pass + pozitie subtitrare);
- Motorul multimodal WOW (prosodie audio + dinamica vizuala + scor narativ);
- Dictionar cuvinte proprii (glosar);
- Editare interactiva + trim + re-randare;
- Serverul Web Local (rute API + HTTP 206 Range streaming pentru video)."""
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from clipbot.comun import config, info_video
from clipbot.editor import analiza_wow, incadrare, montaj, transcriere
from clipbot.studio.server import StudioHandler


class TestGlosarSiWow(unittest.TestCase):
    def test_glosar_inlocuire_expresie_si_punctuatie(self):
        cuv = [
            {"s": 0.0, "e": 0.3, "t": "Salut"},
            {"s": 0.3, "e": 0.6, "t": "toni"},
            {"s": 0.6, "e": 0.9, "t": "saic,"},
            {"s": 1.0, "e": 1.4, "t": "h2"},
            {"s": 1.4, "e": 1.7, "t": "on!"},
        ]
        rez = transcriere.aplica_glosar(cuv, ["toni saic -> TonySaik", "h2 on -> H2On"])
        self.assertEqual([w["t"] for w in rez], ["Salut", "TonySaik,", "H2On!"])
        self.assertAlmostEqual(rez[1]["s"], 0.3)
        self.assertAlmostEqual(rez[1]["e"], 0.9)

    def test_scor_wow_prefera_poveste_cu_detalii_peste_text_plat(self):
        plat = [{"s": i * 0.4, "e": i * 0.4 + 0.3, "t": w}
                for i, w in enumerate("Și deci am mers acolo și am stat puțin pe scaun.".split())]
        wow = [{"s": i * 0.35, "e": i * 0.35 + 0.28, "t": w}
               for i, w in enumerate(
                   "Nimeni nu știe adevărul: am crescut doar cu mama într-un demisol, dar la 19 ani "
                   "am ridicat 180 kg și mi-am schimbat viața!".split())]
        s_plat = analiza_wow.scor_narativ_local(plat, "ro")
        s_wow = analiza_wow.scor_narativ_local(wow, "ro")
        self.assertGreater(s_wow["hook"], s_plat["hook"] + 15)
        self.assertGreater(s_wow["continut"], s_plat["continut"] + 20)


class TestSplitScreen2Persoane(unittest.TestCase):
    def test_cutie_split_si_pozitie_subtitrare_centru(self):
        w, h = 1920, 1080
        stanga = [(500, 160, 0.9, 380, 190)] * 10
        dreapta = [(1420, 165, 0.9, 390, 195)] * 10
        c1 = incadrare.cutie_split(stanga, w, h, 920)
        c2 = incadrare.cutie_split(dreapta, w, h, 920)
        for x, y, cw, ch in (c1, c2):
            self.assertGreaterEqual(x, 0)
            self.assertGreaterEqual(y, 0)
            self.assertLessEqual(x + cw, w)
            self.assertLessEqual(y + ch, h)
            self.assertEqual(cw % 2, 0)
            self.assertEqual(ch % 2, 0)
        f = montaj._filtru("split2", [c1, c2], w, h, 1080, 1920, 30)
        self.assertIn("vstack", f)
        cfg = {"video": {"inaltime": 1920}, "subtitrari": {"y": 1380}}
        self.assertEqual(montaj.pozitie_subtitrare([(0, 10, "split2", [c1, c2])], cfg), 960)

    @unittest.skipUnless(shutil.which("ffmpeg"), "fără FFmpeg")
    def test_randare_split2_si_analiza_prosodica(self):
        cfg = config()
        with tempfile.TemporaryDirectory() as t:
            src = Path(t) / "src2.mp4"
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=1280x720:r=30:d=3",
                "-f", "lavfi", "-i", "sine=f=520:d=3", "-shortest",
                "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(src)
            ], check=True)
            aud_wow = analiza_wow.analizeaza_audio_prosodic(src)
            viz_wow = analiza_wow.analizeaza_vizual_rapid(src, 3.0)
            self.assertGreaterEqual(len(aud_wow), 2)
            self.assertGreaterEqual(len(viz_wow), 2)

            info = info_video(src)
            bucati = [(0.2, 2.2, "split2", [[80, 60, 480, 426], [700, 60, 480, 426]])]
            cuv = [{"s": 0.1, "e": 0.8, "t": "Primul"}, {"s": 0.9, "e": 1.8, "t": "vorbitor!"}]
            out = Path(t) / "split_out.mp4"
            dur = montaj.randeaza(src, bucati, cuv, out, cfg, info)
            o = info_video(out)
            self.assertAlmostEqual(dur, 2.0, places=2)
            self.assertEqual((o["w"], o["h"]), (1080, 1920))


class _DummyServer:
    server_address = ("127.0.0.1", 8765)


class _MockSocket:
    def __init__(self, raw_req: bytes):
        self._r = raw_req
        self.out = bytearray()

    def makefile(self, mode, *args, **kwargs):
        import io
        if "r" in mode:
            return io.BytesIO(self._r)
        return self

    def write(self, b):
        self.out.extend(b)
        return len(b)

    sendall = write

    def flush(self):
        pass

    def close(self):
        pass


def _apel_local_handler(raw_http: str) -> bytes:
    sock = _MockSocket(raw_http.encode("utf-8"))
    StudioHandler(sock, ("127.0.0.1", 55000), _DummyServer())
    return bytes(sock.out)


class TestStudioServer(unittest.TestCase):
    def test_api_si_range_206(self):
        r_html = _apel_local_handler("GET / HTTP/1.1\r\nHost: localhost\r\n\r\n").decode("utf-8")
        self.assertIn("200 OK", r_html)
        self.assertIn("AuraClipping Studio", r_html)

        r_sys = _apel_local_handler("GET /api/system HTTP/1.1\r\nHost: localhost\r\n\r\n").decode("utf-8")
        corp_sys = json.loads(r_sys.split("\r\n\r\n", 1)[1])
        self.assertIn("gpu", corp_sys)
        self.assertIn("lan_url", corp_sys)

        r_proj = _apel_local_handler("GET /api/projects HTTP/1.1\r\nHost: localhost\r\n\r\n").decode("utf-8")
        corp_proj = json.loads(r_proj.split("\r\n\r\n", 1)[1])
        self.assertIn("projects", corp_proj)
        # Verifica faptul ca orice clip existent expune descriere_text si hashtaguri
        for pr in corp_proj["projects"]:
            for cl in pr.get("clipuri", []):
                self.assertIn("descriere_text", cl)
                self.assertTrue(len(cl.get("hashtaguri") or []) >= 1)

        # Test creare campanie direct din site + adaugare link nou + stergere campanie test
        body_camp = json.dumps({
            "titlu": "Test Campanie Studio Auto",
            "hashtaguri": "#testauto #fitness",
            "durata": "20-50",
            "eur_la_1000": 0.9,
            "linkuri": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        }).encode("utf-8")
        req_camp = (
            f"POST /api/farmos/create HTTP/1.1\r\nHost: localhost\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(body_camp)}\r\n\r\n"
        ).encode("utf-8") + body_camp
        sock = _MockSocket(req_camp)
        StudioHandler(sock, ("127.0.0.1", 55001), _DummyServer())
        r_camp = json.loads(bytes(sock.out).decode("utf-8").split("\r\n\r\n", 1)[1])
        self.assertTrue(r_camp.get("ok"))
        mid_creat = r_camp["mission_id"]

        # Sterge campania temporara de test
        _apel_local_handler(f"DELETE /api/missions/{mid_creat} HTTP/1.1\r\nHost: localhost\r\n\r\n")

        r_range = _apel_local_handler(
            "GET /index.html HTTP/1.1\r\nHost: localhost\r\nRange: bytes=0-31\r\n\r\n"
        )
        antet, corp = r_range.split(b"\r\n\r\n", 1)
        self.assertIn(b"206 Partial Content", antet)
        self.assertEqual(len(corp), 32)


if __name__ == "__main__":
    unittest.main()


def test_lucrarile_grele_ruleaza_pe_rand():
    """Doua lucrari pornite deodata din site nu ruleaza in paralel (6 GB VRAM, acelasi clipuri.json)."""
    import threading
    import time as _t

    from clipbot.studio import server
    activ, maxim, gata = [0], [0], threading.Event()
    blocat = threading.Lock()

    def lucru(_progres):
        with blocat:
            activ[0] += 1
            maxim[0] = max(maxim[0], activ[0])
        _t.sleep(0.2)
        with blocat:
            activ[0] -= 1
        return {}

    def a_doua(_progres):
        gata.set()
        return {}

    j1 = server.porneste_job("unu", lucru)
    j2 = server.porneste_job("doi", lucru)
    j3 = server.porneste_job("trei", a_doua)
    assert gata.wait(5)
    for _ in range(50):
        if all(server._JOBS[j]["status"] == "gata" for j in (j1, j2, j3)):
            break
        _t.sleep(0.05)
    assert maxim[0] == 1
    assert all(server._JOBS[j]["status"] == "gata" for j in (j1, j2, j3))


def test_clipurile_din_ultimul_lot_sunt_marcate_noi():
    from clipbot.studio import server
    cl = [{"numar": 1, "creat": 1000, "lot": 900}, {"numar": 2, "creat": 1100, "lot": 900},
          {"numar": 3, "creat": 9000, "lot": 8000}, {"numar": 4, "creat": 9500, "lot": 8000}]
    server.marcheaza_noi(cl)
    assert [c["nou"] for c in cl] == [False, False, True, True]


def test_clipurile_vechi_fara_lot_se_grupeaza_dupa_pauza():
    from clipbot.studio import server
    # 3 clipuri vechi facute ieri, apoi 2 azi la cateva minute distanta
    cl = [{"numar": n, "creat": t} for n, t in
          ((1, 1000), (2, 1300), (3, 1600), (4, 90000), (5, 90400))]
    server.marcheaza_noi(cl)
    assert [c["nou"] for c in cl] == [False, False, False, True, True]


def test_ora_clipului_vine_din_creat_sau_din_fisier(tmp_path):
    from clipbot.studio import server
    mp4 = tmp_path / "clip_01.mp4"
    mp4.write_bytes(b"x")
    assert server._timp_clip({"creat": 123}, mp4) == (123, False)
    t, estimat = server._timp_clip({}, mp4)
    assert estimat and t == int(mp4.stat().st_mtime)


def test_retranscrierea_de_dinainte_nu_e_luata_drept_lot_nou():
    from clipbot.studio import server
    # cazul real: 15 clipuri re-randate 20:30-20:37, apoi 5 generate 20:57-21:12
    vechi = [{"numar": n, "creat": 73800 + n * 28} for n in range(1, 16)]
    noi = [{"numar": 15 + k, "creat": 75420 + k * 220} for k in range(1, 6)]
    server.marcheaza_noi(vechi + noi)
    assert [c["numar"] for c in vechi + noi if c["nou"]] == [16, 17, 18, 19, 20]
