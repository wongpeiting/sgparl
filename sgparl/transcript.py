"""Read Hansard HTML in document order, retaining evidence outside speeches.

An event is one visible block (or a line within a block). A speaker and a
speech are different things. Keep structural and uncertain events available
to auditors without including them in an MP's word count.
"""
from dataclasses import dataclass
import re

from bs4 import Comment, Declaration, Doctype, NavigableString, ProcessingInstruction

from sgparl.utils import _PREFIXES, bare_member_name, get_mp_name
from sgparl.cos import DASH


_BLOCK = {"p", "div", "li", "blockquote", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}
_CHAIR = re.compile(
    r"(?:(?:The|Mr|Madam|Mdm|Ms|Dr|Mrs)\s*)?(?:(?:Temporary|Deputy)\s*){0,2}"
    r"(?:Speaker|Chairman|Chairperson|Chair)(?:\s*\(.*\))?", re.I)
_PERSON = re.compile(
    rf"^(?:{_PREFIXES}|Dato'|Datuk|Sir|Asst\.?\s*Prof\.?)\s+\S", re.I)
_ROLE = re.compile(
    r"^(?:The\s+)?(?:(?:Acting|Senior|Second|Deputy|Coordinating|Prime|Chief|First)\s+)*"
    r"(?:Minister|Parliamentary Secretary|Leader of (?:the House|the Opposition)|"
    r"Attorney-General|Clerk|President|Chairman|Speaker)\b", re.I)
_NAMED_OFFICE = re.compile(
    rf"The (?:(?:Deputy )?Government Whip|(?:Senior )?Parliamentary Secretaries to the Ministers [^:()]+)"
    rf" \((?:{_PREFIXES}) [^:()]+\)", re.I)
_GROUP = re.compile(r"(?:(?:An|Some|Several)\s+)?Hon(?:ourable|\.)?\s+Members?", re.I)
_TIME = re.compile(r"\d{1,2}[.:]\d{2}\s*[ap]\.?m\.?|12(?:[.:]00)?\s*noon", re.I)
_JOINT_MOTION = re.compile(
    r"^\[\(proc text\)\s*\*\s*The Motion (?:also (?:stood|stands) in|"
    r"was also entered on the Order Paper under) the names? of .+?\s*\(proc text\)\]$", re.I)
_PAGE = re.compile(r"(?:Page|Column)\s*:?\s*\d+[A-Za-z]?", re.I)
_HEAD = re.compile(r"^Head\s+[A-Z](?:\b|\s*[-–—])", re.I)
_PROCEDURE = re.compile(
    r"^(?:Question (?:put|proposed|again proposed|agreed to|negatived)\b|"
    r"(?:Motion|Amendments?),? (?:by leave,? )?(?:withdrawn|agreed to|negatived)\b|"
    r"(?:Main |Development )?Estimates (?:agreed|ordered)|The sum of .+ ordered to stand part|"
    r"Bill (?:accordingly |then )?read (?:a |the )?(?:First|Second|Third)|"
    r"Order (?:of the Day|for .+ read)|Resolved,?$|Sitting (?:accordingly )?(?:suspended|resumed)|"
    r"Adjourned accordingly|Debate (?:resumed|adjourned)|Committee (?:rose|resumed)|"
    r"The following questions were moved|at \d+[.:]\d+ [ap]m until|\[?\(proc text\))", re.I)
_QUESTION = re.compile(r"^(?:asked|to ask)\b", re.I)
_INTRO = re.compile(
    r"^The following (questions?) stood in the name of\s+(.+?)\s*[-–—−:]*$", re.I)
_NUMBERED_QUESTION = re.compile(r"^\d{1,4}[.)]?\s*to ask\b", re.I)
_IN_TEXT = re.compile(
    r"\b(?:said|says|told|asked|noted|replied|has|had|will|is|was|made|raised|gave|"
    r"stated|mentioned|proposed|explained|wrote|pointed|added|announced|suggested|"
    r"shared|should|would|quoted|articulated|replies|concludes|spoke|studied|"
    r"went on to say|put it well|boils down to|calls it|lessons from|laid down)\b", re.I)
_LANGUAGE = re.compile(r"^\(In (Mandarin|Malay|Tamil|English|Chinese)\)\s*:?\s*", re.I)
_BOTH_CUTS = re.compile(
    rf"^((?:{_PREFIXES}) [^,]+), you have two cuts\. Can you take both together\?$", re.I)
_LIST = re.compile(r"^\s*(?:\d{1,4}[.)]?\s*)?")
_CUT_MOTION = re.compile(
    r'^(?:Thank you, (?:Mr |Mdm )?Chair(?:man|person)?\. )?'
    r'(?:(?:Mr |Mdm |Madam )?(?:Chair(?:man|person)?|Deputy Chairman|Madam|Sir),?\s*)?'
    r'(?:Sir, )?(?:I (?:(?:beg|seek) to )?move,?\s*)?["“]?That the (?:total )?sum .*?'
    r'(?:be|to be) reduced by \$100[."” ]*$', re.I)
_MOVE_ONLY = re.compile(
    r'^(?:(?:Mr |Mdm |Madam )?(?:Chair(?:man|person)?|Deputy Chairman|Madam|Sir),?\s*)?'
    r'I (?:beg to )?move[,:. ]*$', re.I)
_CHAMBER = re.compile(
    r'\[(?:Laughter|Applause|Interruption|Interjections?|Hear,? hear|'
    r'Hon\.?\s+Members\s+say\s+["“]?(?:aye|no)["”]?)[. !]*\]', re.I)
_NOTE = re.compile(r"\[(?:[^\]]+ in the Chair|Please refer to [^\]]+?)\]", re.I)


def _space(text):
    return " ".join(text.replace("\ufeff", "").split())


def _turns(runs):
    """Recover a second explicit, bold label on a line after a sentence."""
    start = 0
    for i, (_, bold, _) in enumerate(runs):
        if not i or not bold or runs[i-1][1]:
            continue
        before = _space("".join(v for v, _, _ in runs[start:i]))
        if not before.endswith((".", "?", "!")):
            continue
        tail = _space("".join(v for v, _, _ in runs[i:]))
        label, _, match = _label(runs[i:], tail)
        if match == "printed" and tail[len(label):].lstrip().startswith(":"):
            yield runs[start:i]
            start = i
    yield runs[start:]


def _split_chamber(line):
    """Separate bracketed chamber events without losing formatting on either side."""
    raw = "".join(run[0] for run in line)
    start = 0
    for match in _CHAMBER.finditer(raw):
        if _space(raw[start:match.start()]):
            yield _slice_runs(line, start, match.start())
        yield [(match[0], False, False)]
        start = match.end()
    if _space(raw[start:]):
        yield _slice_runs(line, start, len(raw)) if start else line


def _slice_runs(line, start, end):
    offset = 0
    result = []
    for value, bold, italic in line:
        stop = offset + len(value)
        if offset < end and stop > start:
            result.append((value[max(start-offset, 0):end-offset], bold, italic))
        offset = stop
    return result


def _blocks(root):
    """Flatten each text node once. Do not insert spaces inside split words."""
    runs = []
    paragraph = 0
    source = "text"

    def flush():
        nonlocal paragraph
        if runs and _space("".join(r[0] for r in runs)):
            for turn in _turns(runs):
                for line in _split_chamber(turn):
                    paragraph += 1
                    yield paragraph, source, line
        runs.clear()

    def walk(node, bold=False, italic=False):
        nonlocal source
        if isinstance(node, (Comment, Declaration, Doctype, ProcessingInstruction)):
            return
        if isinstance(node, NavigableString):
            runs.append((str(node), bold, italic))
            return
        tag = node.name
        if tag in {"head", "script", "style", "template", "noscript"}:
            return
        if tag == "br":
            yield from flush()
            return
        parent = source
        if tag in _BLOCK:
            yield from flush()
            # The earlier portal often styles an ordinary paragraph as
            # hcHeading. A paragraph nested inside a table is still a cell.
            if parent == "tr" or tag == "tr":
                source = "tr"
            elif "hcHeading" in node.get("class", []):
                source = "hcHeading"
            else:
                source = tag
        if tag in {"td", "th"}:
            runs.append((" ", False, False))
        for child in node.children:
            yield from walk(child, bold or tag in ("b", "strong"),
                            italic or tag in ("i", "em", "u"))
        if tag in _BLOCK:
            yield from flush()
            source = parent

    yield from walk(root)
    yield from flush()


def _is_label(value):
    return bool(value and len(value) <= 240 and (
        _CHAIR.fullmatch(value) or _ROLE.match(value) or _NAMED_OFFICE.fullmatch(value)
        or _PERSON.match(value) or _GROUP.fullmatch(value)))


def _label(runs, raw, *, budget_section=None):
    """Only recognise a label at the beginning, optionally after a question number."""
    short = _LIST.sub("", raw)
    # Work on leading bold runs, including adjacent fragments and nested spans.
    prefix = ""
    for value, bold, _ in runs:
        if not bold and _space(value) and not (
                not _space(prefix) and _LIST.fullmatch(value)):
            break
        prefix += value
    candidate = _LIST.sub("", _space(prefix))
    if candidate:
        # A colon can be inside, outside or styled with the label.
        name = candidate.partition(":")[0].strip()
        if _is_label(name) and short.startswith(name) and not _IN_TEXT.search(name):
            tail = short[len(name):].lstrip()
            if not tail or tail.startswith(":") or _QUESTION.match(tail):
                return name, tail.removeprefix(":").strip(), "printed"
        # A few COS turns omit the honorific. Require a bold, colon-delimited
        # name and seat, and a separate titled label for the same person in
        # this section. A title-cased heading alone is insufficient.
        if budget_section is not None and raw.startswith(name):
            tail = raw[len(name):].lstrip()
            member = bare_member_name(name) if tail.startswith(":") else ""
            if member:
                for tag in budget_section.find_all(["b", "strong"]):
                    other = _space(tag.get_text()).partition(":")[0].strip()
                    if _PERSON.match(other) and get_mp_name(other) == member:
                        return name, tail[1:].strip(), "printed"
    # Do not interpret "Mr Speaker, ...", a quoted name, a ratio, or a
    # reference to a minister in ordinary prose as a fresh speaker.
    # In an ongoing reply, "Ms X asked the Ministry ..." reports a request.
    # An unstyled parliamentary question instead addresses an office holder.
    plain = re.match(r"^([^:]{2,165}?)(?:\s*:\s*|\s+(?=(?:asked|to ask)\s+the\s+"
                     r"(?:(?:Prime|Deputy|Acting|Senior|Second)\s+)*(?:Minister|Speaker)\b))(.+)$",
                     short, re.I)
    if plain:
        name, tail = plain.groups()
        name = name.strip()
        if (_is_label(name) and "," not in name and not _IN_TEXT.search(name)
                and not re.search(r"\b(?:also|further|have)$", name, re.I)
                and not re.search(r"\d$", name)):
            return name, tail.strip(), "plain"
    return "", raw, ""


@dataclass
class Event:
    number: int
    source_text: str
    kind: str
    text: str
    speaker: str = ""
    attribution: str = ""
    heading: str = ""
    language: str = ""
    group: int = 0


def _return_to_member(request, reply, following):
    """Require evidence on both sides of a brief, explicitly labelled chair turn."""
    language = _LANGUAGE.match(following)
    if language:
        if (re.fullmatch(r"(?:Yes, please|Please do)\.", reply, re.I)
                and re.search(r"\b(?:continue(?: my speech)?|say a few words) in "
                              + language[1] + r"(?:, please)?[.?]$", request, re.I)):
            return True
        # A handout query can interrupt a multilingual speech. The
        # resumed text addresses the chair and refers to the same table.
        if (re.search(r"\bfor you to proceed with your speech\?$", reply, re.I)
                and re.search(r"\bChairman, this table\b", following, re.I)):
            return True
    return bool(re.search(r"\bmay I display (?:some )?slides\b.*\?$", request, re.I)
                and re.fullmatch(r"Yes, please\. \[Slides were shown to hon Members\.[^]]*\]", reply, re.I)
                and re.match(r"^First, look at\b", following, re.I))


def iter_events(soup, *, budget=False):
    """Visit visible blocks in source order. State never crosses report boundaries."""
    current = heading = language = ""
    group = 0
    start = True
    after_heading = False
    introduced = ""
    multiple = False
    previous_speech = resume = None
    paired_member = ""
    for n, tag, runs in _blocks(soup):
        # A boundary, intervening event or new label cancels a return.
        prior, candidate = previous_speech, resume
        previous_speech = resume = None
        raw = _space("".join(t[0] for t in runs))
        emphasis = all(b or i or not _space(s) for s, b, i in runs)
        label, body, attribution = _label(runs, raw, budget_section=soup if budget else None)
        if tag == "tr":
            yield Event(n, raw, "table", raw, heading=heading)
            introduced = ""
            start = True
            continue
        if _TIME.fullmatch(raw) or _PAGE.fullmatch(raw):
            yield Event(n, raw, "time" if _TIME.fullmatch(raw) else "page", raw, heading=heading)
            continue
        if _NOTE.fullmatch(raw) or _CHAMBER.fullmatch(raw):
            yield Event(n, raw, "stage", raw, heading=heading)
            # A change of presiding officer can interrupt a member mid-speech
            # (7 May 2024). It ends the old chair's turn, not the member's.
            if "in the chair" in raw.lower() and _CHAIR.fullmatch(current):
                current = language = ""
                start = True
            continue
        # An absent member's tabled question can be introduced on a
        # separate procedural line. Keep printed evidence of that linkage.
        intro = _INTRO.fullmatch(raw)
        if intro and _is_label(intro[2]):
            introduced = intro[2]
            multiple = intro[1].lower() == "questions"
            current = language = ""
            start = True
            yield Event(n, raw, "procedure", raw, heading=heading)
            continue
        if not label and _NUMBERED_QUESTION.match(raw):
            if not introduced:
                current = language = ""
                start = True
                yield Event(n, raw, "unattributed", raw, heading=heading)
                continue
            label, body, attribution = introduced, _LIST.sub("", raw), "introduced"
            if not multiple:
                introduced = ""
        elif label or _PROCEDURE.match(raw) or _HEAD.match(raw):
            introduced = ""
        if not label and _PROCEDURE.match(raw):
            paired_member = ""
            if _JOINT_MOTION.fullmatch(raw):
                # A footnote credits another mover, who has not taken the floor.
                yield Event(n, raw, "note", raw, heading=heading)
                continue
            yield Event(n, raw, "procedure", raw, heading=heading)
            if not re.match(r"^(?:\[\(proc text\)\s*)?Question proposed\b", raw, re.I):
                current = language = heading = ""
            start = True
            continue
        prose = tag == "h6" and (len(raw) > 160 or re.fullmatch(r'["“].+[.!?]["”]', raw))
        continued_head = budget and re.fullmatch(rf"Head [A-Z] \(cont\.?\)\s*{DASH}", raw, re.I)
        if not label and not prose and (continued_head or (tag.startswith("h") and tag[1:].isdigit()) or
                          (tag == "hcHeading" and len(raw) <= 150) or
                          (emphasis and len(raw) <= 220 and
                           (budget or raw.isupper()) and not raw.endswith((".", "?", "!")))):
            heading = raw
            introduced = ""
            yield Event(n, raw, "heading", raw, heading=heading)
            # One COS turn can span several subject headings. Distinguish
            # this weaker inference from a printed label. A new head, major
            # section or presiding officer cannot establish a continuation.
            # Some second headings are plain italic paragraphs. Require
            # an explicit invitation to take two cuts together.
            paired = bool(paired_member and tag == "p" and emphasis and current
                          and (current + " ").casefold().startswith(paired_member.casefold() + " "))
            if not _CHAIR.fullmatch(current) or _HEAD.match(raw):
                paired_member = ""
            after_heading = bool(budget and current and (tag in {"h6", "hcHeading"} or paired)
                                 and not _HEAD.match(raw) and not _CHAIR.fullmatch(current)
                                 and not _GROUP.fullmatch(current))
            if not after_heading:
                current = language = ""
            start = True
            continue
        if label:
            if _CHAIR.fullmatch(label):
                invitation = budget and _BOTH_CUTS.fullmatch(body)
                paired_member = invitation[1] if invitation else ""
                if prior:
                    resume = (*prior, body)
            elif current:
                paired_member = ""
            # Some older Hansard labels place "(In Mandarin)" before the
            # colon. Store it as language evidence, not part of the name.
            suffix = re.search(r"\s+(\(In (?:Mandarin|Malay|Tamil|English|Chinese)\))$", label, re.I)
            if suffix:
                label, body = label[:suffix.start()], suffix[1] + " " + body
            # A cut heading does not name the chair's intervention or the
            # ensuing ministerial reply. The original heading event remains.
            if budget and (_CHAIR.fullmatch(label) or _NAMED_OFFICE.fullmatch(label) or re.search(
                    r"\b(?:Minister|Parliamentary Secretary|Leader of the House)\b", label, re.I)):
                heading = ""
            after_heading = False
            if label != current or _QUESTION.match(body):
                start = True
            current = label
            language = ""
            if not body:
                yield Event(n, raw, "label", raw, current, attribution, heading)
                start = True
                continue
        elif (candidate and _CHAIR.fullmatch(current)
              and _return_to_member(candidate[1], candidate[2], body)):
            current, language, start = candidate[0], "", True
            attribution = "resumed_after_chair"
        elif current:
            attribution = "after_heading" if after_heading else "continued"
        else:
            yield Event(n, raw, "unattributed", raw, heading=heading)
            continue
        if budget and (_CUT_MOTION.fullmatch(body) or _MOVE_ONLY.fullmatch(body)):
            yield Event(n, raw, "motion", body, current, attribution, heading)
            start = True
            continue

        match = _LANGUAGE.match(body)
        if match:
            language = match[1]
            body = body[match.end():].strip()
        body = re.sub(r"^\[Please refer to [^\]]*?Vernacular Speech\.?\]\s*", "", body, flags=re.I)
        if not body:
            yield Event(n, raw, "note", raw, heading=heading, language=language)
            continue
        if start:
            group += 1
            start = False
        kind = "chair" if _CHAIR.fullmatch(current) else "speech"
        if _GROUP.fullmatch(current):
            kind = "interjection"
        elif label and _QUESTION.match(body):
            kind = "question"
        if kind == "speech":
            previous_speech = (current, body)
        yield Event(n, raw, kind, body, current, attribution, heading, language, group)
