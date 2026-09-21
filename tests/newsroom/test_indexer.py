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
    fts_hits = conn.execute(
        "SELECT speech_id FROM passages_fts WHERE passages_fts MATCH 'ElderShield'"
    ).fetchall()
    assert fts_hits == [("s1",)]
