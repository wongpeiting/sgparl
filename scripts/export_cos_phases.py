"""Reconstruct the public phase index from an extracted, reviewed v2 register.

The index contains no transcript text. Write to a new file and compare with
seeds/cos_phases.csv before accepting an updated review.
"""
import argparse
from collections import defaultdict
import csv
from pathlib import Path

from build_cos_register import check_review, index_by, require, rows
from sgparl.cos_phases import PHASES, signature


def section_record(section, group):
    key = section["topic_id"]
    require(group and len(group) == int(section["events"]), f"missing events in {key}")
    digest, starts = signature(group)
    seen = {}
    first = defaultdict(list)
    for n, e in enumerate(group, 1):
        require(int(e["event_order"]) == n and all(
            e[k] == section[k] for k in ("date", "topic_id", "source_sha256")
        ), f"changed section {key} event {n}")
        if e["kind"] != "speech":
            continue
        phase = e["roster_phase"]
        sid = e["speech_id"]
        require(sid and phase in PHASES and seen.setdefault(sid, phase) == phase,
                f"missing or conflicting reviewed phase at {key} event {n}")
        if str(n) == starts[sid]:
            first[phase].append(str(n))
    return dict(date=section["date"], head=section["head"],
                source_sha256=section["source_sha256"], span_sha256=digest,
                **{p: " ".join(first[p]) for p in PHASES})


def export(review, out):
    csv.field_size_limit(50_000_000)
    check_review(review)
    sections = index_by(list(rows(review / "sections.csv")), "topic_id")
    groups = defaultdict(list)
    for e in rows(review / "annual_transcript.csv"):
        groups[e["topic_id"]].append(e)
    require(sections.keys() == groups.keys() and sections, "section inventory mismatch")
    data = [section_record(s, groups[t]) for t, s in sections.items()]
    with out.open("x", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(data[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(data)
    return len(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(export(args.review, args.out), "reviewed sections")
