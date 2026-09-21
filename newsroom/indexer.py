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
        # sqlite-vec's vec0 virtual table does not honor "OR REPLACE" conflict
        # resolution on its primary key (raises UNIQUE constraint failed even
        # with OR REPLACE) — delete-then-insert for the same idempotency.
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
