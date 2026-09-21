import pytest

from newsroom.retriever import Candidate
from newsroom import guard


def _cand(sid="s1", text="We will strengthen ElderShield for seniors.",
          speaker="Ong Ye Kung"):
    return Candidate(sid, text, speaker, "2024-05-07", "PAP", "M",
                     "http://link", "hansard", "official")


@pytest.mark.parametrize("quote,text,expected", [
    ("strengthen ElderShield", "We will strengthen ElderShield now.", True),
    ("Strengthen   ElderShield", "we will strengthen eldershield now.", True),  # ws+case
    ("“ElderShield”", '"ElderShield"', True),                                    # smart quotes
    ("boost ElderShield", "We will strengthen ElderShield.", False),            # paraphrase
    ("", "anything", False),                                                     # empty
])
def test_is_verbatim(quote, text, expected):
    assert guard.is_verbatim(quote, text) is expected


def test_verify_returns_attribution_from_candidate_not_caller():
    cands = [_cand(speaker="Ong Ye Kung")]
    vq = guard.verify("strengthen ElderShield", "s1", cands)
    assert vq is not None
    assert vq.speaker == "Ong Ye Kung"      # from the stored candidate
    assert vq.date == "2024-05-07"
    assert vq.official_link == "http://link"


def test_verify_rejects_paraphrase():
    assert guard.verify("boost ElderShield", "s1", [_cand()]) is None


def test_verify_rejects_unknown_speech_id():
    assert guard.verify("strengthen ElderShield", "sX", [_cand()]) is None


def test_verify_returns_exact_original_span_not_model_string():
    cands = [_cand(text="We will strengthen ElderShield for seniors.")]
    vq = guard.verify("we will  STRENGTHEN eldershield", "s1", cands)
    assert vq is not None
    assert vq.quote == "We will strengthen ElderShield"
    assert vq.quote in cands[0].text
