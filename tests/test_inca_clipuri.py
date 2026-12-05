"""„Încă clipuri” pe o emisiune deja plina de clipuri (21 de clipuri pe 59 min, durata 60-200 s,
cerinta „fata blonda numita "maya"”): botul spunea „Nu mai gasesc momente noi”."""
from clipbot.editor import llm, selectie


def test_raspunsul_ai_in_orice_forma_se_citeste():
    m = {"start_id": 3, "end_id": 9, "hook": 80}
    assert llm.lista_momente(m) == [m]
    assert llm.lista_momente({"momente": [m, m]}) == [m, m]
    assert llm.lista_momente({"momente": m}) == [m]
    assert llm.lista_momente([m, "x"]) == [m]
    assert llm.lista_momente(None) == [] and llm.lista_momente({"altceva": 1}) == []


def _fraze_la_fiecare_5s(n=60):
    cuv = [{"s": i * 5.0, "e": i * 5.0 + 4.5, "t": f"Fraza{i}."} for i in range(n)]
    return cuv, selectie.fraze(cuv)


def test_extinderea_la_durata_minima_ocoleste_clipurile_facute():
    cuv, fr = _fraze_la_fiecare_5s()
    # momentul AI e la 100-110 s, clip existent incepe la 125 s: inainte crestea doar inainte
    aj = llm._ajusteaza(cuv, fr, 20, 21, 60, 200, ocupate=[(125.0, 200.0)])
    assert aj is not None
    a, b = aj
    s, e = cuv[fr[a][0]]["s"], cuv[fr[b][1]]["e"]
    assert e - s >= 60 and selectie.liber(s, e, [(125.0, 200.0)])
    # fara loc nici inainte, nici inapoi: nu se poate
    assert llm._ajusteaza(cuv, fr, 20, 21, 60, 200, ocupate=[(70.0, 95.0), (125.0, 200.0)]) is None


def test_clipurile_pot_fi_apropiate_dar_nu_se_suprapun():
    assert selectie.liber(100, 160, [(0, 95), (165, 200)])
    assert not selectie.liber(100, 160, [(0, 99)])
    assert not selectie.liber(100, 160, [(150, 170)])


def test_cerinta_cu_nume_se_potriveste_cu_transcrierea():
    assert selectie.chei_cerinta('momente in care apare fata blonda numita "maya"') == ["maia"]
    assert selectie.chei_cerinta("Ceartă între Otilia și Rebeca") == ["otilia", "rebeca"]
    assert selectie.chei_cerinta("Momente amuzante") == []
    cuv = [{"t": "Deci,"}, {"t": "Maia,"}, {"t": "ce"}, {"t": "Mayei"}]
    assert selectie.potriviri_cerinta(cuv, ["maia"]) == 2


def test_material_plin_incearca_ferestre_mai_scurte_si_prefera_cerinta():
    vorbe = ["Ce", "faci", "azi", "aici", "frate?"]
    cuv = []
    for i in range(6000):   # 40 min, 2,5 cuvinte pe secunda (vorbire normala)
        t = vorbe[i % 5] if not (3500 <= i < 3800) else "Maia"   # Maia: 1400-1520 s
        cuv.append({"s": i * 0.4, "e": i * 0.4 + 0.3, "t": t})
    scan = {"durata": 2400.0, "cuvinte": cuv, "heatmap": [], "energie": [], "vizual": []}
    cfg = {"durata_min": 60, "durata_max": 200, "durata_tinta": 130, "limba": "ro",
           "cerinta": 'fata numita "maya"', "tema": "general", "exclude": []}
    # clipuri facute peste tot, cu goluri de ~100 s (fereastra implicita de 110 s nu incape)
    ocupate = [(x, x + 140.0) for x in range(0, 2400, 240)]
    sec = selectie.alege_sectiuni(scan, 2, ocupate, cfg=cfg, sari_inceput=0, sari_final=0)
    assert sec, "trebuia sa gaseasca loc intre clipuri"
    assert all(selectie.liber(s["start"] + 50, s["end"] - 50, ocupate) for s in sec)
    assert any(s["start"] + 50 < 1520 and s["end"] - 50 > 1400 for s in sec)   # zona cu Maia
