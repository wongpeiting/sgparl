# sgparl/parse.py
import hashlib
import re
from datetime import datetime

from bs4 import BeautifulSoup
import pandas as pd

from sgparl.utils import (
    get_mp_name,
    calc_number_of_syllables,
    calc_number_of_sentences,
    count_words_and_characters,
)
from sgparl.transcript import iter_events
from sgparl.documents import document_events
from sgparl.cos import is_budget_title, single_head
from sgparl.cos_phases import apply_phases
from sgparl.corrections import apply_reviews


# --- Sittings ---


def parse_sittings(metadata):
    """Parse sitting metadata into a single-row DataFrame."""
    date_string = metadata["sittingDate"]
    date_object = datetime.strptime(date_string, "%d-%m-%Y")
    date_str = date_object.strftime("%Y-%m-%d")

    # The sprs3 API does not expose the sitting start time. When it's missing,
    # leave datetime blank rather than fabricate one (duration stays blank too).
    start_time = (metadata.get("startTimeStr") or "").strip()
    if start_time:
        datetime_string = f"{date_string} {start_time}".replace("noon", "PM")
        try:
            datetime_object = datetime.strptime(datetime_string, "%d-%m-%Y %I:%M %p")
            datetime_str = datetime_object.strftime("%Y-%m-%dT%H:%M:%S")
        except ValueError:
            datetime_str = ""
    else:
        datetime_str = ""

    return pd.DataFrame(
        {
            "date": [date_str],
            "datetime": [datetime_str],
            "parliament": [metadata["parlimentNO"]],
            "session": [metadata["sessionNO"]],
            "volume": [metadata["volumeNO"]],
            "sittings": [metadata["sittingNO"]],
        }
    )


def extract_adjournment_time(date, topics_list):
    """Extract adjournment time from the Hansard speech content.

    Looks for 'Adjourned accordingly at X.XX pm' in the last few topics.
    Returns a time string like '9:07 PM' or None if not found.
    """
    # Search all topics from the end (adjournment text can appear in various topics)
    for topic in reversed(topics_list):
        content = topic.get("content") or ""
        match = re.search(
            r'[Aa]djourned\s+accordingly\s+at\s+(\d{1,2})[.:](\d{2})\s*(am|pm)',
            content,
            re.IGNORECASE,
        )
        if match:
            hour, minute, ampm = match.group(1), match.group(2), match.group(3).upper()
            return f"{hour}:{minute} {ampm}"
    return None


# --- Attendance ---


def parse_attendance(date, attendance_list):
    """Parse attendance list into a DataFrame."""
    return pd.DataFrame(
        {
            "date": [date] * len(attendance_list),
            "member_name": [get_mp_name(obj["mpName"]) for obj in attendance_list],
            "is_present": [obj["attendance"] for obj in attendance_list],
        }
    )


# --- Topics ---


def _topic_cid(date, order):
    return f"{date}-T-{order:03}"


def parse_topics(date, topics_list):
    """Parse topics list into a DataFrame."""
    orders = list(range(1, len(topics_list) + 1))
    topic_cids = [_topic_cid(date, order) for order in orders]

    return pd.DataFrame(
        {
            "topic_id": topic_cids,
            "date": [date] * len(topics_list),
            "topic_order": orders,
            "title": [section["title"] for section in topics_list],
            "section_type": [section["sectionType"] for section in topics_list],
        }
    )


# --- Speeches and source events ---

_SPEECH_COLUMNS = [
    "date", "speech_id", "topic_id", "speech_order", "member_name_original",
    "member_name", "text", "num_words", "num_characters", "num_sentences", "num_syllables",
]
_EVENT_COLUMNS = [
    "date", "topic_id", "report_id", "source_sha256", "event_order", "kind",
    "heading", "member_name_original", "attribution", "language", "text", "speech_id",
    "source_text",
]


def _grouped(events):
    """Return a labelled text stream. Group numbers are local to one report."""
    grouped = {}
    for event in events:
        if event.group:
            grouped.setdefault(event.group, (event.speaker, []))[1].append(event.text)
    for group, (speaker, parts) in grouped.items():
        yield group, speaker, " ".join(parts)


def _process_content(soup):
    """Compatibility helper for the HTML parser's list-based callers."""
    pairs = list(_grouped(iter_events(soup)))
    return [s for _, s, _ in pairs], [t for _, _, t in pairs]


def parse_debate(date, topics_list):
    """Return (speeches, events). Only labelled speech flows into word metrics."""
    rows, trace, sections = [], [], {}
    for order, topic in enumerate(topics_list, 1):
        content = topic.get("content") or ""
        topic_id = _topic_cid(date, order)
        report_id = str(topic.get("reportId") or "").rstrip("#")
        sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
        soup = BeautifulSoup(content, "html.parser")
        title = topic.get("title") or ""
        head = single_head(title)
        if head:
            sections[topic_id] = (date, head, sha)
        budget = (report_id.startswith("budget-")
                  or topic.get("sectionType") in {"BP", "BU"}
                  or is_budget_title(title))
        events = document_events(title, list(iter_events(soup, budget=budget)))
        ids = {}
        for group, speaker, text in _grouped(events):
            seq = len(rows) + 1
            ids[group] = f"{topic_id}-S-{seq:05d}"
            words, chars = count_words_and_characters(text)
            rows.append((date, ids[group], topic_id, seq, speaker, get_mp_name(speaker),
                         text, words, chars, calc_number_of_sentences(text),
                         calc_number_of_syllables(text)))
        for e in events:
            trace.append((date, topic_id, report_id, sha, e.number, e.kind, e.heading,
                          e.speaker, e.attribution, e.language, e.text, ids.get(e.group, ""),
                          e.source_text))
    speeches = pd.DataFrame(rows, columns=_SPEECH_COLUMNS)
    events = pd.DataFrame(trace, columns=_EVENT_COLUMNS)
    apply_reviews(speeches)
    # Keep source_text and member_name_original verbatim. Each linked
    # event shares the analytical identity of its parent speech.
    lookup = speeches.set_index("speech_id")
    for field in ("member_name", "correction_id"):
        events[field] = events["speech_id"].map(lookup[field]).fillna("")
    apply_phases(sections, speeches, events)
    return speeches, events


def parse_speeches(date, topics_list):
    """Return the existing speech table. For source evidence use parse_debate."""
    return parse_debate(date, topics_list)[0][_SPEECH_COLUMNS]
