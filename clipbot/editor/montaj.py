"""Randarea clipului vertical intr-un SINGUR pas FFmpeg (Single-Pass Render cu GPU NVENC sau
x264 rapid): fara fisiere .mkv intermediare si fara dubla encodare.
Suporta modurile: "crop" (1 om), "split2" (50/50 la 2 oameni), "split3" (3 panouri la 3 oameni),
"stream", "larg" (fara persoane, aproape tot ecranul) si "fit"."""
import shutil
import subprocess
import tempfile
from pathlib import Path

from .. import hardware
from ..comun import ASSETS, EroareClip, ffmpeg
from . import subtitrari
from .incadrare import SUS


def bucati_cu_cadre(intervale: list, plan: list, origine: float) -> list:
    """Intersecteaza intervalele pastrate cu cadrele camerei.
    Intoarce [(start_abs, sfarsit_abs, mod, x)]."""
    rezultat = []
    for a, b in intervale:
        for pa, pb, mod, x in plan:
            s, e = max(a, origine + pa), min(b, origine + pb)
            if e - s > 0.02:
                rezultat.append((s, e, mod, x))
    return rezultat


def _par(x: int) -> int:
    return int(x) // 2 * 2


ZOOM_LARG = 0.78   # modul "larg": cat din inaltimea ecranului umple imaginea (1 = tot ecranul)


def ascutire_pentru(h: int, cfg_v: dict) -> float:
    """Cat de tare se accentueaza detaliile dupa marire (filtrul unsharp). Doar la surse sub
    1440p: acolo fata decupata se mareste de ~1,5-1,9 ori si iese moale. O sursa 4K se
    micsoreaza (lanczos o tine clara), iar accentuarea ar scoate doar zgomotul compresiei."""
    return float(cfg_v.get("ascutire", 0.6)) if h < 1440 else 0.0


def _filtru(mod: str, x, w: int, h: int, W: int, H: int, fps: float,
            intrare: str = "[0:v]", iesire: str = "[v]", sufix: str = "",
            ascutire: float = 0.0, zoom: float = ZOOM_LARG) -> str:
    final = f"setsar=1,fps={fps},format=yuv420p{iesire}"
    # format 8 biti planar INAINTE de orice filtru: cu -hwaccel cuda si surse AV1/VP9 10 biti,
    # cadrele vin ca nv12/p010; un clip „larg” avea in fundalul estompat croma pe jumatate zero
    # (verde pur in dreapta, gri in stanga) — vezi culori_stricate()
    intrare = f"{intrare}format=yuv420p,"
    if ascutire > 0 and mod != "fit":   # fit micsoreaza imaginea: nu are ce accentua
        final = f"unsharp=5:5:{ascutire:.2f}:5:5:0," + final
    if mod == "crop":
        lc = min(int(h * 9 / 16) // 2 * 2, _par(w))
        return f"{intrare}crop={lc}:{h}:{x}:0,scale={W}:{H}:flags=lanczos,{final}"
    if mod in ("split2", "split3"):
        k = len(x)
        inalt = [_par(H // k)] * (k - 1)
        inalt.append(H - sum(inalt))
        pads = [f"[sp{i}{sufix}]" for i in range(k)]
        panouri = [f"[pn{i}{sufix}]" for i in range(k)]
        linii = [f"{intrare}split={k}" + "".join(pads)]
        for i, ((cx_, cy_, cw_, ch_), hp) in enumerate(zip(x, inalt)):
            linii.append(f"{pads[i]}crop={cw_}:{ch_}:{cx_}:{cy_},"
                         f"scale={W}:{hp}:flags=lanczos{panouri[i]}")
        linie = "".join(panouri) + f"vstack=inputs={k}"
        y = 0
        for hp in inalt[:-1]:
            y += hp
            linie += f",drawbox=x=0:y={y - 2}:w={W}:h=4:color=black@0.85:t=fill"
        linii.append(f"{linie},{final}")
        return ";".join(linii)
    if mod == "stream":
        fx, fy, fw, fh = x
        Hs = round(H * SUS / 2) * 2
        Hj = H - Hs
        jw = min(_par(h * W / Hj), _par(w))
        jx = (w - jw) / 2
        if fx + fw / 2 > w / 2 and fx - jw >= jx - 0.1 * w:
            jx = min(jx, fx - jw)
        elif fx + fw / 2 <= w / 2 and fx + fw + jw <= w and fx + fw <= jx + 0.1 * w:
            jx = max(jx, fx + fw)
        jx = _par(max(jx, 0))
        a, b, sus, jos = f"[a{sufix}]", f"[b{sufix}]", f"[sus{sufix}]", f"[jos{sufix}]"
        return (f"{intrare}split{a}{b};"
                f"{a}crop={fw}:{fh}:{fx}:{fy},scale={W}:{Hs}:flags=lanczos{sus};"
                f"{b}crop={jw}:{h}:{jx}:0,scale={W}:{Hj}:flags=lanczos{jos};"
                f"{sus}{jos}vstack,{final}")
    # fundalul: imaginea marita pe tot ecranul si estompata. Inainte se facea la 1/4 din
    # rezolutie cu boxblur si iesea in pete de culoare ("fundalul e nașpa", 6 dec 2026);
    # acum la 1/2 din rezolutie, cu estompare gaussiana lina si culori putin stinse.
    Wf, Hf, sigma = _par(W // 2), _par(H // 2), max(round(W / 54), 8)
    a, b, bg, fg = f"[fa{sufix}]", f"[fb{sufix}]", f"[bg{sufix}]", f"[fg{sufix}]"
    fundal = (f"{a}scale={Wf}:{Hf}:force_original_aspect_ratio=increase,"
              f"crop={Wf}:{Hf},gblur=sigma={sigma}:steps=3,scale={W}:{H}:flags=bicubic,"
              f"eq=brightness=-0.10:saturation=0.85{bg};")
    if mod == "larg":
        # „zoom out” fara persoane: o bucata mai lata decat 9:16 (cat sa umple `zoom` din inaltime),
        # marita pe toata latimea; sus si jos ramane putin fundal estompat din aceeasi imagine
        lc = int(h * 9 / 16)
        cw = min(_par(lc / max(min(zoom, 1.0), 0.3)), _par(w))
        cx = _par(min(max(float(x) - cw / 2, 0), w - cw))
        return (f"{intrare}split{a}{b};" + fundal +
                f"{b}crop={cw}:{h}:{cx}:0,scale={W}:-2:flags=lanczos{fg};"
                f"{bg}{fg}overlay=(W-w)/2:(H-h)/2,{final}")
    return (f"{intrare}split{a}{b};" + fundal +
            f"{b}scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos{fg};"
            f"{bg}{fg}overlay=(W-w)/2:(H-h)/2,{final}")


def pozitie_subtitrare(bucati: list, cfg: dict) -> int:
    """In 'stream' subtitrarea sta la 40% (intre facecam si joc); in 'split2' sta la 50%
    (exact pe linia mediana dintre cei 2 vorbitori); in 'split3' pe linia dintre panoul 2 si 3
    (jos, sub bărbia persoanei din mijloc), ca sa nu acopere nicio fata."""
    durate = {}
    for a, b, mod, _ in bucati:
        durate[mod] = durate.get(mod, 0) + b - a
    total = sum(durate.values() or [1])
    H = cfg["video"]["inaltime"]
    if durate.get("split3", 0) > 0.4 * total:
        return _par(H * 2 // 3)
    if durate.get("split2", 0) + durate.get("split3", 0) > 0.4 * total:
        return _par(H // 2)
    if durate.get("stream", 0) > 0.5 * total:
        return round(H * SUS / 2) * 2
    return cfg["subtitrari"]["y"]


def randeaza(sursa: Path, bucati: list, cuvinte: list, iesire: Path, cfg: dict,
             info: dict) -> float:
    v = cfg["video"]
    W, H, fps = v["latime"], v["inaltime"], round(info["fps"])
    sursa = Path(sursa).resolve()
    iesire = iesire.resolve()
    iesire.parent.mkdir(parents=True, exist_ok=True)
    if not bucati:
        raise EroareClip("Nu există segmente de randat.")

    baza_seek = max(bucati[0][0] - 0.25, 0.0)
    limita_t = (bucati[-1][1] - baza_seek) + 0.5

    with tempfile.TemporaryDirectory(prefix="clipbot_") as t:
        temp = Path(t)
        shutil.copytree(ASSETS / "fonts", temp / "fonts")

        segmente_norm, total = [], 0.0
        for a, b, mod, x in bucati:
            cadre = max(round((b - a) * fps), 1)
            d = cadre / fps
            segmente_norm.append((a - baza_seek, d, cadre, mod, x))
            total += d

        cfg_sub = {**cfg, "subtitrari": {**cfg["subtitrari"],
                                         "y": pozitie_subtitrare(bucati, cfg)}}
        subtitrari.scrie(temp / "subs.ass", cuvinte, total, cfg_sub)

        n_seg = len(segmente_norm)
        linii_filtru = []
        if n_seg == 1:
            vin_pads = ["[0:v]"]
            ain_pads = ["[0:a:0]"]
        else:
            vin_pads = [f"[vin{i}]" for i in range(n_seg)]
            ain_pads = [f"[ain{i}]" for i in range(n_seg)]
            linii_filtru.append(f"[0:v]split={n_seg}" + "".join(vin_pads))
            linii_filtru.append(f"[0:a:0]asplit={n_seg}" + "".join(ain_pads))

        concat_intrari = []
        for i, (ra, d, cadre, mod, x) in enumerate(segmente_norm):
            rb = ra + d + 0.05
            fade = min(0.22, d / 3) if i == n_seg - 1 else 0.01    # final fara tăietură seacă
            vtrim = f"[vt{i}]"
            vout_seg = f"[vseg{i}]"
            aout_seg = f"[aseg{i}]"
            linii_filtru.append(
                f"{vin_pads[i]}trim=start={ra:.4f}:end={rb:.4f},setpts=PTS-STARTPTS{vtrim}"
            )
            linii_filtru.append(
                _filtru(mod, x, info["w"], info["h"], W, H, fps,
                        intrare=vtrim, iesire=f"[vf{i}]", sufix=f"_{i}",
                        ascutire=ascutire_pentru(info["h"], v),
                        zoom=float(v.get("zoom_larg") or ZOOM_LARG))
            )
            linii_filtru.append(f"[vf{i}]trim=end_frame={cadre},setpts=PTS-STARTPTS{vout_seg}")
            linii_filtru.append(
                f"{ain_pads[i]}atrim=start={ra:.4f}:end={ra + d:.4f},asetpts=N/SR/TB,"
                f"afade=t=in:d=0.01,afade=t=out:st={max(d - fade, 0):.4f}:d={fade:.4f},"
                f"aresample=48000,apad,atrim=0:{d:.4f},asetpts=N/SR/TB{aout_seg}"
            )
            concat_intrari.append(f"{vout_seg}{aout_seg}")

        if n_seg == 1:
            vcat, acat = "[vseg0]", "[aseg0]"
        else:
            vcat, acat = "[vcat]", "[acat]"
            linii_filtru.append(
                "".join(concat_intrari) + f"concat=n={n_seg}:v=1:a=1{vcat}{acat}"
            )

        if cfg["subtitrari"].get("pe_video", True):
            linii_filtru.append(f"{vcat}ass=subs.ass:fontsdir=fonts[vfinal]")
        else:   # fara subtitrari/titlu arse (ex. dublaj ElevenLabs, care pune propriile subtitrari)
            linii_filtru.append(f"{vcat}null[vfinal]")
        linii_filtru.append(
            f"{acat}loudnorm=I={v['lufs']}:TP=-1.5:LRA=11,aresample=48000,asetpts=N/SR/TB[afinal]"
        )

        (temp / "filtru.txt").write_text(";\n".join(linii_filtru) + "\n", encoding="utf-8")

        partial = iesire.with_name(iesire.stem + ".partial.mp4")
        gpu = hardware.suporta_nvenc()

        def ruleaza(cu_gpu: bool):
            hw_in = ["-hwaccel", "cuda"] if cu_gpu and hardware.suporta_hwaccel_cuda() else []
            enc_v = hardware.argumente_encodare_video(v, gpu=cu_gpu)
            ffmpeg("-y", *hw_in,
                   "-ss", f"{baza_seek:.4f}", "-t", f"{limita_t:.4f}", "-i", sursa,
                   "-/filter_complex", "filtru.txt",
                   "-map", "[vfinal]", "-map", "[afinal]",
                   *enc_v,
                   "-pix_fmt", "yuv420p", "-r", str(fps),
                   "-c:a", "aac", "-b:a", "192k", "-ac", "2",
                   "-movflags", "+faststart", partial, cwd=temp)

        try:
            ruleaza(gpu)
        except EroareClip as e:
            if not gpu:
                raise
            # placa video poate fi ocupata pe moment (memorie plina, driver): refacem pe procesor
            print(f"   (randarea pe placa video a esuat, o refac pe procesor: "
                  f"{str(e).splitlines()[-1][:160]})", flush=True)
            gpu = False
            ruleaza(False)

        if not partial.exists():
            raise EroareClip("Randarea nu a produs fișierul.")
        if culori_stricate(partial, total):
            if gpu:
                print("   ⚠️ clipul randat pe placa video are zone verzi stricate (culoare lipsă); "
                      "îl refac pe procesor...", flush=True)
                ruleaza(False)
            if culori_stricate(partial, total):
                print("   ⚠️ clipul are încă zone verzi stricate: trimite-mi jurnalul și versiunea "
                      "FFmpeg (ffmpeg -version).", flush=True)
        partial.replace(iesire)
    return round(total, 2)


def culori_stricate(cale: Path, durata: float, n: int = 6, prag: float = 0.02) -> bool:
    """Defectul „fundal verde”: zone in care croma (U si V) e ~0, adica verde pur peste imagine.
    In video natural U<12 si V<12 deodata practic nu apare (ar fi un verde mai intens decat
    poate arata camera), deci verificarea nu se declanseaza pe iarba sau pe un green screen.
    True daca pe cel putin un cadru din `n` peste `prag` din pixeli au croma zero."""
    W, H = 96, 170
    for i in range(n):
        t = max(durata, 0.1) * (i + 0.5) / n
        try:
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(cale),
                                "-frames:v", "1", "-vf", f"scale={W}:{H}", "-f", "rawvideo",
                                "-pix_fmt", "yuv444p", "-"], capture_output=True, timeout=60)
        except Exception:  # noqa: BLE001
            return False
        d = r.stdout
        if len(d) < 3 * W * H:
            continue
        u, v = d[W * H:2 * W * H], d[2 * W * H:3 * W * H]
        rele = sum(1 for a, b in zip(u, v) if a < 12 and b < 12)
        if rele > prag * W * H:
            return True
    return False


def titlu_de_pus(intrare: Path, durata: float, text: str, bucati: list, cfg: dict,
                 folder: Path, subtitrari_pe_video: bool) -> tuple:
    """PNG-ul titlului hook si pozitia lui (x, y in pixeli) pe clipul curat 9:16: locul preferat
    ([titlu] y), mutat doar daca acopera fete sau subtitrarile; textul se micsoreaza doar daca
    altfel tot acopera o fata (plasare_titlu, adaptat din OpenShorts)."""
    from . import plasare_titlu, titlu_imagine
    if not titlu_imagine.asigura_pillow():
        raise EroareClip("Lipsește Pillow (desenarea titlului). Rulează 1_INSTALEAZA.bat.")
    t = cfg.get("titlu") or {}
    W, H = cfg["video"]["latime"], cfg["video"]["inaltime"]
    kw = {"latime_video": W, "marime": int(t.get("marime", 38)), "contur": int(t.get("contur", 5)),
          "latime_max": float(t.get("latime_max", 0.86)), "font": t.get("font") or "Montserrat Black"}
    preferat = float(t.get("y", plasare_titlu.LEGACY_TOP))

    def masoara(scale):
        w, h = titlu_imagine.deseneaza(text, scale=scale, **kw).size
        return w / W, h / H
    fete = plasare_titlu.fete_pe_clip(intrare, durata, W, H)
    y_sub = pozitie_subtitrare(bucati, cfg) / H
    benzi = plasare_titlu.benzi_subtitrare(y_sub, subtitrari_pe_video)
    scale, y, _ = plasare_titlu.best_scale(masoara, fete, benzi, preferred=preferat)
    png = Path(folder) / "titlu.png"
    w, h = titlu_imagine.salveaza(text, png, scale=scale, **kw)
    y = preferat if y is None else y
    return png, _par((W - w) / 2), _par(min(max(y * H, 0), H - h))


def arde_pe_clip(intrare: Path, cuvinte: list, bucati: list, durata: float, iesire: Path,
                 cfg: dict, titlu: str = "", subtitrari_pe_video: bool = True) -> None:
    """Arde subtitrarile si/sau titlul hook peste un clip deja randat CURAT (fara subtitrari si
    fara titlu). Merge si fara videoul sursa (ex. pe calculatorul unde sursele nu s-au
    sincronizat). Titlul e o imagine (emoji color), vizibila de la primul cadru, fara fade,
    pe tot clipul ([titlu] durata = 0) sau primele N secunde."""
    v = cfg["video"]
    intrare, iesire = Path(intrare).resolve(), Path(iesire).resolve()
    titlu = (titlu or "").strip()
    with tempfile.TemporaryDirectory(prefix="clipbot_") as t:
        temp = Path(t)
        shutil.copytree(ASSETS / "fonts", temp / "fonts")
        intrari, lant, ultim = ["-i", intrare], [], "[0:v]"
        if subtitrari_pe_video:
            cfg_sub = {**cfg, "titlu_ecran": "",
                       "subtitrari": {**cfg["subtitrari"], "y": pozitie_subtitrare(bucati, cfg)}}
            subtitrari.scrie(temp / "subs.ass", cuvinte, durata, cfg_sub)
            lant.append(f"{ultim}ass=subs.ass:fontsdir=fonts[vs]")
            ultim = "[vs]"
        if titlu:
            png, x, y = titlu_de_pus(intrare, durata, titlu, bucati, cfg, temp, subtitrari_pe_video)
            intrari += ["-loop", "1", "-i", png]
            cat = float((cfg.get("titlu") or {}).get("durata") or 0)
            activ = f":enable='lt(t,{cat:.2f})'" if cat > 0 else ""
            lant.append(f"{ultim}[1:v]overlay={x}:{y}:shortest=1:format=auto{activ}[vt]")
            ultim = "[vt]"
        if not lant:
            shutil.copy2(intrare, iesire)
            return
        lant.append(f"{ultim}format=yuv420p[vo]")
        partial = iesire.with_name(iesire.stem + ".partial.mp4")

        def ruleaza(cu_gpu: bool):
            ffmpeg("-y", *intrari, "-filter_complex", ";".join(lant), "-map", "[vo]", "-map", "0:a?",
                   *hardware.argumente_encodare_video(v, gpu=cu_gpu), "-pix_fmt", "yuv420p",
                   "-c:a", "copy", "-movflags", "+faststart", partial, cwd=temp)

        try:
            ruleaza(hardware.suporta_nvenc())
        except EroareClip:
            ruleaza(False)
        if not partial.exists():
            raise EroareClip("Nu am putut arde subtitrările / titlul pe clip.")
        partial.replace(iesire)
