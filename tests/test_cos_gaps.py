"""Preserve the difference between what was spoken, called and printed."""
from collections import Counter
import re

import pytest

from sgparl.cos_gaps import gap_2010, subject
from sgparl.cos_history import SEEDS, index, rows


def records(name):
    return list(rows(SEEDS / (name + ".csv")))


def test_all_2007_passages_and_only_three_double_subjects():
    observations = records("subjects_2007")
    turns = {f"{r['topic']}-E-{int(r['start']):05d}": r for r in records("early_turns")
             if r["topic"].startswith("2007-")}
    used = Counter()
    for row in observations:
        for i, pid in enumerate(row["passage_ids"].split(" | ")):
            assert (turns[pid]["kind"] == "continuation") == (i > 0)
            assert not turns[pid]["entries"]
            used[pid] += 1
    assert len(observations) == 359 and len(turns) == 358 and used.keys() == turns.keys()
    assert {r["name"] for r in observations if used[r["passage_ids"]] > 1} == {
        "Siew Kum Hong", "Arthur Fong", "Indranee Rajah"}
    assert Counter(r["turn_status"] for r in observations) == {
        "recorded turn": 354, "no further point": 4, "issue already addressed": 1}


def test_reviewers_description_is_never_a_transcription():
    items = records("subjects_2007")
    descriptions = [r for r in items if r["description"]]
    assert len(descriptions) == 94
    for r in descriptions:
        assert r["subject_basis"] == "reviewed description" and not r["heading_events"]
        assert subject({}, r) == r["description"]
    with pytest.raises(ValueError):
        subject({}, dict(descriptions[0], subject_basis="Hansard heading"))
    inline, = [r for r in items if r["subject_basis"] == "inline label"]
    assert inline["name"] == "Indranee Rajah"
    e = {"2007-03-05-T-006": {14: dict(kind="speech", text="ASEAN")}}
    assert subject(e, inline) == "ASEAN"


def test_duplicate_heading_collapses_only_on_agreement():
    r, = [r for r in records("subjects_2007") if " | " in r["heading_events"]]
    t = "2007-03-07-T-008"
    events = {t: {n: dict(kind="heading", text="Student Leadership Training") for n in [136, 146]}}
    assert subject(events, r) == "Student Leadership Training"
    events[t][136]["text"] = "Another subject"
    with pytest.raises(ValueError, match="heading"):
        subject(events, r)


def test_missing_chiam_call_never_allocates_a_subject_or_letter():
    t = "2010-03-04-T-017"
    r = index(records("gap_2010"), "reference")[t + "#43"]
    o = dict(reference=r["reference"], name="Chiam See Tong", kind="chair", passage_id="")
    events = {t: {42: dict(kind="page", text="Column: 2986"),
                  36: dict(kind="chair", text="Waiting"), 43: dict(kind="chair", text="Call")}}
    out = gap_2010(events, o, r, {})
    assert out["evidence_type"] == "chair call only"
    assert out["printed_filing_verified"] == "no" and not out["subject_summary"]
    assert not out["unverified_sequence_hypothesis"] and not out["hansard_heading"]
    assert out["openhansard_url"].endswith("#s26")
    for key in ("subject_summary", "nearby_heading", "unverified_sequence_hypothesis"):
        with pytest.raises(ValueError, match="Unsupported assignment"):
            gap_2010(events, o, dict(r, **{key: "guess"}), {})


def test_uncertain_call_and_report_locators():
    calls = records("calls_2007")
    assert Counter(r["outcome"] for r in calls) == {
        "no_recorded_cut_under_head": 7, "presented_later": 3, "uncertain_separate_item": 1}
    seng = index(calls, "chair_event")["2007-03-07-T-009#80"]
    assert seng["name"] == "Seng Han Thong" and not seng["presentation"]
    assert seng["reason"] == "not_moving" and seng["locator"].endswith("#s64")
    for r in calls + records("subjects_2007") + records("gap_2010"):
        assert re.fullmatch(r"[\dA-Z._-]+#s\d+", r["locator"])
