"""
rag/search.py — find the right piece of Nokto's knowledge for a question.

LESSON: RAG = Retrieval-Augmented Generation.
The LLM doesn't "know" Nokto. So before it answers, we RETRIEVE the few
paragraphs of our own docs that match the question and hand them to it. The
model then answers from that text instead of making things up.

Three steps:
  1. Chunk:    split each knowledge file at its "## " headings, one chunk per section.
  2. Index:    turn every chunk into something searchable.
  3. Retrieve: score every chunk against the question, return the top few.

LESSON: Start with BM25, not embeddings.
BM25 is the classic keyword-ranking formula search engines used for decades.
It rewards chunks that contain the question's rarer words, and doesn't let long
chunks win just by being long. For ~20 chunks of our own writing it is fast,
free, needs no API key, and is fully testable offline. Embeddings (vectors that
match meaning, e.g. "cost" ~ "price") are the upgrade when the knowledge base
grows: same `search()` signature, different scorer. SYNONYMS below is a cheap
bridge until then.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.config import settings

STOPWORDS = set("""
a an and are as at be but by can do does for from how i if in is it its me my of on or our
so that the their them then there these this to us was we what when which who why will
with you your yours about any have has need want would could should just also into than
""".split())

# Tiny synonym map so common phrasings find the right section without embeddings.
SYNONYMS = {
    "cost": "price", "costs": "price", "charge": "price", "charges": "price", "rate": "price",
    "rates": "price", "pricing": "price", "fee": "price", "fees": "price", "budget": "price",
    "site": "website", "webpage": "website", "web": "website",
    "store": "ecommerce", "shop": "ecommerce", "shopify": "ecommerce", "online": "ecommerce",
    "logo": "branding", "brand": "branding",
    "phone": "mobile", "phones": "mobile",
    "long": "timeline", "time": "timeline", "days": "timeline", "weeks": "timeline",
    "pay": "payment", "advance": "payment", "upfront": "payment",
    "human": "person", "someone": "person", "real": "person",
    "located": "based", "location": "based", "address": "based", "office": "based", "where": "based",
    "tech": "technology", "technologies": "technology", "stack": "technology", "framework": "technology",
    "portfolio": "work", "examples": "work", "projects": "work", "clients": "work",
}


@dataclass(frozen=True)
class Chunk:
    source: str     # file name
    heading: str    # the "## " heading
    text: str       # heading + body
    title: str = "" # the file's "# " title, e.g. "Past work"

    def as_result(self, score: float) -> dict:
        return {"source": f"{self.source} > {self.heading}", "text": self.text, "score": round(score, 3)}


def tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    out = []
    for w in words:
        if w in STOPWORDS or len(w) < 2:
            continue
        w = SYNONYMS.get(w, w)
        if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):  # crude plural folding
            w = w[:-1]
        out.append(w)
    return out


def chunk_markdown(source: str, text: str) -> list[Chunk]:
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)  # drop editor notes
    chunks: list[Chunk] = []
    parts = re.split(r"^## +", text, flags=re.M)
    intro = parts[0].strip()
    title = intro.splitlines()[0].lstrip("# ").strip() if intro else ""
    body = "\n".join(intro.splitlines()[1:]).strip() if intro else ""
    if body:
        chunks.append(Chunk(source, title, f"{title}\n{body}", title))
    for part in parts[1:]:
        lines = part.strip().splitlines()
        heading, body = lines[0].strip(), "\n".join(lines[1:]).strip()
        if body:
            chunks.append(Chunk(source, heading, f"{heading}\n{body}", title))
    return chunks


class BM25Index:
    def __init__(self, chunks: list[Chunk], k1: float = 1.5, b: float = 0.75):
        self.chunks = chunks
        self.k1, self.b = k1, b
        # Headings count twice ("Ecommerce" is about ecommerce); the file title once
        # ("Past work" tells us every section in case-studies.md is past work).
        self.docs = [tokenize(c.heading) * 2 + tokenize(c.title) + tokenize(c.text) for c in chunks]
        self.tf = [Counter(d) for d in self.docs]
        self.avgdl = sum(len(d) for d in self.docs) / max(len(self.docs), 1)
        df = Counter(w for d in self.docs for w in set(d))
        n = len(self.docs)
        self.idf = {w: math.log(1 + (n - f + 0.5) / (f + 0.5)) for w, f in df.items()}

    def score(self, query: str, min_coverage: float = 0.5) -> list[tuple[float, Chunk]]:
        """BM25 score per chunk. A chunk must contain at least `min_coverage` of the
        question's distinct words, so one stray shared word ("match") doesn't count as an answer."""
        q = tokenize(query)
        distinct = set(q)
        scored = []
        for tf, doc, chunk in zip(self.tf, self.docs, self.chunks):
            if distinct and len(distinct & tf.keys()) / len(distinct) < min_coverage:
                continue
            s = 0.0
            for w in q:
                if w not in tf:
                    continue
                f = tf[w]
                s += self.idf[w] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * len(doc) / self.avgdl))
            if s > 0:
                scored.append((s, chunk))
        return sorted(scored, key=lambda x: -x[0])


def load_chunks(knowledge_dir: Path) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(knowledge_dir.glob("*.md")):
        chunks.extend(chunk_markdown(path.name, path.read_text(encoding="utf-8")))
    return chunks


@lru_cache(maxsize=4)
def get_index(knowledge_dir: str | None = None) -> BM25Index:
    return BM25Index(load_chunks(Path(knowledge_dir) if knowledge_dir else settings.knowledge_dir))


def search(query: str, k: int = 3, knowledge_dir: str | None = None) -> list[dict]:
    """Top-k chunks for the query. Empty list = the knowledge base doesn't cover it."""
    return [chunk.as_result(s) for s, chunk in get_index(knowledge_dir).score(query)[:k]]
