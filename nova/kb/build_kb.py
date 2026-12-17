"""Build Nova's knowledge library from open-source docs on AI agents.

  1. Download only the documentation files of each source in sources.toml (git sparse checkout).
  2. Turn Markdown / MDX / notebooks into clean text, split by heading into ~1,500-character passages.
  3. Embed every passage with a local embedding model (Ollama nomic-embed-text) so Nova can search by meaning.

Run:  .venv/bin/python kb/build_kb.py            (about 10 minutes the first time; re-run to refresh)
      .venv/bin/python kb/build_kb.py --no-pull  (re-index what is already downloaded)
"""
import argparse
import json
import re
import subprocess
import sys
import time
import tomllib
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import ollama

KB = Path(__file__).parent
RAW, OUT = KB / "raw", KB / "index"
EMBED_MODEL = "nomic-embed-text"
TARGET, MAX_CHARS = 1500, 2400


# ---------------------------------------------------------------- 1. download
def git(d, *args, **kw):
    return subprocess.run(["git", "-C", str(d), *args], capture_output=True, text=True, **kw)


def pull(src):
    d = RAW / src["dir"]
    if not d.exists():
        subprocess.run(["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--no-checkout",
                        f"https://github.com/{src['repo']}.git", str(d)], check=True)
    else:
        git(d, "fetch", "-q", "--depth", "1", "origin", "HEAD")
        git(d, "reset", "-q", "--soft", "FETCH_HEAD")
    files = [f for f in git(d, "ls-tree", "-r", "--name-only", "HEAD").stdout.splitlines() if re.search(src["include"], f)]
    git(d, "sparse-checkout", "init", "--no-cone")
    git(d, "sparse-checkout", "set", "--no-cone", "--stdin", input="\n".join("/" + f for f in files))
    # fetch exactly these files in one batch, then write them out (respects the sparse list)
    blobs = git(d, "ls-tree", "-r", "HEAD", "--", *files[:2000]).stdout.split("\n") if files else []
    oids = [l.split()[2] for l in blobs if l.strip()]
    if oids:
        subprocess.run(["git", "-C", str(d), "-c", "fetch.negotiationAlgorithm=noop", "fetch", "-q", "origin",
                        "--no-tags", "--filter=blob:none", "--stdin"], input="\n".join(oids), text=True, capture_output=True)
    git(d, "read-tree", "-mu", "HEAD")
    return files


# ---------------------------------------------------------------- 2. clean text and split
def clean_md(text: str) -> str:
    text = re.sub(r"^---\n.*?\n---\n", "", text, flags=re.S)                     # front matter
    text = re.sub(r"^\s*(import|export) .*$", "", text, flags=re.M)              # MDX imports
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)                             # images
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)                         # links -> text

    def short_code(m):                                                          # keep code, but short
        lines = m.group(0).splitlines()
        return "\n".join(lines[:30] + (["    ..."] if len(lines) > 30 else []) + ([lines[-1]] if len(lines) > 30 else []))
    text = re.sub(r"```.*?```", short_code, text, flags=re.S)
    text = re.sub(r"</?[A-Z][\w.]*[^>]*>", "", text)                             # JSX components
    text = re.sub(r"<[^>\n]+>", "", text)                                       # html tags
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def notebook_text(raw: str) -> str:
    nb = json.loads(raw)
    parts = []
    for c in nb.get("cells", []):
        src = "".join(c.get("source", []))
        if c.get("cell_type") == "code":
            src = "```python\n" + "\n".join(src.splitlines()[:30]) + "\n```"
        parts.append(src)
    return "\n\n".join(parts)


def split(text: str, title: str):
    """Split on headings; pack sections into passages of ~TARGET characters, each tagged with its heading."""
    sections, head, buf = [], title, []
    for line in text.splitlines():
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        if m:
            if buf:
                sections.append((head, "\n".join(buf).strip()))
            head, buf = m.group(2).strip(), []
        else:
            buf.append(line)
    if buf:
        sections.append((head, "\n".join(buf).strip()))
    chunks, cur, cur_head = [], "", None
    for h, body in sections:
        if not body:
            continue
        while len(body) > MAX_CHARS:                                             # very long section: hard split
            cut = body.rfind("\n\n", 0, MAX_CHARS)
            cut = cut if cut > 400 else MAX_CHARS
            chunks.append((h, body[:cut]))
            body = body[cut:].strip()
        if cur and len(cur) + len(body) > TARGET:
            chunks.append((cur_head, cur))
            cur, cur_head = "", None
        cur = (cur + f"\n\n## {h}\n" + body) if cur else body
        cur_head = cur_head or h
    if cur:
        chunks.append((cur_head, cur))
    return [(h, c.strip()) for h, c in chunks if len(c.strip()) > 120]


def doc_title(text: str, path: str) -> str:
    m = re.search(r"^title:\s*['\"]?(.+?)['\"]?\s*$", text, re.M) or re.search(r"^#\s+(.+)$", text, re.M)
    if m:
        return re.sub(r"[*`]", "", m.group(1)).strip()
    name = Path(path).stem
    if name.lower() in ("readme", "index"):
        name = Path(path).parent.name
    return re.sub(r"[-_]+", " ", re.sub(r"^\d+[-_.]", "", name)).strip().title()


# ---------------------------------------------------------------- papers
def papers(lst):
    ids = [x.split("|")[0].strip() for x in lst]
    short = {x.split("|")[0].strip(): x.split("|")[1].strip() for x in lst}
    url = "https://export.arxiv.org/api/query?max_results=100&id_list=" + ",".join(ids)
    xml = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "nova-kb/1.0"}), timeout=60).read()
    ns = {"a": "http://www.w3.org/2005/Atom"}
    out = []
    for e in ET.fromstring(xml).findall("a:entry", ns):
        aid = re.sub(r"v\d+$", "", e.find("a:id", ns).text.rsplit("/", 1)[-1])
        title = re.sub(r"\s+", " ", e.find("a:title", ns).text).strip()
        abstract = re.sub(r"\s+", " ", e.find("a:summary", ns).text).strip()
        year = e.find("a:published", ns).text[:4]
        authors = [a.find("a:name", ns).text for a in e.findall("a:author", ns)]
        who = authors[0] + (" et al." if len(authors) > 1 else "")
        out.append({"source": f"the {short.get(aid, title)} paper", "title": title, "section": f"{who}, {year}",
                    "url": f"https://arxiv.org/abs/{aid}", "level": "advanced",
                    "text": f"Paper: {title} ({who}, {year}, arXiv {aid}).\nKnown as: {short.get(aid, '')}.\n\n{abstract}"})
    return out


# ---------------------------------------------------------------- 3. embed
def embed(texts, prefix, batch=32):
    vecs = []
    for i in range(0, len(texts), batch):
        r = ollama.embed(model=EMBED_MODEL, input=[prefix + t[:6000] for t in texts[i:i + batch]], keep_alive="10m")
        vecs.extend(r.embeddings)
        if i % (batch * 20) == 0:
            print(f"  embedded {i + len(texts[i:i + batch])}/{len(texts)}", flush=True)
    v = np.asarray(vecs, dtype=np.float32)
    v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-9
    return v.astype(np.float16)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-pull", action="store_true")
    a = ap.parse_args()
    cfg = tomllib.loads((KB / "sources.toml").read_text())
    RAW.mkdir(exist_ok=True)
    OUT.mkdir(exist_ok=True)
    chunks, summary = [], []
    for src in cfg["source"]:
        t = time.time()
        try:
            files = pull(src) if not a.no_pull else [f for f in git(RAW / src["dir"], "ls-tree", "-r", "--name-only", "HEAD").stdout.splitlines() if re.search(src["include"], f)]
        except Exception as e:
            print(f"!! {src['name']}: download failed ({e})"); continue
        n0 = len(chunks)
        for f in files:
            p = RAW / src["dir"] / f
            if not p.exists():
                continue
            raw = p.read_text(errors="ignore")
            try:
                text = clean_md(notebook_text(raw) if f.endswith(".ipynb") else raw)
            except Exception:
                continue
            title = doc_title(raw if not f.endswith(".ipynb") else text, f)
            for head, body in split(text, title):
                chunks.append({"source": src["name"], "title": title, "section": head or "",
                               "url": f"https://github.com/{src['repo']}/blob/HEAD/{f}", "level": src["level"], "text": body})
        summary.append(f"{src['name']}: {len(files)} files, {len(chunks) - n0} passages")
        print(f"✓ {summary[-1]} ({time.time() - t:.0f}s)", flush=True)
    try:
        ps = papers(cfg["papers"]["list"])
        chunks += ps
        summary.append(f"research papers: {len(ps)} abstracts")
        print(f"✓ {summary[-1]}")
    except Exception as e:
        print(f"!! papers failed: {e}")

    print(f"Embedding {len(chunks)} passages with {EMBED_MODEL}...", flush=True)
    t = time.time()
    vecs = embed([f"{c['title']} - {c['section']}\n{c['text']}" for c in chunks], "search_document: ")
    np.save(OUT / "vectors.npy", vecs)
    with (OUT / "chunks.jsonl").open("w") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    (OUT / "summary.txt").write_text(time.strftime("%Y-%m-%d %H:%M") + "\n" + "\n".join(summary) + "\n")
    print(f"Done: {len(chunks)} passages, embedded in {time.time() - t:.0f}s. Index in {OUT}")


if __name__ == "__main__":
    sys.exit(main())
