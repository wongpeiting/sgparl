"""Compare speaker order using the pinned OpenHansard examples without a network call."""
import argparse
from collections import Counter
import csv
import hashlib
from itertools import groupby
import json
from pathlib import Path
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sgparl.legacy import parse_topics_and_speeches
from sgparl.parse import parse_debate


# SHA-256 of the sorted filename to Git blob ID map, no transcripts bundled.
CORPUS = "33386c3620337bfa9690fa915f470fda16c81daf2edb870d6c23c9a087a129a7"

KNOWN_CREDITS = {
    "addenda_signed_at_the_end_of_each_part_credits_each_signer.json",
    "addenda_signed_under_a_non_ministry_heading_credits_the_minister.json",
    "adjournment_with_en_dash_entity_credits_the_mover.json",
    "budget_heading_lines_that_are_no_subject_heading_get_no_row.json",
    "header_table_dropped_from_atbp_row.json",
    "minister_addendum_with_a_bare_name_line_is_attributed.json",
}


def sequence(labels):
    def normalise(label):
        normal = unicodedata.normalize("NFKC", label or "").casefold()
        return "".join(c for c in normal if c.isalnum())
    return [key for key, _ in groupby(filter(None, map(normalise, labels)))]


def compare(record):
    html = record["html"]
    if record["report_version"] == "sprs2":
        _, rows, events = parse_topics_and_speeches(html, "sample", with_events=True)
    else:
        topic = dict(title=record["title"], content=html,
                     reportId=f"{record['report_type']}-{record['source_report_id']}")
        rows, events = (df.to_dict("records") for df in parse_debate("sample", [topic]))
    expected = sequence(s for s, _, kind, *_ in record["expected_rows"] if kind == "SPEECH")
    actual = sequence(r["member_name_original"] for r in rows)
    if actual == expected:
        return "speech match" if expected else "both empty"
    # Report a strict discrepancy even when the name appears as a
    # documentary or procedural credit. Never count these as speeches.
    credits = sequence(e["member_name_original"] for e in events
                       if e["speech_id"] or e["kind"] in {"signature", "document", "motion"})
    return "credit only" if credits == expected else "different"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixtures", type=Path)
    parser.add_argument("--csv", type=Path, help="New path for the case-by-case results")
    args = parser.parse_args()
    files = {p.name: p.read_bytes() for p in sorted(args.fixtures.glob("*.json"))}
    blobs = {name: hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest() for name, b in files.items()}
    if hashlib.sha256(json.dumps(blobs, sort_keys=True).encode()).hexdigest() != CORPUS:
        parser.error("Use the unmodified 239 JSON fixtures from the revision in the README")
    rows = []
    for name, data in files.items():
        record = json.loads(data)
        result = compare(record)
        rows.append(dict(fixture=name, version=record["report_version"], result=result))
        if result in {"credit only", "different"}:
            print(result, name)
    if args.csv:
        with args.csv.open("x", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    counts = Counter(r["result"] for r in rows)
    print(dict(counts))
    print("Strict matches including empty sequences:", counts["speech match"] + counts["both empty"],
          "of", len(rows))
    credited = {r["fixture"] for r in rows if r["result"] == "credit only"}
    if counts["different"] or credited != KNOWN_CREDITS:
        raise SystemExit("Check the changed speaker sequences")


if __name__ == "__main__":
    main()
