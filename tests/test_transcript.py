"""Small synthetic cases and source-conservation checks on the repository fixture."""
import hashlib
import json
import re
import sys
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
from bs4 import BeautifulSoup

from sgparl import cli
from sgparl.api import IncompleteSittingError
from sgparl.parse import parse_debate, parse_speeches
from sgparl.utils import get_mp_name

DATE = "2026-03-04"


def parse(html):
    return parse_debate(DATE, [{
        "title": "Committee of Supply", "sectionType": "BP",
        "reportId": "budget-101#", "content": html,
    }])


def test_inline_order_fragments_nested_spans_and_literal_none():
    html = ("<p><strong>Ms Chan</strong>: i<span>t was <span>one</span></span>"
            " to <em>three</em> at 1:20. <strong>None</strong> remained.</p>"
            "<p>Then <b>Mr Wong</b> was quoted. A &lt; B.</p>")
    s, e = parse(html)
    assert s.text.tolist() == [
        "it was one to three at 1:20. None remained. Then Mr Wong was quoted. A < B."
    ]
    assert e.report_id.unique().tolist() == ["budget-101"]
    assert e.source_sha256.unique().tolist() == [hashlib.sha256(html.encode()).hexdigest()]
    assert e.attribution.tolist() == ["printed", "continued"]


def test_label_in_span_colon_inside_label_and_direct_br():
    s, e = parse("<div><span><b>Ms Lim:</b></span> One.<br>Two.</div>"
                 "<div>Dr Tan: No.</div><p>The Minister said: try again.</p>")
    assert s.text.tolist() == ["One. Two.", "No. The Minister said: try again."]
    assert e.event_order.tolist() == [1, 2, 3, 4]
    assert e.attribution.iloc[2] == "plain"


def test_two_questions_one_member_and_single_word_answer():
    s, e = parse("<p>1. <strong>Mr Teo</strong> asked the Minister when.</p>"
                 "<p>2 <b>Mr Teo</b> to ask the Minister why.</p>"
                 "<p><b>The Minister for Education (Ms Lee)</b>: No.</p>")
    assert s.member_name.tolist() == ["Teo", "Teo", "Lee"]
    assert e.kind.tolist() == ["question", "question", "speech"]
    assert s.text.iloc[2] == "No."


def test_budget_heading_motion_continuation_and_vote():
    s, e = parse("<h6>2.45 pm</h6><p><em>Repairs</em></p>"
                 "<p><strong>Mr Teo</strong>: Chairman, I move, "
                 '"That the total sum to be allocated for Head T be reduced by $100."</p>'
                 "<p>Question proposed.</p><p>Fund repairs.</p>"
                 "<p><u>Land use</u></p><p><strong>Mr Teo</strong>: Add parks.</p>"
                 "<p>Amendment, by leave, withdrawn.</p><p>End of report.</p>")
    assert s.text.tolist() == ["Fund repairs.", "Add parks."]
    assert e.kind.tolist() == ["time", "heading", "motion", "procedure", "speech",
                              "heading", "speech", "procedure", "unattributed"]
    assert e[e.speech_id != ""].heading.tolist() == ["Repairs", "Land use"]
    assert e.iloc[-1].member_name_original == ""


def test_speaker_change_in_chair_is_not_a_change_of_member():
    s, e = parse("<p><b>Ms Lim</b>: First.</p>"
                 "<p><strong>[Deputy Speaker (Mr Ng) in the Chair]</strong></p>"
                 "<p>Second.</p><p><b>Mr Deputy Speaker</b>: Please finish.</p>"
                 "<p><b>Ms Lim</b>: Yes.</p>")
    assert e.kind.tolist() == ["speech", "stage", "speech", "chair", "speech"]
    assert s.text.tolist() == ["First. Second.", "Please finish.", "Yes."]
    assert e.iloc[1].speech_id == ""


def test_same_subject_switch_minister_then_another_member():
    s, _ = parse("<p><b>Mr A</b>: Is the plan unchanged?</p>"
                 "<p><b>Dr B</b>: Yes.</p>"
                 "<p><b>Ms C</b>: Even now?</p>"
                 "<p><b>The Chairman</b>: That was answered.</p>"
                 "<p><b>Dr B</b>: The agreement still stands.</p>")
    assert len(s) == 5
    assert s.member_name_original.tolist() == ["Mr A", "Dr B", "Ms C", "The Chairman", "Dr B"]
    assert s.speech_id.is_unique


def test_joint_turn_under_two_subjects_and_change_of_head():
    s, e = parse('<h6><em>Rent</em></h6><p><b>Ms Lim:</b> First.</p>'
                 '<p class="p hcHeading">Eligibility</p><p>Second.</p>'
                 '<h6>Appeals</h6><p>Third.</p>'
                 '<h6>Head Z – A different ministry</h6><p>New speaker?</p>')
    assert s.text.tolist() == ["First.", "Second.", "Third."]
    assert e[e.attribution == "after_heading"].heading.tolist() == ["Eligibility", "Appeals"]
    assert e.iloc[1].source_text == "Ms Lim: First."
    assert e.iloc[-1].kind == "unattributed"
    assert e.iloc[-1].member_name_original == ""


def test_two_part_cut_motion_and_nested_table_do_not_inflate_words():
    s, e = parse('<p><b>Mr A</b>: Mr Chair, I move,</p>'
                 '<p>“That the total sum for Head Z be reduced by $100.”</p>'
                 '<p>Question proposed.</p><p>New homes.</p>'
                 '<table><tr><td><p>2020</p></td><td>42</td></tr></table>')
    assert s.text.tolist() == ["New homes."]
    assert e.kind.tolist() == ["motion", "motion", "procedure", "speech", "table", "table"]


def test_inline_handover_and_reference_to_minister():
    s, e = parse('<p><b>Mr A</b>: When? <strong>Ms B:</strong> Today.</p>'
                 '<p>The Minister made this point: soon.</p>')
    assert s.text.tolist() == ["When?", "Today. The Minister made this point: soon."]
    assert e.attribution.tolist() == ["printed", "printed", "continued"]
    assert e.event_order.tolist() == [1, 2, 3]


def test_named_presiding_officer_and_group_match_enrichment():
    s, _ = parse("<p><b>The Chairman (Mr Doe)</b>: Order.</p>"
                 "<p><b>Several hon. Members</b>: Yes!</p>")
    enriched = cli.resolve_role_titles(s)
    assert enriched.is_chairing.tolist() == [True, False]
    assert enriched.is_noise.tolist() == [False, True]


def test_unknown_never_inherits_across_reports_or_headings():
    s, e = parse_debate(DATE, [
        {"content": "<p><b>Ms Tan</b>: Hello.</p>"},
        {"content": "<p>Unidentified voice.</p>"},
        {"content": "<p><b>Mr X</b>: Stop.</p><h4>New matter</h4><p>Unclear.</p>"},
    ])
    assert s.text.tolist() == ["Hello.", "Stop."]
    unknown = e[e.kind == "unattributed"]
    assert unknown.text.tolist() == ["Unidentified voice.", "Unclear."]
    assert (unknown.speech_id == "").all()


def test_standalone_label_and_language():
    s, e = parse("<p><b>Mr Lee</b></p><p>(<em>In Mandarin</em>): "
                 "[Please refer to Vernacular Speech.] Thank you.</p>")
    assert s.text.tolist() == ["Thank you."]
    assert e.language.iloc[-1] == "Mandarin"
    assert e.kind.iloc[0] == "label"


def test_no_speaker_retained_for_audit():
    s, e = parse("<p>Text before the first speaker.</p><p>Question put, and agreed to.</p>")
    assert s.empty
    assert len(e) == 2
    assert not e.speech_id.any()
    # parse_speeches keeps the narrow legacy interface even for an empty day.
    assert list(s) == [*parse_speeches(DATE, []), "correction_id", "cos_phase"]


def test_title_stacking_and_office():
    assert get_mp_name("Assoc Prof Dr A B (West)") == "A B"
    assert get_mp_name("Er Dr A B") == "A B"
    assert get_mp_name("The Minister for Finance (Dr A B (West))") == "A B"


def test_real_fixture_all_reports_and_reconstructable_speeches():
    raw = json.loads((Path(__file__).parent / "fixtures/sample_response.json").read_text())
    topics = raw["takesSectionVOList"]
    s, e = parse_debate("2024-05-07", topics)
    assert e.topic_id.nunique() == len(topics)
    assert not e.duplicated(["topic_id", "event_order"]).any()
    linked = e[e.speech_id != ""]
    assert set(linked.kind) <= {"speech", "question", "chair", "interjection"}
    rebuilt = linked.groupby("speech_id", sort=False).text.agg(" ".join)
    assert rebuilt.to_dict() == s.set_index("speech_id").text.to_dict()
    # Independently check for omitted, duplicated or reordered characters,
    # including material that never went into a speech.
    def compact(text):
        return re.sub(r"[\s\ufeff]", "", text)

    for i, topic in enumerate(topics, 1):
        source = BeautifulSoup(topic["content"], "html.parser").get_text()
        blocks = e[e.topic_id == f"2024-05-07-T-{i:03}"].source_text
        assert compact(source) == compact("".join(blocks))
    # A real split word, a blank strong tag mid-paragraph, and a chair change.
    assert s.text.str.startswith("Sir, it has been almost").any()
    assert s.text.str.contains("In September 2023, in response").any()
    assert not s.text.str.contains("in the Chair]", regex=False).any()
    assert not s.text.str.contains("(proc text)", regex=False).any()


def test_cli_events_and_empty_attendance(tmp_path, monkeypatch):
    data = {"metadata": dict(sittingDate="04-03-2026", parlimentNO="15",
                            sessionNO="1", volumeNO="96", sittingNO="1"),
            "attendanceList": [],
            "takesSectionVOList": [dict(sectionType="BP", title="Debate",
              reportId="budget-987", content="<p><strong>Mr Speaker</strong>: Order.</p>")]}
    monkeypatch.setattr(cli, "fetch", lambda _: data)
    monkeypatch.setattr(sys, "argv", ["sgparl", "--date", DATE, "--output", str(tmp_path),
                                      "--with-events", "--format", "both"])
    cli.main()
    assert pd.read_csv(tmp_path/"speeches.csv").is_chairing.tolist() == [True]
    assert pd.read_csv(tmp_path/"events.csv").report_id.tolist() == ["budget-987"]
    assert json.loads((tmp_path/"events.json").read_text())[0]["kind"] == "chair"
    cli.main()
    assert len(pd.read_csv(tmp_path/"events.csv")) == 1


def test_incomplete_date_is_retryable_and_fails_cli(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["sgparl", "--date", DATE, "--output", str(tmp_path)])
    with patch.object(cli, "fetch", side_effect=IncompleteSittingError("no body")):
        with pytest.raises(SystemExit) as error:
            cli.main()
    assert error.value.code != 0
    assert not (tmp_path/"speeches.csv").exists()


def test_no_party_from_wrong_term(tmp_path, monkeypatch):
    path = tmp_path/"members.csv"
    path.write_text("mp_name,party,gender,parliament\nA,Group,F,15\n")
    monkeypatch.setattr(cli, "_members_path", lambda: path)
    assert "A" not in cli._load_members(14)
    assert cli._load_members(15)["A"]["party"] == "Group"


def test_event_only_report_resumes_without_duplicate_rows(tmp_path, monkeypatch):
    data = {"metadata": dict(sittingDate="04-03-2026", parlimentNO="15",
                             sessionNO="1", volumeNO="96", sittingNO="1"),
            "attendanceList": [],
            "takesSectionVOList": [dict(sectionType="BP", title="Debate",
                                        content="<p>Unidentified.</p>")]}
    monkeypatch.setattr(sys, "argv", ["sgparl", "--date", DATE, DATE, "--with-events",
                                     "--output", str(tmp_path)])
    with patch.object(cli, "fetch", return_value=data) as fetch:
        cli.main()
        cli.main()
        fetch.assert_called_once_with(DATE)
    assert len(pd.read_csv(tmp_path / "events.csv")) == 1
    assert pd.read_csv(tmp_path / "speeches.csv").empty


def test_failed_append_leaves_prior_output_intact(tmp_path):
    prior = tmp_path / "topics.csv"
    prior.write_text("date\n2024-05-07\n")
    frame = pd.DataFrame({"date": [DATE]})
    failed = pd.DataFrame({"date": [DATE]})
    with patch.object(failed, "to_csv", side_effect=OSError("disk full")):
        with pytest.raises(OSError):
            cli.append_csv({"sittings": frame, "topics": frame, "events": failed}, tmp_path)
    assert prior.read_text() == "date\n2024-05-07\n"
    assert not (tmp_path / "sittings.csv").exists()
