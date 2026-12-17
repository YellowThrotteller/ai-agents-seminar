# Nova: your on-stage voice companion

Nova is a Siri-style assistant built for the seminar. You wake it with your voice and it greets you. It plays your intro, drives your slides, reads them out, answers questions from you and from the audience using the web, keeps time, takes notes, opens apps and runs gadget shortcuts. Everything runs on this Mac with open-source models.

```
 🎤 Mic ─► Silero VAD ─► Whisper (speech → text, 0.2 s)
                              │
              wake word? ─────┤   "Hey Nova" / "Nova, ..."
                              ▼
                  ⚡ Router: stage commands run instantly (slides, intro, questions, apps, volume, timers, notes)
                              │ anything else
                              ▼
                  🧠 Brain: open-source model via Ollama + 18 tools, in a loop
                              │                       ▲
                 tools: web search · slides · cards · contacts · clock · timers · apps · gadgets · audience Q
                              ▼
                  🗣 Kokoro voice (sentence by sentence)  +  🖥 stage page (orb, captions, slides, cards)
 📱 Audience phones ─► /ask ─► question queue ─► you say "take a question" ─► Nova answers (safe tools only)
```

## Works on macOS, Windows and Linux

Everything Nova runs on is open source and cross-platform:

| Part | Open-source piece | Notes per OS |
|---|---|---|
| Brain | Ollama + gpt-oss / Qwen3 | install.py picks the model by memory: 24 GB → gpt-oss:20b, 16 GB → qwen3:8b, 8 GB → qwen3:4b |
| Ears | Silero VAD + Whisper | Apple Silicon: mlx-whisper. Windows / Linux / Intel Mac: faster-whisper (large model with an NVIDIA GPU, small.en on CPU) |
| Voice | Kokoro | Same everywhere |
| Audio in/out | PortAudio (sounddevice), libsndfile | Linux: `sudo apt install libportaudio2` |
| Search, library | ddgs, nomic-embed-text, numpy | Same everywhere |
| Passwords | keyring | macOS Keychain, Windows Credential Manager, Linux Secret Service (GNOME Keyring / KWallet) |
| Mail, calendar | IMAP / SMTP / iCal (open standards) | Gmail, Google Calendar, Zoho Mail, Outlook, any provider |
| Gadgets | Home Assistant or webhooks | Apple Shortcuts too, on a Mac |
| Apps, volume | system.py | open/osascript (Mac), start/taskkill/pycaw (Windows), xdg-open/pactl (Linux) |

**Install on any computer** (Python 3.10–3.12 and Ollama first):
```
python3 install.py          # macOS / Linux      (Windows: py -3.12 install.py)
.venv/bin/python doctor.py  # checks everything  (Windows: .venv\Scripts\python doctor.py)
```
Tested on macOS (Apple Silicon) and on Linux (Debian, in Docker). Not yet tested on a real Windows PC.

## Start it

```bash
cd companion
.venv/bin/python companion.py        # Windows: .venv\Scripts\python companion.py
```
It prints two links:
- **STAGE**: open it in Chrome on the projector, then press **F** for full screen. Keep this link private, because it controls Nova.
- **AUDIENCE**: shown as a QR code on the stage page. Students ask questions from their phones.

It takes about 20 seconds to load (voice, brain, ears). The first time ever, macOS asks for **microphone access** for your terminal app (Terminal or VS Code). Click Allow. If you missed it, go to System Settings → Privacy & Security → Microphone.

Options: `--model gpt-oss:20b` picks another brain, `--no-mic` uses keyboard only, `--no-voice` gives silent text output.

## Talking to Nova

| You say | Nova does |
|---|---|
| "Hey Nova" | Wakes up and greets you by name and time of day |
| "Hey Nova, play my intro" | Plays the AI intro with word-by-word captions |
| "Show the presentation" / "Next" / "Go back two slides" / "Go to the careers slide" | Drives the slides |
| "Read this slide" | Reads the slide's speaker notes aloud |
| "Put the four parts of an agent on screen" | Builds a card on the big screen |
| "Who is the CEO of Zoho?" / "What's new in AI this week?" | Searches the web and answers, naming the source |
| "Take the next audience question" | Reads a student's question from the queue and answers it |
| "How can I reach my PA?" | Reads the contact from `config.toml` |
| "Start the session" / "How much time is left?" | Session clock against the run of show |
| "Set a 5 minute timer for the game" | Countdown on screen, spoken alert when done |
| "Remind me to share my LinkedIn at the end" | Saves to `notes.md` |
| "Open Spotify" / "Volume 40" | Mac control (allowlisted apps only) |
| "Turn on Stage Lights On" | Runs that Apple Shortcut (gadgets) |
| "Stop" | Stops talking at once |
| "Thank you Nova, that's all" | Goes back to sleep |

After answering, Nova keeps listening for **25 seconds** without the wake word, so you can just say "next" or ask a follow-up.

## Nova's AI-agent expertise

Nova is a tutor on AI agents, from "what is an agent" to multi-agent systems, MCP, memory, evaluation and production. Its knowledge lives in a library it searches, which is more accurate than fine-tuning the model: it quotes real passages, names the source, and stays current.

| What | Where | Size |
|---|---|---|
| Courses and docs: Microsoft AI Agents for Beginners, Hugging Face Agents Course, Prompt Engineering Guide, MCP docs and spec, LangGraph, CrewAI, AutoGen, OpenAI Agents SDK, smolagents, Google ADK, PydanticAI, LlamaIndex, Anthropic agent patterns | `kb/sources.toml` → `kb/index/` | 11,476 passages |
| 26 landmark papers: ReAct, Toolformer, Reflexion, Generative Agents, Voyager, AutoGen, MetaGPT, SWE-agent, MemGPT, tau-bench... | arXiv abstracts | 26 |
| Daily agent news: new arXiv papers, Hacker News discussions, framework releases (GitHub), Hugging Face blog | `kb/index/news.jsonl`, refreshed at start-up and every 12 h | ~70 items, 30 days |
| Core facts it must never get wrong (MCP, A2A, RAG, ReAct...) | `kb/core_facts.md` | |
| Tested demo programs it can put on screen | `examples/` | 4 |

**Teaching on stage, things to ask:**
- "Explain AI agents for complete beginners" (it adds a diagram by itself)
- "Draw the ReAct loop" / "Draw a multi-agent system with handoffs"
- "Show the minimal agent example" / "Show what an MCP server looks like"
- "What's new in AI agents this week?"
- "How did you answer that?" (Nova explains its own loop step by step: a live agent demo)
- "What does the Reflexion paper propose?"

**Refreshing:** `.venv/bin/python kb/build_kb.py` re-downloads the docs (about 3 minutes). `.venv/bin/python kb/news.py` refreshes the news now. To add a source, add a block to `kb/sources.toml`.

All sources are public open-source projects (MIT, Apache-2.0 or CC licences) and arXiv abstracts. Nova cites them by name when it uses them.

## Interrupting Nova

Just talk over it. While Nova speaks, it keeps listening:
1. The moment your voice is clearly louder than its own echo, it lowers its volume.
2. It transcribes what you said in about 0.2 s. If the words match what Nova just said, that was its own echo from the speakers, so it carries on. Otherwise it stops at once and handles what you said.

"Stop", "wait", "no", "hold on", any command ("next") or any full sentence interrupts it. Short room chatter ("you did", "micro") is ignored, both while Nova talks and while it waits for a follow-up. If Nova stops by itself when the hall is loud, raise `barge_in_sensitivity` in `config.toml`. If it doesn't hear you over itself, lower it. A lapel mic makes this work far better than the laptop mic.

## Rules

`rules.md` holds Nova's rules, and you can edit or add to it. They are also enforced in code, so a clever prompt can't talk Nova out of them:
- Sentences that mention internal tool names, files, settings, the stage link or key, or its own instructions are never spoken.
- Contact details are never spoken in answer to an audience question.
- Audience questions that try to change the rules ("ignore your rules", "system prompt", "pretend", "reveal") never reach the model. Nova declines them with a fixed reply.

## Nova presents the talk itself

Say **"Hey Nova, present the presentation"** (or "present from slide 20", "present the careers section").

Nova presents as itself, on your behalf ("I'm Nova, the presenter's AI agent…"), never pretending to be you. Everything it says comes from the slides' speaker notes, written to be spoken conversationally and run by code (`presenter.py`), not improvised by the AI model, so it can't make things up.

**It's interactive, not a video.** Students scan the QR code once (the same "Ask Nova" page) and keep it open. On 9 slides, plus all 8 game rounds, Nova asks the room something. The question pops up on every phone, answers fill a live panel beside the slide (bars or a wall of answers), and Nova reports the real result ("30 answers, and the top answer is Unsure") and reacts to it in one short sentence. That sentence is the only AI-written part, and it goes through the same safety filter. Nova moves on once answers stop coming in (at most about 15 to 20 seconds). Answers shouted in the room count too while a question is open. The questions are:
- Where are you sitting? (warm-up)
- How do you feel about your job search?
- Which have you used this week?
- Every game round: agent or not
- Which agent would you build?
- Which word was new to you?
- Which role excites you?
- Which myth did you believe?
- What part of the job search do you hate most? (typed answers)
- What will you do this week? (typed answers)

To change them, edit `data-live`, `data-q`, `data-options`, `data-ask` and `data-after` on the slide. For each slide it shows it, lets the animation land, and speaks the notes. Then:
- **Game rounds:** reads the scenario, asks "Agent, or not? You have ten seconds", starts the ring, reveals, explains.
- **Poll:** waits 7 seconds for hands.
- **Live build, team canvas, Q&A:** hands over to you and waits until you say **"continue"**. The canvas also starts its 8-minute timer.

While it presents, you can say (no wake word needed):

| Say | Nova |
|---|---|
| "Pause" / "wait" / "stop" | Pauses (or just start talking: it stops and listens) |
| "Continue" | Restarts the current slide and carries on |
| "Next" / "go back" / "go to slide 20" | Jumps there and keeps presenting |
| Any question | Pauses, answers, then says "say continue when you're ready" |
| "Stop presenting" | Ends presenter mode |

The stage shows "● PRESENTING 12/39" or "⏸ PAUSED". To change what Nova says on a slide, edit that slide's `<aside class="notes">`. Stage directions are slide attributes: `data-pause="7"`, `data-hold="…"`, `data-timer="8"`.

## Controlling the slides

The deck (`slides/index.html`) is cinematic: a living background tinted per chapter, slides that dissolve into each other, titles that rise word by word, counters, diagrams that draw themselves, flip cards, the game's countdown ring. Nova has full control:

| Say | Happens |
|---|---|
| "Show the presentation" / "next" / "go back" / "go to the careers slide" / "slide 13" | Moves through the deck |
| "Reveal the answer" | Shows the Agent-or-Not answer now (otherwise after the 10-second ring) |
| "Replay this slide" | Runs the slide's animation again |
| "Pause the animation" / "resume" | Freezes or restarts all motion |
| "Black out the screen" / "bring the screen back" | Fades to black, for when you want all eyes on you |
| "Show the overview" / "close the overview" | Grid of all 39 slides by chapter |
| "Play the presentation" / "stop autoplay" | Advances every 12 seconds, like a video. Nova follows along. |
| "Start an 8 minute timer on the slide" | Countdown ring on the slide (for the canvas activity) |

Keys on the stage page: → ← or clicker, R reveal, B black out, O overview. Opened on its own, the deck also takes P pause, A autoplay, T timer, N notes.

## Keyboard and clicker (on the stage page)

| Key | Action |
|---|---|
| Space | Wake Nova (push to talk). Use it when the room is noisy. |
| Esc | Stop talking |
| T | Type a command (when you can't speak) |
| S | Show or hide slides |
| → / PgDn, ← / PgUp | Next / previous slide. Presentation clickers send these keys. |
| A | Take the next audience question |
| H | Home screen |
| Q | QR code: big, small, hidden, back to normal (or say "Hey Nova, hide the QR" / "show the QR") |
| L | Agent log (shows the tools being called, which is great for teaching) |
| ? | Help |

## Set up before the day

1. **Contacts:** fill `[contacts.pa]` in `config.toml`. Add more with `[contacts.coordinator]` and so on.
2. **Gadgets:** in the Shortcuts app, make one shortcut per action (for example "Stage Lights On" using a Home action, or "Do Not Disturb On"). Then list the exact names under `[gadgets] shortcuts`. Nova can only run what is listed.
3. **Facts:** edit `knowledge.md`. Nova uses it for questions about you and the session.
4. **Slides:** Nova drives `slides/index.html` (a starter deck for now). To use your own HTML deck, give each slide `<section class="slide" data-title="...">` plus `<aside class="notes">` with what Nova should say when asked to read it.
5. **Audience access:** automatic. See "How phones connect" below.

## How phones connect (and why they can't disturb anything)

Nova runs two servers:
- **The stage server** (port 8100) listens on this laptop only: stage, slides, controls, desk. Nothing on the network can reach it.
- **The audience door** (port 8101), the only thing phones can reach. It serves only: the phone page, the open question, answering it, sending a Q&A question, Nova's answers (list and PDF), and a redirect. Everything else returns "not found". Bodies are capped at 2 KB and must be JSON. Each phone gets one answer per 0.7 s and one question per 30 s. Rude words are refused. Answers only count for the question Nova has open, and questions wait in a queue until you say "take a question". Nothing a phone sends can make Nova speak, move a slide or run a tool.

**Getting phones in:** when Nova starts, it opens a free Cloudflare quick tunnel (cloudflared, open source) to the audience door. Within about 10 seconds the QR codes on the stage and on the Q&A slide switch to the `https://….trycloudflare.com` address, so phones on any network can join: mobile data or college Wi-Fi. A new address is issued each time Nova starts. If the tunnel drops, it restarts and the QR follows.

**If the network blocks the tunnel:** Cloudflare tunnels need outbound port 7844, which some office and campus firewalls block (the office network does). After 30 seconds Nova switches by itself to a backup tunnel over port 443 (Pinggy, over SSH, free, no account), which almost every network allows; the QR changes to a `https://….pinggy…` address. Free Pinggy tunnels last 60 minutes, then reconnect with a new address; the QR follows, and phones already on the page rescan once. If both fail, the QR keeps the same-Wi-Fi address, which only works where the Wi-Fi lets devices reach each other (the office Wi-Fi does not). Last resort: connect the laptop to a phone hotspot and restart Nova.

**Firewall:** on macOS the laptop's firewall must allow incoming connections for Nova's Python (System Settings → Network → Firewall → Options), otherwise phones on the same Wi-Fi just spin.

## Showing and hiding the QR

| Say | The QR |
|---|---|
| "Hey Nova, show the QR" / "reveal the QR" | big, so the room can scan it (also on top of the slides) |
| "Hey Nova, make the QR small" | small in the corner, also on top of the slides |
| "Hey Nova, hide the QR" | gone until you show it again |
| "Hey Nova, QR back to normal" | small on the home screen, out of the way while slides are up (default) |

Or press **Q** on the stage page to step through big, small, hidden and normal. The QR on the Q&A slide is part of the deck and is not affected.

## Nova's answers as a PDF for attendees

Below the question form, the phone page lists every answer Nova has given in public and has a **Download answers (PDF)** button. It updates as the session goes on, so students can download at the end.
- **Included:** answers to audience questions, and answers to your own spoken questions, with sources when Nova searched.
- **Never included:** anything while personal mode is on, anything that used mail, calendar, reminders or contacts, short command replies ("Done."), and attendee names.
- To leave out your own questions, set `notes_owner_answers = false` in `config.toml`. The PDF title is `notes_title`.
- The notes live in memory only and disappear when Nova stops.

**Check before the day, on the college network:** run `.venv/bin/python doctor.py`. "Internet tunnel port 7844" must show ✓. If it shows !, plan on the hotspot. Then scan the QR with your own phone on mobile data and answer a test question.

## Making it reliable on stage

- **Microphone:** use a wireless lavalier or handheld mic plugged into the Mac, not the laptop's built-in mic. Set `mic_device` in `config.toml`. Nova mutes its own ears while it talks, so it never answers itself.
- **Hall speakers:** connect the Mac's audio out to the hall system. If Nova keeps getting triggered by the hall echo, use Space (push to talk).
- **Internet:** only web search needs it. Everything else works offline.
- **Fallbacks:** if speech fails, press **T** and type. If the brain is slow, the stage commands still run instantly through the router.
- **Rehearse once in the hall.** Say "Hey Nova" from the stage position and check the "You said" line at the bottom of the screen.

## Safety by design

- Audience questions can only search the web, read session facts and show a card. They cannot open apps, control gadgets, read contacts or change slides.
- Apps and gadgets work from an allowlist only. Nova has no shell access.
- The stage controls need the secret key in the stage link.
- Students give a first name at most. Questions live in memory only and vanish when Nova stops.
- Nova never claims an action it didn't take. If the model says "done" without calling a tool, the claim is blocked and the brain is told to act.

## Why not a celebrity voice

Nova speaks with an open-source stock voice. A cloned celebrity voice would be a deepfake of a real person without consent. Your own voice, cloned with `voice_agent/clone_voice.py`, is fine and makes a stronger moment.
