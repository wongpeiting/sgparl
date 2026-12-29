# sgparl/api.py
"""Post-2012 Hansard scraping against the current sprs3 API.

Use JSON POST requests. The sitting endpoint requires a trailing slash.

  * ``POST /search/getHansardReport/`` -- full sitting, including the roll.
  * ``POST /search/searchResult``    -- enumerate the reports for a date range.
  * ``POST /search/getHansardTopic`` -- fetch one report's full HTML content.
  * ``POST /search/fetchData``       -- filter options incl. the MP roster.

``fetch(date)`` is an adapter: it drives the two content endpoints and rebuilds
the ``{metadata, attendanceList, takesSectionVOList}`` structure that the rest of
the pipeline (``parse.py``) already knows how to consume, so no other module had
to change.

Use fetch_full_report(date) for the roll and start time. The default
search-and-topic route supplies report IDs but lacks these two fields.
Missing reports or topic bodies raise IncompleteSittingError before export.
"""
import datetime
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from bs4 import BeautifulSoup


BASE = "https://sprs.parl.gov.sg/search"

# The API 500s bare requests; it wants a browser-ish UA and a same-site referer.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    ),
    "Content-Type": "application/json",
    "Referer": "https://sprs.parl.gov.sg/search/",
}

PAGE_SIZE = 20          # searchResult returns at most 20 rows per call
MAX_SWEEPS = 15         # cap on repeated sweeps (see _search_reports)
NO_GAIN_LIMIT = 4       # give up after this many consecutive fruitless sweeps
REQUEST_PAUSE = 0.25    # polite delay between sequential requests (seconds)
MAX_RETRIES = 4         # the API 500s intermittently; retry with backoff
WORKERS = 1             # parallel report-content downloads (set via CLI --workers)

# New report-type prefixes (from the reportId) -> the section_type codes this
# project has always used in topics.csv. Anything unmapped falls back to "OS".
_SECTION_MAP = {
    "oral-answer": "OA",
    "written-answer-na": "WANA",
    "written-answer": "WA",
    "bill-intro": "BI",
    "bill": "BI",
    "budget": "BP",
    "president-address": "BP",
    "presidential-address": "BP",
}

_session = requests.Session()
_session.headers.update(HEADERS)


class NoSittingError(Exception):
    """Raised when the API returns no reports for a given date."""
    pass


class IncompleteSittingError(RuntimeError):
    """The API did not return a complete sitting. Leave this date retryable."""


def _to_ddmmyyyy(date_str):
    """Convert YYYY-MM-DD to zero-padded DD-MM-YYYY (metadata format)."""
    dt = datetime.datetime.strptime(date_str, "%Y-%m-%d")
    return dt.strftime("%d-%m-%Y")


def _solr_daterange(date_str):
    """Build the Solr day-range string searchResult filters on.

    The server ignores the fromday/frommonth/... fields but honours a Solr range
    on the date_dt field, e.g. "2020-01-06T00:00:00Z TO 2020-01-06T23:59:59Z".
    """
    return f"{date_str}T00:00:00Z TO {date_str}T23:59:59Z"


def _search_body(date_str, start_index):
    """Body for a searchResult call: browse (empty keyword) one day, one page."""
    return {
        "keyword": "",
        "reportContent": "with all the words",
        "parliamentNo": "",
        "selectedSort": "date_dt desc",
        "portfolio": [],
        "mpName": "",
        "rsSelected": "",
        "lang": "",
        "startIndex": str(start_index),
        "endIndex": str(start_index + PAGE_SIZE - 1),
        "titleChecked": "false",
        "footNoteChecked": "false",
        "ministrySelected": [],
        "fromday": "", "frommonth": "", "fromyear": "",
        "today": "", "tomonth": "", "toyear": "",
        "dateRange": _solr_daterange(date_str),
    }


def _post(endpoint, payload):
    """POST with retry/backoff. Returns parsed JSON, or raises after retries."""
    last_exc = None
    for attempt in range(MAX_RETRIES):
        try:
            resp = _session.post(f"{BASE}/{endpoint}", json=payload, timeout=45)
            if endpoint == "searchResult" and resp.status_code in {200, 400, 500}:
                try:
                    body = resp.json()
                except ValueError:
                    body = None
                if body == {"errorCode": 0, "description": "No Results Found"}:
                    return []
            # The API uses 500 both for real errors and transient hiccups.
            if resp.status_code == 500 and attempt < MAX_RETRIES - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            resp.raise_for_status()
            return resp.json()
        except (requests.RequestException, ValueError) as exc:
            last_exc = exc
            time.sleep(1.5 * (attempt + 1))
    raise last_exc


def _post_safe(endpoint, payload):
    """Like _post but returns None instead of raising, for best-effort paging."""
    try:
        return _post(endpoint, payload)
    except Exception:
        return None


def _as_list(payload):
    """searchResult returns either a JSON array or an object keyed "0","1",..."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        return [v for v in payload.values() if isinstance(v, dict)]
    return []


def _report_prefix(report_id):
    """oral-answer-2101# -> oral-answer (drops the trailing -<n> and #)."""
    rid = report_id.rstrip("#")
    parts = rid.rsplit("-", 1)
    if len(parts) == 2 and parts[1].isdigit():
        return parts[0]
    return rid


def _section_type(report_id):
    return _SECTION_MAP.get(_report_prefix(report_id), "OS")


def _report_sort_key(report_id):
    """Deterministic ordering: group by type, then by numeric id ascending."""
    rid = report_id.rstrip("#")
    parts = rid.rsplit("-", 1)
    if len(parts) == 2 and parts[1].isdigit():
        return (parts[0], int(parts[1]))
    return (rid, 0)


def _validate_identity(row, date, report_id=None):
    """The API does not always repeat identifiers. Reject conflicting ones."""
    supplied_id = row.get("reportId")
    if report_id and supplied_id is not None:
        if str(supplied_id).strip().rstrip("#") != report_id:
            raise IncompleteSittingError(
                f"Expected {report_id} for {date}, got report {supplied_id!r}"
            )
    supplied_date = row.get("sittingDate")
    if supplied_date not in (None, ""):
        value = str(supplied_date).strip()
        try:
            day = datetime.datetime.strptime(value, "%d-%m-%Y").date().isoformat()
        except ValueError:
            day = value  # Some records already have an ISO date.
        if day != date:
            raise IncompleteSittingError(
                f"Expected {report_id or supplied_id} on {date}, got {supplied_date!r}"
            )


def _search_page(date, payload):
    """Return canonical IDs and reported total. Unknown is distinct from zero."""
    if not isinstance(payload, (dict, list)):
        return {}, None
    rows = _as_list(payload)
    if isinstance(payload, dict):
        if payload.get("error"):
            return {}, None
        rows.insert(0, payload)  # The total may be on the enclosing object.
    found = {}
    total = 0 if not payload else None
    for row in rows:
        if not isinstance(row, dict):
            continue
        count = str(row.get("maxResult", "")).strip()
        if count.isdecimal():
            total = max(total or 0, int(count))
        report_id = row.get("reportId")
        if isinstance(report_id, str) and report_id.strip().rstrip("#"):
            _validate_identity(row, date)
            found.setdefault(report_id.strip().rstrip("#"), row)
    return found, total


def _search_reports(date_str):
    """Enumerate every report for a sitting date.

    searchResult is load-balanced across two backend nodes that report slightly
    different totals and orderings, so a single linear pass through startIndex
    misses rows -- and if the *smaller* node answers first, its maxResult would
    fool us into stopping early. So we (1) probe maxResult a few times and keep
    the largest, then (2) sweep pages deep enough to cover it (plus a buffer),
    deduping by reportId, until the unique count reaches maxResult or several
    consecutive sweeps add nothing new.
    """
    seen = {}
    max_result = 0

    def collect(start):
        nonlocal max_result
        payload = _post_safe("searchResult", _search_body(date_str, start))
        rows, total = _search_page(date_str, payload)
        for report_id, row in rows.items():
            seen.setdefault(report_id, row)
        max_result = max(max_result, total or 0)
        return total is not None or bool(rows)

    # (1) Probe the reported total a few times; nodes disagree, take the max.
    valid_probes = 0
    for _ in range(3):
        valid_probes += collect(0)
        time.sleep(REQUEST_PAUSE)

    if not max_result:
        if seen or valid_probes < 3:
            raise IncompleteSittingError(
                f"Cannot establish searchResult total for {date_str} "
                f"({len(seen)} report IDs, {valid_probes}/3 valid probes)"
            )
        return seen, 0

    # (2) Sweep enough pages to cover the larger node, with one buffer page.
    # Page fetches are best-effort: a transient 500 just drops that page, and a
    # later sweep re-fetches it, rather than aborting the whole sitting.
    no_gain = 0
    for _ in range(MAX_SWEEPS):
        if len(seen) >= max_result:
            break
        before = len(seen)
        old_target = max_result
        for start in range(0, old_target + PAGE_SIZE + 1, PAGE_SIZE):
            collect(start)
            time.sleep(REQUEST_PAUSE)
        no_gain = no_gain + 1 if len(seen) == before and max_result == old_target else 0
        if no_gain >= NO_GAIN_LIMIT:
            break
    return seen, max_result


def _fetch_topic(report_id):
    """Fetch one report's content + metadata. Returns the resultHTML dict,
    or None if the API could not be reached after retries."""
    data = _post_safe("getHansardTopic", {"id": report_id.rstrip("#")})
    if not isinstance(data, dict) or data.get("error"):
        return None
    topic = data.get("resultHTML")
    # Modern assents are a bill list, with no debate HTML. Preserve the
    # structured response separately and still require a dated report ID.
    if report_id.startswith("atbp-") and topic is None:
        detail = data.get("resultData")
        if isinstance(detail, dict):
            return {"atbpList": detail.get("atbpList")}
    return topic if isinstance(topic, dict) else None


def _build_metadata(topic_meta, date_str):
    """Assemble the old-shape sitting metadata from a report's metadata.

    Field names differ between the APIs (parlNo vs parlimentNO, etc.). The
    sitting start time is not exposed by the new API, so startTimeStr is left
    blank and parse_sittings degrades gracefully.
    """
    sitting_date = topic_meta.get("sittingDate")
    if sitting_date:
        # New API gives "6-1-2020"; normalise to zero-padded DD-MM-YYYY.
        try:
            dt = datetime.datetime.strptime(sitting_date, "%d-%m-%Y")
            sitting_date = dt.strftime("%d-%m-%Y")
        except ValueError:
            sitting_date = _to_ddmmyyyy(date_str)
    else:
        sitting_date = _to_ddmmyyyy(date_str)

    return {
        "sittingDate": sitting_date,
        "startTimeStr": "",  # not available from the sprs3 API
        "parlimentNO": topic_meta.get("parlNo", ""),
        "sessionNO": topic_meta.get("sessionNo", ""),
        "volumeNO": topic_meta.get("volumeNo", ""),
        "sittingNO": topic_meta.get("sittingNo", ""),
    }


def check_sitting(date, *, strict=False):
    """Probe a day. Seed discovery uses strict mode to keep gaps retryable.

    Preserve the original best-effort boolean for interactive callers. A seed
    scan may advance past an empty day only after three valid empty probes.
    """
    try:
        for attempt in range(3 if strict else 1):
            if attempt:
                time.sleep(REQUEST_PAUSE)
            reports, total = _search_page(
                date, _post_safe("searchResult", _search_body(date, 0))
            )
            if reports and total:
                return True
            if reports or total != 0:
                raise IncompleteSittingError(f"Cannot verify sitting on {date}")
    except IncompleteSittingError:
        if strict:
            raise
    return False


def validate_full_report(date, data):
    """Validate saved and live Version 2 envelopes before writing a checkpoint."""
    if not isinstance(data, dict) or data.get("error"):
        raise IncompleteSittingError(f"No sitting envelope for {date}")
    metadata = data.get("metadata")
    sections = data.get("takesSectionVOList")
    if (not isinstance(metadata, dict) or metadata.get("sittingDate") != _to_ddmmyyyy(date)
            or not isinstance(data.get("attendanceList"), list)
            or not isinstance(sections, list) or not sections):
        raise IncompleteSittingError(f"Missing or inconsistent sitting data for {date}")
    if data.get("writtenAnswersVOList") or data.get("writtenAnsNAVOList"):
        raise IncompleteSittingError(f"Separate written-answer list needs review for {date}")
    for i, section in enumerate(sections, 1):
        content = section.get("content") if isinstance(section, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise IncompleteSittingError(f"Missing body for {date}, section {i}")
        _validate_identity(section, date)
    return data


def fetch_full_report(date):
    """Fetch a Version 2 sitting in source order with attendance and start time."""
    return validate_full_report(date, _post("getHansardReport/", {"sittingDate": _to_ddmmyyyy(date)}))


def fetch(date):
    """Fetch a sitting (YYYY-MM-DD) and return old-shape data for parse.py.

    Returns {"metadata": ..., "attendanceList": [...], "takesSectionVOList": [...]}.
    Raises NoSittingError if the date has no reports. IncompleteSittingError
    keeps an uncertain or partial date out of the CLI's completed-date list.
    """
    print(f"Enumerating reports: {date}")
    reports, max_result = _search_reports(date)
    if len(reports) < max_result:
        raise IncompleteSittingError(
            f"Collected {len(reports)} of {max_result} reports for {date}"
        )
    if not reports:
        raise NoSittingError(f"No sitting found for {date}")

    report_ids = sorted(reports, key=_report_sort_key)
    print(f"  {len(report_ids)} report(s) found"
          + (f" (maxResult={max_result})" if max_result else ""))

    # Download each report's content. This is the bulk of the work, so it can be
    # parallelised (WORKERS, set via the CLI). Results are re-ordered to match
    # report_ids so output stays deterministic regardless of completion order.
    if WORKERS > 1:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            topic_metas = list(pool.map(_fetch_topic, report_ids))
    else:
        topic_metas = []
        for report_id in report_ids:
            topic_metas.append(_fetch_topic(report_id))
            time.sleep(REQUEST_PAUSE)

    takes = []
    assents = []
    metadata = None
    failures = []
    for report_id, topic_meta in zip(report_ids, topic_metas):
        if report_id == "atbp-" + _to_ddmmyyyy(date).replace("-", "") and topic_meta:
            bills = topic_meta.get("atbpList")
            if (isinstance(bills, list) and bills
                    and all(isinstance(row, dict) and isinstance(row.get("bill"), str)
                            and row["bill"].strip() for row in bills)):
                assents.extend(bills)
                continue
        # Search snippets are never substitutes for debate HTML.
        content = topic_meta.get("content") if topic_meta else None
        if (not isinstance(content, str) or not content.strip()
                or not BeautifulSoup(content, "html.parser").get_text(strip=True)):
            failures.append(report_id)
            continue
        _validate_identity(topic_meta, date, report_id)
        takes.append({
            "reportId": report_id,
            "title": (topic_meta.get("title")
                      or reports[report_id].get("title") or "").strip(),
            "sectionType": _section_type(report_id),
            "content": content,
        })
        if metadata is None and topic_meta.get("parlNo"):
            metadata = _build_metadata(topic_meta, date)

    if failures:
        raise IncompleteSittingError(
            f"Missing or empty full report content for {date}: {', '.join(failures)}"
        )

    if metadata is None:
        # No report yielded usable metadata; fall back to the date alone.
        metadata = _build_metadata({}, date)

    result = {
        "metadata": metadata,
        "attendanceList": [],  # unavailable on the search-and-topic route
        "takesSectionVOList": takes,
    }
    if assents:
        result["a2bList"] = assents
    return result
