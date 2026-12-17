"""Presenter mode: Nova runs the talk interactively, on the presenter's behalf.

The talk itself is scripted (the deck's speaker notes, written to be spoken conversationally), so nothing is made up.
What makes it interactive:
  data-live="choice" | "text"   Nova asks the room; the question appears on every phone (the /ask page); answers
  data-q="..."                   fill the big screen live; Nova reports the real result ("18 of you said Unsure")
  data-options="A|B|C"           and reacts to a couple of real answers in one or two sentences.
  data-ask="..."                 what Nova says to invite answers
  data-listen="15"               the most seconds to wait (it moves on sooner once answers stop arriving)
Game rounds are voted on phones too: "72 percent of you got that right".
Spoken answers from the room count as well while a question is open.
Other stage directions: data-pause="7", data-hold="..." (wait for "continue"), data-timer="8".
the presenter can say pause / continue / next / go back / go to slide N / stop presenting, or ask anything.
"""
import json
import threading
import time

OPENING = ("Hello everyone! I'm Nova, the presenter's AI agent, and for this session I'll be presenting on the presenter's behalf. "
           "But this is not a lecture. I want to hear from you. So, grab your phones and scan the code on the screen. "
           "Keep that page open, because I'll be asking you things all through the session.")
CLOSING = ("That's everything from me. You were a brilliant room. Thank you for answering, voting and playing along. "
           "Over to you.")


class Presenter:
    def __init__(self, ctl):
        self.ctl = ctl
        self.thread = None
        self.running = False
        self.paused = threading.Event()
        self.stopped = threading.Event()
        self.jump_to = None
        self.i = 0
        self.end = 0
        self.step = False                 # step mode: present only the slide you're on, then stop (the Nova switch)

    # ---------------------------------------------------------------- control
    def start(self, start=0, end=None, step=False):
        if self.running:
            self.stop()
            if self.thread:
                self.thread.join(timeout=3)
        deck = self.ctl.tools.deck
        deck.reload()
        n = len(deck.slides)
        if not n:
            self.ctl.mouth.say("I can't find the slides.")
            return
        self.i = max(0, min(n - 1, start))
        self.end = n - 1 if end is None else max(self.i, min(n - 1, end))
        self.paused.clear()
        self.stopped.clear()
        self.step = step
        if step:
            self.end = self.i
        self.jump_to, self.running = None, True
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def pause(self):
        if self.running:
            self.paused.set()
            self._status()

    def resume(self):
        if self.running:
            self.paused.clear()
            self._status()

    def jump(self, index):
        if self.running:
            self.jump_to = max(0, min(len(self.ctl.tools.deck.slides) - 1, index))
            self.paused.clear()
            self.ctl.mouth.stop()

    def stop(self):
        if self.running:
            self.stopped.set()
            self.paused.clear()
            self.ctl.mouth.stop()

    # ---------------------------------------------------------------- helpers
    def _status(self):
        self.ctl.state.set(presenting={"on": self.running, "slide": self.i + 1, "paused": self.paused.is_set(),
                                       "end": self.end + 1, "step": self.step})

    def _keep_awake(self):
        self.ctl.state.set(mode="awake", awake_until=time.time() + 120)

    def _broken(self):
        return self.stopped.is_set() or self.paused.is_set() or self.jump_to is not None

    def _wait(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            if self._broken():
                return False
            self._keep_awake()
            time.sleep(0.1)
        return True

    def _say(self, text):
        if not text:
            return True
        mouth = self.ctl.mouth
        mouth.say(text)
        time.sleep(0.2)
        while mouth.speaking:
            if self._broken():
                mouth.stop()
                return False
            self._keep_awake()
            time.sleep(0.1)
        return not self._broken()

    def _show(self, i):
        self.i = i
        self.ctl.tools.driven_by_presenter = True
        try:
            self.ctl.tools.show_slide(str(i + 1))
        finally:
            self.ctl.tools.driven_by_presenter = False
        self._status()

    # ---------------------------------------------------------------- the talk
    def _run(self):
        deck = self.ctl.tools.deck
        self.ctl.state.log(f"🎬 presenting slides {self.i + 1}–{self.end + 1}")
        self._status()
        if self.i == 0 and not self.step:
            self._show(0)
            self._say(OPENING)
        while self.running and not self.stopped.is_set():
            if self.paused.is_set():
                self._end_question()
                self._keep_awake()
                time.sleep(0.15)
                continue
            if self.jump_to is not None:
                self.i, self.jump_to = self.jump_to, None
            if self.i > self.end:
                break
            s = deck.slides[self.i]
            if not self.step or self.ctl.state.slide != self.i or self.ctl.state.view != "slides":
                self._show(self.i)
            if not self._wait(1.3):
                continue
            done = self._game(s) if s.get("answer") else self._slide(s)
            self._end_question()
            if not done:
                continue                                 # interrupted: redo this slide (or jump) after resuming
            if s.get("hold") and not self.step:        # step mode: you are in charge, so a hold just ends the slide
                self.ctl.state.log(f"⏸ holding on slide {self.i + 1}: {s['title']}")
                self.paused.set()
                self._status()
                while self.paused.is_set() and not self.stopped.is_set() and self.jump_to is None:
                    self._keep_awake()
                    time.sleep(0.15)
                if self.stopped.is_set():
                    break
                if self.jump_to is not None:
                    continue
            self.i += 1
        finished = self.i > self.end and not self.stopped.is_set()
        self.running = False
        self._end_question()
        self.ctl.live.clear()
        self._status()
        if finished and self.end == len(deck.slides) - 1 and not self.step:
            self.ctl.mouth.say(CLOSING)
        self.ctl.state.log("🎬 presentation " + ("finished" if finished else "stopped"))

    def _slide(self, s):
        if not self._say(s["notes"] or s["text"]):
            return False
        if s.get("live") and not self._interact(s):
            return False
        if s.get("timer"):
            self.ctl.tools.control_slides("timer", float(s["timer"]))
        if s.get("pause") and not self._wait(float(s["pause"])):
            return False
        if s.get("hold") and not self.step and not self._say(s["hold"]):
            return False
        return self._wait(0.6)

    # ---------------------------------------------------------------- asking the room
    def _start_question(self, kind, prompt, options=None, correct=None):
        self.ctl.heard_answers = []
        self.ctl.live.open(kind, prompt, options, correct)
        self.ctl.audience_listen = True

    def _end_question(self):
        self.ctl.audience_listen = False
        self.ctl.live.close()

    def _collect(self, max_secs, min_secs=8.0, quiet=4.0):
        """Wait for answers: at least min_secs, then stop once nothing new arrives for `quiet` seconds."""
        start, last_n, last_change = time.time(), 0, time.time()
        while time.time() - start < max_secs:
            if self._broken():
                return False
            t = self.ctl.live.tally() or {}
            n = t.get("total", 0) + len(self.ctl.heard_answers)
            if n != last_n:
                last_n, last_change = n, time.time()
            if time.time() - start >= min_secs and time.time() - last_change >= quiet and n > 0:
                break
            self._keep_awake()
            time.sleep(0.2)
        return True

    def _interact(self, s):
        kind = s["live"]
        self._start_question(kind, s.get("q") or s.get("ask") or s["title"], s.get("options"))
        if not self._say(s.get("ask") or "Answer on your phone."):
            return False
        if not self._collect(float(s.get("listen") or 18)):
            return False
        self._end_question()
        if not self._say(self.ctl.live.summary_sentence()):
            return False
        reaction = self._react(s)
        if reaction and not self._say(reaction):
            return False
        if s.get("after") and not self._say(s["after"]):
            return False
        ok = self._wait(1.2)
        self.ctl.live.clear()
        return ok

    def _game(self, s):
        tools, yes = self.ctl.tools, s["answer"] == "yes"
        tools.control_slides("hold")
        self._start_question("choice", f"{s['title']}: agent or not?", ["AGENT", "NOT"], "AGENT" if yes else "NOT")
        if not self._say(f"{s['title']}. {s['scenario']} Agent, or not? Vote on your phones, or shout it out. Ten seconds!"):
            return False
        tools.control_slides("replay")
        if not self._wait(11.4):
            return False
        self._end_question()
        tools.control_slides("reveal")
        verdict = "It's an agent!" if yes else "Not an agent."
        t = self.ctl.live.tally() or {}
        result = self.ctl.live.summary_sentence() if t.get("total") else ""
        ok = self._wait(0.6) and self._say(f"{verdict} {result} {s['why']}") and self._wait(0.8)
        self.ctl.live.clear()
        return ok

    def _react(self, s):
        """One or two warm sentences about what the room actually answered. The model may only use those answers."""
        t = self.ctl.live.tally() or {}
        spoken = self.ctl.heard_answers[-5:]
        if t.get("type") == "choice":
            answers = json.dumps(t.get("counts", {}))
        else:
            answers = json.dumps((t.get("recent") or [])[-12:] + spoken, ensure_ascii=False)
        if (not t.get("total")) and not spoken:
            return ""
        prompt = (f"You are Nova, an AI agent presenting a seminar on AI agents and careers to M.Sc. Data Science "
                  f"students, on behalf of the presenter. Current slide: {s['title']}. Its point: {s['notes'][:600]}\n"
                  f"You asked the room: \"{s.get('q') or s.get('ask')}\". Their real answers: {answers}.\n"
                  "The result has ALREADY been announced, so do not repeat the counts. Say ONE short, warm, spoken "
                  "sentence (under 25 words) like a friendly host reacting to the room. If they are text answers, quote "
                  "one or two of them exactly. Never say 'this slide' or 'next slide'. Do not invent numbers, names or "
                  "facts. No lists, no emojis, no markdown.")
        out = {}

        def call():
            try:
                import ollama
                m = self.ctl.cfg["model"]
                extra = {"think": "low"} if m.startswith("gpt-oss") else ({"think": False} if m.startswith("qwen3") else {})
                r = ollama.chat(model=m, messages=[{"role": "user", "content": prompt}], keep_alive="3h",
                                options={"temperature": 0.6, "num_predict": 90, "num_ctx": 4096}, **extra)
                out["text"] = r.message.content.strip()
            except Exception as e:
                self.ctl.state.log(f"reaction failed: {e}")
        th = threading.Thread(target=call, daemon=True)
        th.start()
        th.join(timeout=9)
        text = out.get("text", "")
        import re
        if re.search(r"[\u0400-\u04FF\u0E00-\u0E7F\u4E00-\u9FFF]", text):   # drifted into another language
            return ""
        return self.ctl.brain.guard(text, "audience")[:400]
