"""Checks for the optional v3 evidence layer. No archived reports required."""
import pytest

from sgparl import filings


def sample():
    paper = dict(entry_id="2025-U-o.1", notice_id="2025-U-o", letter="o",
                 head="U", year="2025", person_id="test", page="2",
                 roll_name="Member", name_as_extracted="Mr Member", url="url")
    row = dict(paper, name="Member", name_on_paper="Mr Member", paper_url="url",
               filing_title="Subject", speech_ids="", candidate_speech_ids="a | b",
               link_status="ambiguous")
    return row, paper


def test_ambiguous_remains_ambiguous_when_ids_shift():
    row, paper = sample()
    filings.remap(row, {"a": "b", "b": "c"})
    assert row["candidate_speech_ids"] == "b | c" and row["speech_ids"] == ""
    filings.check_link(row, paper)
    with pytest.raises(ValueError, match="lost ambiguity"):
        filings.check_link(dict(row, speech_ids="b"), paper)


@pytest.mark.parametrize("field", ["head", "notice_id", "letter", "page", "person_id", "paper_url"])
def test_paper_reassignment_rejected(field):
    row, paper = sample()
    row[field] = "different"
    with pytest.raises(ValueError, match="paper"):
        filings.check_link(row, paper)


def test_joint_and_unmatched_links_are_distinct():
    row, paper = sample()
    row.update(link_status="matched", speech_ids="a | b", candidate_speech_ids="")
    filings.check_link(row, paper)
    with pytest.raises(ValueError, match="unmatched"):
        filings.check_link(dict(row, link_status="unmatched"), paper)


def test_floor_observations_never_increase_printed_entries():
    rows = [dict(year="2023", notice_id=f"n{i % 592}") for i in range(604)]
    annual = [dict(year="2023", reported="661", entries_seen="604", cut_speakers="68")]
    floor = [dict(speech_ids="x")] * 56 + [dict(speech_ids="")]
    check, = filings.annual_checks(annual, rows, floor)
    assert check["paper_name_entries"] == 604
    assert check["paper_notices"] == 592
    assert check["extra_names_on_shared_notices"] == 12
    assert check["announced_minus_paper"] == 57
    assert check["opening_headings_without_original"] == 56
    assert check["opening_calls_without_speech"] == 1
    with pytest.raises(ValueError, match="paper count"):
        filings.annual_checks(annual, rows + [rows[0]], floor)
