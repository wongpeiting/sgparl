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


def _normalize_with_map(s: str) -> tuple[str, list[int]]:
    """Like normalize(), but also returns a list mapping each character of
    the normalized string back to its index in the original string `s`.

    Lowercasing and smart-quote/dash substitution are 1:1 (no length
    change), so only whitespace collapsing needs explicit tracking.
    """
    folded = s
    for k, v in _SMART.items():
        folded = folded.replace(k, v)
    # folded is still the same length as s (1:1 substitutions), so index i
    # in `folded` corresponds to index i in `s`.
    folded_lower = folded.lower()

    out_chars: list[str] = []
    index_map: list[int] = []
    i = 0
    n = len(folded_lower)
    # Skip leading whitespace (mirrors normalize()'s .strip()).
    while i < n and folded_lower[i].isspace():
        i += 1
    while i < n:
        c = folded_lower[i]
        if c.isspace():
            # Collapse the whole run into a single space, mapped to the
            # run's first original index.
            run_start = i
            while i < n and folded_lower[i].isspace():
                i += 1
            if i >= n:
                break  # trailing whitespace: mirrors .strip()
            out_chars.append(" ")
            index_map.append(run_start)
        else:
            out_chars.append(c)
            index_map.append(i)
            i += 1
    return "".join(out_chars), index_map


def is_verbatim(quote: str, passage_text: str) -> bool:
    q = normalize(quote)
    return bool(q) and q in normalize(passage_text)


def _exact_span(quote: str, passage_text: str) -> str | None:
    """Return the exact substring of `passage_text` that matches `quote`
    once both are normalized, or None if it cannot be recovered."""
    norm_quote = normalize(quote)
    if not norm_quote:
        return None
    norm_passage, index_map = _normalize_with_map(passage_text)
    start = norm_passage.find(norm_quote)
    if start == -1:
        return None
    end = start + len(norm_quote) - 1
    if end >= len(index_map):
        return None
    orig_start = index_map[start]
    orig_end = index_map[end] + 1  # +1 to make it an exclusive end index
    span = passage_text[orig_start:orig_end]
    if span not in passage_text:
        return None
    return span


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


def verify(quote: str, speech_id: str, candidates: list[Candidate]) -> "VerifiedQuote | None":
    match = next((c for c in candidates if c.speech_id == speech_id), None)
    if match is None or not is_verbatim(quote, match.text):
        return None
    exact = _exact_span(quote, match.text)
    if exact is None:
        return None
    return VerifiedQuote(
        quote=exact, speaker=match.speaker, date=match.date, party=match.party,
        official_link=match.official_link, source=match.source,
        status=match.status, speech_id=match.speech_id,
    )
