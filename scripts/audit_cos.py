"""Check a full modern COS export without network access or a fixed number of sittings."""
import argparse
from collections import defaultdict
import csv
import hashlib
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sgparl.cos import single_head
from sgparl.cos_phases import match, reviewed_section


def read(file):
    with file.open(encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


def audit(directory, start, stop, require_reviewed=False):
    csv.field_size_limit(50_000_000)
    topics = {}
    for r in read(directory / "topics.csv"):
        if not start <= int(r["date"][:4]) <= stop:
            continue
        head = single_head(r["title"])
        # Cast a wider net so a new spelling cannot silently shrink the universe.
        possible = re.search(r"\bCommittee\s+of\s+Supply\b.*?\bHead\s+[A-Z]\b",
                             r["title"], re.I | re.S)
        if possible and not head:
            raise ValueError(f"Review COS title {r['topic_id']}: {r['title']}")
        if head:
            if r["topic_id"] in topics:
                raise ValueError(f"Duplicate section {r['topic_id']}")
            topics[r["topic_id"]] = (head, r)
    if not topics:
        raise ValueError("No single-head sections in the requested years")

    speeches = {}
    for r in read(directory / "speeches.csv"):
        if r["topic_id"] not in topics:
            continue
        sid = r["speech_id"]
        if not sid or sid in speeches:
            raise ValueError(f"Empty or duplicate speech ID {sid}")
        speeches[sid] = r
    groups = defaultdict(list)
    for r in read(directory / "events.csv"):
        if r["topic_id"] in topics:
            groups[r["topic_id"]].append(r)
    result = []
    for tid, (head, topic) in topics.items():
        group = groups[tid]
        hashes = {e["source_sha256"] for e in group}
        if len(hashes) != 1 or not re.fullmatch(r"[a-f0-9]{64}", next(iter(hashes))):
            raise ValueError(f"Missing events or inconsistent source fingerprints for {tid}")
        if require_reviewed:
            key = (topic["date"], head, next(iter(hashes)))
            if not reviewed_section(key) or not {"member_name", "cos_phase", "correction_id"} <= group[0].keys():
                raise ValueError(f"Missing COS review or changed source for {tid}")
            expected = match(key, group)
            if any(e["cos_phase"] != expected.get(e["speech_id"], "") for e in group):
                raise ValueError(f"Reviewed COS phase mismatch for {tid}")
        text = defaultdict(list)
        for n, event in enumerate(group, 1):
            if int(event["event_order"]) != n or event["date"] != topic["date"]:
                raise ValueError(f"Unexpected event order or date in {tid} at {n}")
            sid = event["speech_id"]
            if event["kind"] in {"speech", "chair", "question", "interjection"} and not sid:
                raise ValueError(f"Unlinked speech in {tid} at {n}")
            if not sid:
                continue
            row = speeches.get(sid)
            if (not row or row["topic_id"] != tid or row["date"] != topic["date"]
                    or not event["member_name_original"]
                    or event["member_name_original"] != row["member_name_original"]):
                raise ValueError(f"Broken attribution link {tid} at {n}")
            if "cos_phase" in event or "cos_phase" in row:
                for field in ("member_name", "correction_id", "cos_phase"):
                    if event.get(field) != row.get(field):
                        raise ValueError(f"Broken {field} link {tid} at {n}")
            text[sid].append(event["text"])
        for sid, pieces in text.items():
            if " ".join(pieces) != speeches.pop(sid)["text"]:
                raise ValueError(f"Text mismatch for {sid}")
        visible = "".join("".join(e["source_text"] for e in group).replace("\ufeff", "").split())
        result.append(dict(date=topic["date"], head=head, topic_id=tid, title=topic["title"],
                           events=len(group), linked_rows=len(text), source_sha256=hashes.pop(),
                           visible_sha256=hashlib.sha256(visible.encode()).hexdigest(),
                           unattributed=sum(e["kind"] == "unattributed" for e in group),
                           inferred_segments=len({e["speech_id"] for e in group
                                                  if e["attribution"] == "after_heading"
                                                  and e["speech_id"]})))
    if speeches:
        raise ValueError(f"Speech without corresponding events: {next(iter(speeches))}")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--start", type=int, default=2016)
    parser.add_argument("--stop", type=int, default=2026)
    parser.add_argument("--expect", type=int, help="Fail if the number of sections differs")
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--require-reviewed", action="store_true",
                        help="Require reviewed v2 sections and the recorded speech phases")
    args = parser.parse_args()
    results = audit(args.directory, args.start, args.stop, args.require_reviewed)
    if args.expect is not None and len(results) != args.expect:
        raise SystemExit(f"Expected {args.expect} sections, found {len(results)}")
    if args.csv:
        with args.csv.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(results[0]))
            writer.writeheader()
            writer.writerows(results)
    print(len(results), "single-head sections,", sum(r["linked_rows"] for r in results),
          "linked rows,", sum(r["unattributed"] for r in results), "unattributed events")
