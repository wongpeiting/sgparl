"""Small read-only probes. Report counts and endpoint errors, never report bodies."""
import sys
from datetime import datetime

import requests

from sgparl import api, pre2012


def check(day):
    key = datetime.strptime(day, "%Y-%m-%d").strftime("%d-%m-%Y")
    response = requests.post(f"{api.BASE}/getHansardReport/", json={"sittingDate": key},
                             headers=api.HEADERS, timeout=60)
    response.raise_for_status()
    data = response.json()
    if day < "2012-09-10":
        html = data.get("htmlFullContent") or ""
        if not html or pre2012.parse_sitting_metadata(html)["date"] != day:
            raise ValueError("Expected dated Version 1 HTML")
        return f"{len(html)} characters of dated HTML"
    topics = data.get("takesSectionVOList") or []
    if (data.get("metadata", {}).get("sittingDate") != key or not topics
            or any(not (t.get("content") or "").strip() for t in topics)):
        raise ValueError("Incomplete or undated Version 2 response")
    return f"{len(topics)} nonempty topics"


def check_search(day):
    if not api.check_sitting(day, strict=True):
        raise ValueError("Missing known sitting")
    return "known sitting found"


if __name__ == "__main__":
    failures = 0
    for probe, day in [(check, "2011-03-02"), (check, "2012-03-05"),
                       (check, "2024-05-07"), (check_search, "2024-05-07")]:
        try:
            print(probe.__name__, day, probe(day), flush=True)
        except Exception as exc:
            print(probe.__name__, day, type(exc).__name__, str(exc)[:300], flush=True)
            failures += 1
    sys.exit(bool(failures))
