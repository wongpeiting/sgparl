"""Synthetic full days complement the single-report regression fixtures."""
from unittest.mock import Mock
import json
import sys

import pandas as pd
import pytest
import requests

from sgparl import api, cli, pre2012
from sgparl.legacy import parse_topics_and_speeches
from sgparl.parse import parse_debate


def day(body):
    return ('<html><meta name="Sit_Date" content="201103-02"><body>'
            '<div align="center">PRESENT:</div>Mr Tan (East)<br>' + body + '</body></html>')


def legacy(body):
    return parse_topics_and_speeches(day(body), "2011-03-02", with_events=True)


@pytest.mark.parametrize("stamp", ["201103-02", "20110302", "2011-03-02"])
def test_compact_metadata_still_checks_visible_dates(stamp):
    html = day("Sitting Date: 02-03-2011").replace("201103-02", stamp)
    assert pre2012.parse_sitting_metadata(html)["date"] == "2011-03-02"
    with pytest.raises(ValueError, match="Conflicting"):
        pre2012.parse_sitting_metadata(html.replace("02-03-2011", "03-03-2011"))


def test_damaged_table_after_roll_and_two_early_development_heads():
    topics, speech, events = legacy(
        '<div align="center"><b>ANNUAL ESTIMATES OF EXPENDITURE</b></div>'
        '<table><tr><td>Cost table</td></tr><br>Head D 25-<br>'
        '<b>Mr Tan:</b> Roads.<br>Head NC (contd.) -<br>A gap.<br>'
        '<b>Mr Lim:</b> Schools.')
    assert [t["title"] for t in topics][-2:] == ["Head D 25-", "Head NC (contd.) -"]
    assert [s["text"] for s in speech] == ["Roads.", "Schools."]
    assert any(e["kind"] == "table" and "Cost table" in e["text"] for e in events)
    assert any(e["kind"] == "unattributed" and e["text"] == "A gap." for e in events)


def test_heading_in_annual_statement_does_not_end_the_speech():
    topics, speech, _ = legacy(
        '<div align="center"><b>ANNUAL BUDGET STATEMENT</b></div>'
        '<b>Mr Lim:</b> I move.<div align="center"><b>PART I</b></div>'
        'We will invest.<div align="center"><b>ADJOURNMENT</b></div>Closed.')
    assert [t["section_type"] for t in topics] == ["BU", "OS"]
    assert [s["text"] for s in speech] == ["I move. We will invest."]


def test_hidden_titles_take_precedence_over_old_sections():
    topics, speech, _ = legacy(
        '<!--SECTION_NAME:ATTENDANCE--><!--HIDDEN_TITLE_NAME:HEAD U - Office-->'
        '<b>Mr Lim:</b> Leave.<br><!--SECTION_NAME:BILLS--><!--TITLE_NAME:HEAD T - Housing-->'
        '<b>Mr Lim:</b> Flats.<br><!--TITLE_NAME:Some Bill--><b>Mr Tan:</b> A Bill.')
    assert [t["section_type"] for t in topics] == ["BU", "BU", "BI"]
    assert len({s["topic_id"] for s in speech}) == 3


def test_topicgroup_and_topictitle_in_2012_document():
    topics, speech, _ = legacy(
        '<h1 class="topicgroup">Written Answers to Questions</h1>'
        '<h1 class="title topictitle1">Parks</h1><b>Ms Li:</b> Trees.'
        '<h1 class="title topictitle1">Committee of Supply – Head T</h1>'
        'Do not infer.<p><b>Mr Lim:</b> Rents.</p>')
    assert [t["section_type"] for t in topics][-2:] == ["WA", "BU"]
    assert [s["text"] for s in speech] == ["Trees.", "Rents."]


@pytest.mark.parametrize("note", ["also stood in the names of", "also stands in the name of",
                                  "was also entered on the Order Paper under the name of"])
def test_joint_motion_note_does_not_transfer_the_floor(note):
    rows, events = parse_debate("2025-02-05", [{"content": (
        f"<p><b>Ms Li:</b> I move*.</p><p>[(proc text) *The Motion {note} Mr Foo. (proc text)]</p>"
        "<p>Our plan.</p><p>[(proc text) Adjournment (proc text)]</p><p>Unknown.</p>")}])
    assert rows.text.tolist() == ["I move*. Our plan."]
    assert events.kind.tolist() == ["speech", "note", "speech", "procedure", "unattributed"]


def test_untagged_ministry_and_plain_continuation_heading():
    rows, events = parse_debate("2015-03-09", [{
        "title": "Head T – Housing", "sectionType": "OS", "content": (
            '<p><b>Ms Li:</b> Chairman, Sir, I seek to move, "That the sum to be allocated for '
            'Head T of the Estimates be reduced by $100".</p><h6>12 noon</h6><h6>Costs</h6>'
            '<p>Consider rents.</p><p>Head T (cont) –</p><p>Unknown.</p>')}])
    assert rows.text.tolist() == ["Consider rents."]
    assert events.kind.tolist() == ["motion", "time", "heading", "speech", "heading", "unattributed"]
    assert events.iloc[3].attribution == "after_heading"


def test_saved_and_live_modern_sitting_use_same_validations(tmp_path, monkeypatch):
    data = json.loads((cli._seeds_path().parents[1] / "tests/fixtures/sample_response.json").read_bytes())
    post = Mock(return_value=data)
    monkeypatch.setattr(api, "_post", post)
    assert api.fetch_full_report("2024-05-07") is data
    post.assert_called_once_with("getHansardReport/", {"sittingDate": "07-05-2024"})
    data["takesSectionVOList"] = data["takesSectionVOList"][:2]
    path = tmp_path / "2024-05-07.json"
    path.write_text(json.dumps(data))
    output = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["sgparl", "--date", "2024-05-07", "--input-dir", str(tmp_path),
                                      "--with-events", "--output", str(output)])
    cli.main()
    assert post.call_count == 1
    assert len(pd.read_csv(output / "topics.csv")) == 2
    assert len(pd.read_csv(output / "attendance.csv")) == len(data["attendanceList"])
    with pytest.raises(api.IncompleteSittingError):
        api.validate_full_report("2024-05-08", data)
    data["takesSectionVOList"][1]["content"] = " "
    with pytest.raises(api.IncompleteSittingError):
        api.validate_full_report("2024-05-07", data)


def test_saved_legacy_sitting_offline(tmp_path, monkeypatch):
    monkeypatch.setattr(pre2012, "fetch_full_report", Mock(side_effect=AssertionError))
    (tmp_path / "2011-03-02.json").write_text(json.dumps({"htmlFullContent": day(
        "<!--TITLE_NAME:Head U - Office--><b>Mr Tan:</b> More leave.")}))
    out = tmp_path / "out"
    assert pre2012.main(["--date", "2011-03-02", "--input-dir", str(tmp_path),
                         "--output", str(out), "--with-events"]) == 0
    assert pd.read_csv(out / "speeches.csv").text.tolist() == ["More leave."]


def test_only_explicit_no_results_search_is_empty(monkeypatch):
    response = requests.Response()
    response.status_code = 500
    response._content = b'{"errorCode":0,"description":"No Results Found"}'
    monkeypatch.setattr(api, "MAX_RETRIES", 1)
    monkeypatch.setattr(api.time, "sleep", lambda _: None)
    monkeypatch.setattr(api._session, "post", Mock(return_value=response))
    assert api._post("searchResult", {}) == []
    with pytest.raises(requests.HTTPError):
        api._post("getHansardReport/", {})
    response._content = b'{"errorCode":500,"description":"No Results Found"}'
    with pytest.raises(requests.HTTPError):
        api._post("searchResult", {})
