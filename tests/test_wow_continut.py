"""WOW doar din continut, calibrat pe 2 clipuri OpusClip din aceeasi emisiune:
cel mai bine notat (premiu Mercedes + "Doamne!") si cel mai slab (barfa cu intrebari)."""
from clipbot.comun import config
from clipbot.editor import analiza_wow, llm

MARE = [(0.0, 5.5, "Doamne! Deci dumneavoastră ați câștigat această mașină Mercedes CLA."),
        (5.5, 10.7, "Băi, mulțumesc frumos, chiar mi s-a stricat mașina, mașina stricată de două săptămâni."),
        (10.7, 12.7, "A, cum aveți mașina bună?"), (12.7, 14.0, "Hai, cine dă primul buzzer."),
        (18.6, 20.1, "Hai, bine, tequila."), (21.1, 22.1, "N-am mai băut de două săptămâni."),
        (23.6, 30.6, "Oh, dar ce tequila ne-ați pus aici."), (33.1, 35.1, "Unu, doi, trei, ia.")]
MIC = [(0.0, 0.9, "Ce nu-mi zici, bârfă?"), (1.5, 2.4, "Ce să zic?"),
       (3.3, 4.2, "Ce-ai vorbit cu Otilia?"), (4.5, 5.1, "Ce părere ai?"),
       (5.6, 6.7, "Ar fi iubită suta-suta."), (9.7, 10.6, "Și ce vrei să-ți mai zic?"),
       (11.0, 13.1, "Fată drăguță, cu capul pe umeri, matură."), (13.3, 14.4, "Tu la 28 cum te vezi?"),
       (14.7, 16.0, "Și eu mai matură un pic."), (16.9, 17.6, "La 28, da."),
       (20.4, 21.6, "Am 28, nu am 40.")]


def _cuvinte(seg):
    out = []
    for a, b, t in seg:
        w = t.split()
        pas = (b - a) / len(w)
        out += [{"s": a + i * pas, "e": a + (i + 1) * pas, "t": x} for i, x in enumerate(w)]
    return out


def _scor(seg):
    c = {"start": 0, "end": seg[-1][1], "text": " ".join(s[2] for s in seg)}
    return analiza_wow.imbogateste_candidat(c, _cuvinte(seg), "ro")


def test_clipul_cu_miza_si_reactie_bate_barfa():
    mare, mic = _scor(MARE), _scor(MIC)
    assert mare["scor_wow"] >= mic["scor_wow"] + 15
    assert mare["scor_hook"] > mic["scor_hook"]
    assert "reacție puternică" in mare["motiv_wow"].lower()


def test_intrebarile_de_complezenta_nu_mai_dau_bonus_de_hook():
    nar = analiza_wow.scor_narativ_local(_cuvinte(MIC), "ro")
    assert nar["hook"] < 48
    assert "întrebare care deschide curiozitatea" not in nar["motive"]


def test_acelasi_numar_repetat_nu_umfla_continutul():
    o_data = analiza_wow.scor_narativ_local(_cuvinte([(0, 4, "Am făcut asta la 28.")]), "ro")
    de_trei = analiza_wow.scor_narativ_local(_cuvinte([(0, 4, "Am făcut asta la 28, 28, 28.")]), "ro")
    assert de_trei["continut"] == o_data["continut"]


def test_most_replayed_nu_conteaza_implicit():
    assert config()["selectie"]["most_replayed"] is False


def test_ai_primeste_criteriile_si_cere_scor_pentru_fiecare_fragment(monkeypatch):
    prompturi = []
    monkeypatch.setattr(llm, "disponibil", lambda *a, **k: "qwen3:4b")
    monkeypatch.setattr(llm, "cheama_json", lambda p, *a, **k: prompturi.append(p) or {"rezultate": []})
    cand = [{"start": 0, "end": 30, "text": "x", "scor_wow": 50}, {"start": 40, "end": 70, "text": "y"}]
    analiza_wow.rafineaza_cu_llm_local(cand, "ro")
    assert "FIECARE fragment" in prompturi[0] and "nu popularitatea" in prompturi[0]
    assert "nu popularitatea" in llm._prompt_momente(["#1 [00:00] text"], 2, 20, 60, "ro", "")


def test_anuntul_de_concurs_cu_hashtag_nu_e_wow():
    reclama = [(0, 6, "Băiatul ăsta a câștigat premiul pentru că a avut cel mai popular clip pe hashtag."),
               (6, 12, "Din acest episod începem alt concurs: postați clipuri cu hashtag-ul nostru."),
               (12, 18, "Cine postează cea mai populară fază câștigă bani.")]
    assert _scor(reclama)["scor_wow"] < _scor(MARE)["scor_wow"] - 15
