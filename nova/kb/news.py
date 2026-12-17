"""Daily AI-agent news for Nova, from free public feeds (no API keys):

  - arXiv: newest research papers about LLM agents
  - Hacker News: most discussed stories about AI agents, MCP and agentic AI
  - GitHub: new releases of the major agent frameworks
  - Hugging Face blog: posts about agents

Nova runs this at start-up when the news is more than 12 hours old, and every 12 hours while it runs.
Run by hand:  .venv/bin/python kb/news.py
"""
import json
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

OUT = Path(__file__).parent / "index"
FILE, VECS = OUT / "news.jsonl", OUT / "news_vectors.npy"
KEEP_DAYS = 30
RELEVANT = re.compile(r"\b(agents?|agentic|mcp|model context protocol|tool[- ]?(use|calling)|function calling|"
                      r"multi-agent|autonomous|copilot|claude code|codex|langgraph|crewai|autogen|a2a)\b", re.I)
UA = {"User-Agent": "nova-news/1.0 (seminar assistant)"}
FRAMEWORKS = ["langchain-ai/langgraph", "crewAIInc/crewAI", "microsoft/autogen", "openai/openai-agents-python",
              "huggingface/smolagents", "google/adk-python", "pydantic/pydantic-ai", "modelcontextprotocol/python-sdk",
              "run-llama/llama_index", "microsoft/agent-framework"]


def get(url, timeout=30):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read()


def arxiv():
    q = '(cat:cs.AI OR cat:cs.CL OR cat:cs.MA) AND (ti:agent OR ti:agents OR ti:agentic OR abs:"LLM agents")'
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode(
        {"search_query": q, "sortBy": "submittedDate", "sortOrder": "descending", "max_results": 40})
    ns = {"a": "http://www.w3.org/2005/Atom"}
    out = []
    for e in ET.fromstring(get(url, 60)).findall("a:entry", ns):
        out.append({"kind": "research paper", "source": "arXiv", "date": e.find("a:published", ns).text[:10],
                    "title": re.sub(r"\s+", " ", e.find("a:title", ns).text).strip(),
                    "summary": re.sub(r"\s+", " ", e.find("a:summary", ns).text).strip()[:600],
                    "url": e.find("a:id", ns).text})
    return out


def hacker_news():
    since = int(time.time() - 7 * 86400)
    out, seen = [], set()
    for q in ["AI agent", "AI agents", "agentic", "MCP", "LLM agent", "Claude Code", "coding agent"]:
        url = "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode(
            {"query": q, "tags": "story", "numericFilters": f"created_at_i>{since},points>40", "hitsPerPage": 15})
        for h in json.loads(get(url))["hits"]:
            if h["objectID"] in seen or not RELEVANT.search(h["title"]):
                continue
            seen.add(h["objectID"])
            out.append({"kind": "discussion", "source": "Hacker News", "date": h["created_at"][:10], "title": h["title"],
                        "summary": f"{h.get('points', 0)} points, {h.get('num_comments', 0)} comments on Hacker News.",
                        "url": h.get("url") or f"https://news.ycombinator.com/item?id={h['objectID']}",
                        "score": h.get("points", 0)})
    return out


def github_releases():
    out = []
    cutoff = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat()
    for repo in FRAMEWORKS:
        try:
            for r in json.loads(get(f"https://api.github.com/repos/{repo}/releases?per_page=3")):
                if r.get("draft") or (r.get("published_at") or "") < cutoff:
                    continue
                body = re.sub(r"\s+", " ", re.sub(r"[#*`>]|\[([^\]]*)\]\([^)]*\)", r"\1", r.get("body") or ""))
                out.append({"kind": "framework release", "source": "GitHub", "date": r["published_at"][:10],
                            "title": f"{repo.split('/')[1]} {r['tag_name']} released",
                            "summary": body[:500], "url": r["html_url"]})
        except Exception:
            continue
    return out


def hf_blog():
    out = []
    root = ET.fromstring(get("https://huggingface.co/blog/feed.xml"))
    for it in root.iter("item"):
        title = it.findtext("title") or ""
        desc = re.sub(r"<[^>]+>", " ", it.findtext("description") or "")
        if not re.search(r"agent|agentic|tool|mcp", title + " " + desc, re.I):
            continue
        try:
            date = datetime.strptime(it.findtext("pubDate")[:25].strip(), "%a, %d %b %Y %H:%M:%S").strftime("%Y-%m-%d")
        except Exception:
            date = time.strftime("%Y-%m-%d")
        out.append({"kind": "blog post", "source": "Hugging Face blog", "date": date, "title": title,
                    "summary": re.sub(r"\s+", " ", desc).strip()[:500], "url": it.findtext("link")})
    return out


def update(force=False, log=print):
    OUT.mkdir(exist_ok=True)
    if not force and FILE.exists() and time.time() - FILE.stat().st_mtime < 12 * 3600:
        return False
    old = [json.loads(l) for l in FILE.read_text().splitlines()] if FILE.exists() else []
    items, report = {}, []
    for name, fn in [("arXiv", arxiv), ("Hacker News", hacker_news), ("GitHub releases", github_releases), ("Hugging Face blog", hf_blog)]:
        try:
            got = fn()
            report.append(f"{name} {len(got)}")
            for it in got:
                items[it["url"]] = it
        except Exception as e:
            report.append(f"{name} failed ({type(e).__name__})")
    for it in old:                                       # keep older items for 30 days
        if it["kind"] != "discussion" or RELEVANT.search(it["title"]):
            items.setdefault(it["url"], it)
    cutoff = (datetime.now() - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    news = sorted((i for i in items.values() if i["date"] >= cutoff), key=lambda i: i["date"], reverse=True)
    import ollama
    r = ollama.embed(model="nomic-embed-text", input=[f"search_document: {n['title']}. {n['summary']}" for n in news] or ["x"])
    v = np.asarray(r.embeddings, dtype=np.float32)
    v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-9
    np.save(VECS, v[:len(news)].astype(np.float16))
    FILE.write_text("".join(json.dumps(n, ensure_ascii=False) + "\n" for n in news))
    log(f"news updated: {len(news)} items ({', '.join(report)})")
    return True


if __name__ == "__main__":
    update(force=True)
