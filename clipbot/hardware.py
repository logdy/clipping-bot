"""Auto-detectie hardware (RTX 4050 vs GTX 1050 Ti vs CPU) si eliberare memorie VRAM/RAM."""
import ctypes
import gc
import os
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

_DLL_ACTIVAT = False


def activeaza_dll_cuda() -> None:
    """Adauga folderele bin ale pachetelor nvidia-* din venv in PATH si DLL search path."""
    global _DLL_ACTIVAT
    if _DLL_ACTIVAT or os.name != "nt":
        return
    _DLL_ACTIVAT = True
    baza = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    if not baza.is_dir():
        return
    gasite = [p for p in baza.glob("*/bin") if p.is_dir()]
    for p in gasite:
        try:
            os.add_dll_directory(str(p))
        except OSError:
            pass
    if gasite:
        os.environ["PATH"] = ";".join(str(p) for p in gasite) + ";" + os.environ.get("PATH", "")


def _are_cublas() -> bool:
    activeaza_dll_cuda()
    for nume in ("cublas64_12.dll", "cublas64_11.dll"):
        try:
            ctypes.WinDLL(nume)
            return True
        except OSError:
            continue
    return False


@lru_cache(maxsize=1)
def detecteaza_gpu() -> dict:
    """Intoarce {'nume': str, 'vram_mb': int} sau {} daca nu exista GPU NVIDIA."""
    if not shutil.which("nvidia-smi"):
        return {}
    try:
        p = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=4, encoding="utf-8", errors="replace"
        )
        if p.returncode == 0 and p.stdout.strip():
            linie = p.stdout.strip().splitlines()[0]
            parti = [x.strip() for x in linie.split(",")]
            return {"nume": parti[0], "vram_mb": int(float(parti[1])) if len(parti) > 1 else 0}
    except Exception:  # noqa: BLE001
        pass
    return {}


@lru_cache(maxsize=1)
def cuda_disponibil() -> tuple:
    """Intoarce (ok: bool, compute_types: set)."""
    activeaza_dll_cuda()
    try:
        import ctranslate2
        if ctranslate2.get_cuda_device_count() > 0 and _are_cublas():
            return True, set(ctranslate2.get_supported_compute_types("cuda"))
    except Exception:  # noqa: BLE001
        pass
    return False, set()


def profil_whisper(cfg_t: dict = None, rapid: bool = False) -> dict:
    """Alege automat modelul, dispozitivul si tipul optim pentru placa curenta.
    rapid=True: folosit la pre-scanarea videourilor lungi (viteza maxima)."""
    cfg_t = cfg_t or {}
    cerut = (cfg_t.get("dispozitiv") or "auto").lower()
    gpu = detecteaza_gpu()
    vram = gpu.get("vram_mb", 0)
    are_cuda, tipuri = cuda_disponibil()

    if cerut != "cpu" and are_cuda:
        if "float16" in tipuri and vram >= 5500:
            # RTX 4050 6GB+ (Laptop Lenovo LOQ): viteza maxima Tensor Cores
            tip = "int8_float16" if rapid else "float16"
            model = "small" if rapid else (cfg_t.get("model") or "large-v3-turbo")
        elif "int8_float16" in tipuri:
            tip = "int8_float16"
            model = "small" if rapid else (cfg_t.get("model") or "large-v3-turbo")
        else:
            # GTX 1050 Ti 4GB (Pascal): int8 pe CUDA
            tip = "int8" if "int8" in tipuri else "float32"
            model = "base" if rapid else (cfg_t.get("model") or "large-v3-turbo")
        if "large-v3" in model and "turbo" not in model and vram < 8000 and "int8_float16" in tipuri:
            tip = "int8_float16"      # large-v3 in float16 abia incape in 6 GB; int8_float16 = aceeasi calitate, ~2 GB
        return {
            "model": model,
            "dispozitiv": "cuda",
            "tip": tip,
            "fire": cfg_t.get("fire", 0),
            "beam": 1 if rapid else cfg_t.get("beam", 5),
            "batch": 8 if vram >= 5500 else 4,
        }

    # Fallback CPU: folosim cel mult jumatate din firele logice (nucleele fizice) ca sa NU
    # blocheze niciodata Windows-ul / mouse-ul / kernelul pe sisteme cu 16 GB RAM!
    fire_sigure = max((os.cpu_count() or 4) // 2, 2)
    return {
        "model": "base" if rapid else (cfg_t.get("model") or "large-v3-turbo"),
        "dispozitiv": "cpu",
        "tip": "int8",
        "fire": cfg_t.get("fire", 0) or fire_sigure,
        "beam": 1 if rapid else min(cfg_t.get("beam", 5), 3),
        "batch": 4,
    }


_NVENC_MOTIV = {"text": ""}


def motiv_fara_nvenc(stderr: str) -> str:
    """De ce nu merge encoderul placii, in cuvinte simple (gol daca nu stim)."""
    import re
    m = re.search(r"minimum required Nvidia driver for nvenc is ([\d.]+)", stderr or "")
    if m:
        return (f"driverul plăcii video e prea vechi pentru FFmpeg (trebuie {m.group(1)}+). "
                "Actualizează-l din NVIDIA App → Drivers, apoi repornește laptopul.")
    return ""


@lru_cache(maxsize=1)
def suporta_nvenc() -> bool:
    """Testeaza real in 0.1s daca driverul NVIDIA actual accepta h264_nvenc in FFmpeg."""
    if not shutil.which("ffmpeg"):
        return False
    try:
        p = subprocess.run(
            ["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi",
             "-i", "color=c=black:s=256x256:d=0.1:r=30",
             "-c:v", "h264_nvenc", "-f", "null", "-"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5
        )
        if p.returncode:
            _NVENC_MOTIV["text"] = motiv_fara_nvenc(p.stderr)
        return p.returncode == 0
    except Exception:  # noqa: BLE001
        return False


@lru_cache(maxsize=1)
def suporta_hwaccel_cuda() -> bool:
    return suporta_nvenc()


def argumente_encodare_video(cfg_v: dict, gpu: bool = None) -> list:
    """Argumentele FFmpeg optime pentru randarea finala Single-Pass (gpu=False: x264)."""
    crf = str(cfg_v.get("crf", 20))
    if suporta_nvenc() if gpu is None else gpu:
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr",
                "-cq", crf, "-b:v", "0", "-maxrate", "12M"]
    preset = cfg_v.get("preset") or "veryfast"
    if preset == "medium":
        preset = "veryfast"
    fire_enc = str(max((os.cpu_count() or 4) // 2, 2))
    return ["-c:v", "libx264", "-preset", preset, "-crf", crf, "-threads", fire_enc]


def flags_proces_fundal() -> int:
    """Pe Windows ruleaza FFmpeg cu prioritate BELOW_NORMAL ca PC-ul sa nu inghete niciodata."""
    return getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) if os.name == "nt" else 0


def model_llm_recomandat() -> str:
    """Qwen3 4B (~2,6 GB) pe placi de 6 GB+ (RTX 4050: ramane loc pentru context), Qwen3 1.7B
    pe placi mai mici sau fara GPU. Se poate schimba din config/editor.toml, sectiunea [llm]."""
    vram = detecteaza_gpu().get("vram_mb", 0)
    return "qwen3:4b" if vram >= 5000 else "qwen3:1.7b"


def elibereaza_memorie() -> None:
    """Forteaza eliberarea RAM/VRAM intre etape (Whisper -> LLM -> Randare)."""
    gc.collect()


def rezumat() -> dict:
    gpu = detecteaza_gpu()
    are_cuda, tipuri = cuda_disponibil()
    nvenc = suporta_nvenc()
    pw = profil_whisper()
    return {
        "gpu": gpu.get("nume") or " doar CPU",
        "vram_mb": gpu.get("vram_mb", 0),
        "whisper_mod": f"{pw['dispozitiv'].upper()} ({pw['tip']})",
        "whisper_cuda_gata": are_cuda,
        "video_encoder": "NVIDIA NVENC (GPU)" if nvenc else "Single-Pass x264 (Rapid)",
        "llm_recomandat": model_llm_recomandat(),
        "nvenc_motiv": "" if nvenc else _NVENC_MOTIV["text"],
    }
