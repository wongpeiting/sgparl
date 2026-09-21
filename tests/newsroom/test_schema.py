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
