"""Corectura din context: AI-ul propune, Whisper (urechea) are drept de veto."""
from clipbot.editor import corectie


def _cuv(text, p_nesigur=(), pas=0.4):
    rez = []
    for i, t in enumerate(text.split()):
        rez.append({"s": i * pas, "e": i * pas + pas * 0.9, "t": t,
                    "p": 0.3 if i in p_nesigur else 0.95})
    return rez


def test_fraze_si_doar_cele_cu_cuvinte_nesigure():
    cuv = _cuv("Ce bei? Bine alb sau roșu. Eu iau apă.", p_nesigur=(2,))
    assert corectie.fraze(cuv) == [(0, 1), (2, 5), (6, 8)]
    assert corectie.de_verificat(cuv) == [(2, 5)]


def test_promptul_marcheaza_cuvantul_nesigur_si_da_contextul():
    cuv = _cuv("Ce bei? bine alb sau roșu.", p_nesigur=(2,))
    p = corectie.prompt(cuv, 2, 5)
    assert "Fraza: [bine] alb sau roșu." in p
    assert "Ce bei?" in p


def test_variantele_care_schimba_cuvinte_sigure_se_arunca():
    orig = _cuv("bine alb sau roșu.", p_nesigur=(0,))
    v = corectie.variante_valide(orig, ["vin alb sau roșu.", "[vin] alb sau negru.",
                                        "bine alb sau roșu.", "Ce frumos e afară azi, nu?", 7])
    assert v == ["vin alb sau roșu."]


def test_alege_whisper_are_drept_de_veto():
    # varianta AI pierde 1,2 pe sunet pentru un cuvant schimbat: trece la marja 2
    assert corectie.alege([-10.0, -11.2], 2.0, [0, 1]) == 1
    # pierde 9: nu se aude asa, ramane textul Whisper
    assert corectie.alege([-10.0, -19.0], 2.0, [0, 1]) == 0
    # doua cuvinte schimbate: marja se dubleaza
    assert corectie.alege([-10.0, -13.5], 2.0, [0, 2]) == 1
    assert corectie.schimbari("bine alb sau roșu", "vin alb sau roșu") == 1


class UrecheFalsa:
    """Whisper de proba: "vin" se aude aproape la fel de bine ca "bine", "pește" deloc."""

    def note(self, audio, texte):
        return [-5.0 if "bine" in t else -6.0 if "vin" in t else -30.0 for t in texte]

    def cuvinte(self, audio, text, offset):
        return [{"s": offset + i * 0.4, "e": offset + i * 0.4 + 0.3, "t": t, "p": 0.8}
                for i, t in enumerate(text.split())]


def test_corecteaza_cap_coada_si_descarca_ai_inainte_de_whisper():
    cuv = _cuv("Ce bei? bine alb sau roșu. Eu iau apă.", p_nesigur=(2,))
    ordine = []

    def propune(prompt):
        ordine.append("ai")
        return {"variante": ["pește alb sau roșu.", "vin alb sau roșu."]}

    jurnal = []
    rez = corectie.corecteaza(cuv, [0.0] * 16000 * 5, UrecheFalsa(), propune,
                              dupa_ai=lambda: ordine.append("descarca"), jurnal=jurnal)
    assert " ".join(w["t"] for w in rez) == "Ce bei? vin alb sau roșu. Eu iau apă."
    assert ordine == ["ai", "descarca"]
    assert jurnal[0]["ales"] == 2


def test_fara_cuvinte_nesigure_nu_cheama_ai():
    cuv = _cuv("Totul e clar aici.")
    assert corectie.corecteaza(cuv, [], None, lambda p: 1 / 0) is cuv


def test_ai_indisponibil_lasa_textul_neschimbat():
    cuv = _cuv("bine alb sau roșu.", p_nesigur=(0,))
    assert corectie.corecteaza(cuv, [0.0] * 32000, UrecheFalsa(), lambda p: None) == cuv
