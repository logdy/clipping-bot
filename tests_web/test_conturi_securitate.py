"""Logarea cu cod, limitele, CSRF, antetele, linkurile interzise, accesul la fișierele altora."""
import pytest

from tests_web.conftest import URL, client_nou, logheaza, ultimul_cod
from web import securitate


def test_cont_nou_primeste_minutele_gratuite_o_singura_data(client, setari):
    assert logheaza(client, setari)["nou"] is True
    assert "60 min" in client.get("/panou").text
    c2 = client_nou(client.app)
    assert logheaza(c2, setari)["nou"] is False
    assert "60 min" in c2.get("/panou").text


def test_cod_gresit_de_5_ori_blocheaza_codul(client, setari):
    client.post("/api/cod", json={"email": "x@exemplu.ro"})
    cod = ultimul_cod(setari, "x@exemplu.ro")
    gresit = "000000" if cod != "000000" else "111111"
    for _ in range(5):
        assert client.post("/api/intra", json={"email": "x@exemplu.ro", "cod": gresit}).status_code == 400
    r = client.post("/api/intra", json={"email": "x@exemplu.ro", "cod": cod})
    assert r.status_code == 400 and "expirat" in r.json()["eroare"]


def test_limita_de_coduri_pe_email(client):
    for _ in range(5):
        assert client.post("/api/cod", json={"email": "y@exemplu.ro"}).status_code == 200
    assert client.post("/api/cod", json={"email": "y@exemplu.ro"}).status_code == 429


def test_email_invalid(client):
    assert client.post("/api/cod", json={"email": "nu-e-email"}).status_code == 400


def test_iesirea_sterge_sesiunea(client, setari):
    logheaza(client, setari)
    client.post("/api/iesi", json={})
    assert client.get("/panou", follow_redirects=False).status_code == 303


@pytest.mark.parametrize("antete,asteptat", [
    ({"Origin": "https://site-strain.example"}, 403),
    ({"Origin": "null"}, 403),
    ({}, 403),                                           # fără Origin și fără Referer
    ({"Referer": "https://site-strain.example/x"}, 403),
    ({"Referer": f"{URL}/intra"}, 200),
    ({"Origin": URL}, 200),
])
def test_csrf_origine(app, antete, asteptat):
    from fastapi.testclient import TestClient
    c = TestClient(app, base_url=URL)
    r = c.post("/api/cod", json={"email": "z@exemplu.ro"}, headers=antete)
    assert r.status_code == asteptat


def test_webhook_si_nodurile_nu_cer_origine(app):
    from fastapi.testclient import TestClient
    c = TestClient(app, base_url=URL)
    assert c.post("/stripe/webhook", content=b"{}").status_code == 400     # semnătură, nu CSRF
    assert c.post("/nod/revendica").status_code == 401                     # token, nu CSRF


def test_antete_de_securitate(client):
    r = client.get("/")
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert client.get("/static/stil.css").headers["cache-control"].startswith("public")


@pytest.mark.parametrize("link", [
    "http://localhost/x", "http://127.0.0.1/", "http://10.0.0.5/v.mp4", "http://192.168.1.1/",
    "http://169.254.169.254/latest/meta-data/", "http://[::1]/", "http://[::ffff:127.0.0.1]/",
    "https://user:parola@youtube.com/watch?v=1", "https://youtube.com:8080/", "file:///etc/passwd",
    "javascript:alert(1)", "ftp://exemplu.ro/v.mp4", "http://router.lan/", "http://intranet/",
])
def test_linkuri_interzise(link):
    with pytest.raises(securitate.LinkInvalid):
        securitate.valideaza_link(link)


def test_linkuri_bune():
    for link in ["https://www.youtube.com/watch?v=dQw4w9WgXcQ", "https://youtu.be/abc",
                 "https://www.tiktok.com/@a/video/1", "https://kick.com/x/videos/1"]:
        assert securitate.valideaza_link(link) == link


def test_dns_spre_adresa_interna_e_refuzat(monkeypatch):
    monkeypatch.setattr(securitate.socket, "getaddrinfo",
                        lambda *a, **k: [(0, 0, 0, "", ("192.168.0.10", 0))])
    with pytest.raises(securitate.LinkInvalid):
        securitate.valideaza_link("https://pare-public.example.com/v", rezolva_dns=True)


def test_incarcarea_nu_poate_iesi_din_folder(client, setari):
    logheaza(client, setari)
    r = client.put("/api/incarca?nume=../../../etc/x.mp4", content=b"0" * 2048)
    assert r.status_code == 200
    fid = r.json()["fisier"]
    assert "/" not in fid and ".." not in fid
    assert list((setari.date / "incarcari").glob(f"*/{fid}"))


def test_incarcare_format_refuzat(client, setari):
    logheaza(client, setari)
    assert client.put("/api/incarca?nume=x.exe", content=b"MZ").status_code == 415


def test_urm_dupa_logare_nu_duce_pe_alt_site(client, setari):
    client.post("/api/cod", json={"email": "r@exemplu.ro"})
    r = client.post("/api/intra", json={"email": "r@exemplu.ro", "cod": ultimul_cod(setari, "r@exemplu.ro"),
                                        "urm": "//site-strain.example"})
    assert r.json()["urm"] == "/panou"


def test_palnia_de_admin_doar_pentru_emailurile_din_setari(setari, stripe_sim):
    import dataclasses

    from web.app import creeaza
    app = creeaza(dataclasses.replace(setari, admini=frozenset({"sef@exemplu.ro"})), stripe_cl=stripe_sim)
    anonim = client_nou(app)
    assert anonim.get("/admin/palnie").status_code == 404
    ana = client_nou(app)
    logheaza(ana, setari)
    assert ana.get("/admin/palnie").status_code == 404
    sef = client_nou(app)
    logheaza(sef, setari, "sef@exemplu.ro")
    r = sef.get("/admin/palnie")
    assert r.status_code == 200 and "noindex" in r.text and "GB liberi din" in r.text


def test_codul_nu_apare_niciodata_in_raspuns_pe_site_ul_normal(client, monkeypatch):
    r = client.post("/api/cod", json={"email": "ana@exemplu.ro"})
    assert r.status_code == 200 and r.json() == {"ok": True}
    # previzualizarea nu se poate porni din variabile de mediu (deci nici pe server, din greșeală)
    from web import setari as modul_setari
    for nume in ("AURA_PREVIZUALIZARE", "PREVIZUALIZARE", "AURA_MOD"):
        monkeypatch.setenv(nume, "1")
    assert modul_setari.din_mediu().previzualizare is False


def test_in_previzualizare_codul_apare_pe_ecran_si_merge(setari, stripe_sim):
    import dataclasses

    from web.app import creeaza
    app = creeaza(dataclasses.replace(setari, previzualizare=True), stripe_cl=stripe_sim)
    c = client_nou(app)
    cod = c.post("/api/cod", json={"email": "ana@exemplu.ro"}).json()["cod"]
    assert cod == ultimul_cod(setari, "ana@exemplu.ro")
    assert c.post("/api/intra", json={"email": "ana@exemplu.ro", "cod": cod}).status_code == 200
    assert "plățile sunt simulate" in c.get("/panou").text
