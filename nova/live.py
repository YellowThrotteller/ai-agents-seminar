"""Live audience responses: Nova asks, every phone answers, the big screen shows the room's answers as they arrive.

A question is either "choice" (tap one of a few options) or "text" (a few words). Phones poll /api/live and post to
/api/live/answer; the stage page shows the tally. Nothing personal is collected: an anonymous browser id per phone,
and text answers of at most 60 characters, filtered for abuse, kept only in memory.
"""
import re
import threading
import time

BLOCK = re.compile(r"\b(fuck|shit|bitch|bastard|asshole|dick|sex|porn|nude|idiot|stupid|chutiya|madarchod|bhenchod|"
                   r"punda|otha|thevidiya|loosu)\w*", re.I)


class Live:
    def __init__(self):
        self.lock = threading.Lock()
        self.q = None                     # {"id", "type", "prompt", "options", "open", "correct", "opened"}
        self.answers = {}                 # cid -> answer
        self.seq = 0

    def open(self, kind, prompt, options=None, correct=None):
        with self.lock:
            self.seq += 1
            self.q = {"id": self.seq, "type": kind, "prompt": prompt, "options": options or [], "open": True,
                      "correct": correct, "opened": time.time()}
            self.answers = {}
        return self.seq

    def close(self):
        with self.lock:
            if self.q:
                self.q["open"] = False

    def clear(self):
        with self.lock:
            self.q, self.answers = None, {}

    def answer(self, cid, qid, value):
        with self.lock:
            if not self.q or not self.q["open"] or qid != self.q["id"]:
                return False, "This question has closed."
            if self.q["type"] == "choice":
                if value not in self.q["options"]:
                    return False, "Pick one of the options."
                self.answers[cid] = value
            else:
                v = re.sub(r"\s+", " ", str(value)).strip()[:60]
                if len(v) < 2:
                    return False, "Type a few words."
                if BLOCK.search(v):
                    return False, "Let's keep it friendly."
                self.answers[cid] = v
            return True, "Got it"

    def public(self):
        """What phones see."""
        with self.lock:
            q = self.q
            if not q or not q["open"]:
                return {"open": False}
            return {"open": True, "id": q["id"], "type": q["type"], "prompt": q["prompt"], "options": q["options"]}

    def tally(self):
        """What the stage shows and what Nova talks about."""
        with self.lock:
            q = self.q
            if not q:
                return None
            vals = list(self.answers.values())
            out = {"id": q["id"], "type": q["type"], "prompt": q["prompt"], "open": q["open"], "total": len(vals)}
            if q["type"] == "choice":
                out["counts"] = {o: vals.count(o) for o in q["options"]}
                out["correct"] = q["correct"]
            else:
                out["recent"] = vals[-24:]
            return out

    def summary_sentence(self):
        """A plain, factual spoken summary of the results (no AI involved)."""
        t = self.tally()
        if not t or not t["total"]:
            return "The phones are quiet on that one. That's okay, let's keep going."
        n = t["total"]
        if t["type"] == "choice":
            ranked = sorted(t["counts"].items(), key=lambda kv: -kv[1])
            top, k = ranked[0]
            if t.get("correct"):
                right = t["counts"].get(t["correct"], 0)
                pct = round(100 * right / n)
                flair = "Nailed it! " if pct >= 80 else "Tricky one! " if pct < 40 else ""
                return f"{flair}{right} of {n} of you got it right. That's {pct} percent."
            if len(ranked) > 1 and ranked[1][1] == k:
                return f"{n} answers. It's a tie between {top} and {ranked[1][0]}, with {k} each."
            return f"{n} answers, and the top answer is {top}, with {k}" + (" vote." if k == 1 else " votes.")
        return f"{n} of you answered."
