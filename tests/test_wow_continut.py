"""Scorul WOW / retentie pentru tinerii din Romania (sub 25 de ani, care dau scroll).
Barfa NU se penalizeaza (romanii o adora); picantul, drama, socul si povestea ridica scorul; se
judeca tot clipul (inceput, mijloc, final), nu doar inceputul. Exemple: 2 clipuri OpusClip din
aceeasi emisiune (premiu Mercedes + "Doamne!"; barfa despre Otilia)."""
from clipbot.comun import config
from clipbot.editor import analiza_wow, llm, retentie

MERCEDES = [(0.0, 5.5, "Doamne! Deci dumneavoastră ați câștigat această mașină Mercedes CLA."),
            (5.5, 10.7, "Băi, mulțumesc frumos, chiar mi s-a stricat mașina, mașina stricată de două săptămâni."),
            (10.7, 12.7, "A, cum aveți mașina bună?"), (12.7, 14.0, "Hai, cine dă primul buzzer."),
            (18.6, 20.1, "Hai, bine, tequila."), (21.1, 22.1, "N-am mai băut de două săptămâni."),
            (23.6, 30.6, "Oh, dar ce tequila ne-ați pus aici."), (33.1, 35.1, "Unu, doi, trei, ia.")]
BARFA = [(0.0, 0.9, "Ce nu-mi zici, bârfă?"), (1.5, 2.4, "Ce să zic?"),
         (3.3, 4.2, "Ce-ai vorbit cu Otilia?"), (4.5, 5.1, "Ce părere ai?"),
         (5.6, 6.7, "Ar fi iubită suta-suta."), (9.7, 10.6, "Și ce vrei să-ți mai zic?"),
         (11.0, 13.1, "Fată drăguță, cu capul pe umeri, matură."), (13.3, 14.4, "Tu la 28 cum te vezi?"),
         (14.7, 16.0, "Și eu mai matură un pic."), (16.9, 17.6, "La 28, da."),
         (20.4, 21.6, "Am 28, nu am 40.")]
PICANT = [(0, 3, "Recunoaște, te-ai sărutat cu el aseară?"), (3, 6, "Nu, frate, doar am dansat."),
          (6, 8, "Pe bune?"), (8, 13, "Toată lumea a văzut că ați plecat împreună din club!"),
          (13, 17, "Ești o mincinoasă și o prefăcută!"),
          (17, 22, "Taci, că și tu te-ai pupat cu fostul meu!")]
PLICTISITOR = [(0, 6, "Deci practic procesul de producție presupune mai multe etape importante."),
               (6, 12, "În primul rând se pregătește materialul și se măsoară."),
               (12, 18, "Apoi se verifică calitatea fiecărei piese în parte."),
               (18, 26, "După aceea se ambalează produsul și se trimite în depozit.")]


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


def test_barfa_nu_se_penalizeaza_si_bate_clar_explicatia_plictisitoare():
    barfa, plictis = _scor(BARFA), _scor(PLICTISITOR)
    assert barfa["scor_wow"] >= 65
    assert barfa["scor_wow"] >= plictis["scor_wow"] + 20
    assert "🍵 Bârfă" in barfa["etichete_wow"]


def test_picantul_si_drama_urca_scorul():
    p = _scor(PICANT)
    assert p["scor_wow"] >= _scor(BARFA)["scor_wow"]
    assert "🌶️ Picant" in p["etichete_wow"] and "🔥 Dramă" in p["etichete_wow"]


def test_soc_si_miza_raman_wow():
    m = _scor(MERCEDES)
    assert m["scor_wow"] >= 70 and "🤯 Șoc/miză" in m["etichete_wow"]


def test_retentia_se_uita_la_tot_clipul_nu_doar_la_inceput():
    bun_doar_la_inceput = _cuvinte(
        [(0, 3, "Doamne, te-ai sărutat cu el?!")] +
        [(3 + 4 * i, 7 + 4 * i, "Apoi am mers acasă și am pregătit masa de seară.") for i in range(5)])
    pe_tot_clipul = _cuvinte(PICANT)
    a = retentie.analizeaza(bun_doar_la_inceput)
    b = retentie.analizeaza(pe_tot_clipul)
    assert a["hook"] >= 60                     # incepe bine...
    assert b["retentie"] > a["retentie"] + 15   # ...dar se stinge; cel cu drama pana la final tine


def test_final_cu_poanta_si_liniste_lunga():
    cu_poanta = retentie.analizeaza(_cuvinte(PICANT))["retentie"]
    liniste = retentie.analizeaza(_cuvinte([(0, 2, "Te-ai sărutat cu el?"), (12, 14, "Nu."),
                                            (24, 26, "Bine.")]))["retentie"]
    assert cu_poanta > liniste + 20


def test_indemnurile_de_concurs_nu_sunt_wow():
    reclama = [(0, 6, "Băiatul ăsta a câștigat premiul pentru că a avut cel mai popular clip pe hashtag."),
               (6, 12, "Din acest episod începem alt concurs: postați clipuri cu hashtag-ul nostru."),
               (12, 18, "Cine postează cea mai populară fază câștigă bani.")]
    assert _scor(reclama)["scor_wow"] < _scor(MERCEDES)["scor_wow"] - 15


def test_cuvinte_romanesti_obisnuite_nu_sunt_luate_drept_picante():
    r = retentie.analizeaza(_cuvinte([(0, 6, "Hoțul a furat fundalul și datele din dulap.")]))
    assert "picant" not in r["categorii"]


def test_acelasi_numar_repetat_nu_umfla_continutul():
    o_data = analiza_wow.scor_narativ_local(_cuvinte([(0, 4, "Am făcut asta la 28.")]), "ro")
    de_trei = analiza_wow.scor_narativ_local(_cuvinte([(0, 4, "Am făcut asta la 28, 28, 28.")]), "ro")
    assert de_trei["continut"] == o_data["continut"]


def test_most_replayed_nu_conteaza_implicit():
    assert config()["selectie"]["most_replayed"] is False


def test_motivul_altui_fragment_nu_se_lipeste():
    texte = [" ".join(s[2] for s in MERCEDES), " ".join(s[2] for s in BARFA)]
    motiv = "Publicul vrea să știe dacă a câștigat mașina Mercedes și ce se întâmplă cu tequila"
    assert analiza_wow.motiv_potrivit(motiv, texte[0], [texte[1]])
    assert not analiza_wow.motiv_potrivit(motiv, texte[1], [texte[0]])
    assert analiza_wow.motiv_potrivit("O să-i amuze pe toți.", texte[1], [texte[0]])


def test_ai_primeste_criteriile_si_cere_scor_pentru_fiecare_fragment(monkeypatch):
    prompturi = []
    monkeypatch.setattr(llm, "disponibil", lambda *a, **k: "qwen3:4b")
    monkeypatch.setattr(llm, "cheama_json", lambda p, *a, **k: prompturi.append(p) or {"rezultate": []})
    cand = [{"start": 0, "end": 30, "text": "x", "scor_wow": 50}, {"start": 40, "end": 70, "text": "y"}]
    analiza_wow.rafineaza_cu_llm_local(cand, "ro")
    assert "FIECARE fragment" in prompturi[0] and "bârfă" in prompturi[0]
    assert "sub 25 de ani" in llm._prompt_momente(["#1 [00:00] text"], 2, 20, 60, "ro", "")
