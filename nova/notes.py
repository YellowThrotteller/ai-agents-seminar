"""Session notes: every answer Nova gives in public, collected so attendees can download them as a PDF.

What goes in:   answers to audience questions, and answers to the presenter's spoken questions that used only public tools.
What never does: anything while personal mode is on, anything that touched mail/calendar/reminders/contacts,
                 short command replies ("Done."), and attendee names (questions are listed without who asked).
Built with fpdf2 (open source, pure Python) and the deck's own fonts, so it looks the same on every OS.
"""
import re
import threading
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).parent
FONTS = HERE / "static" / "fonts"


class Notes:
    def __init__(self, cfg):
        self.cfg = cfg
        self.items = []                      # [{id, kind, q, a, sources, at}]
        self.lock = threading.Lock()
        self._pdf = (None, b"")              # (version, bytes): rebuilt only when the notes change

    def add(self, kind, question, answer, sources=None):
        answer = re.sub(r"\s+", " ", (answer or "")).strip()
        question = re.sub(r"\s+", " ", (question or "")).strip()
        if len(answer) < 60 or not question:  # command acknowledgements are not notes
            return
        with self.lock:
            self.items.append({"id": len(self.items) + 1, "kind": kind, "q": question[:300], "a": answer[:4000],
                               "sources": list({s["url"]: {"title": s.get("title", "")[:120], "url": s["url"]}
                                                for s in (sources or []) if str(s.get("url", "")).startswith("http")}.values())[:3],
                               "at": time.time()})

    def remove_last(self):
        with self.lock:
            return self.items.pop() if self.items else None

    def public(self):
        with self.lock:
            return {"count": len(self.items),
                    "items": [{"id": n["id"], "q": n["q"], "a": n["a"], "sources": n["sources"],
                               "time": datetime.fromtimestamp(n["at"]).strftime("%H:%M")} for n in self.items]}

    def pdf(self):
        with self.lock:
            version = (len(self.items), self.items[-1]["at"] if self.items else 0)
            items = list(self.items)
        if self._pdf[0] == version:
            return self._pdf[1]
        data = build_pdf(items, self.cfg)
        self._pdf = (version, data)
        return data


def _cleaner():
    """Keep only characters the bundled font can draw; swap common typography for plain equivalents."""
    from fontTools.ttLib import TTFont
    covered = set(TTFont(FONTS / "Inter-Regular.ttf").getBestCmap())
    swap = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": " - ", "…": "...",
            "→": "->", "•": "-", " ": " "}
    return lambda s: "".join(c if ord(c) in covered else swap.get(c, "") for c in str(s))


def build_pdf(items, cfg):
    from fpdf import FPDF
    clean = _cleaner()

    name, title = cfg.get("name", "Nova"), cfg.get("notes_title", "AI Agents Seminar")
    ink, muted, accent, line = (17, 20, 32), (95, 102, 120), (79, 70, 229), (226, 228, 236)

    class Doc(FPDF):
        def footer(self):
            self.set_y(-14)
            self.set_font("inter", "", 8)
            self.set_text_color(*muted)
            self.cell(0, 6, clean(f"{title}  -  answers by {name}, an AI assistant. Check important facts before relying on them."),
                      align="L")
            self.cell(0, 6, f"{self.page_no()}", align="R")

    pdf = Doc(format="A4")
    pdf.set_margins(18, 18, 18)
    pdf.set_auto_page_break(True, 20)
    pdf.add_font("inter", "", str(FONTS / "Inter-Regular.ttf"))
    pdf.add_font("inter", "B", str(FONTS / "Inter-SemiBold.ttf"))
    pdf.add_font("grotesk", "B", str(FONTS / "SpaceGrotesk-Bold.ttf"))
    pdf.set_title(clean(f"{title} - session notes"))
    pdf.set_author(clean(name))
    pdf.add_page()
    w = pdf.w - pdf.l_margin - pdf.r_margin

    pdf.set_fill_color(*accent)
    pdf.rect(pdf.l_margin, 18, 14, 1.6, "F")
    pdf.set_y(24)
    pdf.set_font("grotesk", "B", 22)
    pdf.set_text_color(*ink)
    pdf.multi_cell(w, 10, clean(title), align="L", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("inter", "", 10.5)
    pdf.set_text_color(*muted)
    pdf.multi_cell(w, 6, clean(f"Session notes: every question {name} answered, {datetime.now():%d %B %Y}. "
                               f"{len(items)} answer{'s' if len(items) != 1 else ''}."),
                   align="L", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)

    if not items:
        pdf.set_font("inter", "", 11)
        pdf.set_text_color(*ink)
        pdf.multi_cell(w, 6.5, clean(f"No answers yet. Ask {name} a question, then download again."), align="L", new_x="LMARGIN", new_y="NEXT")
    for i, n in enumerate(items, 1):
        if pdf.get_y() > pdf.h - 60:
            pdf.add_page()
        pdf.set_draw_color(*line)
        pdf.line(pdf.l_margin, pdf.get_y(), pdf.l_margin + w, pdf.get_y())
        pdf.ln(4)
        pdf.set_font("inter", "B", 8.5)
        pdf.set_text_color(*accent)
        who = "AUDIENCE QUESTION" if n["kind"] == "audience" else "QUESTION"
        pdf.cell(w, 5, f"{i:02d}   {who}   {datetime.fromtimestamp(n['at']):%H:%M}", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1)
        pdf.set_font("inter", "B", 12.5)
        pdf.set_text_color(*ink)
        pdf.multi_cell(w, 6.8, clean(n["q"]), align="L", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1.5)
        pdf.set_font("inter", "", 10.5)
        pdf.set_text_color(40, 44, 58)
        pdf.multi_cell(w, 6, clean(n["a"]), align="L", new_x="LMARGIN", new_y="NEXT")
        if n["sources"]:
            pdf.ln(1.5)
            pdf.set_font("inter", "B", 8.5)
            pdf.set_text_color(*muted)
            pdf.cell(w, 5, "SOURCES", new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("inter", "", 9)
            for s in n["sources"]:
                pdf.set_text_color(*accent)
                pdf.multi_cell(w, 5, clean(s["title"] or s["url"]), link=s["url"], align="L", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(5)
    return bytes(pdf.output())
