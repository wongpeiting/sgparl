import sqlite_vec

from newsroom import schema


class Embedder:
    """Base class. Subclasses set provider/model/dim and implement _embed_raw."""
    provider = "base"
    model = None
    dim = schema.EMBED_DIM
    batch_size = 100   # provider embed APIs cap texts per request; chunk to it

    def __init__(self, api_key: str):
        self.api_key = api_key
        self._client = None

    def _embed_raw(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vecs: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            chunk_vecs = self._embed_raw(texts[i:i + self.batch_size])
            for v in chunk_vecs:
                if len(v) != self.dim:
                    raise ValueError(f"expected dim {self.dim}, got {len(v)}")
            vecs.extend(chunk_vecs)
        return vecs


class GeminiEmbedder(Embedder):
    provider = "gemini"
    model = "gemini-embedding-001"   # verified 2026-09-21; text-embedding-004 is retired (404)
    dim = 768                        # gemini-embedding-001 defaults to 3072; pin to 768 below

    def _client_lazy(self):
        if self._client is None:
            from google import genai
            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def _embed_raw(self, texts):
        from google.genai import types
        resp = self._client_lazy().models.embed_content(
            model=self.model, contents=texts,
            config=types.EmbedContentConfig(output_dimensionality=self.dim))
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
