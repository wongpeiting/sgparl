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


def test_vector_search_failure_falls_back_to_keyword_only(tmp_path):
    class BrokenEmbedder(WordCountEmbedder):
        def embed(self, texts):
            raise RuntimeError("embeddings outage")

    r = Retriever(_build(tmp_path), WordCountEmbedder(api_key="x"))
    r.embedder = BrokenEmbedder(api_key="x")
    got = r.search("ElderShield")
    assert any(c.speech_id == "s1" for c in got)


def test_rejects_provider_mismatch(tmp_path):
    import pytest
    db = _build(tmp_path)                      # built with WordCountEmbedder (base/768)

    class OtherEmbedder(WordCountEmbedder):
        provider = "openai"
        dim = 1536
    with pytest.raises(ValueError):
        Retriever(db, OtherEmbedder(api_key="x"))
