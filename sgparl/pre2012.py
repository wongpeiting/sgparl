"""
Scrape Version 1 Singapore Parliament data through 13 August 2012.

This endpoint returns the full sitting report as raw HTML in htmlFullContent,
including all topics and the attendance list.

Reads speaker comments (<!-- MP_NAME:Name --> or <!-- Mr Name -->) and
printed speaker labels in document order, including mixed-format topics.

Output: data/all/pre2012_v2/
  speeches.csv, topics.csv, attendance.csv, sittings.csv

Usage:
    python -m sgparl.pre2012 --date 2012-03-05 --with-events
"""

import argparse
import hashlib
import random
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
from bs4 import BeautifulSoup

from sgparl import api, cli
from sgparl.enrich import resolve_role_titles
from sgparl.legacy import parse_topics_and_speeches
from sgparl.parse import _EVENT_COLUMNS, _SPEECH_COLUMNS
from sgparl.utils import _PREFIXES, get_mp_name

BASE_URL = "https://sprs.parl.gov.sg/search"
OUTPUT_DIR = Path("data/all/pre2012_v2")
_SCHEMA = "legacy-v1"


def fetch_full_report(date_ddmmyyyy):
    """Reject HTTP and application errors before parsing any sitting."""
    url = f"{BASE_URL}/getHansardReport/"
    r = requests.post(url, json={"sittingDate": date_ddmmyyyy}, headers=api.HEADERS, timeout=60)
    r.raise_for_status()
    data = r.json()
    html = data.get("htmlFullContent") if isinstance(data, dict) else None
    if not isinstance(html, str) or not html.strip() or data.get("error"):
        raise ValueError(f"No full report returned for {date_ddmmyyyy}")
    return html, data


def parse_attendance(html):
    """Only credit a printed roll. Keep roll state through column/page breaks."""
    title = rf"(?:Asst\.?\s*Prof\.?|{_PREFIXES}|Sir|Dato'|Datuk)"
    prefix = re.compile(
        rf"^(?:(?:The )?(?:Honourable|Hon\.) )?(?:Mr (?:Deputy )?Speaker\s*\(\s*)?"
        rf"({title})(?:[.,]?\s+|(?<=\.)(?=[A-Z]))(?:(?:\[NS\]|\(NS\))\s*)?", re.I)
    heading = re.compile(r"^(present|absent)\b\s*[:–—-]?\s*", re.I)
    page = re.compile(r"(?:column|page)(?: no\.?)?\s*:?\s*\d+[a-z]?", re.I)
    roll = {}
    present = None
    continued = False
    previous = ""

    def lines():
        for block in re.split(r"<html\b[^>]*>", html, flags=re.I):
            if present is None and not re.search(r"\bpresent\b", block, re.I):
                continue
            # Wraps in the HTML source can occur in the middle of a name.
            # Only visible block boundaries delimit roll entries.
            # Only the header precedes the first tagged speaker. Avoid
            # rebuilding an entire day's HTML to read its first few pages.
            block = re.split(r"<!--\s*(?:MP_NAME\s*:|(?:Mr|Dr|Mrs|Miss|Inche)\s+)",
                             block, maxsplit=1, flags=re.I)[0]
            soup = BeautifulSoup(re.sub(r"\s+", " ", block), "html.parser")
            for tag in soup.find_all(["br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4"]):
                tag.insert_before("\n")
                tag.insert_after("\n")
            text = soup.get_text(" ", strip=False)
            # A repeated page masthead sometimes divides a single roll.
            text = re.sub(r"\bPARLIAMENTARY DEBATES\s+SINGAPORE\s+OFFICIAL REPORT\b"
                          r".{0,300}?The House met at [^\n]+", "\n", text, flags=re.S)
            text = re.sub(r"(?<=\))\.?\s+(?=(?:present|absent)\b)", "\n", text, flags=re.I)
            text = re.sub(rf"(?<=\))\.?[ \t]+(?={title}\s+)", "\n", text)
            for line in text.splitlines():
                if line.strip():
                    yield " ".join(line.split())

    for line in lines():
        label = heading.match(line)
        if label and (present is not None or label[1].lower() == "present"):
            line = line[label.end():]
            if line and not prefix.match(line):
                if roll:
                    break
                continue
            present = label[1].lower() == "present"
            if not line:
                continue
        if present is None:
            continue
        if page.fullmatch(line):
            continued = True
            continue
        # End at a debate heading or spoken label, even if the speaker has
        # a constituency just like a member on the roll.
        if re.search(r"(?<!\. ):|^\[", line):
            break
        if previous.endswith(line):
            continue
        match = prefix.match(line)
        if match and ("(" in line or re.search(r", (?:Deputy )?Speaker\.?$", line, re.I)):
            name = re.split(r"[(,)]", line[match.end():], maxsplit=1)[0].strip()
            if name and name.upper() != "SPEAKER":
                if name.startswith("Dr ") and "prof" in match[1].lower():
                    name = name[3:]
                roll.setdefault(get_mp_name(match[1] + " " + name) or name, present)
                previous = line
        elif not line.isupper() and (")" in line or (continued and line.endswith("."))
                                     or re.match(r"^(?:Senior )?(?:Minist(?:er|ry)|Parliamentary Secretary)\b", line)):
            # A portfolio can continue after a column break. A stray damaged
            # roll entry must neither create a guessed name nor end the roll.
            pass
        elif roll:
            break
        else:
            present = None
        continued = False
    return [{"member_name": name, "is_present": status} for name, status in roll.items()]


def parse_sitting_metadata(html):
    """Read all dated sections, including reports with only a visible header."""
    soup = BeautifulSoup(html, "html.parser")
    tags = {}
    dates = set()
    for meta in soup.find_all("meta", attrs={"name": True, "content": True}):
        key, value = meta["name"].lower(), meta["content"].strip()
        if not value:
            continue
        if key == "sit_date":
            # 2003–11 exports also print YYYYMMDD and YYYYMM-DD. Require
            # all eight digits and check every visible date independently.
            if re.fullmatch(r"\d{6}-?\d{2}", value):
                value = datetime.strptime(value.replace("-", ""), "%Y%m%d").strftime("%Y-%m-%d")
            dates.add(datetime.strptime(value, "%Y-%m-%d").date().isoformat())
        tags.setdefault(key, value)
    text = soup.get_text(" ", strip=True)
    for date in re.findall(r"\bSitting Date:\s*(\d{1,2}-\d{1,2}-\d{4})\b", text, re.I):
        dates.add(datetime.strptime(date, "%d-%m-%Y").date().isoformat())
    if len(dates) > 1:
        raise ValueError(f"Conflicting sitting dates: {sorted(dates)}")

    def number(key, label):
        if key in tags:
            return int(tags[key])
        match = re.search(rf"\b{label} No:\s*(\d+)\b", text, re.I)
        return int(match[1]) if match else None

    return {
        "date": next(iter(dates), None),
        "parliament": number("parl_no", "Parliament"),
        "session": number("sess_no", "Session"),
        "volume": number("vol_no", "Volume"),
        "sittings": number("sit_no", "Sitting"),
    }


def _process_one_date(date, with_events=False, *, data=None):
    request_date = datetime.strptime(date, "%Y-%m-%d").strftime("%d-%m-%Y")
    if data is None:
        html, envelope = fetch_full_report(request_date)
    else:
        html, envelope = data["htmlFullContent"], data
    envelope_day = (envelope.get("metadata") or {}).get("sittingDate")
    if envelope_day and envelope_day != date:
        received = datetime.strptime(envelope_day, "%d-%m-%Y").date().isoformat()
        if received != date:
            raise ValueError(f"Expected {date}, received {received} in response metadata")
    metadata = parse_sitting_metadata(html)
    if metadata["date"] != date:
        raise ValueError(f"Expected {date}, received {metadata['date'] or 'undated HTML'}")
    topics, speeches, events = parse_topics_and_speeches(html, date, with_events=True)
    if not topics or not any(e["kind"] != "label" for e in events):
        raise ValueError("Full report has no recognised content")
    metadata["source_sha256"] = hashlib.sha256(html.encode("utf-8")).hexdigest()
    attendance = pd.DataFrame(parse_attendance(html), columns=["member_name", "is_present"])
    attendance["date"] = date
    frames = {
        "sittings": pd.DataFrame([metadata]),
        "attendance": attendance,
        "topics": pd.DataFrame(topics),
        "speeches": (pd.DataFrame(speeches) if speeches else
                     resolve_role_titles(pd.DataFrame(columns=_SPEECH_COLUMNS))),
    }
    if with_events:
        frames["events"] = pd.DataFrame(events, columns=_EVENT_COLUMNS)
    return cli._enrich_with_members(frames)


def _select_dates(args):
    # Preserve the historical command's support for a project-local seed list.
    path = Path("seeds/dates.csv")
    seeds = pd.read_csv(path if path.exists() else cli._seeds_path())
    if not {"Sitting_Date", "Version"}.issubset(seeds):
        raise ValueError("Seed list must include Sitting_Date and Version")
    dates = set(seeds.loc[seeds["Version"] == 1, "Sitting_Date"])
    if args.date:
        if args.start or args.end:
            raise ValueError("Use --date or --from/--to separately")
        rejected = set(args.date) - dates
        if rejected:
            raise ValueError(f"Not Version 1 sitting dates: {sorted(rejected)}")
        dates = set(args.date)
    for bound in (args.start, args.end):
        if bound and datetime.strptime(bound, "%Y-%m-%d").date().isoformat() != bound:
            raise ValueError("Use YYYY-MM-DD for date ranges")
    dates = [day for day in dates if (not args.start or args.start <= day)
             and (not args.end or day <= args.end)]
    if not dates:
        raise ValueError("No Version 1 sitting dates in range")
    return sorted(dates, reverse=True)


def main(argv=()):
    parser = argparse.ArgumentParser(description="Fetch Version 1 sittings through August 2012")
    parser.add_argument("--date", nargs="+", metavar="YYYY-MM-DD")
    parser.add_argument("--from", dest="start", metavar="YYYY-MM-DD")
    parser.add_argument("--to", dest="end", metavar="YYYY-MM-DD")
    parser.add_argument("--output", type=Path, default=OUTPUT_DIR)
    parser.add_argument("--input-dir", type=Path, help="Read saved YYYY-MM-DD.json full sittings offline")
    parser.add_argument("--with-events", action="store_true", help="Write source events to events.csv")
    args = parser.parse_args(argv)
    tables = ["speeches", "topics", "attendance", "sittings"]
    if args.with_events:
        tables.append("events")
    try:
        dates = _select_dates(args)
        if (args.output / ".checkpoint.json").exists():
            raise ValueError("Old checkpoint cannot verify CSV integrity. Use a new --output directory.")
        done = cli._resume(args.output, tables, schema=_SCHEMA)
    except (OSError, ValueError) as exc:
        print(f"Cannot start legacy export: {exc}", file=sys.stderr)
        return 2

    remaining = [day for day in dates if day not in done]
    print(f"Version 1 dates: {len(dates)}, remaining: {len(remaining)}", flush=True)
    errors = 0
    for i, date in enumerate(remaining, 1):
        try:
            data = cli._read_capture(args.input_dir / f"{date}.json") if args.input_dir else None
            frames = _process_one_date(date, with_events=args.with_events, data=data)
            cli.append_csv(frames, args.output, schema=_SCHEMA)
            print(f"[{i}/{len(remaining)}] {date}: {len(frames['topics'])} topics, "
                  f"{len(frames['speeches'])} speeches", flush=True)
        except Exception as exc:
            errors += 1
            print(f"[{i}/{len(remaining)}] {date}: ERROR - {exc}", flush=True)
        if not args.input_dir:
            time.sleep(random.uniform(0.5, 1.0))
    if errors:
        print(f"Failed dates: {errors}. Rerun the command to retry.", file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
