"""Site-ul AuraClipping (FastAPI). Pagini generate pe server + puțin JavaScript (încărcare rapidă).

Trei feluri de rute:
- pagini și /api/* pentru browser (cookie de sesiune; orice scriere verifică originea: CSRF);
- /nod/* pentru nodurile de procesare (token Bearer);
- /stripe/webhook pentru Stripe (semnătură)."""
import contextlib
import hashlib
import json
import re
import secrets
import shutil
from pathlib import Path

import anyio
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import catalog, conturi, credite, email_trimis, evenimente, lucrari, plati, securitate, surse
from .db import Baza
from .setari import RADACINA, Setari, din_mediu

COOKIE = "aura_s"
EXT_VIDEO = {".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi", ".ts", ".mts", ".flv", ".wmv"}
CLIP_MAX = 600 * 1024 * 1024
STARI = {
    "in_coada": "În coadă", "in_lucru": "Se procesează", "asteapta_credite": "Așteaptă minute",
    "gata": "Gata", "esuat": "Eșuat", "anulat": "Anulat",
}


def _versiune_static() -> str:
    h = hashlib.sha256()
    for f in sorted((RADACINA / "static").glob("*.*")):
        h.update(f.read_bytes())
    return h.hexdigest()[:10]


def _unda(n: int = 96) -> list:
    """Înălțimile barelor din unda decorativă a episodului (deterministă, fără imagini)."""
    import math
    return [int(10 + 16 * abs(math.sin(i * 0.37) * math.cos(i * 0.11) + 0.35 * math.sin(i * 1.7)))
            for i in range(n)]


# episod schematic de 58:12 pe pagina principală: (început, sfârșit) în secunde
EPISOD_DEMO = 3492
SEGMENTE_DEMO = [(460, 508), (845, 917), (1590, 1626), (2352, 2440), (3062, 3110)]


def _urm_sigur(urm: str) -> str:
    urm = urm or "/panou"
    if not urm.startswith("/") or urm.startswith("//") or "\\" in urm:
        return "/panou"
    return urm


async def salveaza_flux(request: Request, cale: Path, maxim: int) -> int | None:
    """Scrie corpul cererii în fișier, bloc cu bloc, fără să blocheze serverul (anyio).
    None = a depășit `maxim` (fișierul parțial se șterge)."""
    scris = 0
    async with await anyio.open_file(cale, "wb") as f:
        async for bloc in request.stream():
            scris += len(bloc)
            if scris > maxim:
                break
            await f.write(bloc)
    if scris > maxim:
        await anyio.Path(cale).unlink(missing_ok=True)
        return None
    return scris


def _durata_text(sec) -> str:
    if not sec:
        return ""
    sec = round(sec)
    return f"{sec // 60}:{sec % 60:02d}"


def creeaza(s: Setari = None, stripe_cl=None) -> FastAPI:
    s = s or din_mediu()
    if s.productie and s.probleme_lansare():
        raise RuntimeError("Lipsesc setări pentru producție: " + ", ".join(s.probleme_lansare()))
    s.date.mkdir(parents=True, exist_ok=True)
    baza = Baza(s.date / "aura.db")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.setari, app.state.baza = s, baza
    sabloane = Jinja2Templates(directory=str(RADACINA / "templates"))
    sabloane.env.globals.update(
        setari=s, catalog=catalog, euro=catalog.euro, v=_versiune_static(), STARI=STARI,
        durata_text=_durata_text, plan_pentru=catalog.plan_pentru, unda=_unda(),
        episod_demo=EPISOD_DEMO, segmente_demo=SEGMENTE_DEMO, minute_gratuite=s.minute_gratuite,
        DURATE=lucrari.DURATE)
    app.mount("/static", StaticFiles(directory=str(RADACINA / "static")), name="static")

    def stripe_client():
        return stripe_cl or plati.client(s)

    # ---------- middleware: CSRF + antete ----------

    @app.middleware("http")
    async def aparare(request: Request, call_next):
        if not securitate.cerere_permisa(request.method, request.url.path, request.headers, s.url):
            return JSONResponse({"eroare": "Cerere respinsă (altă origine)."}, status_code=403)
        r = await call_next(request)
        for k, val in securitate.antete_securitate(s.cookie_securizat).items():
            r.headers.setdefault(k, val)
        if request.url.path.startswith("/static/"):
            r.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif "cache-control" not in r.headers:
            r.headers["Cache-Control"] = "no-store"
        return r

    def u_curent(request: Request):
        return conturi.utilizator(baza, request.cookies.get(COOKIE, ""))

    def ip(request: Request) -> str:
        return (request.headers.get("x-forwarded-for", "").split(",")[0].strip()
                or (request.client.host if request.client else "?"))

    def viz(request: Request) -> str:
        return evenimente.vizitator(ip(request), request.headers.get("user-agent", ""))

    def pagina(request: Request, nume: str, cod: int = 200, **ctx):
        u = ctx.pop("u", None) or u_curent(request)
        sold = None
        if u:
            with baza.citire() as c:
                sold = credite.sold(c, u["id"])
        return sabloane.TemplateResponse(request, nume, {"u": u, "sold": sold, **ctx},
                                         status_code=cod)

    @app.exception_handler(StarletteHTTPException)
    async def eroare_http(request: Request, exc: StarletteHTTPException):
        if request.url.path.startswith(("/api/", "/nod/", "/stripe/")):
            return JSONResponse({"eroare": exc.detail}, status_code=exc.status_code)
        return pagina(request, "eroare.html", cod=exc.status_code, cod_eroare=exc.status_code)

    # ---------- pagini ----------

    @app.get("/", response_class=HTMLResponse)
    def acasa(request: Request):
        evenimente.inregistreaza(baza, "vizita", viz(request), pagina="acasa")
        return pagina(request, "acasa.html", planuri=catalog.lista())

    @app.get("/preturi", response_class=HTMLResponse)
    def preturi(request: Request, anulat: str = ""):
        evenimente.inregistreaza(baza, "vizita", viz(request), pagina="preturi")
        return pagina(request, "preturi.html", planuri=catalog.lista(), anulat=bool(anulat))

    @app.get("/intra", response_class=HTMLResponse)
    def intra(request: Request, urm: str = "/panou"):
        if u_curent(request):
            return RedirectResponse(_urm_sigur(urm), status_code=303)
        return pagina(request, "intra.html", urm=_urm_sigur(urm))

    @app.get("/panou", response_class=HTMLResponse)
    def panou(request: Request, platit: str = ""):
        u = u_curent(request)
        if not u:
            return RedirectResponse("/intra?urm=/panou", status_code=303)
        with baza.citire() as c:
            a_platit = credite.a_platit(c, u["id"])
        return pagina(request, "panou.html", u=u, lucrari=lucrari.ale_utilizatorului(baza, u["id"]),
                      a_platit=a_platit, platit=bool(platit), planuri=catalog.lista())

    @app.get("/lucrare/{lid}", response_class=HTMLResponse)
    def pagina_lucrare(request: Request, lid: str):
        u = u_curent(request)
        if not u:
            return RedirectResponse(f"/intra?urm=/lucrare/{lid}", status_code=303)
        lu = lucrari.una(baza, u["id"], lid)
        if not lu:
            raise StarletteHTTPException(404, "Lucrare inexistentă.")
        return pagina(request, "lucrare.html", u=u, lu=lu, planuri=catalog.lista(),
                      lu_json=json.dumps(_stare_lucrare(lu, u["id"]), ensure_ascii=False)
                      .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))

    @app.get("/clip/{lid}/{numar}.mp4")
    def fisier_clip(request: Request, lid: str, numar: int, descarca: str = ""):
        u = u_curent(request)
        if not u:
            raise StarletteHTTPException(401, "Intră în cont.")
        cl = lucrari.clip(baza, u["id"], lid, numar)
        cale = (s.date / "clipuri" / lid / f"{numar}.mp4") if cl else None
        if not cale or not cale.is_file():
            raise StarletteHTTPException(404, "Clip inexistent.")
        if descarca:
            evenimente.inregistreaza(baza, "clip_descarcat", None, u["id"], lucrare=lid)
            return FileResponse(cale, media_type="video/mp4", filename=f"clip-{lid}-{numar}.mp4",
                                headers={"Cache-Control": "private, max-age=3600"})
        return FileResponse(cale, media_type="video/mp4",
                            headers={"Cache-Control": "private, max-age=3600"})

    @app.get("/plata/gata", response_class=HTMLResponse)
    def plata_gata(request: Request, sesiune: str = ""):
        u = u_curent(request)
        try:
            rez = plati.livreaza(baza, sesiune, stripe_client())
        except plati.EroarePlata as e:
            return pagina(request, "plata.html", u=u, rez=None, eroare=str(e))
        except Exception:
            return pagina(request, "plata.html", u=u, rez=None,
                          eroare="Plata se confirmă. Minutele apar în cont în câteva minute.")
        return pagina(request, "plata.html", u=u, rez=rez, eroare=None)

    for nume_legal in ("termeni", "confidentialitate", "retur"):
        def legal(request: Request, _n=nume_legal):
            return pagina(request, f"{_n}.html")
        app.add_api_route(f"/{nume_legal}", legal, methods=["GET"], response_class=HTMLResponse)

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        # browserele o cer singure pe paginile fără <link rel="icon"> (fișiere, erori JSON)
        return FileResponse(RADACINA / "static" / "favicon.svg", media_type="image/svg+xml",
                            headers={"Cache-Control": "public, max-age=604800"})

    @app.get("/sanatate")
    def sanatate():
        return {"ok": True, "noduri_active": lucrari.noduri_active(baza)}

    @app.get("/robots.txt", response_class=PlainTextResponse)
    def robots():
        return (f"User-agent: *\nDisallow: /panou\nDisallow: /lucrare/\nDisallow: /api/\n"
                f"Disallow: /plata/\nSitemap: {s.url}/sitemap.xml\n")

    @app.get("/sitemap.xml")
    def sitemap():
        pag = ["/", "/preturi", "/intra", "/termeni", "/confidentialitate", "/retur"]
        corp = "".join(f"<url><loc>{s.url}{p}</loc></url>" for p in pag)
        return HTMLResponse('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.'
                            f'sitemaps.org/schemas/sitemap/0.9">{corp}</urlset>',
                            media_type="application/xml")

    @app.get("/admin/palnie", response_class=HTMLResponse)
    def admin_palnie(request: Request):
        u = u_curent(request)
        if not u or u["email"].lower() not in s.admini:
            raise StarletteHTTPException(404, "Pagină inexistentă.")
        with baza.citire() as c:
            stari = {r["stare"]: r["n"] for r in c.execute(
                "SELECT stare, COUNT(*) n FROM lucrari GROUP BY stare")}
            venit = c.execute("SELECT COALESCE(SUM(suma),0) FROM plati WHERE stare='platita'").fetchone()[0]
        d = shutil.disk_usage(s.date)
        disc = {"liber_gb": round(d.free / 1e9, 1), "total_gb": round(d.total / 1e9, 1),
                "ocupat_pct": round(100 * (d.total - d.free) / d.total)}
        return pagina(request, "admin.html", u=u, palnie=evenimente.palnie(baza), stari=stari,
                      venit=venit, noduri=lucrari.noduri_active(baza), disc=disc)

    # ---------- API pentru browser ----------

    async def corp_json(request: Request) -> dict:
        try:
            d = await request.json()
            return d if isinstance(d, dict) else {}
        except (ValueError, UnicodeDecodeError):
            return {}

    def eroare(mesaj: str, cod: int = 400, **extra):
        return JSONResponse({"eroare": mesaj, **extra}, status_code=cod)

    @app.post("/api/cod")
    async def api_cod(request: Request):
        d = await corp_json(request)
        try:
            email = conturi.email_valid(d.get("email"))
            cod = conturi.cere_cod(baza, email, ip(request))
        except conturi.EroareCont as e:
            return eroare(str(e), 429 if "Prea multe" in str(e) else 400)
        try:
            email_trimis.trimite(
                s, email, f"Codul tău AuraClipping: {cod}",
                f"Codul tău de intrare este: {cod}\n\nE valabil 15 minute. Dacă nu l-ai cerut tu, "
                "ignoră acest email.", cheie_unica=f"cod-{email}-{cod}")
        except email_trimis.EroareEmail:
            return eroare("Nu am putut trimite emailul acum. Încearcă din nou peste un minut.", 503)
        evenimente.inregistreaza(baza, "cod_cerut", viz(request))
        return {"ok": True, **({"cod": cod} if s.previzualizare else {})}

    @app.post("/api/intra")
    async def api_intra(request: Request):
        d = await corp_json(request)
        try:
            uid, nou = conturi.verifica_cod(baza, d.get("email"), str(d.get("cod") or ""),
                                            s.minute_gratuite)
        except conturi.EroareCont as e:
            return eroare(str(e))
        if nou:
            evenimente.inregistreaza(baza, "cont_creat", viz(request), uid)
        r = JSONResponse({"ok": True, "urm": _urm_sigur(d.get("urm")), "nou": nou})
        r.set_cookie(COOKIE, conturi.sesiune_noua(baza, uid), max_age=conturi.DURATA_SESIUNE,
                     httponly=True, secure=s.cookie_securizat, samesite="lax", path="/")
        return r

    @app.post("/api/iesi")
    async def api_iesi(request: Request):
        conturi.iesire(baza, request.cookies.get(COOKIE, ""))
        r = JSONResponse({"ok": True})
        r.delete_cookie(COOKIE, path="/")
        return r

    @app.put("/api/incarca")
    async def api_incarca(request: Request, nume: str = "video.mp4"):
        u = u_curent(request)
        if not u:
            return eroare("Intră în cont ca să încarci un video.", 401)
        ext = Path(nume).suffix.lower()
        if ext not in EXT_VIDEO:
            return eroare("Format nerecunoscut. Merg: " + ", ".join(sorted(EXT_VIDEO)), 415)
        maxim = int(s.upload_max_gb * 1024 ** 3)
        declarat = int(request.headers.get("content-length") or 0)
        if declarat > maxim:
            return eroare(f"Fișierul depășește {s.upload_max_gb:g} GB.", 413)
        folder = s.date / "incarcari" / str(u["id"])
        folder.mkdir(parents=True, exist_ok=True)
        fid = secrets.token_urlsafe(12) + ext
        tinta = folder / fid
        scris = await salveaza_flux(request, tinta.with_suffix(ext + ".part"), maxim)
        if scris is None:
            return eroare(f"Fișierul depășește {s.upload_max_gb:g} GB.", 413)
        if scris == 0:
            tinta.with_suffix(ext + ".part").unlink(missing_ok=True)
            return eroare("Fișierul e gol.", 400)
        tinta.with_suffix(ext + ".part").replace(tinta)
        return {"ok": True, "fisier": fid, "marime": scris}

    @app.post("/api/lucrari")
    async def api_lucrare_noua(request: Request):
        u = u_curent(request)
        if not u:
            return eroare("Intră în cont.", 401)
        d = await corp_json(request)
        link, fid = (d.get("link") or "").strip(), (d.get("fisier") or "").strip()
        try:
            if fid:
                if not re.fullmatch(r"[A-Za-z0-9_-]{16}\.[a-z0-9]{2,4}", fid) or not (
                        s.date / "incarcari" / str(u["id"]) / fid).is_file():
                    return eroare("Fișierul încărcat nu mai există. Încarcă-l din nou.")
                tip, sursa, nume = "fisier", fid, (d.get("nume_fisier") or fid)[:200]
            elif link:
                tip, sursa, nume = "link", securitate.valideaza_link(link), link[:200]
                if surse.disponibil() and not surse.platforma(sursa):
                    return eroare(surse.MESAJ_NERECUNOSCUT)
            else:
                return eroare("Pune un link sau alege un fișier video.")
            lid = lucrari.creeaza(baza, u["id"], tip, sursa, nume, d.get("clipuri") or 5,
                                  d.get("durata") or "medii", d.get("cerinta") or "")
        except securitate.LinkInvalid as e:
            return eroare(str(e))
        except lucrari.EroareLucrare as e:
            if e.cod == 402:
                evenimente.inregistreaza(baza, "paywall_vazut", None, u["id"], unde="lucrare_noua")
            return eroare(str(e), e.cod, paywall=e.cod == 402)
        except (TypeError, ValueError):
            return eroare("Date invalide.")
        evenimente.inregistreaza(baza, "lucrare_creata", None, u["id"], tip=tip)
        return {"ok": True, "id": lid}

    def _stare_lucrare(lu: dict, uid: int) -> dict:
        with baza.citire() as c:
            sold = credite.sold(c, uid)["total"]
        rez = {k: lu.get(k) for k in ("id", "stare", "progres", "mesaj", "nume", "minute_necesare",
                                      "minute_rezervate", "filigran", "clipuri")}
        rez["stare_text"] = STARI.get(lu["stare"], lu["stare"])
        rez["sold"] = sold
        rez["inainte"] = lucrari.in_coada_inainte(baza, lu["id"]) if lu["stare"] == "in_coada" else 0
        rez["noduri"] = lucrari.noduri_active(baza)
        rez["clipuri_gata"] = [{**c, "durata_text": _durata_text(c.get("durata")),
                                "url": f"/clip/{lu['id']}/{c['numar']}.mp4"}
                               for c in lu.get("clipuri_gata") or []]
        return rez

    @app.get("/api/lucrari/{lid}")
    def api_lucrare(request: Request, lid: str):
        u = u_curent(request)
        if not u:
            return eroare("Intră în cont.", 401)
        lu = lucrari.una(baza, u["id"], lid)
        if not lu:
            return eroare("Lucrare inexistentă.", 404)
        return _stare_lucrare(lu, u["id"])

    @app.post("/api/lucrari/{lid}/anuleaza")
    def api_anuleaza(request: Request, lid: str):
        u = u_curent(request)
        if not u:
            return eroare("Intră în cont.", 401)
        try:
            lucrari.anuleaza(baza, u["id"], lid)
        except lucrari.EroareLucrare as e:
            return eroare(str(e), e.cod)
        return {"ok": True}

    @app.post("/api/plata")
    async def api_plata(request: Request):
        u = u_curent(request)
        d = await corp_json(request)
        if not u:
            return eroare("Intră în cont ca să plătești.", 401,
                          urm=f"/intra?urm=/preturi%3Fplan%3D{d.get('plan', '')}")
        try:
            url = plati.porneste(baza, s, u, str(d.get("plan") or ""), bool(d.get("acord")),
                                 stripe_client())
        except plati.EroarePlata as e:
            return eroare(str(e), e.cod)
        evenimente.inregistreaza(baza, "checkout_pornit", None, u["id"], plan=d.get("plan"))
        return {"ok": True, "url": url}

    @app.post("/api/portal")
    def api_portal(request: Request):
        u = u_curent(request)
        if not u:
            return eroare("Intră în cont.", 401)
        try:
            return {"ok": True, "url": plati.portal(s, u, stripe_client())}
        except plati.EroarePlata as e:
            return eroare(str(e), e.cod)

    @app.post("/api/eveniment")
    async def api_eveniment(request: Request):
        d = await corp_json(request)
        nume = str(d.get("nume") or "")
        if nume not in evenimente.PERMISE_DIN_BROWSER:
            return eroare("Eveniment necunoscut.")
        u = u_curent(request)
        evenimente.inregistreaza(baza, nume, viz(request), u["id"] if u else None,
                                 detaliu=str(d.get("detaliu") or "")[:60])
        return {"ok": True}

    # ---------- Stripe ----------

    @app.post("/stripe/webhook")
    async def stripe_webhook(request: Request):
        corp = await request.body()
        try:
            rez = plati.notificare(baza, s, corp, request.headers.get("stripe-signature", ""),
                                   stripe_cl)
        except plati.EroarePlata as e:
            return eroare(str(e), e.cod)
        return {"ok": True, "rezultat": rez}

    # ---------- API pentru noduri ----------

    def nod_curent(request: Request):
        auth = request.headers.get("authorization", "")
        return lucrari.nod_din_token(baza, auth[7:].strip() if auth.lower().startswith("bearer ") else "")

    def anunta(uid: int, subiect: str, text: str, cheie: str):
        with baza.citire() as c:
            r = c.execute("SELECT email FROM utilizatori WHERE id=?", (uid,)).fetchone()
        if r:
            with contextlib.suppress(email_trimis.EroareEmail):
                email_trimis.trimite(s, r["email"], subiect, text, cheie_unica=cheie)

    def sterge_sursa(lu: dict):
        if lu.get("sursa_tip") == "fisier":
            (s.date / "incarcari" / str(lu["utilizator_id"]) / lu["sursa"]).unlink(missing_ok=True)

    @app.post("/nod/revendica")
    def nod_revendica(request: Request):
        nod = nod_curent(request)
        if not nod:
            return eroare("Token de nod invalid.", 401)
        lu = lucrari.revendica(baza, nod)
        if not lu:
            return JSONResponse({"lucrare": None})
        return {"lucrare": {k: lu[k] for k in ("id", "sursa_tip", "sursa", "nume", "clipuri",
                                                "durata_clip", "cerinta", "filigran")}
                | {"durata_secunde": lucrari.DURATE[lu["durata_clip"]]}}

    @app.post("/nod/lucrari/{lid}/durata")
    async def nod_durata(request: Request, lid: str):
        nod = nod_curent(request)
        if not nod:
            return eroare("Token de nod invalid.", 401)
        d = await corp_json(request)
        try:
            rez = lucrari.seteaza_durata(baza, lid, nod, float(d.get("secunde") or 0),
                                         str(d.get("titlu") or ""))
        except lucrari.EroareLucrare as e:
            return eroare(str(e), e.cod)
        if not rez["ok"]:
            anunta(rez["utilizator_id"], "Mai ai nevoie de minute pentru videoul tău",
                   f"Videoul are {rez['necesare']} minute, iar în cont mai ai {max(rez['sold'], 0)}.\n\n"
                   f"Alege un pachet sau un abonament și procesarea pornește singură:\n"
                   f"{s.url}/lucrare/{lid}", f"credite-{lid}")
            return JSONResponse({"ok": False, "necesare": rez["necesare"]}, status_code=402)
        return rez

    @app.post("/nod/lucrari/{lid}/progres")
    async def nod_progres(request: Request, lid: str):
        nod = nod_curent(request)
        if not nod:
            return eroare("Token de nod invalid.", 401)
        d = await corp_json(request)
        try:
            lucrari.progres(baza, lid, nod, int(d.get("pct") or 1), str(d.get("mesaj") or ""))
        except lucrari.EroareLucrare as e:
            return eroare(str(e), e.cod)
        return {"ok": True}

    @app.get("/nod/lucrari/{lid}/sursa")
    def nod_sursa(request: Request, lid: str):
        nod = nod_curent(request)
        if not nod:
            return eroare("Token de nod invalid.", 401)
        try:
            lu = lucrari.verifica_nod(baza, lid, nod)
        except lucrari.EroareLucrare as e:
            return eroare(str(e), e.cod)
        cale = s.date / "incarcari" / str(lu["utilizator_id"]) / lu["sursa"]
        if lu["sursa_tip"] != "fisier" or not cale.is_file():
            return eroare("Sursa nu e un fișier încărcat.", 404)
        return FileResponse(cale, media_type="application/octet-stream")

    @app.put("/nod/lucrari/{lid}/clipuri/{numar}")
    async def nod_clip(request: Request, lid: str, numar: int):
        nod = nod_curent(request)
        if not nod:
            return eroare("Token de nod invalid.", 401)
        try:
            lucrari.verifica_nod(baza, lid, nod)
        except lucrari.EroareLucrare as e:
            return eroare(str(e), e.cod)
        if not 1 <= numar <= 50:
            return eroare("Număr de clip invalid.")
        folder = s.date / "clipuri" / lid
        folder.mkdir(parents=True, exist_ok=True)
        tinta = folder / f"{numar}.mp4"
        tmp = tinta.with_suffix(".part")
        scris = await salveaza_flux(request, tmp, CLIP_MAX)
        if scris is None:
            return eroare("Clip prea mare.", 413)
        if scris < 1024:
            tmp.unlink(missing_ok=True)
            return eroare("Clip gol.", 400)
        tmp.replace(tinta)
        try:
            lucrari.adauga_clip(baza, lid, nod, numar, f"{numar}.mp4", scris)
        except lucrari.EroareLucrare as e:
            return eroare(str(e), e.cod)
        return {"ok": True}

    @app.post("/nod/lucrari/{lid}/gata")
    async def nod_gata(request: Request, lid: str):
        nod = nod_curent(request)
        if not nod:
            return eroare("Token de nod invalid.", 401)
        d = await corp_json(request)
        try:
            lu = lucrari.termina(baza, lid, nod, [m for m in d.get("clipuri") or []
                                                  if isinstance(m, dict) and "numar" in m])
        except (lucrari.EroareLucrare, ValueError, TypeError) as e:
            return eroare(str(e), getattr(e, "cod", 400))
        sterge_sursa(lu)
        anunta(lu["utilizator_id"], "Clipurile tale sunt gata",
               f"Clipurile din „{lu.get('nume') or 'videoul tău'}” sunt gata de descărcat:\n"
               f"{s.url}/lucrare/{lid}", f"gata-{lid}")
        return {"ok": True}

    @app.post("/nod/lucrari/{lid}/esec")
    async def nod_esec(request: Request, lid: str):
        nod = nod_curent(request)
        if not nod:
            return eroare("Token de nod invalid.", 401)
        d = await corp_json(request)
        try:
            lu = lucrari.esueaza(baza, lid, nod, str(d.get("mesaj") or "Procesarea a eșuat."))
        except lucrari.EroareLucrare as e:
            return eroare(str(e), e.cod)
        sterge_sursa(lu)
        shutil.rmtree(s.date / "clipuri" / lid, ignore_errors=True)
        return {"ok": True}

    return app
