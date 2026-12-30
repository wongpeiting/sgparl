"""Reconstruct transcript observations without turning any of them into filings.

The history build checks the original snapshots and section digests first.
The review adds interpretations and independent OpenHansard paragraph links.
Local event numbers, paragraph numbers and printed notice letters are distinct.
"""
from collections import Counter

from sgparl.cos_history import index, member_id, require, rows, write

ROOT = "https://openhansard.sg/reports/"
SEP = " | "


def references(events, refs, kinds):
    for ref in refs.split(SEP) if refs else []:
        topic, number = ref.split("#")
        e = events[topic][int(number)]
        require(e["kind"] in kinds, f"Check {ref} as {kinds}")
        yield e["text"]


def subject(events, r):
    basis = r["subject_basis"]
    if basis == "reviewed description":
        require(r["description"].strip() and not r["heading_events"], "Check inferred subject")
        return r["description"]
    require(basis in {"Hansard heading", "inline label"} and not r["description"],
            "Check subject basis")
    kind = "heading" if basis == "Hansard heading" else "speech"
    titles = set(references(events, r["heading_events"], {kind}))
    require(len(titles) == 1, f"Check heading(s) at {r['heading_events']}")
    return titles.pop()


def subjects_2007(events, passages, decisions, continuations):
    used, result = Counter(), []
    for r in decisions:
        ids = r["passage_ids"].split(SEP)
        p = passages[ids[0]]
        group = [passages[key] for key in ids]
        require(all(t["name"] == r["name"] and t["topic_id"] == p["topic_id"]
                    and ((t["topic_id"], str(t["start_event"])) in continuations) == (i > 0)
                    for i, t in enumerate(group)), f"Changed speaker or continuation at {ids}")
        used.update(ids)
        list(references(events, r["motion_events"], {"motion", "speech"}))
        list(references(events, r["additional_evidence"], {"chair", "speech", "heading"}))
        spans = SEP.join(f"{t['topic_id']}#{t['start_event']}-{t['end_event']}" for t in group)
        fields = ("year", "head", "portfolio", "person_id", "name", "date", "topic_id",
                  "start_event", "end_event", "source_sha256")
        result.append(dict(observation_id=f"{ids[0]}.{used[ids[0]]}",
                           **{key: p[key] for key in fields},
                           subject=subject(events, r), subject_basis=r["subject_basis"],
                           heading_events=r["heading_events"], turn_status=r["turn_status"],
                           motion_events=r["motion_events"], additional_evidence=r["additional_evidence"],
                           event_spans=spans, passage_ids=r["passage_ids"], review_note=r["review_note"],
                           paper_status="unverified", openhansard_url=ROOT + r["locator"]))
    require(len(result) == 359 and used.keys() == passages.keys()
            and Counter(used.values()) == {1: 355, 2: 3}
            and Counter(t["subject_basis"] for t in result) == {
                "Hansard heading": 264, "inline label": 1, "reviewed description": 94},
            "Recheck the 2007 subject inventory")
    for r in result:
        r["shared_passage"] = "yes" if any(used[k] > 1 for k in r["passage_ids"].split(SEP)) else "no"
    return result


def gap_2010(events, observed, decision, passages):
    """Never borrow a neighbour's title or letter for a missed call."""
    ref = observed["reference"]
    topic, n = ref.split("#")
    p = passages.get(observed["passage_id"])
    own, nearby = decision["heading"], decision["nearby_heading"]
    require(not (own and nearby), f"Contradictory headings at {ref}")
    if observed["kind"] == "chair":
        require(p is None and not any((own, nearby, decision["subject_summary"],
                                       decision["unverified_sequence_hypothesis"],
                                       decision["reply_events"])), f"Unsupported assignment at {ref}")
        evidence = "chair call only"
    else:
        require(p and p["name"] == observed["name"] and decision["subject_summary"]
                and (own or nearby) and int(own or nearby) < int(n), f"Check speech at {ref}")
        evidence = "own heading" if own else "no new heading"
    heading_ref = topic + "#" + (own or nearby) if own or nearby else ""
    title = next(references(events, heading_ref, {"heading"}), "")
    list(references(events, decision["chair_events"], {"chair"}))
    list(references(events, decision["reply_events"], {"speech"}))
    column = next(events[topic][i]["text"].removeprefix("Column: ")
                  for i in range(int(n), 0, -1) if events[topic][i]["kind"] == "page")
    require(column.isdigit(), f"Check column at {ref}")
    return dict(**observed, person_id=member_id(observed["name"]), evidence_type=evidence,
                last_event=p["end_event"] if p else "", hansard_volume="86", start_column=column,
                heading_event=heading_ref, hansard_heading=title if own else "",
                preceding_heading_if_shared=title if nearby else "",
                subject_summary=decision["subject_summary"], chair_events=decision["chair_events"],
                reply_events=decision["reply_events"], printed_filing_verified="no",
                unverified_sequence_hypothesis=decision["unverified_sequence_hypothesis"],
                review_note=decision["review_note"], openhansard_url=ROOT + decision["locator"])


def review_gaps(events, early, out, seeds):
    passages = index(early, "passage_id")
    first = {k: p for k, p in passages.items() if p["year"] == "2007"}
    resumed = {(r["topic"], r["start"]) for r in rows(seeds / "early_turns.csv")
               if r["kind"] == "continuation"}
    subjects = subjects_2007(events, first, rows(seeds / "subjects_2007.csv"), resumed)
    write(out / "subjects_2007.csv", subjects)
    decisions = index(rows(seeds / "gap_2010.csv"), "reference")
    pages = [gap_2010(events, o, decisions[o["reference"]], passages)
             for o in rows(out / "missing_pages_2010.csv")]
    require(Counter(p["evidence_type"] for p in pages) == {
        "own heading": 25, "no new heading": 3, "chair call only": 1}, "Changed 2010 evidence")
    write(out / "COS_2010_gap_review.csv", pages)
