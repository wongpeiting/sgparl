import sqlite3

import sqlite_vec

EMBED_DIM = 768

PASSAGE_COLUMNS = [
    "speech_id", "text", "speaker", "date", "party", "gender",
    "official_link", "source", "status",
]


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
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
