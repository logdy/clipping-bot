"""Nodul de procesare legat de site-ul adevărat (TestClient), cu pipeline-ul înlocuit:
revendicare -> durată -> minute -> clipuri -> filigran -> gata / anulare / eșec."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import web.nod as nm
from tests_web.conftest import client_nou, logheaza
from web import credite

ARE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


class SiteTest(nm.Site):
    """Aceleași cereri ca în producție, dar prin TestClient în loc de rețea."""

    def __init__(self, app, token):
        super().__init__("http://testserver", token)
        self.c = client_nou(app)

    def _cerere(self, metoda, cale, corp=None, antete=None, spre=None):
        antete = {"Authorization": f"Bearer {self.token}", **(antete or {})}
        if isinstance(corp, Path):
            corp = corp.read_bytes()
        r = self.c.request(metoda, cale, content=corp, headers=antete)
        if spre is not None and r.status_code == 200:
            spre.write_bytes(r.content)
        return r.status_code, r.content


def _token(nod):
    return nod["Authorization"].split()[1]


def _mp4(cale: Path, secunde=2):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=s=360x640:d={secunde}",
                    "-f", "lavfi", "-i", f"sine=d={secunde}", "-shortest", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(cale)], check=True)


def _pipeline_fals(folder: Path, clipuri=2, inainte=None):
    """Ce lasă proces.fa_clipuri pe disc: output/clipuri.json + clip_XX.mp4."""
    def rulare(ex, param):
        if inainte:
            inainte(ex, param)
        mid = "link-youtube-test"
        out = folder / "missions" / mid / "output"
        out.mkdir(parents=True)
        recs = {}
        for n in range(1, clipuri + 1):
            if ARE_FFMPEG:
                _mp4(out / f"clip_{n:02}.mp4")
            else:
                (out / f"clip_{n:02}.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 4096)
            recs[str(n)] = {"titlu_ecran": f"Titlu {n}", "hook": "h", "descriere": f"Descriere {n}\n#fyp",
                            "scor_wow": 70 + n, "durata": 2.0, "motiv_wow": f"Motivul {n}"}
        (out / "clipuri.json").write_text(json.dumps(recs), encoding="utf-8")
        rulare.param = param
        return {"mid": mid, "gata": True}
    return rulare


def _sold(baza, uid=1):
    with baza.citire() as c:
        return credite.sold(c, uid)["total"]


@pytest.fixture
def pe_link(monkeypatch):
    """Fără rețea: linkul e acceptat, iar yt-dlp ar spune 12 minute."""
    monkeypatch.setattr(nm, "verifica_link", lambda url: url)
    monkeypatch.setattr(nm, "durata_link", lambda url: (12 * 60 - 5, "Episodul 7"))


@pytest.mark.skipif(not ARE_FFMPEG, reason="filigranul cere FFmpeg")
def test_lucrare_completa_cu_filigran(client, setari, nod, baza, tmp_path, pe_link):
    logheaza(client, setari)
    lid = client.post("/api/lucrari", json={"link": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                                            "clipuri": 3, "durata": "scurte",
                                            "cerinta": "partea cu mașina"}).json()["id"]
    site = SiteTest(client.app, _token(nod))
    folder = tmp_path / "nod"
    rulare = _pipeline_fals(folder)
    assert nm.proceseaza(site, site.revendica(), folder, rulare) == "gata"
    assert rulare.param == {"sursa": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "durata": "20-45",
                            "numar": 3, "cerinta": "partea cu mașina"}
    d = client.get(f"/api/lucrari/{lid}").json()
    assert d["stare"] == "gata" and d["nume"] == "Episodul 7" and d["minute_rezervate"] == 12
    assert [c["numar"] for c in d["clipuri_gata"]] == [2, 1]          # după scor
    assert d["clipuri_gata"][0]["titlu"] == "Titlu 2"
    assert d["clipuri_gata"][0]["motiv"] == "Motivul 2"
    assert _sold(baza) == 60 - 12
    # contul gratuit: filigranul e pe clip (clipul trimis diferă de cel randat)
    clip = client.get(f"/clip/{lid}/1.mp4").content
    assert len(clip) > 1024 and clip[4:8] == b"ftyp"
    # nodul a curățat proiectul (alt client cu același video nu-i refolosește momentele)
    assert not (folder / "missions" / "link-youtube-test").exists()


def test_fara_filigran_dupa_plata_si_asteptare_minute(client, setari, nod, baza, tmp_path,
                                                       monkeypatch, pe_link):
    monkeypatch.setattr(nm, "durata_link", lambda url: (75 * 60, "Podcast lung"))
    logheaza(client, setari)
    lid = client.post("/api/lucrari", json={"link": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}).json()["id"]
    site = SiteTest(client.app, _token(nod))
    folder = tmp_path / "nod"
    # 75 min > 60 gratuite: lucrarea așteaptă plata, nimic nu se consumă, pipeline-ul nu pornește
    nimic = _pipeline_fals(folder, inainte=lambda *a: pytest.fail("pipeline pornit fără minute"))
    assert nm.proceseaza(site, site.revendica(), folder, nimic) == "asteapta_credite"
    assert client.get(f"/api/lucrari/{lid}").json()["stare"] == "asteapta_credite"
    assert _sold(baza) == 60


def test_anulare_in_timpul_procesarii(client, setari, nod, baza, tmp_path, pe_link):
    logheaza(client, setari)
    lid = client.post("/api/lucrari", json={"link": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}).json()["id"]
    site = SiteTest(client.app, _token(nod))
    folder = tmp_path / "nod"

    def anuleaza(ex, param):
        assert client.post(f"/api/lucrari/{lid}/anuleaza").status_code == 200
        ex.trimite(50, "Transcriu vorbirea...", fortat=True)     # site-ul răspunde 409
        assert ex.anulata.is_set()

    assert nm.proceseaza(site, site.revendica(), folder, _pipeline_fals(folder, inainte=anuleaza)) == "anulata"
    assert client.get(f"/api/lucrari/{lid}").json()["stare"] == "anulat"
    assert _sold(baza) == 60                                      # minutele s-au întors
    assert not (setari.date / "clipuri" / lid).exists() or not any((setari.date / "clipuri" / lid).iterdir())


def test_esec_returneaza_minutele_si_ascunde_detaliile(client, setari, nod, baza, tmp_path,
                                                        pe_link):
    from clipbot.comun import EroareClip
    logheaza(client, setari)
    lid = client.post("/api/lucrari", json={"link": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}).json()["id"]
    site = SiteTest(client.app, _token(nod))

    def crapa(ex, param):
        raise EroareClip("FFmpeg a eșuat:\nC:\\Users\\ana\\clip.mp4: Invalid data")

    assert nm.proceseaza(site, site.revendica(), tmp_path / "nod", crapa) == "esuat"
    d = client.get(f"/api/lucrari/{lid}").json()
    assert d["stare"] == "esuat" and "Users" not in d["mesaj"] and "FFmpeg" not in d["mesaj"]
    assert "returnat" in d["mesaj"]
    assert _sold(baza) == 60


@pytest.mark.skipif(not ARE_FFMPEG, reason="durata fișierului cere ffprobe")
def test_fisier_incarcat_e_preluat_si_sters(client, setari, nod, baza, tmp_path):
    logheaza(client, setari)
    sursa = tmp_path / "episod.mp4"
    _mp4(sursa, secunde=3)
    fid = client.put("/api/incarca?nume=episod.mp4", content=sursa.read_bytes()).json()["fisier"]
    lid = client.post("/api/lucrari", json={"fisier": fid, "nume_fisier": "episod.mp4"}).json()["id"]
    site = SiteTest(client.app, _token(nod))
    folder = tmp_path / "nod"
    rulare = _pipeline_fals(folder, clipuri=1)
    assert nm.proceseaza(site, site.revendica(), folder, rulare) == "gata"
    assert rulare.param["sursa"].endswith(".mp4")
    assert client.get(f"/api/lucrari/{lid}").json()["minute_rezervate"] == 1
    assert not any((folder / "incarcari").iterdir())               # copia de pe nod, ștearsă
    assert not any((setari.date / "incarcari" / "1").iterdir())    # și cea de pe site


def test_protocolul_procesului_copil(tmp_path, monkeypatch):
    """Liniile @@NOD ale copilului ajung ca progres; restul ieșirii rămâne în consolă."""
    script = tmp_path / "copil.py"
    script.write_text(
        "import json, sys\n"
        "P = '@@NOD '\n"
        "print('randez clip_01.mp4 (Single-Pass)...')\n"
        "print(P + json.dumps({'mid': 'm1'}))\n"
        "print(P + json.dumps({'pct': 80, 'mesaj': 'Randare clip 1/2 din 03:10 (WOW 88/100)...'}))\n"
        "print(P + json.dumps({'gata': True}))\n", encoding="utf-8")
    trimise = []

    class SiteMic:
        def progres(self, lid, pct, mesaj):
            trimise.append((pct, mesaj))
            return 200

    ex = nm.Executie(SiteMic(), "L1")
    monkeypatch.setattr(nm, "comanda_pipeline", lambda param: [sys.executable, str(script)])
    rez = nm.ruleaza_pipeline(ex, {"sursa": "x", "durata": "20-45", "numar": 1})
    assert rez == {"mid": "m1", "gata": True}
    assert trimise == [(72, "Montez clipul 1 din 2...")]


def test_copilul_care_crapa_da_mesaj_sigur(tmp_path, monkeypatch):
    script = tmp_path / "copil.py"
    script.write_text("import sys\nprint('Traceback: C:/secret/path')\nsys.exit(3)\n", encoding="utf-8")
    monkeypatch.setattr(nm, "comanda_pipeline", lambda param: [sys.executable, str(script)])
    ex = nm.Executie(type("S", (), {"progres": lambda *a: 200})(), "L1")
    with pytest.raises(nm.EroareClient) as e:
        nm.ruleaza_pipeline(ex, {})
    assert "secret" not in str(e.value) and "returnate" in str(e.value)


@pytest.mark.parametrize("mesaj,asteptat", [
    ("1/4 Scanez materialul online (subtitrări + analiză prosodică a vocii)...", "Analizez videoul..."),
    ("3/4 Descarc și transcriu fin 03:00-04:10...", "Transcriu vorbirea..."),
    ("2/4 Calculez Scorul WOW (Hook + Conținut + Intonație Audio + AI local)...",
     "Caut momentele care țin oamenii pe clip..."),
    ("Compar 8 variante finale cu Gemini (text + cadre)...", "Compar variantele și le păstrez pe cele mai bune..."),
    ("   ⚠️ Gemini (titlu): 429. Folosesc AI-ul local.", None),
    ("Durată clipuri: 30-90 s (cerută de tine); lungimea exactă o dă subiectul.", None),
])
def test_mesajele_pentru_client(mesaj, asteptat):
    assert nm.mesaj_pentru_client(mesaj) == asteptat


def test_erorile_de_descarcare_sunt_traduse():
    from clipbot.fetcher.download import EroareFetch
    e = EroareFetch("Nu pot citi informațiile videoului: ERROR: [youtube] abc: Sign in to confirm you're not a bot")
    assert "Platforma nu ne lasă" in nm.eroare_pentru_client(e)
    e = EroareFetch("ERROR: [youtube] abc: Private video. Sign in if you've been granted access")
    assert "privat" in nm.eroare_pentru_client(e)
    assert "internă" in nm.eroare_pentru_client(RuntimeError("/home/x/y.py line 3"))


def test_nodul_refuza_linkuri_spre_reteaua_de_acasa(monkeypatch):
    import socket
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.1", 443))])
    with pytest.raises(nm.EroareClient, match="intern"):
        nm.verifica_link("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))])
    with pytest.raises(nm.EroareClient, match="Nu recunosc"):
        nm.verifica_link("https://example.com/redirect-spre-router")
    assert nm.verifica_link("https://youtu.be/dQw4w9WgXcQ") == "https://youtu.be/dQw4w9WgXcQ"


def test_mediul_nodului_nu_atinge_studio(tmp_path, monkeypatch):
    for k in ("CLIPBOT_DATA", "CLIPBOT_CONFIG_EXTRA", "CLIPBOT_GEMINI", "AURA_NOD_GEMINI", "GEMINI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    nm.pregateste_mediul(tmp_path / "nod")
    import os
    assert os.environ["CLIPBOT_DATA"] == str(tmp_path / "nod")
    assert os.environ["CLIPBOT_GEMINI"] == "0"          # Gemini doar dacă e pornit explicit
    from clipbot.comun import config
    assert config()["subtitrari"]["pe_video"] is True   # clienții primesc subtitrări arse
    monkeypatch.delenv("CLIPBOT_CONFIG_EXTRA")
    assert config()["subtitrari"]["pe_video"] is False  # Studio: neschimbat


def test_anularea_opreste_procesul_copil(tmp_path, monkeypatch):
    """Clientul anulează cât copilul lucrează: copilul (și ce a pornit el) e oprit pe loc."""
    import threading
    import time
    script = tmp_path / "copil.py"
    script.write_text("import json, time\nprint('@@NOD ' + json.dumps({'mid': 'm1'}), flush=True)\n"
                      "time.sleep(60)\n", encoding="utf-8")
    monkeypatch.setattr(nm, "comanda_pipeline", lambda param: [sys.executable, str(script)])
    ex = nm.Executie(type("S", (), {"progres": lambda *a: 409})(), "L1")
    threading.Timer(0.5, lambda: ex.trimite(fortat=True)).start()
    t = time.monotonic()
    with pytest.raises(nm.Anulata):
        nm.ruleaza_pipeline(ex, {})
    assert time.monotonic() - t < 10 and ex.proc.poll() is not None


def test_motivul_arata_doar_plusurile():
    m = ("Bârfă pe tot clipul + final natural, idee încheiată + schimbă subiectul pe parcurs + "
         "subiectul continuă după final + se termină cu poantă/reacție + ritm până la final")
    assert nm.motiv_pentru_client(m) == ("Bârfă pe tot clipul + final natural, idee încheiată + "
                                         "se termină cu poantă/reacție")
    assert nm.motiv_pentru_client("schimbă subiectul pe parcurs") == ""
    assert nm.motiv_pentru_client("") == ""
