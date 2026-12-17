# Nova: a voice AI agent that runs on your own laptop

Nova is the on-stage voice agent from the *Agents: Your Next Career Move* seminar. Say "Hey Nova", ask anything, and it answers out loud. It searches its own library on AI agents, can run your slides, answers audience questions from phones, and draws diagrams. Everything runs **locally and free**: no paid API.

| Part | Tool (all open source / free) |
|---|---|
| Brain | [Ollama](https://ollama.com) running `gpt-oss:20b`, `qwen3:8b` or `qwen3:4b` (picked by your RAM) |
| Ears | Silero VAD + Whisper (mlx-whisper on Apple Silicon, faster-whisper elsewhere) |
| Voice | Kokoro TTS |
| Memory | A local RAG library of AI-agent docs (`kb/`) + daily news |
| Stage | FastAPI web pages: stage, slides, phone page for the audience |

## Requirements
- Windows 10/11, macOS 14+, or Linux · **Python 3.10–3.12** (not 3.13+)
- RAM: 8 GB minimum (`qwen3:4b`), 16 GB recommended, 24 GB+ for `gpt-oss:20b`
- About 20–40 GB free disk · a microphone and speakers

## Install
```bash
# 1. Install Ollama from https://ollama.com/download and start it
# 2. Linux only: sudo apt install libportaudio2
cd nova
python3 install.py          # Windows: py -3.12 install.py
.venv/bin/python doctor.py  # Windows: .venv\Scripts\python doctor.py
.venv/bin/python companion.py
```
`install.py` creates the Python environment, picks a model for your RAM, downloads it, and builds the knowledge library (about 5 minutes). Open the **STAGE** link it prints, and say **"Hey Nova"**.

## Make it yours
- `config.toml`: set `owner` to your name, and choose the model and voice
- `knowledge.md`: facts about you that Nova may share
- `rules.md`: what Nova must never say
- `slides/index.html`: your deck (one `<section class="slide">` per slide, speaker notes in `<aside class="notes">`)
- Optional personal assistant (mail, calendar): `python setup_personal.py`. Secrets go in your OS keychain, never in files.

Full keyboard and voice controls: [STAGE_GUIDE.md](STAGE_GUIDE.md).
