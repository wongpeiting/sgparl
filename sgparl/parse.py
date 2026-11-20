# sgparl/parse.py
import re
from datetime import datetime

from bs4 import BeautifulSoup
import pandas as pd

from sgparl.utils import (
    get_mp_name,
    count_syllables,
    calc_number_of_syllables,
    calc_number_of_sentences,
    count_words_and_characters,
)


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


# --- Speeches ---

# Things Hansard's editors add to the record that nobody said in the House.
# They are removed from speech text (and so from word counts), but the
# language a passage was spoken in is kept in its own columns.
_LANG_TAG_RE = re.compile(
    r"\(\s*In\s+(English|Mandarin|Malay|Tamil|Chinese|Hokkien|Cantonese|Teochew)\s*\)\s*:?",
    re.IGNORECASE,
)
_EDITORIAL_RE = re.compile(
    r"\[\s*(?:\(\s*proc text\s*\)|Please refer to|Applause|Laughter|Interruption"
    r"|[^\[\]]*\bin the Chair\b|[^\[\]]*\bto (?:the )?hon\.? Members\b"
    r"|\w+ Allotted Day)[^\[\]]*\]",
    re.IGNORECASE,
)
# "Page: 79" paragraphs that the 2013-2016 reports drop into the middle of
# speeches, sometimes mid-sentence.
_PAGE_RE = re.compile(r"^\s*Page\s*:?\s*\d+\s*$", re.IGNORECASE)
# Plain <h6> headings are mostly timestamps ("11.15 am"); the italic ones are
# sub-headings such as Committee of Supply cut titles.
_TIME_RE = re.compile(r"^\s*\d{1,2}[.:]\d{2}\s*(?:am|pm|noon)?\s*$", re.IGNORECASE)


def _clean_text(text):
    text = _EDITORIAL_RE.sub(" ", text)
    text = text.replace("(proc text)", " ").replace("proc text", " ")
    return re.sub(r"[ \t\xa0]+", " ", text).strip()


def _speaker_element(p):
    """Return the run of label elements a paragraph opens with, or [].

    The label is normally one or more leading <strong> tags (a long label is
    sometimes split across several: "Mr Liang Eng Hwa (Holland-Bukit " +
    "Timah" + ")"). The Oct 2011 - Aug 2012 reports wrap it in
    <span class="ph hcInline hcMember"> instead. Bold text in the middle of a
    paragraph is emphasis, not a speaker.

    Any question number before the label is returned with it, so both can be
    removed from the speech text.
    """
    label = []
    for node in p.contents:
        if isinstance(node, str):
            # Whitespace, or the number before a parliamentary question
            # ("3 <strong>Mr X</strong> asked ...").
            if node.strip() in ("", ":"):
                continue
            if not label and re.fullmatch(r"\s*(?:\d{1,3}\s*\.?|\([a-z]{1,3}\))\s*", node):
                label.append(node)
                continue
            break
        is_member_span = (node.name == "span"
                          and "hcMember" in " ".join(node.get("class") or []))
        if node.name == "strong" or is_member_span:
            label.append(node)
            continue
        break
    if not any(not isinstance(n, str) for n in label):
        return []
    return label


def _split_language(text, current):
    """Split a paragraph at its (In X) tags.

    Returns [(language, text), ...] and the language in force at the end.
    `current` is the language carried over from the speaker's previous
    paragraph (a vernacular passage runs until "(In English)" or a new speaker).
    """
    parts = []
    pos = 0
    for m in _LANG_TAG_RE.finditer(text):
        parts.append((current, text[pos:m.start()]))
        current = m.group(1).title()
        pos = m.end()
    parts.append((current, text[pos:]))
    return [(lang, t) for lang, t in parts if t.strip()], current


def _process_content(soup):
    """Extract speeches from BeautifulSoup-parsed HTML content.

    Returns a list of dicts (speaker, text, subheading, languages,
    vernacular_words), one per speech, in order.
    """
    paras = []
    subheading = ""
    speaker = ""
    language = "English"

    for el in soup.find_all(["p", "h6"]):
        if el.name == "h6":
            heading = el.get_text(" ", strip=True)
            if heading and not _TIME_RE.match(heading):
                subheading = re.sub(r"\s+", " ", heading)
            continue
        if el.find_parent("p") is not None:
            continue

        label = _speaker_element(el)
        # Join split labels without adding spaces: they can break mid-word.
        label_text = re.sub(r"\s+", " ", "".join(
            n.get_text() for n in label if not isinstance(n, str))).strip()
        if label and len(label_text.rstrip(":").strip()) >= 3:
            new_speaker = label_text.rstrip(":").strip()
            if new_speaker != speaker:
                language = "English"
            speaker = new_speaker
            for n in label:
                n.extract()
        raw = el.get_text().replace("\xa0", " ").replace("\t", " ")
        if _PAGE_RE.match(raw):
            continue
        # Strip leading colon (speaker-name separator) but keep colons in the
        # text itself (times like "1:20 pm", ratios, etc.)
        raw = raw.strip().lstrip(":").strip()
        segments, language = _split_language(raw, language)
        for lang, seg in segments:
            seg = _clean_text(seg).lstrip(":").strip()
            if seg:
                paras.append(dict(speaker=speaker, text=seg, subheading=subheading, language=lang))

    # Combine consecutive paragraphs by the same speaker under the same
    # sub-heading. Exception: oral questions start with "asked" / "to ask" --
    # these are separate speeches even when the same MP asks several.
    speeches = []
    for para in paras:
        t = para["text"].strip().lower()
        prev = speeches[-1] if speeches else None
        if (prev and prev["speaker"] == para["speaker"]
                and prev["subheading"] == para["subheading"]
                and not t.startswith("asked") and "to ask" not in t[:10]):
            prev["text"] += " " + para["text"]
        else:
            prev = dict(speaker=para["speaker"], text=para["text"], subheading=para["subheading"],
                        _langs=[], _vwords=0, _lang=para["language"])
            speeches.append(prev)
        if para["language"] != "English":
            if para["language"] not in prev["_langs"]:
                prev["_langs"].append(para["language"])
            prev["_vwords"] += len(para["text"].split())
        prev["_lang"] = para["language"]

    return [dict(speaker=s["speaker"], text=s["text"], subheading=s["subheading"],
                 languages=",".join(s["_langs"]), vernacular_words=s["_vwords"])
            for s in speeches]


def _clean_rows(df):
    """Drop speeches left empty after cleaning."""
    return df[df["text"].astype(str).str.strip() != ""]


def _speech_cid(row):
    return f"{row['topic_id']}-S-{row['speech_order']:05}"


def _parse_topic_speeches(content, topic_cid):
    """Parse speeches from a single topic's HTML content."""
    soup = BeautifulSoup(content, "html.parser")
    speeches = _process_content(soup)
    speakers = [sp["speaker"] for sp in speeches]

    df = pd.DataFrame(
        {
            "date": [topic_cid[:10]] * len(speeches),
            "topic_id": [topic_cid] * len(speeches),
            "member_name_original": speakers,
            "member_name": [get_mp_name(speaker) for speaker in speakers],
            "text": [sp["text"] for sp in speeches],
            "subheading": [sp["subheading"] for sp in speeches],
            "languages": [sp["languages"] for sp in speeches],
            "vernacular_words": [sp["vernacular_words"] for sp in speeches],
        }
    )

    if len(df) > 0:
        df = _clean_rows(df)

    return df


def parse_speeches(date, topics_list):
    """Parse all speeches across all topics into a DataFrame."""
    all_dfs = []
    orders = list(range(1, len(topics_list) + 1))
    topic_cids = [_topic_cid(date, order) for order in orders]

    for index, topic in enumerate(topics_list):
        content = topic.get("content")
        if not content:
            continue
        topic_cid = topic_cids[index]
        topic_df = _parse_topic_speeches(content, topic_cid)
        if len(topic_df) > 0:
            all_dfs.append(topic_df)

    if not all_dfs:
        return pd.DataFrame(
            columns=[
                "date", "speech_id", "topic_id", "speech_order",
                "member_name_original", "member_name", "text",
                "num_words", "num_characters", "num_sentences", "num_syllables",
                "subheading", "languages", "vernacular_words",
            ]
        )

    df = pd.concat(all_dfs, ignore_index=True)

    # Add speech order and IDs
    df["speech_order"] = list(range(1, len(df) + 1))
    df["speech_id"] = df.apply(_speech_cid, axis=1)

    # Add text metrics
    df["num_sentences"] = df["text"].apply(calc_number_of_sentences)
    df["num_syllables"] = df["text"].apply(calc_number_of_syllables)
    wc = df["text"].apply(
        lambda t: pd.Series(
            count_words_and_characters(t), index=["num_words", "num_characters"]
        )
    )
    df = pd.concat([df, wc], axis=1)

    # Final column order
    return df[
        [
            "date", "speech_id", "topic_id", "speech_order",
            "member_name_original", "member_name", "text",
            "num_words", "num_characters", "num_sentences", "num_syllables",
            "subheading", "languages", "vernacular_words",
        ]
    ]
