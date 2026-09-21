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
