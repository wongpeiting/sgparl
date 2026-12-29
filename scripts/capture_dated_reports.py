"""Capture only public SPRS day reports. Keep the source files off the public branch."""
import csv, hashlib, json, time, zipfile
from datetime import datetime
from pathlib import Path
from sgparl import api, pre2012

days = ["1956-02-08", "2011-03-02", "2012-03-05"]
with open("seeds/dates.csv") as file:
    days.extend(row["Sitting_Date"] for row in csv.DictReader(file)
                if "2024-04-01" <= row["Sitting_Date"] <= "2026-11-04")
assert len(set(days)) == len(days) == 74
errors = []
with zipfile.ZipFile("reports.zip", "x", zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
    for day in days:
        for attempt in range(3):
            try:
                if day < "2012-09-10":
                    html, data = pre2012.fetch_full_report(api._to_ddmmyyyy(day))
                    if pre2012.parse_sitting_metadata(html)["date"] != day:
                        raise ValueError("Mismatched date")
                else:
                    data = api.fetch_full_report(day)
                break
            except Exception as exc:
                print("Check", day, type(exc).__name__, flush=True)
                time.sleep(2 * (attempt + 1))
        else:
            errors.append(day)
            continue
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        bundle.writestr(day + ".json", raw)
        print("CAPTURE", day, len(raw), hashlib.sha256(raw).hexdigest(), flush=True)
        time.sleep(0.6)
print("CHECKSUM", hashlib.sha256(Path("reports.zip").read_bytes()).hexdigest())
if errors:
    raise SystemExit("Dates needing retry " + ", ".join(errors))
