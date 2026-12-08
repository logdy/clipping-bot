"""Titlul hook: variante Gemini (simulate), respingerea titlurilor inventate, imaginea cu emoji
si diacritice, titlul pe video fara subtitrari, alegerea locului (fara sa acopere fete)."""
import json
import shutil
import subprocess
from unittest import mock

import pytest

from clipbot.editor import gemini, plasare_titlu, proces, titlu_hook, titlu_imagine

TEXT = ("Maya a zis că nu mai vine la emisiune. Andrei a râs și a câștigat 5000 de lei. "
        "Nu pot să cred ce a făcut.")


# ------------------------------------------------------------------ respingerea titlului inventat
@pytest.mark.parametrize("titlu,motiv", [
    ("a câștigat 50000 de lei?!", "cifră"),
    ("pentru 5 milioane ai face asta?", "cifră"),
    ("„mă mărit cu el” 😳", "citat"),
    ("iubita lui l-a lăsat în direct", "relație"),
    ("Ioana a zis-o direct", "nume"),
    ("Maya a zis-o direct", "lista"),                    # nu e in lista de persoane
    ("unu doi trei patru cinci șase șapte opt nouă zece unsprezece", "10 cuvinte"),
])
def test_respinge_titlul_inventat(titlu, motiv):
    ok, de_ce = titlu_hook.verifica(titlu, TEXT, persoane=["Ioana"])
    assert not ok
    assert motiv.split()[0] in de_ce or motiv in de_ce


@pytest.mark.parametrize("titlu,persoane", [
    ("ce face asta.. 😳", []),
    ("tu ai rezista pentru 5000 de lei?!", []),
    ("„nu mai vine la emisiune” 💀", []),
    ("Maya a zis-o direct", ["Maya"]),
    ("POV: ești la emisiune și auzi asta", []),
])
def test_accepta_titlul_din_clip(titlu, persoane):
    assert titlu_hook.verifica(titlu, TEXT, persoane=persoane) == (True, "")


def test_numele_din_eticheta_vizibila_e_permis():
    ok, _ = titlu_hook.verifica("Ce i-a zis Bianca?!", "Ea i-a zis ceva urât.",
                                persoane=["Bianca"], etichete=["BIANCA - concurentă"])
    assert ok
    ok, de_ce = titlu_hook.verifica("Ce i-a zis Bianca?!", "Ea i-a zis ceva urât.",
                                    persoane=["Bianca"], etichete=[])
    assert not ok and "nume" in de_ce


def test_ai_ul_spune_ca_a_numit_pe_cineva_din_afara_listei():
    ok, de_ce = titlu_hook.verifica("ce a făcut tipul ăsta", TEXT, persoane=["Maya"],
                                    nume_folosite=["Andrei"])
    assert not ok and "lista" in de_ce


# ------------------------------------------------------------------ genereaza (Gemini simulat)
def test_cinci_variante_alegere_si_respingere(monkeypatch):
    monkeypatch.setattr(gemini, "verifica_inainte", lambda: None)
    raspunsuri = [
        {"etichete_vizibile": [], "variante": [
            {"stil": "provocare", "text": "tu ai rezista pentru 5000 de lei?!", "nume_folosite": []},
            {"stil": "citat", "text": "„nu mai vine la emisiune” 💀", "nume_folosite": []},
            {"stil": "martor", "text": "ce face asta.. 😳", "nume_folosite": []},
            {"stil": "pov", "text": "POV: câștigi 90000 de lei", "nume_folosite": []},   # inventat
            {"stil": "barfa", "text": "iubita lui Andrei a aflat tot", "nume_folosite": ["Andrei"]}]},
        {"verdicte": [{"index": 2, "ok": False, "motiv": "dă finalul"},
                      {"index": 3, "ok": True, "motiv": ""}], "alegere": 3},
    ]
    cereri = []

    def chem(parti, schema=None, eticheta="", temperatura=None, gandire=""):
        cereri.append(parti)
        return raspunsuri[len(cereri) - 1]
    monkeypatch.setattr(gemini, "cheama_json", chem)
    r = titlu_hook.genereaza([b"jpg1", b"jpg2", b"jpg3", b"jpg4"], TEXT, persoane=["Maya"])
    v = r["variante"]
    assert len(v) == 5 and {x["stil"] for x in v} == set(titlu_hook.STILURI)
    assert v[3]["ok"] is False                      # Gemini l-a acceptat, codul il respinge
    assert v[4]["ok"] is False                      # Andrei nu e in lista
    assert v[2]["ok"] is False                      # respins de a doua trecere
    assert r["ales"] in (0, 1) and v[r["ales"]]["ok"]   # alegerea lui (3) era inventata
    # primul apel: 4 cadre + prompt cu persoanele si regula „nu identifica dupa fata”
    assert sum(1 for x in cereri[0] if isinstance(x, dict) and "inline_data" in x) == 4
    assert "NU identifica oamenii după față" in cereri[0][-1] and "Maya" in cereri[0][-1]


def test_fara_a_doua_trecere_ramane_verificarea_din_cod(monkeypatch):
    monkeypatch.setattr(gemini, "verifica_inainte", lambda: None)
    pas = iter([{"etichete_vizibile": [], "variante": [
        {"stil": "pov", "text": "POV: câștigi 90000 de lei", "nume_folosite": []},
        {"stil": "martor", "text": "ce face asta.. 😳", "nume_folosite": []}]}])

    def chem(*a, **k):
        try:
            return next(pas)
        except StopIteration:
            raise gemini.EroareGemini("limita", "limita") from None
    monkeypatch.setattr(gemini, "cheama_json", chem)
    r = titlu_hook.genereaza([], TEXT)
    assert r["ales"] == 1


# ------------------------------------------------------------------ imagine: emoji + diacritice
def test_diacriticele_au_glife_in_font():
    from PIL import ImageFont
    font = ImageFont.truetype(str(titlu_imagine.cale_font("Montserrat Black")), 64)
    lipsa = font.getmask("￿").getbbox()           # glifa „lipsa” (patratel)
    lipsa_img = bytes(font.getmask("￿"))
    for ch in "ăâîșțĂÂÎȘȚ":
        assert font.getmask(ch).getbbox(), ch
        assert bytes(font.getmask(ch)) != lipsa_img, f"{ch} iese ca pătrățel"
    assert lipsa is None or lipsa_img


def test_imaginea_titlului_fara_majuscule_fortate(tmp_path):
    img = titlu_imagine.deseneaza("ce face asta.. 😳 ăâîșț", latime_video=1080)
    assert img.mode == "RGBA" and img.width <= 1080
    alfa = img.getchannel("A")
    assert alfa.getbbox()                               # s-a desenat ceva
    assert img.getpixel((0, 0))[3] == 0                 # fundal transparent (fara cutie)


def test_randuri_echilibrate():
    linii = titlu_imagine.randuri("unu doi trei patru cinci sase", 350, lambda t: len(t) * 20)
    assert len(linii) == 2 and abs(len(linii[0]) - len(linii[1])) <= 6


# ------------------------------------------------------------------ plasare (functii pure)
def test_titlul_ocoleste_fata_si_subtitrarile():
    fata_sus = [[(0.35, 0.15, 0.65, 0.30)]] * 4           # fata exact la 20%
    y, cost = plasare_titlu.choose_y(0.8, 0.08, fata_sus, [], preferred=0.20)
    assert cost == 0 and (y >= 0.33 or y + 0.08 <= 0.06)  # nu peste cap (cu par si frunte)
    y2, _ = plasare_titlu.choose_y(0.8, 0.08, [], [], preferred=0.20)
    assert y2 == 0.20                                    # fara fete: locul preferat
    benzi = plasare_titlu.benzi_subtitrare(0.22, True)
    y3, _ = plasare_titlu.choose_y(0.8, 0.08, [], benzi, preferred=0.20)
    assert y3 + 0.08 <= benzi[0][0] or y3 >= benzi[0][1]
    assert plasare_titlu.benzi_subtitrare(0.22, False) == []   # fara subtitrari: nimic rezervat


def test_split2_titlul_nu_sta_pe_fetele_din_ambele_panouri():
    fete = [[(0.4, 0.12, 0.6, 0.25), (0.4, 0.62, 0.6, 0.75)]] * 3
    benzi = plasare_titlu.benzi_subtitrare(0.5, True)    # subtitrarea pe linia dintre panouri
    y, cost = plasare_titlu.choose_y(0.8, 0.07, fete, benzi, preferred=0.20)
    assert y is not None and cost < 0.05


# ------------------------------------------------------------------ titlul fara subtitrari
def test_clip_nou_are_titlu_pe_video_chiar_fara_subtitrari(tmp_path, monkeypatch):
    from clipbot.comun import config
    cfg = config()
    baza = tmp_path / "clip_01"
    baza.with_suffix(".curat.mp4").write_bytes(b"x")
    rec = {"subtitrari_pe_video": False, "titlu_pe_video": True, "titlu_ecran": "ce face asta.. 😳",
           "bucati": [[0, 5, "crop", 100]], "durata": 5.0}
    apel = mock.Mock()
    monkeypatch.setattr(proces.montaj, "arde_pe_clip", apel)
    proces._aplica_peste_curat(baza, rec, [], {"platforma": "farmos"}, cfg)
    kw = apel.call_args.kwargs
    assert kw["titlu"] == "ce face asta.. 😳" and kw["subtitrari_pe_video"] is False
    assert rec["titlu_ars"] is True
    # clip vechi (fara cheie) fara subtitrari: titlul nu apare pe nesimtite
    assert proces._titlu_pe_video({"subtitrari_pe_video": False}, cfg) is False
    assert proces._titlu_pe_video({"subtitrari_pe_video": False, "titlu_pe_video": True}, cfg)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="fara FFmpeg")
def test_randare_titlu_fara_subtitrari_vizibil_de_la_primul_cadru(tmp_path):
    from clipbot.comun import config
    from clipbot.editor import montaj
    curat = tmp_path / "curat.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x204060:s=540x960:d=2:r=25",
                    "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-shortest",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(curat)], check=True)
    cfg = config()
    cfg = {**cfg, "video": {**cfg["video"], "latime": 540, "inaltime": 960},
           "titlu": {**cfg["titlu"], "marime": 40, "y": 0.2}}
    out = tmp_path / "out.mp4"
    with mock.patch.object(montaj.hardware, "suporta_nvenc", return_value=False):
        montaj.arde_pe_clip(curat, [], [[0, 2, "crop", 0]], 2.0, out, cfg,
                            titlu="ce face asta.. 😳", subtitrari_pe_video=False)
    cadru = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-frames:v", "1", "-f", "rawvideo",
                            "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    banda = cadru[int(960 * 0.15) * 540:int(960 * 0.30) * 540]     # in jurul lui 20%
    assert max(banda) > 200                     # text alb pe fundal inchis, din primul cadru
    jos = cadru[int(960 * 0.6) * 540:int(960 * 0.9) * 540]
    assert max(jos) < 120                       # fara subtitrari jos


# ------------------------------------------------------------------ cuvinte obisnuite, nu relatii
FARA_RELATII = "Am stat toată ziua acolo și nu s-a întâmplat nimic special."


@pytest.mark.parametrize("titlu", [
    "a fost cea mai lungă zi 😳", "A fost greu rău", "mie nu-mi pasă ce zic", "Mie mi-a zis tot",
    "frate, ce zi 😳", "Frate, nu se poate", "sorry, dar nu pot", "Sorry, nu mai vin",
    "Mi-a zis tot", "ți-a zis cineva?"])
def test_cuvinte_obisnuite_nu_sunt_respinse(titlu):
    assert titlu_hook.verifica(titlu, FARA_RELATII) == (True, "")


def test_citat_care_incepe_cu_pronume():
    assert titlu_hook.verifica("„Mi-a zis că pleacă”", "Mi-a zis că pleacă din casă.") == (True, "")


@pytest.mark.parametrize("titlu,motiv", [
    ("fostul ei a venit", "relație"), ("fosta lui a sunat", "relație"),
    ("fratele lui a aflat", "relație"), ("sora ei a plâns", "relație"),
    ("iubita lui a aflat tot", "relație"), ("soția lui a aflat", "relație"),
    ("s-au despărțit în direct", "relație"), ("pentru o mie?!", "sumă"),
    ("a luat 3 mii de euro", "cifr"), ("a primit lei grei", "sumă")])
def test_relatiile_si_sumele_inventate_raman_respinse(titlu, motiv):
    ok, de_ce = titlu_hook.verifica(titlu, FARA_RELATII)
    assert not ok and motiv in de_ce


def test_relatia_din_clip_e_permisa_si_in_alta_forma():
    text = "Fostul ei a venit aseară. Sora mea a zis o mie de lucruri."
    for titlu in ("fosta lui a venit", "sora ei a zis tot", "pentru o mie?!"):
        assert titlu_hook.verifica(titlu, text)[0], titlu


def test_genereaza_spune_ce_model_a_scris(monkeypatch):
    monkeypatch.setattr(gemini, "verifica_inainte", lambda: None)
    modele = iter(["gemini-3.5-flash", "gemini-3.5-flash-lite"])
    gandiri = []

    def chem(parti, schema=None, eticheta="", temperatura=None, gandire=""):
        gemini.ultimul_model = next(modele)
        gandiri.append(gandire)
        if eticheta.endswith("variante"):
            return {"etichete_vizibile": [], "variante": [
                {"stil": "martor", "text": "ce face asta.. 😳", "nume_folosite": []}]}
        return {"verdicte": [], "alegere": 0}
    monkeypatch.setattr(gemini, "cheama_json", chem)
    r = titlu_hook.genereaza([], TEXT)
    assert (r["model"], r["model_verificare"]) == ("gemini-3.5-flash", "gemini-3.5-flash-lite")
    assert gandiri == ["minimal", "minimal"]


def test_cardul_arata_modelul(monkeypatch, tmp_path):
    from clipbot.editor import descriere_ai
    monkeypatch.setattr(gemini, "disponibil", lambda: True)
    monkeypatch.setattr(descriere_ai, "genereaza", lambda *a, **k: {
        "descriere": "Rând\nÎntrebare?", "hashtaguri": [], "respins": [], "model": "gemini-3.5-flash"})
    rec = {}
    proces._meta_ai(rec, [{"t": "Salut."}], {"limba": "ro"})
    assert rec["ai_flux"]["descriere"] == "gemini"
    assert rec["ai_flux"]["descriere_model"] == "gemini-3.5-flash"
