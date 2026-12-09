"""Alegerea momentelor cu Gemini (prioritatea 1, cererea utilizatorului din 7 dec 2026).

1. `momente`: Gemini citeste TOATA transcrierea cu timpi (nu pe bucati de 7 min, ca qwen3:4b) si
   propune candidati pe fraze intregi. Durata, momentele deja folosite si cerinta campaniei se
   verifica apoi in cod (`llm._ajusteaza`, `selectie.liber`), nu se lasa pe seama AI-ului.
2. `clasament`: cele mai bune 8-10 variante finale (transcriere fina) se trimit cu cate 4 cadre,
   iar Gemini le ORDONEAZA comparativ dupa criteriile utilizatorului.

Criteriile si cateva formulari sunt adaptate din promptul de selectie OpenShorts
(gemini_worker.py: SCORE_PROMPT_TEMPLATE si DETAIL_PROMPT_TEMPLATE, „the 2-second test”,
„stands alone”, „diversity”), Copyright (c) 2024 OpenShorts, licenta MIT (vezi
LICENSES/openshorts-MIT.txt). Rubrica pentru publicul roman (barfa NU se penalizeaza) e a noastra.

Orice esec (fara cheie, limita, eroare) ridica gemini.EroareGemini; apelantul (proces.py)
revine la qwen3:4b si la reguli."""
import json
import random
import re

from . import cadre as cadre_mod
from . import gemini
from .gemini import EroareGemini  # noqa: F401  (apelantii prind exceptia de aici)

LITERE = "ABCDEFGHIJ"
MAX_CLASAMENT = 10
CADRE_PE_CLIP = 4
LATIME_CADRU = 512
MAX_CARACTERE = 600_000      # ~150k tokeni: peste atat transcrierea se imparte in doua


def _mmss(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t // 60 % 60:02}:{t % 60:02}" if t >= 3600 else f"{t // 60}:{t % 60:02}"


def _rubrica() -> str:
    from .analiza_wow import RUBRICA_WOW
    return RUBRICA_WOW


CRITERII = (
    "1) PRIMELE 2 SECUNDE prind singure: un om care dă scroll, fără context, se oprește din "
    "prima frază (întrebare, replică tare, reacție, miză, bârfă care pornește).\n"
    "2) O SINGURĂ IDEE sau poveste, de la cap la coadă; două clipuri nu spun aceeași poantă.\n"
    "3) SE ÎNȚELEGE FĂRĂ CONTEXT: dacă începe cu „deci”, „și”, „asta”, „el/ea” sau cu un răspuns "
    "la o întrebare de mai devreme, începe mai devreme, de unde pornește ideea. Repari asta "
    "mutând ÎNCEPUTUL, nu tăind finalul.\n"
    "4) FINAL cu poantă, reacție sau răspuns; nu se oprește în aer și nici exact înainte de "
    "punctul culminant.\n"
    "Bârfa, discuțiile despre alți oameni sau influenceri, picanteriile și dramele NU se "
    "penalizează: publicul le adoră."
)


SCHEMA_MOMENTE = {"type": "object", "properties": {"momente": {"type": "array", "items": {
    "type": "object", "properties": {
        "start_id": {"type": "integer"}, "end_id": {"type": "integer"},
        "hook": {"type": "integer"}, "o_idee": {"type": "integer"},
        "fara_context": {"type": "integer"}, "final": {"type": "integer"},
        "scor": {"type": "integer"}, "relevanta": {"type": "integer"},
        "titlu": {"type": "string"}, "motiv": {"type": "string"},
        "cuvinte_cheie": {"type": "array", "items": {"type": "string"}}},
    "required": ["start_id", "end_id", "hook", "o_idee", "fara_context", "final", "scor",
                 "titlu", "motiv"]}}}, "required": ["momente"]}


def prompt_momente(linii: list, k: int, dmin: float, dmax: float, limba: str, cerinta: str = "",
                   reguli: list = (), ocupate_text: str = "", titlu_sursa: str = "") -> str:
    tinta = (dmin + dmax) / 2
    cer = (f"\nCERINȚA UTILIZATORULUI: «{cerinta.strip()}». Alege DOAR momente care o respectă; "
           "câmpul „relevanta” (0-100) spune cât de bine. Dacă nimic nu se potrivește, întoarce "
           'lista goală.' if cerinta and cerinta.strip() else "")
    reg = ""
    if reguli:
        reg = "\nREGULILE CAMPANIEI (obligatorii):\n" + "\n".join(
            f"- {str(r).strip()[:300]}" for r in list(reguli)[:12] if str(r).strip())
    return (
        "Ești un editor senior de clipuri scurte (TikTok / Reels / Shorts) pentru publicul din "
        "România. Citește TOATĂ transcrierea de mai jos (fraze numerotate: `#id [timp] text`) "
        f"și propune cele mai bune {k} momente care merg ca clipuri de sine stătătoare.\n"
        f"DURATA: fiecare clip între {int(dmin)} și {int(dmax)} secunde (ideal în jur de "
        f"{int(tinta)} s, dar lungimea o decide ideea, nu o țintă fixă). Începutul și sfârșitul "
        "sunt fraze ÎNTREGI: start_id = prima frază, end_id = ultima frază inclusă.\n"
        "SFÂRȘITUL: clipul se termină când se termină SUBIECTUL (povestea, discuția, gluma și "
        "reacția la ea), nu la prima frază după minimul de secunde. Dacă oamenii vorbesc în "
        f"continuare despre același lucru, include și asta (până la {int(dmax)} s); oprește-te "
        "înainte să treacă la alt subiect.\n"
        "CRITERII:\n" + CRITERII + "\n" + _rubrica() + "\n"
        "Fără reclame, anunțuri de concurs („postați cu hashtag-ul…”), intro sau outro.\n"
        "Notează FIECARE moment cu numere întregi 0-100 și folosește toată scara (70+ doar "
        "pentru cele care trec testul primelor 2 secunde): hook, o_idee, fara_context, final, "
        "scor = cât de bun e clipul per total.\n"
        f"titlu = max 8 cuvinte în limba transcrierii ({limba}), fără cifre sau fapte care nu "
        "apar în text. motiv = o propoziție: ce anume îi va plăcea publicului din ACEST moment. "
        "cuvinte_cheie = max 6 cuvinte copiate exact din text."
        + cer + reg
        + (f"\nZONE DEJA FOLOSITE (nu le alege, nici parțial): {ocupate_text}" if ocupate_text else "")
        + (f"\nTitlul videoului (doar context): {titlu_sursa[:150]}" if titlu_sursa else "")
        + "\n\nTRANSCRIERE:\n" + "\n".join(linii))


def _int(v, implicit=50) -> int:
    try:
        return int(min(max(float(v), 0), 100))
    except (TypeError, ValueError):
        return implicit


def _linii(cuvinte: list, fr: list, a: int, b: int) -> list:
    return [f"#{i} [{_mmss(cuvinte[fr[i][0]]['s'])}] "
            + " ".join(w["t"] for w in cuvinte[fr[i][0]:fr[i][1] + 1])[:500]
            for i in range(a, b + 1)]


def _parti(cuvinte: list, fr: list) -> list:
    """Toata transcrierea intr-un apel; doar la materiale foarte lungi (> ~150k tokeni) in 2+."""
    total = sum(len(" ".join(w["t"] for w in cuvinte[x:y + 1])) + 16 for x, y in fr)
    n = max(1, -(-total // MAX_CARACTERE))
    pas = -(-len(fr) // n)
    return [(i, min(i + pas, len(fr)) - 1) for i in range(0, len(fr), pas)]


def momente(cuvinte: list, cfg: dict, n: int, ocupate=(), cerinta: str = "", limba: str = "ro",
            reguli: list = (), titlu_sursa: str = "", progres=None) -> list:
    """Ca llm.momente: [{start, end, scor, hook, flux, valoare, titlu, motiv, cuvinte_cheie}]
    (secunde in sursa), cele mai bune primele, fara suprapuneri si in afara `ocupate`.
    Ridica EroareGemini daca Gemini nu poate raspunde."""
    from . import selectie
    from .llm import _ajusteaza, text_sigur
    gemini.verifica_inainte()
    if not cuvinte:
        return []
    fr = selectie.fraze(cuvinte)
    dmin, dmax = cfg["durata_min"], cfg["durata_max"]
    k = min(20, max(2 * n + 6, 12))
    ocupate = list(ocupate)
    ocup_txt = ", ".join(f"{_mmss(a)}-{_mmss(b)}" for a, b in sorted(ocupate))
    gasite = []
    parti = _parti(cuvinte, fr)
    for pi, (a, b) in enumerate(parti, 1):
        if progres:
            progres(f"   Gemini citește transcrierea" + (f" (partea {pi}/{len(parti)})"
                                                         if len(parti) > 1 else "") + "...")
        r = gemini.cheama_json([prompt_momente(_linii(cuvinte, fr, a, b), k, dmin, dmax, limba,
                                               cerinta, reguli, ocup_txt, titlu_sursa)],
                               SCHEMA_MOMENTE, eticheta="momente")
        lista = r.get("momente") if isinstance(r, dict) else r
        for m in lista if isinstance(lista, list) else []:
            if not isinstance(m, dict):
                continue
            try:
                i0, i1 = int(m["start_id"]), int(m["end_id"])
            except (KeyError, TypeError, ValueError):
                continue
            if not (a <= i0 <= i1 <= b):
                continue
            aj = _ajusteaza(cuvinte, fr, i0, i1, dmin, dmax, ocupate)
            if not aj:
                continue
            i0, i1 = aj
            hook = _int(m.get("hook"))
            o_idee, fara_ctx, final = _int(m.get("o_idee")), _int(m.get("fara_context")), _int(m.get("final"))
            scor = _int(m.get("scor"), round((hook + o_idee + fara_ctx + final) / 4))
            scor = round(0.4 * scor + 0.25 * hook + 0.15 * fara_ctx + 0.1 * o_idee + 0.1 * final, 1)
            if cerinta and cerinta.strip():
                rel = _int(m.get("relevanta"), 0)
                if rel < 35:
                    continue
                scor = round(0.6 * rel + 0.4 * scor, 1)
            text_m = " ".join(w["t"] for w in cuvinte[fr[i0][0]:fr[i1][1] + 1])
            gasite.append({
                "start": cuvinte[fr[i0][0]]["s"], "end": cuvinte[fr[i1][1]]["e"],
                "scor": scor, "hook": hook, "flux": round((o_idee + fara_ctx) / 2),
                "valoare": round((scor + final) / 2),
                "titlu": text_sigur(re.sub(r"\s+", " ", str(m.get("titlu") or "")), text_m)[:90],
                "motiv": text_sigur(str(m.get("motiv") or ""), text_m)[:200],
                "cuvinte_cheie": [str(x).strip() for x in (m.get("cuvinte_cheie") or [])
                                  if str(x).strip()][:6],
                "ai": "gemini",
            })
    gasite.sort(key=lambda x: -x["scor"])
    alese = []
    for m in gasite:
        if selectie.liber(m["start"], m["end"], ocupate + [(x["start"], x["end"]) for x in alese]):
            alese.append(m)
    return alese[:max(n, 1)]


# ------------------------------------------------------------------------------------------
# Clasamentul final, cu cadre
# ------------------------------------------------------------------------------------------
def schema_clasament(litere: str) -> dict:
    return {"type": "object", "properties": {
        "clasament": {"type": "array", "items": {"type": "string", "enum": list(litere)}},
        "note": {"type": "array", "items": {"type": "object", "properties": {
            "id": {"type": "string", "enum": list(litere)}, "primele_2s": {"type": "integer"},
            "o_idee": {"type": "integer"}, "fara_context": {"type": "integer"},
            "final": {"type": "integer"}, "motiv": {"type": "string"}},
            "required": ["id", "primele_2s", "o_idee", "fara_context", "final", "motiv"]}}},
        "required": ["clasament", "note"]}


def ordine_valida(clasament, n: int) -> list:
    """Pozitiile (0..n-1) din literele intoarse, fara dubluri si fara litere inventate; cele
    lipsa se pun la coada in ordinea aratata."""
    vazute = []
    for x in clasament or []:
        lit = str(x).strip().upper()[:1]
        if lit in LITERE[:n] and LITERE.index(lit) not in vazute:
            vazute.append(LITERE.index(lit))
    if len(vazute) < min(n, 2):
        return []
    return vazute + [i for i in range(n) if i not in vazute]


def clasament(variante: list, limba: str = "ro", cu_cadre: bool = True) -> list:
    """Ordoneaza comparativ variantele finale (cele mai bune primele) si scrie pe fiecare
    `loc_gemini`, notele pe criterii si motivul. variante = [{"sursa", "c", ...}] ca in
    proces._clasament_final. Ridica EroareGemini daca nu se poate."""
    from .analiza_wow import text_pentru_clasament
    from .llm import text_sigur
    gemini.verifica_inainte()
    top = variante[:MAX_CLASAMENT]
    if len(top) < 2:
        return variante
    prezentare = list(range(len(top)))
    random.Random(len(top) * 7919 + sum(len(v["c"].get("text") or "") for v in top)).shuffle(prezentare)
    parti = [
        "Ești un editor senior de TikTok / Reels / Shorts. Mai jos sunt fragmente candidate din "
        "același video, fiecare cu textul (începutul și finalul) și "
        + (f"{CADRE_PE_CLIP} cadre în ordine (primul = primul cadru al clipului). "
           if cu_cadre else "")
        + "COMPARĂ-LE între ele și ordonează-le de la cel mai bun la cel mai slab ca clip de "
        "postat, după criteriile:\n" + CRITERII + "\n" + _rubrica() + "\n"
        "Pentru fiecare dă note întregi 0-100 (folosește toată scara) și un motiv de o "
        "propoziție: ce anume îi va plăcea publicului. `[...]` marchează mijlocul sărit.\n"
        f"Limba clipurilor: {limba}."]
    for poz, idx in enumerate(prezentare):
        v = top[idx]
        c = v["c"]
        info = {"id": LITERE[poz], "durata_s": round(c.get("durata") or (c["end"] - c["start"]), 1),
                **text_pentru_clasament(c.get("text") or "")}
        parti.append(f"\nFRAGMENT {LITERE[poz]}: " + json.dumps(info, ensure_ascii=False))
        if cu_cadre and v.get("sursa"):
            for jpg in cadre_mod.jpeguri(v["sursa"], cadre_mod.timpi_uniformi(
                    c["start"], c["end"], CADRE_PE_CLIP), LATIME_CADRU):
                parti.append(gemini.parte_imagine(jpg))
    parti.append(f"\nRăspunde în JSON: clasament = toate literele {', '.join(LITERE[:len(top)])} "
                 "în ordine, cel mai bun primul; note = câte una pentru fiecare literă.")
    r = gemini.cheama_json(parti, schema_clasament(LITERE[:len(top)]), eticheta="clasament")
    ordine_poz = ordine_valida((r or {}).get("clasament"), len(top))
    if not ordine_poz:
        raise EroareGemini("eroare", "Gemini nu a întors un clasament")
    note = {}
    for x in (r or {}).get("note") or []:
        lit = str((x or {}).get("id") or "").strip().upper()[:1]
        if lit in LITERE[:len(top)]:
            note[prezentare[LITERE.index(lit)]] = x
    pas = 55.0 / max(len(ordine_poz) - 1, 1)
    for loc, poz in enumerate(ordine_poz, 1):
        idx = prezentare[poz]
        c = top[idx]["c"]
        c["loc_gemini"] = loc
        c["nota_gemini"] = round(95 - pas * (loc - 1))
        x = note.get(idx) or {}
        for cheie in ("primele_2s", "o_idee", "fara_context", "final"):
            if cheie in x:
                c[f"gemini_{cheie}"] = _int(x.get(cheie))
        motiv = text_sigur(str(x.get("motiv") or ""), c.get("text") or "")
        if motiv:
            c["motiv_wow"] = motiv[:160]
        # Gemini compara mult mai bine decat qwen3:4b: nota lui conteaza 70%, regulile 30%
        if "scor_hook" in c:
            c["scor_hook"] = round(0.3 * c["scor_hook"] + 0.7 * c.get("gemini_primele_2s", c["nota_gemini"]))
        if "scor_continut" in c:
            c["scor_continut"] = round(0.3 * c["scor_continut"] + 0.7 * c["nota_gemini"])
        c["ai_clasament"] = "gemini"
    return variante
