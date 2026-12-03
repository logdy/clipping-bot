"""Instalare pe Windows: mediu Python, FFmpeg, Node.js, teste.
Ruleaza cu Python 3.10 din sistem (vezi 1_INSTALEAZA.bat). Scrie totul in jurnal.txt."""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

RADACINA = Path(__file__).resolve().parent.parent
JURNAL = RADACINA / "jurnal.txt"
STARE = RADACINA / "stare_instalare.json"
VENV_PY = RADACINA / ".venv" / "Scripts" / "python.exe"
stare = {"pornit": time.strftime("%Y-%m-%d %H:%M:%S"), "pasi": {}}


def log(text: str) -> None:
    linie = f"{time.strftime('%H:%M:%S')} {text}"
    print(linie, flush=True)
    with open(JURNAL, "a", encoding="utf-8") as f:
        f.write(linie + "\n")


def pas(nume: str, ok: bool, detalii: str = "") -> None:
    stare["pasi"][nume] = {"ok": ok, "detalii": detalii[-1500:]}
    STARE.write_text(json.dumps(stare, indent=2, ensure_ascii=False), encoding="utf-8")
    log(f"[{'OK' if ok else 'EROARE'}] {nume} {detalii[-300:] if not ok else ''}")


def ruleaza(cmd: list, cwd=RADACINA) -> tuple:
    log("> " + " ".join(str(c) for c in cmd))
    p = subprocess.Popen([str(c) for c in cmd], cwd=cwd, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                         errors="replace", env=os.environ.copy())
    iesire = []
    for linie in p.stdout:
        linie = linie.rstrip()
        iesire.append(linie)
        print(linie, flush=True)
        with open(JURNAL, "a", encoding="utf-8") as f:
            f.write("    " + linie + "\n")
    return p.wait(), "\n".join(iesire)


def reincarca_path() -> None:
    """Dupa winget, PATH-ul nou e doar in registru; il citim fara a reporni."""
    import winreg
    parti = []
    for radacina, cheie in ((winreg.HKEY_LOCAL_MACHINE,
                             r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                            (winreg.HKEY_CURRENT_USER, "Environment")):
        try:
            with winreg.OpenKey(radacina, cheie) as k:
                parti.append(os.path.expandvars(winreg.QueryValueEx(k, "Path")[0]))
        except OSError:
            pass
    parti.append(str(Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links"))
    os.environ["PATH"] = ";".join(parti + [os.environ.get("PATH", "")])


def asigura(nume: str, comenzi: tuple, winget_id: str) -> bool:
    if any(shutil.which(c) for c in comenzi):
        pas(nume, True, shutil.which(next(c for c in comenzi if shutil.which(c))))
        return True
    log(f"{nume} lipsește, îl instalez cu winget ({winget_id}). Acceptă dacă Windows cere permisiunea.")
    cod, out = ruleaza(["winget", "install", "--id", winget_id, "-e",
                        "--accept-source-agreements", "--accept-package-agreements"])
    reincarca_path()
    ok = any(shutil.which(c) for c in comenzi)
    pas(nume, ok, out if not ok else "instalat")
    return ok


def main() -> int:
    JURNAL.write_text("", encoding="utf-8")
    log(f"Python sistem: {sys.version.split()[0]} ({sys.executable})")
    if sys.version_info[:2] < (3, 10):
        pas("python", False, "Trebuie Python 3.10 sau mai nou.")
        return 1
    pas("python", True, sys.version.split()[0])

    if not VENV_PY.exists():
        cod, out = ruleaza([sys.executable, "-m", "venv", ".venv"])
        if cod:
            pas("venv", False, out)
            return 1
    pas("venv", True)

    cod, out = ruleaza([VENV_PY, "-m", "pip", "install", "--disable-pip-version-check",
                        "-r", "requirements.txt"])
    pas("pachete", cod == 0, out)
    if cod:
        return 1

    if shutil.which("nvidia-smi"):
        log("Placă video NVIDIA detectată — instalez suportul CUDA (cublas + cudnn) pentru viteză GPU...")
        cod_gpu, out_gpu = ruleaza([VENV_PY, "-m", "pip", "install", "--disable-pip-version-check",
                                    "nvidia-cublas-cu12", "nvidia-cudnn-cu12"])
        pas("cuda-whisper", cod_gpu == 0, out_gpu)

    reincarca_path()
    ok = asigura("ffmpeg", ("ffmpeg",), "Gyan.FFmpeg")
    if ok:
        _, filtre = ruleaza(["ffmpeg", "-hide_banner", "-filters"])
        pas("ffmpeg-subtitrari", " ass " in filtre, "lipsește filtrul ass (libass)")
    asigura("javascript", ("node", "deno"), "OpenJS.NodeJS.LTS")

    cod, out = ruleaza([VENV_PY, "-m", "unittest", "discover", "-s", "tests", "-t", "."])
    pas("teste", cod == 0, out)

    if "--descarca" in sys.argv:
        mid, url = "farmos-iuliandemeter", "https://www.youtube.com/watch?v=a4xU7wa2HzA"
        if not (RADACINA / "data" / "missions" / mid / "mission.json").exists():
            cod, out = ruleaza([VENV_PY, "-m", "clipbot", "import"])
            pas("import", cod == 0, out)
        cod, out = ruleaza([VENV_PY, "-m", "clipbot", "fetch", mid, url])
        pas("descarcare", cod == 0, out)
    stare["terminat"] = time.strftime("%Y-%m-%d %H:%M:%S")
    STARE.write_text(json.dumps(stare, indent=2, ensure_ascii=False), encoding="utf-8")
    greseli = [n for n, v in stare["pasi"].items() if not v["ok"]]
    log("GATA, fără erori." if not greseli else f"GATA, cu erori la: {', '.join(greseli)}")
    return 1 if greseli else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        log(f"EROARE NEAȘTEPTATĂ: {e!r}")
        stare["eroare"] = repr(e)
        STARE.write_text(json.dumps(stare, indent=2, ensure_ascii=False), encoding="utf-8")
        sys.exit(2)
