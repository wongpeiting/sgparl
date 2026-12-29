"""Read-only probes of dated, parsed full sittings. Print counts and digests only."""
import argparse
import csv
import hashlib
import json
import sys
import time

from sgparl import api, cli, pre2012
from sgparl.cos import single_head


def cos_checks(day, events, topics):
    """Match by day, head and occurrence, even if earlier reports move."""
    seen = {}
    for topic in topics.itertuples():
        head = single_head(topic.title)
        if not head:
            continue
        seen[head] = seen.get(head, 0) + 1
        rows = events[events.topic_id == topic.topic_id]
        visible = "".join("".join(rows.source_text).replace("\ufeff", "").split())
        fields = ["kind", "attribution", "member_name_original", "heading", "text"]
        parsed = json.dumps(rows[fields].values.tolist(), ensure_ascii=False)
        print("COS", json.dumps({
            "key": f"{day}-{head}-{seen[head]}",
            "source": rows.source_sha256.iloc[0],
            "visible": hashlib.sha256(visible.encode()).hexdigest(),
            "parsed": hashlib.sha256(parsed.encode()).hexdigest(),
        }), flush=True)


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
    # An inferred return must have both a chair interruption and an earlier
    # speech by the same person, all within the same topic.
    resumed = events.attribution == "resumed_after_chair"
    supported = (
        (events.kind == "speech") & (events.kind.shift() == "chair")
        & (events.kind.shift(2) == "speech")
        & (events.topic_id == events.topic_id.shift(2))
        & (events.member_name_original == events.member_name_original.shift(2))
        & (events.speech_id != events.speech_id.shift(2))
    )
    if (resumed & ~supported).any():
        raise ValueError("Unsupported return after a chair intervention")
    hashes = events.groupby("topic_id", sort=False).source_sha256.first()
    cos_checks(day, events, frames["topics"])
    digest = hashlib.sha256("\n".join(hashes).encode()).hexdigest()
    print("LIVE", json.dumps(dict(date=day, digest=digest, words=int(speeches.num_words.sum()),
                                  resumed_after_chair=int(resumed.sum()),
                                  **{key: len(df) for key, df in frames.items()})), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", help="Also check seeded Version 2 dates from YYYY-MM-DD onwards")
    parser.add_argument("--cos", action="store_true", help="Include 2025 and 2026 COS plus historical title regression dates")
    args = parser.parse_args()
    days = {"1956-02-08", "2011-03-02", "2012-03-05", "2024-05-07", "2026-03-04"}
    if args.cos:
        days.update({"2017-03-02", "2017-03-03", "2019-02-28", "2019-03-04",
                     "2019-03-05", "2019-03-07"})
        days.update({"2025-02-28", "2025-03-03", "2025-03-04", "2025-03-05",
                     "2025-03-06", "2025-03-07", "2025-03-10", "2026-02-26",
                     "2026-02-27", "2026-03-02", "2026-03-03", "2026-03-04",
                     "2026-03-05", "2026-03-06"})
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
