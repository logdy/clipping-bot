"""Leaga totul intr-un flux rapid si curat:
- Mod rapid (link): scanare prosodica audio + subtitrari (sau pre-transcriere rapida pe pista
  audio mica daca site-ul nu are subtitrari) -> scor WOW multimodal (0-100) -> descarca DOAR
  sectiunile alese -> transcriere fina -> randare Single-Pass.
- Mod local (fisier): mod Hibrid Rapid pe fisiere lungi (analiza audio prosodica + dinamica
  vizuala + pre-transcriere rapida pe tot fisierul -> scor WOW -> transcriere fina doar pe
  clipurile castigatoare).
- Include functie de re-randare interactiva pentru Studio Web (cuvinte, trim start/end, stil,
  incadrare)."""
import json
import shutil
import time
from pathlib import Path

from .. import store
from ..comun import EroareClip, config, info_video
from ..copywriter import sablon
from ..fetcher import download, scan as scanare
from . import (aliniere, analiza_wow, cadre, descriere_ai, gemini, incadrare, inceput, llm,
               momente_gemini, montaj, selectie, subtitrari, titlu_hook, transcriere)
from . import lexicon
from .lexicon import TOATE_FILTRELE, detecteaza_tema

PRAG = 3.0          # sub acest scor, un moment se pastreaza doar ca rezerva
SCURT = 600         # materialele mai scurte (secunde) se transcriu direct fin


def _misiune(mid: str):
    cale = store.MISIUNI / mid / "mission.json"
    if not cale.exists():
        raise EroareClip(f"Nu există misiunea '{mid}'. Rulează întâi: python -m clipbot import")
    return cale.parent, json.loads(cale.read_text(encoding="utf-8"))


def _rezolva_sursa(folder: Path, cale_str: str) -> Path:
    p = Path(cale_str)
    if p.is_absolute() and p.exists():
        return p
    return folder / p


def _salveaza_cale_sursa(folder: Path, sursa: Path) -> str:
    try:
        return Path(sursa).resolve().relative_to(folder.resolve()).as_posix()
    except ValueError:
        return Path(sursa).resolve().as_posix()


def _cfg_selectie(cfg: dict, m: dict) -> dict:
    s = dict(cfg["selectie"])
    liber = m.get("platforma") == "liber"
    if m.get("tema") == "gaming":
        s["durata_tinta"] = min(s["durata_tinta"], 30)
    # Durata ceruta inlocuieste valorile implicite din config (nu se intersecteaza cu ele: o
    # campanie de 60-200 s iesea altfel cu maxim 75 s). La campanii, o mica marja de siguranta.
    if m.get("durata_min"):
        s["durata_min"] = m["durata_min"] if liber else m["durata_min"] + 2
    if m.get("durata_max"):
        s["durata_max"] = m["durata_max"] if liber else m["durata_max"] - 3
    if s["durata_max"] < s["durata_min"] + 10:
        s["durata_max"] = s["durata_min"] + max(10, s["durata_min"])
    if m.get("durata_min") or m.get("durata_max"):
        # Interval cerut de utilizator: tinta = mijlocul lui (nu valoarea implicita din config),
        # iar lungimea o decide ideea, nu o tinta fixa.
        s["durata_tinta"] = (s["durata_min"] + s["durata_max"]) / 2
        s["interval_utilizator"] = True
    s["durata_tinta"] = min(max(s["durata_tinta"], s["durata_min"]), s["durata_max"])
    exclude = m.get("exclude")
    s["exclude"] = list(TOATE_FILTRELE if exclude is None else exclude)
    s["tema"] = m.get("tema") if m.get("tema") not in (None, "auto") else "general"
    s["limba"] = _limba(m) or "ro"
    s["cerinta"] = (m.get("cerinta") or "").strip()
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


def _cfg_randare(cfg: dict, m: dict, rec: dict = None) -> dict:
    cenzura = m.get("cenzura", m.get("platforma") == "liber")
    sub = dict(cfg["subtitrari"])
    if m.get("stil_subtitrari"):
        sub.update({k: v for k, v in m["stil_subtitrari"].items() if v is not None})
    if rec and rec.get("stil_subtitrari"):
        sub.update({k: v for k, v in rec["stil_subtitrari"].items() if v is not None})
    if "cenzura_fortata" in sub:
        cenzura = bool(sub.pop("cenzura_fortata"))
    sub["cenzura"] = (_limba(m) or "ro") if cenzura else None
    return {**cfg, "subtitrari": sub}


def _meta_ai(rec: dict, cuvinte: list, m: dict, forteaza: bool = False) -> None:
    """Titlu pe ecran + descriere + hashtaguri scrise de AI-ul local. Se cere O SINGURA data per
    clip (re-randarea din Studio nu mai apeleaza AI-ul); `forteaza` = regenerare la cerere.
    Fara AI local, clipul ramane cu descrierea din sablon si fara titlu pe ecran."""
    if rec.get("meta_ai") and not forteaza:
        return
    text = " ".join(w["t"] for w in cuvinte)
    flux = rec.setdefault("ai_flux", {})
    if gemini.disponibil():
        try:
            g = descriere_ai.genereaza(text, _limba(m) or "ro", rec.get("motiv_wow") or "",
                                       m.get("persoane") or [], rec.get("titlu_sursa", ""))
            if g["descriere"]:
                # titlul de ecran il scrie Gemini separat (cu cadre); AI-ul local nu mai porneste
                rec["meta_ai"] = {"descriere": g["descriere"], "hashtaguri": g["hashtaguri"],
                                  "titlu": "", "cuvinte_cheie": [], "de": "gemini",
                                  "respins": g["respins"], "model": g.get("model") or ""}
                flux["descriere"] = "gemini"
                flux["descriere_model"] = g.get("model") or ""
                return
        except gemini.EroareGemini as e:
            mesaj = gemini.MESAJE.get(e.motiv, str(e))
            if mesaj not in flux.setdefault("avertismente", []):
                flux["avertismente"].append(mesaj)
    r = llm.titlu_descriere(text, _limba(m) or "ro", rec.get("titlu_sursa", ""),
                            m.get("cerinta", ""), m.get("hashtaguri") or [],
                            motiv=rec.get("motiv_wow") or "")
    rec["meta_ai"] = r or {}
    flux["descriere"] = "local" if r else "reguli"
    flux["descriere_model"] = (llm.disponibil(afiseaza=False) or "") if r else ""
    if r:
        titlu = (rec.get("titlu_llm") or r["titlu"] or "").strip()
        if m.get("cenzura", m.get("platforma") == "liber"):
            titlu = lexicon.cenzureaza(titlu, _limba(m) or "ro")
        if forteaza or "titlu_ecran" not in rec:
            rec["titlu_ecran"] = titlu
        if not rec.get("cuvinte_cheie"):
            rec["cuvinte_cheie"] = r.get("cuvinte_cheie") or []


def _titlu_pe_video(rec: dict, cfg: dict) -> bool:
    """Clipurile noi: [titlu] pe_video (implicit da, si fara subtitrari). Clipurile vechi fara
    cheie aveau titlul in subtitrari: il pastram doar daca aveau subtitrarile pe video."""
    if not bool((cfg.get("subtitrari") or {}).get("titlu_ecran", True)):
        return False
    if "titlu_pe_video" in rec:
        return bool(rec["titlu_pe_video"])
    return bool(rec.get("subtitrari_pe_video", True))


def _text_clip(cuvinte: list) -> str:
    return " ".join(w["t"] for w in cuvinte)


def _titlu_hook(rec: dict, curat: Path, cuvinte: list, m: dict, cfg: dict,
                forteaza: bool = False, nou: bool = False) -> None:
    """5 variante de titlu (Gemini, cu 4 cadre din clipul curat) + alegerea verificata; fara
    Gemini, titlul AI-ului local trecut prin aceeasi verificare (titlu_hook.verifica). Se face o
    singura data pe clip; un titlu ales/scris de utilizator nu se inlocuieste singur."""
    if "titlu_variante" in rec and not forteaza:
        return
    text = _text_clip(cuvinte)
    if not nou and not forteaza:
        # clip vechi re-randat: titlul lui ramane (nu-l schimbam pe nesimtite); variante noi
        # se cer din Studio cu „Variante noi”
        vechi = (rec.get("titlu_ecran") or "").strip()
        rec["titlu_variante"] = [{"text": vechi, "stil": rec.get("titlu_stil") or "local",
                                  "ok": True, "motiv": ""}] if vechi else []
        return
    persoane = m.get("persoane") or []
    flux = rec.setdefault("ai_flux", {})
    if gemini.disponibil():
        try:
            jpg = cadre.jpeguri(curat, cadre.timpi_uniformi(0, rec.get("durata") or 30, 4), 640)
            r = titlu_hook.genereaza(jpg, text, persoane, _limba(m) or "ro",
                                     motiv=rec.get("motiv_wow") or "")
            rec["titlu_variante"] = r["variante"]
            rec["titlu_etichete"] = r["etichete"]
            if r["ales"] is not None:
                ales = r["variante"][r["ales"]]
                rec.update(titlu_ecran=ales["text"], titlu_stil=ales["stil"], titlu_ales_de="gemini")
            else:
                rec.update(titlu_ecran="", titlu_stil="", titlu_ales_de="gemini")
            flux["titlu"] = "gemini"
            flux["titlu_model"] = r.get("model") or ""
            flux["titlu_model_verificare"] = r.get("model_verificare") or ""
            return
        except gemini.EroareGemini as e:
            mesaj = gemini.MESAJE.get(e.motiv, str(e))
            if mesaj not in flux.setdefault("avertismente", []):
                flux["avertismente"].append(mesaj)
    elif gemini.are_cheie() or not gemini.setari().get("activ"):
        pass
    else:
        if gemini.MESAJE["cheie_lipsa"] not in flux.setdefault("avertismente", []):
            flux["avertismente"].append(gemini.MESAJE["cheie_lipsa"])
    local = (rec.get("titlu_ecran") or "").strip()
    if not local and (rec.get("meta_ai") or {}).get("de") == "gemini":
        # descrierea a venit de la Gemini (AI-ul local n-a pornit), dar titlul n-a mers: il cerem acum
        r = llm.titlu_descriere(text, _limba(m) or "ro", rec.get("titlu_sursa", ""),
                                m.get("cerinta", ""), m.get("hashtaguri") or [],
                                motiv=rec.get("motiv_wow") or "")
        local = ((r or {}).get("titlu") or "").strip()
    ok, de_ce = titlu_hook.verifica(local, text, persoane) if local else (False, "")
    rec["titlu_variante"] = ([{"text": local, "stil": "local", "ok": ok, "motiv": de_ce}]
                             if local else [])
    rec.update(titlu_ecran=local if ok else "", titlu_stil="local" if ok else "",
               titlu_ales_de="local")
    flux["titlu"] = "local" if local else "niciunul"
    flux["titlu_model"] = (llm.disponibil(afiseaza=False) or "") if local else ""
    flux.pop("titlu_model_verificare", None)


def _aplica_peste_curat(baza: Path, rec: dict, cuvinte: list, m: dict, cfg: dict) -> None:
    """clip_XX.curat.mp4 -> clip_XX.mp4 cu subtitrari si/sau titlul hook. Copia curata ramane
    (pentru „Scoate subtitrarile”, alt titlu, fara sursa). Fara nimic de pus: clipul = copia."""
    curat, mp4 = baza.with_suffix(".curat.mp4"), baza.with_suffix(".mp4")
    pe_sub = bool(rec.get("subtitrari_pe_video", True))
    titlu = (rec.get("titlu_ecran") or "").strip() if _titlu_pe_video(rec, cfg) else ""
    if m.get("cenzura", m.get("platforma") == "liber") and titlu:
        titlu = lexicon.cenzureaza(titlu, _limba(m) or "ro")
    cfg_r = {**_cfg_randare(cfg, m, rec), "titlu_ecran": "",
             "cuvinte_cheie": rec.get("cuvinte_cheie") or []}
    rec["titlu_ars"] = bool(titlu)
    if not (pe_sub or titlu):
        shutil.copy2(curat, mp4)
        return
    print(f"   pun {'subtitrările' if pe_sub else ''}{' și ' if pe_sub and titlu else ''}"
          f"{'titlul' if titlu else ''} peste {mp4.name}...", flush=True)
    montaj.arde_pe_clip(curat, cuvinte, rec["bucati"], rec["durata"], mp4, cfg_r,
                        titlu=titlu, subtitrari_pe_video=pe_sub)


def _finalizeaza(folder: Path, n: int, rec: dict, m: dict, cfg: dict,
                 regenereaza_meta: bool = False, nou: bool = False) -> dict:
    """Randeaza clipul n din inregistrarea salvata (folosita si la refacere / Studio Web)."""
    out = folder / "output"
    sursa = _rezolva_sursa(folder, rec["fisier_sursa"])
    info = info_video(sursa)
    baza = out / f"clip_{n:02}"
    cuvinte = json.loads(baza.with_suffix(".words.json").read_text(encoding="utf-8-sig"))
    bucati = []
    for b in rec["bucati"]:
        bucati.append((b[0], b[1], b[2], b[3]))
    cfg_r = _cfg_randare(cfg, m, rec)
    _meta_ai(rec, cuvinte, m, forteaza=regenereaza_meta)
    cfg_r = {**cfg_r, "titlu_ecran": "", "cuvinte_cheie": rec.get("cuvinte_cheie") or []}
    # 1) clipul CURAT (fara subtitrari si fara titlu); subtitrarile si titlul se pun peste el
    # (montaj.arde_pe_clip), la fel ca pe calculatorul fara sursa. Se scrie intai in .tmp:
    # daca FFmpeg cade, clipul si copia curata raman cum erau.
    cfg_baza = {**cfg_r, "subtitrari": {**cfg_r["subtitrari"], "pe_video": False}}
    tmp = baza.with_suffix(".tmp.mp4")
    print(f"   randez clip_{n:02}.mp4 (Single-Pass)...", flush=True)
    rec["durata"] = montaj.randeaza(sursa, bucati, cuvinte, tmp, cfg_baza, info)
    tmp.replace(baza.with_suffix(".curat.mp4"))
    # 2) titlul hook (Gemini cu cadre din clipul curat; altfel cel al AI-ului local)
    _titlu_hook(rec, baza.with_suffix(".curat.mp4"), cuvinte, m, cfg, nou=nou)
    # 3) subtitrarile si titlul peste clipul curat
    _aplica_peste_curat(baza, rec, cuvinte, m, cfg)
    subtitrari.srt(baza.with_suffix(".srt"), cuvinte, cfg_r)
    d = sablon.descriere(cuvinte, m, rec.get("titlu_sursa", ""), meta_ai=rec.get("meta_ai"))
    baza.with_suffix(".txt").write_text(d["descriere"] + "\n", encoding="utf-8")
    rec.update(hook=d["hook"], descriere=d["descriere"], hashtaguri=d["hashtaguri"],
               probleme=list(d["probleme"]),
               incadrare=sorted({b[2] for b in bucati}))
    lo, hi = m.get("durata_min") or 0, m.get("durata_max") or 1e9
    if not lo <= rec["durata"] <= hi:
        rec["probleme"].append(f"Durata {rec['durata']} s e în afara {lo}-{hi} s.")
    return rec


NUME_MOD = {
    "crop": "decupaj pe față (1 persoană)",
    "split2": "Split-Screen 50/50 (2 persoane)",
    "split3": "Split-Screen 3 panouri (3 persoane)",
    "fit": "imagine întreagă",
    "larg": "imagine lată, fără persoane",
    "stream": "facecam + joc",
}


def _raport(folder: Path, recs: dict) -> Path:
    linii = ["CLIPURI GATA DE POSTAT", "=" * 40, ""]
    for n, r in sorted(recs.items(), key=lambda x: int(x[0])):
        wow = r.get("scor_wow")
        eticheta_wow = f"  |  WOW {wow}/100" if wow is not None else ""
        linii += [f"clip_{int(n):02}.mp4  |  {r['durata']} s{eticheta_wow}  |  din sursă "
                  f"{_mmss(r['sursa_start'])}-{_mmss(r['sursa_end'])}",
                  f"  Descriere: clip_{int(n):02}.txt",
                  f"  Început: {r['hook']}"]
        if r.get("motiv_wow"):
            linii.append(f"  De ce e WOW: {r['motiv_wow']}")
        if r.get("incadrare"):
            linii.append("  Încadrare: " + ", ".join(NUME_MOD.get(x, x) for x in r["incadrare"]))
        if r.get("caldura") is not None:
            linii.append(f"  Most replayed în zonă: {round(r['caldura'] * 100)}% din vârf")
        if r.get("energie") is not None:
            linii.append(f"  Dinamică audio (intonație/reacții): {round(r['energie'] * 100)}%")
        linii += [f"  ATENȚIE: {p}" for p in r["probleme"]]
        linii.append("")
    linii += ["Înainte de postare:",
              "- Poți edita cuvintele, începutul/sfârșitul și stilul direct în Studio Web Local",
              "  (3_PORNESTE_SITE.bat) sau în clip_XX.words.json + python -m clipbot refa MISIUNE XX.",
              "- Postează doar materiale pe care ai voie să le folosești (campanie, licență",
              "  sau acordul creatorului)."]
    cale = folder / "output" / "DE_POSTAT.txt"
    cale.write_text("\n".join(linii) + "\n", encoding="utf-8")
    return cale


class _Lucru:
    def __init__(self, mid: str, progres_cb=None):
        self.mid = mid
        self.cfg = config()
        self.folder, self.m = _misiune(mid)
        self.scfg = _cfg_selectie(self.cfg, self.m)
        self.out = self.folder / "output"
        self.out.mkdir(exist_ok=True)
        self.jurnal = self.out / "clipuri.json"
        self.recs = (json.loads(self.jurnal.read_text(encoding="utf-8"))
                     if self.jurnal.exists() else {})
        self._cb = progres_cb
        self.lot = int(time.time())    # toate clipurile facute in aceasta rulare (pentru "NOU")
        self.titlu_sursa = ""          # titlul videoului: ajuta Whisper la nume si subiect
        # cine a ales momentele / a facut clasamentul ("gemini" / "local" / "reguli") si de ce
        # nu Gemini; se salveaza pe fiecare clip ca site-ul sa spuna clar
        self.ai = {}

    def ai_esec(self, etapa: str, e: Exception) -> None:
        mesaj = gemini.MESAJE.get(getattr(e, "motiv", ""), str(e))
        self.ai.setdefault("avertismente", [])
        if mesaj not in self.ai["avertismente"]:
            self.ai["avertismente"].append(mesaj)
            if getattr(e, "motiv", "") != "oprit":
                self.progres(-1, f"   ⚠️ Gemini ({etapa}): {mesaj}. Folosesc AI-ul local.")

    def progres(self, pct: int, mesaj: str) -> None:
        print(mesaj, flush=True)
        if pct < 0:                    # doar mesaj, fara sa mute bara de progres
            pct = getattr(self, "_ultim_pct", 0)
        self._ultim_pct = pct
        if self._cb:
            try:
                self._cb(pct, mesaj)
            except Exception:  # noqa: BLE001
                pass

    @property
    def limba(self):
        return _limba(self.m)

    @property
    def glosar(self) -> list:
        return self.m.get("glosar") or []

    @property
    def prompt(self):
        if self.m.get("platforma") != "liber":
            return None
        if self.titlu_sursa and self.limba == "ro":
            # numele si subiectul din titlu (ex. concurentii unei emisiuni) se scriu corect
            return f"{transcriere.PROMPT['ro']} Din: {self.titlu_sursa[:120]}."
        return ""

    @property
    def mod_incadrare(self) -> str:
        mod = self.m.get("incadrare") or "auto"
        if mod == "auto":
            return "stream" if self.scfg["tema"] == "gaming" else "auto"
        return mod

    def actualizeaza(self, **date) -> None:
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
        fps = round(info["fps"])
        coada = inceput.coada_curata(sursa, cuvinte, c["j"], fps)
        intervale = selectie.intervale(cuvinte, c["i"], c["j"], self.scfg, fps, coada=coada)
        start, afisare = inceput.inceput_curat(sursa, cuvinte, c["i"], fps)
        intervale[0] = (start, intervale[0][1])
        if afisare is not None:
            w = cuvinte[c["i"]]
            cuvinte = [*cuvinte[:c["i"]], {**w, "s": afisare, "e": max(w["e"], afisare + 0.05)},
                       *cuvinte[c["i"] + 1:]]
        origine = intervale[0][0]
        plan = incadrare.plan(sursa, origine, intervale[-1][1] - origine, info["w"], info["h"],
                              self.mod_incadrare, _fara_persoane(self.cfg))
        bucati = montaj.bucati_cu_cadre(intervale, plan, origine)
        _scrie_json((self.out / f"clip_{n:02}").with_suffix(".words.json"),
                    selectie.remapeaza(cuvinte, c["i"], c["j"], bucati))

        meta_wow = {
            k: c.get(k) for k in ("scor_wow", "scor_hook", "scor_continut",
                                  "scor_audio", "scor_vizual", "scor_context", "scor_flux",
                                  "motiv_wow", "scor_retentie", "scor_final", "etichete_wow",
                                  "loc_clasament", "variante_comparate", "e_alternativa",
                                  "loc_gemini", "gemini_primele_2s", "gemini_o_idee",
                                  "gemini_fara_context", "gemini_final")
            if c.get(k) is not None
        }
        rec = {
            "fisier_sursa": _salveaza_cale_sursa(self.folder, sursa),
            "titlu_sursa": titlu,
            "video_id": video_id,
            "sursa_start": round(offset + origine, 2),
            "sursa_end": round(offset + intervale[-1][1], 2),
            "offset_sursa": round(offset, 2),
            "scor": c["scor"],
            "bucati": [list(b) for b in bucati],
            "text": c["text"],
            "creat": int(time.time()),     # data si ora crearii; re-randarea nu o schimba
            "lot": self.lot,
            # subtitrari + titlu arse pe video: implicit NU (dublaj ElevenLabs); buton in Studio
            "subtitrari_pe_video": bool((self.cfg.get("subtitrari") or {}).get("pe_video", False)),
            # titlul hook: imagine separata, implicit pe video chiar si fara subtitrari
            "titlu_pe_video": bool((self.cfg.get("titlu") or {}).get("pe_video", True)),
            "ai_flux": {**self.ai, "clasament": c.get("ai_clasament") or self.ai.get("clasament")},
            **meta_wow,
            **(extra or {}),
        }
        self.recs[str(n)] = _finalizeaza(self.folder, n, rec, self.m, self.cfg, nou=True)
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


def _amesteca_ai(c: dict, hook, continut) -> None:
    """Notele AI din prima trecere (pe text brut, ~10 min odata) se AMESTECA 50/50 cu regulile de
    pe transcrierea fina. Inainte le inlocuiau: qwen3:4b dadea 95/92 aproape la toate, deci toate
    variantele ieseau WOW 99 si clasamentul final nu mai alegea nimic."""
    for cheie, ai in (("scor_hook", hook), ("scor_continut", continut)):
        if ai is not None:
            c[cheie] = round(0.5 * c.get(cheie, ai) + 0.5 * ai)


def _alternative(cfg: dict) -> int:
    """[selectie] alternative: cate taieturi in plus (alt inceput / alt final) ale fiecarui
    moment ajung la clasamentul final. 0 = ca inainte (doar prima)."""
    return int((cfg.get("selectie") or {}).get("alternative", 1) or 0)


def _cu_alternative(c: dict) -> list:
    """[taietura principala] + alternativele ei, marcate cu e_alternativa."""
    alt = c.pop("alternative", None) or []
    for x in alt:
        x.pop("alternative", None)
        x["e_alternativa"] = True
    return [c] + alt


MAX_COMPARATE = 8     # cate fragmente compara AI-ul local deodata (analiza_wow.rafineaza_cu_llm_local)


def _limiteaza_comparate(variante: list, maxim: int = MAX_COMPARATE) -> list:
    """AI-ul compara cel mult MAX_COMPARATE fragmente; restul ar fi ramas notate doar de reguli,
    deci altfel decat celelalte. Raman TOATE momentele diferite, iar locurile ramase se dau
    celor mai bune taieturi alternative (dupa reguli)."""
    if len(variante) <= maxim:
        return variante
    principale = [v for v in variante if not v["c"].get("e_alternativa")]
    alt = sorted((v for v in variante if v["c"].get("e_alternativa")),
                 key=lambda v: -v["c"].get("wow_brut", v["c"].get("scor_wow", 0)))
    return principale + alt[:max(maxim - len(principale), 0)]


def _clasament_final(L: _Lucru, variante: list, numar: int, cheie: str) -> list:
    """Compara TOATE variantele finale (transcriere fina, cu hook, continut, retentie, voce si
    imagine) si abia apoi alege cele `numar` care se randeaza. Inainte se randa in ordinea
    preselectiei si se oprea la `numar`: un moment mai bun aflat mai jos in lista nu mai conta.
    variante = [{"sursa", "cuvinte", "c", "offset", "extra"}]."""
    if not variante:
        return []
    for v in variante:
        analiza_wow._recalculeaza_total(v["c"])     # include scorurile AI copiate pe candidat
    cu_gemini = gemini.disponibil()
    variante = _limiteaza_comparate(variante, momente_gemini.MAX_CLASAMENT if cu_gemini
                                    else MAX_COMPARATE)
    transcriere.descarca_model()                    # Whisper si AI-ul nu incap deodata in VRAM
    if len(variante) > 1:
        facut = False
        if cu_gemini:
            L.progres(78, f"Compar {len(variante)} variante finale cu Gemini (text + cadre)...")
            # ordinea de intrare = dupa reguli, ca la limita de 10 sa intre cele mai bune
            variante.sort(key=lambda v: -v["c"].get("wow_brut", v["c"].get("scor_wow", 0)))
            try:
                momente_gemini.clasament(variante, limba=L.scfg.get("limba") or "ro")
                for v in variante:
                    analiza_wow._recalculeaza_total(v["c"])
                L.ai["clasament"] = "gemini"
                facut = True
            except gemini.EroareGemini as e:
                L.ai_esec("clasament", e)
        if not facut:
            L.progres(78, f"Compar {len(variante)} variante finale cu AI-ul local...")
            analiza_wow.rafineaza_cu_llm_local([v["c"] for v in variante],
                                              limba=L.scfg.get("limba") or "ro")
            L.ai["clasament"] = "local" if llm.disponibil(afiseaza=False) else "reguli"
    chei = selectie.chei_cerinta(L.scfg.get("cerinta", ""))

    def cheie_sort(v):
        c = v["c"]
        relevant = selectie.potriviri_cerinta(v["cuvinte"][c["i"]:c["j"] + 1], chei) > 0 if chei else True
        # Gemini a comparat variantele cu text + cadre: ordinea lui decide; regulile doar
        # departajeaza (wow_brut = fara plafonul de 99)
        loc = -c["loc_gemini"] if c.get("loc_gemini") else -99
        return (relevant, c.get("scor", 0) >= PRAG, loc, c.get("wow_brut", c.get("scor_wow", 0)))

    ordonate = sorted(variante, key=cheie_sort, reverse=True)
    for loc, v in enumerate(ordonate, 1):     # pentru diagnostic (`clipbot verdicte`)
        v["c"]["loc_clasament"] = loc
        v["c"]["variante_comparate"] = len(ordonate)
    print(f"   Clasament final ({len(ordonate)} variante):", flush=True)
    alese, ocupat = [], list(L.ocupate(cheie))
    for v in ordonate:
        c = v["c"]
        a, b = v["offset"] + c["start"], v["offset"] + c["end"]
        ok = len(alese) < numar and selectie.liber(a, b, ocupat)
        print(f"   {'✔' if ok else ' '} {_mmss(a)}-{_mmss(b)}{' (altă tăietură)' if c.get('e_alternativa') else ''}  WOW {c.get('scor_wow', '?')} (brut {c.get('wow_brut', '?')})  "
              f"(hook {c.get('scor_hook', '?')}, conținut {c.get('scor_continut', '?')}, "
              f"reținere {c.get('scor_retentie', '?')}, final {c.get('scor_final', '?')}, "
              f"voce {c.get('scor_audio', '?')}, imagine {c.get('scor_vizual', '?')})", flush=True)
        if ok:
            alese.append(v)
            ocupat.append((a, b))
    return alese


def _randeaza_alese(L: _Lucru, alese: list, titlu: str, cheie: str) -> int:
    for k, v in enumerate(sorted(alese, key=lambda v: -v["c"].get("scor_wow", 0)), 1):
        c = v["c"]
        L.progres(80 + int(15 * (k - 1) / max(len(alese), 1)),
                  f"Randare clip {k}/{len(alese)} din {_mmss(v['offset'] + c['start'])} "
                  f"(WOW {c.get('scor_wow', '?')}/100)...")
        L.clip(v["sursa"], v["cuvinte"], c, v["offset"], titlu, cheie, v["extra"])
    return len(alese)


def _din_sectiuni(L: _Lucru, sectiuni: list, numar: int, pregateste, titlu: str,
                  cheie: str, serii: tuple = None) -> int:
    """Pregateste (descarca + transcrie fin) TOATE sectiunile din lista scurta, alege in fiecare
    cel mai bun clip, le compara pe toate (_clasament_final) si abia apoi randeaza.
    serii = (audio, vizual) deja calculate pe TOT fisierul (mod local); altfel se calculeaza
    pe fiecare sectiune descarcata."""
    variante, esecuri = [], 0
    sortate = sorted(sectiuni, key=lambda x: -x["scor"])
    for idx, s in enumerate(sortate):
        pct = 40 + int(36 * idx / max(len(sortate), 1))
        try:
            sursa, cuvinte, offset = pregateste(s, pct)
        except download.EroareFetch as e:
            print(f"   sar peste: {e}", flush=True)
            esecuri += 1
            continue
        if serii:
            ser_aud, ser_viz = serii
        else:
            ser_aud = analiza_wow.analizeaza_audio_prosodic(sursa)
            ser_viz = analiza_wow.analizeaza_vizual_rapid(sursa, s["end"] - s["start"])
        pref = s.get("preferat")
        pref_rel = (pref[0] - offset, pref[1] - offset) if pref else None
        # clipurile deja facute si variantele gasite deja (in timpul sectiunii descarcate)
        ocup_rel = ([(a - offset, b - offset) for a, b in L.ocupate(cheie)]
                    + [(v["offset"] + v["c"]["start"] - offset, v["offset"] + v["c"]["end"] - offset)
                       for v in variante if not v["c"].get("e_alternativa")])
        alese = selectie.alege(cuvinte, L.scfg, 1, ocupate=ocup_rel, sari_inceput=0, sari_final=0,
                               fara_margini=not pref, serie_audio=ser_aud,
                               serie_vizual=ser_viz, cu_llm=False, preferat=pref_rel,
                               alternative=_alternative(L.cfg))
        if not alese:
            print(f"   nicio frază completă de {L.scfg['durata_min']}-{L.scfg['durata_max']} s "
                  "aici, trec mai departe", flush=True)
            continue
        # taietura cea mai buna + alte taieturi ale aceluiasi moment (alt inceput / alt final):
        # inainte ajungea la clasamentul final doar prima, iar daca ea strica poanta, cea buna
        # nu mai era comparata deloc (recenzie 6 dec 2026)
        for c in _cu_alternative(alese[0]):
            extra = {"caldura": s.get("caldura"), "energie": s.get("energie")}
            if pref and c.get("iou_llm", 0) >= 0.4:
                # clipul urmeaza momentul ales de AI: pastram titlul, cuvintele-cheie si motivul
                extra.update({k: s[k] for k in ("titlu_llm", "cuvinte_cheie") if s.get(k)})
                _amesteca_ai(c, s.get("scor_hook"), s.get("scor_continut"))
                for k in ("scor_flux", "motiv_wow"):
                    if s.get(k) is not None:
                        c[k] = s[k]
            variante.append({"sursa": sursa, "cuvinte": cuvinte, "c": c, "offset": offset,
                             "extra": extra})
    if not variante:
        return -1 if esecuri and esecuri == len(sectiuni) else 0
    alese = _clasament_final(L, variante, numar, cheie)
    return _randeaza_alese(L, alese, titlu, cheie)


def _momente_llm(L: _Lucru, cuvinte: list, numar: int, ocupate, serie_audio: list,
                 pct: int) -> list:
    """Momentele alese de Gemini (toata transcrierea deodata); daca nu se poate (fara cheie,
    limita, eroare), de AI-ul local (Qwen3); [] daca niciunul nu e disponibil (-> reguli)."""
    if not cuvinte:
        return []
    if gemini.disponibil() or not gemini.are_cheie():
        try:
            gasite = momente_gemini.momente(
                cuvinte, L.scfg, numar + 3, ocupate, cerinta=L.scfg.get("cerinta", ""),
                limba=L.scfg.get("limba") or "ro", reguli=L.m.get("cerinte") or [],
                titlu_sursa=L.titlu_sursa, progres=lambda msg: L.progres(pct, msg))
            if gasite:
                L.ai["momente"] = "gemini"
                return gasite
            print("   Gemini nu a găsit momente potrivite; încerc și AI-ul local.", flush=True)
        except gemini.EroareGemini as e:
            L.ai_esec("momente", e)
    else:
        L.ai_esec("momente", gemini.EroareGemini("limita", gemini.MESAJE["limita"]))
    gasite = llm.momente(cuvinte, L.scfg, numar + 3, ocupate, cerinta=L.scfg.get("cerinta", ""),
                       serie_audio=serie_audio, limba=L.scfg.get("limba") or "ro",
                       progres=lambda msg: L.progres(pct, msg))
    L.ai["momente"] = "local" if gasite else "reguli"
    return gasite


def _afiseaza_sectiuni(sectiuni: list) -> None:
    print(f"2/4 Am ales {len(sectiuni)} zone cu potențial WOW:", flush=True)
    for s in sectiuni:
        semne = []
        if s.get("scor_wow") is not None:
            semne.append(f"WOW {s['scor_wow']}/100")
        if s.get("energie") is not None:
            semne.append(f"audio {round(s['energie'] * 100)}%")
        if s.get("vizual") is not None:
            semne.append(f"vizual {round(s['vizual'] * 100)}%")
        if s.get("caldura") is not None:
            semne.append(f"Most replayed {round(s['caldura'] * 100)}%")
        print(f"   {_mmss(s['start'])}-{_mmss(s['end'])} ("
              + (", ".join(semne) if semne else f"scor {s['scor']}") + ")", flush=True)


def _fara_momente(L: _Lucru, durata: float, ocupate: list) -> str:
    """Mesaj pe intelesul utilizatorului: de ce nu mai incape niciun clip si ce poate schimba."""
    folosit = sum(b - a for a, b in ocupate)
    pr = round(100 * folosit / durata) if durata else 0
    mesaj = (f"Nu mai găsesc momente noi în acest material: {len(ocupate)} clipuri acoperă deja "
             f"~{pr}% din el, iar între ele nu mai încape un clip de minim "
             f"{int(L.scfg['durata_min'])} s.")
    if L.scfg.get("cerinta"):
        mesaj += f" Am căutat și după cerința «{L.scfg['cerinta']}»."
    return mesaj + " Încearcă o durată minimă mai mică (de ex. 30-90) sau alt video."


def _fara_persoane(cfg: dict) -> str:
    """[video] fara_persoane: "larg" (aproape tot ecranul), "crop" (tot ecranul) sau "fit"."""
    return (cfg.get("video") or {}).get("fara_persoane") or incadrare.FARA_PERSOANE


def _prag_combinare(cfg: dict):
    """[transcriere] combina_youtube: cuvintele nesigure se iau de la subtitrarea YouTube."""
    t = cfg.get("transcriere") or {}
    return float(t.get("combina_prag", 0.6)) if t.get("combina_youtube", True) else None


def _combina_clip_cu_youtube(L: _Lucru, rec: dict, cuvinte: list) -> list:
    """Aceeasi combinatie ca la clipurile noi, pe cuvintele unui clip existent (dupa retranscriere),
    daca pe acest calculator exista subtitrarea YouTube a sursei (scan/)."""
    prag = _prag_combinare(L.cfg)
    if prag is None or not rec.get("video_id"):
        return cuvinte
    from ..verificare import cauta, combinare
    yt = cauta.cuvinte_youtube(L.folder, rec["video_id"])
    al = cauta.aliniere_youtube(cuvinte, rec, yt) if yt else None
    if not al:
        return cuvinte
    noi = combinare.combina(cuvinte, al, prag)
    luate = sum(1 for w in noi if w.get("src") == "yt")
    if luate:
        print(f"   {luate} cuvinte nesigure luate din subtitrarea YouTube", flush=True)
    return noi


def mod_rapid(L: _Lucru, url: str, titlu: str, numar: int) -> int:
    L.progres(8, "1/4 Scanez materialul online (subtitrări + analiză prosodică a vocii)...")
    sc = scanare.scaneaza(L.mid, url, limba=L.m.get("limba") or "auto", cu_energie=True)
    if not L.cfg["selectie"].get("most_replayed", False):
        # WOW-ul se judeca doar pe continut (text, voce, imagine), nu pe cate vizionari a avut
        # zona pe YouTube
        sc = {**sc, "heatmap": []}
    tema = L.m.get("tema")
    if tema in (None, "auto"):
        tema = detecteaza_tema(sc["titlu"], sc.get("categorii", []), sc.get("taguri", []))
    L.actualizeaza(limba_detectata=sc.get("limba"), tema=tema,
                   canal=sc.get("canal") if L.m.get("platforma") == "liber" else None)
    titlu = titlu or sc["titlu"]
    L.titlu_sursa = sc["titlu"] or titlu
    print(f"   {sc['titlu']} ({_mmss(sc['durata'])}) | limba: {sc.get('limba') or '?'} | "
          f"subtitrare: {sc['subtitrare'] or 'nu'} | prosodie audio: "
          f"{'da' if sc.get('energie') else 'nu'} | temă: {L.scfg['tema']}", flush=True)

    if sc["durata"] and sc["durata"] <= SCURT:
        print("   Material scurt: îl descarc întreg.", flush=True)
        return -1

    # Daca site-ul nu are subtitrari, dar am extras deja pista audio mica in scan/,
    # facem pre-transcriere rapida direct pe ea fara sa descarcam gigabytes de video!
    if not sc["cuvinte"] and sc.get("fisier_audio"):
        cale_aud = L.folder / "scan" / sc["fisier_audio"]
        if cale_aud.exists():
            L.progres(20, "   Pre-transcriu rapid pista audio ca să găsesc ideile WOW...")
            cuv_r, lb = transcriere.transcrie(cale_aud, L.cfg, L.limba, prompt=L.prompt,
                                              rapid=True, glosar=L.glosar)
            transcriere.descarca_model()
            sc["cuvinte"] = cuv_r
            if not L.limba and lb:
                L.actualizeaza(limba_detectata=lb)

    if not sc["cuvinte"] and not sc["heatmap"] and not sc.get("energie"):
        print("   Nu am subtitrări sau pistă audio separată: îl descarc întreg.", flush=True)
        return -1

    L.progres(30, "2/4 Calculez Scorul WOW (Hook + Conținut + Intonație Audio + AI local)...")
    momente = _momente_llm(L, sc["cuvinte"], numar, L.ocupate(sc["id"]), sc.get("energie"), 30)
    sectiuni = selectie.alege_sectiuni(sc, numar + 3, L.ocupate(sc["id"]), cfg=L.scfg,
                                       cu_llm=not momente, momente_llm=momente)
    if not sectiuni:
        raise EroareClip(_fara_momente(L, sc["durata"], L.ocupate(sc["id"])))
    _afiseaza_sectiuni(sectiuni)

    def pregateste(s, pct):
        L.progres(pct, f"3/4 Descarc și transcriu fin {_mmss(s['start'])}-{_mmss(s['end'])}...")
        sursa = scanare.descarca_sectiuni(L.mid, sc, [(s["start"], s["end"])])[0]
        cuvinte, lb = transcriere.transcrie(sursa, L.cfg, L.limba, prompt=L.prompt,
                                            glosar=L.glosar)
        if not L.limba and lb:
            L.actualizeaza(limba_detectata=lb)
        cuvinte, decalaj = aliniere.aliniaza(
            cuvinte, sc["cuvinte"], int(s["start"]), limba=L.limba,
            cuvinte_youtube=bool(L.cfg["transcriere"].get("cuvinte_youtube", False)),
            combina_prag=_prag_combinare(L.cfg))
        cuvinte = transcriere.aplica_glosar(cuvinte, L.glosar)
        return sursa, cuvinte, decalaj if decalaj is not None else int(s["start"])

    return _din_sectiuni(L, sectiuni, numar, pregateste, titlu, sc["id"])


def mod_local(L: _Lucru, mat: dict, numar: int) -> int:
    sursa = _rezolva_sursa(L.folder, mat["fisier"])
    durata = info_video(sursa)["durata"]
    titlu = mat.get("titlu", "")
    L.titlu_sursa = titlu
    cheie_ocupat = _salveaza_cale_sursa(L.folder, sursa)

    L.progres(12, f"1/4 Analizez dinamica vocii și acțiunea vizuală din {sursa.name} ({_mmss(durata)})...")
    ser_aud = analiza_wow.analizeaza_audio_prosodic(sursa)
    ser_viz = analiza_wow.analizeaza_vizual_rapid(sursa, durata)

    if durata <= SCURT * 1.2:
        L.progres(28, f"2/4 Transcriu fișierul {sursa.name}...")
        cuvinte, lb = transcriere.transcrie(sursa, L.cfg, L.limba, prompt=L.prompt,
                                            glosar=L.glosar)
        transcriere.descarca_model()
        L.actualizeaza(limba_detectata=lb)
        L.progres(55, "3/4 Evaluez cele mai tari momente WOW (Audio + Vizual + Semantic)...")
        ocup = L.ocupate(cheie_ocupat)
        momente = _momente_llm(L, cuvinte, numar, ocup, ser_aud, 55)
        lista_scurta = numar + 3          # se compara toate inainte de randare
        cand, alt = [], _alternative(L.cfg)
        for m in momente:
            gasit = selectie.alege(cuvinte, L.scfg, 1, ocup + [(c["start"], c["end"]) for c in cand],
                                   sari_inceput=0, sari_final=0, serie_audio=ser_aud,
                                   serie_vizual=ser_viz, preferat=(m["start"], m["end"]),
                                   alternative=alt)
            if gasit and gasit[0].get("iou_llm", 0) >= 0.4:
                c = gasit[0]
                for x in [c] + c.get("alternative", []):
                    _amesteca_ai(x, m["hook"], m["valoare"])
                    x.update({"scor_flux": m["flux"], "motiv_wow": m["motiv"] or x.get("motiv_wow"),
                              "titlu_llm": m["titlu"], "cuvinte_cheie": m["cuvinte_cheie"]})
                cand.append(c)
            if len(cand) == lista_scurta:
                break
        if len(cand) < lista_scurta:
            cand += selectie.alege(cuvinte, L.scfg, lista_scurta - len(cand),
                                   ocup + [(c["start"], c["end"]) for c in cand],
                                   sari_inceput=0, sari_final=0,
                                   serie_audio=ser_aud, serie_vizual=ser_viz, cu_llm=False,
                                   alternative=alt)
        variante = [{"sursa": sursa, "cuvinte": cuvinte, "c": x, "offset": 0.0,
                     "extra": {k: x[k] for k in ("titlu_llm", "cuvinte_cheie") if x.get(k)}}
                    for c in cand for x in _cu_alternative(c)]
        alese = _clasament_final(L, variante, numar, cheie_ocupat)
        return _randeaza_alese(L, alese, titlu, cheie_ocupat)

    # MOD HIBRID RAPID pentru fisiere locale lungi (ex. 1-3 ore):
    # Pre-transcriere rapida pe tot videoul + scor audio/vizual -> LLM/WOW -> transcriere fina doar pe castigatori!
    L.progres(24, f"2/4 Pre-transcriere hibridă rapidă pe tot videoul ({_mmss(durata)})...")
    cuv_rapid, lb = transcriere.transcrie(sursa, L.cfg, L.limba, prompt=L.prompt,
                                          rapid=True, glosar=L.glosar)
    transcriere.descarca_model()
    if lb:
        L.actualizeaza(limba_detectata=lb)

    L.progres(42, "3/4 Caut momentele WOW (intonație, dinamică vizuală și conținut)...")
    sc = {"durata": durata, "cuvinte": cuv_rapid, "heatmap": [],
          "energie": ser_aud, "vizual": ser_viz, "limba": L.limba or lb}
    momente = _momente_llm(L, cuv_rapid, numar, L.ocupate(cheie_ocupat), ser_aud, 42)
    sectiuni = selectie.alege_sectiuni(sc, numar + 3, L.ocupate(cheie_ocupat),
                                       cfg=L.scfg, cu_llm=not momente, momente_llm=momente)
    if not sectiuni:
        raise EroareClip("Nu găsesc momente noi în acest fișier.")
    _afiseaza_sectiuni(sectiuni)

    def pregateste(s, pct):
        L.progres(pct, f"3/4 Transcriere fină cuvânt-cu-cuvânt pe {_mmss(s['start'])}-{_mmss(s['end'])}...")
        cuvinte, lb_seg = transcriere.transcrie(
            sursa, L.cfg, L.limba, start=s["start"], durata=s["end"] - s["start"],
            prompt=L.prompt, rapid=False, glosar=L.glosar
        )
        if not L.limba and lb_seg:
            L.actualizeaza(limba_detectata=lb_seg)
        a = s["start"]
        return sursa, [{**w, "s": round(w["s"] + a, 3), "e": round(w["e"] + a, 3)}
                       for w in cuvinte], 0.0

    return _din_sectiuni(L, sectiuni, numar, pregateste, titlu, cheie_ocupat,
                         serii=(ser_aud, ser_viz))


def fa_clipuri(mid: str, numar: int = None, link: str = None, progres_cb=None,
               material: dict = None) -> Path:
    """Face `numar` clipuri noi dintr-o sursa. Se poate apela de oricate ori pe aceeasi sursa:
    momentele deja folosite (L.ocupate) sunt excluse, deci fiecare rulare aduce clipuri noi.
    `material` = {"url": ...} sau {"fisier": ...} alege exact sursa din proiect."""
    L = _Lucru(mid, progres_cb=progres_cb)
    numar = numar or L.scfg["clipuri"]
    sursa_durata = ("cerută de tine" if L.scfg.get("interval_utilizator")
                    else "implicită din config/editor.toml")
    L.progres(2, f"Durată clipuri: {int(L.scfg['durata_min'])}-{int(L.scfg['durata_max'])} s "
                 f"({sursa_durata}); lungimea exactă o dă subiectul.")
    mat = material if material and (material.get("url") or material.get("fisier")) \
        else _material(L.m, link)
    facute = mod_rapid(L, mat["url"], mat.get("titlu", ""), numar) if mat.get("url") else -1
    if facute == -1:
        if not mat.get("fisier"):
            if not mat.get("url"):
                raise EroareClip("Materialul nu are link sau fișier.")
            L.progres(15, "Descarc materialul video...")
            fisier = download.descarca(mid, mat["url"])
            mat = {**mat, "fisier": _salveaza_cale_sursa(L.folder, fisier)}
        facute = mod_local(L, mat, numar)
    transcriere.descarca_model()
    if not facute:
        raise EroareClip("Nu am reușit să fac niciun clip din acest material "
                         f"(fraze complete de {L.scfg['durata_min']}-{L.scfg['durata_max']} s). "
                         "Încearcă altă durată, de exemplu 15-60.")
    raport = _raport(L.folder, L.recs)
    L.progres(100, f"Gata! Am generat {facute} clipuri.")
    return raport


def refa(mid: str, n: int) -> Path:
    """Re-randeaza un clip dupa corectarea manuala a clip_XX.words.json."""
    L = _Lucru(mid)
    if str(n) not in L.recs:
        raise EroareClip(f"Nu există clip_{n:02} în misiunea {mid}.")
    L.recs[str(n)] = _finalizeaza(L.folder, n, L.recs[str(n)], L.m, L.cfg)
    _scrie_json(L.jurnal, L.recs)
    return _raport(L.folder, L.recs)


def _are_ceva_ars(rec: dict) -> bool:
    """MP4-ul de acum are subtitrari sau titlu arse? (clipurile vechi: titlul era in subtitrari)"""
    return bool(rec.get("subtitrari_pe_video", True)) or bool(rec.get("titlu_ars"))


def _refa_fara_sursa(L, n: int, rec: dict, vechi: dict) -> dict:
    """Sursa (raw) nu e pe acest calculator (nu se sincronizeaza): subtitrarile si titlul se pun
    direct peste copia curata clip_XX.curat.mp4. Daca ea lipseste, dar clipul de acum nu are
    nimic ars, clipul insusi e copia curata."""
    baza = L.out / f"clip_{n:02}"
    mp4, curat = baza.with_suffix(".mp4"), baza.with_suffix(".curat.mp4")
    if not curat.exists():
        if _are_ceva_ars(vechi):
            raise EroareClip("Ca să schimb ce e ars pe acest clip am nevoie de videoul sursă, "
                             "care nu e pe acest calculator. Fă asta pe calculatorul pe care ai "
                             "creat clipul.")
        shutil.copy2(mp4, curat)
    cuvinte = json.loads(baza.with_suffix(".words.json").read_text(encoding="utf-8-sig"))
    print(f"   refac clip_{n:02}.mp4 peste copia curată (sursa nu e pe acest calculator)...",
          flush=True)
    _aplica_peste_curat(baza, rec, cuvinte, L.m, L.cfg)
    return rec


def _refa_suprapuneri(L, n: int, rec: dict) -> dict:
    """Dupa o schimbare de subtitrari/titlu: peste copia curata daca exista (rapid, fara sursa),
    altfel din sursa (clipurile vechi), altfel peste clipul insusi daca nu are nimic ars."""
    vechi = L.recs[str(n)]
    curat = (L.out / f"clip_{n:02}").with_suffix(".curat.mp4")
    if curat.exists() or not _rezolva_sursa(L.folder, rec.get("fisier_sursa") or "").is_file():
        return _refa_fara_sursa(L, n, rec, vechi)
    return _finalizeaza(L.folder, n, rec, L.m, L.cfg)


def seteaza_subtitrari(mid: str, n: int, pe_video: bool) -> dict:
    """Pune sau scoate subtitrarile (si titlul hook) arse pe video si re-randeaza clipul.
    Fisierul .srt se scrie oricum, ca sa poata fi folosit separat."""
    L = _Lucru(mid)
    cheie = str(n)
    if cheie not in L.recs:
        raise EroareClip(f"Nu există clip_{n:02} în misiunea {mid}.")
    rec = dict(L.recs[cheie])
    rec["subtitrari_pe_video"] = bool(pe_video)
    rec.setdefault("titlu_pe_video", _titlu_pe_video(L.recs[cheie], L.cfg))  # nu-l schimbam aici
    L.recs[cheie] = _refa_suprapuneri(L, n, rec)
    _scrie_json(L.jurnal, L.recs)
    _raport(L.folder, L.recs)
    return L.recs[cheie]


def seteaza_titlu(mid: str, n: int, text: str = None, stil: str = None,
                  pe_video: bool = None) -> dict:
    """Studio: alege una din variante sau scrie alt titlu, si/sau il pune/scoate de pe video.
    Re-randeaza peste copia curata (merge si fara sursa). Salveaza textul si stilul folosit."""
    L = _Lucru(mid)
    cheie = str(n)
    if cheie not in L.recs:
        raise EroareClip(f"Nu există clip_{n:02} în misiunea {mid}.")
    rec = dict(L.recs[cheie])
    if text is not None:
        text = " ".join(str(text).split())[:140]
        din_variante = next((v for v in rec.get("titlu_variante") or []
                             if v.get("text", "").strip().lower() == text.lower()), None)
        rec["titlu_ecran"] = text
        rec["titlu_stil"] = (stil or (din_variante or {}).get("stil") or "manual") if text else ""
        rec["titlu_ales_de"] = "varianta" if din_variante else "manual"
    if pe_video is not None:
        rec["titlu_pe_video"] = bool(pe_video)
    else:
        rec.setdefault("titlu_pe_video", True)
    L.recs[cheie] = _refa_suprapuneri(L, n, rec)
    _scrie_json(L.jurnal, L.recs)
    return L.recs[cheie]


def variante_titlu_noi(mid: str, n: int) -> dict:
    """Studio: alte 5 variante de titlu (Gemini, cu cadre din copia curata a clipului).
    Nu schimba titlul de pe video; utilizatorul alege apoi una."""
    L = _Lucru(mid)
    cheie = str(n)
    if cheie not in L.recs:
        raise EroareClip(f"Nu există clip_{n:02} în misiunea {mid}.")
    rec = dict(L.recs[cheie])
    baza = L.out / f"clip_{n:02}"
    curat = baza.with_suffix(".curat.mp4")
    video = curat if curat.exists() else baza.with_suffix(".mp4")
    if video == baza.with_suffix(".mp4") and _are_ceva_ars(rec):
        raise EroareClip("Clipul are deja text ars pe video și nu are copie curată: refă-l o dată "
                         "din sursă (de ex. Scoate subtitrările) ca să pot citi cadrele.")
    cuvinte = json.loads(baza.with_suffix(".words.json").read_text(encoding="utf-8-sig"))
    try:
        r = titlu_hook.genereaza(cadre.jpeguri(video, cadre.timpi_uniformi(0, rec.get("durata") or 30, 4), 640),
                                 _text_clip(cuvinte), L.m.get("persoane") or [], _limba(L.m) or "ro",
                                 motiv=rec.get("motiv_wow") or "")
    except gemini.EroareGemini as e:
        raise EroareClip(f"Nu pot cere variante noi: {gemini.MESAJE.get(e.motiv, str(e))}.") from None
    rec["titlu_variante"] = r["variante"]
    rec["titlu_etichete"] = r["etichete"]
    L.recs[cheie] = rec
    _scrie_json(L.jurnal, L.recs)
    return rec


def marcheaza_corectate(vechi: list, noi: list) -> list:
    """Cuvintele schimbate de mana in editor devin sigure (p = 1, "manual"): nu mai apar colorate
    ca nesigure si nicio combinatie automata (YouTube) nu le mai schimba."""
    if len(vechi) != len(noi):
        return noi
    rezultat = []
    for v, w in zip(vechi, noi):
        if (w.get("t") or "").strip() != (v.get("t") or "").strip():
            w = {**w, "p": 1.0, "manual": True}
        rezultat.append(w)
    return rezultat


def editeaza_si_refa(mid: str, n: int, cuvinte_noi: list = None,
                     delta_start: float = 0.0, delta_end: float = 0.0,
                     stil_subtitrari: dict = None, mod_incadrare: str = None,
                     titlu_ecran: str = None) -> dict:
    """Editeaza rapid din Studio Web cuvintele, capetele clipului (trim start/end), stilul
    subtitrarii sau modul de incadrare si re-randeaza in cateva secunde."""
    L = _Lucru(mid)
    cheie = str(n)
    if cheie not in L.recs:
        raise EroareClip(f"Nu există clip_{n:02} în misiunea {mid}.")
    rec = dict(L.recs[cheie])
    cale_cuv = (L.out / f"clip_{n:02}").with_suffix(".words.json")
    vechi = json.loads(cale_cuv.read_text(encoding="utf-8-sig")) if cale_cuv.exists() else []
    cuvinte = cuvinte_noi if cuvinte_noi is not None else vechi
    if cuvinte_noi is not None:
        cuvinte = marcheaza_corectate(vechi, cuvinte_noi)

    sursa = _rezolva_sursa(L.folder, rec["fisier_sursa"])
    info = info_video(sursa)
    dur_sursa = info["durata"]
    bucati = [list(b) for b in rec["bucati"]]

    # Ajustare inceput / sfarsit clip (trim)
    if abs(delta_start) > 1e-3 or abs(delta_end) > 1e-3:
        nou_s0 = min(max(bucati[0][0] + delta_start, 0.0), bucati[0][1] - 0.15)
        shift = bucati[0][0] - nou_s0   # pozitiv daca am extins in stanga, negativ daca am taiat
        bucati[0][0] = round(nou_s0, 4)

        nou_e1 = min(max(bucati[-1][1] + delta_end, bucati[-1][0] + 0.15), dur_sursa)
        bucati[-1][1] = round(nou_e1, 4)

        dur_totala = sum(b[1] - b[0] for b in bucati)
        cuv_ajustate = []
        for w in cuvinte:
            ns = round(w["s"] + shift, 3)
            ne = round(w["e"] + shift, 3)
            if ne > 0.02 and ns < dur_totala - 0.02 and str(w.get("t", "")).strip():
                cuv_ajustate.append({
                    **w,
                    "s": max(ns, 0.0),
                    "e": min(max(ne, max(ns, 0.0) + 0.05), round(dur_totala, 3)),
                })
        cuvinte = cuv_ajustate
        offset = rec.get("offset_sursa", 0.0)
        rec["sursa_start"] = round(offset + bucati[0][0], 2)
        rec["sursa_end"] = round(offset + bucati[-1][1], 2)

    # Schimbare mod incadrare (ex. Auto -> Split-Screen 50/50 sau Crop 1 om sau Intreg)
    if mod_incadrare:
        origine = bucati[0][0]
        span = bucati[-1][1] - origine
        intervale = [(b[0], b[1]) for b in bucati]
        # Unim bucatile adiacente care fusesera sparte doar de vechiul plan de camera
        iv_unite = []
        for a, b in intervale:
            if iv_unite and abs(a - iv_unite[-1][1]) < 1e-3:
                iv_unite[-1] = (iv_unite[-1][0], b)
            else:
                iv_unite.append((a, b))
        plan_nou = incadrare.plan(sursa, origine, span, info["w"], info["h"], mod_incadrare,
                                  _fara_persoane(L.cfg))
        bucati = [list(x) for x in montaj.bucati_cu_cadre(iv_unite, plan_nou, origine)]

    rec["bucati"] = bucati
    if titlu_ecran is not None and titlu_ecran.strip() != (rec.get("titlu_ecran") or "").strip():
        rec["titlu_ecran"] = titlu_ecran.strip()      # gol = fara titlu pe ecran
        rec["titlu_stil"], rec["titlu_ales_de"] = ("manual" if titlu_ecran.strip() else ""), "manual"
    if stil_subtitrari is not None:
        stil_vechi = dict(rec.get("stil_subtitrari") or {})
        stil_vechi.update(stil_subtitrari)
        rec["stil_subtitrari"] = stil_vechi

    cuvinte = [w for w in cuvinte if str(w.get("t", "")).strip()]
    _scrie_json(cale_cuv, cuvinte)

    L.recs[cheie] = _finalizeaza(L.folder, n, rec, L.m, L.cfg)
    _scrie_json(L.jurnal, L.recs)
    _raport(L.folder, L.recs)
    return L.recs[cheie]


def regenereaza_meta(mid: str, n: int) -> dict:
    """Cere AI-ului local un titlu, o descriere si hashtaguri noi pentru clip_n (cu sablonul ca
    rezerva). Titlul nou apare in video la urmatoarea re-randare."""
    L = _Lucru(mid)
    rec = dict(L.recs[str(n)])
    cuvinte = json.loads((L.out / f"clip_{n:02}.words.json").read_text(encoding="utf-8-sig"))
    _meta_ai(rec, cuvinte, L.m, forteaza=True)
    d = sablon.descriere(cuvinte, L.m, rec.get("titlu_sursa", ""), meta_ai=rec.get("meta_ai"))
    rec.update(hook=d["hook"], descriere=d["descriere"], hashtaguri=d["hashtaguri"],
               probleme=list(d["probleme"]))
    (L.out / f"clip_{n:02}.txt").write_text(d["descriere"] + "\n", encoding="utf-8")
    L.recs[str(n)] = rec
    _scrie_json(L.jurnal, L.recs)
    return {**d, "titlu_ecran": rec.get("titlu_ecran", ""), "ai": bool(rec.get("meta_ai"))}


def retranscrie(mid: str, n: int, progres_cb=None) -> dict:
    """Refa textul clipului n cu setarile Whisper curente (vezi [transcriere]), pe aceeasi sursa si
    aceleasi taieturi, apoi il re-randeaza. Corectiile manuale facute pana acum se pierd.
    Util pentru clipurile facute inainte de modelul mai bun sau cu cuvinte gresite."""
    L = _Lucru(mid, progres_cb=progres_cb)
    cheie = str(n)
    if cheie not in L.recs:
        raise EroareClip(f"Nu există clip_{n:02} în proiectul {mid}.")
    rec = dict(L.recs[cheie])
    sursa = _rezolva_sursa(L.folder, rec["fisier_sursa"])
    if not sursa.is_file():
        raise EroareClip("Sursa acestui clip nu e pe acest calculator (sursele nu se sincronizează), "
                         "deci nu pot retranscrie. Refă clipul din link pe calculatorul unde e sursa.")
    bucati = [list(b) for b in rec["bucati"]]
    L.titlu_sursa = rec.get("titlu_sursa", "")
    a = max(bucati[0][0] - 1.0, 0.0)
    b = min(bucati[-1][1] + 1.0, info_video(sursa)["durata"])
    L.progres(15, f"Retranscriu clip_{n:02} cu modelul bun (poate dura 1-2 minute)...")
    cuv, lb = transcriere.transcrie(sursa, L.cfg, L.limba, start=a, durata=b - a,
                                    prompt=L.prompt, glosar=L.glosar, forteaza=True)
    transcriere.descarca_model()
    if not L.limba and lb:
        L.actualizeaza(limba_detectata=lb)
    absolut = [{**w, "s": round(w["s"] + a, 3), "e": round(w["e"] + a, 3)} for w in cuv]
    noi = selectie.remapeaza(absolut, 0, len(absolut) - 1, bucati) if absolut else []
    if not noi:
        raise EroareClip("Nu am găsit vorbire în clip la retranscriere.")
    noi = _combina_clip_cu_youtube(L, rec, noi)
    cale = (L.out / f"clip_{n:02}").with_suffix(".words.json")
    vechi = cale.read_bytes() if cale.is_file() else None
    _scrie_json(cale, noi)
    rec["meta_ai"] = None            # descrierea se rescrie pe textul corect; titlul ramane
    L.progres(70, "Re-randez clipul cu textul nou...")
    try:
        L.recs[cheie] = _finalizeaza(L.folder, n, rec, L.m, L.cfg)
    except Exception:
        # randarea a esuat: textul vechi (cu corecturile manuale) se pune la loc, ca .words.json
        # sa se potriveasca in continuare cu clipul si .srt-ul care au ramas (recenzie 6 dec 2026)
        if vechi is not None:
            cale.write_bytes(vechi)
        raise
    _scrie_json(L.jurnal, L.recs)
    _raport(L.folder, L.recs)
    return L.recs[cheie]
