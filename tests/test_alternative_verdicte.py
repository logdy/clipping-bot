"""Taieturi alternative in clasamentul final si verdictele din Studio (6 dec 2026)."""
import json
from pathlib import Path

from clipbot import verdicte
from clipbot.editor import proces, selectie

CFG = {"pauza_max": 0.45, "pastreaza_pauza": 0.12, "durata_min": 8, "durata_max": 40,
       "durata_tinta": 20, "limba": "ro", "tema": "general", "exclude": []}


def _cuvinte(fraze, pas=0.32, pauza=0.9):
    t, rez = 0.0, []
    for fr in fraze:
        for w in fr.split():
            rez.append({"s": round(t, 3), "e": round(t + pas - 0.04, 3), "t": w, "p": 0.95})
            t += pas
        t += pauza
    return rez


FRAZE = [
    "Frate, n-o să-ți vină să crezi ce mi s-a întâmplat ieri la service.",
    "Am dus mașina pentru o schimbare de ulei și atât.",
    "Mecanicul vine la mine și zice că trebuie schimbat tot motorul.",
    "I-am zis că am mașina de două luni, nouă din fabrică.",
    "Și știi ce a făcut? A început să râdă și a zis că glumea.",
    "Sincer, am stat cinci minute fără să zic nimic.",
    "Apoi am râs și eu, dar data viitoare merg în altă parte.",
]


def test_alege_pastreaza_alte_taieturi_ale_aceluiasi_moment():
    cuv = _cuvinte(FRAZE)
    alese = selectie.alege(cuv, CFG, 1, alternative=2)
    assert len(alese) == 1
    c = alese[0]
    alt = c.get("alternative")
    assert alt, "trebuie macar o alta taietura"
    for x in alt:
        assert selectie._iou((x["start"], x["end"]), (c["start"], c["end"])) >= 0.5
        assert abs(x["start"] - c["start"]) >= selectie.ALT_MIN or \
            abs(x["end"] - c["end"]) >= selectie.ALT_MIN
    # fara parametru: ca inainte
    assert "alternative" not in selectie.alege(cuv, CFG, 1)[0]


def test_alternativele_marcate_si_limitate_la_ce_compara_ai():
    c = {"start": 0, "end": 10, "alternative": [{"start": 0, "end": 14}]}
    lista = proces._cu_alternative(c)
    assert len(lista) == 2 and "alternative" not in c and lista[1]["e_alternativa"]

    def v(i, alt=False, wow=50):
        return {"c": {"start": i, "end": i + 1, "e_alternativa": alt, "wow_brut": wow}}
    variante = [v(i) for i in range(6)] + [v(10 + i, True, wow=i) for i in range(6)]
    pastrate = proces._limiteaza_comparate(variante)
    assert len(pastrate) == proces.MAX_COMPARATE
    assert sum(not x["c"]["e_alternativa"] for x in pastrate) == 6       # toate momentele raman
    assert sorted(x["c"]["wow_brut"] for x in pastrate if x["c"]["e_alternativa"]) == [4, 5]
    assert proces._alternative({"selectie": {"alternative": 0}}) == 0
    assert proces._alternative({}) == 1


def test_verdicte_se_salveaza_separat_si_dau_diagnostic(tmp_path: Path):
    out = tmp_path / "output"
    out.mkdir()
    recs = {str(n): {"lot": 1, "scor_wow": 90 - n} for n in range(1, 5)}
    recs["4"]["e_alternativa"] = True
    (out / "clipuri.json").write_text(json.dumps(recs), "utf-8")
    verdicte.salveaza(tmp_path, 1, "ok")
    verdicte.salveaza(tmp_path, 2, "final")
    verdicte.salveaza(tmp_path, 3, "final")
    verdicte.salveaza(tmp_path, 4, "ok")
    r = verdicte.rezumat_misiune(tmp_path)
    assert r["total"] == 4 and r["ok"] == 2 and r["final"] == 2
    assert (r["primele"], r["primele_ok"]) == (3, 1)        # clipul 4 nu e in primele 3 (WOW)
    assert (r["alternative"], r["alternative_ok"]) == (1, 1)
    text = verdicte.text_rezumat(r)
    assert "1 din 3" in text and "finalul" in text
    verdicte.salveaza(tmp_path, 2, None)                      # al doilea clic sterge verdictul
    assert "2" not in verdicte.citeste(tmp_path)
    assert json.loads((out / "clipuri.json").read_text("utf-8")) == recs   # clipuri.json neatins
    try:
        verdicte.salveaza(tmp_path, 1, "altceva")
        assert False
    except ValueError:
        pass
