"""The audience door: the only part of Nova that phones can reach (over the tunnel or the Wi-Fi).

It serves exactly five things:
    GET  /               -> redirect to /ask
    GET  /ask            -> the phone page
    GET  /api/live       -> the question Nova has open right now (if any)
    POST /api/live/answer-> answer that question
    POST /api/ask        -> send a question for the Q&A queue (taken only when the presenter says so)
    GET  /api/notes      -> the answers Nova has given in public so far (no names, nothing personal)
    GET  /notes.pdf      -> the same, as a downloadable PDF
    GET/POST /api/card, GET /card.pdf -> make your career card and download it (only your own, by the page's id)
Everything else (stage, controls, slides, desk, state, Nova's commands) does not exist on this server.

Protection, so a room of phones can't disturb Nova or the talk:
- request bodies capped at 2 KB; only JSON accepted for POSTs
- per-phone limits (by the page's anonymous id): an answer at most every 0.7 s, a question every 30 s
- per-network and overall request caps (generous, because a whole campus shares one public IP)
- answers only count for the question Nova has open; questions just wait in a queue; nothing here makes Nova speak
- no-store, no-sniff, no-framing headers
"""
import collections
import re
import threading
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response

HERE = Path(__file__).parent


class Limiter:
    """Sliding-window counters: allow(key, limit, seconds)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.hits = collections.defaultdict(collections.deque)

    def allow(self, key, limit, seconds):
        now = time.time()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > seconds:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            if len(self.hits) > 20000:              # forget old keys so memory stays small
                for k in [k for k, v in self.hits.items() if not v or now - v[-1] > 120][:10000]:
                    self.hits.pop(k, None)
            return True


def build_audience_app(ctl, state, log=print):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    lim = Limiter()
    blocked = collections.Counter()

    def network(req: Request):
        # behind the Cloudflare tunnel every request arrives from localhost; the real address is in this header
        return req.headers.get("cf-connecting-ip") or (req.client.host if req.client else "?")

    @app.middleware("http")
    async def guard(req: Request, call_next):
        net = network(req)
        if not lim.allow("all", 3000, 10) or not lim.allow("net:" + net, 1500, 10):
            blocked["rate"] += 1
            return JSONResponse({"detail": "Too many requests. Wait a moment."}, status_code=429)
        if req.method == "POST":
            if int(req.headers.get("content-length") or 0) > 2048:
                return JSONResponse({"detail": "Too large."}, status_code=413)
            if "application/json" not in (req.headers.get("content-type") or ""):
                return JSONResponse({"detail": "JSON only."}, status_code=415)
        resp = await call_next(req)
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        return resp

    async def body(req):
        try:
            b = await req.json()
            return b if isinstance(b, dict) else {}
        except Exception:
            raise HTTPException(400, "Bad request.")

    def phone_id(b, req):
        cid = re.sub(r"[^A-Za-z0-9]", "", str(b.get("cid", "")))[:40]
        return cid or "net:" + network(req)

    @app.get("/")
    def root():
        return RedirectResponse("/ask")

    @app.get("/ask")
    def ask_page():
        return FileResponse(HERE / "static" / "ask.html")

    @app.get("/api/live")
    def live_question():
        return {**ctl.live.public(), "notes": len(ctl.notes.items), "cards": ctl.cards.open}   # phones fetch the notes only when this changes

    @app.post("/api/live/answer")
    async def live_answer(req: Request):
        b = await body(req)
        cid = phone_id(b, req)
        if not lim.allow("ans:" + cid, 1, 0.7):
            raise HTTPException(429, "Slow down a little.")
        try:
            qid = int(b.get("id", 0))
        except (TypeError, ValueError):
            raise HTTPException(400, "Bad request.")
        ok, msg = ctl.live.answer(cid, qid, b.get("answer", ""))
        if not ok:
            raise HTTPException(400, msg)
        return {"ok": True}

    @app.post("/api/ask")
    async def ask(req: Request):
        b = await body(req)
        cid = phone_id(b, req)
        q = re.sub(r"\s+", " ", str(b.get("question", ""))).strip()[:220]
        name = re.sub(r"[^A-Za-z .'-]", "", str(b.get("name", ""))).strip()[:20].split(" ")[0].title()
        if len(q) < 5:
            raise HTTPException(400, "Please type a full question.")
        from live import BLOCK
        if BLOCK.search(q) or BLOCK.search(name):
            raise HTTPException(400, "Let's keep it friendly.")
        if not lim.allow("ask:" + cid, 1, 30):
            raise HTTPException(429, "One question every 30 seconds, please.")
        waiting = sum(x["status"] == "waiting" for x in state.audience)
        if waiting >= 60:
            raise HTTPException(429, "The question queue is full right now.")
        state.audience.append({"id": len(state.audience) + 1, "name": name, "question": q, "status": "waiting", "at": time.time()})
        state.log(f"❓ audience: {q[:60]}")
        return {"ok": True, "position": waiting + 1}

    @app.get("/api/card")
    def my_card(cid: str = ""):
        cid = re.sub(r"[^A-Za-z0-9]", "", cid)[:40]
        return {"open": ctl.cards.open, "card": ctl.cards.get(cid) if cid else None}

    @app.post("/api/card")
    async def make_card(req: Request):
        b = await body(req)
        cid = re.sub(r"[^A-Za-z0-9]", "", str(b.get("cid", "")))[:40]
        if not ctl.cards.open:
            raise HTTPException(400, "Card making is closed right now.")
        if len(cid) < 8:
            raise HTTPException(400, "Reload the page and try again.")
        name = re.sub(r"[^A-Za-z .'-]", "", str(b.get("name", ""))).strip()[:20].split(" ")[0].title()
        role = re.sub(r"\s+", " ", str(b.get("role", ""))).strip()[:40]
        skills = [re.sub(r"\s+", " ", str(x)).strip()[:30] for x in (b.get("skills") or [])][:3]
        skills = [x for x in skills if x]
        from live import BLOCK
        if not name or len(role) < 2:
            raise HTTPException(400, "Add your first name and a dream role.")
        if BLOCK.search(" ".join([name, role, *skills])):
            raise HTTPException(400, "Let's keep it friendly.")
        if not lim.allow("card:" + cid, 1, 10):
            raise HTTPException(429, "One card every 10 seconds, please.")
        return {"ok": True, "card": ctl.cards.add(cid, name, role, skills)}

    @app.get("/card.pdf")
    def my_card_pdf(req: Request, cid: str = ""):
        card = ctl.cards.get(re.sub(r"[^A-Za-z0-9]", "", cid)[:40])
        if not card:
            raise HTTPException(404, "Make your card first.")
        if not lim.allow("pdf:" + network(req), 300, 60):
            raise HTTPException(429, "Too many downloads right now. Try again in a minute.")
        from cards import card_pdf
        safe = re.sub(r"[^A-Za-z]", "", card["name"]) or "my"
        return Response(card_pdf(card, ctl.cfg), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{safe}-career-card.pdf"'})

    @app.get("/api/notes")
    def notes():
        return ctl.notes.public()

    @app.get("/notes.pdf")
    def notes_pdf(req: Request):
        if not lim.allow("pdf:" + network(req), 300, 60):   # a PDF costs a little CPU; cached until the notes change
            raise HTTPException(429, "Too many downloads right now. Try again in a minute.")
        try:
            data = ctl.notes.pdf()
        except Exception as e:
            log(f"notes PDF failed: {e}")
            raise HTTPException(500, "The PDF couldn't be made right now.")
        stamp = time.strftime("%Y-%m-%d")
        return Response(data, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="Nova-session-notes-{stamp}.pdf"'})

    @app.exception_handler(404)
    async def not_here(req, exc):
        return JSONResponse({"detail": "Not found."}, status_code=404)

    app.state.blocked = blocked
    return app
