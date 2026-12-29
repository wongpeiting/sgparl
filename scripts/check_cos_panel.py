"""Compare different public renditions of COS without printing report text.

Example: PYTHONPATH=. python scripts/check_cos_panel.py --live
Use --export DIR instead of --live to check a frozen modern export.
"""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re
import time

from sgparl.api import fetch_full_report
from sgparl.cos import single_head
from sgparl.parse import parse_debate
from sgparl.utils import get_mp_name


def compact(text):
    return "".join(c for c in text.casefold() if c.isalnum())


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def name_key(label):
    # A spelling comparison, not an identity resolver. Distinct raw labels
    # with the same cleaned name are summed only inside this diagnostic.
    return digest(compact(get_mp_name(label) or label))[:16]


def summarise(key, rows):
    names = Counter()
    words = Counter()
    visible = []
    for e in rows:
        visible.append(e["source_text"])
        if e["kind"] != "speech":
            continue
        label = e["member_name_original"]
        k = name_key(label)
        names[k] += 1
        words[k] += len(re.findall(r"[^\W_]+(?:['’‐‑-][^\W_]+)*", e["text"]))
    return dict(key=key, source=rows[0]["source_sha256"], visible=digest(compact("".join(visible))),
                words=sum(words.values()), labels=len(names),
                per_label=dict(sorted(words.items())))


def pick(day, titles):
    seen = Counter()
    for i, title in enumerate(titles):
        h = single_head(title)
        if h:
            seen[h] += 1
            yield i, f"{day}-{h}-{seen[h]}"


def probe(day):
    data = fetch_full_report(day)["takesSectionVOList"]
    found = []
    for i, key in pick(day, [x["title"] for x in data]):
        _, events = parse_debate(day, [data[i]])
        found.append(summarise(key, events.to_dict("records")))
    return found


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


def saved(directory, days):
    csv.field_size_limit(50_000_000)
    by_day = defaultdict(list)
    for t in read(directory / "topics.csv"):
        if t["date"] in days:
            by_day[t["date"]].append(t)
    ids = {}
    for d in days:
        topics = sorted(by_day[d], key=lambda x: int(x["topic_order"]))
        for i, k in pick(d, [t["title"] for t in topics]):
            ids[topics[i]["topic_id"]] = k
    groups = defaultdict(list)
    for e in read(directory / "events.csv"):
        if e["topic_id"] in ids:
            groups[e["topic_id"]].append(e)
    for t, k in ids.items():
        yield summarise(k, groups[t])


def emit(record):
    print("PANEL", json.dumps(record, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--live", action="store_true")
    source.add_argument("--export", type=Path)
    args = ap.parse_args()
    inventory = Path(__file__).with_name("cos_dates_2016_2026.csv")
    expected = {r["date"]: int(r["single_heads"]) for r in read(inventory)}
    actual = Counter()
    if args.live:
        for d in expected:
            for attempt in range(3):
                try:
                    records = probe(d)
                    break
                except Exception:
                    if attempt == 2:
                        raise
                    time.sleep(2 * (attempt + 1))
            for record in records:
                emit(record)
                actual[d] += 1
            time.sleep(0.6)
    else:
        for record in saved(args.export, expected):
            emit(record)
            actual[record["key"][:10]] += 1
    if dict(actual) != expected:
        raise SystemExit("Section counts changed. Review the dated inventory.")
    print("Verified", len(actual), "dates and", sum(actual.values()), "sections")
