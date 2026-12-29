"""Small offline guards for both sides of the historical COS extension."""
from collections import Counter
import sys
from pathlib import Path

import pytest

from sgparl import cos_history as history
from sgparl import cos_phases
from sgparl.cos_openings import first_member
from sgparl.corrections import _rules
from sgparl.parse import parse_debate

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_cos_history import regenerate


def records(name):
    return list(history.rows(history.SEEDS / (name + ".csv")))


def test_review_inventory_and_unique_decisions():
    dates = history.index(records("dates"), "date")
    assert Counter(x["format"] for x in dates.values()) == {"legacy": 120, "modern": 97}
    controls = [int(r["announced"]) for r in dates.values() if r["announced"]]
    assert len(controls) == 30 and sum(controls) == 14899
    spans = records("sections")
    assert len(spans) == 728 and len({s["topic_id"] for s in spans}) == 720
    assert len({(s["topic_id"][:4], s["head"]) for s in spans}) == 506
    assert all(s["topic_id"][:10] in dates for s in spans)
    people = history.index(records("members"), "id")
    filings = history.index(records("filings"), "entry_id")
    assert len(people) == 322 and len(filings) == 2265
    assert Counter(k[:4] for k in filings) == {
        "2011": 411, "2012": 453, "2013": 483, "2014": 452, "2015": 466}
    assert len({p for f in filings.values() for p in f["passages"].split()}) == 2200
    decisions = history.index(records("unmatched"), "entry_id")
    assert decisions.keys() == {k for k, r in filings.items() if not r["passages"]}
    assert Counter(x["disposition"] for x in decisions.values()) == {
        "absence_at_call": 54, "grouped_call": 14, "absence_same_head": 7,
        "conflicting_reply": 3, "two_of_three": 1, "unresolved": 1}
    conflicts = {k for k, r in decisions.items() if r["disposition"] == "conflicting_reply"}
    assert conflicts == {"2012-P-m.3", "2013-V-z.1", "2014-P-s.2"}
    assert decisions["2014-X-y.1"]["chair_event"] == "2014-03-11-T-004#265"
    assert "2015-03-11-T-002#183" in decisions["2015-T-at.1"]["reference"]
    assert decisions["2014-O-ae.2"]["chair_event"] == ""
    assert len(records("shared_2008")) == 6


def test_legacy_embedded_sections_and_splits():
    spans = records("sections")

    def at(topic, n):
        return [s["head"] for s in spans if s["topic_id"] == topic
                and int(s["start"]) <= n <= int(s["end"])]

    assert at("1998-03-11-T-010", 137) == ["V"]
    assert at("1998-03-11-T-010", 138) == ["K"]
    assert at("2008-02-29-T-005", 291) == ["L"]
    assert at("2009-02-12-T-005", 385) == ["J"]
    assert at("2009-02-12-T-005", 386) == ["W"]
    assert at("2011-03-07-T-001", 11) == []
    assert at("2011-03-07-T-001", 12) == ["M"]
    assert at("2011-03-08-T-001", 19) == ["I"]


def test_mislabelling_and_continuations_are_separate_from_reply():
    _, credits = _rules()
    assert credits["trade-110304"] == "reply"
    assert all(credits["finance-130311-" + letter] == "cut" for letter in "abc")
    assert len(cos_phases.early_index()) == 69
    assert {v[1] for v in history.RECOVERED.values()} == {"Zaqy Mohamad", "Seng Han Thong"}
    assert len(history.RECOVERED) == 4


def test_direct_head_is_guarded_by_source_and_speech_signature(monkeypatch):
    day = "2015-03-05"
    topic = dict(title="Head N – Ministry of Foreign Affairs",
                 content="<p>Mr Tan: A question.</p><p>Ms Lee: A response.</p>")
    speeches, events = parse_debate(day, [topic])
    assert speeches.cos_phase.tolist() == ["unreviewed", "unreviewed"]
    sha, _ = cos_phases.signature(events.to_dict("records"))
    key = day, "N", events.source_sha256.iloc[0]
    row = dict(span_sha256=sha, cut="1", other="2")
    monkeypatch.setattr(cos_phases, "early_index", lambda: {key: row})
    speeches, events = parse_debate(day, [topic])
    assert speeches.cos_phase.tolist() == events.cos_phase.tolist() == ["cut", "other"]
    row["other"] = "1"
    with pytest.raises(ValueError, match="Duplicate COS decision"):
        parse_debate(day, [topic])


def test_first_speaker_does_not_imply_delivery_by_a_cofiler():
    label = dict(kind="heading", text="A shared issue", date="2008-02-28", event_order="5")
    turn = dict(label, kind="speech", text="Some sustained remarks " * 9, speech_id="s",
                event_order="6", attribution="printed")
    roll = {(turn["date"], "Member A"), (turn["date"], "Member B")}
    speakers = {"s": {"member_name": "Member A"}}
    assert first_member([label, turn], speakers, roll) == (turn, "Member A")
    assert first_member([label, turn], speakers, set()) is None
    assert first_member([dict(label, kind="chair"), turn], speakers, roll) is None
    assert first_member([label, dict(turn, text="Thank you.")], speakers, roll) is None


def test_revised_text_or_grouping_invalidates_section():
    block = dict.fromkeys(history.EVIDENCE, "")
    expected = dict(topic_id="2008-03-01-T-001", head="P", start="1", end="1",
                    events_sha256=history.span_digest([block]), omit="")
    for field in ("text", "speech_id", "member_name_original", "source_text"):
        altered = dict(block, **{field: "changed"})
        with pytest.raises(ValueError, match="Changed text"):
            history.check_sections({expected["topic_id"]: {1: altered}}, [expected], {})


def test_existing_output_survives_failed_regeneration(tmp_path):
    marker = tmp_path / "original"
    marker.write_text("unchanged")
    with pytest.raises(ValueError, match="new output path"):
        regenerate(tmp_path / "missing", tmp_path)
    assert marker.read_text() == "unchanged"
