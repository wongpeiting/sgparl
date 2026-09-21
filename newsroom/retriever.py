import threading
from dataclasses import dataclass

from newsroom import schema
from newsroom.embeddings import Embedder, serialize


@dataclass
class Candidate:
    speech_id: str
    text: str
    speaker: str
    date: str
    party: str
    gender: str
    official_link: str
    source: str
    status: str


_HYDRATE_COLS = ("speech_id, text, speaker, date, party, gender, "
                 "official_link, source, status")


def _fts_query(query: str) -> str:
    # OR the terms so any word can match; quote to neutralise FTS syntax chars.
    terms = [t for t in query.replace('"', " ").split() if t]
    return " OR ".join(f'"{t}"' for t in terms) if terms else '""'


class Retriever:
    def __init__(self, db_path: str, embedder: Embedder):
        self.conn = schema.connect(db_path)
        self.embedder = embedder
        self._lock = threading.Lock()
        idx_provider = schema.get_meta(self.conn, "embed_provider")
        idx_dim = schema.get_meta(self.conn, "embed_dim")
        if idx_provider is not None and (
            idx_provider != embedder.provider
            or (idx_dim is not None and int(idx_dim) != embedder.dim)
        ):
            raise ValueError(
                f"index built with {idx_provider}/{idx_dim} but serving with "
                f"{embedder.provider}/{embedder.dim}")

    def _keyword_ids(self, query: str, limit: int) -> list[str]:
        try:
            rows = self.conn.execute(
                "SELECT speech_id FROM passages_fts "
                "WHERE passages_fts MATCH ? ORDER BY rank LIMIT ?",
                (_fts_query(query), limit),
            ).fetchall()
        except Exception:
            return []
        return [r[0] for r in rows]

    def _vector_ids(self, query: str, limit: int) -> list[str]:
        try:
            vec = self.embedder.embed([query])[0]
            rows = self.conn.execute(
                "SELECT speech_id FROM passages_vec "
                "WHERE embedding MATCH ? AND k = ? ORDER BY distance",
                (serialize(vec), limit),
            ).fetchall()
        except Exception:
            return []
        return [r[0] for r in rows]

    def _hydrate(self, sid: str) -> Candidate:
        row = self.conn.execute(
            f"SELECT {_HYDRATE_COLS} FROM passages WHERE speech_id = ?", (sid,)
        ).fetchone()
        return Candidate(*[c if c is not None else "" for c in row])

    def search(self, query: str, top_n: int = 6) -> list[Candidate]:
        with self._lock:
            ordered: list[str] = []
            for sid in self._keyword_ids(query, top_n) + self._vector_ids(query, top_n):
                if sid not in ordered:
                    ordered.append(sid)
            return [self._hydrate(sid) for sid in ordered[:top_n]]
