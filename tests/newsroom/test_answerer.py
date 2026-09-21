from newsroom.retriever import Candidate
from newsroom import answerer


def _cand(sid, text):
    return Candidate(sid, text, "Ong Ye Kung", "2024-05-07", "PAP", "M",
                     "http://l", "hansard", "official")


def test_build_prompt_includes_speech_ids_and_ban():
    p = answerer.build_prompt("What about ElderShield?",
                              [_cand("s1", "We will strengthen ElderShield.")])
    assert "s1" in p
    assert "ElderShield" in p
    assert "outside" in p.lower() or "prior knowledge" in p.lower()


def test_parse_response_valid():
    out = answerer.parse_response('{"quote":"a","speech_id":"s1","relevance":"x"}')
    assert out["quote"] == "a" and out["speech_id"] == "s1"


def test_parse_response_refusal():
    assert answerer.parse_response('{"refusal": true}') == {"refusal": True}


def test_parse_response_garbage_becomes_refusal():
    assert answerer.parse_response("not json") == {"refusal": True}


def test_make_answerer_selects_provider_and_default_model():
    g = answerer.make_answerer("gemini", "x")
    o = answerer.make_answerer("openai", "x")
    assert isinstance(g, answerer.GeminiAnswerer) and g.model == "gemini-3.8-flash"
    assert isinstance(o, answerer.OpenAIAnswerer) and o.model == "gpt-5.6-luna"
    import pytest
    with pytest.raises(ValueError):
        answerer.make_answerer("nope", "x")


class ValidAnswerer(answerer.Answerer):
    def _generate_raw(self, prompt):
        return '{"quote":"strengthen ElderShield","speech_id":"s1","relevance":"y"}'


def test_answer_happy_path():
    a = ValidAnswerer(api_key="x")
    out = a.answer("q", [_cand("s1", "We will strengthen ElderShield.")])
    assert out["speech_id"] == "s1"


class FlakyAnswerer(answerer.Answerer):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.calls = 0

    def _generate_raw(self, prompt):
        self.calls += 1
        if self.calls == 1:
            return "garbage"
        return '{"quote":"a","speech_id":"s1","relevance":"y"}'


def test_answer_retries_once_on_malformed():
    a = FlakyAnswerer(api_key="x")
    out = a.answer("q", [_cand("s1", "a")])
    assert a.calls == 2
    assert out["speech_id"] == "s1"
