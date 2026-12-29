"""Documentary questions and answers embedded in early Hansard reports.

Notices link a *printed* question or answer to its author. They do not
establish who spoke on the floor. Keep the notice and basis for each link
in the event log, separate from the text of the contribution.
"""
from dataclasses import replace
import re

from sgparl.transcript import _INTRO, _space
from sgparl.utils import _PREFIXES


_NAME = rf"(?:{_PREFIXES}|Sir|Dato'|Datuk)\.?\s+[\w.'’/ -]{{1,100}}"
_OFFICE = (r"the (?:(?:Acting|Deputy|Prime|Senior|Second) )*"
           r"(?:Minister|Chief Secretary|Financial Secretary|Parliamentary Secretary)"
           r"(?: (?:for|to) [\w ,&'-]{2,120}?)?")
_ORDER = re.compile(
    rf"^Pursuant to Standing Order (?:No\.?\s*)?\d+(?:\s*\(\d+\))?\s*,\s*({_OFFICE}) "
    r"supplied the following answers?\s*[.:\-– ]*$", re.I)
_FURNISHED = re.compile(
    rf"^\*?\s*The following information was furnished by ({_OFFICE})\s*[:\-– ]*$", re.I)
_ABSENT = re.compile(
    rf"^({_OFFICE}),? not being present (?:\([^()]*\) )?to answer the questions?, "
    r"the following answers? (?:was|were) supplied\b", re.I)
_MEMBER = re.compile(
    r"^The Member for [^:]{1,140} not being present to ask the question, "
    r"the following answer was supplied\b", re.I)
_TARGET = re.compile(
    rf"\b(?:asked|to ask)\s+({_OFFICE})\s+(?:whether|what|if|when|why|how|where|who)\b", re.I)
_PREFACE = re.compile(
    rf"^({_NAME}), (?:pursuant to|with reference to) (?:his|her|the) repl(?:y|ies)\b", re.I)
_SUPPLIED = re.compile(
    r"^supplied the following (?:additional )?(?:answers?|information)"
    r"(?: on [^:]{1,40})?\s*:\s*[-–]?\s*", re.I)
_QUESTION = re.compile(r"^(?:\d{1,4}[.:)]?\s*)?(to\s*ask(?:\b|(?=the\b)).*)", re.I)
_ORDER_PAPER = re.compile(
    r"^The following Questions? for Oral Answers?.{0,30} stood on the Order Paper\b", re.I)
_PRINTED_QUESTION = re.compile(
    rf'^["“]?\s*({_NAME}):?\s+((?:to ask|asked)\s+the\b.*)$', re.I)


def _listed(pages):
    """Commas are part of some portfolios. Only semicolons delimit names."""
    for page in pages:
        for tr in page.find_all("tr"):
            cells = tr.find_all(["td", "th"], recursive=False)
            if len(cells) != 2 or _space(cells[0].get_text()).rstrip(":").lower() != "mps speaking":
                continue
            for label in _space(cells[1].get_text(" ")).split(";"):
                label = label.strip()
                if label:
                    yield label


def _holders(pages):
    for label in _listed(pages):
        match = re.fullmatch(rf"({_NAME})\s*\(([^()]+)\)", label, re.I)
        if match:
            yield label, match[1].strip(), match[2]


def _key(value):
    return _space(value.casefold().replace(".", "")).replace("developement", "development")


def _resolve(label, holders, *, by_name=False):
    """Use only a unique full match, never a substring or sole unrelated minister."""
    if not label:
        return "", "supplied_unresolved"
    if by_name:
        matches = {full for full, name, _ in holders if _key(name) == _key(label)}
    else:
        label = "The " + label[4:]
        key = _key(label[4:])
        matches = {full for full, _, role in holders if _key(role) in {key, "acting " + key}}
    if len(matches) == 1:
        return matches.pop(), "supplied_header"
    return label, "supplied_preface" if by_name else "supplied_office"


def _notice(e, kind="procedure"):
    return replace(e, kind=kind, text=e.source_text, speaker="", attribution="", group=0, language="")


def _answer(e, who, basis, group):
    return replace(e, kind="supplied_answer" if who else "unattributed", speaker=who,
                   attribution=basis, group=group if who else 0, language="", text=e.source_text)


def supplied_events(pages, section, events):
    """Revisit only reports containing a notice. Whole-sitting HTML can lack a section."""
    # Singular headings can yield OR/WR. Some full-sitting appendices
    # use OS for written questions or addenda.
    if section not in {"", "OA", "OR", "OS", "WA", "WR"}:
        return events
    supplied = any(
        "supplied" in e.source_text.lower() or "furnished by" in e.source_text.lower()
        for e in events)
    if not supplied and not any("stood in the name" in e.source_text.lower() for e in events):
        return events
    holders = list(_holders(pages)) if supplied else []
    output = []
    next_group = max((e.group for e in events), default=0)
    introduced = preface = target = ""
    multiple = has_question = False
    answer = question = None
    stale = printed_question = False
    for i, e in enumerate(events):
        raw = e.source_text
        intro = _INTRO.fullmatch(raw)
        if intro or (supplied and _ORDER_PAPER.match(raw)):
            introduced = intro[2] if intro and re.fullmatch(_NAME, intro[2], re.I) else ""
            multiple = bool(intro and intro[1].lower() == "questions")
            printed_question = not intro
            preface = target = ""
            answer = question = None
            stale = True
            output.append(_notice(e))
            continue

        # A column break can bisect the notice of the questioner's absence.
        notice = raw
        if raw.lower().startswith("question, the following answer was supplied") and (
                i >= 2 and events[i-1].kind == "page"):
            notice = events[i-2].source_text + " " + raw
            if _MEMBER.match(notice):
                output[-2] = _notice(output[-2])
        office = _ORDER.match(raw) or _ABSENT.match(raw) or _FURNISHED.match(raw)
        addition = _SUPPLIED.match(raw) if preface or section in {"WA", "WR"} else None
        if office or addition or _MEMBER.match(notice):
            if office:
                who, basis = _resolve(office[1], holders)
            elif addition:
                # A completely unlabelled passage may just be a reference
                # to earlier proceedings. Require a separate question cue.
                who, basis = _resolve(preface if has_question else "", holders, by_name=True)
            else:
                who, basis = (target, "supplied_target") if target else ("", "supplied_unresolved")
            next_group += 1
            answer = who, basis, next_group
            introduced = preface = target = ""
            question, printed_question = None, False
            stale = True
            # An addendum can start the answer on the same line as the notice.
            split = addition.end() if addition else len(raw)
            output.append(_notice(replace(e, source_text=raw[:split].rstrip())))
            if raw[split:]:
                output.append(_answer(replace(e, source_text=raw[split:]), *answer))
            continue

        lead = _PREFACE.match(raw) if supplied else None
        if lead:
            preface = lead[1]
            has_question = False
            answer = question = None
            introduced = target = ""
            stale = printed_question = True
            if e.attribution not in {"printed", "plain"}:
                e = _notice(e)
            else:
                e = replace(e, kind="addendum_preface")
        elif e.kind in {"label", "procedure", "heading", "time"}:
            answer = question = None
            if e.kind != "heading":
                introduced = ""
            if e.kind != "label":
                preface = ""
            if e.kind == "label":
                stale = False
            target = ""
        elif printed_question and re.fullmatch(r'["“”]|\d+[.)]', raw):
            e = _notice(e, "note")
        elif e.kind not in {"page", "table", "stage", "note"}:
            if e.attribution and e.attribution != "continued":
                answer = question = None
                stale = False
                introduced = target = ""
                if preface:
                    if has_question:
                        preface = ""
                    has_question = True
                printed = _PRINTED_QUESTION.match(raw) if printed_question else None
                if printed and _key(printed[1]) == _key(e.speaker):
                    e = replace(e, kind="question", text=printed[2])
                # A plain quotation of an earlier question in an addendum
                # has no independent turn here without a printed/comment cue.
                if preface and e.kind == "question" and e.attribution == "plain" and (
                        not i or events[i-1].kind != "label"):
                    e = replace(e, kind="quoted_question", group=0)
                    stale = True
            elif introduced and (body := _QUESTION.match(raw)):
                next_group += 1
                e = replace(e, kind="question", speaker=introduced, text=body[1],
                            group=next_group, attribution="introduced", language="")
                question = e
                if not multiple:
                    introduced = ""
            elif question and not _QUESTION.match(raw) and not question.text.endswith((".", "?", "!")) and (
                    events[i-1].kind == "page" or re.match(r"^\([a-z]\) ", raw, re.I)
                    or re.search(r"\d(?:st|nd|rd|th)?$", question.text)):
                e = replace(e, kind="question", speaker=question.speaker, text=raw,
                            group=question.group, attribution="continued", language="")
                question = e
            elif answer and not _QUESTION.match(raw):
                e = _answer(e, *answer)
            elif stale:
                # Never let the old speaker resume merely because the base
                # parser carried their name past an inserted documentary turn.
                e = _notice(e, "unattributed")
                if not raw.isupper():
                    introduced = ""
                answer = question = None
            if e.kind == "question" and (match := _TARGET.search(e.text)):
                target = "The " + match[1][4:]
        output.append(e)

    # Inserted and removed groups must leave chronological speech IDs.
    order = {}
    return [replace(e, group=order.setdefault(e.group, len(order) + 1)) if e.group else e
            for e in output]
