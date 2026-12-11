"""Registrul de minute: idempotență, ordinea de consum, curse între cereri simultane."""
import threading

from web import credite
from web.db import Baza


def _utilizator(baza, email="a@b.ro") -> int:
    with baza.tranzactie() as c:
        return c.execute("INSERT INTO utilizatori(email, creat) VALUES (?, 0)", (email,)).lastrowid


def test_aceeasi_cheie_nu_se_scrie_de_doua_ori(tmp_path):
    baza = Baza(tmp_path / "a.db")
    uid = _utilizator(baza)
    with baza.tranzactie() as c:
        assert credite.adauga(c, uid, "pachet", 120, "cumparare", "cumparare:cs_1")
        assert not credite.adauga(c, uid, "pachet", 120, "cumparare", "cumparare:cs_1")
        assert credite.sold(c, uid)["total"] == 120


def test_abonamentul_se_consuma_primul_si_eliberarea_da_inapoi_exact(tmp_path):
    baza = Baza(tmp_path / "a.db")
    uid = _utilizator(baza)
    with baza.tranzactie() as c:
        credite.adauga(c, uid, "pachet", 100, "cumparare", "k1")
        credite.reinnoieste_abonament(c, uid, 30, "in_1")
        assert credite.rezerva(c, uid, 50, "L1")
        s = credite.sold(c, uid)
        assert (s["abonament"], s["pachet"]) == (0, 80)
        assert credite.rezerva(c, uid, 50, "L1")          # a doua oară: nimic în plus
        assert credite.sold(c, uid)["total"] == 80
        assert credite.elibereaza(c, "L1") == 50
        assert credite.elibereaza(c, "L1") == 0           # a doua eliberare nu mai dă
        s = credite.sold(c, uid)
        assert (s["abonament"], s["pachet"]) == (30, 100)


def test_sold_insuficient_nu_rezerva_nimic(tmp_path):
    baza = Baza(tmp_path / "a.db")
    uid = _utilizator(baza)
    with baza.tranzactie() as c:
        credite.adauga(c, uid, "pachet", 10, "gratuit", "g")
        assert not credite.rezerva(c, uid, 11, "L1")
        assert credite.sold(c, uid)["total"] == 10


def test_reinnoirea_expira_ramasul_si_e_idempotenta(tmp_path):
    baza = Baza(tmp_path / "a.db")
    uid = _utilizator(baza)
    with baza.tranzactie() as c:
        credite.reinnoieste_abonament(c, uid, 300, "in_1")
        credite.rezerva(c, uid, 100, "L1")
        assert credite.reinnoieste_abonament(c, uid, 300, "in_2")
        assert not credite.reinnoieste_abonament(c, uid, 300, "in_2")
        assert credite.sold(c, uid)["abonament"] == 300


def test_cheltuieli_simultane_nu_trec_de_sold(tmp_path):
    """40 de fire încearcă să rezerve câte 10 minute dintr-un sold de 100: exact 10 reușesc."""
    baza = Baza(tmp_path / "a.db")
    uid = _utilizator(baza)
    with baza.tranzactie() as c:
        credite.adauga(c, uid, "pachet", 100, "cumparare", "k")
    reusite, start = [], threading.Barrier(40)

    def incearca(i):
        start.wait()
        with baza.tranzactie() as c:
            if credite.rezerva(c, uid, 10, f"L{i}"):
                reusite.append(i)

    fire = [threading.Thread(target=incearca, args=(i,)) for i in range(40)]
    for f in fire:
        f.start()
    for f in fire:
        f.join()
    with baza.citire() as c:
        assert len(reusite) == 10
        assert credite.sold(c, uid)["total"] == 0


def test_aceeasi_plata_livrata_simultan_o_singura_data(tmp_path):
    baza = Baza(tmp_path / "a.db")
    uid = _utilizator(baza)
    start = threading.Barrier(20)

    def livreaza():
        start.wait()
        with baza.tranzactie() as c:
            credite.adauga(c, uid, "pachet", 120, "cumparare", "cumparare:cs_x")

    fire = [threading.Thread(target=livreaza) for _ in range(20)]
    for f in fire:
        f.start()
    for f in fire:
        f.join()
    with baza.citire() as c:
        assert credite.sold(c, uid)["total"] == 120


def test_minute_pentru():
    assert credite.minute_pentru(0) == 1
    assert credite.minute_pentru(60) == 1
    assert credite.minute_pentru(60.5) == 2
    assert credite.minute_pentru(3500) == 59


def test_copia_bazei_e_consistenta_si_pastreaza_ultimele(tmp_path):
    import sqlite3

    from web.db import Baza
    baza = Baza(tmp_path / "aura.db")
    with baza.tranzactie() as c:
        c.execute("INSERT INTO utilizatori(email, creat) VALUES ('x@exemplu.ro', 1)")
    folder = tmp_path / "copii"
    for z in range(1, 17):                       # copii vechi, de la zile diferite
        (folder / f"aura-2026-01-{z:02}.db").parent.mkdir(exist_ok=True)
        (folder / f"aura-2026-01-{z:02}.db").write_bytes(b"")
    dest = baza.copie(folder, pastreaza=14)
    assert len(list(folder.glob("aura-*.db"))) == 14 and dest.exists()
    with sqlite3.connect(dest) as c:
        assert c.execute("SELECT email FROM utilizatori").fetchall() == [("x@exemplu.ro",)]
