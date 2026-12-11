"""Ce promitem în termeni: fișierele încărcate se șterg după procesare (și cele uitate după 2
zile), clipurile după 30 de zile. Rulează zilnic (`python -m web curata`, cron/systemd timer)."""
import shutil

from .db import Baza, acum
from .setari import Setari

ZILE_CLIPURI = 30
ZILE_INCARCARI = 2


def curata(baza: Baza, s: Setari) -> dict:
    t = acum()
    rez = {"lucrari": 0, "incarcari": 0}
    with baza.tranzactie() as c:
        vechi = [r["id"] for r in c.execute(
            "SELECT id FROM lucrari WHERE stare='gata' AND actualizat < ? AND EXISTS "
            "(SELECT 1 FROM clipuri WHERE lucrare_id=lucrari.id)", (t - ZILE_CLIPURI * 86400,))]
        for lid in vechi:
            c.execute("DELETE FROM clipuri WHERE lucrare_id=?", (lid,))
            c.execute("UPDATE lucrari SET mesaj='Clipurile au fost șterse după 30 de zile.' WHERE id=?",
                      (lid,))
        c.execute("DELETE FROM coduri_login WHERE creat < ?", (t - 86400,))
        active = {(str(r["utilizator_id"]), r["sursa"]) for r in c.execute(
            "SELECT utilizator_id, sursa FROM lucrari WHERE sursa_tip='fisier' AND stare IN "
            "('in_coada', 'in_lucru', 'asteapta_credite')")}
    for lid in vechi:
        shutil.rmtree(s.date / "clipuri" / lid, ignore_errors=True)
    rez["lucrari"] = len(vechi)
    radacina = s.date / "incarcari"
    if radacina.is_dir():
        for f in radacina.glob("*/*"):
            if f.is_file() and (f.parent.name, f.name) not in active and \
                    f.stat().st_mtime < t - ZILE_INCARCARI * 86400:
                f.unlink(missing_ok=True)
                rez["incarcari"] += 1
    return rez
