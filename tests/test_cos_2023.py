"""Regression cases for original Supplement 17, including a reversed sequence."""
from collections import Counter

import pytest

from sgparl.cos_2023 import PAPER, opening, original_paper
from sgparl.cos_history import SEEDS, rows
from sgparl.cos_tables import annual_exceptions


def records():
    return list(rows(SEEDS / "opening_2023.csv"))


def test_original_versus_hansard_order():
    paper = records()
    assert Counter(r["head"] for r in paper) == {"U": 34, "M": 9, "J": 14}
    by_notice = {(r["head"], r["letter"]): r for r in paper}
    assert len(by_notice) == len({r["evidence_id"] for r in paper}) == 57
    assert len({r["person_id"] for r in paper}) == 37
    assert [by_notice["U", k]["evidence_id"].split("-")[-1] for k in "lmnop"] == [
        "123", "117", "110", "105", "99"]
    assert by_notice["J", "n"]["page"] == "5"


def test_call_without_speech_and_two_headings_for_one_speech():
    selected = [r for r in records() if (r["head"], r["letter"]) in
                {("U", "j"), ("J", "j"), ("J", "k")}]
    obs = [dict(head=r["head"], observation_id=r["evidence_id"], person_id=r["person_id"],
                name="Hany Soh" if i == 0 else "Alex Yam", floor_evidence="test",
                speech_ids="" if i == 0 else "shared", hansard_title="" if i == 0 else r["title"],
                topic_id="2023-02-24-T-014", event=str(70 + i)) for i, r in enumerate(selected)]
    call, first, second = opening(selected, reversed(obs))
    assert call["filing_title"] == "SG Made for Families" and call["paper_url"] == PAPER + "#page=1"
    assert call["chair_event"].endswith("#85") and not call["speech_ids"] and not call["heading_events"]
    assert first["entry_id"] != second["entry_id"] and first["speech_ids"] == second["speech_ids"]
    with pytest.raises(ValueError, match="original Supplement"):
        original_paper([call, first, second], [])
    with pytest.raises(ValueError, match="Chair call"):
        opening(selected, [dict(obs[0], speech_ids="invented"), *obs[1:]])
    with pytest.raises(ValueError, match="reused"):
        opening([selected[0], *selected], obs)
    with pytest.raises(ValueError, match="title"):
        opening(selected, [obs[0], dict(obs[1], hansard_title=obs[2]["hansard_title"]), obs[2]])


def test_exception_is_annual_even_if_one_head_lacks_a_turn(tmp_path):
    (tmp_path / "member_head_year.csv").write_text("year,head,person_id\n", encoding="utf-8")
    item = dict(year="2008", head="T", person_id="id", name="Member", portfolio="MND",
                paper_entries_seen=1, letters="a", passages=0, status="no cut located",
                notes="unresolved", filing_pages="source")
    assert annual_exceptions([dict(item, passages=1)], [item], [item], tmp_path) == []
    assert annual_exceptions([item], [item], [item], tmp_path)[0]["notes"] == "unresolved"
