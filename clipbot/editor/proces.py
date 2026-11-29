"""Leaga totul.
Mod rapid (material cu link): scanare subtitrari YouTube + Most replayed -> alege secțiunile
cu potential -> descarca doar secțiunile -> transcriere fina -> randare -> descriere.
Mod local (fisier fara link): transcrie tot fisierul si alege din el."""
import json
from pathlib import Path

from .. import store
from ..comun import EroareClip, config, info_video
from ..copywriter import sablon
from ..fetcher import download, scan as scanare
from . import aliniere, incadrare, montaj, selectie, subtitrari, transcriere

PRAG = 3.0   # sub acest scor, un moment se pastreaza doar ca rezerva


def _misiune(mid: str):
    cale = store.MISIUNI / mid / "mission.json"
    if not cale.exists():
        raise EroareClip(f"Nu există misiunea '{mid}'. Rulează întâi: python -m clipbot import")
    return cale.parent, json.loads(cale.read_text(encoding="utf-8"))


def _cfg_selectie(cfg: dict, m: dict) -> dict:
    s = dict(cfg["selectie"])
    if m.get("durata_min"):
        s["durata_min"] = max(s["durata_min"], m["durata_min"] + 2)   # marja de siguranta
    if m.get("durata_max"):
        s["durata_max"] = min(s["durata_max"], m["durata_max"] - 3)
    s["durata_tinta"] = min(max(s["durata_tinta"], s["durata_min"]), s["durata_max"])
    return s


def _scrie_json(cale: Path, date) -> None:
    tmp = cale.with_suffix(".tmp")
    tmp.write_text(json.dumps(date, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cale)


def _mmss(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02}"


def _finalizeaza(folder: Path, n: int, rec: dict, m: dict, cfg: dict) -> dict:
    """Randeaza clipul n din inregistrarea salvata (folosita si la refacere)."""
    out = folder / "output"
    sursa = folder / rec["fisier_sursa"]
    info = info_video(sursa)
    baza = out / f"clip_{n:02}"
    cuvinte = json.loads(baza.with_suffix(".words.json").read_text(encoding="utf-8-sig"))
    bucati = [tuple(b) for b in rec["bucati"]]
    print(f"   randez clip_{n:02}.mp4...", flush=True)
    rec["durata"] = montaj.randeaza(sursa, bucati, cuvinte, baza.with_suffix(".mp4"), cfg, info)
    subtitrari.srt(baza.with_suffix(".srt"), cuvinte, cfg)
    d = sablon.descriere(cuvinte, m, rec.get("titlu_sursa", ""))
    baza.with_suffix(".txt").write_text(d["descriere"] + "\n", encoding="utf-8")
    rec.update(hook=d["hook"], hashtaguri=d["hashtaguri"], probleme=list(d["probleme"]))
    lo, hi = m.get("durata_min") or 0, m.get("durata_max") or 1e9
    if not lo <= rec["durata"] <= hi:
        rec["probleme"].append(f"Durata {rec['durata']} s e în afara {lo}-{hi} s.")
    return rec


def _raport(folder: Path, recs: dict) -> Path:
    linii = ["CLIPURI GATA DE POSTAT", "=" * 40, ""]
    for n, r in sorted(recs.items(), key=lambda x: int(x[0])):
        linii += [f"clip_{int(n):02}.mp4  |  {r['durata']} s  |  din podcast "
                  f"{_mmss(r['sursa_start'])}-{_mmss(r['sursa_end'])}",
                  f"  Descriere: clip_{int(n):02}.txt",
                  f"  Început: {r['hook']}"]
        if r.get("caldura") is not None:
            linii.append(f"  Most replayed în zonă: {round(r['caldura'] * 100)}% din vârf")
        linii += [f"  ATENȚIE: {p}" for p in r["probleme"]]
        linii.append("")
    linii += ["Înainte de postare:",
              "- Uită-te la clip și citește subtitrarea; corectează cuvintele greșite în",
              "  clip_XX.words.json, apoi: python -m clipbot refa MISIUNE XX",
              "- Postează de pe contul verificat, după ce ai intrat în campanie.",
              "- Nu adăuga linkuri sau reclame proprii."]
    cale = folder / "output" / "DE_POSTAT.txt"
    cale.write_text("\n".join(linii) + "\n", encoding="utf-8")
    return cale


class _Lucru:
    def __init__(self, mid: str):
        self.cfg = config()
        self.folder, self.m = _misiune(mid)
        self.scfg = _cfg_selectie(self.cfg, self.m)
        self.out = self.folder / "output"
        self.out.mkdir(exist_ok=True)
        self.jurnal = self.out / "clipuri.json"
        self.recs = (json.loads(self.jurnal.read_text(encoding="utf-8"))
                     if self.jurnal.exists() else {})

    def ocupate(self, cheie: str) -> list:
        return [(r["sursa_start"], r["sursa_end"]) for r in self.recs.values()
                if r.get("video_id") == cheie or r.get("fisier_sursa") == cheie]

    def clip(self, sursa: Path, cuvinte: list, c: dict, offset: float, titlu: str,
             video_id: str, extra: dict = None) -> int:
        n = max([int(k) for k in self.recs] + [0]) + 1
        info = info_video(sursa)
        intervale = selectie.intervale(cuvinte, c["i"], c["j"], self.scfg, round(info["fps"]))
        origine = intervale[0][0]
        plan = incadrare.plan(sursa, origine, intervale[-1][1] - origine, info["w"], info["h"])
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


def mod_rapid(L: _Lucru, mid: str, url: str, titlu: str, numar: int) -> int:
    print("1/4 Scanez rapid podcastul (subtitrări YouTube + Most replayed, fără video)...",
          flush=True)
    sc = scanare.scaneaza(mid, url)
    titlu = titlu or sc["titlu"]
    print(f"   {sc['titlu']} ({_mmss(sc['durata'])}) | subtitrare: {sc['subtitrare'] or 'nu'} | "
          f"Most replayed: {'da' if sc['heatmap'] else 'nu'}", flush=True)
    if not sc["cuvinte"] and not sc["heatmap"]:
        return -1
    sectiuni = selectie.alege_sectiuni(sc, numar + 3, L.ocupate(sc["id"]))
    if not sectiuni:
        raise EroareClip("Nu mai găsesc momente noi în acest material.")
    print(f"2/4 Am ales {len(sectiuni)} zone cu potențial:", flush=True)
    for s in sectiuni:
        cald = f", Most replayed {round(s['caldura'] * 100)}%" if s["caldura"] is not None else ""
        print(f"   {_mmss(s['start'])}-{_mmss(s['end'])} (scor {s['scor']}{cald})", flush=True)
    facute, rezerve = 0, []
    for s in sorted(sectiuni, key=lambda x: -x["scor"]):
        if facute == numar:
            break
        print(f"3/4 Descarc doar {_mmss(s['start'])}-{_mmss(s['end'])}...", flush=True)
        try:
            sursa = scanare.descarca_sectiuni(mid, sc, [(s["start"], s["end"])])[0]
        except download.EroareFetch as e:
            print(f"   sar peste: {e}", flush=True)
            continue
        cuvinte = transcriere.cuvinte(sursa, L.cfg)
        cuvinte, decalaj = aliniere.aliniaza(cuvinte, sc["cuvinte"], int(s["start"]))
        alese = selectie.alege(cuvinte, L.scfg, 1, sari_inceput=0, sari_final=0,
                               fara_margini=True)
        if not alese:
            print("   nicio frază completă de 20-60 s aici, trec mai departe", flush=True)
            continue
        c = alese[0]
        offset = decalaj if decalaj is not None else int(s["start"])
        lucru = (c["scor"], sursa, cuvinte, c, offset, s["caldura"])
        if c["scor"] < PRAG:
            print(f"   moment slab (scor {c['scor']}), îl țin ca rezervă", flush=True)
            rezerve.append(lucru)
            continue
        print(f"4/4 Clip din {_mmss(offset + c['start'])} (scor {c['scor']}): încadrez, "
              "subtitrez, scriu descrierea...", flush=True)
        L.clip(sursa, cuvinte, c, offset, titlu, sc["id"], {"caldura": s["caldura"]})
        facute += 1
    for scor, sursa, cuvinte, c, offset, caldura in sorted(rezerve, key=lambda x: -x[0]):
        if facute == numar:
            break
        print(f"4/4 Folosesc o rezervă (scor {scor})...", flush=True)
        L.clip(sursa, cuvinte, c, offset, titlu, sc["id"], {"caldura": caldura})
        facute += 1
    return facute


def mod_local(L: _Lucru, mat: dict, numar: int) -> int:
    sursa = L.folder / mat["fisier"]
    print(f"1/3 Transcriu tot fișierul {sursa.name}...", flush=True)
    cuvinte = transcriere.cuvinte(sursa, L.cfg)
    alese = selectie.alege(cuvinte, L.scfg, numar, L.ocupate(mat["fisier"]))
    print(f"2/3 Am ales {len(alese)} momente.", flush=True)
    for c in alese:
        L.clip(sursa, cuvinte, c, 0.0, mat.get("titlu", ""), mat["fisier"])
    return len(alese)


def fa_clipuri(mid: str, numar: int = None, link: str = None) -> Path:
    L = _Lucru(mid)
    numar = numar or L.scfg["clipuri"]
    mat = _material(L.m, link)
    facute = mod_rapid(L, mid, mat["url"], mat.get("titlu", ""), numar) if mat.get("url") else -1
    if facute == -1:
        if not mat.get("fisier"):
            if not mat.get("url"):
                raise EroareClip("Materialul nu are link sau fișier.")
            print("Videoul nu are subtitrări în română și nici Most replayed; "
                  "îl descarc întreg.", flush=True)
            fisier = download.descarca(mid, mat["url"])
            mat = {**mat, "fisier": fisier.relative_to(L.folder).as_posix()}
        facute = mod_local(L, mat, numar)
    if not facute:
        raise EroareClip("Nu am reușit să fac niciun clip din acest material.")
    return _raport(L.folder, L.recs)


def refa(mid: str, n: int) -> Path:
    """Re-randeaza un clip dupa corectarea manuala a clip_XX.words.json."""
    L = _Lucru(mid)
    if str(n) not in L.recs:
        raise EroareClip(f"Nu există clip_{n:02} în misiunea {mid}.")
    L.recs[str(n)] = _finalizeaza(L.folder, n, L.recs[str(n)], L.m, L.cfg)
    _scrie_json(L.jurnal, L.recs)
    return _raport(L.folder, L.recs)
