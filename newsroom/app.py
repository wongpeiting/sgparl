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
        try:
            candidates = retriever.search(question, top_n=TOP_N)
        except Exception:
            return JSONResponse({"status": "refusal", "candidates": []})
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
