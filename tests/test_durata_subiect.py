"""Durata clipurilor: intervalul cerut in Studio (ex. 60-200) se respecta, iar clipul se termina
cand se termina subiectul, nu la prima fraza dupa minim (clipurile ieseau toate ~70 s)."""
import json

import pytest

from clipbot import liber
from clipbot.comun import config
from clipbot.editor import proces, selectie
from clipbot.studio import server

SUBIECTE = {
    "masina": ["Frate, mașina mea nouă s-a stricat pe autostradă aseară.",
               "Am sunat la service și mi-au zis că motorul e terminat.",
               "Mașina avea doar trei luni, frate, și motorul a cedat.",
               "Service-ul vrea bani pentru motor, deși mașina e în garanție.",
               "Am stat pe autostradă două ore lângă mașină, așteptând tractarea.",
               "Omul de la tractare a râs când a văzut mașina!"],
    "mancare": ["Soacra mea a gătit sarmale și a pus prea multă sare.",
                "Toată familia a mâncat sarmalele și nimeni n-a zis nimic.",
                "Eu am zis că sarmalele sunt sărate și s-a supărat soacra.",
                "Rețeta de sarmale e de la bunica ei, deci nu se discută.",
                "Acum soacra nu mai gătește sarmale pentru mine, doar pentru frații mei.",
                "Mâncarea ei e bună, dar sarea a fost prea multă!"],
    "vacanta": ["Am fost în vacanță în Grecia, pe insula Mykonos.",
                "Plaja din Mykonos era plină de turiști și muzică.",
                "Hotelul din Grecia costa enorm pentru o cameră mică.",
                "Pe plajă am cunoscut niște turiști din Germania.",
                "Vacanța în Grecia a fost scumpă, dar merita fiecare euro.",
                "La final am pierdut avionul spre casă din Mykonos!"],
}


def _transcriere(ordine):
    """Cuvinte cu timpi pentru subiectele date pe rand; intoarce (cuvinte, granite)."""
    cuv, t, granite = [], 0.0, []
    for nume, n_fraze in ordine:
        for k in range(n_fraze):
            for w in SUBIECTE[nume][k % 6].split():
                cuv.append({"s": t, "e": t + 0.3, "t": w, "p": 0.95})
                t += 0.38
            t += 0.5
        granite.append(t - 0.5)
    return cuv, granite


def _cfg(dmin, dmax):
    return proces._cfg_selectie(config(), {"platforma": "liber", "durata_min": dmin,
                                           "durata_max": dmax})


@pytest.mark.parametrize("text,asteptat", [
    ("60-200", (60, 200)), ("60 - 200", (60, 200)), ("60–200", (60, 200)), ("60—200", (60, 200)),
    ("60-200s", (60, 200)), ("60-200 sec", (60, 200)), ("60 200", (60, 200)),
    ("60 la 200", (60, 200)), ("1-3 min", (60, 180)), ("", (None, None)), (None, (None, None)),
])
def test_interval_accepta_variantele_scrise_de_om(text, asteptat):
    assert liber.interval(text) == asteptat


@pytest.mark.parametrize("text", ["200-60", "abc", "60"])
def test_interval_respinge_ce_nu_e_durata(text):
    with pytest.raises(ValueError):
        liber.interval(text)


def test_campania_nu_mai_e_taiata_la_maximul_din_config():
    s = proces._cfg_selectie(config(), {"platforma": "farmos", "durata_min": 60, "durata_max": 200})
    assert s["durata_min"] == 62 and s["durata_max"] == 197
    assert s["interval_utilizator"]


def test_durata_se_salveaza_pe_proiectul_existent(tmp_path, monkeypatch):
    monkeypatch.setattr(server.store, "MISIUNI", tmp_path)
    (tmp_path / "p1").mkdir()
    cale = tmp_path / "p1" / "mission.json"
    cale.write_text(json.dumps({"id": "p1", "durata_min": 20, "durata_max": 55}), encoding="utf-8")
    server._seteaza_durata("p1", "60—200 s")
    m = json.loads(cale.read_text(encoding="utf-8"))
    assert (m["durata_min"], m["durata_max"]) == (60, 200)


def test_continuitate_subiect_vede_cand_se_schimba_discutia():
    cuv, granite = _transcriere([("masina", 14), ("mancare", 14)])
    lex = selectie._lex({"limba": "ro"})[1]
    acelasi = selectie.continuitate_subiect(cuv, granite[0] / 2, lex)
    schimbat = selectie.continuitate_subiect(cuv, granite[0], lex)
    assert acelasi >= selectie.SUBIECT_CONTINUA
    assert schimbat <= selectie.SUBIECT_SCHIMBAT


def test_clipul_se_termina_odata_cu_subiectul_nu_la_minim():
    # subiect de ~120 s urmat de altul: cu 60-200 clipul trebuie sa ia tot subiectul
    cuv, granite = _transcriere([("mancare", 26), ("vacanta", 14)])
    c = selectie.alege(cuv, _cfg(60, 200), 1)[0]
    assert c["durata"] > 90, c["durata"]
    assert abs(c["end"] - granite[0]) < 1.0, (c["end"], granite)


def test_momentul_ai_scurt_se_lungeste_pana_la_finalul_subiectului():
    cuv, granite = _transcriere([("masina", 8), ("mancare", 30), ("vacanta", 10)])
    inceput = granite[0] + 2
    preferat = (inceput + 25, inceput + 95)        # AI-ul a propus 70 s din mijlocul subiectului
    c = selectie.alege(cuv, _cfg(60, 200), 1, preferat=preferat)[0]
    assert c["start"] <= preferat[0] and c["end"] >= preferat[1]
    assert abs(c["end"] - granite[1]) < 1.0, (c["end"], granite)


def test_un_clip_nu_amesteca_doua_subiecte():
    cuv, granite = _transcriere([("vacanta", 18), ("masina", 18), ("mancare", 6)])
    c = selectie.alege(cuv, _cfg(60, 200), 1)[0]
    assert not (c["start"] < granite[0] - 5 and c["end"] > granite[0] + 5), (c["start"], c["end"])
