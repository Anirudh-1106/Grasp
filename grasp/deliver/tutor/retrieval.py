"""Retrieval over the course's own material.

`CourseIndex` is an in-memory TF-IDF index (no external services). `PgVectorIndex` stores
chunks in PostgreSQL with pgvector; it needs an embedding function. The default
`hashing_embedder` is a local, deterministic 384-d embedding, so a deployment works with no
embedding API; swap in a stronger embedder when one is approved for the institution's data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

import numpy as np
from sklearn.feature_extraction.text import HashingVectorizer, TfidfVectorizer


@dataclass
class Chunk:
    doc_id: str
    text: str
    skill_id: str | None = None
    title: str = ""


def chunk_text(doc_id: str, text: str, skill_id: str | None = None, title: str = "", max_words: int = 120) -> list[Chunk]:
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks, buf = [], []
    for p in paras:
        words = p.split()
        if buf and len(buf) + len(words) > max_words:
            chunks.append(Chunk(doc_id, " ".join(buf), skill_id, title))
            buf = []
        buf += words
        while len(buf) > max_words:
            chunks.append(Chunk(doc_id, " ".join(buf[:max_words]), skill_id, title))
            buf = buf[max_words:]
    if buf:
        chunks.append(Chunk(doc_id, " ".join(buf), skill_id, title))
    return chunks


class CourseIndex:
    def __init__(self):
        self.chunks: list[Chunk] = []
        self._vec = None
        self._mat = None

    def add(self, doc_id: str, text: str, skill_id: str | None = None, title: str = "") -> int:
        new = chunk_text(doc_id, text, skill_id, title)
        self.chunks += new
        self._vec = None
        return len(new)

    def _build(self):
        self._vec = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words="english")
        self._mat = self._vec.fit_transform([c.text for c in self.chunks])

    def search(self, query: str, k: int = 3, skill_id: str | None = None) -> list[tuple[Chunk, float]]:
        if not self.chunks:
            return []
        if self._vec is None:
            self._build()
        sims = (self._mat @ self._vec.transform([query]).T).toarray().ravel()
        if skill_id is not None:   # prefer material tagged with the skill
            sims = sims + 0.15 * np.array([c.skill_id == skill_id for c in self.chunks])
        order = np.argsort(-sims)[:k]
        return [(self.chunks[i], float(sims[i])) for i in order if sims[i] > 0]


_HASHER = HashingVectorizer(n_features=384, alternate_sign=False, norm="l2", ngram_range=(1, 2))


def hashing_embedder(texts: list[str]) -> np.ndarray:
    return _HASHER.transform(texts).toarray().astype(np.float32)


class PgVectorIndex:
    """pgvector-backed index. Requires PostgreSQL with `CREATE EXTENSION vector`."""

    def __init__(self, dsn: str, embed: Callable[[list[str]], np.ndarray] = hashing_embedder, dim: int = 384,
                 table: str = "course_chunks"):
        import psycopg

        self.conn = psycopg.connect(dsn, autocommit=True)
        self.embed, self.dim, self.table = embed, dim, table
        with self.conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
            cur.execute(f"""CREATE TABLE IF NOT EXISTS {table} (
                id bigserial PRIMARY KEY, course_id text, doc_id text, skill_id text, title text,
                text text, embedding vector({dim}))""")

    def add(self, course_id: str, doc_id: str, text: str, skill_id: str | None = None, title: str = "") -> int:
        chunks = chunk_text(doc_id, text, skill_id, title)
        vecs = self.embed([c.text for c in chunks])
        with self.conn.cursor() as cur:
            for c, v in zip(chunks, vecs):
                cur.execute(f"INSERT INTO {self.table} (course_id, doc_id, skill_id, title, text, embedding) "
                            "VALUES (%s, %s, %s, %s, %s, %s::vector)",
                            (course_id, c.doc_id, c.skill_id, c.title, c.text, str(list(map(float, v)))))
        return len(chunks)

    def search(self, course_id: str, query: str, k: int = 3) -> list[tuple[Chunk, float]]:
        q = str(list(map(float, self.embed([query])[0])))
        with self.conn.cursor() as cur:
            cur.execute(f"SELECT doc_id, text, skill_id, title, 1 - (embedding <=> %s::vector) AS sim "
                        f"FROM {self.table} WHERE course_id = %s ORDER BY embedding <=> %s::vector LIMIT %s",
                        (q, course_id, q, k))
            return [(Chunk(r[0], r[1], r[2], r[3]), float(r[4])) for r in cur.fetchall()]
