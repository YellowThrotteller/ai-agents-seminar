"""Search Nova's knowledge library and the daily news, by meaning (embeddings) plus keywords."""
import json
import re
import threading
import time
from pathlib import Path

import numpy as np
import ollama

INDEX = Path(__file__).parent / "kb" / "index"
EMBED_MODEL = "nomic-embed-text"


class Knowledge:
    def __init__(self, log=print):
        self.log = log
        self.lock = threading.Lock()
        self.chunks, self.vecs, self.news, self.news_vecs = [], None, [], None
        self.reload()

    def reload(self):
        with self.lock:
            if (INDEX / "chunks.jsonl").exists() and (INDEX / "vectors.npy").exists():
                self.chunks = [json.loads(l) for l in (INDEX / "chunks.jsonl").read_text().splitlines()]
                self.vecs = np.load(INDEX / "vectors.npy").astype(np.float32)
            if (INDEX / "news.jsonl").exists() and (INDEX / "news_vectors.npy").exists():
                self.news = [json.loads(l) for l in (INDEX / "news.jsonl").read_text().splitlines()]
                self.news_vecs = np.load(INDEX / "news_vectors.npy").astype(np.float32)
        self.log(f"knowledge: {len(self.chunks)} passages, {len(self.news)} news items")

    def _embed(self, q):
        v = np.asarray(ollama.embed(model=EMBED_MODEL, input=["search_query: " + q], keep_alive="3h").embeddings[0], dtype=np.float32)
        return v / (np.linalg.norm(v) + 1e-9)

    def search(self, query: str, k: int = 5):
        if self.vecs is None or not self.chunks:
            return []
        q = self._embed(query)
        sims = self.vecs @ q
        words = [w for w in re.findall(r"[a-z0-9]{3,}", query.lower())]
        top = np.argsort(-sims)[:40]
        scored = []
        for i in top:
            c = self.chunks[i]
            head = (c["title"] + " " + c["section"]).lower()
            bonus = 0.03 * sum(w in head for w in words)                 # title words matter
            scored.append((float(sims[i]) + bonus, i))
        scored.sort(reverse=True)
        out, per_doc, seen = [], {}, set()
        for s, i in scored:
            c = self.chunks[i]
            key = re.sub(r"\W+", "", c["text"][:300].lower())
            if key in seen or per_doc.get(c["url"], 0) >= 2:      # same text in another spec version, or too many from one page                            # variety: at most 2 passages per page
                continue
            per_doc[c["url"]] = per_doc.get(c["url"], 0) + 1
            seen.add(key)
            out.append({**c, "score": round(s, 3)})
            if len(out) == k:
                break
        return out

    def recent_news(self, topic: str = "", days: int = 7, k: int = 8):
        if not self.news:
            return []
        cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))
        idx = [i for i, n in enumerate(self.news) if n["date"] >= cutoff]
        if topic and self.news_vecs is not None and idx:
            q = self._embed(topic)
            sims = self.news_vecs[idx] @ q
            idx = [idx[j] for j in np.argsort(-sims)[:k] if sims[j] > 0.45]
        else:
            # a balanced mix: releases, the most discussed, newest papers, blog posts
            by_kind = {}
            for i in idx:
                by_kind.setdefault(self.news[i]["kind"], []).append(i)
            if "discussion" in by_kind:
                by_kind["discussion"].sort(key=lambda i: -self.news[i].get("score", 0))
            idx = []
            while len(idx) < k and any(by_kind.values()):
                for kind in ["framework release", "discussion", "research paper", "blog post"]:
                    if by_kind.get(kind):
                        idx.append(by_kind[kind].pop(0))
        return [self.news[i] for i in idx[:k]]

    def stats(self):
        srcs = {}
        for c in self.chunks:
            srcs[c["source"]] = srcs.get(c["source"], 0) + 1
        return srcs
