"""Check that this computer can run Nova, and say how to fix anything that's missing. Any OS.

    macOS / Linux:  .venv/bin/python doctor.py
    Windows:        .venv\\Scripts\\python doctor.py
"""
import importlib
import json
import shutil
import socket
import sys
import tomllib
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
ok_count, problems = 0, 0


def check(name, ok, fix="", warn=False):
    global ok_count, problems
    mark = "✓" if ok else ("!" if warn else "✗")
    print(f"  {mark} {name}" + ("" if ok or not fix else f"\n      → {fix}"))
    if ok:
        ok_count += 1
    elif not warn:
        problems += 1


def main():
    import system
    cfg = tomllib.loads((HERE / "config.toml").read_text())["companion"]
    print(f"Nova doctor: {system.describe()}\n")

    print("Python and packages")
    check(f"Python {sys.version.split()[0]}", (3, 10) <= sys.version_info[:2] <= (3, 12), "Use Python 3.10 to 3.12")
    stt = system.stt_backend(cfg)
    for mod, why in [("ollama", "brain client"), ("kokoro", "voice"), ("sounddevice", "audio in/out"),
                     ("soundfile", "audio files"), ("silero_vad", "voice detection"),
                     ("mlx_whisper" if stt == "mlx" else "faster_whisper", f"speech recognition ({stt})"),
                     ("fastapi", "stage server"), ("ddgs", "web search"), ("keyring", "password store"),
                     ("dateparser", "reminders"), ("markdown", "notes")]:
        try:
            importlib.import_module(mod)
            check(f"{mod} ({why})", True)
        except Exception as e:
            check(f"{mod} ({why})", False, f"Run install.py again ({type(e).__name__}: {str(e)[:80]})")

    print("\nBrain (Ollama)")
    try:
        tags = json.loads(urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=3).read())
        have = {m["name"] for m in tags.get("models", [])} | {m["name"].split(":")[0] for m in tags.get("models", [])}
        check("Ollama is running", True)
        check(f"model {cfg['model']}", cfg["model"] in have, f"ollama pull {cfg['model']}")
        check("embedding model nomic-embed-text", "nomic-embed-text:latest" in have or "nomic-embed-text" in have,
              "ollama pull nomic-embed-text")
    except Exception:
        check("Ollama is running", False, "Install from https://ollama.com/download and start it")

    print("\nAudio")
    try:
        import sounddevice as sd
        devs = sd.query_devices()
        ins = [d["name"] for d in devs if d["max_input_channels"] > 0]
        outs = [d["name"] for d in devs if d["max_output_channels"] > 0]
        check(f"microphone ({ins[0] if ins else 'none'})", bool(ins), "Plug in a microphone; on Linux: sudo apt install libportaudio2")
        check(f"speakers ({outs[0] if outs else 'none'})", bool(outs), "Connect speakers or headphones")
    except Exception as e:
        check("audio system", False, f"On Linux: sudo apt install libportaudio2 ({e})")
    check("ffmpeg (only for MP3/M4A files)", bool(shutil.which("ffmpeg")), "Optional. WAV files work without it", warn=True)

    print("\nKnowledge and accounts")
    kb = HERE / "kb" / "index"
    check("AI-agent library built", (kb / "vectors.npy").exists(), "Run kb/build_kb.py")
    check("agent news downloaded", (kb / "news.jsonl").exists(), "Run kb/news.py", warn=True)
    check("git (to refresh the library)", bool(shutil.which("git")), "Install git", warn=True)
    try:
        import keyring
        kr = keyring.get_keyring()
        backend = f"{type(kr).__module__.split('.')[-1]}.{type(kr).__name__}"
        check(f"password store ({backend})", "fail" not in backend.lower() and "null" not in backend.lower(),
              "Linux: install gnome-keyring or kwallet")
    except Exception as e:
        check("password store", False, str(e))
    from personal import secret
    check("mail connected", bool(secret("email")), "Optional: run setup_personal.py", warn=True)

    print("\nNetwork")
    s = socket.socket()
    free = s.connect_ex(("127.0.0.1", int(cfg["port"]))) != 0
    s.close()
    check(f"port {cfg['port']} free", free, "Nova is already running, or change port in config.toml", warn=not free)

    import socket as _s
    try:
        with _s.create_connection(("region1.v2.argotunnel.com", 7844), timeout=6):
            ok7844 = True
    except Exception:
        ok7844 = False
    check("internet tunnel port 7844 (so phones on any network can join)", ok7844,
          "Blocked on this network. Use the same Wi-Fi for phones, or put this laptop on a phone hotspot.", warn=True)
    import shutil as _sh
    check("cloudflared installed", bool(_sh.which("cloudflared")), "macOS: brew install cloudflared · Windows: winget install Cloudflare.cloudflared", warn=True)

    print(f"\n{ok_count} checks passed, {problems} problem(s)." + (" Ready to start Nova." if not problems else ""))
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
