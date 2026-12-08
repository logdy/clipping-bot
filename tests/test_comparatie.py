"""Comparatia oarba: amestecarea ascunde fluxul pana la dezvaluire, scorul se calculeaza corect,
fluxul vechi ruleaza fara Gemini, iar cheia nu ajunge in fisierele comparatiei."""
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from clipbot import comparatie
from clipbot.editor import gemini


def _misiune(folder, flux, n):
    out = folder / flux / "missions" / "link-x" / "output"
    out.mkdir(parents=True)
    recs = {}
    for i in range(1, n + 1):
        (out / f"clip_{i:02}.mp4").write_bytes(f"{flux}{i}".encode())
        recs[str(i)] = {"descriere": f"desc {flux} {i}\nCe ziceți?", "scor_wow": 70, "durata": 30}
    (out / "clipuri.json").write_text(json.dumps(recs), encoding="utf-8")


@pytest.fixture
def server(tmp_path):
    _misiune(tmp_path, "vechi", 3)
    _misiune(tmp_path, "nou", 3)
    toate = comparatie.amesteca(tmp_path, seed=1)
    comparatie.Handler.folder = tmp_path
    srv = ThreadingHTTPServer(("127.0.0.1", 0), comparatie.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", toate
    srv.shutdown()


def _get(url):
    with urllib.request.urlopen(url) as r:
        return json.loads(r.read())


def _post(url, date):
    req = urllib.request.Request(url, json.dumps(date).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_sase_clipuri_amestecate_fara_flux_vizibil(server):
    url, toate = server
    assert [c["litera"] for c in toate] == list("ABCDEF")
    assert sorted(c["flux"] for c in toate) == ["nou"] * 3 + ["vechi"] * 3
    r = _get(url + "/api/clipuri")
    assert all("flux" not in c and "scor_wow" not in c for c in r["clipuri"])
    assert r["scor"] is None
    with urllib.request.urlopen(url + "/video/A") as v:
        assert v.read() in {f"{f}{i}".encode() for f in ("vechi", "nou") for i in (1, 2, 3)}


def test_scorul_apare_doar_dupa_ce_marchezi_tot(server):
    url, toate = server
    cod, r = _post(url + "/api/raspunsuri", {"posta": {"A": True}, "favorit": "A", "dezvaluit": True})
    assert cod == 400
    posta = {c["litera"]: c["flux"] == "nou" for c in toate}           # toate cele noi: da
    fav = next(c["litera"] for c in toate if c["flux"] == "nou")
    cod, _ = _post(url + "/api/raspunsuri", {"posta": posta, "favorit": fav, "dezvaluit": True})
    assert cod == 200
    r = _get(url + "/api/clipuri")
    assert r["scor"]["nou"]["as_posta"] == 3 and r["scor"]["vechi"]["as_posta"] == 0
    assert r["scor"]["favorit"] == "nou" and "nou" in r["scor"]["verdict"]
    assert all("flux" in c for c in r["clipuri"])


def test_fluxul_vechi_fara_gemini_si_cheia_doar_in_procesul_nou(tmp_path, monkeypatch):
    apeluri = []
    monkeypatch.setattr(gemini, "cheie", lambda: "AIzaFAKE_cheie_de_test_1234567890")
    monkeypatch.setattr(comparatie.subprocess, "run",
                        lambda cmd, env: apeluri.append(env) or type("R", (), {"returncode": 0}))
    comparatie._ruleaza_flux("vechi", tmp_path, ["x"])
    comparatie._ruleaza_flux("nou", tmp_path, ["x"])
    assert apeluri[0]["CLIPBOT_GEMINI"] == "0" and "nou" not in apeluri[0]["CLIPBOT_DATA"]
    assert apeluri[1].get("CLIPBOT_GEMINI") is None and apeluri[1]["CLIPBOT_DATA"].endswith("nou")
    assert not any("AIzaFAKE" in f.read_text(errors="ignore") for f in tmp_path.rglob("*") if f.is_file())


def test_variabila_opreste_gemini(monkeypatch):
    monkeypatch.setenv("CLIPBOT_GEMINI", "0")
    assert gemini.setari()["activ"] is False and not gemini.disponibil()
