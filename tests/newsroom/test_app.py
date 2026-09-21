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


class RaisingRetriever:
    def search(self, query, top_n=6):
        raise RuntimeError("retrieval outage")


def test_ask_returns_refusal_not_500_when_retrieval_fails():
    app = create_app(RaisingRetriever(), FakeAnswerer({"refusal": True}),
                     indexed_through="2024-05-07")
    r = TestClient(app).post("/ask", data={"question": "ElderShield?"})
    assert r.status_code == 200
    assert r.json()["status"] == "refusal"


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
