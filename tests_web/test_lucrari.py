"""Fluxul complet prin HTTP: client -> coadă -> nod -> minute -> clipuri -> descărcare."""
import time

from tests_web.conftest import client_nou, logheaza
from web import credite, lucrari

MP4 = b"\x00\x00\x00\x18ftypmp42" + b"0" * 4096


def _lucrare(client, link="https://www.youtube.com/watch?v=abc", **extra):
    return client.post("/api/lucrari", json={"link": link, "clipuri": 3, "durata": "medii", **extra})


def _sold(baza, uid=1):
    with baza.citire() as c:
        return credite.sold(c, uid)["total"]


def test_flux_complet_cu_paywall_si_plata(client, setari, nod, baza, stripe_sim):
    logheaza(client, setari)
    lid = _lucrare(client).json()["id"]
    c_nod = client_nou(client.app)
    job = c_nod.post("/nod/revendica", headers=nod).json()["lucrare"]
    assert job["id"] == lid and job["durata_secunde"] == "30-90" and job["filigran"] == 1
    # episod de 95 min, utilizatorul are 60 gratuite -> așteaptă minute, nimic consumat
    r = c_nod.post(f"/nod/lucrari/{lid}/durata", json={"secunde": 95 * 60 - 10, "titlu": "Ep. 12"}, headers=nod)
    assert r.status_code == 402 and r.json()["necesare"] == 95
    assert _sold(baza) == 60
    pag = client.get(f"/lucrare/{lid}").text
    assert "Mai ai nevoie de minute" in pag and 'value="pachet" checked' in pag
    # emailul care aduce clientul înapoi
    assert "Mai ai nevoie de minute" in (setari.date / "emailuri.log").read_text(encoding="utf-8")
    # plătește pachetul -> lucrarea intră singură în coadă
    client.post("/api/plata", json={"plan": "pachet", "acord": True})
    sid = list(stripe_sim.sesiuni)[-1]
    stripe_sim.plateste(sid)
    assert "au pornit din nou" in client.get(f"/plata/gata?sesiune={sid}").text
    assert client.get(f"/api/lucrari/{lid}").json()["stare"] == "in_coada"
    job = c_nod.post("/nod/revendica", headers=nod).json()["lucrare"]
    assert job["id"] == lid and job["filigran"] == 0      # a plătit: clipurile ies fără filigran
    assert c_nod.post(f"/nod/lucrari/{lid}/durata", json={"secunde": 95 * 60 - 10}, headers=nod).json()["ok"]
    assert _sold(baza) == 180 - 95
    assert c_nod.post(f"/nod/lucrari/{lid}/progres", json={"pct": 50, "mesaj": "Randez"}, headers=nod).status_code == 200
    for n in (1, 2):
        assert c_nod.put(f"/nod/lucrari/{lid}/clipuri/{n}", content=MP4, headers=nod).status_code == 200
    meta = [{"numar": 1, "titlu": "Momentul cu </script><b>", "descriere": "Rând\n#fyp", "scor": 81, "durata": 47.2},
            {"numar": 2, "titlu": "Al doilea", "scor": 90, "durata": 61}]
    assert c_nod.post(f"/nod/lucrari/{lid}/gata", json={"clipuri": meta}, headers=nod).status_code == 200
    d = client.get(f"/api/lucrari/{lid}").json()
    assert d["stare"] == "gata" and [c["numar"] for c in d["clipuri_gata"]] == [2, 1]
    pag = client.get(f"/lucrare/{lid}").text
    assert "</script><b>" not in pag.split('id="date-lucrare">')[1].split("</script>")[0]
    assert "&lt;/script&gt;" in pag
    # descărcare cu Range (derulare pe telefon)
    r = client.get(f"/clip/{lid}/1.mp4", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and len(r.content) == 100
    assert "attachment" in client.get(f"/clip/{lid}/1.mp4?descarca=1").headers["content-disposition"]
    # alt utilizator nu vede nimic
    altul = client_nou(client.app)
    logheaza(altul, setari, "altul@exemplu.ro")
    assert altul.get(f"/clip/{lid}/1.mp4").status_code == 404
    assert altul.get(f"/api/lucrari/{lid}").status_code == 404
    assert altul.get(f"/lucrare/{lid}").status_code == 404


def test_clientii_platitori_trec_inaintea_celor_gratuiti(client, setari, nod, baza, stripe_sim):
    gratuit = client_nou(client.app)
    logheaza(gratuit, setari, "gratuit@exemplu.ro")
    lid_gratuit = _lucrare(gratuit).json()["id"]
    logheaza(client, setari, "pro@exemplu.ro")
    client.post("/api/plata", json={"plan": "pro", "acord": True})
    stripe_sim.plateste(list(stripe_sim.sesiuni)[-1])
    client.get(f"/plata/gata?sesiune={list(stripe_sim.sesiuni)[-1]}")
    lid_pro = _lucrare(client).json()["id"]
    c_nod = client_nou(client.app)
    primul = c_nod.post("/nod/revendica", headers=nod).json()["lucrare"]
    al_doilea = c_nod.post("/nod/revendica", headers=nod).json()["lucrare"]
    assert (primul["id"], primul["filigran"]) == (lid_pro, 0)
    assert (al_doilea["id"], al_doilea["filigran"]) == (lid_gratuit, 1)


def test_esecul_da_minutele_inapoi(client, setari, nod, baza):
    logheaza(client, setari)
    lid = _lucrare(client).json()["id"]
    c_nod = client_nou(client.app)
    c_nod.post("/nod/revendica", headers=nod)
    c_nod.post(f"/nod/lucrari/{lid}/durata", json={"secunde": 1800}, headers=nod)
    assert _sold(baza) == 30
    c_nod.put(f"/nod/lucrari/{lid}/clipuri/1", content=MP4, headers=nod)
    c_nod.post(f"/nod/lucrari/{lid}/esec", json={"mesaj": "Videoul e privat."}, headers=nod)
    d = client.get(f"/api/lucrari/{lid}").json()
    assert d["stare"] == "esuat" and "30 min" in d["mesaj"] and d["clipuri_gata"] == []
    assert _sold(baza) == 60


def test_anularea_da_minutele_inapoi_si_opreste_nodul(client, setari, nod, baza):
    logheaza(client, setari)
    lid = _lucrare(client).json()["id"]
    c_nod = client_nou(client.app)
    c_nod.post("/nod/revendica", headers=nod)
    c_nod.post(f"/nod/lucrari/{lid}/durata", json={"secunde": 600}, headers=nod)
    assert client.post(f"/api/lucrari/{lid}/anuleaza", json={}).status_code == 200
    assert _sold(baza) == 60
    assert c_nod.post(f"/nod/lucrari/{lid}/progres", json={"pct": 60}, headers=nod).status_code == 409


def test_nod_cazut_lucrarea_revine_apoi_esueaza(client, setari, nod, baza):
    logheaza(client, setari)
    lid = _lucrare(client).json()["id"]
    c_nod = client_nou(client.app)
    c_nod.post("/nod/revendica", headers=nod)
    c_nod.post(f"/nod/lucrari/{lid}/durata", json={"secunde": 600}, headers=nod)
    for _ in range(2):
        with baza.tranzactie() as c:
            c.execute("UPDATE lucrari SET lease=? WHERE id=?", (time.time() - 1, lid))
        rev = c_nod.post("/nod/revendica", headers=nod).json()["lucrare"]
        if rev:
            assert rev["id"] == lid
    with baza.tranzactie() as c:
        c.execute("UPDATE lucrari SET lease=? WHERE id=?", (time.time() - 1, lid))
    assert c_nod.post("/nod/revendica", headers=nod).json()["lucrare"] is None
    assert client.get(f"/api/lucrari/{lid}").json()["stare"] == "esuat"
    assert _sold(baza) == 60


def test_token_de_nod_gresit(client):
    assert client.post("/nod/revendica", headers={"Authorization": "Bearer nod_fals"}).status_code == 401


def test_alt_nod_nu_poate_atinge_lucrarea(client, setari, nod, baza):
    logheaza(client, setari)
    lid = _lucrare(client).json()["id"]
    client_nou(client.app).post("/nod/revendica", headers=nod)
    altul = {"Authorization": "Bearer " + lucrari.nod_nou(baza, "alt-pc")}
    assert client.post(f"/nod/lucrari/{lid}/durata", json={"secunde": 60}, headers=altul).status_code == 409


def test_gratuit_o_singura_lucrare_activa_si_paywall_fara_minute(client, setari, baza):
    logheaza(client, setari)
    assert _lucrare(client).status_code == 200
    assert _lucrare(client).status_code == 429
    with baza.tranzactie() as c:
        c.execute("UPDATE lucrari SET stare='gata'")
        credite.rezerva(c, 1, 60, "golire")
    r = _lucrare(client)
    assert r.status_code == 402 and r.json()["paywall"] is True


def test_validari_lucrare(client, setari):
    logheaza(client, setari)
    assert _lucrare(client, link="http://127.0.0.1/admin").status_code == 400
    assert client.post("/api/lucrari", json={"link": "https://youtu.be/x", "clipuri": 50,
                                             "durata": "medii"}).status_code == 400
    assert client.post("/api/lucrari", json={"fisier": "../../etc/passwd"}).status_code == 400
    assert client.post("/api/lucrari", json={}).status_code == 400


def test_fisier_incarcat_ajunge_la_nod_si_se_sterge_dupa(client, setari, nod):
    logheaza(client, setari)
    fid = client.put("/api/incarca?nume=episod.mp4", content=MP4).json()["fisier"]
    lid = client.post("/api/lucrari", json={"fisier": fid, "nume_fisier": "episod.mp4", "clipuri": 3,
                                            "durata": "scurte"}).json()["id"]
    c_nod = client_nou(client.app)
    job = c_nod.post("/nod/revendica", headers=nod).json()["lucrare"]
    assert job["sursa_tip"] == "fisier"
    assert c_nod.get(f"/nod/lucrari/{lid}/sursa", headers=nod).content == MP4
    c_nod.post(f"/nod/lucrari/{lid}/durata", json={"secunde": 120}, headers=nod)
    c_nod.put(f"/nod/lucrari/{lid}/clipuri/1", content=MP4, headers=nod)
    c_nod.post(f"/nod/lucrari/{lid}/gata", json={"clipuri": [{"numar": 1}]}, headers=nod)
    assert not list((setari.date / "incarcari").glob(f"*/{fid}"))


def test_curatenia_dupa_30_de_zile(client, setari, nod, baza):
    from web import curatenie
    logheaza(client, setari)
    lid = _lucrare(client).json()["id"]
    c_nod = client_nou(client.app)
    c_nod.post("/nod/revendica", headers=nod)
    c_nod.post(f"/nod/lucrari/{lid}/durata", json={"secunde": 120}, headers=nod)
    c_nod.put(f"/nod/lucrari/{lid}/clipuri/1", content=MP4, headers=nod)
    c_nod.post(f"/nod/lucrari/{lid}/gata", json={"clipuri": [{"numar": 1}]}, headers=nod)
    assert curatenie.curata(baza, setari)["lucrari"] == 0
    with baza.tranzactie() as c:
        c.execute("UPDATE lucrari SET actualizat=?", (time.time() - 31 * 86400,))
    assert curatenie.curata(baza, setari)["lucrari"] == 1
    assert not (setari.date / "clipuri" / lid).exists()
    assert client.get(f"/api/lucrari/{lid}").json()["clipuri_gata"] == []


def test_mesajul_spune_cand_ies_mai_putine_clipuri_decat_cerute():
    assert lucrari.mesaj_gata(3, 3) == "3 clipuri gata de postat."
    assert lucrari.mesaj_gata(1, 1) == "1 clip gata de postat."
    m = lucrari.mesaj_gata(1, 5)
    assert m.startswith("1 clip din 5 cerute") and "mai scurte" in m
