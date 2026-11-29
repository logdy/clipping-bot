"""Leaga totul.
Mod rapid (material cu link): scanare (subtitrari, Most replayed, volum) -> alege secțiunile
cu potential -> descarca doar secțiunile -> transcriere fina -> randare -> descriere.
Mod local (fisier): materialele scurte se transcriu intregi; la cele lungi se cauta intai
momentele aprinse dupa volum si se transcriu doar ele."""
import json
from pathlib import Path

from .. import store
from ..comun import EroareClip, config, energie, info_video
from ..copywriter import sablon
from ..fetcher import download, scan as scanare
from . import aliniere, incadrare, montaj, selectie, subtitrari, transcriere
from .lexicon import TOATE_FILTRELE, detecteaza_tema

PRAG = 3.0          # sub acest scor, un moment se pastreaza doar ca rezerva
SCURT = 600         # materialele mai scurte (secunde) se descarca si se transcriu intregi


def _misiune(mid: str):
    cale = store.MISIUNI / mid / "mission.json"
    if not cale.exists():
        raise EroareClip(f"Nu există misiunea '{mid}'. Rulează întâi: python -m clipbot import")
    return cale.parent, json.loads(cale.read_text(encoding="utf-8"))


def _cfg_selectie(cfg: dict, m: dict) -> dict:
    s = dict(cfg["selectie"])
    liber = m.get("platforma") == "liber"
    if m.get("tema") == "gaming":
        s["durata_tinta"] = min(s["durata_tinta"], 30)     # clipurile de stream: scurte
    if m.get("durata_min"):
        s["durata_min"] = m["durata_min"] if liber else max(s["durata_min"], m["durata_min"] + 2)
    if m.get("durata_max"):
        s["durata_max"] = m["durata_max"] if liber else min(s["durata_max"], m["durata_max"] - 3)
    s["durata_tinta"] = min(max(s["durata_tinta"], s["durata_min"]), s["durata_max"])
    exclude = m.get("exclude")
    s["exclude"] = list(TOATE_FILTRELE if exclude is None else exclude)
    s["tema"] = m.get("tema") if m.get("tema") not in (None, "auto") else "general"
    s["limba"] = _limba(m) or "ro"
    return s


def _limba(m: dict):
    lb = m.get("limba_detectata") or m.get("limba")
    return None if lb in (None, "", "auto") else lb


def _scrie_json(cale: Path, date) -> None:
    tmp = cale.with_suffix(".tmp")
    tmp.write_text(json.dumps(date, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cale)


def _mmss(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t // 60 % 60:02}:{t % 60:02}" if t >= 3600 else f"{t // 60}:{t % 60:02}"


def _cfg_randare(cfg: dict, m: dict) -> dict:
    cenzura = m.get("cenzura", m.get("platforma") == "liber")
    return {**cfg, "subtitrari": {**cfg["subtitrari"],
                                  "cenzura": (_limba(m) or "ro") if cenzura else None}}


def _finalizeaza(folder: Path, n: int, rec: dict, m: dict, cfg: dict) -> dict:
    """Randeaza clipul n din inregistrarea salvata (folosita si la refacere)."""
    out = folder / "output"
    sursa = folder / rec["fisier_sursa"]
    info = info_video(sursa)
    baza = out / f"clip_{n:02}"
    cuvinte = json.loads(baza.with_suffix(".words.json").read_text(encoding="utf-8-sig"))
    bucati = [tuple(b) for b in rec["bucati"]]
    cfg = _cfg_randare(cfg, m)
    print(f"   randez clip_{n:02}.mp4...", flush=True)
    rec["durata"] = montaj.randeaza(sursa, bucati, cuvinte, baza.with_suffix(".mp4"), cfg, info)
    subtitrari.srt(baza.with_suffix(".srt"), cuvinte, cfg)
    d = sablon.descriere(cuvinte, m, rec.get("titlu_sursa", ""))
    baza.with_suffix(".txt").write_text(d["descriere"] + "\n", encoding="utf-8")
    rec.update(hook=d["hook"], hashtaguri=d["hashtaguri"], probleme=list(d["probleme"]),
               incadrare=sorted({b[2] for b in bucati}))
    lo, hi = m.get("durata_min") or 0, m.get("durata_max") or 1e9
    if not lo <= rec["durata"] <= hi:
        rec["probleme"].append(f"Durata {rec['durata']} s e în afara {lo}-{hi} s.")
    return rec


NUME_MOD = {"crop": "decupaj pe față", "fit": "imagine întreagă", "stream": "facecam + joc"}


def _raport(folder: Path, recs: dict) -> Path:
    linii = ["CLIPURI GATA DE POSTAT", "=" * 40, ""]
    for n, r in sorted(recs.items(), key=lambda x: int(x[0])):
        linii += [f"clip_{int(n):02}.mp4  |  {r['durata']} s  |  din sursă "
                  f"{_mmss(r['sursa_start'])}-{_mmss(r['sursa_end'])}",
                  f"  Descriere: clip_{int(n):02}.txt",
                  f"  Început: {r['hook']}"]
        if r.get("incadrare"):
            linii.append("  Încadrare: " + ", ".join(NUME_MOD.get(x, x) for x in r["incadrare"]))
        if r.get("caldura") is not None:
            linii.append(f"  Most replayed în zonă: {round(r['caldura'] * 100)}% din vârf")
        if r.get("energie") is not None:
            linii.append(f"  Intensitate (volum, reacții): {round(r['energie'] * 100)}%")
        linii += [f"  ATENȚIE: {p}" for p in r["probleme"]]
        linii.append("")
    linii += ["Înainte de postare:",
              "- Uită-te la clip și citește subtitrarea; corectează cuvintele greșite în",
              "  clip_XX.words.json, apoi: python -m clipbot refa MISIUNE XX",
              "- Postează doar materiale pe care ai voie să le folosești (campanie, licență",
              "  sau acordul creatorului).",
              "- Nu adăuga linkuri sau reclame proprii."]
    cale = folder / "output" / "DE_POSTAT.txt"
    cale.write_text("\n".join(linii) + "\n", encoding="utf-8")
    return cale


class _Lucru:
    def __init__(self, mid: str):
        self.mid = mid
        self.cfg = config()
        self.folder, self.m = _misiune(mid)
        self.scfg = _cfg_selectie(self.cfg, self.m)
        self.out = self.folder / "output"
        self.out.mkdir(exist_ok=True)
        self.jurnal = self.out / "clipuri.json"
        self.recs = (json.loads(self.jurnal.read_text(encoding="utf-8"))
                     if self.jurnal.exists() else {})

    @property
    def limba(self):
        return _limba(self.m)

    @property
    def prompt(self):
        """Indiciul pentru Whisper din config e scris pentru podcasturile campaniilor."""
        return "" if self.m.get("platforma") == "liber" else None

    @property
    def mod_incadrare(self) -> str:
        mod = self.m.get("incadrare") or "auto"
        if mod == "auto":
            return "stream" if self.scfg["tema"] == "gaming" else "auto"
        return {"fata": "auto"}.get(mod, mod)

    def actualizeaza(self, **date) -> None:
        """Salveaza in mission.json ce s-a aflat la scanare (limba, tema, canal)."""
        date = {k: v for k, v in date.items() if v and self.m.get(k) != v}
        if not date:
            return
        self.m.update(date)
        cale = self.folder / "mission.json"
        disc = json.loads(cale.read_text(encoding="utf-8"))
        disc.update(date)
        _scrie_json(cale, disc)
        self.scfg = _cfg_selectie(self.cfg, self.m)

    def ocupate(self, cheie: str) -> list:
        return [(r["sursa_start"], r["sursa_end"]) for r in self.recs.values()
                if r.get("video_id") == cheie or r.get("fisier_sursa") == cheie]

    def clip(self, sursa: Path, cuvinte: list, c: dict, offset: float, titlu: str,
             video_id: str, extra: dict = None) -> int:
        n = max([int(k) for k in self.recs] + [0]) + 1
        info = info_video(sursa)
        intervale = selectie.intervale(cuvinte, c["i"], c["j"], self.scfg, round(info["fps"]))
        origine = intervale[0][0]
        plan = incadrare.plan(sursa, origine, intervale[-1][1] - origine, info["w"], info["h"],
                              self.mod_incadrare)
        bucati = montaj.bucati_cu_cadre(intervale, plan, origine)
        _scrie_json((self.out / f"clip_{n:02}").with_suffix(".words.json"),
                    selectie.remapeaza(cuvinte, c["i"], c["j"], bucati))
        rec = {"fisier_sursa": Path(sursa).resolve().relative_to(self.folder.resolve()).as_posix(),
               "titlu_sursa": titlu,
               "video_id": video_id, "sursa_start": round(offset + c["start"], 2),
               "sursa_end": round(offset + c["end"], 2), "scor": c["scor"],
               "bucati": [list(b) for b in bucati], "text": c["text"], **(extra or {})}
        self.recs[str(n)] = _finalizeaza(self.folder, n, rec, self.m, self.cfg)
        _scrie_json(self.jurnal, self.recs)
        return n


def _material(m: dict, link: str = None) -> dict:
    if link:
        return {"titlu": "", "url": link}
    materiale = m.get("materiale", [])
    cu_link = [x for x in materiale if x.get("url")]
    cu_fisier = [x for x in materiale if x.get("fisier")]
    if cu_link:
        return cu_link[-1]
    if cu_fisier:
        return cu_fisier[-1]
    raise EroareClip("Misiunea nu are niciun material cu link sau fișier. "
                     "Dă-i un link din lista campaniei.")


def _din_sectiuni(L: _Lucru, sectiuni: list, numar: int, pregateste, titlu: str,
                  cheie: str) -> int:
    """Pentru fiecare secțiune (cele mai promitatoare intai): pregateste(s) ->
    (fisier, cuvinte, offset); alege cea mai buna fraza completa; randeaza.
    Momentele slabe raman rezerve, folosite doar daca nu ajung cele bune.
    Intoarce numarul de clipuri, sau -1 daca nicio secțiune nu s-a putut descarca."""
    facute, rezerve, esecuri = 0, [], 0
    for s in sorted(sectiuni, key=lambda x: -x["scor"]):
        if facute == numar:
            break
        try:
            sursa, cuvinte, offset = pregateste(s)
        except download.EroareFetch as e:
            print(f"   sar peste: {e}", flush=True)
            esecuri += 1
            continue
        alese = selectie.alege(cuvinte, L.scfg, 1, sari_inceput=0, sari_final=0,
                               fara_margini=True)
        if not alese:
            print(f"   nicio frază completă de {L.scfg['durata_min']}-{L.scfg['durata_max']} s "
                  "aici, trec mai departe", flush=True)
            continue
        c = alese[0]
        extra = {"caldura": s.get("caldura"), "energie": s.get("energie")}
        lucru = (c["scor"], sursa, cuvinte, c, offset, extra)
        if c["scor"] < PRAG:
            print(f"   moment slab (scor {c['scor']}), îl țin ca rezervă", flush=True)
            rezerve.append(lucru)
            continue
        print(f"4/4 Clip din {_mmss(offset + c['start'])} (scor {c['scor']}): încadrez, "
              "subtitrez, scriu descrierea...", flush=True)
        L.clip(sursa, cuvinte, c, offset, titlu, cheie, extra)
        facute += 1
    for scor, sursa, cuvinte, c, offset, extra in sorted(rezerve, key=lambda x: -x[0]):
        if facute == numar:
            break
        print(f"4/4 Folosesc o rezervă (scor {scor})...", flush=True)
        L.clip(sursa, cuvinte, c, offset, titlu, cheie, extra)
        facute += 1
    if facute == 0 and esecuri and esecuri == len(sectiuni):
        return -1
    return facute


def _afiseaza_sectiuni(sectiuni: list) -> None:
    print(f"2/4 Am ales {len(sectiuni)} zone cu potențial:", flush=True)
    for s in sectiuni:
        semne = []
        if s.get("caldura") is not None:
            semne.append(f"Most replayed {round(s['caldura'] * 100)}%")
        if s.get("energie") is not None:
            semne.append(f"intensitate {round(s['energie'] * 100)}%")
        print(f"   {_mmss(s['start'])}-{_mmss(s['end'])} (scor {s['scor']}"
              + (", " + ", ".join(semne) if semne else "") + ")", flush=True)


def mod_rapid(L: _Lucru, url: str, titlu: str, numar: int) -> int:
    print("1/4 Scanez rapid materialul (subtitrări, Most replayed, volum; fără video)...",
          flush=True)
    sc = scanare.scaneaza(L.mid, url, limba=L.m.get("limba") or "auto",
                          cu_energie=True if L.scfg["tema"] == "gaming" else None)
    tema = L.m.get("tema")
    if tema in (None, "auto"):
        tema = detecteaza_tema(sc["titlu"], sc.get("categorii", []), sc.get("taguri", []))
    L.actualizeaza(limba_detectata=sc.get("limba"), tema=tema,
                   canal=sc.get("canal") if L.m.get("platforma") == "liber" else None)
    titlu = titlu or sc["titlu"]
    print(f"   {sc['titlu']} ({_mmss(sc['durata'])}) | limba: {sc.get('limba') or '?'} | "
          f"subtitrare: {sc['subtitrare'] or 'nu'} | Most replayed: "
          f"{'da' if sc['heatmap'] else 'nu'} | volum: {'da' if sc.get('energie') else 'nu'} | "
          f"temă: {L.scfg['tema']}", flush=True)
    if sc["durata"] and sc["durata"] <= SCURT:
        print("   Material scurt: îl descarc întreg.", flush=True)
        return -1
    if not sc["cuvinte"] and not sc["heatmap"] and not sc.get("energie"):
        print("   Nu am subtitrări, Most replayed sau volum: îl descarc întreg.", flush=True)
        return -1
    sectiuni = selectie.alege_sectiuni(sc, numar + 3, L.ocupate(sc["id"]), cfg=L.scfg)
    if not sectiuni:
        raise EroareClip("Nu mai găsesc momente noi în acest material.")
    _afiseaza_sectiuni(sectiuni)

    def pregateste(s):
        print(f"3/4 Descarc doar {_mmss(s['start'])}-{_mmss(s['end'])}...", flush=True)
        sursa = scanare.descarca_sectiuni(L.mid, sc, [(s["start"], s["end"])])[0]
        cuvinte, lb = transcriere.transcrie(sursa, L.cfg, L.limba, prompt=L.prompt)
        if not L.limba and lb:
            L.actualizeaza(limba_detectata=lb)
        cuvinte, decalaj = aliniere.aliniaza(cuvinte, sc["cuvinte"], int(s["start"]),
                                             limba=L.limba)
        return sursa, cuvinte, decalaj if decalaj is not None else int(s["start"])

    return _din_sectiuni(L, sectiuni, numar, pregateste, titlu, sc["id"])


def mod_local(L: _Lucru, mat: dict, numar: int) -> int:
    sursa = L.folder / mat["fisier"]
    durata = info_video(sursa)["durata"]
    titlu = mat.get("titlu", "")
    if durata <= SCURT * 1.2:
        print(f"1/3 Transcriu tot fișierul {sursa.name}...", flush=True)
        cuvinte, lb = transcriere.transcrie(sursa, L.cfg, L.limba, prompt=L.prompt)
        L.actualizeaza(limba_detectata=lb)
        alese = selectie.alege(cuvinte, L.scfg, numar, L.ocupate(mat["fisier"]),
                               sari_inceput=min(90, durata * 0.05),
                               sari_final=min(60, durata * 0.04))
        print(f"2/3 Am ales {len(alese)} momente.", flush=True)
        for c in alese:
            print(f"3/3 Clip din {_mmss(c['start'])} (scor {c['scor']})...", flush=True)
            L.clip(sursa, cuvinte, c, 0.0, titlu, mat["fisier"])
        return len(alese)
    # material lung: momentele aprinse dupa volum, apoi transcriere doar acolo
    print(f"1/4 Citesc volumul din {sursa.name} ({_mmss(durata)}), fără să transcriu tot...",
          flush=True)
    sc = {"durata": durata, "cuvinte": [], "heatmap": [], "energie": energie(sursa)}
    sectiuni = selectie.alege_sectiuni(sc, numar + 3, L.ocupate(mat["fisier"]), cfg=L.scfg)
    if not sectiuni:
        raise EroareClip("Nu găsesc momente noi în acest fișier.")
    _afiseaza_sectiuni(sectiuni)

    def pregateste(s):
        print(f"3/4 Transcriu {_mmss(s['start'])}-{_mmss(s['end'])}...", flush=True)
        cuvinte, lb = transcriere.transcrie(sursa, L.cfg, L.limba, start=s["start"],
                                            durata=s["end"] - s["start"], prompt=L.prompt)
        if not L.limba and lb:
            L.actualizeaza(limba_detectata=lb)
        a = s["start"]
        return sursa, [{**w, "s": round(w["s"] + a, 3), "e": round(w["e"] + a, 3)}
                       for w in cuvinte], 0.0

    return _din_sectiuni(L, sectiuni, numar, pregateste, titlu, mat["fisier"])


def fa_clipuri(mid: str, numar: int = None, link: str = None) -> Path:
    L = _Lucru(mid)
    numar = numar or L.scfg["clipuri"]
    mat = _material(L.m, link)
    facute = mod_rapid(L, mat["url"], mat.get("titlu", ""), numar) if mat.get("url") else -1
    if facute == -1:
        if not mat.get("fisier"):
            if not mat.get("url"):
                raise EroareClip("Materialul nu are link sau fișier.")
            print("Descarc tot materialul...", flush=True)
            fisier = download.descarca(mid, mat["url"])
            mat = {**mat, "fisier": fisier.relative_to(L.folder).as_posix()}
        facute = mod_local(L, mat, numar)
    if not facute:
        raise EroareClip("Nu am reușit să fac niciun clip din acest material "
                         f"(fraze complete de {L.scfg['durata_min']}-{L.scfg['durata_max']} s). "
                         "Încearcă altă durată, de exemplu --durata 15-60.")
    return _raport(L.folder, L.recs)


def refa(mid: str, n: int) -> Path:
    """Re-randeaza un clip dupa corectarea manuala a clip_XX.words.json."""
    L = _Lucru(mid)
    if str(n) not in L.recs:
        raise EroareClip(f"Nu există clip_{n:02} în misiunea {mid}.")
    L.recs[str(n)] = _finalizeaza(L.folder, n, L.recs[str(n)], L.m, L.cfg)
    _scrie_json(L.jurnal, L.recs)
    return _raport(L.folder, L.recs)
