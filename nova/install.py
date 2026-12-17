"""Install Nova on macOS, Windows or Linux. Run with Python 3.10, 3.11 or 3.12:

    macOS / Linux:  python3 install.py
    Windows:        py -3.12 install.py

It creates .venv, installs the open-source packages for this OS, picks a brain model that fits this
computer's memory, downloads the models through Ollama, and builds Nova's AI-agent knowledge library.
Then check everything with doctor.py.

Before you start, install Ollama (free, open source): https://ollama.com/download
Linux also needs PortAudio for the microphone:  sudo apt install libportaudio2   (Fedora: portaudio)
"""
import os
import re
import shutil
import subprocess
import sys
import venv
from pathlib import Path

HERE = Path(__file__).parent
WIN = os.name == "nt"
PY = HERE / ".venv" / ("Scripts/python.exe" if WIN else "bin/python")

# brain model by memory (GB of RAM, or unified memory on Apple Silicon)
MODELS = [(24, "gpt-oss:20b", "best: smart and fast, needs about 14 GB"),
          (16, "qwen3:8b", "good: about 6 GB"),
          (8, "qwen3:4b", "basic: about 3 GB"),
          (0, "qwen3:1.7b", "minimal: expect weaker answers")]


def ram_gb():
    try:
        if WIN:
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.ullTotalPhys / 2**30
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    except Exception:
        return 8


def step(msg):
    print(f"\n▶ {msg}", flush=True)


def main():
    if not (3, 10) <= sys.version_info[:2] <= (3, 12):
        sys.exit(f"Nova needs Python 3.10 to 3.12 (this is {sys.version.split()[0]}). Install one from python.org and rerun.")

    step("Creating the Python environment (.venv)")
    if not PY.exists():
        venv.create(HERE / ".venv", with_pip=True)
    subprocess.run([str(PY), "-m", "pip", "install", "-q", "--upgrade", "pip"], check=True)

    step("Installing open-source packages (a few minutes the first time)")
    subprocess.run([str(PY), "-m", "pip", "install", "-r", str(HERE / "requirements.txt")], check=True)

    step("Choosing a brain model for this computer")
    gb = ram_gb()
    cfg_path = HERE / "config.toml"
    cfg = cfg_path.read_text()
    current = re.search(r'^model = "([^"]+)"', cfg, re.M).group(1)
    pick = next((m, why) for min_gb, m, why in MODELS if gb >= min_gb - 0.5)
    print(f"  Memory: {gb:.0f} GB → {pick[0]} ({pick[1]})")
    if "--keep-model" not in sys.argv and current != pick[0]:
        cfg_path.write_text(re.sub(r'^model = "[^"]+"', f'model = "{pick[0]}"', cfg, count=1, flags=re.M))
        print(f"  config.toml: model changed from {current} to {pick[0]} (use --keep-model to keep yours)")
    model = pick[0] if "--keep-model" not in sys.argv else current

    step("Downloading models through Ollama")
    if not shutil.which("ollama"):
        print("  Ollama is not installed. Get it from https://ollama.com/download, start it, then rerun install.py.")
    else:
        for m in (model, "nomic-embed-text"):
            subprocess.run(["ollama", "pull", m])

    step("Building the AI-agent knowledge library and today's news (about 5 minutes)")
    if shutil.which("ollama") and shutil.which("git"):
        subprocess.run([str(PY), str(HERE / "kb" / "build_kb.py")])
        subprocess.run([str(PY), str(HERE / "kb" / "news.py")])
    else:
        print("  Skipped: needs Ollama and git. Run kb/build_kb.py later.")

    run = r".venv\Scripts\python companion.py" if WIN else ".venv/bin/python companion.py"
    doc = r".venv\Scripts\python doctor.py" if WIN else ".venv/bin/python doctor.py"
    print(f"\n✓ Installed. Check this computer:  {doc}\n  Start Nova:  {run}\n")


if __name__ == "__main__":
    main()
