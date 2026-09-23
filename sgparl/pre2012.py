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
    """Split an sprs2 report HTML into speeches by <!-- Speaker (Role) --> markers."""
    parts = re.split(r"<!--(.*?)-->", html_content, flags=re.S)
    speeches, order = [], 0
    for i in range(1, len(parts) - 1, 2):
        name_raw = re.sub(r"\s+", " ", parts[i]).strip()
        if name_raw.lower().startswith(("column", "page")):
            continue
        body = re.sub(r"^\s*(?:&nbsp;|\s)*<b>[^<]{0,120}?:</b>", "", parts[i + 1], count=1, flags=re.I)
        text = _clean(body)
        if len(text) < 3:
            continue
        m = re.match(r"^(.*?)\s*\((.*?)\)\s*$", name_raw)
        speaker_raw, role = (m.group(1).strip(), m.group(2).strip()) if m else (name_raw, "")
        member = get_mp_name(speaker_raw) if speaker_raw else ""
        order += 1
        speeches.append({
            "date": date, "topic_id": topic_id,
            "speech_id": f"{topic_id}-S-{order:05d}", "speech_order": order,
            "member_name_original": name_raw, "member_name": member,
            "text": text, "num_words": len(text.split()), "num_characters": len(text),
            "num_sentences": "", "num_syllables": "", "party": "", "gender": "",
            "is_appointment": bool(_APPT.search(role)),
            "is_chairing": bool(_CHAIR.search(role)),
            "is_noise": not member,
        })
    return speeches


def scrape_date(date):
    """Return (topics, speeches) for one pre-2012 sitting date."""
    reports, _ = api._search_reports(date)
    topics, speeches = [], []
    for order, (_rid, row) in enumerate(sorted(reports.items()), 1):
        html_file = row.get("htmlFileName")
        if not html_file:
            continue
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
