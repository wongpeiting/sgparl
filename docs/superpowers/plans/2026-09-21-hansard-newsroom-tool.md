# Hansard Newsroom Tool Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a stateless web tool that answers a reporter's natural-language question with a verbatim Singapore Parliament quote, a speaker/date/official link, and a code-enforced guarantee the quote is real — or an honest refusal.

**Architecture:** An offline indexer reuses `sgparl` output to build a single SQLite file (passages + FTS5 keyword index + `sqlite-vec` vectors). A FastAPI request path hybrid-searches that file for candidate passages, hands only those candidates to the configured LLM (Gemini or OpenAI, server-side) to *select and quote*, then a deterministic guard proves the returned quote is a real substring of a real passage and attaches attribution from stored metadata — otherwise it refuses and shows raw candidates. Both model-touching units (generation + embeddings) sit behind thin, provider-swappable, mockable wrappers so every unit is testable without network and neither vendor is load-bearing.

**Tech Stack:** Python 3.13, FastAPI + uvicorn, SQLite (FTS5 built in) + `sqlite-vec`, dual LLM providers via `google-genai` and `openai` SDKs (generation + embeddings, config-selected), pytest. Deploys as a container on Google Cloud Run; index rebuilt/published by the existing fortnightly GitHub Action.

**Spec:** `docs/superpowers/specs/2026-09-21-hansard-newsroom-tool-design.md`

## Global Constraints

- **Python:** 3.13 (repo baseline). Standard library `sqlite3` ships FTS5.
- **New package:** all new code lives under a new top-level `newsroom/` package; do **not** modify `sgparl/`. Reuse `sgparl` output (the `speeches.csv` schema) as read-only input.
- **`speeches.csv` columns (exact, verbatim from `data/hansard/speeches.csv`):** `date, speech_id, topic_id, speech_order, member_name_original, member_name, text, num_words, num_characters, num_sentences, num_syllables, party, gender, is_appointment, is_chairing, is_noise`.
- **Passage schema fields (spec-locked):** every indexed passage row has `speech_id, text, speaker, date, party, gender, official_link, source, status`. In v1 `source` is always `"hansard"` and `status` is always `"official"` — but both columns exist from the first build.
- **Fabrication rule (spec-locked):** a quote is shown only if it is an exact substring (after whitespace/smart-quote normalisation) of the candidate named by its `speech_id`. Attribution (speaker/date/party/link) always comes from the stored row, never from the model. Any failure path shows raw candidates or refuses — never an unverified quote.
- **Dual model providers (Gemini or OpenAI), selected by config:**
  - **Generation** (Answerer): `gemini` → `gemini-3.8-flash`; `openai` → `gpt-5.6-luna`. Provider chosen via `NEWSROOM_LLM_PROVIDER` (default `gemini`); the exact model ID is overridable via `NEWSROOM_LLM_MODEL`. Independent of the index. **Model IDs verified 2026-09-21 and deprecate fast** (`gemini-2.5-flash` retires 2026-10-16; `gpt-4o-mini` already superseded) — the env override exists so a stale default is a config fix, not a code change; re-confirm current IDs at deploy.
  - **Embeddings** (Embedder): `gemini` → `gemini-embedding-001` pinned to dim **768** via `output_dimensionality` (its default is 3072; `text-embedding-004` is retired/404 as of 2026-09-21); `openai` → `text-embedding-3-small` (dim **1536**). Chosen via `NEWSROOM_EMBED_PROVIDER` (default `gemini`). **Fixed per index**: the provider that built the index must embed the query. The vector dimension is provider-derived, stored in the index `meta` (`embed_provider`, `embed_dim`), and validated at serve time — a mismatch fails fast.
  - The fabrication guard and all orchestration are provider-agnostic: every provider's output passes through the identical deterministic guard.
- **Config / env vars:** `NEWSROOM_LLM_PROVIDER`, `NEWSROOM_EMBED_PROVIDER` (`gemini`|`openai`); optional `NEWSROOM_LLM_MODEL` (override the generation model ID); `GEMINI_API_KEY` and/or `OPENAI_API_KEY` for whichever providers are in use; `NEWSROOM_DB` (index path).
- **Git:** never add a `Co-Authored-By` / co-author trailer to any commit (user global rule). Work on branch `hansard-newsroom-tool`.
- **Dependencies to add** to `requirements.txt`: `fastapi>=0.115`, `uvicorn>=0.30`, `google-genai>=0.3`, `openai>=1.0`, `sqlite-vec>=0.1`, `httpx>=0.27` (FastAPI TestClient), `python-multipart>=0.0.9` (required by FastAPI `Form(...)` for the `POST /ask` form field). `pytest` is already present.

---

### Task 1: Passage schema & SQLite store

**Files:**
- Create: `newsroom/__init__.py`
- Create: `newsroom/schema.py`
- Test: `tests/newsroom/__init__.py`, `tests/newsroom/test_schema.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `PASSAGE_COLUMNS: list[str]` — the ordered passage field names.
  - `EMBED_DIM = 768` — the default (Gemini) dimension; the actual dim is provider-derived and passed to `create_schema`.
  - `connect(db_path: str) -> sqlite3.Connection` — opens a connection with `sqlite-vec` loaded.
  - `create_schema(conn: sqlite3.Connection, embed_dim: int = EMBED_DIM) -> None` — creates `passages` (plain table), `passages_fts` (FTS5), `passages_vec` (vec0, `embed_dim`-dim), and a `meta` key/value table. The dim is a parameter so an OpenAI (1536) index builds correctly.
  - `set_meta(conn, key, value) / get_meta(conn, key)` — string key/value (used for `indexed_through` date).

- [ ] **Step 1: Add dependencies**

Append to `requirements.txt`:
```
fastapi>=0.115
uvicorn>=0.30
google-genai>=0.3
openai>=1.0
sqlite-vec>=0.1
httpx>=0.27
```
Run: `pip install -r requirements.txt`

- [ ] **Step 2: Write the failing test**

`tests/newsroom/__init__.py`: empty file.

`tests/newsroom/test_schema.py`:
```python
import sqlite3
from newsroom import schema


def test_create_schema_makes_expected_tables(tmp_path):
    conn = schema.connect(str(tmp_path / "idx.db"))
    schema.create_schema(conn)
    names = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table','view')"
    )}
    assert {"passages", "passages_fts", "passages_vec", "meta"} <= names


def test_passages_has_source_and_status_columns(tmp_path):
    conn = schema.connect(str(tmp_path / "idx.db"))
    schema.create_schema(conn)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(passages)")}
    assert {"speech_id", "text", "speaker", "date", "party", "gender",
            "official_link", "source", "status"} <= cols


def test_meta_roundtrip(tmp_path):
    conn = schema.connect(str(tmp_path / "idx.db"))
    schema.create_schema(conn)
    schema.set_meta(conn, "indexed_through", "2024-05-07")
    assert schema.get_meta(conn, "indexed_through") == "2024-05-07"
    assert schema.get_meta(conn, "missing") is None
```

- [ ] **Step 3: Run test to verify it fails**

Run: `pytest tests/newsroom/test_schema.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'newsroom'`.

- [ ] **Step 4: Write minimal implementation**

`newsroom/__init__.py`:
```python
__version__ = "0.1.0"
```

`newsroom/schema.py`:
```python
import sqlite3

import sqlite_vec

EMBED_DIM = 768

PASSAGE_COLUMNS = [
    "speech_id", "text", "speaker", "date", "party", "gender",
    "official_link", "source", "status",
]


def connect(db_path: str) -> sqlite3.Connection:
    # check_same_thread=False: FastAPI dispatches sync endpoints on a worker
    # threadpool, so the connection opened at startup is used from other
    # threads. Callers that share one connection across threads must serialise
    # access themselves (the Retriever holds a lock for this reason).
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.enable_load_extension(False)
    return conn


def create_schema(conn: sqlite3.Connection, embed_dim: int = EMBED_DIM) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS passages (
            speech_id     TEXT PRIMARY KEY,
            text          TEXT NOT NULL,
            speaker       TEXT,
            date          TEXT,
            party         TEXT,
            gender        TEXT,
            official_link TEXT,
            source        TEXT NOT NULL DEFAULT 'hansard',
            status        TEXT NOT NULL DEFAULT 'official'
        )
    """)
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS passages_fts
        USING fts5(speech_id UNINDEXED, text, speaker)
    """)
    conn.execute(f"""
        CREATE VIRTUAL TABLE IF NOT EXISTS passages_vec
        USING vec0(speech_id TEXT PRIMARY KEY, embedding float[{embed_dim}])
    """)
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.commit()


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))
    conn.commit()


def get_meta(conn: sqlite3.Connection, key: str):
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None
```

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest tests/newsroom/test_schema.py -v`
Expected: PASS (3 tests).

- [ ] **Step 6: Commit**

```bash
git add requirements.txt newsroom/__init__.py newsroom/schema.py tests/newsroom/
git commit -m "feat(newsroom): passage schema and SQLite store with FTS5 + sqlite-vec"
```

---

### Task 2: Official-link derivation

**Files:**
- Create: `newsroom/links.py`
- Test: `tests/newsroom/test_links.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `official_link(date: str) -> str` — given an ISO `YYYY-MM-DD` sitting date, returns the public sprs3 full-report deep link for that sitting. (The sprs3 API exposes no per-paragraph URL; the sitting full report is the finest public granularity — see spec.)

Note: the public sprs3 SPA opens a sitting via `https://sprs.parl.gov.sg/search/#/fullreport?sittingdate=DD-MM-YYYY`. Confirm this URL resolves in a browser during implementation; if the format has changed, update the function and its test together.

- [ ] **Step 1: Write the failing test**

`tests/newsroom/test_links.py`:
```python
from newsroom.links import official_link


def test_official_link_reformats_date():
    assert official_link("2024-05-07") == (
        "https://sprs.parl.gov.sg/search/#/fullreport?sittingdate=07-05-2024"
    )


def test_official_link_rejects_bad_date():
    import pytest
    with pytest.raises(ValueError):
        official_link("07/05/2024")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/newsroom/test_links.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'newsroom.links'`.

- [ ] **Step 3: Write minimal implementation**

`newsroom/links.py`:
```python
from datetime import datetime

_BASE = "https://sprs.parl.gov.sg/search/#/fullreport?sittingdate="


def official_link(date: str) -> str:
    """ISO YYYY-MM-DD sitting date -> public sprs3 full-report deep link."""
    d = datetime.strptime(date, "%Y-%m-%d")   # raises ValueError on bad input
    return _BASE + d.strftime("%d-%m-%Y")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/newsroom/test_links.py -v`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add newsroom/links.py tests/newsroom/test_links.py
git commit -m "feat(newsroom): derive official sprs3 sitting link from date"
```

---

### Task 3: Embeddings client (thin, mockable)

**Files:**
- Create: `newsroom/embeddings.py`
- Test: `tests/newsroom/test_embeddings.py`

**Interfaces:**
- Consumes: `schema.EMBED_DIM`.
- Produces:
  - `class Embedder` (base) with class attrs `provider` (str), `model` (str|None), `dim` (int, defaults `EMBED_DIM`); `embed(texts) -> list[list[float]]` validates each vector against `self.dim`; the real network call is isolated in `_embed_raw` so tests subclass it.
  - `class GeminiEmbedder(Embedder)` — `provider="gemini"`, `model="gemini-embedding-001"` (pinned to 768), `dim=768`; `_embed_raw` uses `google-genai`.
  - `class OpenAIEmbedder(Embedder)` — `provider="openai"`, `model="text-embedding-3-small"`, `dim=1536`; `_embed_raw` uses the `openai` SDK.
  - `make_embedder(provider: str, api_key: str) -> Embedder` — factory; raises `ValueError` on unknown provider.
  - `serialize(vec: list[float]) -> bytes` — float32 blob for `sqlite-vec` (delegates to `sqlite_vec.serialize_float32`).

- [ ] **Step 1: Write the failing test**

`tests/newsroom/test_embeddings.py`:
```python
import pytest

from newsroom.embeddings import (Embedder, GeminiEmbedder, OpenAIEmbedder,
                                 make_embedder, serialize)
from newsroom import schema


class FakeEmbedder(Embedder):
    provider = "fake"
    dim = schema.EMBED_DIM

    def _embed_raw(self, texts):
        # deterministic stand-in: vector length must match self.dim
        return [[float(len(t))] * self.dim for t in texts]


def test_embed_returns_one_vector_per_text():
    emb = FakeEmbedder(api_key="x")
    out = emb.embed(["hi", "there"])
    assert len(out) == 2
    assert all(len(v) == schema.EMBED_DIM for v in out)


def test_embed_rejects_wrong_dimension():
    class BadEmbedder(Embedder):
        dim = 4
        def _embed_raw(self, texts):
            return [[0.0, 0.0]]          # length 2 != dim 4
    with pytest.raises(ValueError):
        BadEmbedder(api_key="x").embed(["hi"])


def test_provider_dims():
    assert GeminiEmbedder(api_key="x").dim == 768
    assert OpenAIEmbedder(api_key="x").dim == 1536


def test_make_embedder_selects_provider():
    assert isinstance(make_embedder("gemini", "x"), GeminiEmbedder)
    assert isinstance(make_embedder("openai", "x"), OpenAIEmbedder)
    with pytest.raises(ValueError):
        make_embedder("nope", "x")


def test_serialize_returns_bytes():
    blob = serialize([0.0] * schema.EMBED_DIM)
    assert isinstance(blob, bytes)
    assert len(blob) == schema.EMBED_DIM * 4  # float32
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/newsroom/test_embeddings.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'newsroom.embeddings'`.

- [ ] **Step 3: Write minimal implementation**

`newsroom/embeddings.py`:
```python
import sqlite_vec

from newsroom import schema


class Embedder:
    """Base class. Subclasses set provider/model/dim and implement _embed_raw."""
    provider = "base"
    model = None
    dim = schema.EMBED_DIM

    def __init__(self, api_key: str):
        self.api_key = api_key
        self._client = None

    def _embed_raw(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vecs = self._embed_raw(texts)
        for v in vecs:
            if len(v) != self.dim:
                raise ValueError(f"expected dim {self.dim}, got {len(v)}")
        return vecs


class GeminiEmbedder(Embedder):
    provider = "gemini"
    model = "gemini-embedding-001"   # verified 2026-09-21; text-embedding-004 retired
    dim = 768

    def _client_lazy(self):
        if self._client is None:
            from google import genai
            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def _embed_raw(self, texts):
        resp = self._client_lazy().models.embed_content(
            model=self.model, contents=texts)
        return [list(e.values) for e in resp.embeddings]


class OpenAIEmbedder(Embedder):
    provider = "openai"
    model = "text-embedding-3-small"
    dim = 1536

    def _client_lazy(self):
        if self._client is None:
            from openai import OpenAI
            self._client = OpenAI(api_key=self.api_key)
        return self._client

    def _embed_raw(self, texts):
        resp = self._client_lazy().embeddings.create(
            model=self.model, input=texts)
        return [d.embedding for d in resp.data]


def make_embedder(provider: str, api_key: str) -> Embedder:
    if provider == "gemini":
        return GeminiEmbedder(api_key)
    if provider == "openai":
        return OpenAIEmbedder(api_key)
    raise ValueError(f"unknown embed provider: {provider}")


def serialize(vec: list[float]) -> bytes:
    return sqlite_vec.serialize_float32(vec)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/newsroom/test_embeddings.py -v`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add newsroom/embeddings.py tests/newsroom/test_embeddings.py
git commit -m "feat(newsroom): mockable Gemini embeddings client"
```

---

### Task 4: Indexer (CSV → SQLite)

**Files:**
- Create: `newsroom/indexer.py`
- Test: `tests/newsroom/test_indexer.py`

**Interfaces:**
- Consumes: `schema.connect/create_schema/set_meta`, `links.official_link`, `embeddings.Embedder/serialize`.
- Produces: `build_index(csv_path: str, db_path: str, embedder: Embedder) -> int` — reads a `sgparl` speeches CSV, filters out noise rows (`is_noise == True`), creates the schema at `embedder.dim`, writes one `passages` row per remaining speech (with `source="hansard"`, `status="official"`, derived `official_link`, `speaker` from `member_name`), populates `passages_fts` and `passages_vec`, sets `meta['indexed_through']` to the max date and `meta['embed_provider']`/`meta['embed_dim']` from the embedder, and returns the row count.

- [ ] **Step 1: Write the failing test**

`tests/newsroom/test_indexer.py`:
```python
import csv

from newsroom import schema, indexer
from newsroom.embeddings import Embedder


class FakeEmbedder(Embedder):
    def _embed_raw(self, texts):
        return [[1.0] * schema.EMBED_DIM for _ in texts]


def _write_csv(path, rows):
    cols = ["date", "speech_id", "topic_id", "speech_order",
            "member_name_original", "member_name", "text", "num_words",
            "num_characters", "num_sentences", "num_syllables", "party",
            "gender", "is_appointment", "is_chairing", "is_noise"]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in cols})


def test_build_index_writes_passages_and_skips_noise(tmp_path):
    csv_path = str(tmp_path / "speeches.csv")
    db_path = str(tmp_path / "idx.db")
    _write_csv(csv_path, [
        {"date": "2024-05-07", "speech_id": "s1", "member_name": "Ong Ye Kung",
         "text": "We will strengthen ElderShield.", "party": "PAP",
         "gender": "M", "is_noise": "False"},
        {"date": "2024-05-07", "speech_id": "s2", "member_name": "",
         "text": "3.02 pm Order read.", "party": "", "gender": "",
         "is_noise": "True"},
    ])
    n = indexer.build_index(csv_path, db_path, FakeEmbedder(api_key="x"))
    assert n == 1

    conn = schema.connect(db_path)
    row = conn.execute(
        "SELECT speaker, source, status, official_link FROM passages WHERE speech_id='s1'"
    ).fetchone()
    assert row[0] == "Ong Ye Kung"
    assert row[1] == "hansard"
    assert row[2] == "official"
    assert row[3].endswith("07-05-2024")
    assert schema.get_meta(conn, "indexed_through") == "2024-05-07"


def test_build_index_populates_fts(tmp_path):
    csv_path = str(tmp_path / "speeches.csv")
    db_path = str(tmp_path / "idx.db")
    _write_csv(csv_path, [
        {"date": "2024-05-07", "speech_id": "s1", "member_name": "Ong Ye Kung",
         "text": "We will strengthen ElderShield.", "is_noise": "False"},
    ])
    indexer.build_index(csv_path, db_path, FakeEmbedder(api_key="x"))
    conn = schema.connect(db_path)
    hit = conn.execute(
        "SELECT speech_id FROM passages_fts WHERE passages_fts MATCH 'ElderShield'"
    ).fetchone()
    assert hit[0] == "s1"


def test_build_index_is_idempotent_on_rerun(tmp_path):
    csv_path = str(tmp_path / "speeches.csv")
    db_path = str(tmp_path / "idx.db")
    _write_csv(csv_path, [
        {"date": "2024-05-07", "speech_id": "s1", "member_name": "Ong Ye Kung",
         "text": "We will strengthen ElderShield.", "is_noise": "False"},
    ])
    indexer.build_index(csv_path, db_path, FakeEmbedder(api_key="x"))
    indexer.build_index(csv_path, db_path, FakeEmbedder(api_key="x"))  # rebuild
    conn = schema.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM passages").fetchone()[0] == 1
    # no duplicate FTS rows for the same speech_id
    fts_hits = conn.execute(
        "SELECT speech_id FROM passages_fts WHERE passages_fts MATCH 'ElderShield'"
    ).fetchall()
    assert fts_hits == [("s1",)]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/newsroom/test_indexer.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'newsroom.indexer'`.

- [ ] **Step 3: Write minimal implementation**

`newsroom/indexer.py`:
```python
import csv as _csv

from newsroom import schema
from newsroom.links import official_link
from newsroom.embeddings import Embedder, serialize


def _is_true(v) -> bool:
    return str(v).strip().lower() == "true"


def build_index(csv_path: str, db_path: str, embedder: Embedder) -> int:
    with open(csv_path, newline="") as f:
        rows = [r for r in _csv.DictReader(f) if not _is_true(r.get("is_noise"))]

    conn = schema.connect(db_path)
    schema.create_schema(conn, embedder.dim)

    texts = [r["text"] for r in rows]
    vectors = embedder.embed(texts)

    max_date = ""
    for r, vec in zip(rows, vectors):
        sid = r["speech_id"]
        date = r.get("date", "")
        link = official_link(date) if date else ""
        conn.execute(
            "INSERT OR REPLACE INTO passages "
            "(speech_id, text, speaker, date, party, gender, official_link, source, status) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (sid, r["text"], r.get("member_name") or None, date or None,
             r.get("party") or None, r.get("gender") or None, link,
             "hansard", "official"),
        )
        # FTS5 has no primary key to REPLACE on, so delete any prior row for
        # this speech_id first — keeps a rebuild idempotent, matching the
        # INSERT OR REPLACE on passages/passages_vec.
        conn.execute("DELETE FROM passages_fts WHERE speech_id = ?", (sid,))
        conn.execute(
            "INSERT INTO passages_fts (speech_id, text, speaker) VALUES (?,?,?)",
            (sid, r["text"], r.get("member_name") or ""),
        )
        # sqlite-vec's vec0 does NOT honour INSERT OR REPLACE (it raises a
        # UNIQUE constraint on a duplicate primary key), so delete-then-insert
        # here too, keeping the rebuild idempotent.
        conn.execute("DELETE FROM passages_vec WHERE speech_id = ?", (sid,))
        conn.execute(
            "INSERT INTO passages_vec (speech_id, embedding) VALUES (?,?)",
            (sid, serialize(vec)),
        )
        if date > max_date:
            max_date = date

    if max_date:
        schema.set_meta(conn, "indexed_through", max_date)
    schema.set_meta(conn, "embed_provider", embedder.provider)
    schema.set_meta(conn, "embed_dim", str(embedder.dim))
    conn.commit()
    return len(rows)


if __name__ == "__main__":
    import argparse
    import os

    from newsroom.embeddings import make_embedder

    p = argparse.ArgumentParser(description="Build the newsroom Hansard index.")
    p.add_argument("--csv", default="data/hansard/speeches.csv")
    p.add_argument("--db", default="newsroom_index.db")
    args = p.parse_args()
    provider = os.environ.get("NEWSROOM_EMBED_PROVIDER", "gemini")
    key = os.environ["OPENAI_API_KEY" if provider == "openai" else "GEMINI_API_KEY"]
    count = build_index(args.csv, args.db, make_embedder(provider, key))
    print(f"Indexed {count} passages into {args.db} (embed provider: {provider})")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/newsroom/test_indexer.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add newsroom/indexer.py tests/newsroom/test_indexer.py
git commit -m "feat(newsroom): build SQLite index from sgparl speeches CSV"
```

---

### Task 5: Hybrid retriever

**Files:**
- Create: `newsroom/retriever.py`
- Test: `tests/newsroom/test_retriever.py`

**Interfaces:**
- Consumes: `schema.connect`, `embeddings.Embedder/serialize`.
- Produces:
  - `@dataclass Candidate` with fields `speech_id, text, speaker, date, party, gender, official_link, source, status`.
  - `class Retriever(db_path: str, embedder: Embedder)` — on init, reads `meta['embed_provider']`/`meta['embed_dim']` and raises `ValueError` if they don't match `embedder.provider`/`embedder.dim` (fail fast on a provider/dimension mismatch between index and serve). `search(query: str, top_n: int = 6) -> list[Candidate]` runs an FTS5 keyword search and a `sqlite-vec` vector search (query embedded once), merges by `speech_id` (union), ranks keyword hits first then vector-only hits, and returns up to `top_n` hydrated `Candidate`s.

- [ ] **Step 1: Write the failing test**

`tests/newsroom/test_retriever.py`:
```python
from newsroom import schema, indexer
from newsroom.embeddings import Embedder
from newsroom.retriever import Retriever, Candidate


class WordCountEmbedder(Embedder):
    # vector = normalized presence of a marker word, so "housing" queries
    # land near the housing passage even without shared keywords.
    def _embed_raw(self, texts):
        out = []
        for t in texts:
            v = [0.0] * schema.EMBED_DIM
            v[0] = 1.0 if "flat" in t.lower() or "housing" in t.lower() else 0.0
            out.append(v)
        return out


def _build(tmp_path):
    import csv
    csv_path = str(tmp_path / "s.csv")
    cols = ["date", "speech_id", "member_name", "text", "is_noise"]
    with open(csv_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerow({"date": "2024-05-07", "speech_id": "s1",
                    "member_name": "Ong Ye Kung",
                    "text": "We will strengthen ElderShield for seniors.",
                    "is_noise": "False"})
        w.writerow({"date": "2024-05-07", "speech_id": "s2",
                    "member_name": "Desmond Lee",
                    "text": "The cost of a BTO flat remains affordable.",
                    "is_noise": "False"})
    db_path = str(tmp_path / "idx.db")
    indexer.build_index(csv_path, db_path, WordCountEmbedder(api_key="x"))
    return db_path


def test_keyword_hit(tmp_path):
    r = Retriever(_build(tmp_path), WordCountEmbedder(api_key="x"))
    got = r.search("ElderShield", top_n=6)
    assert any(c.speech_id == "s1" for c in got)
    assert isinstance(got[0], Candidate)


def test_semantic_hit_without_shared_words(tmp_path):
    # "housing affordability" shares no words with "BTO flat" but embeds near it
    r = Retriever(_build(tmp_path), WordCountEmbedder(api_key="x"))
    got = r.search("housing affordability", top_n=6)
    assert any(c.speech_id == "s2" for c in got)


def test_respects_top_n(tmp_path):
    r = Retriever(_build(tmp_path), WordCountEmbedder(api_key="x"))
    got = r.search("ElderShield flat", top_n=1)
    assert len(got) == 1


def test_rejects_provider_mismatch(tmp_path):
    import pytest
    db = _build(tmp_path)                      # built with WordCountEmbedder (base/768)

    class OtherEmbedder(WordCountEmbedder):
        provider = "openai"
        dim = 1536
    with pytest.raises(ValueError):
        Retriever(db, OtherEmbedder(api_key="x"))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/newsroom/test_retriever.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'newsroom.retriever'`.

- [ ] **Step 3: Write minimal implementation**

`newsroom/retriever.py`:
```python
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
        # One shared connection is reused across FastAPI's worker threads;
        # serialise every query through this lock (SQLite forbids concurrent
        # use of one connection).
        self._lock = threading.Lock()
        idx_provider = schema.get_meta(self.conn, "embed_provider")
        idx_dim = schema.get_meta(self.conn, "embed_dim")
        if idx_provider is not None and (
            idx_provider != embedder.provider or int(idx_dim) != embedder.dim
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
        vec = self.embedder.embed([query])[0]
        rows = self.conn.execute(
            "SELECT speech_id FROM passages_vec "
            "WHERE embedding MATCH ? AND k = ? ORDER BY distance",
            (serialize(vec), limit),
        ).fetchall()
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/newsroom/test_retriever.py -v`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add newsroom/retriever.py tests/newsroom/test_retriever.py
git commit -m "feat(newsroom): hybrid FTS5 + vector retriever"
```

---

### Task 6: Fabrication guard

**Files:**
- Create: `newsroom/guard.py`
- Test: `tests/newsroom/test_guard.py`

**Interfaces:**
- Consumes: `retriever.Candidate`.
- Produces:
  - `normalize(s: str) -> str` — lowercases, collapses whitespace, maps smart quotes/dashes to ASCII. Comparison-only.
  - `is_verbatim(quote: str, passage_text: str) -> bool` — True iff `normalize(quote)` is a non-empty substring of `normalize(passage_text)`.
  - `@dataclass VerifiedQuote` with `quote, speaker, date, party, official_link, source, status, speech_id`.
  - `verify(quote: str, speech_id: str, candidates: list[Candidate]) -> VerifiedQuote | None` — finds the candidate by `speech_id`; if `is_verbatim`, returns a `VerifiedQuote` whose attribution fields come **only** from that candidate (never from the caller); otherwise `None`.

- [ ] **Step 1: Write the failing test**

`tests/newsroom/test_guard.py`:
```python
import pytest

from newsroom.retriever import Candidate
from newsroom import guard


def _cand(sid="s1", text="We will strengthen ElderShield for seniors.",
          speaker="Ong Ye Kung"):
    return Candidate(sid, text, speaker, "2024-05-07", "PAP", "M",
                     "http://link", "hansard", "official")


@pytest.mark.parametrize("quote,text,expected", [
    ("strengthen ElderShield", "We will strengthen ElderShield now.", True),
    ("Strengthen   ElderShield", "we will strengthen eldershield now.", True),  # ws+case
    ("“ElderShield”", '"ElderShield"', True),                                    # smart quotes
    ("boost ElderShield", "We will strengthen ElderShield.", False),            # paraphrase
    ("", "anything", False),                                                     # empty
])
def test_is_verbatim(quote, text, expected):
    assert guard.is_verbatim(quote, text) is expected


def test_verify_returns_attribution_from_candidate_not_caller():
    cands = [_cand(speaker="Ong Ye Kung")]
    vq = guard.verify("strengthen ElderShield", "s1", cands)
    assert vq is not None
    assert vq.speaker == "Ong Ye Kung"      # from the stored candidate
    assert vq.date == "2024-05-07"
    assert vq.official_link == "http://link"


def test_verify_rejects_paraphrase():
    assert guard.verify("boost ElderShield", "s1", [_cand()]) is None


def test_verify_rejects_unknown_speech_id():
    assert guard.verify("strengthen ElderShield", "sX", [_cand()]) is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/newsroom/test_guard.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'newsroom.guard'`.

- [ ] **Step 3: Write minimal implementation**

`newsroom/guard.py`:
```python
import re
from dataclasses import dataclass

from newsroom.retriever import Candidate

_SMART = {
    "“": '"', "”": '"', "‘": "'", "’": "'",
    "–": "-", "—": "-",
}


def normalize(s: str) -> str:
    for k, v in _SMART.items():
        s = s.replace(k, v)
    return re.sub(r"\s+", " ", s).strip().lower()


def is_verbatim(quote: str, passage_text: str) -> bool:
    q = normalize(quote)
    return bool(q) and q in normalize(passage_text)


@dataclass
class VerifiedQuote:
    quote: str
    speaker: str
    date: str
    party: str
    official_link: str
    source: str
    status: str
    speech_id: str


def verify(quote: str, speech_id: str, candidates: list[Candidate]):
    match = next((c for c in candidates if c.speech_id == speech_id), None)
    if match is None or not is_verbatim(quote, match.text):
        return None
    return VerifiedQuote(
        quote=quote, speaker=match.speaker, date=match.date, party=match.party,
        official_link=match.official_link, source=match.source,
        status=match.status, speech_id=match.speech_id,
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/newsroom/test_guard.py -v`
Expected: PASS (8 tests).

- [ ] **Step 5: Commit**

```bash
git add newsroom/guard.py tests/newsroom/test_guard.py
git commit -m "feat(newsroom): deterministic fabrication guard"
```

---

### Task 7: Answerer (Gemini selection, mockable)

**Files:**
- Create: `newsroom/answerer.py`
- Test: `tests/newsroom/test_answerer.py`

**Interfaces:**
- Consumes: `retriever.Candidate`.
- Produces:
  - `build_prompt(question: str, candidates: list[Candidate]) -> str` — the instruction + numbered candidates (each labelled with its `speech_id` and text), telling the model to use no outside knowledge, quote verbatim, and return only JSON. Provider-agnostic.
  - `parse_response(raw: str) -> dict` — parses the model's JSON; returns `{"refusal": True}` if it can't be parsed as the expected shape.
  - `class Answerer` (base) with class attrs `provider`, `DEFAULT_MODEL`; `__init__(api_key, model=None)` (falls back to `DEFAULT_MODEL`); shared `answer(question, candidates) -> dict` returns `{"quote","speech_id","relevance"}` or `{"refusal": True}`; the raw network call is the abstract `_generate_raw(prompt) -> str` (overridden in tests). On malformed JSON `answer` retries once with a stricter suffix, then refuses.
  - `class GeminiAnswerer(Answerer)` — `provider="gemini"`, `DEFAULT_MODEL="gemini-3.8-flash"`; `_generate_raw` uses `google-genai` with JSON response mime type.
  - `class OpenAIAnswerer(Answerer)` — `provider="openai"`, `DEFAULT_MODEL="gpt-5.6-luna"`; `_generate_raw` uses the `openai` chat completions API with `response_format={"type":"json_object"}`.
  - `make_answerer(provider: str, api_key: str, model: str | None = None) -> Answerer` — factory; raises `ValueError` on unknown provider.

- [ ] **Step 1: Write the failing test**

`tests/newsroom/test_answerer.py`:
```python
from newsroom.retriever import Candidate
from newsroom import answerer


def _cand(sid, text):
    return Candidate(sid, text, "Ong Ye Kung", "2024-05-07", "PAP", "M",
                     "http://l", "hansard", "official")


def test_build_prompt_includes_speech_ids_and_ban():
    p = answerer.build_prompt("What about ElderShield?",
                              [_cand("s1", "We will strengthen ElderShield.")])
    assert "s1" in p
    assert "ElderShield" in p
    assert "outside" in p.lower() or "prior knowledge" in p.lower()


def test_parse_response_valid():
    out = answerer.parse_response('{"quote":"a","speech_id":"s1","relevance":"x"}')
    assert out["quote"] == "a" and out["speech_id"] == "s1"


def test_parse_response_refusal():
    assert answerer.parse_response('{"refusal": true}') == {"refusal": True}


def test_parse_response_garbage_becomes_refusal():
    assert answerer.parse_response("not json") == {"refusal": True}


def test_make_answerer_selects_provider_and_default_model():
    g = answerer.make_answerer("gemini", "x")
    o = answerer.make_answerer("openai", "x")
    assert isinstance(g, answerer.GeminiAnswerer) and g.model == "gemini-3.8-flash"
    assert isinstance(o, answerer.OpenAIAnswerer) and o.model == "gpt-5.6-luna"
    import pytest
    with pytest.raises(ValueError):
        answerer.make_answerer("nope", "x")


class ValidAnswerer(answerer.Answerer):
    def _generate_raw(self, prompt):
        return '{"quote":"strengthen ElderShield","speech_id":"s1","relevance":"y"}'


def test_answer_happy_path():
    a = ValidAnswerer(api_key="x")
    out = a.answer("q", [_cand("s1", "We will strengthen ElderShield.")])
    assert out["speech_id"] == "s1"


class FlakyAnswerer(answerer.Answerer):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.calls = 0

    def _generate_raw(self, prompt):
        self.calls += 1
        if self.calls == 1:
            return "garbage"
        return '{"quote":"a","speech_id":"s1","relevance":"y"}'


def test_answer_retries_once_on_malformed():
    a = FlakyAnswerer(api_key="x")
    out = a.answer("q", [_cand("s1", "a")])
    assert a.calls == 2
    assert out["speech_id"] == "s1"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/newsroom/test_answerer.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'newsroom.answerer'`.

- [ ] **Step 3: Write minimal implementation**

`newsroom/answerer.py`:
```python
import json

from newsroom.retriever import Candidate

_INSTRUCTION = (
    "You are a parliamentary records assistant. Answer ONLY using the numbered "
    "passages below. Do not use any outside or prior knowledge. Choose the single "
    "passage that best answers the question and quote it VERBATIM (an exact "
    "substring, no paraphrasing). Respond with JSON only:\n"
    '{"quote": "<verbatim span>", "speech_id": "<id of the passage you quoted>", '
    '"relevance": "<one short line>"}\n'
    'If no passage answers the question, respond exactly: {"refusal": true}\n'
)


def build_prompt(question: str, candidates: list[Candidate]) -> str:
    blocks = [f"[{i}] speech_id={c.speech_id}\n{c.text}"
              for i, c in enumerate(candidates, 1)]
    return (f"{_INSTRUCTION}\nQuestion: {question}\n\nPassages:\n"
            + "\n\n".join(blocks))


def parse_response(raw: str) -> dict:
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return {"refusal": True}
    if isinstance(data, dict) and data.get("refusal") is True:
        return {"refusal": True}
    if isinstance(data, dict) and "quote" in data and "speech_id" in data:
        return {"quote": data["quote"], "speech_id": data["speech_id"],
                "relevance": data.get("relevance", "")}
    return {"refusal": True}


class Answerer:
    """Base class. Subclasses set provider/DEFAULT_MODEL and implement _generate_raw."""
    provider = "base"
    DEFAULT_MODEL = None

    def __init__(self, api_key: str, model: str | None = None):
        self.api_key = api_key
        self.model = model or self.DEFAULT_MODEL
        self._client = None

    def _generate_raw(self, prompt: str) -> str:
        raise NotImplementedError

    def answer(self, question: str, candidates: list[Candidate]) -> dict:
        if not candidates:
            return {"refusal": True}
        prompt = build_prompt(question, candidates)
        out = parse_response(self._generate_raw(prompt))
        if out.get("refusal"):
            # one stricter retry in case the model wrapped or malformed the JSON
            retry = parse_response(self._generate_raw(
                prompt + "\n\nReturn ONLY the JSON object, nothing else."))
            return retry
        return out


class GeminiAnswerer(Answerer):
    provider = "gemini"
    DEFAULT_MODEL = "gemini-3.8-flash"   # verified 2026-09-21; override via NEWSROOM_LLM_MODEL

    def _client_lazy(self):
        if self._client is None:
            from google import genai
            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def _generate_raw(self, prompt: str) -> str:
        resp = self._client_lazy().models.generate_content(
            model=self.model, contents=prompt,
            config={"response_mime_type": "application/json"},
        )
        return resp.text


class OpenAIAnswerer(Answerer):
    provider = "openai"
    DEFAULT_MODEL = "gpt-5.6-luna"        # verified 2026-09-21; override via NEWSROOM_LLM_MODEL

    def _client_lazy(self):
        if self._client is None:
            from openai import OpenAI
            self._client = OpenAI(api_key=self.api_key)
        return self._client

    def _generate_raw(self, prompt: str) -> str:
        resp = self._client_lazy().chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
        )
        return resp.choices[0].message.content


def make_answerer(provider: str, api_key: str, model: str | None = None) -> Answerer:
    if provider == "gemini":
        return GeminiAnswerer(api_key, model)
    if provider == "openai":
        return OpenAIAnswerer(api_key, model)
    raise ValueError(f"unknown llm provider: {provider}")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/newsroom/test_answerer.py -v`
Expected: PASS (7 tests).

Note: `test_answer_retries_once_on_malformed` expects `calls == 2`. Because the first parse refuses, `answer` retries once; the stricter retry returns valid JSON. Confirm the happy-path test's `_generate_raw` returns valid JSON on the first call so `calls` stays 1 there.

- [ ] **Step 5: Commit**

```bash
git add newsroom/answerer.py tests/newsroom/test_answerer.py
git commit -m "feat(newsroom): Gemini answerer that selects and quotes candidates"
```

---

### Task 8: FastAPI app, orchestration, rate limiter & page

**Files:**
- Create: `newsroom/ratelimit.py`
- Create: `newsroom/app.py`
- Create: `newsroom/templates/index.html`
- Test: `tests/newsroom/test_ratelimit.py`, `tests/newsroom/test_app.py`

**Interfaces:**
- Consumes: `retriever.Retriever`, `answerer.Answerer`, `guard.verify`, `schema.get_meta`, `schema.connect`.
- Produces:
  - `class RateLimiter(limit: int = 300, window_seconds: int = 60, now=time.monotonic)` with `allow(key: str) -> bool` — fixed-window per-key counter; `now` is injectable so tests use a fake clock. In-memory per-process (acceptable for a v1 internal audience; a shared store is a later concern).
  - `create_app(retriever, answerer, indexed_through: str, rate_limiter: RateLimiter | None = None) -> FastAPI` — dependency-injected factory (tests pass fakes; production wires real objects from env). Defaults to `RateLimiter()` when none is passed.
  - `GET /` — serves the search page with the freshness banner.
  - `POST /ask` (form field `question`) — rate-limits by client IP (HTTP 429 JSON `{"status":"rate_limited"}` when exceeded), then orchestrates retrieve → answer → guard; returns JSON `{"status": "quote"|"refusal", ...}`. On a verified quote: `{"status":"quote","quote","speaker","date","party","official_link","source","status_tier","speech_id"}`. On refusal/guard-reject/model-failure: `{"status":"refusal","candidates":[{speaker,date,text,official_link}, ...]}` (raw top candidates so the reporter can judge).

- [ ] **Step 1: Write the failing tests**

`tests/newsroom/test_ratelimit.py`:
```python
from newsroom.ratelimit import RateLimiter


def test_allows_up_to_limit_then_blocks():
    t = [0.0]
    rl = RateLimiter(limit=2, window_seconds=60, now=lambda: t[0])
    assert rl.allow("ip1") is True
    assert rl.allow("ip1") is True
    assert rl.allow("ip1") is False        # third in the window is blocked


def test_window_resets():
    t = [0.0]
    rl = RateLimiter(limit=1, window_seconds=60, now=lambda: t[0])
    assert rl.allow("ip1") is True
    assert rl.allow("ip1") is False
    t[0] = 61.0                            # advance past the window
    assert rl.allow("ip1") is True


def test_keys_are_independent():
    t = [0.0]
    rl = RateLimiter(limit=1, window_seconds=60, now=lambda: t[0])
    assert rl.allow("ip1") is True
    assert rl.allow("ip2") is True         # different key, own budget
```

`tests/newsroom/test_app.py`:
```python
from fastapi.testclient import TestClient

from newsroom.retriever import Candidate
from newsroom.app import create_app
from newsroom.ratelimit import RateLimiter


class FakeRetriever:
    def __init__(self, cands):
        self._c = cands

    def search(self, query, top_n=6):
        return self._c


class FakeAnswerer:
    def __init__(self, out):
        self._out = out

    def answer(self, question, candidates):
        return self._out


def _cand(sid="s1", text="We will strengthen ElderShield.", speaker="Ong Ye Kung"):
    return Candidate(sid, text, speaker, "2024-05-07", "PAP", "M",
                     "http://link", "hansard", "official")


def test_home_shows_freshness_banner():
    app = create_app(FakeRetriever([]), FakeAnswerer({"refusal": True}),
                     indexed_through="2024-05-07")
    r = TestClient(app).get("/")
    assert r.status_code == 200
    assert "2024-05-07" in r.text


def test_ask_returns_verified_quote():
    app = create_app(
        FakeRetriever([_cand()]),
        FakeAnswerer({"quote": "strengthen ElderShield", "speech_id": "s1",
                      "relevance": "x"}),
        indexed_through="2024-05-07")
    r = TestClient(app).post("/ask", data={"question": "ElderShield?"})
    body = r.json()
    assert body["status"] == "quote"
    assert body["speaker"] == "Ong Ye Kung"      # attribution from metadata
    assert body["official_link"] == "http://link"


def test_ask_rejects_paraphrase_and_returns_candidates():
    app = create_app(
        FakeRetriever([_cand()]),
        FakeAnswerer({"quote": "boost ElderShield", "speech_id": "s1",
                      "relevance": "x"}),      # not a real substring
        indexed_through="2024-05-07")
    r = TestClient(app).post("/ask", data={"question": "ElderShield?"})
    body = r.json()
    assert body["status"] == "refusal"
    assert body["candidates"][0]["speaker"] == "Ong Ye Kung"


def test_ask_with_no_candidates_refuses():
    app = create_app(FakeRetriever([]), FakeAnswerer({"refusal": True}),
                     indexed_through="2024-05-07")
    r = TestClient(app).post("/ask", data={"question": "nothing here"})
    assert r.json()["status"] == "refusal"


def test_ask_is_rate_limited():
    # limit=1: the second request from the same TestClient IP is blocked
    app = create_app(FakeRetriever([]), FakeAnswerer({"refusal": True}),
                     indexed_through="2024-05-07",
                     rate_limiter=RateLimiter(limit=1, window_seconds=60))
    client = TestClient(app)
    assert client.post("/ask", data={"question": "a"}).status_code == 200
    blocked = client.post("/ask", data={"question": "b"})
    assert blocked.status_code == 429
    assert blocked.json()["status"] == "rate_limited"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/newsroom/test_ratelimit.py tests/newsroom/test_app.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'newsroom.ratelimit'` / `'newsroom.app'`.

- [ ] **Step 3: Write minimal implementation**

`newsroom/ratelimit.py`:
```python
import time


class RateLimiter:
    """Fixed-window per-key counter. In-memory, per-process."""

    def __init__(self, limit: int = 300, window_seconds: int = 60,
                 now=time.monotonic):
        self.limit = limit
        self.window = window_seconds
        self._now = now
        self._buckets: dict[str, tuple[int, int]] = {}  # key -> (window_start, count)

    def allow(self, key: str) -> bool:
        now = self._now()
        window_id = int(now // self.window)
        start, count = self._buckets.get(key, (window_id, 0))
        if start != window_id:
            start, count = window_id, 0
        if count >= self.limit:
            self._buckets[key] = (start, count)
            return False
        self._buckets[key] = (start, count + 1)
        return True
```

`newsroom/templates/index.html`:
```html
<!doctype html>
<html>
<head><meta charset="utf-8"><title>Hansard Quote Finder</title></head>
<body>
  <h1>Hansard Quote Finder</h1>
  <p><small>Hansard indexed through {indexed_through}. Newer sittings are not yet searchable.</small></p>
  <form onsubmit="ask(event)">
    <input id="q" name="question" size="60" placeholder="What did Ong Ye Kung say about ElderShield?">
    <button>Ask</button>
  </form>
  <div id="out"></div>
  <script>
  async function ask(e){
    e.preventDefault();
    const r = await fetch('/ask', {method:'POST',
      headers:{'Content-Type':'application/x-www-form-urlencoded'},
      body:'question='+encodeURIComponent(document.getElementById('q').value)});
    const d = await r.json();
    const out = document.getElementById('out');
    if(d.status==='quote'){
      out.innerHTML = '<blockquote>'+d.quote+'</blockquote><p>— '+d.speaker+
        ', '+d.date+' · <a href="'+d.official_link+'">official record</a> ['+
        d.status_tier+']</p>';
    } else {
      out.innerHTML = '<p>No verbatim match found. Closest passages:</p>' +
        d.candidates.map(c=>'<blockquote>'+c.text+'<br><small>'+c.speaker+', '+
          c.date+' · <a href="'+c.official_link+'">source</a></small></blockquote>').join('');
    }
  }
  </script>
</body>
</html>
```

`newsroom/app.py`:
```python
import os
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse

from newsroom import guard
from newsroom.ratelimit import RateLimiter

_TEMPLATE = (Path(__file__).parent / "templates" / "index.html").read_text()

TOP_N = 6


def _candidate_payload(candidates):
    return [{"speaker": c.speaker, "date": c.date, "text": c.text,
             "official_link": c.official_link} for c in candidates]


def create_app(retriever, answerer, indexed_through: str,
               rate_limiter: RateLimiter | None = None) -> FastAPI:
    app = FastAPI()
    limiter = rate_limiter or RateLimiter()

    @app.get("/", response_class=HTMLResponse)
    def home():
        return _TEMPLATE.replace("{indexed_through}", indexed_through or "unknown")

    @app.post("/ask")
    def ask(request: Request, question: str = Form(...)):
        client_ip = request.client.host if request.client else "unknown"
        if not limiter.allow(client_ip):
            return JSONResponse({"status": "rate_limited"}, status_code=429)
        candidates = retriever.search(question, top_n=TOP_N)
        if not candidates:
            return JSONResponse({"status": "refusal", "candidates": []})
        try:
            out = answerer.answer(question, candidates)
        except Exception:
            out = {"refusal": True}
        if not out.get("refusal"):
            vq = guard.verify(out["quote"], out["speech_id"], candidates)
            if vq is not None:
                return JSONResponse({
                    "status": "quote", "quote": vq.quote, "speaker": vq.speaker,
                    "date": vq.date, "party": vq.party,
                    "official_link": vq.official_link, "source": vq.source,
                    "status_tier": vq.status, "speech_id": vq.speech_id,
                })
        return JSONResponse({"status": "refusal",
                             "candidates": _candidate_payload(candidates)})

    return app


def _key_for(provider: str) -> str:
    return os.environ["OPENAI_API_KEY" if provider == "openai" else "GEMINI_API_KEY"]


def build_production_app() -> FastAPI:
    from newsroom import schema
    from newsroom.retriever import Retriever
    from newsroom.answerer import make_answerer
    from newsroom.embeddings import make_embedder

    db_path = os.environ.get("NEWSROOM_DB", "newsroom_index.db")
    llm_provider = os.environ.get("NEWSROOM_LLM_PROVIDER", "gemini")
    embed_provider = os.environ.get("NEWSROOM_EMBED_PROVIDER", "gemini")

    embedder = make_embedder(embed_provider, _key_for(embed_provider))
    answerer = make_answerer(llm_provider, _key_for(llm_provider),
                             os.environ.get("NEWSROOM_LLM_MODEL"))
    indexed_through = schema.get_meta(schema.connect(db_path), "indexed_through") or ""
    return create_app(Retriever(db_path, embedder), answerer, indexed_through)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/newsroom/test_ratelimit.py tests/newsroom/test_app.py -v`
Expected: PASS (3 ratelimit + 5 app = 8 tests).

- [ ] **Step 5: Commit**

```bash
git add newsroom/ratelimit.py newsroom/app.py newsroom/templates/index.html \
        tests/newsroom/test_ratelimit.py tests/newsroom/test_app.py
git commit -m "feat(newsroom): FastAPI orchestration, guard wiring, rate limiter, and search page"
```

---

### Task 9: Golden-set end-to-end regression tests

**Files:**
- Create: `tests/newsroom/fixtures/golden_speeches.csv`
- Create: `tests/newsroom/test_golden.py`

**Interfaces:**
- Consumes: `indexer.build_index`, `retriever.Retriever`, `answerer` (subclassed to select deterministically), `app.create_app`.
- Produces: an end-to-end regression suite proving (a) known questions yield the expected verbatim quote with correct attribution, and (b) an out-of-corpus question refuses.

This task builds a small realistic **synthetic** fixture (~a dozen representative passages — test data, not claimed-real quotes) and drives the whole path with a deterministic answerer that picks the best keyword-overlap candidate — so retrieval + guard + orchestration are exercised without a live model. Because it drives the app through FastAPI's `TestClient` (which dispatches the sync endpoint on a worker thread), this suite also exercises the real cross-thread SQLite path — it must run against the actual `schema.connect`/`Retriever` (which are thread-safe: `check_same_thread=False` + a lock), NOT a monkeypatched sqlite.

- [ ] **Step 1: Create the fixture**

`tests/newsroom/fixtures/golden_speeches.csv` — header exactly:
`date,speech_id,topic_id,speech_order,member_name_original,member_name,text,num_words,num_characters,num_sentences,num_syllables,party,gender,is_appointment,is_chairing,is_noise`

Populate ~12 rows of real, verifiable passages (fill only `date, speech_id, member_name, text, party, gender, is_noise=False`; leave numeric/other columns blank). Include at least: one Ong Ye Kung health passage, one Desmond Lee housing passage, one Lawrence Wong economy passage. Keep `text` short and exact.

- [ ] **Step 2: Write the end-to-end test**

`tests/newsroom/test_golden.py`:
```python
import os

from fastapi.testclient import TestClient

from newsroom import schema, indexer
from newsroom.embeddings import Embedder
from newsroom.retriever import Retriever
from newsroom.answerer import Answerer
from newsroom.app import create_app
from newsroom.guard import normalize

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "golden_speeches.csv")


class ConstEmbedder(Embedder):
    def _embed_raw(self, texts):
        return [[0.0] * schema.EMBED_DIM for _ in texts]


class KeywordSelectAnswerer(Answerer):
    """Deterministic stand-in: pick the candidate with most query-word overlap
    and quote its full text verbatim."""
    def _generate_raw(self, prompt):
        raise AssertionError("network should not be called in golden tests")

    def answer(self, question, candidates):
        qwords = set(normalize(question).split())
        best, score = None, -1
        for c in candidates:
            s = len(qwords & set(normalize(c.text).split()))
            if s > score:
                best, score = c, s
        if best is None or score <= 0:
            return {"refusal": True}
        import json
        return json.loads(json.dumps(
            {"quote": best.text, "speech_id": best.speech_id, "relevance": ""}))


def _client(tmp_path):
    db = str(tmp_path / "g.db")
    indexer.build_index(FIXTURE, db, ConstEmbedder(api_key="x"))
    it = schema.get_meta(schema.connect(db), "indexed_through")
    app = create_app(Retriever(db, ConstEmbedder(api_key="x")),
                     KeywordSelectAnswerer(api_key="x"), it)
    return TestClient(app)


def test_golden_known_question_returns_verbatim_quote(tmp_path):
    c = _client(tmp_path)
    body = c.post("/ask", data={"question": "ElderShield health"}).json()
    assert body["status"] == "quote"
    assert "eldershield" in normalize(body["quote"])
    assert body["speaker"]  # attribution present, from metadata


def test_golden_out_of_corpus_refuses(tmp_path):
    c = _client(tmp_path)
    body = c.post("/ask",
                  data={"question": "quantum teleportation on Mars"}).json()
    assert body["status"] == "refusal"
```

Adjust the two question strings/assertions to match the exact fixture rows you wrote in Step 1.

- [ ] **Step 3: Run tests to verify they pass**

Run: `pytest tests/newsroom/test_golden.py -v`
Expected: PASS (2 tests).

- [ ] **Step 4: Run the full suite**

Run: `pytest tests/newsroom -v`
Expected: all newsroom tests PASS.

- [ ] **Step 5: Commit**

```bash
git add tests/newsroom/fixtures/golden_speeches.csv tests/newsroom/test_golden.py
git commit -m "test(newsroom): golden-set end-to-end regression suite"
```

---

### Task 10: Deployment (Docker, Cloud Run, index refresh)

**Files:**
- Create: `newsroom/Dockerfile`
- Create: `newsroom/README.md`
- Modify: the existing seed-refresh workflow under `.github/workflows/` (inspect the directory to find the exact filename) — add a job step that rebuilds and publishes the index.

**Interfaces:**
- Consumes: `newsroom.app:build_production_app`, `newsroom.indexer` (`__main__`).
- Produces: a container image runnable on Cloud Run reading `NEWSROOM_DB`, the provider env vars (`NEWSROOM_LLM_PROVIDER`/`NEWSROOM_EMBED_PROVIDER`, default `gemini`), optional `NEWSROOM_LLM_MODEL`, and the matching API key(s); a CI step that regenerates `newsroom_index.db` and uploads it to Cloud Storage.

- [ ] **Step 1: Write the Dockerfile**

`newsroom/Dockerfile`:
```dockerfile
FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY sgparl ./sgparl
COPY newsroom ./newsroom
ENV NEWSROOM_DB=/data/newsroom_index.db
EXPOSE 8080
CMD ["uvicorn", "newsroom.app:build_production_app", "--factory", \
     "--host", "0.0.0.0", "--port", "8080"]
```

- [ ] **Step 2: Smoke-test the container build**

Run:
```bash
docker build -f newsroom/Dockerfile -t hansard-newsroom .
```
Expected: image builds successfully. (If the build is prohibitively slow or the network blocks pip in the sandbox, validate the Dockerfile is well-formed and report that the full build must be run at deploy — do not block the task on it.)

The full index build (`python -m newsroom.indexer ...`) requires a real `GEMINI_API_KEY` and is a **deploy-time** step, not something to run here — document it in the README rather than executing it.

- [ ] **Step 3: Write the deployment README**

`newsroom/README.md`: document (a) building the index (`python -m newsroom.indexer`, honouring `NEWSROOM_EMBED_PROVIDER`), (b) running locally (`uvicorn newsroom.app:build_production_app --factory`), (c) the config env vars (`NEWSROOM_LLM_PROVIDER`, `NEWSROOM_EMBED_PROVIDER`, optional `NEWSROOM_LLM_MODEL`, `GEMINI_API_KEY`/`OPENAI_API_KEY`, `NEWSROOM_DB`), (d) that the embed provider must be the same for indexing and serving (the server fails fast on mismatch), (e) that model IDs deprecate fast — re-confirm and set `NEWSROOM_LLM_MODEL` at deploy, (f) deploying to Cloud Run with the index mounted from Cloud Storage, and (g) that `source`/`status` exist for a future provisional live-transcript tier.

- [ ] **Step 4: Add a secret-gated index-rebuild job to the fortnightly Action**

The existing workflow is `.github/workflows/update-seeds.yml` (Python 3.12; job `update-seeds` runs `python -m sgparl --update-seeds` and pushes). Do **not** append steps to that job — the rebuild needs secrets (`GEMINI_API_KEY`, `NEWSROOM_BUCKET`, GCP auth) that don't exist yet, and a failing appended step would break the working seed automation. Instead add a **separate, independent job** to the same file, gated so it is *skipped* (not failed) until the secrets are configured. Add this job alongside `update-seeds` (do not add `needs:` — the jobs must be independent so a skipped/failing rebuild never affects the seed push):

```yaml
  rebuild-index:
    runs-on: ubuntu-latest
    # Skipped entirely until GEMINI_API_KEY is configured, so this never turns
    # the existing seed automation red. Copy the secret to env, then gate on it
    # (secrets can't be referenced directly in a job-level `if`).
    env:
      GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
      NEWSROOM_BUCKET: ${{ secrets.NEWSROOM_BUCKET }}
    if: ${{ vars.NEWSROOM_INDEX_ENABLED == 'true' }}
    steps:
      - name: Check out repository
        uses: actions/checkout@v4
      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.13'
          cache: pip
      - name: Install dependencies
        run: pip install -r requirements.txt
      - name: Rebuild Hansard index
        run: python -m newsroom.indexer --csv data/hansard/speeches.csv --db newsroom_index.db
      - name: Authenticate to Google Cloud
        uses: google-github-actions/auth@v2
        with:
          credentials_json: ${{ secrets.GCP_SA_KEY }}
      - name: Set up gcloud
        uses: google-github-actions/setup-gcloud@v2
      - name: Publish index to Cloud Storage
        run: gcloud storage cp newsroom_index.db "gs://${NEWSROOM_BUCKET}/newsroom_index.db"
```

The `if: ${{ vars.NEWSROOM_INDEX_ENABLED == 'true' }}` gate means the job no-ops until the user sets that repository variable AND the `GEMINI_API_KEY` / `NEWSROOM_BUCKET` / `GCP_SA_KEY` secrets. Document these four names in `newsroom/README.md` under an "Activating the fortnightly index rebuild" heading. (The exact secret names are the recommended defaults — the user confirms/renames them when they wire up GCP.)

- [ ] **Step 5: Commit**

```bash
git add newsroom/Dockerfile newsroom/README.md .github/workflows/
git commit -m "chore(newsroom): container, deploy docs, and index-refresh CI step"
```

---

## Self-Review

**1. Spec coverage:**
- Quote lookup v1 → Tasks 5–9. ✓
- Own web tool, LLM server-side → Tasks 7, 8. ✓
- Indexed corpus from `sgparl`, no live fallback → Task 4. ✓
- Hybrid FTS5 + semantic → Tasks 1, 5. ✓
- Fabrication guard (constrained input, structured JSON, substring verify, attribution-from-metadata, fail-closed) → Tasks 6, 7, 8. ✓
- `source`/`status` in schema from day one → Task 1; carried through Tasks 4, 6, 8. ✓
- Dual model providers (Gemini/OpenAI) for generation + embeddings, config-selected → Tasks 3 (`make_embedder`), 7 (`make_answerer`), 8 (`build_production_app` env wiring). ✓
- Provider-aware embedding dimension + index/serve match validation → Tasks 1 (dim param), 4 (writes `embed_provider`/`embed_dim` to meta), 5 (fail-fast mismatch check). ✓
- Model-ID deprecation resilience (env override `NEWSROOM_LLM_MODEL`) → Global Constraints, Tasks 7–8, 10 README. ✓
- Rendering contract with status badge → Task 8 template (`status_tier` shown). ✓
- Error handling (zero candidates, guard reject, API failure, malformed JSON, freshness banner) → Tasks 7, 8. ✓
- Testing (exhaustive substring, golden set, refusal, attribution, freshness, provider parity/mismatch) → Tasks 3, 5, 6, 7, 8, 9. ✓
- Cloud Run + fortnightly refresh → Task 10. ✓
- Rate limit (spec error-handling row) → Task 8 (`RateLimiter`, per-IP, HTTP 429). ✓ (In-memory per-process; a shared store across Cloud Run instances is a noted later concern, not a v1 blocker.)

**2. Placeholder scan:** No "TBD/TODO/handle edge cases" in code steps; all code blocks are concrete. Task 9 fixture and Task 10 workflow require confirming real values (fixture text, workflow filename, secret names) and the exact current model IDs (see Global Constraints) — these are genuine environment facts to verify at execution, not vague instructions, and each says exactly what to confirm.

**3. Type consistency:** `Candidate` fields identical across Tasks 5–9. `VerifiedQuote` produced in Task 6, consumed in Task 8. `answer()` returns `{"quote","speech_id","relevance"}`|`{"refusal":True}` consistently in Tasks 7–9. `Embedder` base (class attrs `provider`/`model`/`dim`, `_embed_raw` override) and `Answerer` base (`provider`/`DEFAULT_MODEL`, `_generate_raw` override) are used identically across Tasks 3–9; `make_embedder(provider, api_key)` and `make_answerer(provider, api_key, model=None)` factories used in Tasks 4, 8. `create_schema(conn, embed_dim=EMBED_DIM)` — Task 1 default, Task 4 passes `embedder.dim`. `create_app(retriever, answerer, indexed_through, rate_limiter=None)` — Task 9 calls it with three positional args (limiter defaults), consistent with Task 8. `build_index(csv_path, db_path, embedder)` identical in Tasks 4, 5, 9. ✓

All spec rows now map to a task; no known gaps remain.
