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
