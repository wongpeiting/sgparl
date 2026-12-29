# sgparl/cli.py
import argparse
import csv
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

import pandas as pd

from sgparl import api
from sgparl.api import fetch, check_sitting, NoSittingError, IncompleteSittingError
from sgparl.enrich import resolve_role_titles
from sgparl.parse import (
    extract_adjournment_time, parse_attendance, parse_debate, parse_sittings, parse_topics,
)


def _seeds_path():
    """Path to seeds/dates.csv, relative to this repo."""
    return Path(__file__).parent.parent / "seeds" / "dates.csv"


def _members_path():
    """Path to seeds/member.csv, relative to this repo."""
    return Path(__file__).parent.parent / "seeds" / "member.csv"


def _load_members(parliament=None):
    """Load member.csv as a lookup dict: name -> {party, gender}.

    If parliament number is given, filter to that parliament term.
    This handles MPs who changed party between terms (e.g. NMP -> PAP).
    Leave unmatched terms blank to avoid projecting later affiliations backwards.
    """
    members_file = _members_path()
    if not members_file.exists():
        return {}
    df = pd.read_csv(members_file)

    if "parliament" in df.columns:
        if parliament is None:
            return {}
        df = df[pd.to_numeric(df["parliament"], errors="coerce") == parliament]
    result = {}
    for name, rows in df.groupby("mp_name"):
        # Preserve missing or conflicting values instead of borrowing from
        # another sitting or inferring them from the speaker's name.
        result[name] = {}
        for field in ("party", "gender"):
            values = rows[field].dropna().unique()
            result[name][field] = values[0] if len(values) == 1 else ""
    return result


def _enrich_with_members(dataframes):
    """Add party and gender columns to attendance and speeches DataFrames."""
    # Get parliament number from sittings data
    parliament = None
    if "sittings" in dataframes and len(dataframes["sittings"]):
        number = dataframes["sittings"]["parliament"].iloc[0]
        if str(number).strip().isdigit():
            parliament = int(number)

    members = _load_members(parliament=parliament)
    for key in ("attendance", "speeches"):
        if key in dataframes:
            df = dataframes[key]
            name_col = "member_name"
            df["party"] = df[name_col].map(lambda n: members.get(n, {}).get("party", ""))
            df["gender"] = df[name_col].map(lambda n: members.get(n, {}).get("gender", ""))
            dataframes[key] = df

    return dataframes


def _correct_attendance(dataframes):
    """Compatibility hook. Preserve the original roll call, even for speakers.

    Written answers, for example, can be filed without attending the sitting.
    Analysis of speaking activity belongs in a separate derived measure.
    """
    return dataframes


def resolve_dates(dates=None, date_from=None, date_to=None):
    """Resolve which dates to scrape.

    If explicit dates given, return them sorted.
    If date_from/date_to given, filter seeds/dates.csv for sitting dates in range.
    """
    if dates:
        return sorted(set(dates))

    seeds_file = _seeds_path()
    if not seeds_file.exists():
        print(f"Warning: {seeds_file} not found. Cannot resolve date range.")
        return []

    seed_df = pd.read_csv(seeds_file)
    all_dates = sorted(seed_df["Sitting_Date"].tolist())

    filtered = [d for d in all_dates if date_from <= d <= date_to]
    return filtered


def update_seeds():
    """Scan for new sitting dates from the last known date to today.

    Checks each weekday (Mon-Fri) against the Parliament API and appends
    any new sitting dates to seeds/dates.csv.
    """
    seeds_file = _seeds_path()
    if not seeds_file.exists():
        print(f"Error: {seeds_file} not found.")
        sys.exit(1)

    seed_df = pd.read_csv(seeds_file)
    known_dates = set(seed_df["Sitting_Date"].tolist())
    last_date = max(known_dates)

    start = datetime.strptime(last_date, "%Y-%m-%d") + timedelta(days=1)
    end = datetime.today()
    today_str = end.strftime("%Y-%m-%d")

    print(f"Scanning for new sittings from {start.strftime('%Y-%m-%d')} to {today_str}...")

    # Collect weekdays to check
    weekdays = []
    current = start
    while current <= end:
        if current.weekday() < 5:  # Mon-Fri
            weekdays.append(current.strftime("%Y-%m-%d"))
        current += timedelta(days=1)

    print(f"Checking {len(weekdays)} weekdays...")

    new_dates = []
    for i, date in enumerate(weekdays):
        if date in known_dates:
            continue
        # Never advance the latest known date past an unverified day. Leave
        # the seed file intact so a subsequent scan retries the whole gap.
        try:
            has_sitting = check_sitting(date, strict=True)
        except IncompleteSittingError as exc:
            sys.exit(f"{exc}. Seeds unchanged. Re-run --update-seeds.")
        if has_sitting:
            new_dates.append(date)
            print(f"  Found sitting: {date}")
        if (i + 1) % 50 == 0:
            print(f"  Checked {i + 1}/{len(weekdays)} dates, found {len(new_dates)} so far...")

    if not new_dates:
        print("No new sitting dates found.")
        return

    # Append to seeds/dates.csv
    new_rows = pd.DataFrame({
        "Sitting_Date": new_dates,
        "Version": [2] * len(new_dates),
        "Date_Added": [today_str] * len(new_dates),
    })
    updated_df = pd.concat([seed_df, new_rows], ignore_index=True)
    updated_df = updated_df.sort_values("Sitting_Date").drop_duplicates(subset="Sitting_Date")
    _atomic_write(seeds_file, lambda f: updated_df.to_csv(f, index=False))

    print(f"\nAdded {len(new_dates)} new sitting date(s) to {seeds_file}")
    for d in new_dates:
        print(f"  {d}")


def save_output(dataframes, output_dir, fmt):
    """Save DataFrames to output directory as CSV and/or JSON."""
    os.makedirs(output_dir, exist_ok=True)

    for name, df in dataframes.items():
        if fmt in ("csv", "both"):
            path = os.path.join(output_dir, f"{name}.csv")
            df.to_csv(path, index=False)
            print(f"  Saved {path} ({len(df)} rows)")

        if fmt in ("json", "both"):
            path = os.path.join(output_dir, f"{name}.json")
            with open(path, "w") as f:
                json.dump(df.to_dict(orient="records"), f, indent=2)
            print(f"  Saved {path} ({len(df)} rows)")


_MANIFEST = ".sgparl.json"
_TABLES = ("sittings", "attendance", "topics", "speeches", "events")


def _atomic_write(path, write):
    """Publish a complete file in one rename, leaving any prior file intact."""
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8",
                            newline="", delete=False) as tmp:
        try:
            write(tmp)
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def _header(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return next(csv.reader(stream), [])


def _resume(output_dir, tables, *, schema="modern-v1"):
    """Verify all tables against the last committed date before resuming.

    A sitting can genuinely have no speeches. File sizes and ordered headers
    catch truncation or incompatible schemas without guessing from empty rows.
    """
    folder = Path(output_dir)
    manifest = folder / _MANIFEST
    existing = {key for key in _TABLES if (folder / f"{key}.csv").exists()}
    if not manifest.exists():
        if existing:
            raise ValueError(f"Unversioned CSV files in {folder}. Use a new --output directory.")
        return set()

    state = json.loads(manifest.read_text(encoding="utf-8"))
    if (not isinstance(state, dict) or state.get("schema") != schema
            or not isinstance(state.get("tables"), dict)
            or set(state["tables"]) != set(tables) or existing != set(tables)):
        raise ValueError(f"Incompatible or incomplete export in {folder}. Use a new --output directory.")
    for key, spec in state["tables"].items():
        path = folder / f"{key}.csv"
        if (not isinstance(spec, dict) or path.stat().st_size != spec.get("bytes")
                or _header(path) != spec.get("columns")):
            raise ValueError(f"Modified or incomplete table {path}. Check the export before resuming.")
    dates = state.get("dates")
    if not isinstance(dates, list) or not all(isinstance(d, str) for d in dates):
        raise ValueError(f"Invalid date list in {manifest}")
    with (folder / "sittings.csv").open(encoding="utf-8", newline="") as stream:
        recorded = [row.get("date") for row in csv.DictReader(stream)]
    if len(set(dates)) != len(dates) or len(recorded) != len(dates) or set(recorded) != set(dates):
        raise ValueError(f"Inconsistent sitting dates in {manifest}")
    return set(dates)


def append_csv(dataframes, output_dir, *, schema=None):
    """Commit one sitting or roll back all writes, including on interruption.

    Both importers supply a versioned schema. A process killed before the
    manifest rename will leave a detectable size mismatch on the next run.
    """
    folder = Path(output_dir)
    folder.mkdir(parents=True, exist_ok=True)
    if schema:
        dates = _resume(folder, dataframes, schema=schema)
        day = dataframes["sittings"]["date"].item()
        if day in dates or any(not df["date"].eq(day).all() for df in dataframes.values()):
            raise ValueError(f"Duplicate or inconsistent sitting date {day}")
        dates.add(day)
    offsets = {}
    specs = {}
    try:
        for name in sorted(dataframes, key=lambda key: key == "sittings"):
            frame = dataframes[name]
            path = folder / f"{name}.csv"
            exists = path.exists()
            if exists and _header(path) != list(frame.columns):
                raise ValueError(f"Column mismatch in {path}. Use a new --output directory.")
            offsets[path] = path.stat().st_size if exists else None
            frame.to_csv(path, mode="a", header=not exists, index=False)
            specs[name] = {"bytes": path.stat().st_size, "columns": list(frame.columns)}
        if schema:
            state = {"schema": schema, "dates": sorted(dates), "tables": specs}
            _atomic_write(folder / _MANIFEST, lambda f: json.dump(state, f))
    except (Exception, KeyboardInterrupt):
        for path, offset in offsets.items():
            if offset is None:
                path.unlink(missing_ok=True)
            else:
                os.truncate(path, offset)
        raise


def _read_capture(path):
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict) or data.get("error"):
        raise IncompleteSittingError(f"Invalid sitting response in {path}")
    return data


def _process_one_date(date, *, with_events=False, data=None):
    """Fetch, parse and enrich a single sitting. Missing dates raise NoSittingError."""
    if data is None:
        data = fetch(date)
    else:
        api.validate_full_report(date, data)
    print(f"  [{date}] Parsing...")

    sitting_df = parse_sittings(data["metadata"])
    if sitting_df["date"].item() != date or not data["takesSectionVOList"]:
        raise IncompleteSittingError(f"Missing or inconsistent sitting data for {date}")
    end_time = extract_adjournment_time(date, data["takesSectionVOList"])
    sitting_df["end_time"] = end_time or ""
    if end_time and sitting_df["datetime"].iloc[0]:
        try:
            start = datetime.strptime(sitting_df["datetime"].iloc[0], "%Y-%m-%dT%H:%M:%S")
            end_dt = datetime.strptime(f"{date} {end_time}", "%Y-%m-%d %I:%M %p")
            sitting_df["duration_hours"] = round((end_dt - start).total_seconds() / 3600, 2)
        except ValueError:
            sitting_df["duration_hours"] = ""
    else:
        sitting_df["duration_hours"] = ""

    speeches, events = parse_debate(date, data["takesSectionVOList"])
    if not events.empty:
        unattributed = (events["kind"] == "unattributed").sum()
        if unattributed:
            print(f"  [{date}] {unattributed} unattributed blocks. "
                  "Review events.csv or rerun with --with-events in a new directory.")
    dfs = {
        "sittings": sitting_df,
        "attendance": parse_attendance(date, data["attendanceList"]),
        "topics": parse_topics(date, data["takesSectionVOList"]),
        "speeches": resolve_role_titles(speeches),
    }
    if with_events:
        # Role-only labels (for example The Prime Minister) resolve in the
        # enrichment step above, after parsing the event stream.
        credits = dfs["speeches"].set_index("speech_id")["member_name"]
        events["member_name"] = events["speech_id"].map(credits).fillna("")
        dfs["events"] = events

    dfs = _enrich_with_members(dfs)
    dfs = _correct_attendance(dfs)
    return dfs


def main():
    parser = argparse.ArgumentParser(
        prog="sgparl",
        description="Scrape Singapore Parliament Hansard speeches to local files.",
    )
    parser.add_argument(
        "--update-seeds", action="store_true",
        help="Scan for new sitting dates and update seeds/dates.csv",
    )
    parser.add_argument(
        "--date", nargs="+", help="One or more sitting dates (YYYY-MM-DD)"
    )
    parser.add_argument("--from", dest="date_from", help="Start date for range (YYYY-MM-DD)")
    parser.add_argument("--to", dest="date_to", help="End date for range (YYYY-MM-DD)")
    parser.add_argument(
        "--output", default="data", help="Output directory (default: data)"
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--input-dir", type=Path, help="Read saved YYYY-MM-DD.json full sittings offline")
    source.add_argument("--full-report", action="store_true",
                        help="Request the full sitting in one POST, including the printed roll")
    parser.add_argument(
        "--fresh", action="store_true",
        help="Delete existing output and re-scrape from scratch "
             "(default: resume, skipping dates already scraped)",
    )
    parser.add_argument(
        "--with-events", action="store_true",
        help="Include source order, headings, procedures and attribution in events.csv/JSON.",
    )
    parser.add_argument(
        "--workers", type=int, default=1,
        help="Parallel report-content downloads per sitting (default: 1). "
             "Use 4-6 to speed up large scrapes; higher loads the API more.",
    )
    parser.add_argument(
        "--format",
        dest="fmt",
        choices=["csv", "json", "both"],
        default="csv",
        help="Output format (default: csv)",
    )
    args = parser.parse_args()

    if args.update_seeds:
        update_seeds()
        return

    api.WORKERS = max(1, args.workers)

    if not args.date and not (args.date_from and args.date_to):
        parser.error("Provide --date or both --from and --to")

    if (args.date_from and not args.date_to) or (args.date_to and not args.date_from):
        parser.error("Both --from and --to are required for date ranges")

    dates = resolve_dates(
        dates=args.date, date_from=args.date_from, date_to=args.date_to
    )

    if not dates:
        print("No sitting dates found for the given range.")
        sys.exit(0)

    expected = set()
    if _seeds_path().exists():
        seeds = pd.read_csv(_seeds_path(), dtype=str)
        expected = set(seeds["Sitting_Date"])
        old = set(seeds.loc[seeds["Version"] == "1", "Sitting_Date"])
        last_old = max(old, default="")
        if any(day in old or (day not in expected and day <= last_old) for day in dates):
            parser.error("Legacy sitting requested. Use python -m sgparl.pre2012 "
                         "for Version 1 dates, and run Version 2 dates separately.")

    # JSON-only exports keep their resumable CSVs out of the public tables.
    # Never implicitly delete or overwrite checkpoints when changing formats.
    tables = list(_TABLES if args.with_events else _TABLES[:-1])
    output = Path(args.output)
    hidden = output / ".sgparl-json"
    folder = hidden if args.fmt == "json" else output
    if args.fresh:
        for directory in (output, hidden):
            (directory / _MANIFEST).unlink(missing_ok=True)
            for name in _TABLES:
                for ext in ("csv", "json"):
                    (directory / f"{name}.{ext}").unlink(missing_ok=True)
    other = output if folder == hidden else hidden
    if (other / _MANIFEST).exists() or any((other / f"{key}.csv").exists() for key in _TABLES):
        parser.error("Output uses another checkpoint format. Use a new --output directory.")
    existing_json = any((output / f"{key}.json").exists() for key in _TABLES)
    if existing_json and not (folder / _MANIFEST).exists():
        parser.error("Unversioned JSON output exists. Use a new --output directory.")
    # Do not silently skip dates from an older, uncorrected export.
    schema = "modern-full-v2" if args.full_report or args.input_dir else "modern-v2"
    try:
        done = _resume(folder, tables, schema=schema)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    todo = [d for d in dates if d not in done]
    if done:
        print(f"Resuming: {len(done)} date(s) already scraped, {len(todo)} to go.")
    print(f"Scraping {len(todo)} date(s)"
          + (f": {', '.join(todo)}" if len(todo) <= 12 else f" ({todo[0]} ... {todo[-1]})"))

    scraped = 0
    failed = []
    for date in todo:
        try:
            kwargs = {}
            if args.input_dir:
                kwargs["data"] = _read_capture(args.input_dir / f"{date}.json")
            elif args.full_report:
                if date != todo[0]:
                    api.time.sleep(api.REQUEST_PAUSE)
                kwargs["data"] = api.fetch_full_report(date)
            dfs = _process_one_date(date, with_events=args.with_events, **kwargs)
            append_csv(dfs, folder, schema=schema)
            scraped += 1
            print(f"  [{date}] Done "
                  f"({len(dfs['speeches'])} speeches, {len(dfs['topics'])} topics)")
        except NoSittingError:
            if date in expected:
                failed.append(date)
                print(f"  [{date}] Known sitting returned no data. Will retry on next run.")
            else:
                print(f"  [{date}] No sitting found, skipping")
        except Exception as e:
            failed.append(date)
            print(f"  [{date}] Error: {e} -- will retry on next run")

    if scraped == 0 and not done:
        print("No data scraped.")
        sys.exit(1 if failed else 0)

    if failed:
        sys.exit("Incomplete dates: " + ", ".join(failed))
    if args.fmt in ("json", "both") or existing_json:
        print("\nWriting JSON output from CSVs...")
        for name in tables:
            df = pd.read_csv(folder / f"{name}.csv", keep_default_na=False)
            records = df.to_dict(orient="records")
            _atomic_write(output / f"{name}.json", lambda f: json.dump(records, f, indent=2))

    print(f"\nDone! Output in {args.output}/")
