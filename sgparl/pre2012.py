"""Pre-2012 Hansard scraping via the CURRENT sprs3 endpoints (sanctioned route).

The old ``GET /getHansardReport?sittingDate=`` endpoint is retired (HTTP 500).
But pre-2012 ("sprs2") reports are reachable through the *same* endpoints this
project already uses for post-2012:

  * ``POST /search/searchResult``   -- enumerate a sitting date's reports.
  * ``POST /search/getHansardTopic`` -- return a report's full HTML, when called
    with the search row's ``htmlFileName`` (NOT its reportId).

In the returned HTML, each speaker is marked by an ``<!-- Name (Role) -->``
comment immediately followed by ``<b>Name:</b> <speech...>``. We split on those
comments to recover one row per speech, matching the post-2012 schema.

Outputs ``data/hansard/pre2012_speeches.csv`` and ``pre2012_topics.csv`` (kept
separate from the post-2012 files so a post-2012 refresh never clobbers them).
Resumable; polite (reuses api.REQUEST_PAUSE). Run:

    python -m sgparl.pre2012 --from 1955 --to 2011
"""
import argparse
import csv
import html as htmllib
import os
import re
import time
from pathlib import Path

import pandas as pd

from sgparl import api
from sgparl.presiding import resolve_presiding
from sgparl.procedural import split_procedural
from sgparl.utils import get_mp_name

DATA = Path(__file__).parent.parent / "data" / "hansard"
OUT_SP = DATA / "pre2012_speeches.csv"
OUT_TP = DATA / "pre2012_topics.csv"

SP_COLS = ["date", "speech_id", "topic_id", "speech_order", "member_name_original",
           "member_name", "text", "num_words", "num_characters", "num_sentences",
           "num_syllables", "party", "gender", "is_appointment", "is_chairing", "is_noise"]
TP_COLS = ["topic_id", "date", "topic_order", "title", "section_type"]

_TYPE = {"oral-answer": "OA", "written-answer": "WA", "written-answer-na": "WANA",
         "bill": "BI", "bill-intro": "BI", "motion": "MO", "budget": "BP",
         "president-address": "BP", "presidential-address": "BP"}
_APPT = re.compile(r"Minister|Prime Minister|Parliamentary Secretary|Mayor", re.I)
_CHAIR = re.compile(r"Speaker|Chairman", re.I)
# Comment markers that are NOT speakers (headings / structural), both markup eras.
_SKIP = re.compile(r"^(TITLE_NAME|SUBTITLE_NAME|SECTION_NAME|END_COL_TITLE|BEGIN_COL_TITLE|"
                   r"START_COL_TITLE|COL_TITLE|topictitle|COLUMN|PAGE|BEGIN\s+CDATA|"
                   r"END\s+CDATA|HTML\s+STUFF|CDATA)", re.I)
# Bare '<!--a-->' anchors mark the MODERN hcMember HTML (2011+), which this
# comment-splitter cannot parse; skip them so they never become a speaker.
_ANCHOR = re.compile(r"^/?a$", re.I)
_HON = re.compile(r"^(?:Mr|Mrs|Ms|Mdm|Madam|Miss|Dr|Prof|Assoc\.?\s*Prof|A/?P|Encik|Inche|"
                  r"Cik|Puan|Tuan|Haji|Hj|Dato'?|BG|COL|LTC)\.?\s+", re.I)


def _speaker_from_marker(name_raw):
    """Return (speaker, role, is_nominated) from a speaker-marking comment,
    handling both the older '<Name> (Role)' form and the 2003-2011
    '<!-- MP_NAME:Mr X -->' / 'MP_NAME:The Minister for Y (Mr Z)' form."""
    m = re.match(r"^MP_NAME:\s*(.*)$", name_raw, re.I)
    inner = (m.group(1) if m else name_raw).strip()
    nominated = bool(re.search(r"Nominated", inner, re.I))
    # "The <Role> (<Name>)"  -> an office-holder speaking under title
    m = re.match(r"^The\s+(.*?)\s*\((.+?)\)\s*$", inner)
    if m:
        return _HON.sub("", m.group(2)).strip(), m.group(1).strip(), nominated
    # "<Name> (<role or NMP designation>)"
    m = re.match(r"^(.*?)\s*\((.+?)\)\s*$", inner)
    if m:
        role = "" if nominated else m.group(2).strip()
        return _HON.sub("", m.group(1)).strip(), role, nominated
    return _HON.sub("", inner).strip(), "", nominated


def _content(html_file_name):
    data = api._post_safe("getHansardTopic", {"id": str(html_file_name)})
    if not data:
        return ""
    return data.get("htmlContent") or data.get("htmlFullContent") or data.get("content") or ""


def _clean(body):
    body = re.sub(r"<b>\s*Column:\s*\d+\s*</b>", " ", body, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", body)
    text = htmllib.unescape(text)
    text = re.sub(r"Column:\s*\d+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_report(html_content, topic_id, date):
    """Split an sprs2 report HTML into speeches by its speaker-marking comments.

    Two markup eras share this endpoint: pre-2003 marks a speaker as
    '<!-- Name (Role) -->', while the 2003-2011 reports use
    '<!-- MP_NAME:Mr X -->' with '<!-- TITLE_NAME:... -->' for headings. We
    handle both, skip the heading/structural markers, and keep a speaker's
    extracted name even when it isn't in the MP roster (so backbenchers and
    Nominated Members of that era aren't dropped)."""
    parts = re.split(r"<!--(.*?)-->", html_content, flags=re.S)
    speeches, order = [], 0
    for i in range(1, len(parts) - 1, 2):
        name_raw = re.sub(r"\s+", " ", parts[i]).strip()
        if not name_raw or _SKIP.match(name_raw) or _ANCHOR.match(name_raw):
            continue
        body = re.sub(r"^\s*(?:&nbsp;|\s)*<b>[^<]{0,120}?:</b>", "", parts[i + 1], count=1, flags=re.I)
        text = _clean(body)
        if len(text) < 3:
            continue
        speaker_raw, role, nominated = _speaker_from_marker(name_raw)
        if not speaker_raw:
            # a blank '<!-- MP_NAME: -->' marks a continuation of the current
            # speaker's speech (the report breaks a long statement at column
            # boundaries); fold the text back in rather than dropping it.
            if speeches:
                speeches[-1]["text"] += " " + text
                speeches[-1]["num_words"] = len(speeches[-1]["text"].split())
                speeches[-1]["num_characters"] = len(speeches[-1]["text"])
            continue
        member = get_mp_name(speaker_raw) or speaker_raw
        disp = re.sub(r"^MP_NAME:\s*", "", name_raw, flags=re.I)  # tidy the raw tag
        order += 1
        speeches.append({
            "date": date, "topic_id": topic_id,
            "speech_id": f"{topic_id}-S-{order:05d}", "speech_order": order,
            "member_name_original": disp, "member_name": member,
            "text": text, "num_words": len(text.split()), "num_characters": len(text),
            "num_sentences": "", "num_syllables": "", "party": "", "gender": "",
            "is_appointment": bool(_APPT.search(name_raw)),
            "is_chairing": bool(_CHAIR.search(name_raw)),
            "is_noise": not speaker_raw,
        })
    return _split_procedural_rows(speeches, topic_id)


def _split_procedural_rows(speeches, topic_id):
    """Move the House's own record ("Question put, and agreed to.", division lists, "Adjourned accordingly ...") out of the last speaker's speech into a row with no speaker (as Open Hansard does), then renumber."""
    out = []
    for sp in speeches:
        speech, proc = split_procedural(sp["text"], sp["member_name_original"], sp["member_name"], chair=sp["is_chairing"])
        if not proc:
            out.append(sp)
            continue
        if speech:
            out.append({**sp, "text": speech})
        out.append({**sp, "member_name_original": "", "member_name": "", "text": proc,
                    "is_appointment": False, "is_chairing": False, "is_noise": True})
    for order, sp in enumerate(out, 1):
        sp["speech_order"] = order
        sp["speech_id"] = f"{topic_id}-S-{order:05d}"
        sp["num_words"] = len(sp["text"].split())
        sp["num_characters"] = len(sp["text"])
    return out


def scrape_date(date):
    """Return (topics, speeches) for one pre-2012 sitting date."""
    reports, _ = api._search_reports(date)
    topics, speeches = [], []
    seen = set()  # one report file can be indexed under several sub-headings;
    # parse each htmlFileName once or every speech in it is duplicated.
    for order, (_rid, row) in enumerate(sorted(reports.items()), 1):
        html_file = row.get("htmlFileName")
        if not html_file or html_file in seen:
            continue
        seen.add(html_file)
        topic_id = html_file  # traceable to the official report
        content = _content(html_file)
        if not content:
            continue
        sp = parse_report(content, topic_id, date)
        if not sp:
            continue
        sect = _TYPE.get((row.get("reportType") or "").lower(), "OS")
        topics.append({"topic_id": topic_id, "date": date, "topic_order": order,
                       "title": (row.get("title") or "")[:200], "section_type": sect})
        speeches.extend(sp)
        time.sleep(api.REQUEST_PAUSE)
    if speeches:
        # Name presiding officers from the sitting's own labels and chair notes.
        df = resolve_presiding(pd.DataFrame(speeches))
        speeches = df.to_dict("records")
    return topics, speeches


def _seed_dates(y0, y1):
    df = pd.read_csv(Path(__file__).parent.parent / "seeds" / "dates.csv")
    dates = sorted(df.query("Version == 1")["Sitting_Date"].astype(str).tolist())
    return [d for d in dates if y0 <= int(d[:4]) <= y1]


def _done():
    if OUT_SP.exists():
        try:
            return set(pd.read_csv(OUT_SP, usecols=["date"])["date"].astype(str))
        except Exception:
            return set()
    return set()


def _ensure_headers():
    DATA.mkdir(parents=True, exist_ok=True)
    for path, cols in [(OUT_SP, SP_COLS), (OUT_TP, TP_COLS)]:
        if not path.exists():
            with open(path, "w", newline="") as f:
                csv.writer(f).writerow(cols)


def _append(topics, speeches):
    with open(OUT_SP, "a", newline="") as f:
        csv.DictWriter(f, SP_COLS, extrasaction="ignore").writerows(speeches)
    with open(OUT_TP, "a", newline="") as f:
        csv.DictWriter(f, TP_COLS, extrasaction="ignore").writerows(topics)


def main():
    ap = argparse.ArgumentParser(description="Scrape pre-2012 Hansard via the sprs3 endpoints.")
    ap.add_argument("--from", dest="y0", type=int, default=1955)
    ap.add_argument("--to", dest="y1", type=int, default=2011)
    ap.add_argument("--dates", nargs="*", help="explicit YYYY-MM-DD dates (overrides range)")
    args = ap.parse_args()

    dates = args.dates or _seed_dates(args.y0, args.y1)
    _ensure_headers()
    done = _done()
    # most-recent-first: the newer pre-2012 sittings are likelier relevant, so
    # they land in the corpus before the 1950s-60s material.
    todo = sorted([d for d in dates if d not in done], reverse=True)
    print(f"Pre-2012 scrape (newest first): {len(dates)} dates, {len(todo)} remaining "
          f"({len(done)} already done) -> {OUT_SP}", flush=True)
    for i, date in enumerate(todo):
        try:
            topics, speeches = scrape_date(date)
            if speeches:
                _append(topics, speeches)
            print(f"[{i+1}/{len(todo)}] {date}: {len(topics)} topics, {len(speeches)} speeches",
                  flush=True)
        except Exception as e:
            print(f"[{i+1}/{len(todo)}] {date}: ERROR {type(e).__name__} {str(e)[:90]}", flush=True)
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
