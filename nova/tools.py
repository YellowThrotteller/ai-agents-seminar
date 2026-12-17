"""Everything Nova can DO. Each tool is a plain function; brain.py tells the model about them.

Safety model:
  - OWNER tools (you, by voice or keyboard) can control the screen, apps and gadgets.
  - AUDIENCE tools (questions typed on phones) can only search, read the session facts and show a card.
  - Apps and gadget shortcuts must be on the allowlist in config.toml. There is no shell access.
"""
import html
import json
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path

import system

HERE = Path(__file__).parent


ACRONYMS = {"mcp": "Model Context Protocol", "a2a": "Agent2Agent protocol", "rag": "retrieval-augmented generation",
            "react": "ReAct reasoning and acting", "llm": "large language model", "adk": "Agent Development Kit",
            "sdk": "software development kit", "cot": "chain of thought"}


def expand_acronyms(q: str) -> str:
    extra = [v for k, v in ACRONYMS.items() if re.search(rf"\b{k}\b", q, re.I) and v.lower() not in q.lower()]
    return q + (" (" + "; ".join(extra) + ")" if extra else "")


def quote_mermaid_labels(code: str) -> str:
    """Mermaid breaks on labels like A[Brain (LLM)]: put every [ ] and { } label in quotes."""
    code = re.sub(r'(\b[\w-]+)\[(?!")([^\]\n]*)\]', lambda m: f'{m.group(1)}["{m.group(2).replace(chr(34), "")}"]', code)
    return re.sub(r'(\b[\w-]+)\{(?!")([^}\n]*)\}', lambda m: f'{m.group(1)}{{"{m.group(2).replace(chr(34), "")}"}}', code)


# ------------------------------------------------------------------ slides
class Deck:
    def __init__(self, path: Path):
        self.path = path
        self.slides = []
        self.reload()

    def reload(self):
        if not self.path.exists():
            self.slides = []
            return
        src = re.sub(r"<!--.*?-->", "", self.path.read_text(), flags=re.S)
        self.slides = []
        for m in re.finditer(r"<section\b([^>]*)>(.*?)</section>", src, re.S | re.I):
            attrs, body = m.groups()
            attr = lambda k: (lambda m: html.unescape(m.group(1)) if m else "")(re.search(rf'data-{k}="([^"]*)"', attrs))
            notes = re.search(r'<aside[^>]*class="[^"]*notes[^"]*"[^>]*>(.*?)</aside>', body, re.S | re.I)
            visible = re.sub(r'<aside[^>]*class="[^"]*notes.*?</aside>', " ", body, flags=re.S | re.I)
            text = lambda s: html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()
            scen = re.search(r'class="scenario"[^>]*>(.*?)</p>', body, re.S)
            self.slides.append({"title": attr("title") or text(visible)[:60], "text": text(visible),
                                "notes": text(notes.group(1)) if notes else "", "chapter": attr("chapter"),
                                "answer": attr("answer"), "why": attr("why"), "scenario": text(scen.group(1)) if scen else "",
                                "pause": attr("pause"), "hold": attr("hold"), "timer": attr("timer"),
                                "live": attr("live"), "options": [o.strip() for o in attr("options").split("|") if o.strip()],
                                "ask": attr("ask"), "q": attr("q"), "listen": attr("listen"), "after": attr("after")})

    def find(self, target: str, current: int) -> int:
        t = re.sub(r"\b(the|slide|slides|go|to|please|show|me|number|page)\b", " ", (target or "").lower())
        t = re.sub(r"\s+", " ", t).strip()
        n = len(self.slides)
        if t in ("next", "forward", ""):
            return min(current + 1, n - 1)
        if t in ("previous", "back", "prev", "previous one", "back one"):
            return max(current - 1, 0)
        if t in ("first", "start", "beginning", "title"):
            return 0
        if t in ("last", "end", "final"):
            return n - 1
        words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                 "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
        m = re.search(r"\d+", t)
        num = int(m.group()) if m else next((v for k, v in words.items() if re.search(rf"\b{k}\b", t)), None)
        if num:
            return max(0, min(n - 1, num - 1))
        best, score = current, 0
        for i, s in enumerate(self.slides):
            title, body = s["title"].lower(), s["text"].lower()
            sc = sum(3 if w in title else 1 if w in body else 0 for w in re.findall(r"[a-z]{3,}", t))
            if sc > score:
                best, score = i, sc
        return best


# ------------------------------------------------------------------ the tools
class Tools:
    def __init__(self, cfg, paths, state, mouth, web_search=None, knowledge=None):
        self.cfg, self.paths, self.state, self.mouth = cfg, paths, state, mouth
        self.kb = knowledge
        self.brain = None                 # set by companion.py (for explain_my_steps)
        self.personal = None              # set by companion.py
        self.desk_key = ""
        self.deck = Deck(paths["slides"])
        self._search = web_search
        self.controller = None            # set by companion.py (for audience questions and sleep)

    # ---- time and agenda
    def session_status(self):
        st = self.state
        now = datetime.now()
        if not st.session_start:
            return {"now": now.strftime("%I:%M %p"), "session": "not started yet. Say 'start the session' to start the clock."}
        mins = (now - st.session_start).total_seconds() / 60
        cur = nxt = None
        for seg in self.cfg["agenda"]:
            start, length, title = seg
            if start <= mins < start + length:
                cur = {"segment": title, "minutes_left_in_segment": round(start + length - mins)}
            if start > mins and nxt is None:
                nxt = {"segment": title, "starts_in_minutes": round(start - mins)}
        return {"now": now.strftime("%I:%M %p"), "minutes_elapsed": round(mins), "minutes_left_in_session": round(90 - mins),
                "current": cur or "past the planned 90 minutes", "next": nxt or "nothing, this is the last part"}

    def start_session(self):
        self.state.session_start = datetime.now()
        self.state.log("session clock started")
        return {"started_at": self.state.session_start.strftime("%I:%M %p"), "plan": self.cfg["agenda"][0][2]}

    def start_timer(self, minutes: float, label: str = "Timer"):
        self.state.timers.append({"label": label, "ends": time.time() + float(minutes) * 60})
        return {"ok": True, "label": label, "minutes": minutes}

    # ---- screen
    def play_intro(self):
        audio = self.paths["intro_audio"]
        if not audio.exists():
            return {"error": "No intro audio found. Run voice_agent/step3_agent.py first."}
        dur = system.audio_seconds(audio)
        script = self.paths["intro_script"].read_text().strip() if self.paths["intro_script"].exists() else ""
        self.state.set(view="intro", intro={"text": script, "start": time.time() + 0.4, "duration": dur})
        self.mouth.play_file(str(audio), script)
        return {"ok": True, "playing_seconds": round(dur)}

    def show_slide(self, target: str = "next"):
        self.deck.reload()
        if not self.deck.slides:
            return {"error": "No slides found in " + str(self.paths["slides"])}
        opening = self.state.view != "slides" and (target or "").strip().lower() in ("next", "", "slides", "presentation")
        i = min(self.state.slide, len(self.deck.slides) - 1) if opening else self.deck.find(target, self.state.slide)
        self.state.set(view="slides", slide=i)
        if not getattr(self, "driven_by_presenter", False) and getattr(self, "controller", None):
            self.controller.slide_moved()            # the Nova switch: if it's ON, Nova presents the slide you moved to
        s = self.deck.slides[i]
        return {"showing": f"slide {i + 1} of {len(self.deck.slides)}", "title": s["title"]}

    DECK_ACTIONS = {"reveal", "hold", "replay", "pause", "resume", "blackout", "unblackout", "overview", "close_overview",
                    "autoplay", "autoplay_off", "timer"}

    def control_slides(self, action: str, value: float = 0):
        """Direct control of the cinematic deck: reveal answers, replay animations, pause, black out, overview, autoplay, timer."""
        a = action.lower().strip().replace(" ", "_")
        if a not in self.DECK_ACTIONS:
            return {"error": f"Unknown slide action '{action}'. Use one of: {', '.join(sorted(self.DECK_ACTIONS))}"}
        if self.state.view != "slides" and a not in ("blackout", "unblackout"):
            self.state.set(view="slides")
        seq = (self.state.deck_cmd or {}).get("id", 0) + 1
        self.state.set(deck_cmd={"id": seq, "action": a, "value": value})
        return {"done": a, **({"value": value} if value else {})}

    def start_presentation(self, from_slide: int = 1, to_slide: int = 0):
        self.controller.presenter.start(int(from_slide or 1) - 1, (int(to_slide) - 1) if to_slide else None)
        return {"presenting": True}

    def read_slide(self):
        self.deck.reload()
        if self.state.view != "slides" or not self.deck.slides:
            return {"error": "No slide is on screen. Show a slide first."}
        s = self.deck.slides[self.state.slide]
        self.mouth.say(s["notes"] or s["text"])
        return {"reading": s["title"]}

    def show_home(self):
        self.state.set(view="orb", card=None)
        return {"ok": True}

    def show_card(self, title: str, points: list):
        self.state.set(view="card", card={"title": title, "points": [str(p) for p in points][:6]})
        return {"ok": True}

    # ---- the AI-agent library and daily news
    def search_knowledge(self, query: str):
        if not self.kb or not self.kb.chunks:
            return {"error": "The knowledge library is not built yet."}
        hits = self.kb.search(expand_acronyms(query), k=5)
        self.state.set(sources=[{"title": f"{h['source']}: {h['title']}", "url": h["url"]} for h in hits[:3]])
        return {"passages": [{"from": h["source"], "page": h["title"], "section": h["section"], "level": h["level"],
                              "text": h["text"][:900]} for h in hits]}

    def agent_news(self, topic: str = "", days: int = 7):
        if not self.kb or not self.kb.news:
            return {"error": "No news downloaded yet."}
        items = self.kb.recent_news(topic, int(days or 7))
        if not items:
            return {"news": [], "note": f"Nothing about '{topic}' in the last {days} days."}
        return {"news": [{"date": n["date"], "type": n["kind"], "from": n["source"], "title": n["title"],
                          "summary": n["summary"][:280]} for n in items]}

    def show_diagram(self, title: str, mermaid: str):
        code = quote_mermaid_labels(re.sub(r"^```(mermaid)?|```$", "", mermaid.strip(), flags=re.M).strip())
        self.state.set(view="diagram", diagram={"title": title, "code": code, "at": time.time()})
        return {"ok": True}

    EXAMPLES = {p.stem.split("_", 1)[1]: p for p in sorted((HERE / "examples").glob("*.py"))}

    def show_example(self, name: str):
        key = next((k for k in self.EXAMPLES if k in name.lower().replace(" ", "_").replace("-", "_")), None)
        if not key:
            return {"error": f"No example named '{name}'. Available: {', '.join(self.EXAMPLES)}"}
        code = self.EXAMPLES[key].read_text()
        title = code.splitlines()[0].lstrip("# ").strip()
        self.state.set(view="code", code={"title": title, "code": code})
        return {"showing": title, "code": code[:1500]}

    def show_code(self, title: str, code: str):
        code = re.sub(r"^```\w*\n?|```$", "", code.strip(), flags=re.M).rstrip()
        self.state.set(view="code", code={"title": title, "code": "\n".join(code.splitlines()[:40])})
        return {"ok": True}

    def explain_my_steps(self):
        steps = self.brain.last_trace if self.brain else []
        if not steps:
            return {"steps": [], "note": "Nothing to explain yet: no earlier request in this conversation used tools."}
        return {"request": self.brain.last_request, "steps": steps,
                "how_to_explain": "Describe these steps in plain words as an agent loop: goal, decide, act with a tool, "
                                  "look at the result, decide again. Never say the internal names of tools."}

    # ---- knowledge
    def web_search(self, query: str):
        if not self._search:
            return {"error": "web search is off"}
        try:
            results = self._search(query)
        except Exception as e:
            return {"error": f"search failed: {e}"}
        self.state.set(sources=[{"title": r["title"], "url": r["href"]} for r in results[:3]])
        return {"results": [{"title": r["title"], "source": re.sub(r"^https?://(www\.)?([^/]+).*", r"\2", r["href"]),
                             "snippet": r["body"][:300]} for r in results[:5]]}

    def lookup_contact(self, who: str):
        contacts = self.cfg.get("contacts", {})
        w = who.lower()
        for key, c in contacts.items():
            if w in key.lower() or w in c.get("role", "").lower() or (c.get("name") and w in c["name"].lower()) \
                    or key.lower() in w:
                filled = {k: v for k, v in c.items() if v}
                if len(filled) <= 1:
                    return {"error": f"The {key} contact is empty. Fill it in companion/config.toml."}
                return filled
        return {"error": f"No contact matching '{who}'. Known: {', '.join(contacts) or 'none'}"}

    def take_note(self, text: str):
        with self.paths["notes"].open("a") as f:
            f.write(f"- {datetime.now():%d %b %I:%M %p}: {text}\n")
        return {"saved": True}

    # ---- the Mac and gadgets (allowlisted)
    def _allowed(self, name, allow):
        return next((a for a in allow if a.lower() == name.lower().strip()), None)

    def open_app(self, app: str):
        a = self._allowed(app, self.cfg["gadgets"]["apps"])
        if not a:
            return {"error": f"'{app}' is not on the allowed app list: {', '.join(self.cfg['gadgets']['apps'])}"}
        return {"opened": a} if system.open_app(a) else {"error": f"Couldn't open {a} on this computer."}

    def quit_app(self, app: str):
        a = self._allowed(app, self.cfg["gadgets"]["apps"])
        if not a:
            return {"error": f"'{app}' is not on the allowed app list"}
        return {"quit": a} if system.quit_app(a) else {"error": f"Couldn't close {a}."}

    def open_website(self, url: str):
        if not re.match(r"^https?://[\w.-]+(/\S*)?$", url):
            url = "https://" + url.strip() if re.match(r"^[\w.-]+\.[a-z]{2,}(/\S*)?$", url.strip()) else ""
        if not url:
            return {"error": "Give a website address like zoho.com"}
        system.open_url(url)
        return {"opened": url}

    def set_volume(self, percent: int):
        p = max(0, min(100, int(percent)))
        return {"volume": p} if system.set_volume(p) else {"error": "Couldn't change the volume on this computer."}

    def gadget_names(self):
        g = self.cfg["gadgets"]
        names = [x["name"] for x in g.get("action", [])]
        return names + (g.get("shortcuts", []) if system.OS == "mac" else [])

    def run_gadget(self, shortcut: str):
        """Gadgets, on any OS: Home Assistant (open-source smart-home hub), any webhook URL, or Apple Shortcuts on a Mac."""
        g = self.cfg["gadgets"]
        want = shortcut.lower().strip()
        act = next((x for x in g.get("action", []) if x["name"].lower() == want), None)
        if act:
            import json as _j
            import urllib.request as _u
            try:
                if act.get("ha_service"):
                    from personal import secret
                    base = (g.get("home_assistant_url") or "").rstrip("/")
                    token = secret("ha_token")
                    if not (base and token):
                        return {"error": "Home Assistant isn't connected: set home_assistant_url in config.toml and run setup_personal.py."}
                    domain, svc = act["ha_service"].split(".", 1)
                    req = _u.Request(f"{base}/api/services/{domain}/{svc}", method="POST",
                                     data=_j.dumps({"entity_id": act["entity"], **act.get("data", {})}).encode(),
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
                else:
                    req = _u.Request(act["webhook"], method=act.get("method", "POST"),
                                     data=_j.dumps(act.get("data", {})).encode(), headers={"Content-Type": "application/json"})
                _u.urlopen(req, timeout=10)
                return {"ran": act["name"], "ok": True}
            except Exception as e:
                return {"error": f"The gadget didn't respond: {e}"}
        if system.OS == "mac":
            s = self._allowed(shortcut, g.get("shortcuts", []))
            if s:
                r = subprocess.run(["shortcuts", "run", s], capture_output=True, text=True, timeout=30)
                return {"ran": s, "ok": r.returncode == 0}
        return {"error": f"No gadget named '{shortcut}'. Available: {', '.join(self.gadget_names()) or 'none yet (add them in config.toml)'}"}

    # ---- personal assistant: mail, calendar, reminders, jobs, career documents (see personal.py)
    def _private(self):
        if not self.state.personal:
            return {"error": "That's personal, and personal mode is off (we may be on stage). Say 'personal mode on' or press P."}
        return None

    def _show_doc(self, title, text):
        self.state.set(view="doc", doc={"title": title, "text": text[:3000]})

    def check_email(self, only_unread: bool = True, days: int = 3, about: str = ""):
        if (e := self._private()):
            return e
        mails = self.personal.check_mail(only_unread, days, 12, about)
        return {"count": len(mails), "emails": [{k: v for k, v in m.items() if not k.startswith("_")} for m in mails],
                "note": "Summarise: who wrote, what they want, anything urgent. Point out interview mails."}

    def find_interview_invites(self, days: int = 14):
        if (e := self._private()):
            return e
        found = self.personal.find_interviews(days)
        return {"interviews": found, "note": "Each one is now a reminder; Nova warns 30 minutes before."} if found else \
            {"interviews": [], "note": f"No interview invites with a date in the last {days} days of mail."}

    def my_calendar(self, days: int = 7):
        if (e := self._private()):
            return e
        return self.personal.calendar(days)

    def add_reminder(self, when: str, what: str, add_to_calendar: bool = False):
        return self.personal.add_reminder(when, what, ics=bool(add_to_calendar))

    def list_reminders(self):
        if (e := self._private()):
            return e
        r = self.personal.reminders()
        return {"reminders": [{"when": datetime.fromisoformat(x["when"]).strftime("%a %d %b, %I:%M %p"), "what": x["what"]} for x in r[:10]]}

    def draft_email(self, to: str, about: str, tone: str = "polite and professional", reply_to_subject: str = ""):
        # Only send to addresses the user actually gave, a saved contact, or a sender in the inbox: never a guessed one.
        if "@" in (to or ""):
            said = " ".join(m["content"] for m in (self.brain.memory if self.brain else []) if m.get("role") == "user").lower()
            known = {m["address"].lower() for m in self.personal.inbox} | \
                    {c.get("email", "").lower() for c in self.cfg.get("contacts", {}).values()}
            if to.lower() not in said and to.lower() not in known:
                return {"error": f"I won't guess an email address ('{to}' wasn't given by the user). Ask who to send it to."}
        d = self.personal.draft_email(to, about, tone, reply_to_subject)
        self._show_doc(f"Draft to {d['to']}: {d['subject']}", d["body"])
        where = "on screen and in Gmail Drafts" if self.personal.accounts()["mail"] and "@" in d["to"] else "on screen and on the desk page"
        return {"draft_id": d["id"], "to": d["to"], "subject": d["subject"], "body": d["body"][:1200],
                "note": f"It's {where}. Don't read it all aloud: one-line summary, then offer to rephrase or send."}

    def rephrase_email(self, tone: str = "more polite and professional", draft_id: str = "", text: str = ""):
        d = self.personal.rephrase(draft_id, text, tone)
        if "error" in d:
            return d
        self._show_doc(f"Rephrased: {d.get('subject', '')}", d["body"])
        return {"draft_id": d.get("id", ""), "body": d["body"][:1200], "note": "It's on screen. Summarise the change in one line; don't read it all."}

    def send_email(self, draft_id: str = ""):
        if (e := self._private()):
            return e
        return self.personal.request_send(draft_id)

    def search_jobs(self, role: str, location: str = ""):
        jobs = self.personal.search_jobs(role, location)
        links = self.personal.job_links(role, location)
        pts = [f"{j['title']} · {j['company']} ({j['where'][:30]})" for j in jobs[:5]]
        self.state.set(view="card", card={"title": f"{role.title()} jobs", "points": pts or ["No public listings right now"]},
                       sources=[{"title": j["from"], "url": j["url"]} for j in jobs[:3]])
        return {"listings": [{k: j[k] for k in ("title", "company", "where", "level", "from")} for j in jobs[:8]],
                "also": f"Ready-made searches on {', '.join(l['site'] for l in links)} can be opened (open_job_sites). "
                        "Public boards are mostly remote roles; Indian fresher roles are mainly on those sites."}

    def open_job_sites(self, role: str, location: str = "", sites: list = None):
        links = self.personal.open_job_sites(role, location, [s.lower().replace(" ", "") for s in (sites or [])] or None)
        return {"opened": [l["site"] for l in links], "filters": "freshers / entry level, posted in the last week where the site supports it"}

    def make_prep_plan(self, role: str, days: int = 0, company: str = "", interview_date: str = ""):
        self.mouth.say("Give me about half a minute to write that plan.")
        r = self.personal.prep_plan(role, days, company, interview_date)
        self._show_doc(f"{role} interview prep, {r['days']} days", r["preview"])
        return {"saved": True, "days": r["days"], "preview": r["preview"][:900],
                "note": f"It is a {r['days']}-day plan, saved on the desk page. Say that number. Summarise in two sentences."}

    def make_career_notes(self, topic: str):
        self.mouth.say("Writing those notes now.")
        r = self.personal.career_note(topic)
        self._show_doc(topic, r["preview"])
        return {"saved": True, "preview": r["preview"][:900]}

    def open_desk(self):
        system.open_url(f"http://localhost:{self.cfg['port']}/desk?k={self.desk_key}")
        return {"opened": True}

    # ---- conversation control (handled by the controller)
    def take_audience_question(self):
        return self.controller.take_audience_question()

    def go_to_sleep(self):
        self.controller.sleep()
        return {"ok": True}


# name -> (method, description, parameters, roles, terminal)
#   terminal: the turn ends after this tool, Nova says nothing more (it is already playing or reading).
def P(**props):
    req = [k for k, v in props.items() if not v.pop("optional", False)]
    return {"type": "object", "properties": props, "required": req}


S = lambda d, **kw: {"type": "string", "description": d, **kw}
CATALOG = {
    "play_intro": ("play_intro", "Play the speaker's prepared stage introduction (audio with captions).", P(), {"owner"}, True),
    "show_slide": ("show_slide", "Show the presentation on screen and go to a slide: 'next', 'previous', 'first', 'last', a number, or words from its title.",
                   P(target=S("which slide")), {"owner"}, False),
    "start_presentation": ("start_presentation", "Present the slides yourself, end to end, from the verified speaker notes "
                           "(use this whenever asked to present, give the talk, or present as or for the presenter). Optional range.",
                           P(from_slide={"type": "integer"}, to_slide={"type": "integer"}), {"owner"}, True),
    "control_slides": ("control_slides", "Control the presentation: reveal (show a game answer), replay (re-run this slide's "
                       "animation), pause / resume (freeze animations), blackout / unblackout (black screen), overview / "
                       "close_overview (grid of all slides), autoplay (advance every 'value' seconds, like a video) / "
                       "autoplay_off, timer (countdown of 'value' minutes on the slide; 0 hides it).",
                       P(action=S("one of the actions"), value={"type": "number", "description": "seconds for autoplay, minutes for timer"}),
                       {"owner"}, False),
    "read_slide": ("read_slide", "Read the current slide aloud (its speaker notes).", P(), {"owner"}, True),
    "show_home": ("show_home", "Hide slides and cards; go back to the Nova screen.", P(), {"owner"}, False),
    "show_card": ("show_card", "Show a short card on the big screen with a title and up to 6 short points.",
                  P(title=S("card title"), points={"type": "array", "items": {"type": "string"}}), {"owner", "audience"}, False),
    "search_knowledge": ("search_knowledge", "Search your AI-agent library (courses, framework docs, MCP spec, landmark papers). "
                         "Use it for any question about AI agents, frameworks, patterns, protocols or research.",
                         P(query=S("what to look up")), {"owner", "audience"}, False),
    "agent_news": ("agent_news", "Latest AI-agent news from the last days: new papers, framework releases, discussions, blog posts.",
                   P(topic=S("optional topic, e.g. 'MCP' or 'coding agents'", optional=True),
                     days={"type": "integer", "description": "how many days back, default 7"}), {"owner", "audience"}, False),
    "show_diagram": ("show_diagram", "Draw a diagram on the big screen in Mermaid syntax (flowchart TD / LR, sequenceDiagram). "
                     "Use it to show how an agent works: loops, tools, multi-agent hand-offs. Keep it under 12 nodes.",
                     P(title=S("diagram title"), mermaid=S("Mermaid code")), {"owner", "audience"}, False),
    "show_example": ("show_example", "Show one of the tested demo programs on screen: 'agent_loop_idea' (the core loop "
                     "in pseudo-code), 'minimal_agent' (a real agent with one tool on a local model), 'mcp_server' "
                     "(an MCP server exposing a tool), 'multi_agent_handoffs' (triage agent handing off to specialists). "
                     "Prefer these over writing new code.",
                     P(name=S("example name")), {"owner", "audience"}, False),
    "show_code": ("show_code", "Show a short code example on the big screen (max 40 lines).",
                  P(title=S("what the code shows"), code=S("the code")), {"owner", "audience"}, False),
    "explain_my_steps": ("explain_my_steps", "Get the steps you took for the previous request, to explain live how you work as an agent.",
                         P(), {"owner", "audience"}, False),
    "web_search": ("web_search", "Search the internet for current facts. Use it for anything not in your notes.",
                   P(query=S("search query")), {"owner", "audience"}, False),
    "session_status": ("session_status", "Current time, how far into the 90-minute session we are, what is now and what is next.",
                       P(), {"owner", "audience"}, False),
    "start_session": ("start_session", "Start the 90-minute session clock now.", P(), {"owner"}, False),
    "start_timer": ("start_timer", "Start a countdown timer that Nova announces when done.",
                    P(minutes={"type": "number"}, label=S("what it is for", optional=True)), {"owner"}, False),
    "lookup_contact": ("lookup_contact", "How to reach a saved contact, e.g. 'PA'.", P(who=S("who")), {"owner"}, False),
    "take_note": ("take_note", "Save a note or reminder for the speaker.", P(text=S("the note")), {"owner"}, False),
    "open_app": ("open_app", "Open an allowed Mac app.", P(app=S("app name")), {"owner"}, False),
    "quit_app": ("quit_app", "Quit an allowed Mac app.", P(app=S("app name")), {"owner"}, False),
    "open_website": ("open_website", "Open a website in the browser.", P(url=S("address")), {"owner"}, False),
    "set_volume": ("set_volume", "Set the Mac's speaker volume, 0 to 100.", P(percent={"type": "integer"}), {"owner"}, False),
    "run_gadget": ("run_gadget", "Control a gadget by running one of the allowed Apple Shortcuts (lights, plugs, focus modes...).",
                   P(shortcut=S("exact shortcut name")), {"owner"}, False),
    "check_email": ("check_email", "Check the user's inbox (personal mode only). Summarise; flag interview mails.",
                    P(only_unread={"type": "boolean"}, days={"type": "integer"}, about=S("optional words to search for", optional=True)), {"owner"}, False),
    "find_interview_invites": ("find_interview_invites", "Scan recent mail for interview invites and set reminders for each (personal mode).",
                               P(days={"type": "integer"}), {"owner"}, False),
    "my_calendar": ("my_calendar", "Upcoming events from the user's Google Calendar (personal mode).", P(days={"type": "integer"}), {"owner"}, False),
    "add_reminder": ("add_reminder", "Set a reminder, e.g. an interview call. 'when' in plain words like 'tomorrow 10 am'.",
                     P(when=S("when"), what=S("what to remind"), add_to_calendar={"type": "boolean", "description": "true ONLY if the user explicitly asked to add it to their calendar"}),
                     {"owner"}, False),
    "list_reminders": ("list_reminders", "List upcoming reminders (personal mode).", P(), {"owner"}, False),
    "draft_email": ("draft_email", "Draft an email (shown on screen, saved to drafts). Never sends.",
                    P(to=S("email address or contact name"), about=S("everything the email should say, with EVERY detail the user gave: role, company, dates, names"),
                      tone=S("tone", optional=True), reply_to_subject=S("only if replying to an email you just read in check_email", optional=True)), {"owner"}, False),
    "rephrase_email": ("rephrase_email", "Rewrite the latest draft (or given text) in another tone.",
                       P(tone=S("e.g. more formal, shorter, warmer"), draft_id=S("draft id", optional=True), text=S("text to rephrase", optional=True)), {"owner"}, False),
    "send_email": ("send_email", "Ask to send a draft. It is only sent after the user says 'yes, send it'. Personal mode only.",
                   P(draft_id=S("draft id", optional=True)), {"owner"}, False),
    "search_jobs": ("search_jobs", "Find job listings on free public job boards and show the top ones on screen.",
                    P(role=S("role, e.g. data analyst"), location=S("ONLY a city the user said; leave empty otherwise", optional=True)), {"owner", "audience"}, False),
    "open_job_sites": ("open_job_sites", "Open ready-made job searches in the browser: linkedin, naukri, indeed, foundit, internshala, wellfound, google.",
                       P(role=S("role"), location=S("city", optional=True), sites={"type": "array", "items": {"type": "string"}}), {"owner"}, False),
    "make_prep_plan": ("make_prep_plan", "Write a day-by-day interview preparation plan for a role (saved, shown on screen).",
                       P(role=S("role"), days={"type": "integer", "description": "number of days, if the user said it"},
                         company=S("company", optional=True),
                         interview_date=S("ONLY if the user said the interview date; never guess", optional=True)), {"owner"}, False),
    "make_career_notes": ("make_career_notes", "Write career-guidance notes on a topic (saved, shown on screen).",
                          P(topic=S("topic")), {"owner"}, False),
    "open_desk": ("open_desk", "Open the personal desk page (reminders, inbox, drafts, jobs, plans) in the browser.", P(), {"owner"}, False),
    "take_audience_question": ("take_audience_question", "Take the next question the audience sent from their phones and answer it.",
                               P(), {"owner"}, True),
    "go_to_sleep": ("go_to_sleep", "Stop listening until the wake word is said again. Use when told 'that's all', 'go to sleep', 'thank you Nova'.",
                    P(), {"owner"}, True),
}


def schemas(role: str):
    return [{"type": "function", "function": {"name": n, "description": d, "parameters": p}}
            for n, (_, d, p, roles, _) in CATALOG.items() if role in roles]


def run_tool(tools: Tools, name: str, args: dict, role: str):
    entry = CATALOG.get(name)
    if not entry or role not in entry[3]:
        return {"error": f"Tool '{name}' is not available here."}, False
    try:
        return getattr(tools, entry[0])(**(args or {})), entry[4]
    except TypeError as e:
        return {"error": f"bad arguments: {e}"}, False
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}, False


def ddg_search(query: str):
    """Free web search with no API key. Search engines block scrapers now and then, so try several."""
    from ddgs import DDGS
    out = []
    if re.search(r"\b(news|headlines|this week|happening)\b", query, re.I):
        try:
            out = [{"title": x["title"], "href": x["url"], "body": f"{x.get('date', '')[:10]} {x.get('source', '')}: {x['body']}"}
                   for x in DDGS().news(query, max_results=4, timelimit="w")]
        except Exception:
            pass
    for backend in ("auto", "bing", "google", "duckduckgo"):
        try:
            r = DDGS().text(query, max_results=5, region="in-en", backend=backend)
            if r:
                return out + r
        except Exception:
            continue
    if out:
        return out
    raise RuntimeError("no search engine answered; check the internet connection")


if __name__ == "__main__":
    print(json.dumps(schemas("audience"), indent=1)[:500])
