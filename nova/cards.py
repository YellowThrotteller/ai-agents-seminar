"""Career cards: every student gets a personal card on their phone, and the room sees them appear on the big screen.

A student types a first name, a dream role and up to three skills. The card agent then:
  1. looks up the role profile (core skills, nice-to-have skills, a portfolio project)   -> kb/roles.json
  2. matches the student's skills against it and finds the 2-3 biggest gaps
  3. picks one concrete first step for the biggest gap
  4. builds ready-made job-search links (LinkedIn, Naukri, Indeed, Google Jobs) for fresher roles
and publishes the card. Every step is deterministic, so a card is instant, identical for the same input, and can't be
made up: nothing here calls a model, which also keeps the laptop's model free for Nova on stage.

Privacy: first names only; cards live in memory and disappear when Nova stops. The big screen shows first name,
role and readiness, never the skills a student is missing.
"""
import difflib
import json
import re
import threading
import time
from pathlib import Path

HERE = Path(__file__).parent
DATA = json.loads((HERE / "kb" / "roles.json").read_text())
ROLES, FIRST_STEPS = DATA["roles"], DATA["first_steps"]
ACRONYMS = {"nlp": "NLP", "sql": "SQL", "etl": "ETL", "rag": "RAG", "llm apis": "LLM APIs", "ci/cd": "CI/CD",
            "a/b testing": "A/B testing", "mcp": "MCP", "dax": "DAX", "apis": "APIs", "opencv": "OpenCV",
            "pytorch": "PyTorch", "power bi": "Power BI", "mlops": "MLOps", "mlflow": "MLflow", "fastapi": "FastAPI",
            "langgraph": "LangGraph", "dbt": "dbt", "scikit-learn": "scikit-learn", "aws": "AWS", "gcp": "GCP"}
SEARCH_SITES = ["linkedin", "naukri", "indeed", "google"]


def _norm(s):
    return re.sub(r"[^a-z0-9/+#]+", " ", (s or "").lower()).strip()


def _same(a, b):
    a, b = _norm(a), _norm(b)
    return bool(a and b) and (a == b or (len(a) > 2 and a in b) or (len(b) > 2 and b in a)
                              or difflib.SequenceMatcher(None, a, b).ratio() > 0.82)


def pretty(skill):
    s = skill.strip()
    return ACRONYMS.get(s.lower(), s[:1].upper() + s[1:])


def find_role(text):
    t = _norm(text)
    if not t:
        return None
    words = set(t.split())
    for r in ROLES:                                   # exact name or alias
        if t in [_norm(r["role"])] + [_norm(a) for a in r["aliases"]]:
            return r
    for r in ROLES:                                   # a multi-word alias inside what they typed ("junior data scientist role")
        if any(" " in _norm(a) and _norm(a) in t for a in [r["role"]] + r["aliases"]):
            return r
    titled = bool(words & {"designer", "developer", "manager", "engineer", "analyst", "scientist", "architect", "consultant"})
    names = {_norm(a): r for r in ROLES for a in [r["role"]] + r["aliases"] if len(_norm(a)) > 3}
    # a different job title ("product designer", "full stack developer") must not be forced into a near-miss role
    close = difflib.get_close_matches(t, list(names), n=1, cutoff=0.9 if titled else 0.6)
    return names[close[0]] if close else None


def build_card(name, role_text, skills, location="India"):
    """Returns (card, steps). steps are what the agent did, for the stage's 'agent at work' line."""
    from personal import Personal
    steps = [f"get_role_profile(\"{role_text}\")"]
    r = find_role(role_text)
    role = r["role"] if r else role_text.strip().title()
    core = r["core_skills"] if r else []
    nice = r["nice_skills"] if r else []
    if r:
        matched = [pretty(sk) for sk in skills if any(_same(sk, c) for c in core + nice)][:3]
        gaps = [c for c in core if not any(_same(c, sk) for sk in skills)][:3]
        hits = sum(any(_same(c, sk) for sk in skills) for c in core)       # out of the 3 skills a student can type
        readiness = min(85, 25 + 20 * hits)
        first = (FIRST_STEPS.get(gaps[0], FIRST_STEPS["_default"]) if gaps
                 else "Ship one portfolio project this month and post about it on LinkedIn")
    else:                                             # a role outside the data/AI list: be honest, don't guess its skills
        matched, gaps, readiness = [pretty(sk) for sk in skills][:3], [], None
        first = f"Read 3 real {role} job descriptions and list the skills that appear in at least two of them"
    steps.append(f"match_skills: {len(matched)} matched, biggest gap {pretty(gaps[0]) if gaps else 'none'}")
    query = (r.get("search_query") if r else f"{role} fresher") or f"{role} fresher"
    links = [{"site": Personal.SITES[k][0], "url": Personal.SITES[k][1](query, location)} for k in SEARCH_SITES]
    steps.append(f"job_search_links(\"{query}\")")
    card = {
        "name": name, "role": role, "known_role": bool(r), "readiness": readiness,
        "headline": (f"Future {role}! Let's map the path." if readiness is None else
                     f"Future {role}, {readiness}% there!" if readiness < 80 else f"{role}: interview-ready soon!"),
        "matched": matched, "gaps": [pretty(g) for g in gaps], "first_step": first,
        "project": (r.get("project") if r else "One end-to-end project for this role, deployed, with a clear README"),
        "nice": [pretty(n) for n in nice[:3]], "search_query": query, "links": links,
    }
    steps.append("publish_card()")
    return card, steps


class Cards:
    def __init__(self, log=print):
        self.log = log
        self.open = False
        self.by_phone = {}                  # cid -> card (one card per phone; sending again replaces it)
        self.order = []                     # cids, newest last (for the wall)
        self.lock = threading.Lock()
        self.last_step = ""                 # "agent at work" line for the stage
        self.version = 0

    def set_open(self, on):
        self.open = bool(on)
        self.version += 1
        self.log("🪪 career cards " + ("open: phones can make their card" if on else "closed"))

    def add(self, cid, name, role, skills):
        card, steps = build_card(name, role, skills)
        card["at"] = time.time()
        with self.lock:
            self.by_phone[cid] = card
            if cid in self.order:
                self.order.remove(cid)
            self.order.append(cid)
            self.version += 1
        self.last_step = f"{name}: " + " → ".join(steps)
        return card

    def get(self, cid):
        return self.by_phone.get(cid)

    def wall(self, n=30):
        """What the big screen shows: first name, role and readiness only (never anyone's gaps)."""
        with self.lock:
            latest = [self.by_phone[c] for c in self.order[-n:]][::-1]
            roles = {}
            for c in self.by_phone.values():
                roles[c["role"]] = roles.get(c["role"], 0) + 1
        return {"open": self.open, "count": len(self.by_phone), "version": self.version, "step": self.last_step,
                "top_roles": sorted(roles.items(), key=lambda x: -x[1])[:5],
                "cards": [{"name": c["name"], "role": c["role"], "readiness": c["readiness"], "headline": c["headline"]}
                          for c in latest]}

    def summary_sentence(self):
        w = self.wall()
        if not w["count"]:
            return "No cards yet. Scan the code and make yours."
        top = w["top_roles"][0]
        return (f"{w['count']} career card{'s' if w['count'] != 1 else ''} so far. The most popular dream role is "
                f"{top[0]}, with {top[1]}.")


def card_pdf(card, cfg):
    """One student's card as a one-page PDF (same fonts and look as the answers PDF)."""
    from fpdf import FPDF
    from notes import FONTS, _cleaner
    clean = _cleaner()
    ink, muted, accent = (17, 20, 32), (95, 102, 120), (79, 70, 229)
    pdf = FPDF(format="A4")
    pdf.set_margins(18, 18, 18)
    pdf.set_auto_page_break(True, 18)
    pdf.add_font("inter", "", str(FONTS / "Inter-Regular.ttf"))
    pdf.add_font("inter", "B", str(FONTS / "Inter-SemiBold.ttf"))
    pdf.add_font("grotesk", "B", str(FONTS / "SpaceGrotesk-Bold.ttf"))
    pdf.set_title(clean(f"Career card - {card['name']}"))
    pdf.add_page()
    w = pdf.w - 36

    def line(text, font=("inter", "", 11), color=ink, h=6.2, gap=0):
        pdf.set_font(*font)
        pdf.set_text_color(*color)
        pdf.multi_cell(w, h, clean(text), align="L", new_x="LMARGIN", new_y="NEXT")
        if gap:
            pdf.ln(gap)

    def label(text):
        pdf.ln(3)
        line(text.upper(), ("inter", "B", 8.5), accent, 5, 1)

    pdf.set_fill_color(*accent)
    pdf.rect(18, 18, 14, 1.6, "F")
    pdf.set_y(24)
    line(f"{card['name']}'s career card", ("grotesk", "B", 24), ink, 11)
    line(card["headline"], ("inter", "B", 13), accent, 7, 2)
    ready = f"   |   Readiness today: {card['readiness']}%" if card["readiness"] is not None else ""
    line(f"Dream role: {card['role']}{ready}", ("inter", "", 10.5), muted, 6, 2)
    label("Skills you already bring")
    line(", ".join(card["matched"]) or "Your skills are a starting point. Add the core skills below one by one.")
    label("Learn next, in this order")
    line("  ".join(f"{i}. {g}" for i, g in enumerate(card["gaps"], 1)) or
         ("No big gaps. Build proof: projects and a portfolio." if card["known_role"] else
          "This role is outside my data and AI list, so I won't guess its skills. Your first step below finds them."))
    label("Your first step this week")
    line(card["first_step"])
    label("A portfolio project that gets interviews")
    line(card["project"])
    if card["nice"]:
        label("Nice to have later")
        line(", ".join(card["nice"]))
    label(f"Find openings: \"{card['search_query']}\"")
    pdf.set_font("inter", "", 10.5)
    for l in card["links"]:
        pdf.set_text_color(*accent)
        pdf.cell(w, 6.2, clean(f"{l['site']}: fresher openings"), link=l["url"], new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)
    line(f"Made by {cfg.get('name', 'Nova')}'s career card agent at {cfg.get('notes_title', 'the seminar')}. "
         "Readiness is a rough guide from the skills you typed, not a verdict.", ("inter", "", 8.5), muted, 4.6)
    return bytes(pdf.output())
