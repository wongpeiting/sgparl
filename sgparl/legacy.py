"""Read old sitting HTML. A document wrapper can be a page or a new report."""

from hashlib import sha256
import re

import pandas as pd
from bs4 import BeautifulSoup, Comment, Declaration, Doctype, NavigableString, ProcessingInstruction

from sgparl.enrich import resolve_role_titles
from sgparl.corrections import apply_reviews
from sgparl.cos import is_budget_title
from sgparl.documents import document_events
from sgparl.parse import _grouped
from sgparl.supplied import _listed, supplied_events
from sgparl.transcript import (
    Event, _CHAIR, _CHAMBER, _CUT_MOTION, _GROUP, _LANGUAGE, _MOVE_ONLY, _NOTE, _PROCEDURE, _QUESTION,
    _TIME, _space, _split_chamber,
)
from sgparl.utils import (
    _PREFIXES, calc_number_of_sentences, calc_number_of_syllables,
    count_words_and_characters, get_mp_name,
)


_PERSON = re.compile(
    rf"(?:{_PREFIXES}|Sir|Dato'|Datuk|Asst\.?\s*Prof)\.?\s+(?:\(NS\)\s+)?[\w.'’/ \[\]‐‑-]+(?:\s*\([^:]*\))?",
    re.I,
)
_OFFICE = re.compile(
    r"The (?:Minister|Deputy|Senior|Prime|Chief|Acting|Parliamentary|Chairman|Speaker|"
    r"Second|First|Assistant|Attorney-General|Financial Secretary|Leader of)\b[^:]*"
    r"|The President(?: \([^:()]+\))?|His Excellency the Governor", re.I,
)
_COLUMN = re.compile(r"(?:Page|Column)(?: No\.?)?\s*:?\s*\d+[A-Za-z]?", re.I)
_LANGUAGE_SUFFIX = re.compile(r"\s*(\(In (?:Mandarin|Malay|Tamil|English|Chinese)\))$", re.I)
_QUOTE = re.compile(r"\bquote (?:the )?Hansard\b.*[:–-]$", re.I)
_QUOTED_REPLY = re.compile(r"\b(?:said|told me|replied|asked me)\s*:$", re.I)
_OFFICE_FOR = re.compile(r"\(for the [^()]+\)", re.I)
# An unstyled line can start with another member's name and lead into a
# list or quotation. Match reported actions only on unconfirmed labels.
_REPORTED_ACTION = re.compile(
    r"\b(?:also|further|brought up|pointed out|raised|sought|expressed|argued|requested|talked|referred|"
    r"urged|observed|commented|concerned|articulated|wanted|proposes|wondered|questioned|shared|feels|sums up|"
    r"summed up|following|stated|stressed|went on|asked about|talks about|states that|questions about|"
    r"can|could|must|have|whether|regarding|reminded|who|which|what|where|when)\b", re.I)
_ADJOURNMENT = re.compile(
    r'["“]?That (?:Parliament|this House|the Assembly) do now adjourn\.?["”]?\s*[-–—]\s*\[([^\[\]]+)\]\.?', re.I,
)
_FORMAL_BUSINESS = re.compile(
    r"Resolved\.|BILLS INTRODUCED|"
    r"With the consent of [^,]+ and the general assent of Members present,|"
    r"Thereupon [^:]+ left the Chair of the Committee and took the Chair of the (?:Assembly|House)\.",
    re.I,
)
_SECTION = {
    "ORAL ANSWERS TO QUESTIONS": "OA", "WRITTEN ANSWERS TO QUESTIONS": "WA",
    "BILLS": "BI", "MOTIONS": "MO", "MINISTERIAL STATEMENTS": "MI", "BUDGET": "BU",
}
_BLOCK = {"body", "div", "p", "li", "br", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"}


def _speaker(label):
    return len(label) <= 240 and (
        _PERSON.fullmatch(label) or _OFFICE.fullmatch(label) or _GROUP.fullmatch(label)
        or _CHAIR.fullmatch(label)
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
                body.get_text("\n", strip=True)[:250]) and not re.search(
                    r"<!--\s*(?:MP_NAME|SECTION_NAME|Mr |Dr |Ms )|topictitle1|"
                    r"\bin the chair\b|</(?:b|strong)>\s*:|:\s*</(?:b|strong)>", block, re.I):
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


def _tokens(node, bold=False, italic=False, *, whole=False):
    """Emit visible text once, retaining the hidden speaker cues and rule boundaries."""
    if isinstance(node, Comment):
        marker = re.fullmatch(r"(?:HIDDEN_)?(TITLE|SECTION)_NAME\s*:\s*(.+)", _space(node), re.I)
        if whole and marker:
            yield marker[1].lower(), marker[2]
            return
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
    elif (whole and node.name == "table" and node.find("br", recursive=False)
          and (node.find("b", recursive=False) or node.find("div", recursive=False))):
        # In several old files a missing </table> swallows the rest of
        # the sitting. Keep real rows out of speeches. Recover siblings
        # *outside* those rows, including the original speaker comments.
        for child in node.children:
            if child.name in {"tr", "tbody", "thead", "tfoot", "td", "th"}:
                yield "table", _space(child.get_text(" "))
            else:
                yield from _tokens(child, bold, italic, whole=whole)
    elif node.name == "table" or "fns" in node.get("class", []):
        yield "table" if node.name == "table" else "note", _space(node.get_text(" "))
    else:
        block = node.name in _BLOCK
        if block:
            yield "break", ""
        if whole and node.name == "h1" and {"topictitle1", "topicgroup"} & set(node.get("class", [])):
            marker = "section" if "topicgroup" in node.get("class", []) else "title"
            yield marker, _space(node.get_text(" "))
        if whole and node.name == "div" and node.get("align", "").lower() == "center" and (
                node.find(["h4", "b", "strong"]) is not None):
            title = _space(node.get_text(" "))
            # Early reports distinguish main headings from parenthesised subtitles.
            if re.match(r"^[A-Z][A-Z '&.,/–-]{3,}", title) and len(title) <= 260:
                yield "center", title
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
                               "hcHeading" in node.get("class", []), whole=whole)
        if block:
            yield "break", ""


def _lines(pages, *, whole=False):
    for page in pages:
        runs = []
        for kind, value in _tokens(page, whole=whole):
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
        if _OFFICE_FOR.fullmatch(candidate) and not pending.endswith(candidate):
            return f"{pending} {candidate}", body.strip()
        return pending, body.strip()
    # Keep the original bold label when the constituency sits outside it.
    if printed and candidate.startswith(printed) and _PERSON.fullmatch(printed):
        suffix = candidate[len(printed):].strip()
        if re.fullmatch(r"\([^()]+\)", suffix) and not _OFFICE_FOR.fullmatch(suffix):
            candidate = printed
    # A minister can introduce a quotation or a numbered answer with a colon.
    # A preceding name in that sentence is not itself a speaker label.
    if (not _speaker(candidate) or re.match(r"^The (?:first|second) question\b", candidate, re.I)
            or re.search(
            r"\b(?:said|asked|says|will|has|had|noted|replied|is|was|told|spoke|mentioned|"
            r"would|rose|should|gave|proposed|made|being|not|suggested|called for)\b", candidate, re.I)):
        return "", raw
    if not colon and _GROUP.fullmatch(candidate):
        return "", raw
    # A hidden comment can supply an office, but often omits the constituency
    # or minister represented in a complete printed label.
    if pending and get_mp_name(pending) == get_mp_name(candidate) != "":
        complete = "(" in candidate and (lang or ":" in printed or not printed or
                                          "(for the " in candidate.lower())
        if not complete and not _OFFICE.fullmatch(candidate) and not _CHAIR.fullmatch(candidate):
            candidate = pending
    return candidate, body.strip()


def _roster(pages, listed):
    """The original full-sitting HTML often has only hidden speaker tags.

    Use them to corroborate an unusual printed label, never to substitute
    a different spelling or to assign speech to a silent attendee.
    """
    labels = set(listed)
    for page in pages:
        for node in page.find_all(string=lambda value: isinstance(value, Comment)):
            label = _space(re.sub(r"^MP_NAME\s*:\s*", "", node.strip(), flags=re.I)).rstrip(":")
            if _speaker(label):
                labels.add(label)
    names = {s.partition(" (")[0] for s in labels}
    offices = {role.split(" and ")[0] for s in labels for role in re.findall(r"\(([^()]+)\)", s)}
    return names, offices


def _corroborated_label(raw, names, offices):
    """Require both a direct address or interjection and a corroborating label."""
    match = re.match(r"^([^;:]{2,120});\s+((?:Sir,|Order[.!]|Mr (?:Deputy )?Speaker,).*)$", raw)
    if match and (match[1] in names or _CHAIR.fullmatch(match[1])):
        return match.groups()
    match = re.match(r"^(The (?:Chief|Prime|Deputy Prime) Minister) "
                     r"((?:Had|If|I|We|May|Would)\b[^:;.?!]{0,70}, Sir[,\.].*)$", raw)
    if match and match[1][4:] in offices:
        return match.groups()
    match = re.match(r"^(.{2,100}?) (On a point of order, (?:Mr (?:Deputy )?Speaker|Sir)\b.*)$", raw)
    if match and _PERSON.fullmatch(match[1]) and (match[1] in names or match[1][:-1] in names):
        return match.groups()
    # A one-letter error in an honorific can otherwise give a short reply
    # to the preceding speaker. Require the entire multiword name to match.
    match = re.fullmatch(r"([A-Z][a-z]{1,5})( [\w'’.-]+(?: [\w'’.-]+)+): ((?:Yes|No)[.!])", raw)
    if match:
        title, name, body = match.groups()
        if any(s.endswith(name) and len(s) == len(title + name)
               and sum(a != b for a, b in zip(title, s)) == 1 for s in names):
            return title + name, body
    return "", raw


def _events(pages, *, lines=None, roster=None, cos=False):
    listed, (names, offices) = roster or _participants(pages)
    speaker = pending = heading = language = ""
    fragment = ""
    group = 0
    start = True
    rule = footnote = quoting = notices = quoted_reply = resolved = False
    for kind, raw, printed, styled in (_lines(pages) if lines is None else lines):
        if kind == "rule":
            rule, footnote = not footnote, False
            continue
        if kind == "comment":
            rule = footnote = quoted_reply = False
            if _speaker(raw):
                fragment = ""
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
        # A motion's named mover is documentary evidence, not a floor
        # speech. A quoted resolution following "Resolved." is procedural.
        motion = _ADJOURNMENT.fullmatch(raw)
        if motion or (resolved and re.match(r'^["“]?That\b', raw, re.I)):
            if motion and not resolved and _speaker(motion[1]):
                yield Event(0, raw, "motion", raw, motion[1], "mover", heading)
            else:
                yield Event(0, raw, "procedure", raw, heading=heading)
            speaker = pending = language = heading = ""
            resolved = False
            continue
        resolved = bool(re.fullmatch(r"Resolved[.,]?", raw, re.I))
        # A bold office label can straddle a column break. Only join pieces
        # when the hidden label confirms the full text. Keep page events in place.
        if pending and printed == raw:
            combined = f"{fragment} {raw}".strip()
            if ((pending.startswith(combined + " ") and combined.count("(") > combined.count(")"))
                    or (fragment and pending == combined)):
                fragment = combined if pending != combined else ""
                yield Event(0, raw, "label", raw, pending, "printed", heading)
                continue
        fragment = ""
        # A member reading earlier proceedings may quote a whole exchange.
        # Within it, plain "Mr X:" lines belong to the reader.
        quoted = quoting or (quoted_reply and re.match(r'^[^:]+:\s*["“]', raw))
        label, body = ("", raw) if quoted and not printed else _label(raw, printed, pending)
        if label and not printed and not pending and _REPORTED_ACTION.search(label):
            label, body = "", raw
        # In a COS reply, “Dr X asked the Government to ...” is reported
        # speech. Retain formal questions elsewhere and explicit labels here.
        if (cos and speaker and label and not printed and not pending
                and ":" not in raw and _QUESTION.match(body) and not raw[0].isdigit()):
            label, body = "", raw
        attribution = "printed" if printed else "plain"
        if not label and not quoted and not printed and not notices:
            label, body = _corroborated_label(raw, names, offices)
            attribution = "corroborated"
        quoted_reply = bool((speaker or label) and _QUOTED_REPLY.search(raw))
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
        if not label and (_PROCEDURE.match(raw) or _FORMAL_BUSINESS.fullmatch(raw) or re.fullmatch(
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
        elif pending:
            attribution = "comment"
        elif speaker:
            attribution = "continued"
        elif not group and len(listed) == 1 and re.match(r"^I (?:thank|beg to|wish to|rise to)\b", body) \
                and _speaker(next(iter(listed))):
            speaker = next(iter(listed))
            attribution = "sole_listed"
        else:
            yield Event(0, raw, "unattributed", raw, heading=heading)
            continue
        pending = ""
        if cos and (_CUT_MOTION.fullmatch(body) or _MOVE_ONLY.fullmatch(body)):
            yield Event(0, raw, "motion", body, speaker, attribution, heading)
            start = True
            continue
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


def _participants(pages):
    listed = set(_listed(pages))
    return listed, _roster(pages, listed)


_HEAD_LINE = re.compile(
    r"Head (?:[A-Z]{1,2}|[A-Z]?\s*\d{1,5}[A-Z]?)(?: \(con\s*td?\.?\))?\s*[-–−—]", re.I)


def _section_code(title, default=""):
    value = title.upper()
    if value.startswith(("ADDENDA", "ADDENDUM TO PRESIDENT")):
        return "ADDENDA"
    if value.startswith(("ESTIMATES OF EXPENDITURE", "ANNUAL ESTIMATES OF EXPENDITURE",
                         "COMMITTEE OF SUPPLY", "HEAD ", "BUDGET", "ANNUAL BUDGET STATEMENT",
                         "DEBATE ON ANNUAL BUDGET")):
        return "BU"
    if value.startswith(("ADJOURNMENT", "PERMISSION TO MEMBER", "APPENDI", "VERNACULAR")):
        return "OS"
    return next((code for label, code in _SECTION.items() if value.startswith(label)), default)


def _parts(title, section, pages):
    """Separate whole reports without mistaking an HTML page break for a new debate."""
    if title or section:
        yield title, section, None
        return
    rows = list(_lines(pages, whole=True))
    sections = any(k == "section" for k, *_ in rows)
    marked = sections or any(k == "title" for k, *_ in rows)
    rolling = any(re.fullmatch(r"PRESENT\s*:?", raw, re.I) for kind, raw, *_ in rows if kind == "line")
    if not marked and not rolling:
        yield title, section, rows
        return
    chunk = []
    waiting = rolling
    parent = ""
    for row in rows:
        kind, raw, *_ = row
        if waiting and kind == "line" and re.fullmatch(r"PRESENT\s*:?", raw, re.I):
            waiting = False
            continue
        if kind == "center" and (marked or waiting or raw.rstrip(":") in {"PRESENT", "ABSENT"}):
            continue
        # In annual statements the finance minister's section headings
        # use the same centring as report titles. Keep the visible line
        # in the stream without terminating the minister's speech.
        if (kind == "center" and title.upper() in {"ANNUAL BUDGET STATEMENT", "BUDGET STATEMENT"}
                and not _section_code(raw) and not raw.endswith(" BILL")):
            continue
        if kind in {"section", "title", "center"} or (
                not marked and kind == "line" and _HEAD_LINE.fullmatch(raw)):
            if chunk:
                yield title, section, chunk
                chunk = []
            if kind == "section":
                parent = "" if raw.upper() == "ATTENDANCE" else _section_code(raw, raw[:2].upper())
                section = parent
                title = raw
            else:
                # A new ministry can follow ATTENDANCE or an intervening
                # motion with no new section marker. Its own heading wins.
                section = _section_code(raw, parent if marked else section)
                title = raw
            if kind == "line":
                chunk.append(row)
            continue
        if waiting or title.upper() == "ATTENDANCE":
            continue
        if rolling and not title:
            # Some days have no heading between the roll and the first turn.
            if kind != "comment" and not (kind == "line" and ":" in raw and _speaker(raw.split(":")[0])):
                continue
            title = "Proceedings"
        chunk.append(row)
    if chunk:
        yield title, section, chunk


def _debates(html):
    for title, section, pages in _reports(html):
        roster = _participants(pages)
        for name, code, lines in _parts(title, section, pages):
            events = list(_events(pages, lines=lines, roster=roster, cos=is_budget_title(name)))
            events = supplied_events(pages, code, events)
            credit = "ADDENDA, " + name if code == "ADDENDA" else name
            yield name, code, document_events(credit, events)


def parse_topics_and_speeches(html, date, *, with_events=False):
    """Legacy topic and speech lists, optionally with modern-compatible event rows."""
    topics, speeches, trace = [], [], []
    digest = sha256(html.encode()).hexdigest() if with_events else ""
    for order, (title, section, events) in enumerate(_debates(html), 1):
        topic_id = f"{date}-T-{order:03d}"
        topics.append(dict(topic_id=topic_id, date=date, topic_order=order,
                           title=title[:200], section_type=section))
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
        frame = pd.DataFrame(speeches)
        apply_reviews(frame)
        # Preserve the legacy-v1 schema, including on days without review rules.
        resolved = resolve_role_titles(frame)
        speeches = resolved.drop(columns="correction_id").to_dict("records")
    return (topics, speeches, trace) if with_events else (topics, speeches)
