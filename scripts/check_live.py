"""Read-only probes of dated, parsed full sittings. Print counts and digests only."""
import argparse
import csv
import hashlib
import json
import sys
import time

from sgparl import api, cli, pre2012


def check(day):
    if day < "2012-09-10":
        frames = pre2012._process_one_date(day, with_events=True)
    else:
        data = api.fetch_full_report(day)
        frames = cli._process_one_date(day, with_events=True, data=data)
    speeches, events = frames["speeches"], frames["events"]
    if not frames["topics"].shape[0] or speeches.empty or frames["attendance"].empty:
        raise ValueError("Expected topics, speakers and a roll for this probe")
    if (not speeches.speech_id.is_unique or set(speeches.speech_id) != set(events.speech_id) - {""}
            or not set(events.topic_id) <= set(frames["topics"].topic_id)):
        raise ValueError("Broken speech or topic link")
    hashes = events.groupby("topic_id", sort=False).source_sha256.first()
    digest = hashlib.sha256("\n".join(hashes).encode()).hexdigest()
    print("LIVE", json.dumps(dict(date=day, digest=digest, words=int(speeches.num_words.sum()),
                                  **{key: len(df) for key, df in frames.items()})), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", help="Also check seeded Version 2 dates from YYYY-MM-DD onwards")
    args = parser.parse_args()
    days = {"1956-02-08", "2011-03-02", "2012-03-05", "2024-05-07", "2026-03-04"}
    if args.since:
        with cli._seeds_path().open() as stream:
            days.update(row["Sitting_Date"] for row in csv.DictReader(stream)
                        if row["Version"] == "2" and row["Sitting_Date"] >= args.since)
    failures = 0
    for day in sorted(days):
        try:
            check(day)
        except Exception as exc:
            print("Failed", day, type(exc).__name__, str(exc)[:250], flush=True)
            failures += 1
        time.sleep(0.5)
    if not api.check_sitting("2024-05-07", strict=True):
        raise ValueError("Missing known date in search")
    sys.exit(bool(failures))
