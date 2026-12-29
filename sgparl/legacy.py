"""Read old sitting HTML. A document wrapper can be a page or a new report."""

from hashlib import sha256
import re

import pandas as pd
from bs4 import BeautifulSoup, Comment, Declaration, Doctype, NavigableString, ProcessingInstruction

from sgparl.enrich import resolve_role_titles
from sgparl.parse import _grouped
from sgparl.transcript import (
    Event, _CHAIR, _CHAMBER, _GROUP, _LANGUAGE, _NOTE, _PROCEDURE, _QUESTION,
    _TIME, _space, _split_chamber,
)
from sgparl.utils import (
    _PREFIXES, calc_number_of_sentences, calc_number_of_syllables,
    count_words_and_characters, get_mp_name,
)


_PERSON = re.compile(
    rf"(?:{_PREFIXES}|Sir|Dato'|Datuk)\.?\s+(?:\(NS\)\s+)?[\w.'’/ \[\]‐‑-]+(?:\s*\([^:]*\))?",
    re.I,
)
_OFFICE = re.compile(
    r"The (?:Minister|Deputy|Senior|Prime|Chief|Acting|Parliamentary|Chairman|Speaker|"
    r"Second|First|Assistant|Attorney-General|Financial Secretary|Leader of)\b[^:]*"
    r"|His Excellency the Governor", re.I,
)
_COLUMN = re.compile(r"(?:Page|Column)(?: No\.?)?\s*:?\s*\d+[A-Za-z]?", re.I)
_LANGUAGE_SUFFIX = re.compile(r"\s*(\(In (?:Mandarin|Malay|Tamil|English|Chinese)\))$", re.I)
_QUOTE = re.compile(r"\bquote (?:the )?Hansard\b.*[:–-]$", re.I)
_SECTION = {
    "ORAL ANSWERS TO QUESTIONS": "OA", "WRITTEN ANSWERS TO QUESTIONS": "WA",
    "BILLS": "BI", "MOTIONS": "MO", "MINISTERIAL STATEMENTS": "MI", "BUDGET": "BU",
}
_BLOCK = {"body", "div", "p", "li", "br", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"}


def _speaker(label):
    return len(label) <= 240 and (
        _PERSON.fullmatch(label) or _OFFICE.fullmatch(label) or _GROUP.fullmatch(label)
    )


def _reports(html):
    """Only reset the speaker on a real topic boundary, not an unlabelled page."""
    pages = []
    for block in re.split(r"<html\b[^>]*>", html, flags=re.I):
        if not block.strip():
            continue
        soup = BeautifulSoup("<html>" + block, "html.parser")
        body = soup.find("body")
        if not body:
            continue
        fields = {m["name"].lower(): _space(m.get("content", ""))
                  for m in soup.find_all("meta", attrs={"name": True})}
        # Late V1 documents put the header in a table instead of meta tags.
        for tr in body.find_all("tr"):
            cells = tr.find_all(["td", "th"], recursive=False)
            if len(cells) == 2:
                field = _space(cells[0].get_text()).rstrip(":").lower()
                if field in {"title", "section name", "sitting date", "mps speaking"}:
                    fields.setdefault(field, _space(cells[1].get_text(" ")))
        title = fields.get("title", "")
        section = fields.get("sect_name") or fields.get("section name", "")
        # A continuation can contain the word PRESENT in running prose.
        # Restrict the attendance exception to a roll heading.
        if not title and not section and re.search(
                r"(?m)^(?:PRESENT|ABSENT)\s*[:–—-]?\s*(?:$|(?:Mr|Mrs|Ms|Mdm|Dr|Prof)\b)",
                body.get_text("\n", strip=True)[:250]):
            continue
        if not title and not section and not fields.get("sit_date") and not fields.get("sitting date"):
            if pages:
                pages.append(body)
                continue
            # No metadata. Never promote the first speaker to a report title.
            first = body.find(["h1", "h2", "h3", "h4", "h5", "h6", "b", "strong"])
            if first:
                value = _space(first.get_text())
                if value.isupper() and not _speaker(value.rstrip(":")) and not _COLUMN.fullmatch(value):
                    title = value
        if pages:
            yield previous, section_type, pages
        previous = title
        section_type = next((v for k, v in _SECTION.items() if k in section.upper()),
                            section[:2].upper())
        pages = [body]
    if pages:
        yield previous, section_type, pages


def _tokens(node, bold=False, italic=False):
    """Emit visible text once, retaining the hidden speaker cues and rule boundaries."""
    if isinstance(node, Comment):
        label = _space(re.sub(r"^MP_NAME\s*:\s*", "", node.strip(), flags=re.I)).rstrip(":")
        if _speaker(label) or re.match(r"^MP_NAME\s*:", node.strip(), re.I):
            yield "comment", label
    elif isinstance(node, (Declaration, Doctype, ProcessingInstruction)):
        return
    elif isinstance(node, NavigableString):
        yield "text", (str(node), bold, italic)
    elif node.name in {"script", "style", "template", "noscript"}:
        return
    elif node.name == "hr":
        yield "rule", ""
    elif node.name == "table" or "fns" in node.get("class", []):
        yield "table" if node.name == "table" else "note", _space(node.get_text(" "))
    else:
        block = node.name in _BLOCK
        if block:
            yield "break", ""
        if node.name in {"b", "strong"}:
            # Inline labels can follow speech on the same line.
            value = _space(node.get_text())
            following = node.next_sibling
            if (_speaker(value.rstrip(":")) and
                    (value.endswith(":") or (isinstance(following, NavigableString)
                                              and following.lstrip().startswith(":")))):
                yield "label_start", ""
        for child in node.children:
            yield from _tokens(child, bold or node.name in {"b", "strong"},
                               italic or node.name in {"i", "em", "u"} or
                               "hcHeading" in node.get("class", []))
        if block:
            yield "break", ""


def _lines(pages):
    for page in pages:
        runs = []
        for kind, value in _tokens(page):
            if kind == "text":
                runs.append(value)
                continue
            if runs:
                line = _space("".join(x for x, _, _ in runs))
                if kind == "label_start" and (line.endswith("(") or re.fullmatch(r"\d+[.)]?", line)):
                    continue
                for part in _split_chamber(runs):
                    styled = all(b or i or not x.strip() for x, b, i in part)
                    printed = _space("".join(x for x, b, _ in part if b))
                    yield "line", _space("".join(x for x, _, _ in part)), printed, styled
                runs.clear()
            if kind not in {"break", "label_start"}:
                yield kind, value, False, False


def _label(raw, printed, pending):
    """A printed member span need not be bold. Guard against references in prose."""
    line = re.sub(r"^\d{1,4}[.)]?\s+", "", raw)
    if printed and _speaker(printed) and line.lower().startswith(printed.lower() + ", pursuant to"):
        return printed, line[len(printed):]
    candidate, colon, body = line.partition(":")
    if not colon:
        question = re.match(r"^(.{2,240}?)\s+((?:asked|to ask)\s+the\b.*)$", line, re.I)
        # Some old labels end with a period before a direct address to the chair.
        dot = re.match(r"^((?:Mr|Ms|Dr|Mrs) [\w'’ -]+)\. ((?:Mr (?:Deputy )?Speaker|Sir),.*)$", line)
        if question or dot:
            candidate, body = (question or dot).groups()
        elif printed != line:
            return "", raw
    candidate = candidate.strip()
    lang = _LANGUAGE_SUFFIX.search(candidate)
    if lang:
        candidate = candidate[:lang.start()].strip()
        body = lang[1] + ": " + body
    if pending and colon and not lang and (not candidate or re.fullmatch(r"\([^()]+\)", candidate)):
        return pending, body.strip()
    # Keep the original bold label when the constituency sits outside it.
    if printed and candidate.startswith(printed) and _PERSON.fullmatch(printed):
        if re.fullmatch(r"\s*\([^()]+\)", candidate[len(printed):]):
            candidate = printed
    if not _speaker(candidate) or re.search(
            r"\b(?:said|asked|says|will|has|had|noted|replied|is|was|told|spoke|mentioned|"
            r"would|rose|should|gave|proposed|made|being|not)\b", candidate, re.I):
        return "", raw
    if not colon and _GROUP.fullmatch(candidate):
        return "", raw
    # A hidden comment may supply an office missing from the visible label.
    if pending and get_mp_name(pending) == get_mp_name(candidate) != "":
        if not _OFFICE.fullmatch(candidate) and not _CHAIR.fullmatch(candidate):
            candidate = pending
    return candidate, body.strip()


def _events(pages):
    speaker = pending = heading = language = ""
    group = 0
    start = True
    rule = footnote = quoting = notices = False
    for kind, raw, printed, styled in _lines(pages):
        if kind == "rule":
            rule, footnote = not footnote, False
            continue
        if kind == "comment":
            rule = footnote = False
            if _speaker(raw):
                notices = False
                if raw != speaker:
                    quoting = False
                pending, speaker, language, start = raw, raw, "", True
                yield Event(0, "", "label", raw, raw, "comment", heading)
            continue
        if kind != "line":
            if raw:
                yield Event(0, raw, kind, raw, heading=heading)
            continue
        if _COLUMN.fullmatch(raw) or _TIME.fullmatch(raw):
            footnote = rule = False
            yield Event(0, raw, "page" if _COLUMN.fullmatch(raw) else "time", raw, heading=heading)
            continue
        if rule:
            footnote = bool(re.match(r"^(?:[*†‡#^]|\d+[.)]?\s)", raw))
            rule = False
        if footnote and (styled or (printed and _speaker(raw.partition(":")[0]))):
            footnote = False
        if footnote or re.match(r"^\*Cols?\.", raw, re.I):
            yield Event(0, raw, "note", raw, heading=heading)
            continue
        if _NOTE.fullmatch(raw) or _CHAMBER.fullmatch(raw):
            yield Event(0, raw, "stage", raw, heading=heading)
            continue
        # A member reading earlier proceedings may quote a whole exchange.
        # Within it, plain "Mr X:" lines belong to the reader.
        label, body = ("", raw) if quoting and not printed else _label(raw, printed, pending)
        if speaker and (_QUOTE.search(raw) or raw.startswith(("'", "‘"))):
            quoting = True
        if quoting and re.search(r"(?<!-)['’]\.?$", raw):
            quoting = False
        if re.search(r"\bamendments were not proceeded with\b", raw, re.I):
            notices = True
        if notices and (not label or not body):
            yield Event(0, raw, "procedure", raw, heading=heading)
            continue
        notices = False
        if not label and (_PROCEDURE.match(raw) or re.fullmatch(
                r"\[?\(?proc text\)?\]?|(?:Mr|Dr|Ms|Mrs) [^:]+ rose\s*[-–—]?", raw, re.I)):
            yield Event(0, raw, "procedure", raw, heading=heading)
            if not re.match("Question proposed", raw, re.I):
                speaker = pending = language = heading = ""
            start = True
            continue
        if not label and ((styled and len(raw) <= 220 and not raw.endswith((".", "?", "!")))
                          or re.fullmatch(r"Head \w+\s*[-–—]", raw, re.I)):
            heading = raw
            yield Event(0, raw, "heading", raw, heading=heading)
            continue
        if label:
            if _CHAIR.fullmatch(label) or _OFFICE.fullmatch(label):
                heading = ""
            speaker, language, start = label, "", True
            attribution = "printed" if printed else "plain"
        elif pending:
            attribution = "comment"
        elif speaker:
            attribution = "continued"
        else:
            yield Event(0, raw, "unattributed", raw, heading=heading)
            continue
        pending = ""
        if not body:
            yield Event(0, raw, "label", raw, speaker, attribution, heading)
            continue
        language_match = _LANGUAGE.match(body)
        if language_match:
            language = language_match[1]
        if start:
            group += 1
            start = False
        kind = ("chair" if _CHAIR.fullmatch(speaker) else "interjection" if _GROUP.fullmatch(speaker)
                else "question" if _QUESTION.match(body) else "speech")
        yield Event(0, raw, kind, body, speaker, attribution, heading, language, group)


def parse_topics_and_speeches(html, date, *, with_events=False):
    """Legacy topic and speech lists, optionally with modern-compatible event rows."""
    topics, speeches, trace = [], [], []
    digest = sha256(html.encode()).hexdigest() if with_events else ""
    for order, (title, section, pages) in enumerate(_reports(html), 1):
        topic_id = f"{date}-T-{order:03d}"
        topics.append(dict(topic_id=topic_id, date=date, topic_order=order,
                           title=title[:200], section_type=section))
        events = list(_events(pages))
        ids = {}
        for group, speaker, text in _grouped(events):
            ids[group] = f"{topic_id}-S-{group:05d}"
            words, chars = count_words_and_characters(text)
            speeches.append(dict(
                date=date, speech_id=ids[group], topic_id=topic_id, speech_order=group,
                member_name_original=speaker, member_name=get_mp_name(speaker),
                text=text, num_words=words, num_characters=chars,
                num_sentences=calc_number_of_sentences(text), num_syllables=calc_number_of_syllables(text),
            ))
        if with_events:
            for number, e in enumerate(events, 1):
                trace.append(dict(
                    date=date, topic_id=topic_id, report_id="", source_sha256=digest,
                    event_order=number, kind=e.kind, heading=e.heading, member_name_original=e.speaker,
                    attribution=e.attribution, language=e.language, text=e.text,
                    speech_id=ids.get(e.group, ""), source_text=e.source_text,
                ))
    # This public function has historically returned role columns. Never
    # expose placeholder False values to callers that bypass the CLI.
    if speeches:
        speeches = resolve_role_titles(pd.DataFrame(speeches)).to_dict("records")
    return (topics, speeches, trace) if with_events else (topics, speeches)
