"""Everything that differs between macOS, Windows and Linux, in one place.

Nova calls these helpers instead of OS commands, so the rest of the code is the same everywhere.
"""
import os
import platform
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

OS = "mac" if sys.platform == "darwin" else "windows" if sys.platform.startswith("win") else "linux"
APPLE_SILICON = OS == "mac" and platform.machine() == "arm64"


def _run(cmd, **kw):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=15, **kw)
    except Exception as e:
        return subprocess.CompletedProcess(cmd, 1, "", str(e))


# ------------------------------------------------------------------ links, files, apps
def open_url(url: str) -> bool:
    return webbrowser.open(url, new=2)


def open_file(path) -> bool:
    path = str(path)
    if OS == "windows":
        os.startfile(path)                                     # noqa: only exists on Windows
        return True
    return _run(["open" if OS == "mac" else "xdg-open", path]).returncode == 0


def open_app(name: str) -> bool:
    if OS == "mac":
        return _run(["open", "-a", name]).returncode == 0
    if OS == "windows":
        return _run(["cmd", "/c", "start", "", name]).returncode == 0      # apps registered in "App Paths"
    exe = shutil.which(name.lower().replace(" ", "-")) or shutil.which(name.lower().replace(" ", ""))
    if exe:
        subprocess.Popen([exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    return _run(["gtk-launch", name.lower().replace(" ", "-")]).returncode == 0


def quit_app(name: str) -> bool:
    if OS == "mac":
        return _run(["osascript", "-e", f'tell application "{name}" to quit']).returncode == 0
    if OS == "windows":
        exe = name if name.lower().endswith(".exe") else name.replace(" ", "") + ".exe"
        return _run(["taskkill", "/IM", exe]).returncode == 0
    return _run(["pkill", "-f", name.lower().replace(" ", "-")]).returncode == 0


def set_volume(percent: int) -> bool:
    p = max(0, min(100, int(percent)))
    if OS == "mac":
        return _run(["osascript", "-e", f"set volume output volume {p}"]).returncode == 0
    if OS == "windows":
        try:
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            dev = AudioUtilities.GetSpeakers()
            vol = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            vol.QueryInterface(IAudioEndpointVolume).SetMasterVolumeLevelScalar(p / 100, None)
            return True
        except Exception:
            return False
    if shutil.which("pactl"):
        return _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{p}%"]).returncode == 0
    return _run(["amixer", "-q", "sset", "Master", f"{p}%"]).returncode == 0


# ------------------------------------------------------------------ audio files
def read_audio(path):
    """Decode an audio file to (mono float32 samples, sample rate). WAV/FLAC/OGG natively; MP3/M4A via ffmpeg."""
    import numpy as np
    import soundfile as sf
    try:
        data, sr = sf.read(str(path), dtype="float32", always_2d=True)
        return data.mean(axis=1), sr
    except Exception:
        if not shutil.which("ffmpeg"):
            raise RuntimeError(f"Can't read {Path(path).name}: convert it to WAV, or install ffmpeg.")
        raw = subprocess.run(["ffmpeg", "-v", "quiet", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", "24000", "-"],
                             capture_output=True, check=True).stdout
        return np.frombuffer(raw, dtype=np.float32).copy(), 24000


def audio_seconds(path) -> float:
    try:
        import soundfile as sf
        return float(sf.info(str(path)).duration)
    except Exception:
        a, sr = read_audio(path)
        return len(a) / sr


# ------------------------------------------------------------------ speech recognition backend
def stt_backend(cfg) -> str:
    """mlx-whisper on Apple Silicon (fastest there), faster-whisper everywhere else (CPU, or NVIDIA GPU)."""
    want = (cfg.get("stt_backend") or "auto").lower()
    if want != "auto":
        return want
    if APPLE_SILICON:
        try:
            import mlx_whisper  # noqa: F401
            return "mlx"
        except ImportError:
            pass
    return "faster-whisper"


def describe() -> str:
    return f"{platform.system()} {platform.release()} ({platform.machine()}), Python {platform.python_version()}"
