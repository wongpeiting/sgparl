"""Split procedural record text away from the speech it was printed after.

Hansard prints the House's own record ("Question put, and agreed to.", "Bill accordingly read a Second time", "The House divided", "Adjourned accordingly at ...") without a speaker label, so a parser that carries the last speaker forward credits it to whoever spoke last.

The anchor phrases are adapted from Open Hansard's `_PROCEDURAL_LINE_ANCHORS` (openhansard/hansard-scraper, services/speech.py, MIT licence). Their rule: a turn-ending procedural line gets no speaker, and the unlabelled lines after it are procedural too, until the next printed speaker. Our rows already end at the next printed speaker, so the cut runs from the first turn-ending anchor to the end of the row.

Their turn-keeping lines ("Question proposed", "The same amendment ...") and "Mr X rose -" events keep the speaker and are left in place here.

Our stored text has no line breaks, so an anchor counts only at the start of the text or of a sentence: after . ! ? : ; or a closing quote or bracket, or inside the post-2012 "[()" wrapper.
"""

import re

_ANCHORS = (
    r"Question (?:put[.,]? and agreed to|again proposed)",
    r"Question put,? and negatived",
    r"(?:Original |Main )?[Qq]uestion put,? (?:and|an|arid|anti) (?:agreed|disagreed|negatived|resolved)",
    r"Question, put,? and agreed to",
    r"Question put: Ayes",
    r"Question put[.,]?\s*[\"“'‘]\s*That\b",
    r"Question accordingly (?:agreed|aggreed|negatived)",
    r"Question negatived",
    r"Division [Bb]ells? rung",
    r"The voting was as follows",
    r"Motion made,? and Question proposed",
    r"Bill accordingly read (?:a|the) (?:Second|Third|second|third) time",
    r"Bill accordingly (?:re)?committed",
    r"Bill (?:accordingly )?read a (?:Second|Third|second|third) time",
    r"Bill reported,? with(?:out)? (?:an )?[Aa]mendments?",
    r"Bill considered in Committee",
    r"Bill (?:presented and )?read the First [Tt]ime",
    r"Clause read a Second time and added to the Bill",
    r"A ?m{1,2}endments?(?: to the amendment)?,? by,? leave[.,]? [Ww]ithdrawn",
    r"Amendments? (?:accordingly )?(?:agreed to|negatived)",
    r"The sum of \$?[0-9,]+ [^.]{0,120}ordered to stand part",
    r"Clauses? [0-9A-Za-z, to and]{1,30} ordered to stand part",
    r"(?:The )?(?:Clause|Schedule)(?:, as amended,)? ordered to stand part",
    r"(?:First|Second|Third|Fourth|Fifth|Sixth|New) Schedule(?:, as amended,)? ordered to stand part",
    r"Parts? [IVXL]+\b[^.]{0,80}ordered to stand part",
    r"Motion (?:and Schedule(?: [A-Z])? )?(?:accordingly )?(?:committed to|considered in) (?:the )?Committee of Supply",
    r"(?:(?:First|Second|Third) [Rr]esolution|Resolutions?) (?:to be )?reported",
    r"Resolved[,.]",
    r"Order for (?:Second|Third) Reading read",
    r"Order read for",
    r"Adjourned according(?:ly)?\b",
    r"Thereupon,? (?:Mr|Mdm) (?:Deputy )?(?:Speaker|SPEAKER)",
    r"(?:Sitting|Debate) (?:according(?:ly)? )?(?:suspended|resumed)",
    r"Suspension of Sitting",
    r"(?:Amendments?|Notice of motion) handed in",
    r"No Member rising",
    r"(?:On question put, the|The) (?:[Hh]ouse|Assembly|Council|Committee) divided",
    r"Division taken",
    r"The following amendments? (?:also )?stood (?:on the Order Paper|in the names? of)",
    r"There being only one proposal, the Clerk",
    r"(?:Mr|Mdm|Madam) (?:Deputy )?Speaker,? went to the Chair",
    r"Then,? the Mace",
    r"The (?:Assembly|House|Council) resumed its sitting",
    r"The time allotted for [^.]{1,80}? having expired",
    r"(?:The )?(?:House|Assembly|Council) (?:immediately )?resolved itself into (?:a )?Committee",
    r"(?:Main |Original )Motion,? as amended,? agreed to",
)

# Start of text, or after sentence punctuation / closing quote or bracket, optionally inside "[(" or "[()" wrappers.
_BOUNDARY = r"(?:^|(?<=[.!?:;\"”’)\]])\s+|(?<=\s-)\s+)"
_PROCEDURAL_RE = re.compile(_BOUNDARY + r"(?P<cut>[\[(]*\s*\(?\)?\s*(?:" + "|".join(_ANCHORS) + r"))")


_BRACKETED_RE = re.compile(r"\[\(\).*?\(\)\]", re.S)


def _split_bracketed(text):
    """Post-2012: the record itself marks procedural text as "[() ... ()]"; lift exactly those segments."""
    segs = _BRACKETED_RE.findall(text)
    if not segs:
        return text, ""
    speech = re.sub(r"\s+", " ", _BRACKETED_RE.sub(" ", text)).strip()
    return speech, " ".join(s.strip() for s in segs)


_CHAIR_LABEL_RE = re.compile(r"\b(?:The Chairman|(?:Mr|Madam|Mdm) (?:Deputy )?Speaker)\s*:\s*")


def _own_label(text, start, label, name, chair=False):
    """Where the row's own speaker label reappears ("... (Mr Tharman Shanmugaratnam): "), as (label_start, speech_start).

    For a row credited to the presiding officer, the chair's role label ("Mr Speaker :", "The Chairman :") counts too."""
    if chair:
        m = _CHAIR_LABEL_RE.search(text, start)
        if m:
            named = _own_label(text, start, label, name)
            return named if named and named[0] < m.start() else (m.start(), m.end())
    for who in (label, name):
        if not isinstance(who, str) or len(who.strip()) < 3:
            continue
        m = re.compile(re.escape(who.strip()) + r"[^:.]{0,80}?:\s*").search(text, start)
        if m:
            # Back up over a role prefix such as "The Minister for Finance (Mr " that belongs to the label.
            head = text[start:m.start()]
            r = re.search(r"(?:\bThe [A-Z][^.:]{0,150}?\(\s*(?:Mr|Mrs|Ms|Mdm|Dr|Prof|Encik|Inche)?\.?\s*|\b(?:Mr|Mrs|Ms|Mdm|Madam|Dr|Prof|Encik|Inche)\.?\s*)$", head)
            return (start + r.start() if r else m.start()), m.end()
    return None


def split_procedural(text, label=None, name=None, chair=False, bracketed=False):
    """Return (speech, procedural); procedural is "" when nothing is moved.

    bracketed=True (post-2012 text, which marks the record as "[() ... ()]"): only those segments move. Otherwise (pre-2012) a turn-ending anchor starts a procedural run that lasts until the row's own speaker label reappears in the text, or to the end of the row.
    """
    if not isinstance(text, str) or not text:
        return text, ""
    if bracketed:
        return _split_bracketed(text)
    speech, proc, pos = [], [], 0
    while True:
        m = _PROCEDURAL_RE.search(text, pos)
        if not m:
            speech.append(text[pos:])
            break
        at = m.start("cut")
        speech.append(text[pos:at])
        resume = _own_label(text, at, label, name, chair)
        if resume is None:
            proc.append(text[at:])
            break
        proc.append(text[at:resume[0]])
        pos = resume[1]
    tidy = lambda parts: re.sub(r"\s+", " ", " ".join(p.strip() for p in parts if p.strip())).strip()
    return tidy(speech), tidy(proc)
