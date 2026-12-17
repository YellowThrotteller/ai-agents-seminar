"""Fast path for stage-critical commands.

A local model is clever but not perfectly reliable. Commands you will use on stage are matched here
first and run directly: instant, and always correct. Everything else goes to the brain.
Teaching point: good agents mix deterministic code (where you need certainty) with an LLM (where you need flexibility).
"""
import random
import re

NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
       "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
       "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "a": 1, "an": 1}
OK = ["Done.", "Here you go.", "Sure.", "On it."]


def _num(text):
    m = re.search(r"\d+", text)
    if m:
        return int(m.group())
    for w in re.findall(r"[a-z]+", text):
        if w in NUM:
            return NUM[w]
    return None


QR = r"(?:the )?(?:qr|q r|cure|queue are|kyu are)(?: code)?"


def qr_command(t):
    """'hide the QR', 'show the QR', 'make the QR small' ... -> a stage QR mode, or None."""
    t = re.sub(r"\bq ?r\b", "qr", t)
    if re.fullmatch(rf"(hide|remove|close|turn off|take (away|down)|get rid of|drop)( the)? {QR}( please)?|no {QR}", t):
        return "hidden"
    if re.fullmatch(rf"(shrink|minimi[sz]e)( the)? {QR}|make( the)? {QR} (small|smaller|tiny)|(small|smaller) {QR}", t):
        return "small"
    if re.fullmatch(rf"(show|reveal|display|bring (back|up)|put up|open|unhide)( me| us| them| everyone)?( the)? {QR}( again| back| big| now)?"
                    rf"|make( the)? {QR} (big|bigger|larger)|(enlarge|zoom( in)?( on)?)( the)? {QR}|{QR} (back|please)", t):
        return "big"
    if re.fullmatch(rf"(reset|normal|auto)( the)? {QR}|{QR} (back to )?(normal|auto)|put( the)? {QR} back( to normal)?", t):
        return "auto"
    return None


def route(text: str, tools, cfg):
    """Returns (spoken_reply, action_summary) if handled, else None."""
    t = re.sub(r"[^a-z0-9' ]", " ", text.lower())
    t = re.sub(r"\b(please|can you|could you|nova|hey|now|for me|quickly|just)\b", " ", t)
    t = re.sub(r"\s+", " ", t).strip()

    def do(name, args, reply):
        if tools is None:                                  # dry run: only report that it matched
            return "", name
        from tools import run_tool
        res, _ = run_tool(tools, name, args, "owner")
        if "error" in res:
            return res["error"], f"{name} failed: {res['error']}"
        return reply(res) if callable(reply) else reply, f"{name}({args}) -> {res}"

    if re.fullmatch(r"(remove|delete|drop|take out|scratch)( that| the)?( last)? (answer|note)( from( the)?( session)? notes| from the pdf)?", t):
        if tools is None:
            return "", "remove_note"
        gone = tools.controller.notes.remove_last()
        return ("Removed it from the session notes." if gone else "The session notes are empty."), "notes: removed last answer"
    m = re.fullmatch(r"(please )?(open|start|show|play|launch|begin|close|stop|end|hide|finish)( up)?( the| our)?( career| carrier| carer| courier| kerala| korea| car)? ?(cards?|card wall|wall|card making)( wall)?( now)?( please)?", t)
    if m:
        if tools is None:
            return "", "cards"
        cards = tools.controller.cards
        on = m.group(2) in ("open", "start", "show", "play", "launch", "begin")
        cards.set_open(on)
        return (("Phones out! Scan the code, type your first name, your dream role and your top skills, and watch your card "
                 "appear." if on else f"Card making is closed. {cards.summary_sentence()}"), f"cards -> {'open' if on else 'closed'}")
    qr = qr_command(t)
    if qr:
        if tools is None:
            return "", "qr"
        tools.state.set(qr=qr)
        return {"hidden": "QR hidden.", "big": "Here's the QR. Scan it to ask me questions and get my answers as a PDF.",
                "small": "QR made small.", "auto": "QR back to normal."}[qr], f"qr -> {qr}"
    deck = [
        (r"(reveal|show)( me)?( the)? answer|reveal( it)?", "reveal", 0),
        (r"replay( this| the)?( slide| animation)?|play (it|that) again|run (it|that) again", "replay", 0),
        (r"(pause|freeze)( the)?( animation| animations| slides| slide| presentation)?", "pause", 0),
        (r"(resume|unpause|unfreeze)( the)?( animation| animations| slides| presentation)?", "resume", 0),
        (r"(black ?out|blank|go dark|darken)( the)?( screen)?|blank screen|black screen", "blackout", 0),
        (r"(unblank|lights (back )?on|bring (the )?(screen|slides) back|come back|show (the )?screen( again)?)", "unblackout", 0),
        (r"(show|open)( me)?( the| an)? overview|(show|open) all( the)? slides|slide overview", "overview", 0),
        (r"(close|hide)( the)? overview", "close_overview", 0),
        (r"(start |turn on )?(auto ?play|play the (presentation|slides|deck))", "autoplay", 12),
        (r"(stop|turn off|end)( the)? (auto ?play|playing)", "autoplay_off", 0),
    ]
    for pat, action, val in deck:
        if re.fullmatch(pat, t):
            return do("control_slides", {"action": action, "value": val}, "")
    m = re.fullmatch(r"(start|set|put)( a| an)? (.+?) minutes? (activity |team |canvas )?timer (on|for) (the )?(slide|screen|slides|activity|team|canvas)", t)
    if m and _num(m.group(3)) is not None:
        return do("control_slides", {"action": "timer", "value": _num(m.group(3))}, f"{_num(m.group(3))} minutes. Go!")
    if re.fullmatch(r"(go )?(to )?(the )?next( slide)?|forward|next one", t):
        return do("show_slide", {"target": "next"}, "")
    m = re.fullmatch(r"(go )?back( (\w+))?( slides?)?|(go to )?(the )?previous( slide)?|last slide back", t)
    if m:
        n = _num(m.group(3) or "") or 1
        for _ in range(n - 1):
            tools.show_slide("previous")
        return do("show_slide", {"target": "previous"}, "")
    m = re.fullmatch(r"(go to|show|open|jump to|move to) (the )?(slide|page) (number )?(.+)|(go to|jump to) (the )?(.+?) slide", t)
    if m:
        target = m.group(5) or m.group(8)
        return do("show_slide", {"target": target}, lambda r: r["title"] if r["title"] not in ("Title",) else "")
    if re.fullmatch(r"(show|open|start|bring up|put up)( me)? (the |my )?(presentation|slides|deck|slide deck|ppt)", t):
        return do("show_slide", {"target": "next"}, "Here's the presentation.")
    if re.fullmatch(r"(hide|close|remove)( the)? (slides|presentation|deck)|(go )?(back )?(to )?home( screen)?|clear( the)? screen", t):
        return do("show_home", {}, "")
    if re.fullmatch(r"(play|start|do|give)( me)? (my |the )?(intro|introduction)|introduce me", t):
        return do("play_intro", {}, "")
    if re.fullmatch(r"read( out)?( this| the| current)?( slide)?( out| aloud)?", t) and "slide" in t + " slide":
        return do("read_slide", {}, "")
    if re.fullmatch(r"(take|read|answer)( the)?( next| a| an)?( audience)? question(s)?( from the audience)?", t):
        return do("take_audience_question", {}, "")
    if re.fullmatch(r"start( the)? (session|clock|session clock|timer for the session)", t):
        return do("start_session", {}, lambda r: f"Session clock started at {r['started_at']}.")
    m = re.fullmatch(r"(set )?(the )?volume (to )?(.+?)( percent)?", t)
    if m and _num(m.group(4)) is not None:
        return do("set_volume", {"percent": _num(m.group(4))}, lambda r: f"Volume {r['volume']}.")
    m = re.fullmatch(r"(open|launch|start) (.+)", t)
    if m:
        app = next((a for a in cfg["gadgets"]["apps"] if a.lower() == m.group(2).strip()), None)
        if app:
            return do("open_app", {"app": app}, f"Opening {app}.")
    m = re.fullmatch(r"(quit|close) (.+)", t)
    if m:
        app = next((a for a in cfg["gadgets"]["apps"] if a.lower() == m.group(2).strip()), None)
        if app:
            return do("quit_app", {"app": app}, f"Closing {app}.")
    m = re.fullmatch(r"(set|start)( a| an)? (.+?) (minute|min|second)s? timer( for (the )?(.+))?", t)
    if m and _num(m.group(3)) is not None:
        mins = _num(m.group(3)) / (60 if m.group(4) == "second" else 1)
        label = m.group(7) or "timer"
        return do("start_timer", {"minutes": mins, "label": label}, f"{m.group(3)} {m.group(4)} timer for {label}, started.")
    m = re.fullmatch(r"(remind me|set a reminder|reminder)( to| about| for)? (.+)", t)
    if m:                                             # with a time: a real reminder; without: a note
        from dateparser.search import search_dates
        found = search_dates(text, settings={"PREFER_DATES_FROM": "future"}, languages=["en"]) or []
        found = [(txt, d) for txt, d in found if re.search(r"\d|tomorrow|today|tonight|morning|evening|monday|tuesday|"
                                                       r"wednesday|thursday|friday|saturday|sunday|next|noon", txt, re.I)]
        if found:
            when_txt = found[0][0]
            what = re.sub(r"(?i)^\W*(hey )?(nova,? )?(please )?(remind me|set a reminder|reminder)( to| about| for)?\s*", "", text)
            what = what.replace(when_txt, "").strip(" ,.") or "Reminder"
            return do("add_reminder", {"when": when_txt, "what": what[0].upper() + what[1:]},
                      lambda res: f"Okay, I'll remind you on {res['when']}.")
    m = re.fullmatch(r"(remind me to|note that|take a note|make a note|note down|remember to|remember that) (.+)", t)
    if m:
        return do("take_note", {"text": m.group(2)}, "Noted.")
    import system
    gadget_names = [x["name"] for x in cfg["gadgets"].get("action", [])] + (cfg["gadgets"].get("shortcuts", []) if system.OS == "mac" else [])
    for g in gadget_names:
        if g.lower() in t or t in (f"run {g.lower()}", f"turn {g.lower()}"):
            return do("run_gadget", {"shortcut": g}, random.choice(OK))
    return None
