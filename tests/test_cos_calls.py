"""Small offline fixtures for the two annual COS filing shortfalls."""
import pytest

from sgparl.cos_calls import NO_CALL, REFERENCES, _between, _numbered, _skipped


def entry(eid, speaker, sid="", candidates=""):
    y, h, suffix = eid.split("-")
    return dict(year=y, head=h, entry_id=eid, name=speaker, person_id=speaker,
                letter=suffix.split(".")[0], filing_title="Topic", page="1", speech_ids=sid,
                candidate_speech_ids=candidates,
                link_status="matched" if sid else "ambiguous" if candidates else "unmatched")


def event(topic, n, kind, text="", speaker="", sid="", phase=""):
    return dict(topic_id=topic, date=topic[:10], event_order=str(n), kind=kind, text=text,
                person_id=speaker, speech_id=sid, roster_phase=phase, source_sha256="source")


def test_mnd_no_call_is_not_an_absence():
    t = "2020-03-04-T-008"
    events = [event(t, 158, "speech", "", "A", "a", "cut"),
              event(t, 159, "heading", "New topic"),
              event(t, 160, "speech", "", "C", "c", "cut")]
    paper = [entry("2020-T-v.1", "A", "a"), entry("2020-T-w.1", "B"), entry("2020-T-x.1", "C", "c")]
    row, = _skipped(events, 1, paper, {("2020", "B")}, {(t[:10], "B"): "True"}, {})
    assert row["chair_event"] == row["chair_text"] == ""
    assert row["finding"] == "no call located" and row["annual_presenter"] == "yes"
    assert row["openhansard_url"].endswith("budget-1323")


def test_cofiler_of_shared_notice_has_a_separate_entry():
    t = "2025-03-05-T-009"
    events = [event(t, 172, "speech", "", "Desmond Choo", "a", "cut"),
              event(t, 173, "chair", "Next Member is not here. Mr Keith Chua."),
              event(t, 174, "heading"), event(t, 175, "speech", "", "Keith Chua", "c", "cut")]
    paper = [entry("2025-V-ab.1", "Desmond Choo", "a"), entry("2025-V-ab.2", "Mariam Jaafar"),
             entry("2025-V-ac.1", "Keith Chua", "c")]
    row, = _skipped(events, 1, paper, set(), {(t[:10], "Mariam Jaafar"): "True"},
                    {"2025-V-ab.2": "url#page=21"})
    assert row["before_entry"] == "2025-V-ab.1" and row["entry_id"] == "2025-V-ab.2"
    assert row["name"] == "Mariam Jaafar" and row["reissue_page"] == "21"
    assert row["finding"] == "unnamed call, inferred by sequence"
    assert row["on_sitting_roll"] == "True" and row["openhansard_url"].endswith("2605#s168")


def test_group_boundaries_and_missing_or_multiple_people():
    paper = [entry("2025-P-f.2", "A", "a"), entry("2025-P-g.1", "B"),
             entry("2025-P-h.1", "B"), entry("2025-P-i.1", "B"), entry("2025-P-j.1", "C", "c")]
    left, missed, right = _between(paper, "a", "c")
    assert (left, len(missed), right) == ("2025-P-f.2", 3, "2025-P-j.1")
    with pytest.raises(ValueError, match="Lost boundary"):
        _between(paper, "missing", "c")
    paper[2]["person_id"] = "D"
    with pytest.raises(ValueError, match="Ambiguous"):
        _between(paper, "a", "c")


def test_chair_correction_and_ambiguous_pair():
    t = "2025-02-28-T-013"
    events = [event(t, 5, "chair", "Both cuts. Three cuts, actually."),
              event(t, 6, "speech", "", "A", "s1", "cut"),
              event(t, 7, "speech", "", "A", "s2", "cut"),
              event(t, 8, "speech", "", "A", "s3", "cut"),
              event(t, 9, "speech", "", "B", "s4", "cut")]
    paper = [entry("2025-U-n.1", "A", "s1"), entry("2025-U-o.1", "A", candidates="s2 | s3"),
             entry("2025-U-p.1", "A", candidates="s2 | s3"), entry("2025-U-q.1", "B", "s4")]
    row = _numbered(events, 0, paper)
    assert row["count_called"] == row["count_linked"] == 3
    assert row["entry_ids"] == "2025-U-n.1 | 2025-U-o.1 | 2025-U-p.1"
    with pytest.raises(ValueError, match="Chair count"):
        _numbered(events[:3], 0, paper)
    assert _numbered(events[:1], 0, paper) is None


def test_openhansard_anchors():
    assert len(REFERENCES) == len(set(REFERENCES.values())) == 18
    assert all("#s" in url for key, url in REFERENCES.items() if key != NO_CALL)
    assert REFERENCES["2025-03-10-T-007#541"] == "2639#s522"
