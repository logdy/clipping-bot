"""Ce se vinde. Unitatea = 1 minut de video sursă procesat (ca la OpusClip, Quso, 2short): clientul
compară direct, iar costul nostru (transcriere + randare pe nod) crește cu durata sursei.

Prețuri în EUR, alese pe ancorele verificate pe 11 dec 2026 din paginile oficiale (vezi
docs_web/PRETURI.md): OpusClip Pro 29 $/lună, Quso Growth 49 $/lună = 600 min, 2short Pro
19,90 $/lună = 900 min, Klap Basic 29 $/lună = 100 clipuri.
Prețul afișat e prețul final plătit de client (tax_behavior=inclusive în Stripe)."""

PLANURI = {
    "pachet": {
        "nume": "Pachet", "tip": "o_data", "pret_centi": 900, "minute": 120,
        "lookup": "aura_pachet_120_eur",
        "pentru": "Când ai doar câteva episoade. Plătești o dată, minutele nu expiră.",
    },
    "creator": {
        "nume": "Creator", "tip": "lunar", "pret_centi": 1200, "minute": 300,
        "lookup": "aura_creator_lunar_eur",
        "pentru": "Un podcast sau un canal, câteva episoade pe lună.",
    },
    "pro": {
        "nume": "Pro", "tip": "lunar", "pret_centi": 2900, "minute": 1000, "recomandat": True,
        "lookup": "aura_pro_lunar_eur",
        "pentru": "Creatori care postează zilnic din mai multe surse.",
    },
    "agentie": {
        "nume": "Agenție", "tip": "lunar", "pret_centi": 6900, "minute": 3000, "prioritate": True,
        "lookup": "aura_agentie_lunar_eur",
        "pentru": "Mai mulți clienți, lucrările tale trec primele în coadă.",
    },
}

ORDINE = ["pachet", "creator", "pro", "agentie"]


def euro(centi: int) -> str:
    """900 -> "9 €", 2950 -> "29,50 €" (format românesc)."""
    if centi % 100 == 0:
        return f"{centi // 100} €"
    return f"{centi // 100},{centi % 100:02d} €"


def pret_pe_minut(cheie: str) -> str:
    p = PLANURI[cheie]
    centi = p["pret_centi"] / p["minute"]
    return f"{centi:.1f}".replace(".", ",") + " cenți/min"


def dupa_lookup(lookup: str):
    for cheie, p in PLANURI.items():
        if p["lookup"] == lookup:
            return cheie
    return None


def lista() -> list:
    return [{"cheie": k, **PLANURI[k], "pret": euro(PLANURI[k]["pret_centi"]),
             "pe_minut": pret_pe_minut(k)} for k in ORDINE]


def plan_pentru(necesare=None) -> str:
    """Planul preselectat pe paywall: cel mai ieftin care acoperă minutele cerute; fără o
    lucrare care așteaptă, „pro” (cel recomandat)."""
    if not necesare:
        return "pro"
    for cheie in sorted(ORDINE, key=lambda k: PLANURI[k]["pret_centi"]):
        if PLANURI[cheie]["minute"] >= necesare:
            return cheie
    return "agentie"
