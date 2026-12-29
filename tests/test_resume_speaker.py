"""Shortened examples of chair interruptions and joint COS cuts from modern Hansard."""
import pytest

from sgparl.enrich import resolve_role_titles
from sgparl.parse import parse_debate


def debate(html, title="Committee of Supply"):
    return parse_debate("2025-03-03", [{"title": title, "content": html}])


@pytest.mark.parametrize("appeal,reply,opening,language", [
    ("May I continue my speech in Mandarin?", "Yes, please.", "(In Mandarin): First.", "Mandarin"),
    ("Please allow me to say a few words in Malay.", "Please do.", "(In Malay): First.", "Malay"),
    ("I believe my staff has given them.", "Is it possible for you to proceed with your speech?",
     "(In Malay): [Please refer to Vernacular Speech.] Chairman, this table shows it.", "Malay"),
    ("May I display some slides on the LED screens?",
     "Yes, please. [Slides were shown to hon Members. Please refer to Annex 2.]",
     "First, look at the local workforce.", ""),
])
def test_unlabelled_return_is_a_new_turn_with_its_own_provenance(appeal, reply, opening, language):
    rows, events = debate(f"<p><b>Ms Lim:</b> {appeal}</p><p>The Chairman: {reply}</p>"
                          f"<p>{opening}</p><p>Second.</p><p>The Chairman: Thank you.</p>")
    assert rows.member_name_original.tolist() == ["Ms Lim", "The Chairman", "Ms Lim", "The Chairman"]
    assert rows.text.iloc[1] == reply
    assert rows.speech_id.is_unique
    assert events.attribution.tolist()[2:4] == ["resumed_after_chair", "continued"]
    assert events.language.tolist()[2:4] == [language, language]
    assert events.source_text.iloc[2] == opening
    assert events.speech_id.tolist()[2:4] == [rows.speech_id.iloc[2]] * 2


@pytest.mark.parametrize("intervention", [
    "Yes, please.</p><p>(In Malay): A different language.",
    "Yes, please.</p><p>[Laughter.]</p><p>(In Mandarin): A gap.",
    "Yes, please.</p><p>Mr Lee: (In Mandarin): New speaker.",
    "Yes, please.</p><p>The time for debate has expired.",
    "No.</p><p>(In Mandarin): No permission.",
])
def test_no_return_without_consecutive_supporting_evidence(intervention):
    _, events = debate("<p>Ms Lim: May I continue in Mandarin?</p>"
                       f"<p>Mr Speaker: {intervention}</p>")
    assert "resumed_after_chair" not in events.attribution.tolist()
    assert events.member_name_original.iloc[-1] != "Ms Lim"


@pytest.mark.parametrize("label,name", [
    ("The Government Whip (Dr Janil Puthucheary)", "Janil Puthucheary"),
    ("The Deputy Government Whip (Ms Sim Ann)", "Sim Ann"),
    ("The Senior Parliamentary Secretaries to the Ministers for Education "
     "and Trade and Industry (Ms Low Yen Ling)", "Low Yen Ling"),
])
def test_named_office_is_neither_previous_speaker_nor_cut(label, name):
    rows, events = debate("<h6>Housing</h6><p>Ms Lim: Why?</p>"
                          f"<p><strong>{label}</strong>: First.</p><p>Second.</p>")
    assert rows.member_name.tolist() == ["Lim", name]
    assert rows.text.iloc[1] == "First. Second."
    assert events.heading.tolist() == ["Housing", "Housing", "", ""]
    assert events.attribution.iloc[2] == "printed"
    enriched = resolve_role_titles(rows)
    assert enriched.appointment_source.iloc[1] == ("explicit" if "Secretaries" in label else "")
    assert not enriched.is_chairing.iloc[1]


@pytest.mark.parametrize("called,expected", [("Mr Louis Ng", "speech"), ("Mr Tan", "unattributed")])
def test_only_two_cuts_for_the_named_member(called, expected):
    _, e = debate(f"<p>The Chairman: {called}, you have two cuts. Can you take both together?</p>"
                  "<p><em>First cut</em></p><p>Mr Louis Ng Kok Kwang (Nee Soon): First.</p>"
                  "<p>[Mr Speaker in the Chair]</p><p>Also.</p>"
                  "<p><em>Second cut</em></p><p>Second.</p>"
                  "<p><em>Third cut</em></p><p>Third.</p>")
    assert e.kind.iloc[6] == expected
    if expected == "speech":
        assert e.attribution.iloc[6] == "after_heading"
        assert e.member_name_original.iloc[6] == "Mr Louis Ng Kok Kwang (Nee Soon)"
    assert e.kind.iloc[-1] == "unattributed"
