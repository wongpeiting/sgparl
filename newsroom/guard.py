import re
from dataclasses import dataclass

from newsroom.retriever import Candidate

# Map smart quotes and dashes to ASCII equivalents
_SMART = {
    "“": '"',  # LEFT DOUBLE QUOTATION MARK
    "”": '"',  # RIGHT DOUBLE QUOTATION MARK
    "‘": "'",  # LEFT SINGLE QUOTATION MARK
    "’": "'",  # RIGHT SINGLE QUOTATION MARK
    "–": "-",  # EN DASH
    "—": "-",  # EM DASH
}


def normalize(s: str) -> str:
    for k, v in _SMART.items():
        s = s.replace(k, v)
    return re.sub(r"\s+", " ", s).strip().lower()


def is_verbatim(quote: str, passage_text: str) -> bool:
    q = normalize(quote)
    return bool(q) and q in normalize(passage_text)


@dataclass
class VerifiedQuote:
    quote: str
    speaker: str
    date: str
    party: str
    official_link: str
    source: str
    status: str
    speech_id: str


def verify(quote: str, speech_id: str, candidates: list[Candidate]):
    match = next((c for c in candidates if c.speech_id == speech_id), None)
    if match is None or not is_verbatim(quote, match.text):
        return None
    return VerifiedQuote(
        quote=quote, speaker=match.speaker, date=match.date, party=match.party,
        official_link=match.official_link, source=match.source,
        status=match.status, speech_id=match.speech_id,
    )
