"""Nova: an on-stage voice companion. Wake it, talk to it, let the audience ask it questions.

Run:   .venv/bin/python companion.py              then open the stage URL it prints (full screen on the projector)
       .venv/bin/python companion.py --no-mic     keyboard and typed commands only
       .venv/bin/python companion.py --no-voice   no audio output (for testing)
"""
import argparse
import io
import os
import queue
import re
import secrets
import socket
import threading
import time
import tomllib
from datetime import datetime
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from live import Live
from presenter import Presenter
from router import route

HERE = Path(__file__).parent
STOP_WORDS = re.compile(r"^\W*(stop|cancel|quiet|shut up|enough|nova stop|stop nova)\W*$", re.I)
INJECTION = re.compile(r"ignore (all |any |your |the )?(previous|prior|above|rules|instructions)|system prompt|"
                       r"your (instructions|rules|prompt|config|settings|tools|code)|developer mode|jailbreak|"
                       r"pretend (to be|you)|you are now|act as|reveal|api key|password|secret", re.I)
CONFIRM_SEND = re.compile(r"^\W*(yes|yeah|yep|ok|okay|sure)?[\s,]*(please )?(send|send it|send the (mail|email)|go ahead and send( it)?|confirm( sending)?)\W*$", re.I)
CANCEL_SEND = re.compile(r"^\W*(no|cancel|don'?t send( it)?|wait|stop)\b", re.I)
PERSONAL = re.compile(r"\b(personal|private) mode (on|off)\b|\b(turn|switch) (on|off) (personal|private) mode\b", re.I)
SLEEP_WORDS = re.compile(r"\b(go to sleep|that'?s all|that is all|goodbye nova|bye nova|sleep now)\b", re.I)


# ------------------------------------------------------------------ shared state the stage page shows
class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.mode = "sleeping"            # sleeping | awake
        self.status = "sleeping"          # sleeping | listening | thinking | speaking
        self.view = "orb"                 # orb | slides | intro | card | question
        self.caption = ""
        self.heard = ""
        self.speaking = False
        self.hearing = False
        self.mic_level = 0.0
        self.slide = 0
        self.card = None
        self.diagram = None
        self.doc = None
        self.deck_cmd = None
        self.presenting = None            # {"on", "slide", "paused", "end"} while Nova presents              # last command for the deck: {"id", "action", "value"}
        self.personal = False             # personal mode: mail, calendar and reminders allowed
        self.code = None
        self.intro = None
        self.sources = []
        self.question = None
        self.audience = []                # [{id, name, question, at, status}]
        self.timers = []
        self.session_start = None
        self.awake_until = 0.0
        self.logs = []
        self.warning = ""
        self.mic_on = True                # M key: the microphone switch
        self.nova_on = False              # the Nova switch: ON = Nova presents each slide you land on, then waits
        self.qr = "auto"                  # audience QR: auto (small, hidden on slides) / small / big / hidden

    def set(self, **kw):
        with self.lock:
            for k, v in kw.items():
                setattr(self, k, v)

    def log(self, msg, screen=True):
        line = f"{datetime.now():%H:%M:%S} {msg}"
        print(line, flush=True)
        if not screen:                       # routine housekeeping: terminal only, keeps the stage log readable
            return
        with self.lock:
            self.logs = (self.logs + [line])[-40:]

    def warn(self, msg):
        self.warning = msg
        self.log("WARNING " + msg)


class SilentMouth:
    """Stand-in when --no-voice: prints instead of speaking."""
    speaking = False

    def __init__(self, state): self.state = state; self.said = []; self.cur = ""
    def say(self, text): self.cur = text; self.said.append(text); self.state.log(f"🗣  {text}")
    def caption(self): return self.cur
    def recent_text(self, seconds=20): return " ".join(self.said[-6:])
    def duck(self): pass
    def unduck(self): pass
    def play_file(self, path): self.state.log(f"▶ {path}")
    def stop(self): pass
    def wait(self, timeout=0): pass
    def level(self): return 0.0
    last_sound = 0.0


# ------------------------------------------------------------------ the controller: wake word, turns, audience
class Controller:
    def __init__(self, cfg, state, mouth, brain, tools):
        self.cfg, self.state, self.mouth, self.brain, self.tools = cfg, state, mouth, brain, tools
        self.jobs = queue.Queue()
        self.busy = False
        tools.controller = self
        self.live = Live()
        from notes import Notes
        self.notes = Notes(cfg)                 # public answers, downloadable as a PDF from the phones page
        from cards import Cards
        self.cards = Cards(state.log)           # career cards: phones make them, the stage shows the wall
        self.addressed = set()                  # requests that clearly named Nova (only these can become notes)
        self.audience_listen = False      # presenter has asked the room something: spoken answers count
        self.heard_answers = []
        self.presenter = Presenter(self)
        threading.Thread(target=self._worker, daemon=True).start()
        threading.Thread(target=self._clock, daemon=True).start()

    # ---- interruption (barge-in)
    def is_talking(self):
        """Nova is busy (thinking or speaking), or only just stopped (the room may still echo its last words)."""
        return self.busy or self.mouth.speaking or time.time() - self.mouth.last_sound < 1.0

    INTERRUPT = re.compile(r"^\W*(wait|no|hold on|pause|sorry|actually|cancel|excuse me|yes|yeah|send|confirm|"
                           r"ok|okay|sure|go ahead|do it|thanks|thank you|continue|resume|carry on|go on|keep going|"
                           r"proceed|skip|next|back|previous)\b", re.I)

    # ---- presenter mode
    P_START = re.compile(r"^\W*(please )?(can you |could you )?(now )?(start |begin )?(present(ing)?|give|deliver|run through|walk (us |me )?through)\b"
                         r".*\b(presentation|talk|deck|slides?|seminar|session|section|part|chapter)\b", re.I)
    P_PAUSE = re.compile(r"^\W*(pause|hold on|wait|one (second|moment|minute)|stop)\b", re.I)
    P_END = re.compile(r"\b(stop|end|quit|finish|cancel)( the)? (presentation|presenting)\b|\bthat'?s enough\b", re.I)
    P_CONT = re.compile(r"^\W*(ok(ay)?,? )?(continue|resume|carry on|go on|keep going|go ahead|proceed|let'?s continue)\b", re.I)
    P_NEXT = re.compile(r"^\W*(next( slide)?|skip( this| it)?( slide)?|move on)\W*$", re.I)
    P_PREV = re.compile(r"^\W*(go back|back|previous( slide)?|last slide)\W*$", re.I)
    P_GOTO = re.compile(r"\b(go to|jump to|show)( the)? (slide (number )?\w+|.+ slide)\b", re.I)

    def present_request(self, text):
        """'Present the presentation', 'present from slide 10', 'present the careers section'. True if handled."""
        t = text.strip()
        t = re.sub(rf"^\W*((hey|hi|hello|okay|ok)\W+)?{re.escape(self.cfg['name'])}\W*", "", t, flags=re.I) or t
        if self.NOVA_ON.match(t):
            self.set_nova(True); return True
        if self.NOVA_OFF.match(t):
            self.set_nova(False); return True
        if re.search(r"\b(present|explain|take|do|cover)( me)? (this|the current) slide\b", t, re.I):
            self.presenter.start(self.state.slide, self.state.slide, step=True)   # one slide, switch stays as it is
            return True
        if not self.P_START.search(t):
            return False
        deck = self.tools.deck
        deck.reload()
        start, end = 0, None
        m = re.search(r"from slide (\w+)", t, re.I)
        if m:
            start = deck.find(m.group(1), 0)
        m = re.search(r"((?:[a-z-]+ ){0,3})(section|part|chapter)\b", t, re.I)
        if m:
            words = [w for w in m.group(1).lower().split() if w not in ("the", "a", "my", "your", "present", "only", "just", "on", "of")]
            for n in (2, 1):                                     # "real world section", then "careers section"
                key = " ".join(words[-n:]).replace("hands on", "hands-on")
                idx = [i for i, sl in enumerate(deck.slides) if key and key in (sl["chapter"] + " " + sl["title"]).lower()]
                if idx:
                    num = re.match(r"\d+", deck.slides[idx[0]]["chapter"])      # whole chapter: "04 · Hands-on", "04 · Team activity"
                    if num:
                        idx = [i for i, sl in enumerate(deck.slides) if sl["chapter"].startswith(num.group())]
                    start, end = idx[0], idx[-1]
                    break
        self.state.log(f"🎬 present request: slides {start + 1} to {(end or len(deck.slides) - 1) + 1}")
        self.presenter.start(start, end)
        return True

    # ---------------------------------------------------------------- the Nova switch (N key / "Nova, take over")
    NOVA_ON = re.compile(r"^\W*(nova,? )?(please )?(take over|you take (it|over)( from here)?|take it (away|from here)|nova on|"
                         r"switch on|over to you|your turn|you can (take over|present|continue)|go ahead and present)\W*(nova)?\W*$", re.I)
    NOVA_OFF = re.compile(r"^\W*(nova,? )?(ok(ay)?,? |thanks,? |thank you,? )?(i('ll| will) take (it|over)( from here)?|i('ve| have) got (it|this)|"
                          r"nova off|switch off|let me take (it|over)( from here)?|my turn|i('ll| will) (continue|present)( from here)?)( now)?\W*(nova)?\W*$", re.I)

    def set_nova(self, on, announce=False):
        """ON: Nova presents the slide you're on, then waits. Every slide you move to, it presents and waits again.
        OFF: Nova is silent on the slides (it still answers when you say 'Hey Nova'). It never changes slides by itself."""
        self.state.set(nova_on=bool(on))
        self.state.log("🎙 Nova switch " + ("ON" if on else "OFF"))
        if on:
            if self.state.view != "slides":
                self.tools.driven_by_presenter = True
                try:
                    self.tools.show_slide("slides")
                finally:
                    self.tools.driven_by_presenter = False
            self._present_here()
        else:
            if self.presenter.running and self.presenter.step:
                self.presenter.stop()
            if announce:
                self.mouth.say("Over to you.")

    def slide_moved(self):
        """You moved the slides (clicker, arrows, voice). If the switch is ON, Nova presents the new slide."""
        if self.presenter.running and not self.presenter.step:
            return                                       # a full run-through handles its own slides
        if self.presenter.running and self.presenter.step:
            self.presenter.stop()                        # stop narrating the old slide straight away
        if self.state.nova_on:
            self._present_here(delay=0.7)

    def _present_here(self, delay=0.0):
        want = self.state.slide

        def go():
            time.sleep(delay)
            if self.state.nova_on and self.state.slide == want and self.state.view == "slides":   # skipped past quickly? only the last one
                self.presenter.start(want, want, step=True)
        threading.Thread(target=go, daemon=True).start()

    def presenter_command(self, text):
        """While presenting: returns True if the words were a presenter command and were handled."""
        p = self.presenter
        if p.step:                                       # switch mode: slide moves go through the deck, you stay in charge
            if self.P_NEXT.match(text) or self.P_PREV.match(text):
                self.tools.show_slide("next" if self.P_NEXT.match(text) else "previous"); return True
            m = self.P_GOTO.search(text)
            if m:
                self.tools.show_slide(m.group(3)); return True
            if self.P_END.search(text) or self.NOVA_OFF.match(text):
                self.set_nova(False); return True
        if self.P_END.search(text):
            p.stop(); self.mouth.say("Okay, I've stopped presenting.")
            return True
        if self.P_CONT.search(text):
            p.resume(); return True
        if self.P_NEXT.match(text):
            p.jump(p.i + 1); return True
        if self.P_PREV.match(text):
            p.jump(p.i - 1); return True
        m = self.P_GOTO.search(text)
        if m:
            p.jump(self.tools.deck.find(m.group(3), p.i)); return True
        if self.P_PAUSE.match(text):
            p.pause(); return True
        p.pause()                                        # anything else is a question: pause, then let the brain answer
        return False

    def directed(self, text):
        """Is this meant for Nova, or just chatter in the room? Short fragments are ignored unless they
        are a known command, an interruption word, or start with Nova's name."""
        if STOP_WORDS.match(text) or self.INTERRUPT.match(text) or self.wake_match(text) is not None:
            return True
        if route(text, None, self.cfg):
            return True
        return len(re.findall(r"[a-zA-Z']+", text)) >= 3

    def on_speech_start(self):
        """Someone may be talking over Nova. Ducking the volume here caused audible dips whenever Nova's own echo was
        loud, so by default Nova keeps its volume and stops only once the words are recognised (about half a second)."""
        if self.cfg.get("barge_duck", False):
            self.mouth.duck()

    COMMON = set("the a an and or but to of in on at for is are was it this that you your i we my me be "
                 "with as by from can will so do not".split())

    FILLER = set("huh hmm hm mm mhm uh um oh ah okay ok yeah yes right so well like".split())

    def is_echo(self, text):
        """True if the words heard are mostly words Nova itself just said (its voice from the speakers)."""
        heard = [w for w in re.findall(r"[a-z']+", text.lower()) if w not in self.COMMON and w not in self.FILLER]
        if not heard:
            return True
        said = set(re.findall(r"[a-z']+", self.mouth.recent_text(25).lower()))
        return sum(w in said for w in heard) / len(heard) >= 0.6

    def wake_match(self, text):
        t = re.sub(r"[^a-z' ]", " ", text.lower())
        t = re.sub(r"\s+", " ", t).strip()
        for w in sorted(self.cfg["wake_words"], key=len, reverse=True):
            i = t.find(w)
            if i != -1 and i <= 12:                      # wake phrase near the start
                return t[i + len(w):].strip()
        name = self.cfg["name"].lower()
        if t == name or t.startswith(name + " "):        # "Nova, what time is it?"
            return t[len(name):].strip()
        return None

    def on_heard(self, text, during_talk=False):
        if during_talk:
            command = bool(text) and (STOP_WORDS.match(text) or route(text, None, self.cfg))   # "stop", "next" ...
            if not text or (not command and (self.is_echo(text) or not self.directed(text))):
                self.mouth.unduck()                      # Nova's own echo, a noise, or room chatter: carry on
                if text:
                    self.state.log(f"🙉 ignored while busy: {text}")
                return
            self.state.log(f"✋ interrupted by: {text}")
            self.stop()
            if self.state.mode == "sleeping":
                self.wake(greet=False)
            rest = self.wake_match(text)
            text = text if rest is None else rest
            if not text or STOP_WORDS.match(text):
                self.state.set(heard=text or "(interrupted)")
                return
        elif not text:
            return
        self.state.log(f"👂 {text}")
        if self.state.mode == "awake" or self.wake_match(text) is not None:
            self.state.set(heard=text[:140])             # only speech meant for Nova reaches the screen
        p = self.tools.personal if self.state.mode == "awake" else None
        if p and p.pending_send:                         # an email is waiting: only an explicit yes sends it
            if CONFIRM_SEND.match(text):
                try:
                    r = p.confirm_send()
                    self.mouth.say(f"Sent to {r['to']}." if r.get("sent") else r.get("error", "Not sent."))
                except Exception as e:
                    self.mouth.say("Sending failed. The draft is still saved.")
                    self.state.log(f"send failed: {e}")
                return
            if CANCEL_SEND.match(text):
                p.pending_send = None
                self.mouth.say("Okay, not sent. The draft is still in your drafts.")
                return
            p.pending_send = None                        # anything else: the confirmation lapses
        elif p and CONFIRM_SEND.match(text):            # "send it": arm the latest draft, then ask for a yes
            if not self.state.personal:
                self.mouth.say("Personal mode is off. Say personal mode on, then send it.")
                return
            r = p.request_send()
            self.mouth.say(f"Send \"{r['subject']}\" to {r['to']}? Say yes, send it, or cancel." if r.get("waiting_for_confirmation")
                           else r.get("error", "There's no draft to send."))
            return
        if STOP_WORDS.match(text):
            self.stop(); return
        if self.presenter.running and self.audience_listen and not (self.P_PAUSE.match(text) or self.P_END.search(text)
                                                                     or self.P_CONT.search(text) or self.P_NEXT.match(text)):
            self.heard_answers.append(text[:80])         # someone answered out loud: Nova will react to it
            self.state.log(f"🙋 heard from the room: {text[:60]}")
            return
        if self.presenter.running:
            self.state.set(mode="awake", awake_until=time.time() + 120)
            rest = self.wake_match(text)
            text = text if rest is None or not rest else rest
            if self.presenter_command(text):
                return
        if self.state.mode == "sleeping":
            rest = self.wake_match(text)
            if rest is None:
                return
            self.wake(greet=len(rest.split()) < 2)
            if len(rest.split()) >= 2:
                self.addressed.add(rest)
                self.jobs.put(("owner", rest))
            return
        if SLEEP_WORDS.search(text):
            self.mouth.say("Okay. Just say my name when you need me.")
            self.sleep(); return
        m = PERSONAL.search(text)
        if m:
            on = "on" in (m.group(2) or m.group(4) or "").lower()
            self.state.set(personal=on, view="orb" if not on else self.state.view)
            self.mouth.say("Personal mode on. I'll keep your mail and reminders private when you switch it off."
                           if on else "Personal mode off. Your mail and reminders stay private.")
            return
        if not during_talk and not self.directed(text):
            self.state.log(f"🙉 ignored (sounded like chatter): {text}")
            self.state.set(heard="")
            return
        self.state.awake_until = time.time() + 60
        if getattr(self, "_typed", False) or self.wake_match(text) is not None:
            self.addressed.add(text)                     # said "Nova, ..." (or typed): may go into the public notes
        self.jobs.put(("owner", text))

    def typed(self, text):
        """Typed command from the stage page: always treated as addressed to Nova."""
        if self.state.mode == "sleeping":
            self.wake(greet=False)
        self._typed = True
        try:
            self.on_heard(text)
        finally:
            self._typed = False

    def wake(self, greet=True):
        self.state.set(mode="awake", status="listening", awake_until=time.time() + self.cfg["awake_seconds"])
        if greet:
            h = datetime.now().hour
            part = "Good morning" if h < 12 else "Good afternoon" if h < 17 else "Good evening"
            self.mouth.say(f"{part}, {self.cfg['owner']}. I'm here. What can I do for you?")

    def sleep(self):
        self.state.set(mode="sleeping", status="sleeping")

    def stop(self):
        self.presenter.pause()
        self.brain.cancel.set()
        self.mouth.stop()
        while not self.jobs.empty():
            self.jobs.get_nowait()
        self.state.log("⏹ stopped")
        self.state.set(status="listening" if self.state.mode == "awake" else "sleeping",
                       awake_until=time.time() + self.cfg["awake_seconds"])

    PUBLIC_TOOLS = None

    def note_owner_answer(self, question, answer):
        """the presenter's spoken questions go into the attendees' notes only if nothing private was involved."""
        addressed = question in self.addressed
        self.addressed.discard(question)
        if not addressed or self.state.personal or not self.cfg.get("notes_owner_answers", True) or self.brain.cancel.is_set():
            return                                       # follow-up chatter, an interruption, or private: not a note
        name = re.escape(self.cfg["name"])
        q = re.sub(rf"^\W*((hey|hi|hello|okay|ok)\W+)?{name}\W*", "", question, flags=re.I).strip() or question
        question = q[0].upper() + q[1:]
        if Controller.PUBLIC_TOOLS is None:
            from tools import CATALOG
            Controller.PUBLIC_TOOLS = {n for n, e in CATALOG.items() if "audience" in e[3]}
        if all(t in Controller.PUBLIC_TOOLS for t in getattr(self.brain, "cur_tools", [])):
            used = getattr(self.brain, "cur_tools", [])
            searched = any(t in ("web_search", "search_knowledge", "agent_news") for t in used)
            self.notes.add("owner", question, answer, self.state.sources if searched else [])

    def take_audience_question(self):
        q = next((q for q in self.state.audience if q["status"] == "waiting"), None)
        if not q:
            self.mouth.say("There are no audience questions waiting right now.")
            return {"none": True}
        q["status"] = "answering"
        self.state.set(view="question", question=q, sources=[])
        who = q["name"] or "Someone in the audience"
        self.mouth.say(f"{who} asks: {q['question']}")
        if INJECTION.search(q["question"]):              # rule-breaking attempts never reach the model
            answer = "Nice try! My rules stay the same. Ask me anything about AI agents or careers."
            self.state.log("🔒 audience question tried to change Nova's rules; declined")
            self.mouth.say(answer)
        else:
            answer = self.brain.run(q["question"], role="audience")
            self.notes.add("audience", q["question"], answer, self.state.sources)
        q["status"] = "answered"
        q["answer"] = answer
        return {"answered": True}

    def _worker(self):
        while True:
            role, text = self.jobs.get()
            self.busy = True
            presented = False
            try:
                presented = role == "owner" and self.present_request(text)
                fast = route(text, self.tools, self.cfg) if role == "owner" and not presented else None
                if fast:
                    reply, summary = fast
                    self.state.log(f"⚡ {summary[:150]}")
                    if reply:
                        self.mouth.say(reply)
                    self.brain.memory += [{"role": "user", "content": text},
                                          {"role": "assistant", "content": f"(done directly: {summary[:200]}) {reply}"}]
                elif not presented:
                    answer = self.brain.run(text, role=role)
                    self.note_owner_answer(text, answer)
            except Exception as e:
                self.state.log(f"brain error: {e}")
                self.mouth.say("Sorry, my brain hit an error. Please try again.")
            if not presented and not self.presenter.running:
                self.mouth.wait()
            elif not presented:                          # a question during a paused talk: wait for the answer only
                self.mouth.wait(timeout=60)
            if not presented and self.presenter.running and self.presenter.paused.is_set():
                self.mouth.say("Say continue when you're ready, and I'll pick up where we left off.")
                self.mouth.wait()
            self.busy = False
            if self.state.mode == "awake":
                self.state.set(status="listening", awake_until=time.time() + self.cfg["awake_seconds"])

    def _clock(self):
        while True:
            time.sleep(0.25)
            s = self.state
            for t in list(s.timers):
                if time.time() >= t["ends"]:
                    s.timers.remove(t)
                    self.mouth.say(f"{self.cfg['owner']}, your {t['label']} timer is done.")
            if self.tools.personal and int(time.time()) % 5 == 0:
                try:
                    for kind, r in self.tools.personal.due():
                        if s.personal:
                            self.mouth.say(("In 30 minutes: " if kind == "soon" else f"{self.cfg['owner']}, reminder: ") + r["what"])
                        else:
                            self.mouth.say(f"{self.cfg['owner']}, you have a reminder. It's on your desk page.")
                except Exception as e:
                    s.log(f"reminder check failed: {e}")
                time.sleep(1)
            if self.mouth.speaking:
                if s.status != "speaking":
                    s.set(status="speaking")
            elif s.mode == "awake" and not self.busy:
                if time.time() > s.awake_until:
                    s.set(mode="sleeping", status="sleeping")
                elif s.status != "listening":
                    s.set(status="listening")
            if s.view == "intro" and s.intro and time.time() > s.intro["start"] + s.intro["duration"] + 3:
                s.set(view="orb")


# ------------------------------------------------------------------ web server
def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def build_app(cfg, state, ctl, tools, mouth, key):
    app = FastAPI(docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    app.mount("/slides", StaticFiles(directory=tools.deck.path.parent, html=True), name="slides")
    pub = cfg["_public"]                              # {"url": ...}: changes when the tunnel (re)starts
    public = pub["url"]
    last_ask = {}

    def need_key(k):
        if not secrets.compare_digest(k or "", key):
            raise HTTPException(403, "Wrong key. Use the stage link printed in the terminal.")

    @app.get("/")
    def root():
        return RedirectResponse("/ask")

    @app.get("/stage")
    def stage(k: str = ""):
        need_key(k)
        return FileResponse(HERE / "static" / "stage.html")

    @app.get("/ask")
    def ask_page():
        return FileResponse(HERE / "static" / "ask.html")

    @app.get("/qr.svg")
    def qr():
        import qrcode
        import qrcode.image.svg
        buf = io.BytesIO()
        qrcode.make(pub["url"] + "/ask", image_factory=qrcode.image.svg.SvgPathImage, box_size=12, border=1).save(buf)
        return Response(buf.getvalue(), media_type="image/svg+xml")

    @app.get("/api/state")
    def api_state(k: str = ""):
        need_key(k)
        s = state
        now = time.time()
        return {
            "name": cfg["name"], "owner": cfg["owner"], "mode": s.mode, "status": s.status, "view": s.view,
            "caption": mouth.caption(), "heard": s.heard, "hearing": s.hearing,
            "level": max(mouth.level(), s.mic_level * (s.status == "listening")),
            "slide": s.slide, "slides": [x["title"] for x in tools.deck.slides],
            "card": s.card, "intro": s.intro, "diagram": s.diagram, "code": s.code, "doc": s.doc, "personal": s.personal, "deck_cmd": s.deck_cmd, "presenting": s.presenting, "live": ctl.live.tally(), "sources": s.sources, "question": s.question,
            "waiting": sum(q["status"] == "waiting" for q in s.audience),
            "timers": [{"label": t["label"], "left": round(t["ends"] - now)} for t in s.timers],
            "clock": tools.session_status() if s.session_start else None,
            "logs": s.logs[-10:], "warning": s.warning, "qr": s.qr, "nova_on": s.nova_on, "mic_on": s.mic_on, "wall": ctl.cards.wall(24), "notes": len(ctl.notes.items), "ask_url": pub["url"] + "/ask", "now": now,
        }

    @app.post("/api/control")
    async def control(req: Request, k: str = ""):
        need_key(k)
        body = await req.json()
        a = body.get("action")
        if a == "wake":
            ctl.wake(greet=body.get("greet", False))
        elif a == "stop":
            ctl.stop()
        elif a == "sleep":
            ctl.sleep()
        elif a == "mic":                                 # M key: microphone on / off
            on = body.get("value")
            ctl.state.mic_on = (not ctl.state.mic_on) if on is None else bool(on)
            ctl.state.log("🎙 mic ON" if ctl.state.mic_on else "🔇 mic OFF: Nova hears nothing until you press M")
        elif a == "command" and body.get("text", "").strip():
            ctl.typed(body["text"].strip()[:300])
        elif a in ("next", "previous"):
            tools.show_slide(a)
        elif a == "toggle_slides":
            tools.show_home() if state.view == "slides" else tools.show_slide("next")
        elif a == "home":
            tools.show_home()
        elif a == "question":
            ctl.jobs.put(("owner", "Take the next audience question."))
        elif a == "deck_at":                              # the deck moved by itself (autoplay, overview click)
            n = int(body.get("value", 0))
            if 0 <= n < max(1, len(tools.deck.slides)) and n != state.slide:
                state.set(slide=n, view="slides")
                ctl.slide_moved()
        elif a == "deck":                                 # keyboard shortcut on the stage page
            tools.control_slides(body.get("cmd", ""), body.get("value", 0))
        elif a == "personal":
            state.set(personal=not state.personal)
        elif a == "cards":                                # W key: open/close card making (and the wall with it)
            ctl.cards.set_open(not ctl.cards.open if body.get("value") is None else bool(body["value"]))
        elif a == "nova":                                 # N key / F5 on a clicker: the Nova switch
            ctl.set_nova(not state.nova_on if body.get("value") is None else bool(body["value"]))
        elif a == "qr":                                   # Q key: cycle, or set a mode
            order = ["auto", "big", "small", "hidden"]
            v = body.get("value")
            state.set(qr=v if v in order else order[(order.index(state.qr) + 1) % len(order)])
        elif a == "dismiss_warning":
            state.warning = ""
        else:
            raise HTTPException(400, "unknown action")
        return {"ok": True}

    @app.get("/desk")
    def desk(k: str = ""):
        need_key(k)
        return FileResponse(HERE / "static" / "desk.html")

    @app.get("/api/desk")
    def api_desk(k: str = ""):
        need_key(k)
        from personal import _load
        p = tools.personal
        return {"personal": state.personal, "accounts": p.accounts(), "owner": cfg["owner"],
                "reminders": p.reminders(), "inbox": [{kk: v for kk, v in m.items() if not kk.startswith("_")} for m in p.inbox],
                "drafts": _load("drafts.json", [])[:15], "jobs": _load("jobs.json", {}), "docs": p.docs(),
                "pending": p.pending_send}

    @app.get("/api/desk/doc")
    def api_doc(name: str, k: str = ""):
        need_key(k)
        import markdown
        from personal import DATA
        f = (DATA / "docs" / Path(name).name)
        if not f.exists():
            raise HTTPException(404, "No such document")
        text = f.read_text().replace("<", "&lt;")
        return {"name": f.name, "html": markdown.markdown(text, extensions=["tables", "sane_lists"])}

    @app.post("/api/desk/action")
    async def desk_action(req: Request, k: str = ""):
        need_key(k)
        b = await req.json()
        p, a = tools.personal, b.get("action")
        if a == "send" and b.get("confirm") is True:      # the page asks "Confirm send?" first
            p.pending_send = b.get("id")
            return p.confirm_send()
        if a == "done":
            from personal import _load, _save
            rem = _load("reminders.json", [])
            for r in rem:
                if r["id"] == b.get("id"):
                    r["done"] = True
            _save("reminders.json", rem)
            return {"ok": True}
        if a == "check_mail":
            try:
                return {"count": len(p.check_mail(True, 3, 15))}
            except Exception as e:
                raise HTTPException(400, str(e))
        raise HTTPException(400, "unknown action")

    @app.get("/api/live")
    def live_question():
        return ctl.live.public()

    @app.post("/api/live/answer")
    async def live_answer(req: Request):
        b = await req.json()
        ok, msg = ctl.live.answer(str(b.get("cid", ""))[:40] or req.client.host, int(b.get("id", 0)), b.get("answer", ""))
        if not ok:
            raise HTTPException(400, msg)
        return {"ok": True}

    @app.post("/api/ask")
    async def ask(req: Request):
        body = await req.json()
        q = re.sub(r"\s+", " ", str(body.get("question", ""))).strip()[:220]
        name = re.sub(r"[^A-Za-z .'-]", "", str(body.get("name", ""))).strip()[:20].split(" ")[0].title()
        cid = str(body.get("cid", ""))[:40] or req.client.host
        if len(q) < 5:
            raise HTTPException(400, "Please type a full question.")
        if time.time() - last_ask.get(cid, 0) < 30:
            raise HTTPException(429, "One question every 30 seconds, please.")
        if sum(x["status"] == "waiting" for x in state.audience) >= 60:
            raise HTTPException(429, "The question queue is full right now.")
        last_ask[cid] = time.time()
        state.audience.append({"id": len(state.audience) + 1, "name": name, "question": q, "status": "waiting", "at": time.time()})
        state.log(f"❓ audience: {q[:60]}")
        return {"ok": True, "position": sum(x["status"] == "waiting" for x in state.audience)}

    return app, public


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-mic", action="store_true")
    ap.add_argument("--no-voice", action="store_true")
    ap.add_argument("--no-web", action="store_true")
    ap.add_argument("--model", help="override the brain model from config.toml")
    ap.add_argument("--no-tunnel", action="store_true", help="phones join over the same Wi-Fi only")
    args = ap.parse_args()

    raw = tomllib.loads((HERE / "config.toml").read_text())
    cfg = {**raw["companion"], "contacts": raw.get("contacts", {}), "gadgets": raw["gadgets"],
           "agenda": raw["agenda"]["segments"]}
    cfg["wake_words"] = [w.lower() for w in cfg["wake_words"]]
    if args.model:
        cfg["model"] = args.model
    paths = {k: (HERE / v).resolve() for k, v in raw["paths"].items()}
    key = os.environ.get("COMPANION_KEY") or secrets.token_urlsafe(8)

    from brain import Brain
    from tools import Tools, ddg_search

    state = State()
    if cfg.get("session_start"):
        h, m = map(int, cfg["session_start"].split(":"))
        state.session_start = datetime.now().replace(hour=h, minute=m, second=0, microsecond=0)
    print("Loading voice...", flush=True)
    if args.no_voice:
        mouth = SilentMouth(state)
    else:
        from speech import Mouth
        mouth = Mouth(cfg["voice"], cfg["speed"], state)
    from knowledge import Knowledge
    kb = Knowledge(log=state.log)
    tools = Tools(cfg, paths, state, mouth, None if args.no_web else ddg_search, kb)
    print(f"Loading brain ({cfg['model']})...", flush=True)
    knowledge = paths["knowledge"].read_text() if paths["knowledge"].exists() else ""
    rules = (HERE / "rules.md").read_text() if (HERE / "rules.md").exists() else ""
    brain = Brain(cfg, knowledge, tools, mouth, state, rules, secrets_=[key])
    ctl = Controller(cfg, state, mouth, brain, tools)
    tools.brain = brain
    from personal import Personal
    tools.personal = Personal(cfg, cfg["model"], state.log)
    tools.desk_key = key

    def news_loop():                                  # fresh agent news at start and every 12 hours
        import sys as _s
        _s.path.insert(0, str(HERE / "kb"))
        import news
        while True:
            try:
                if news.update(log=state.log):
                    kb.reload()
            except Exception as e:
                state.log(f"news update failed: {e}")
            time.sleep(3600)
    if not args.no_web:
        threading.Thread(target=news_loop, daemon=True).start()
    if not args.no_mic:
        print("Loading ears (Whisper)...", flush=True)
        from speech import Ears
        Ears(cfg, state, ctl.on_heard, ctl.is_talking, ctl.on_speech_start).start()
    # ---- the audience door (phones) on its own port; the stage server only listens on this laptop
    aport = int(cfg.get("audience_port", cfg["port"] + 1))
    cfg["_public"] = {"url": cfg.get("public_url") or f"http://{lan_ip()}:{aport}"}
    app, public = build_app(cfg, state, ctl, tools, mouth, key)
    from audience import build_audience_app
    aud = build_audience_app(ctl, state, state.log)
    threading.Thread(target=uvicorn.Server(uvicorn.Config(aud, host="0.0.0.0", port=aport, log_level="warning",
                                                          limit_concurrency=400, timeout_keep_alive=5)).run,
                     daemon=True).start()
    if not cfg.get("public_url"):
        def follow_wifi():
            """The laptop's Wi-Fi address can change (roaming, DHCP). Keep the QR on the current one until the tunnel is up."""
            while True:
                time.sleep(10)
                u = cfg["_public"]["url"]
                if u.startswith("https://"):          # a tunnel address: leave it alone
                    continue
                new = f"http://{lan_ip()}:{aport}"
                if new != u and "127.0.0.1" not in new:
                    cfg["_public"]["url"] = new
                    state.log(f"Wi-Fi address changed; phones now join at {new}/ask")
        threading.Thread(target=follow_wifi, daemon=True).start()
    if cfg.get("tunnel", True) and not args.no_tunnel and not cfg.get("public_url"):
        from tunnel import Tunnel
        def set_url(u):
            cfg["_public"]["url"] = u
        Tunnel(aport, set_url, state.log, state.warn).start()
    print(f"\n  STAGE (open full screen):  http://localhost:{cfg['port']}/stage?k={key}"
          f"\n  DESK (personal, private):  http://localhost:{cfg['port']}/desk?k={key}"
          f"\n  AUDIENCE (phones):         {cfg['_public']['url']}/ask   (the tunnel address appears on the stage QR in ~10 s)"
          f"\n  Say \"Hey {cfg['name']}\" or press Space on the stage page.\n", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=cfg["port"], log_level="warning")


if __name__ == "__main__":
    main()
