"""Regression cases from the 11th Parliament's annual estimates."""
from collections import Counter

import pytest

from sgparl.cos_eleventh import (
    EXPECTED, INCREASES, MASAGOS, WEE, _credited_speech, identity, printed_page, turn_events,
)
from sgparl.cos_history import SEEDS, index, rows
from sgparl.cos_tables import _annual, presenter_index


def records(name):
    return list(rows(SEEDS / (name + ".csv")))


def test_early_source_coverage():
    people = index(records("early_members"), "id")
    papers = index(records("early_papers"), "entry_id")
    turns = records("early_turns")
    assert len(papers) == 1149
    assert len(people) == 236
    assert Counter(f["disposition"] for f in papers.values()) == {
        "linked": 1103, "unresolved": 3, "withdrawn": 2, "declined": 2,
        "grouped_call": 2, "call_without_delivery": 37,
    }
    linked = set()
    for t in turns:
        y, h = t["topic"][:4], t["head"]
        assert y == people[t["member"]]["year"] and h != "Z"
        for eid in t["entries"].split():
            assert eid.startswith(f"{y}-{h}-") and papers[eid]["member"] == t["member"]
            linked.add(eid)
    assert linked == {k for k, v in papers.items() if v["disposition"] == "linked"}
    for y, expected in EXPECTED.items():
        g = [p for p in turns if p["topic"][:4] == y]
        assert (len({p["member"] for p in g}), len({(p["member"], p["head"]) for p in g}),
                sum(k[:4] == y for k in papers), sum(k[:4] == y for k in linked)) == expected


def test_missing_scan_pages_stay_missing():
    assert [printed_page("2010", p) for p in (1, 2, 27)] == [4, 7, 32]
    with pytest.raises(ValueError):
        printed_page("2010", 28)
    gap = records("gap_2010")
    assert Counter(r["kind"] for r in gap) == {"speech": 28, "chair": 1}
    assert sum(bool(r["heading"]) for r in gap) == 25
    assert {r["reference"] for r in gap if r["kind"] == "chair"} == {"2010-03-04-T-017#43"}
    assert not any(r["entry_id"].startswith("2007") for r in records("early_papers"))


def test_annual_reductions_exclude_head_z():
    for year, n, announced in [("2008", 400, 401), ("2009", 373, 374), ("2010", 376, 405)]:
        control = dict(year=year, announced=announced, topic_id="topic", event_order=1)
        person = dict(named_entries_seen=n, passages=0, heads_with_cut=0, name="Member")
        filings = [dict(notice_id=str(i)) for i in range(n)]
        r = _annual(control, [], [], [person], filings, {})
        assert r["paper_entries_seen"] == n
        assert r["paper_amendments_seen"] == n + int(year in INCREASES)
        assert r["announced_minus_seen"] == (29 if year == "2010" else 0)
        with pytest.raises(ValueError):
            _annual(control, [], [], [person], filings[:-1], {})
    r = _annual(dict(year="2007", announced=372, topic_id="t", event_order=1), [], [], [], [], {})
    assert r["announced_minus_seen"] == r["paper_entries_seen"] == ""


def test_filing_without_delivery_is_not_a_presenter():
    person = dict(year="2008", person_id="a", status="no cut located")
    assert presenter_index([person], []) == []
    with pytest.raises(ValueError):
        presenter_index([dict(person, status="recorded cut")], [])


def test_repeated_or_foreign_head_passage_fails():
    row = dict(topic="t", head="H", start=1, end=1)
    events = {"t": {1: dict(kind="speech", speech_id="one", event_order="1")}}
    used = set()
    assert turn_events(row, {("t", 1): "H"}, events, used)
    with pytest.raises(ValueError):
        turn_events(row, {("t", 1): "H"}, events, used)
    with pytest.raises(ValueError):
        turn_events(row, {("t", 1): "X"}, events, set())


def test_wee_correction_requires_paper_and_reply():
    events = {WEE[0]: {207: dict(text="fish"), 264: dict(text="Laurence Wee, fish")}}
    source = dict(member_name="Christopher de Souza")
    assert _credited_speech(WEE, source, "Laurence Wee Yoke Thong", events, ["2010-I-u.1"])
    with pytest.raises(ValueError):
        _credited_speech(WEE, source, "Laurence Wee Yoke Thong", events, ["2010-I-t.1"])
    events[WEE[0]][264]["text"] = "fish"
    with pytest.raises(ValueError):
        _credited_speech(WEE, source, "Laurence Wee Yoke Thong", events, ["2010-I-u.1"])


def test_split_label_and_alias():
    name = "Masagos Zulkifli B M M"
    events = {MASAGOS[0]: {104: dict(text=name)}}
    assert _credited_speech(MASAGOS, dict(member_name=""), name, events, ["2009-T-f.1"])
    with pytest.raises(ValueError):
        _credited_speech(MASAGOS, dict(member_name="Other"), name, events, [])
    short = dict(roll_name="Hri Kumar", seat_or_status="Bishan-Toa Payoh",
                 year="2007", office_holder="0")
    assert identity(short) == identity(dict(short, year="2008", roll_name="Hri Kumar Nair"))


def test_recalled_members_and_shared_notice():
    calls = records("calls_2007")
    assert {r["name"] for r in calls if r["presentation"]} == {
        "Siew Kum Hong", "Josephine Teo", "Michael Palmer"}
    printed = index(records("early_papers"), "entry_id")
    people = index(records("early_members"), "id")
    cham = printed["2008-S-p.3"]
    assert people[cham["member"]]["roll_name"] == "Cham Hui Fong"
    assert any(t["topic"] == "2008-03-04-T-004" and t["start"] == "116"
               and "2008-S-p.3" in t["entries"] for t in records("early_turns"))
    assert printed["2010-T-d.2"]["disposition"] == "declined"
    assert printed["2010-P-p.1"]["disposition"] == "linked"
    assert printed["2009-K-w.1"]["disposition"] == "withdrawn"
