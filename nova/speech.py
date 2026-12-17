"""Ears (microphone -> voice activity detection -> Whisper) and Mouth (Kokoro -> speakers)."""
import collections
import queue
import re
import subprocess
import threading
import time

import numpy as np
import sounddevice as sd

TTS_RATE = 24000
MIC_RATE = 16000
SAY_AS = {"M.Sc.": "M S C", "M.Sc": "M S C", "Zia": "Zeeya", " AI ": " A I ", "AI.": "A I.", "AI,": "A I,",
          "e.g.": "for example", "i.e.": "that is", "&": " and ", "Q&A": "Q and A", "vs.": "versus"}


def clean_for_speech(text: str) -> str:
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_`#>|]+", "", text)
    text = re.sub(r"^\s*[-•]\s*", "", text, flags=re.M)
    text = re.sub(r"\[(\d+)\]", "", text)
    text = " " + re.sub(r"\s+", " ", text).strip() + " "
    for k, v in SAY_AS.items():
        text = text.replace(k, v)
    return text.strip()


def split_sentences(text: str):
    return [s for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


class Mouth:
    """Speaks sentence by sentence through ONE always-open audio stream.

    Opening a new audio stream per sentence makes macOS pop, so the stream stays open and a
    callback feeds it from a queue. Each sentence gets 6 ms fades and a short pause after it.
    The next sentence is synthesised while the current one plays. Supports instant stop and
    "ducking" (dropping the volume while it checks whether someone is talking over it).
    """
    FADE = int(TTS_RATE * 0.006)
    GAP = np.zeros(int(TTS_RATE * 0.12), dtype=np.float32)

    def __init__(self, voice: str, speed: float, state):
        from kokoro import KPipeline
        self.voice, self.speed, self.state = voice, speed, state
        self.pipe = KPipeline(lang_code="b" if voice.startswith("b") else "a", repo_id="hexgrad/Kokoro-82M")
        self.text_q = queue.Queue()
        self.buf = collections.deque()            # items: {"gen", "audio", "pos", "text"}
        self.gen = 0                              # bumps on stop(); stale items are dropped
        self.lock = threading.Lock()
        self.queued = 0                           # written under lock by say()/play_file()
        self.done_synth = 0                       # written only by the synth thread
        self.done_play = 0                        # written only by the audio callback
        self.file_text = ""
        self.cur_text = ""
        self.gain, self.target_gain = 1.0, 1.0
        self.fade_out = False
        self._level = 0.0
        self.last_sound = 0.0
        self.recent = collections.deque(maxlen=20)   # (time, text) of what Nova said, for echo checks
        self._synth("Warming up.")
        self.last_cb = time.time()
        self._open_stream()
        threading.Thread(target=self._synth_loop, daemon=True).start()
        threading.Thread(target=self._watchdog, daemon=True).start()

    def _open_stream(self):
        self.stream = sd.OutputStream(samplerate=TTS_RATE, channels=1, dtype="float32", blocksize=2048,
                                      latency="high", callback=self._callback)
        self.stream.start()
        self.last_cb = time.time()

    def _watchdog(self):
        """If the audio device stops asking for sound (device switched, sleep, another app grabbed it), reopen it."""
        while True:
            time.sleep(0.5)
            if (self.buf or self.fade_out) and time.time() - self.last_cb > 1.5:
                self.state.log("audio output stalled: reopening the speaker stream")
                try:
                    self.stream.abort()
                    self.stream.close()
                except Exception:
                    pass
                try:
                    self._open_stream()
                except Exception as e:
                    self.state.log(f"could not reopen audio: {e}")
                    time.sleep(2)

    # ---------- public
    @property
    def pending(self):
        return self.queued - self.done_synth - self.done_play

    @property
    def speaking(self) -> bool:
        return self.pending > 0

    def say(self, text: str):
        for s in split_sentences(clean_for_speech(text)):
            with self.lock:
                self.queued += 1
            self.text_q.put((self.gen, s))

    def play_file(self, path: str, text: str = ""):
        with self.lock:
            self.queued += 1
        self.text_q.put((self.gen, ("FILE", path, text)))

    def stop(self):
        with self.lock:
            self.gen += 1
        self.fade_out = True                      # the callback ramps to silence, then drops the rest
        self.target_gain = 1.0
        threading.Timer(0.4, self._force_clear).start()

    def _force_clear(self):
        """Safety net: if the audio callback didn't run (device stalled), drop the queued audio ourselves."""
        if self.fade_out:
            self.fade_out = False
            while self.buf:
                self.buf.popleft()
                self.done_play += 1
            self.last_sound = time.time()

    def duck(self):
        self.target_gain = 0.25

    def unduck(self):
        self.target_gain = 1.0

    def wait(self, timeout=120):
        t = time.time()
        while self.speaking and time.time() - t < timeout:
            time.sleep(0.05)

    def level(self) -> float:
        return self._level if self.speaking else 0.0

    def caption(self) -> str:
        return self.cur_text if self.speaking else ""

    def recent_text(self, seconds=20) -> str:
        now = time.time()
        parts = [t for at, t in list(self.recent) if now - at < seconds]
        if any(item.get("file") for item in list(self.buf)):
            parts.append(self.file_text)
        return " ".join(parts)

    # ---------- internals
    def _synth(self, text):
        a = np.concatenate([c.audio.numpy() for c in self.pipe(text, voice=self.voice, speed=self.speed)]).astype(np.float32)
        if len(a) > 2 * self.FADE:
            ramp = np.linspace(0, 1, self.FADE, dtype=np.float32)
            a[:self.FADE] *= ramp
            a[-self.FADE:] *= ramp[::-1]
        return np.concatenate([a, self.GAP])

    def _synth_loop(self):
        while True:
            gen, item = self.text_q.get()
            if gen != self.gen:
                self.done_synth += 1
                continue
            if isinstance(item, tuple):                       # an audio file, e.g. the intro
                self._play_file(gen, item[1], item[2])
                continue
            try:
                audio = self._synth(item)
            except Exception as e:
                self.state.log(f"voice error: {e}")
                self.done_synth += 1
                continue
            if gen != self.gen:
                self.done_synth += 1
                continue
            self.buf.append({"gen": gen, "audio": audio, "pos": 0, "text": item})

    def _play_file(self, gen, path, text):
        """Play an audio file (the intro) through the same stream: works on every OS, can be interrupted and ducked."""
        from system import read_audio
        try:
            a, sr = read_audio(path)
        except Exception as e:
            self.state.log(f"can't play {path}: {e}")
            self.done_synth += 1
            return
        if sr != TTS_RATE:
            a = np.interp(np.arange(0, len(a), sr / TTS_RATE), np.arange(len(a)), a).astype(np.float32)
        peak = float(np.abs(a).max() or 1)
        a = (a / peak * 0.9).astype(np.float32) if peak > 1 else a.astype(np.float32)
        self.file_text = text
        self.done_synth += 1                    # hand over to the player: it counts the item when it finishes
        with self.lock:
            self.queued += 1
        self.buf.append({"gen": gen, "audio": a, "pos": 0, "text": "", "file": True})
        self.recent.append((time.time(), text))

    def _callback(self, out, frames, t, status):
        self.last_cb = time.time()
        out.fill(0)
        i = 0
        while i < frames and self.buf:
            item = self.buf[0]
            if item["gen"] != self.gen and not self.fade_out:
                self.buf.popleft(); self.done_play += 1; continue
            if item["pos"] == 0 and not item.get("file"):
                self.cur_text = item["text"]
                self.recent.append((time.time(), item["text"]))
            n = min(frames - i, len(item["audio"]) - item["pos"])
            out[i:i + n, 0] = item["audio"][item["pos"]:item["pos"] + n]
            item["pos"] += n
            i += n
            if item["pos"] >= len(item["audio"]):
                self.buf.popleft(); self.done_play += 1
                self.last_sound = time.time()
        if self.fade_out:                                     # stop(): ramp this block to silence, drop the rest
            out[:, 0] *= np.linspace(self.gain, 0, frames, dtype=np.float32)
            while self.buf:
                self.buf.popleft(); self.done_play += 1
            self.fade_out = False
            self.last_sound = time.time()
        elif self.gain != self.target_gain or self.gain != 1.0:
            out[:, 0] *= np.linspace(self.gain, self.target_gain, frames, dtype=np.float32)
            self.gain = self.target_gain
        self._level = float(min(1.0, np.sqrt(np.mean(out ** 2)) * 6))


class Ears:
    """Always-on listening: Silero VAD cuts speech into utterances, Whisper turns each into text.

    While Nova is talking the mic stays on (so you can interrupt), but speech only counts if it is
    clearly louder than the echo of Nova's own voice coming back from the speakers. The controller
    then compares the words with what Nova just said, to tell your voice from its echo.
    """

    HALLUCINATIONS = {"", "you", "thank you", "thanks for watching", "bye", "okay", "so", "uh", "um", "hmm"}

    def __init__(self, cfg, state, on_text, is_talking, on_speech_start=lambda: None):
        from silero_vad import VADIterator, load_silero_vad
        from system import stt_backend
        self.cfg, self.state, self.on_text, self.is_talking = cfg, state, on_text, is_talking
        self.on_speech_start = on_speech_start
        self.backend = stt_backend(cfg)
        if self.backend == "mlx":
            import mlx_whisper
            self.whisper = mlx_whisper
        else:
            from faster_whisper import WhisperModel
            model = cfg.get("stt_model_other", "auto")
            if model == "auto":                                    # big model on an NVIDIA GPU, fast small one on CPU
                try:
                    import ctranslate2
                    gpu = ctranslate2.get_cuda_device_count() > 0
                except Exception:
                    gpu = False
                model = "large-v3-turbo" if gpu else "small.en"
            self.fw = WhisperModel(model, device="auto", compute_type="default")
            self.backend += f" ({model})"
        state.log(f"speech recognition: {self.backend}")
        self.vad = VADIterator(load_silero_vad(), sampling_rate=MIC_RATE, threshold=0.5,
                               min_silence_duration_ms=550, speech_pad_ms=200)
        self.blocks = queue.Queue()
        self.echo_floor = 0.003                   # running loudness of Nova's echo in the mic
        self.barge_factor = float(cfg.get("barge_in_sensitivity", 3.0))
        self.prompt = f"Hey {cfg['name']}. {cfg['name']}, {cfg['owner']}, career cards, Zoho, Zia Agents, slides, seminar."
        self.transcribe(np.zeros(MIC_RATE, dtype=np.float32))      # load the model now, not on first word

    def _segments(self, audio):
        """Whisper segments as dicts (text, no_speech_prob, avg_logprob, compression_ratio), from either backend."""
        if self.backend.startswith("mlx"):
            out = self.whisper.transcribe(audio, path_or_hf_repo=self.cfg["stt_model"], language="en",
                                          initial_prompt=self.prompt, condition_on_previous_text=False, temperature=0.0)
            return out.get("segments", []), out["text"]
        segs, _ = self.fw.transcribe(audio, language="en", initial_prompt=self.prompt, beam_size=1,
                                     condition_on_previous_text=False, temperature=0.0, vad_filter=False)
        segs = [{"text": x.text, "no_speech_prob": x.no_speech_prob, "avg_logprob": x.avg_logprob,
                 "compression_ratio": x.compression_ratio} for x in segs]
        return segs, " ".join(x["text"] for x in segs)

    def transcribe(self, audio: np.ndarray) -> str:
        segs, full = self._segments(audio)
        out = {"segments": segs, "text": full}
        # Whisper invents words when it hears noise. Keep only segments it is confident are real speech.
        kept = []
        for seg in out.get("segments", []):
            if seg.get("no_speech_prob", 0) > 0.6 or seg.get("avg_logprob", 0) < -0.9 or seg.get("compression_ratio", 1) > 2.2:
                continue
            kept.append(seg["text"])
        text = " ".join(kept).strip() if out.get("segments") else out["text"].strip()
        if not text and self.addresses_nova(full):   # quiet or unsure, but clearly "Hey Nova ...": keep it
            text = full.strip()
        return "" if self.looks_garbled(text) else text

    def addresses_nova(self, text):
        t = re.sub(r"[^a-z ]", " ", (text or "").lower())
        t = re.sub(r"\s+", " ", t).strip()
        return any(t.find(w.replace(",", "")) in range(0, 13) for w in self.cfg.get("wake_words", []))

    @staticmethod
    def looks_garbled(text: str) -> bool:
        if not text:
            return True
        if re.search(r"[^\x00-\x7F\u2018\u2019\u201c\u201d\u2013\u2014\u20b9]", text):   # another script crept in
            return True
        words = re.findall(r"[a-z']+", text.lower())
        if any(words[i] == words[i + 1] == words[i + 2] for i in range(len(words) - 2)):   # "Bottom Bottom Bottom"
            return True
        return len(words) > 45                         # nobody gives a stage command that long

    def handle_audio(self, audio: np.ndarray, during_talk=False):
        text = ""
        level = float(np.sqrt(np.mean(audio ** 2)))
        if len(audio) >= MIC_RATE * 0.35 and level >= float(self.cfg.get("min_voice_level", 0.0)):
            if 0 < level < 0.05:                  # quiet room mic: lift the level so Whisper hears it clearly
                audio = np.clip(audio * min(0.05 / level, 8.0), -1.0, 1.0).astype(np.float32)
            text = self.transcribe(audio)
            if not text:
                self.state.log(f"🗑 dropped unclear audio ({len(audio) / MIC_RATE:.1f}s, level {level:.3f})", screen=False)
            if re.sub(r"[^a-z ]", "", text.lower()).strip() in self.HALLUCINATIONS:
                text = ""
        self.on_text(text, during_talk)          # "" tells the controller it was nothing (un-duck)

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _device(self):
        want = self.cfg.get("mic_device", "")
        if not want:
            return None
        for i, d in enumerate(sd.query_devices()):
            if want.lower() in d["name"].lower() and d["max_input_channels"] > 0:
                return i
        return None

    def _run(self):
        import torch
        try:
            stream = sd.InputStream(samplerate=MIC_RATE, channels=1, dtype="float32", blocksize=512,
                                    device=self._device(), callback=lambda d, f, t, s: self.blocks.put(d[:, 0].copy()))
            stream.start()
        except Exception as e:
            self.state.warn(f"Microphone unavailable ({e}). Use Space to type, or fix the mic and restart.")
            return
        dev = self._device()
        name = sd.query_devices(dev if dev is not None else sd.default.device[0])["name"]
        self.state.log(f"listening on: {name}")
        pre, rec, recording, loud, silent_since, talk_start = [], [], False, 0, time.time(), False
        while True:
            b = self.blocks.get()
            rms = float(np.sqrt(np.mean(b ** 2)))
            if float(np.abs(b).max()) > 1e-4:
                silent_since = time.time()
            elif time.time() - silent_since > 6:
                self.state.warn("The microphone sends pure silence. Allow microphone access for your terminal app "
                                "in System Settings > Privacy & Security > Microphone, then restart.")
                silent_since = time.time()
            self.state.mic_level = min(1.0, rms * 12)
            talking = self.is_talking()
            gate = max(0.012, self.echo_floor * self.barge_factor)
            if talking and not recording:
                self.echo_floor = 0.97 * self.echo_floor + 0.03 * rms      # learn how loud the echo is
            if not getattr(self.state, "mic_on", True):     # M key: mic switched off, hear nothing
                if recording:
                    recording, rec = False, []
                    self.state.set(hearing=False)
                continue
            ev = self.vad(torch.from_numpy(b))
            if recording:
                rec.append(b)
                loud += rms > gate
            else:
                pre = (pre + [b])[-10:]                      # ~0.3 s kept from before speech started
            if ev and "start" in ev and not recording:
                recording, rec, loud, talk_start = True, pre[:], 0, talking
                self.state.set(hearing=True)
            # while Nova talks, react as soon as the voice is clearly louder than its echo (~0.2 s)
            if recording and talk_start and loud == 6:
                self.on_speech_start()
            if recording and ((ev and "end" in ev) or len(rec) > MIC_RATE * 12 / 512):
                recording = False
                self.state.set(hearing=False)
                audio = np.concatenate(rec)
                rec = []
                if talk_start and loud < 6:              # only echo: never loud enough to be a person
                    self.on_text("", True)
                    continue
                try:
                    self.handle_audio(audio, during_talk=talk_start or talking)
                except Exception as e:
                    self.state.log(f"speech recognition error: {e}")
