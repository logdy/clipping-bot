"""Acoperirea intregului episod + clasament final inainte de randare + finalul judecat separat."""
import unittest
from unittest import mock
from clipbot.editor import analiza_wow, llm, proces, retentie, selectie


def _cuv(seg):
    out = []
    for a, b, t in seg:
        w = t.split()
        pas = (b - a) / len(w)
        out += [{"s": a + i * pas, "e": a + (i + 1) * pas, "t": x} for i, x in enumerate(w)]
    return out


def test_ai_citeste_toate_partile_si_la_emisiuni_foarte_lungi():
    for ore in (1, 3, 6):
        cuv = [{"s": i * 3.0, "e": i * 3.0 + 2.5, "t": f"Fraza{i}."} for i in range(ore * 1200)]
        fr = selectie.fraze(cuv)
        acoperit = set()
        for a, b in llm.bucati_transcript(cuv, fr, 7, serie_audio=[0.0] * (ore * 3600)):
            acoperit.update(range(a, b + 1))
        assert len(acoperit) == len(fr)


def _scan_cu_moment_la(t0: float, t1: float):
    plat = "Apoi am mers acasă și am pus masa de seară.".split()
    tare = "Doamne, te-ai sărutat cu el aseară? Da, frate, pe bune! Ești o mincinoasă!".split()
    cuv = []
    for i in range(900):    # 6 minute de vorbire
        t = i * 0.4
        lista = tare if t0 <= t < t1 else plat
        cuv.append({"s": t, "e": t + 0.3, "t": lista[i % len(lista)]})
    return {"durata": 360.0, "cuvinte": cuv, "heatmap": [], "energie": [], "vizual": []}


def test_regulile_nu_mai_sar_inceputul_si_finalul():
    cfg = {"durata_min": 20, "durata_max": 40, "durata_tinta": 30, "limba": "ro",
           "tema": "general", "exclude": []}
    for t0, t1 in ((0, 50), (310, 360)):     # cel mai bun moment: primele / ultimele 50 s
        sec = selectie.alege_sectiuni(_scan_cu_moment_la(t0, t1), 1, cfg=cfg, margine=0)
        assert sec and abs(sec[0]["start"] - t0) <= 10, (t0, sec[0]["start"])


def test_numele_sunt_indiciu_nu_puncte_de_barfa():
    cu_nume = retentie.analizeaza(_cuv([(0, 4, "Am mers cu Andrei, Mihai și Ioana la mare.")]))
    fara = retentie.analizeaza(_cuv([(0, 4, "Am mers cu ei toți împreună la mare.")]))
    assert cu_nume["nume"] >= 3 and "barfa" not in cu_nume["categorii"]
    assert cu_nume["continut"] == fara["continut"]


def test_finalul_care_raspunde_si_are_poanta_bate_finalul_in_aer():
    raspuns = retentie.evalueaza_final(_cuv([
        (0, 3, "Recunoaște, te-ai sărutat cu el aseară?"), (3, 8, "Da, m-am sărutat cu el."),
        (8, 12, "Doamne, ce rușine!")]), retentie.CATEGORII_RO)
    in_aer = retentie.evalueaza_final(_cuv([
        (0, 3, "Recunoaște, te-ai sărutat cu el aseară?"), (3, 8, "Hai să mergem la masă acum."),
        (8, 12, "Tu ce mai faci")]), retentie.CATEGORII_RO)
    assert raspuns["scor"] >= 80 and in_aer["scor"] <= 35
    # cuvinte "gustoase" la final nu mai inseamna singure final puternic
    doar_cuvinte = retentie.evalueaza_final(_cuv([
        (0, 3, "Ce-ai vorbit cu ea?"), (3, 8, "Mâncăm ceva acum"), (8, 12, "dramă bârfă sexy")]),
        retentie.CATEGORII_RO)
    assert doar_cuvinte["scor"] < 50


def test_recalcularea_pastreaza_bonusul_selectiei():
    c = {"scor_hook": 70, "scor_continut": 70, "scor_retentie": 70, "scor_audio": 60,
         "scor_vizual": 60, "ajustare_wow": 8.0}
    analiza_wow._recalculeaza_total(c)
    assert c["scor_wow"] == round(analiza_wow.total_componente(c) + 8)


class _L:
    def __init__(self, ocupate=(), cerinta=""):
        self._oc = list(ocupate)
        self.scfg = {"limba": "ro", "cerinta": cerinta}
        self.progrese = []
        self.ai = {}            # ca proces._Lucru: cine a ales / a facut clasamentul

    def ai_esec(self, etapa, e):
        self.ai.setdefault("avertismente", []).append(str(e))

    def ocupate(self, cheie):
        return self._oc

    def progres(self, p, t):
        self.progrese.append(t)


def _var(start, wow, text="Ceva."):
    cuv = _cuv([(start, start + 30, text)])
    return {"sursa": None, "cuvinte": cuv, "offset": 0.0, "extra": {},
            "c": {"start": start, "end": start + 30, "i": 0, "j": len(cuv) - 1, "scor_wow": wow,
                  "scor_hook": wow, "scor_continut": wow, "scor_retentie": wow, "scor_audio": wow,
                  "scor_vizual": wow, "scor": wow / 5, "text": text}}


def test_clasamentul_final_alege_cele_mai_bune_nu_primele_din_lista(monkeypatch):
    monkeypatch.setattr(proces.transcriere, "descarca_model", lambda: None)
    monkeypatch.setattr(analiza_wow, "rafineaza_cu_llm_local", lambda c, limba="ro": c)
    variante = [_var(100, 60), _var(300, 70), _var(2500, 90), _var(2800, 85)]   # cele bune: la final
    alese = proces._clasament_final(_L(), variante, 2, "x")
    assert sorted(v["c"]["start"] for v in alese) == [2500, 2800]


def test_clasamentul_final_nu_suprapune_si_respecta_cerinta(monkeypatch):
    monkeypatch.setattr(proces.transcriere, "descarca_model", lambda: None)
    monkeypatch.setattr(analiza_wow, "rafineaza_cu_llm_local", lambda c, limba="ro": c)
    variante = [_var(100, 95), _var(500, 60, "Maia a zis ceva."), _var(900, 80)]
    alese = proces._clasament_final(_L(ocupate=[(880, 950)], cerinta='"maya"'), variante, 2, "x")
    starturi = [v["c"]["start"] for v in alese]
    assert starturi[0] == 500 and 900 not in starturi


def test_fara_cerinta_scorul_textului_nu_e_inlocuit_cu_cel_audio():
    """Regresie: un `if chei:` pus intre `if bucata:` si `else:` facea ca, fara cerinta, toate
    ferestrele sa primeasca scorul "doar audio" (0 fara semnal de voce)."""
    cfg = {"durata_min": 20, "durata_max": 40, "durata_tinta": 30, "limba": "ro",
           "tema": "general", "exclude": []}
    sec = selectie.alege_sectiuni(_scan_cu_moment_la(150, 200), 1, cfg=cfg, margine=0)
    assert sec[0]["scor"] > 0 and abs(sec[0]["start"] - 150) <= 10


class TestClasamentAi(unittest.TestCase):
    """Literele din raspunsul AI sunt pozitiile din lista ARATATA (amestecata), nu indexul real."""

    def _cand(self):
        return [{"start": i * 100, "end": i * 100 + 60, "text": f"fragment numarul {i} " * (i + 3),
                 "scor_hook": 60, "scor_continut": 60} for i in range(5)]

    def _prezentare(self, cand):
        import random
        p = list(range(len(cand)))
        random.Random(len(cand) * 7919 + sum(len(c["text"]) for c in cand)).shuffle(p)
        return p

    def test_note_din_clasament(self):
        from clipbot.editor import analiza_wow
        n = analiza_wow.note_din_clasament(["C", "A", "x", "C", "B"], 3)
        self.assertEqual(n, {2: 95, 0: 68, 1: 40})
        self.assertEqual(analiza_wow.note_din_clasament(["A"], 3), {})

    def test_litera_se_mapeaza_prin_prezentare(self):
        from clipbot.editor import analiza_wow, llm
        cand = self._cand()
        prez = self._prezentare(cand)
        # AI-ul pune pe primul fragmentul aratat al 3-lea (litera C), apoi restul
        r = {"clasament": ["C", "E", "A", "D", "B"], "motive": {}}
        with mock.patch.object(llm, "disponibil", return_value="m"), \
                mock.patch.object(llm, "cheama_json", return_value=r):
            rez = analiza_wow.rafineaza_cu_llm_local(cand)
        castigator = [c for c in rez if c.get("loc_ai") == 1][0]
        self.assertEqual(castigator["start"], prez[2] * 100)

    def test_ordinea_primita_inapoi_se_ignora(self):
        from clipbot.editor import analiza_wow, llm
        cand = self._cand()
        r = {"clasament": ["A", "B", "C", "D", "E"], "motive": {}}
        with mock.patch.object(llm, "disponibil", return_value="m"), \
                mock.patch.object(llm, "cheama_json", return_value=r):
            rez = analiza_wow.rafineaza_cu_llm_local(cand)
        self.assertTrue(all("loc_ai" not in c for c in rez))
        self.assertTrue(all(c["scor_hook"] == 60 for c in rez))


def test_note_ai_se_amesteca_nu_inlocuiesc():
    c = {"scor_hook": 50, "scor_continut": 70}
    proces._amesteca_ai(c, 95, 92)
    assert (c["scor_hook"], c["scor_continut"]) == (72, 81)


def test_clasamentul_departajeaza_peste_99():
    a = {"scor_hook": 99, "scor_continut": 99, "scor_retentie": 99, "scor_audio": 99,
         "scor_vizual": 99, "ajustare_wow": 20}
    b = dict(a, ajustare_wow=5)
    analiza_wow._recalculeaza_total(a), analiza_wow._recalculeaza_total(b)
    assert a["scor_wow"] == b["scor_wow"] == 99 and a["wow_brut"] > b["wow_brut"]
