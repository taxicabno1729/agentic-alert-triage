"""Deterministic BM25 policy retrieval over the committed policy corpus."""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

TOKEN_RE = re.compile(r"[a-z0-9]+")
STOPWORDS = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is", "are"}


SUFFIXES = ("ations", "ation", "ating", "ated", "ates", "ate", "ing", "ed", "es", "s")


def _stem(token: str) -> str:
    """Tiny suffix stripper so 'escalate'/'escalated'/'escalation' match."""
    for suffix in SUFFIXES:
        if len(token) - len(suffix) >= 3 and token.endswith(suffix):
            return token[: -len(suffix)]
    return token


def tokenize(text: str) -> list[str]:
    return [
        _stem(t) for t in TOKEN_RE.findall(text.lower()) if t not in STOPWORDS
    ]


class PolicyRetriever:
    """Okapi BM25 (k1=1.5, b=0.75) over chunk title + text."""

    def __init__(self, chunks: list[dict], k1: float = 1.5, b: float = 0.75):
        self.chunks = chunks
        self.k1 = k1
        self.b = b
        self.docs = [tokenize(c["title"] + " " + c["text"]) for c in chunks]
        self.avgdl = sum(len(d) for d in self.docs) / max(len(self.docs), 1)
        df: Counter = Counter()
        for d in self.docs:
            df.update(set(d))
        n = len(self.docs)
        self.idf = {
            t: math.log((n - f + 0.5) / (f + 0.5) + 1.0) for t, f in df.items()
        }
        self.tfs = [Counter(d) for d in self.docs]

    @classmethod
    def from_file(cls, path: Path) -> "PolicyRetriever":
        chunks = json.loads(Path(path).read_text())
        return cls(chunks)

    def search(self, query: str, k: int = 4) -> list[dict]:
        qtf = Counter(tokenize(query))  # query-term frequency = planner emphasis
        scored = []
        for i, chunk in enumerate(self.chunks):
            tf = self.tfs[i]
            dl = len(self.docs[i])
            score = 0.0
            for t, mult in qtf.items():
                f = tf.get(t, 0)
                if f == 0:
                    continue
                score += mult * self.idf.get(t, 0.0) * (
                    f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
                )
            scored.append((score, chunk["id"], i, chunk))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [
            {
                "id": c["id"], "title": c["title"], "score": round(float(s), 4),
                "text": c["text"],
            }
            for s, _, _, c in scored[:k]
        ]
