"""Nova's personal assistant skills for a job-seeking graduate. Open source end to end:

  Mail      IMAP / SMTP with Python's own imaplib + smtplib (works with Gmail via an App Password)
  Calendar  your Google Calendar's private iCal address (read-only), parsed with icalendar
  Secrets   the system's own password store via keyring: macOS Keychain, Windows Credential Manager,
            Linux Secret Service (GNOME Keyring / KWallet). No passwords in files.
  Dates     dateparser understands "tomorrow 10am" and dates inside interview emails
  Jobs      free public job boards (Himalayas, Jobicy, Remotive) + ready-made searches you open on
            LinkedIn, Naukri, Indeed, Foundit, Internshala, Wellfound and Google Jobs
            (no scraping or bots on sites whose terms forbid it)
  Writing   the local model drafts emails, rephrases them, writes prep plans and career notes

Everything personal is saved under companion/personal/ on this laptop only.
Run  .venv/bin/python setup_personal.py  once to connect your mail and calendar.
"""
import email
import imaplib
import json
import re
import smtplib
import ssl
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

import dateparser
from dateparser.search import search_dates

HERE = Path(__file__).parent
DATA = HERE / "personal"
SERVICE = "nova-companion"                     # Keychain service name
ROLES = HERE.parent / "opener" / "data" / "roles.json"
INTERVIEW = re.compile(r"\b(interview|shortlisted|assessment|technical round|hr round|coding round|online test|"
                       r"aptitude|schedul(e|ed|ing)|invite|invitation|offer letter|selected)\b", re.I)


def secret(name):
    try:
        import keyring
        return keyring.get_password(SERVICE, name)
    except Exception:
        return None


def _load(name, default):
    p = DATA / name
    return json.loads(p.read_text()) if p.exists() else default


def _save(name, obj):
    DATA.mkdir(exist_ok=True)
    (DATA / name).write_text(json.dumps(obj, indent=1, ensure_ascii=False, default=str))


def _hdr(v):
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:
        return v or ""


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:50] or "note"


class Personal:
    def __init__(self, cfg, model, log=print):
        self.cfg, self.model, self.log = cfg, model, log
        self.lock = threading.Lock()
        self.inbox = []                              # last mail check, for the desk page
        self.jobs = []                               # last job search
        self.pending_send = None                     # draft id waiting for "yes, send it"
        DATA.mkdir(exist_ok=True)
        (DATA / "docs").mkdir(exist_ok=True)

    # ------------------------------------------------------------------ status
    def accounts(self):
        return {"mail": bool(secret("email") and secret("app_password")), "calendar": bool(secret("ical_url"))}

    # ------------------------------------------------------------------ the local model as a writer
    def write(self, prompt, schema=None, max_tokens=3000):
        import ollama
        kw = {"format": schema} if schema else {}
        think = {"think": "low"} if self.model.startswith("gpt-oss") else ({"think": False} if self.model.startswith("qwen3") else {})
        r = ollama.chat(model=self.model, messages=[{"role": "user", "content": prompt}], keep_alive="3h",
                        options={"temperature": 0.4, "num_ctx": 16384, "num_predict": max_tokens}, **think, **kw)
        text = r.message.content.strip()
        return json.loads(text) if schema else text

    # ------------------------------------------------------------------ mail (IMAP / SMTP)
    def _imap(self):
        user, pw = secret("email"), secret("app_password")
        if not (user and pw):
            raise RuntimeError("Mail is not connected. Run setup_personal.py once.")
        host = secret("imap_host") or "imap.gmail.com"
        m = imaplib.IMAP4_SSL(host, 993, ssl_context=ssl.create_default_context())
        m.login(user, pw)
        return m

    def check_mail(self, only_unread=True, days=3, limit=12, query=""):
        m = self._imap()
        try:
            m.select("INBOX", readonly=True)                       # read-only: checking never marks mail as read
            since = (datetime.now() - timedelta(days=int(days))).strftime("%d-%b-%Y")
            crit = ["SINCE", since] + (["UNSEEN"] if only_unread else [])
            if query:
                crit += ["TEXT", f'"{query}"']
            typ, data = m.search(None, *crit)
            ids = data[0].split()[-int(limit):][::-1]
            out = []
            for i in ids:
                typ, msg_data = m.fetch(i, "(BODY.PEEK[])")
                msg = email.message_from_bytes(msg_data[0][1])
                body = ""
                for part in (msg.walk() if msg.is_multipart() else [msg]):
                    if part.get_content_type() == "text/plain" and not part.get_filename():
                        body = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "ignore")
                        break
                if not body:
                    for part in (msg.walk() if msg.is_multipart() else [msg]):
                        if part.get_content_type() == "text/html":
                            html = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "ignore")
                            body = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", " ", html)))
                            break
                body = re.sub(r"\s+", " ", body).strip()
                name, addr = parseaddr(_hdr(msg["From"]))
                try:
                    when = parsedate_to_datetime(msg["Date"]).astimezone().strftime("%d %b %I:%M %p")
                except Exception:
                    when = ""
                subject = _hdr(msg["Subject"])
                out.append({"from": name or addr, "address": addr, "subject": subject, "date": when,
                            "snippet": body[:400], "interview": bool(INTERVIEW.search(subject + " " + body[:1500])),
                            "_body": body[:4000]})
            self.inbox = out
            return out
        finally:
            try:
                m.logout()
            except Exception:
                pass

    def find_interviews(self, days=14):
        """Scan recent mail for interview invites and turn each into a reminder (asks nothing, sends nothing)."""
        mails = self.check_mail(only_unread=False, days=days, limit=40)
        found = []
        for mm in mails:
            if not mm["interview"]:
                continue
            hits = search_dates(mm["subject"] + ". " + mm["_body"][:2000],
                                settings={"PREFER_DATES_FROM": "future", "RETURN_AS_TIMEZONE_AWARE": False}) or []
            future = [d for txt, d in hits if d > datetime.now() and len(txt) > 6]
            if not future:
                continue
            when = min(future)
            what = f"Interview: {mm['subject'][:80]} (from {mm['from']})"
            r = self.add_reminder(when.isoformat(), what, source="email")
            found.append({"when": when.strftime("%a %d %b, %I:%M %p"), "what": what, "new": r.get("new", True)})
        return found

    def _resolve(self, to):
        to = to.strip()
        if re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", to, re.I):
            return to
        for c in self.cfg.get("contacts", {}).values():
            if c.get("email") and (to.lower() in (c.get("name", "") + " " + c.get("role", "")).lower()):
                return c["email"]
        return None

    def draft_email(self, to, about, tone="polite and professional", reply_to_subject=""):
        addr = self._resolve(to) if to else None
        me = self.cfg.get("owner", "")
        context = ""
        if reply_to_subject:
            orig = next((x for x in self.inbox if reply_to_subject.lower() in x["subject"].lower()), None)
            if orig:
                context = f"\nThis is a reply to this email from {orig['from']}:\nSubject: {orig['subject']}\n{orig['_body'][:2500]}\n"
                addr = addr or orig["address"]
        d = self.write(
            f"Write an email from {me}, a recent M.Sc. Data Science graduate from India, about: {about}.{context}\n"
            f"Tone: {tone}. Clear, short paragraphs, no clichés. Use ONLY facts given here: never invent a role, company, "
            f"date or name that is not mentioned; write around anything unknown instead. "
            f"Sign off as {me}. Return JSON with subject and body.",
            schema={"type": "object", "properties": {"subject": {"type": "string"}, "body": {"type": "string"}},
                    "required": ["subject", "body"]}, max_tokens=1500)
        draft = {"id": uuid.uuid4().hex[:6], "to": addr or to, "subject": d["subject"], "body": d["body"],
                 "created": datetime.now().isoformat(timespec="minutes"), "status": "draft"}
        drafts = _load("drafts.json", [])
        drafts.insert(0, draft)
        _save("drafts.json", drafts[:50])
        self._push_gmail_draft(draft)
        return draft

    def rephrase(self, draft_id="", text="", tone="more polite and professional"):
        drafts = _load("drafts.json", [])
        d = next((x for x in drafts if x["id"] == draft_id), None) if draft_id else (drafts[0] if drafts and not text else None)
        src = d["body"] if d else text
        if not src:
            return {"error": "Nothing to rephrase. Give the text or make a draft first."}
        new = self.write(f"Rewrite this email to be {tone}. Keep every fact, keep it about the same length or shorter. "
                         f"Return only the rewritten email body.\n\n{src}", max_tokens=1500)
        if d:
            d["body"], d["status"] = new, "draft"
            _save("drafts.json", drafts)
            return d
        return {"id": "", "body": new}

    def request_send(self, draft_id=""):
        drafts = _load("drafts.json", [])
        d = next((x for x in drafts if x["id"] == draft_id), None) if draft_id else next((x for x in drafts if x["status"] == "draft"), None)
        if not d:
            return {"error": "No draft to send."}
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", d["to"] or "", re.I):
            return {"error": f"I don't have an email address for '{d['to']}'. Tell me the address."}
        self.pending_send = d["id"]
        return {"waiting_for_confirmation": True, "to": d["to"], "subject": d["subject"],
                "say": "Ask the user to say 'yes, send it' to confirm, or 'cancel'."}

    def confirm_send(self):
        """Called only by the controller after the user says 'yes, send it'. The model can't call this."""
        did, self.pending_send = self.pending_send, None
        drafts = _load("drafts.json", [])
        d = next((x for x in drafts if x["id"] == did), None)
        if not d:
            return {"error": "Nothing is waiting to be sent."}
        user, pw = secret("email"), secret("app_password")
        if not (user and pw):
            return {"error": "Mail is not connected. Run setup_personal.py once."}
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = user, d["to"], d["subject"]
        msg.set_content(d["body"])
        host = secret("smtp_host") or "smtp.gmail.com"
        with smtplib.SMTP_SSL(host, 465, context=ssl.create_default_context()) as s:
            s.login(user, pw)
            s.send_message(msg)
        d["status"], d["sent"] = "sent", datetime.now().isoformat(timespec="minutes")
        _save("drafts.json", drafts)
        return {"sent": True, "to": d["to"], "subject": d["subject"]}

    def _push_gmail_draft(self, d):
        """Also put the draft in Gmail's Drafts folder, so you can finish it on your phone."""
        if not self.accounts()["mail"] or "@" not in (d["to"] or ""):
            return
        try:
            m = self._imap()
            msg = EmailMessage()
            msg["From"], msg["To"], msg["Subject"] = secret("email"), d["to"], d["subject"]
            msg.set_content(d["body"])
            box = "[Gmail]/Drafts" if "gmail" in (secret("imap_host") or "imap.gmail.com") else "Drafts"
            m.append(f'"{box}"', "\\Draft", imaplib.Time2Internaldate(time.time()), msg.as_bytes())
            m.logout()
        except Exception as e:
            self.log(f"could not copy draft to Gmail: {e}")

    # ------------------------------------------------------------------ calendar + reminders
    def calendar(self, days=7):
        url = secret("ical_url")
        if not url:
            return {"error": "Calendar is not connected. Run setup_personal.py and paste your calendar's secret iCal address."}
        import icalendar
        import recurring_ical_events
        cal = icalendar.Calendar.from_ical(urllib.request.urlopen(url, timeout=30).read())
        start, end = datetime.now().astimezone(), datetime.now().astimezone() + timedelta(days=int(days))
        out = []
        for ev in recurring_ical_events.of(cal).between(start, end):
            s = ev.get("DTSTART").dt
            out.append({"when": s.strftime("%a %d %b, %I:%M %p") if hasattr(s, "hour") else s.strftime("%a %d %b (all day)"),
                        "title": str(ev.get("SUMMARY", "")), "where": str(ev.get("LOCATION", ""))[:80],
                        "_sort": s.isoformat() if hasattr(s, "isoformat") else str(s)})
        out.sort(key=lambda e: e["_sort"])
        return {"events": [{k: v for k, v in e.items() if k != "_sort"} for e in out[:15]]}

    def add_reminder(self, when, what, source="you", ics=False):
        w = when.lower()
        evening = re.search(r"\b(tonight|evening)\b", w)
        w = re.sub(r"\btonight\b", "today", w).replace("this evening", "today")
        if evening and not re.search(r"\b(am|pm)\b|\d:\d", w):
            w = re.sub(r"\bat (\d{1,2})\b", r"at \1 pm", w)
        dt = dateparser.parse(w, settings={"PREFER_DATES_FROM": "future", "RETURN_AS_TIMEZONE_AWARE": False})
        if not dt:
            return {"error": f"I couldn't understand the time '{when}'. Try 'tomorrow at 10 am' or '18 December 3 pm'."}
        if dt < datetime.now() + timedelta(seconds=30):
            return {"error": f"'{when}' is already past ({dt:%a %d %b, %I:%M %p}). Give a future time."}
        rem = _load("reminders.json", [])
        if any(r["what"] == what and r["when"][:16] == dt.isoformat()[:16] for r in rem):
            return {"new": False, "when": dt.strftime("%a %d %b, %I:%M %p"), "what": what}
        r = {"id": uuid.uuid4().hex[:6], "when": dt.isoformat(), "what": what, "source": source, "done": False,
             "warned": False}
        rem.append(r)
        rem.sort(key=lambda x: x["when"])
        _save("reminders.json", rem)
        if ics:
            self._ics(dt, what)
        return {"new": True, "when": dt.strftime("%a %d %b, %I:%M %p"), "what": what}

    def _ics(self, dt, what):
        """Open a calendar file: macOS asks to add it to your calendar (which can sync to Google Calendar)."""
        p = DATA / f"event-{_slug(what)}.ics"
        stamp = lambda d: d.strftime("%Y%m%dT%H%M%S")
        p.write_text("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Nova//EN\r\nBEGIN:VEVENT\r\n"
                     f"UID:{uuid.uuid4()}\r\nDTSTAMP:{stamp(datetime.now())}\r\nDTSTART:{stamp(dt)}\r\n"
                     f"DTEND:{stamp(dt + timedelta(hours=1))}\r\nSUMMARY:{what[:120]}\r\n"
                     "BEGIN:VALARM\r\nTRIGGER:-PT60M\r\nACTION:DISPLAY\r\nDESCRIPTION:Reminder\r\nEND:VALARM\r\n"
                     "END:VEVENT\r\nEND:VCALENDAR\r\n")
        from system import open_file
        open_file(p)

    def reminders(self, include_done=False):
        now = datetime.now().isoformat()
        return [r for r in _load("reminders.json", []) if include_done or (not r["done"] and r["when"] >= now[:10])]

    def due(self):
        """Reminders due now (and a heads-up 30 minutes before interviews). Called by the clock every few seconds."""
        rem, now, out, changed = _load("reminders.json", []), datetime.now(), [], False
        for r in rem:
            if r["done"]:
                continue
            t = datetime.fromisoformat(r["when"])
            if not r.get("warned") and "interview" in r["what"].lower() and timedelta(0) < t - now <= timedelta(minutes=30):
                r["warned"], changed = True, True
                out.append(("soon", r))
            if t <= now:
                r["done"], changed = True, True
                out.append(("now", r))
        if changed:
            _save("reminders.json", rem)
        return out

    # ------------------------------------------------------------------ jobs
    SITES = {
        "linkedin": ("LinkedIn", lambda q, l: "https://www.linkedin.com/jobs/search/?" + urllib.parse.urlencode(
            {"keywords": q, "location": l or "India", "f_E": "1,2", "f_TPR": "r604800"})),
        "naukri": ("Naukri", lambda q, l: f"https://www.naukri.com/{_slug(q)}-jobs" + (f"-in-{_slug(l)}" if l else "") + "?experience=0"),
        "indeed": ("Indeed", lambda q, l: "https://in.indeed.com/jobs?" + urllib.parse.urlencode({"q": q, "l": l, "fromage": 7})),
        "foundit": ("Foundit", lambda q, l: "https://www.foundit.in/srp/results?" + urllib.parse.urlencode(
            {"query": q, "locations": l, "experienceRanges": "0~1"})),
        "internshala": ("Internshala", lambda q, l: f"https://internshala.com/jobs/{_slug(q)}-jobs" + (f"-in-{_slug(l)}" if l else "") + "/"),
        "wellfound": ("Wellfound", lambda q, l: f"https://wellfound.com/role/l/{_slug(q)}/{_slug(l or 'india')}"),
        "google": ("Google Jobs", lambda q, l: "https://www.google.com/search?" + urllib.parse.urlencode(
            {"q": f"{q} jobs {l or 'India'} fresher", "ibp": "htl;jobs"})),
    }

    def job_links(self, role, location="", sites=None):
        keys = [s for s in (sites or ["linkedin", "naukri", "indeed", "foundit", "google"]) if s in self.SITES]
        return [{"site": self.SITES[k][0], "url": self.SITES[k][1](role, location)} for k in keys]

    def open_job_sites(self, role, location="", sites=None):
        links = self.job_links(role, location, sites)
        from system import open_url
        for l in links:
            open_url(l["url"])
        return links

    def search_jobs(self, role, location=""):
        """Listings from free public job boards (mostly remote roles open to India)."""
        get = lambda u: json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "nova-jobs/1.0"}), timeout=20).read())
        words = [w for w in re.findall(r"[a-z]+", role.lower()) if len(w) > 2]
        need = len(words) if len(words) <= 2 else len(words) - 1
        match = lambda t: sum(w in t.lower() for w in words) >= max(1, need)
        jobs = []
        try:
            for j in get("https://himalayas.app/jobs/api/search?" + urllib.parse.urlencode({"q": role, "limit": 20})).get("jobs", []):
                where = ", ".join(j.get("locationRestrictions") or []) or "Remote, worldwide"
                jobs.append({"title": j["title"], "company": j.get("companyName", ""), "where": where,
                             "level": ", ".join(j.get("seniority") or []) if isinstance(j.get("seniority"), list) else (j.get("seniority") or ""),
                             "url": j.get("applicationLink") or f"https://himalayas.app/companies/{j.get('companySlug', '')}/jobs",
                             "from": "Himalayas"})
        except Exception as e:
            self.log(f"Himalayas failed: {e}")
        try:
            for j in get("https://jobicy.com/api/v2/remote-jobs?" + urllib.parse.urlencode({"count": 20, "tag": role})).get("jobs", []):
                jobs.append({"title": j.get("jobTitle", ""), "company": j.get("companyName", ""), "where": j.get("jobGeo", "Remote"),
                             "level": j.get("jobLevel", ""), "url": j.get("url", ""), "from": "Jobicy"})
        except Exception as e:
            self.log(f"Jobicy failed: {e}")
        try:
            for j in get("https://remotive.com/api/remote-jobs?" + urllib.parse.urlencode({"search": role, "limit": 20})).get("jobs", []):
                jobs.append({"title": j["title"], "company": j.get("company_name", ""), "where": j.get("candidate_required_location", ""),
                             "level": j.get("job_type", ""), "url": j["url"], "from": "Remotive"})
        except Exception as e:
            self.log(f"Remotive failed: {e}")
        seen, out = set(), []
        loc = location.lower()
        for j in jobs:
            key = (j["title"].lower(), j["company"].lower())
            if key in seen or not match(j["title"]):
                continue
            seen.add(key)
            j["fits_india"] = bool(re.search(r"india|asia|apac|worldwide|anywhere|global", j["where"], re.I) or (loc and loc in j["where"].lower()))
            out.append(j)
        out.sort(key=lambda j: (not j["fits_india"], not re.search(r"junior|entry|intern|graduate|associate", j["title"] + " " + j["level"], re.I)))
        self.jobs = out[:15]
        _save("jobs.json", {"role": role, "location": location, "at": datetime.now().isoformat(timespec="minutes"),
                            "jobs": self.jobs, "links": self.job_links(role, location)})
        return self.jobs

    # ------------------------------------------------------------------ career documents
    def _role_facts(self, role):
        try:
            roles = json.loads(ROLES.read_text())["roles"]
            r = next((x for x in roles if role.lower() in [a.lower() for a in x["aliases"]] + [x["role"].lower()]), None)
            if r:
                return (f"Known facts for {r['role']}: core skills {', '.join(r['core_skills'])}; "
                        f"nice to have {', '.join(r.get('nice_skills', []))}; portfolio project idea: {r.get('project', '')}.")
        except Exception:
            pass
        return ""

    def _save_doc(self, kind, title, text):
        name = f"{datetime.now():%Y%m%d}-{kind}-{_slug(title)}.md"
        (DATA / "docs" / name).write_text(f"# {title}\n\n_{kind.title()} by Nova, {datetime.now():%d %b %Y}_\n\n{text}\n")
        return name

    def prep_plan(self, role, days=0, company="", interview_date="", extra=""):
        when = ""
        days = int(days or 0)
        if interview_date:
            dt = dateparser.parse(interview_date, settings={"PREFER_DATES_FROM": "future"})
            if dt:
                days = days or max(1, min(60, (dt.date() - datetime.now().date()).days))   # days the user asked for win
                when = f" The interview is on {dt:%A %d %B %Y}."
        days = days or 14
        text = self.write(
            f"Write a {days}-day interview preparation plan for a fresh M.Sc. Data Science graduate in India applying for "
            f"{role}{' at ' + company if company else ''}.{when} {self._role_facts(role)} {extra}\n"
            "Markdown. Sections: 1) What this interview usually tests (rounds and skills). 2) Day-by-day plan as a table "
            "(Day | Focus | Do this | Done when). Group days if more than 14. 3) Top 12 likely questions, mixing technical, "
            "project and HR, each with a one-line hint. 4) Free resources (name them; do not invent URLs). "
            "5) Day-before checklist. Practical and specific, no filler.", max_tokens=3500)
        return {"file": self._save_doc("prep-plan", f"{role} interview prep{' - ' + company if company else ''}", text),
                "days": days, "preview": text[:1500]}

    def career_note(self, topic, extra=""):
        text = self.write(f"Write clear career-guidance notes for a fresh M.Sc. Data Science graduate in India on: {topic}. "
                          f"{extra} Markdown with short sections and bullet points, practical steps, honest advice, "
                          "free resources by name (no invented URLs). About 400 words.", max_tokens=2000)
        return {"file": self._save_doc("notes", topic, text), "preview": text[:1500]}

    def docs(self):
        return sorted((p.name for p in (DATA / "docs").glob("*.md")), reverse=True)
