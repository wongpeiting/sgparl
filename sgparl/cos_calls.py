"""Review two COS paper shortfalls against the pinned v3 annual transcript.

Preserve printed name entries separately from speeches. The Chair may skip
a person without naming them and call several filings together. Both checks
are evidence about existing entries, never authority to invent another one.
"""
from collections import Counter, defaultdict
import re

from sgparl.cos_history import index, require, rows, write

# Anchor the independent OpenHansard locators to actual events. Paragraph
# numbers and local event numbers have different units. T(w) has no call.
NO_CALL = "2020-03-04-T-008#159"
REFERENCES = {
    NO_CALL: "1323",
    "2025-02-28-T-014#117": "2577#s112",
    "2025-03-03-T-012#157": "2583#s153",
    "2025-03-03-T-013#151": "2584#s143",
    "2025-03-03-T-013#372": "2584#s358",
    "2025-03-03-T-014#49": "2585#s47",
    "2025-03-03-T-014#69": "2585#s66",
    "2025-03-04-T-009#61": "2593#s59",
    "2025-03-04-T-009#70": "2593#s68",
    "2025-03-05-T-009#173": "2605#s168",
    "2025-03-05-T-009#200": "2605#s195",
    "2025-03-06-T-014#150": "2614#s145",
    "2025-03-07-T-007#132": "2620#s128",
    "2025-03-07-T-007#147": "2620#s143",
    "2025-03-10-T-007#95": "2639#s92",
    "2025-03-10-T-007#108": "2639#s105",
    "2025-03-10-T-007#364": "2639#s350",
    "2025-03-10-T-007#541": "2639#s522",
}
SKIP = re.compile(r"\bnot (?:present|here)\b", re.I)
COUNTS = {"both": 2, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
          "seven": 7, "eight": 8, "nine": 9}
NUMBERED = re.compile(
    r"\b(" + "|".join(COUNTS) + r")\b(?: your| of your| your remaining| remaining|"
    r" of the| the| of these| their| of his)? cuts?\b", re.I)


def _ref(event):
    return event["topic_id"] + "#" + event["event_order"]


def _between(paper, before, after):
    """Bound the gap in print order by the nearest known cut turns."""
    left = [i for i, f in enumerate(paper) if before in f["speech_ids"].split(" | ")]
    right = ([i for i, f in enumerate(paper) if after in f["speech_ids"].split(" | ")]
             if after else [len(paper)])
    require(left and right, f"Lost boundary at {before} or {after}")
    start, stop = max(left), min(right)
    gap = paper[start + 1:stop]
    require(len({f["person_id"] for f in gap}) == 1 and
            all(f["link_status"] == "unmatched" for f in gap),
            f"Ambiguous skipped group after {before}")
    return paper[start]["entry_id"], gap, paper[stop]["entry_id"] if after else ""


def _skipped(events, i, paper, presenters, roll, reissue):
    event = events[i]
    ref = _ref(event)
    require(ref in REFERENCES, f"Unreviewed missed call {ref}")
    silent = ref == NO_CALL
    before = next((e for e in reversed(events[:i]) if e["roster_phase"] == "cut"), None)
    after = next((e for e in events[i + 1:] if e["roster_phase"] == "cut"), None)
    require(before, f"Missing preceding cut at {ref}")
    left, group, right = _between(paper, before["speech_id"], after["speech_id"] if after else "")
    note = "One name between the matching printed entries. The Chair does not name the skipped member."
    if silent:
        require(event["kind"] == "heading" and before == events[i - 1] and after == events[i + 1]
                and group[0]["entry_id"] == "2020-T-w.1", "Check MND T(w) gap")
        note = ("No intervening call. Cheryl Chan ends at 158, the next heading begins at 159. "
                "The reason is unknown.")
    if not after:
        require(group[-1]["entry_id"] == "2025-X-bd.1" and i + 1 < len(events)
                and events[i + 1]["roster_phase"] == "reply", "Check end of MCCY cuts")
        note = ("Last entry of the head. Only one name after X(bc) before the ministerial reply. "
                "The Chair does not name the skipped member.")
    for f in group:
        y, h, eid = f["year"], f["head"], f["entry_id"]
        require(f["name"] not in event["text"], f"Review explicit name at {ref}")
        require(y == "2020" or h == "M" or eid in reissue, f"Missing 2025 reissue entry {eid}")
        detail = note
        if h == "Q":
            detail += (" At #273 the minister says Derrick Goh and Christopher de Souza sent "
                       "the gist of their cuts separately.")
        if eid == "2025-V-ab.2":
            detail += " Desmond Choo is the first named co-filer on the same printed notice."
        yield dict(
            year=y, head=h, entry_id=eid, name=f["name"], person_id=f["person_id"],
            printed_title=f["filing_title"], printed_page=f["page"],
            reissue_page=reissue.get(eid, "").partition("#page=")[2],
            before_entry=left, before_last_event=_ref(before), chair_event="" if silent else ref,
            chair_text="" if silent else event["text"], after_entry=right,
            after_first_event=_ref(after or events[i + 1]), after_role="cut" if after else "reply",
            group_size=len(group), finding="no call located" if silent else "unnamed call, inferred by sequence",
            annual_presenter="yes" if (y, f["person_id"]) in presenters else "no",
            on_sitting_roll=roll[event["date"], f["name"]], review=detail,
            event_source_sha256=event["source_sha256"],
            openhansard_url="https://openhansard.sg/reports/budget-" + REFERENCES[ref])


def _numbered(events, i, paper):
    """Compare a numerical call with the first speaker's uninterrupted run."""
    chair = events[i]
    matches = NUMBERED.findall(chair["text"])
    if not matches:
        return None
    # The Chair corrects himself at 2020-03-03-T-005#141.
    count = COUNTS[matches[-1].lower()]
    speaker, run = "", set()
    for event in events[i + 1:]:
        if event["kind"] == "chair":
            break
        if event["roster_phase"] == "cut":
            if run and speaker != event["person_id"]:
                break
            speaker = event["person_id"]
            run.add(event["speech_id"])
    if not run:
        return None  # Retrospective comment during clarifications.
    # The 2025 U(o)/U(p) assignments are individually ambiguous, so count
    # each only if all its candidate speeches are within the same run.
    linked = []
    for f in paper:
        if f["person_id"] != speaker:
            continue
        confirmed = set(f["speech_ids"].split(" | "))
        candidates = set(f["candidate_speech_ids"].split(" | "))
        if confirmed & run or (f["candidate_speech_ids"] and candidates <= run):
            linked.append(f)
    require(len(linked) == count, f"Check Chair count at {_ref(chair)}")
    return dict(year=linked[0]["year"], head=linked[0]["head"], chair_event=_ref(chair),
                speaker=linked[0]["name"], count_called=count, count_linked=len(linked),
                entry_ids=" | ".join(f["entry_id"] for f in linked), source_sha256=chair["source_sha256"])


def review_calls(register, raw, out):
    """Write separate review tables, without altering filing or presenter counts."""
    paper = defaultdict(list)
    for f in rows(register / "filing_links.csv"):
        if f["year"] in {"2020", "2025"}:
            paper[f["year"], f["head"]].append(f)
    sections = {s["topic_id"]: (s["year"], s["head"]) for s in rows(register / "sections.csv")}
    transcripts = defaultdict(list)
    for e in rows(register / "annual_transcript.csv"):
        key = sections[e["topic_id"]]
        if key in paper:
            transcripts[key].append(e)
    presenters = {(p["year"], p["person_id"]) for p in rows(register / "passage_index.csv")}
    roll = {(r["date"], r["member_name"]): r["is_present"] for r in rows(raw / "modern" / "attendance.csv")}
    reissue = {r["entry_id"]: r["reissued_url"] for r in rows(register / "reissue_2025.csv")}
    gaps, numbers = [], []
    for key in sorted(paper):
        events = transcripts[key]
        for i, e in enumerate(events):
            chair = e["kind"] == "chair"
            if _ref(e) == NO_CALL or (chair and SKIP.search(e["text"])):
                gaps.extend(_skipped(events, i, paper[key], presenters, roll, reissue))
            if chair:
                call = _numbered(events, i, paper[key])
                if call:
                    numbers.append(call)
    unresolved = [f["entry_id"] for group in paper.values() for f in group if f["link_status"] == "unmatched"]
    by_id = index(gaps, "entry_id")
    require(len(unresolved) == 28 and set(unresolved) == by_id.keys()
            and {r["chair_event"] or NO_CALL for r in gaps} == REFERENCES.keys(),
            "Check skipped groups against the printed entries")
    ids = [eid for r in numbers for eid in r["entry_ids"].split(" | ")]
    require(Counter(r["year"] for r in numbers) == {"2020": 61, "2025": 82}
            and len(set(ids)) == len(ids) == 336, "Check numerical Chair calls")
    write(out / "modern_gap_review.csv", [by_id[eid] for eid in unresolved])
    write(out / "numerical_calls.csv", numbers)
