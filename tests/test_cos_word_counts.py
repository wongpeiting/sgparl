"""Keep COS evidence intact while excluding reviewed non-speech from word totals."""
from collections import Counter

import pytest

from sgparl import cos_history as history


@pytest.mark.parametrize("note", [
    "[For vernacular speech, please refer to Appendix A*.]",
    "[For vernacular speech, please refer to\n\nAppendix A *. ]",
    "[For vernacular\n\nAppendix A *. ]",
    "[Please refer to Vernacular Speech on Pg xx.]",
    "[Please refer to Pg 1981 for Vernacular Speeches.]",
    "[Please refer to Vernacular Speech.]",
])
def test_vernacular_directions_and_language_switches(note):
    text = f"Opening words.\n\n(In Mandarin): {note}We need schools.\n\n(In English): Thank you."
    assert history.cleaned_words(text) == 7
    assert history.cleaned_words("(In Mandarin ): Yes.\n(In Cantonese) Hello.") == 2
    assert history.cleaned_words("Please refer to vernacular schools. [A separate note.]") == 8
    assert history.cleaned_words("One" + note + "two") == 2


def _turn(topic, number, treatment, text):
    speaker = dict(roll_name="Member", person_id="id", head="X", portfolio="Portfolio",
                   member_type="elected", seat_or_status="Seat", office_holder="0")
    speech = dict(text=text, speech_id="s", speech_order="1", member_name_original="Ms Member",
                  member_name="Member", party="", is_appointment="False", is_chairing="False",
                  is_noise="False", num_words=str(len(text.split())))
    event = dict(topic_id=topic, event_order=str(number), source_sha256="source", text=text)
    return history.passage(speech, dict(parliament="14", session="1"), speaker, [event],
                           "", "test", "", treatment=treatment)


def test_reviewed_turns_keep_raw_words_and_credit():
    early = {(r["topic"], int(r["start"])): r["kind"]
             for r in history.rows(history.SEEDS / "early_turns.csv")
             if r["kind"] == "no_further_point"}
    assert len(early) == 4
    aside = ("2023-03-06-T-008", 599)
    assert history.PROCEDURAL_TURNS == {**early, aside: "procedural aside"}
    for (topic, number), treatment in history.PROCEDURAL_TURNS.items():
        text = "Mr Chairman, he is back." if (topic, number) == aside else "Nothing further."
        row = _turn(topic, number, treatment, text)
        assert row["clean_words"] == 0
        assert row["review_words"] == int(row["parser_words"]) == len(text.split())
        assert row["text"] == text and row["filing_treatment"] == treatment
        assert row["phase"] == "cut" and row["person_id"] == "id"
        with pytest.raises(ValueError, match="Changed procedural turn"):
            _turn(topic, number, "matched", text)
    # A short continuation is still part of the speech.
    assert _turn(aside[0], 606, "matched", "— within each local Division across Singapore.")["clean_words"] == 6
    with pytest.raises(ValueError, match="Changed procedural turn"):
        _turn(aside[0], 606, "procedural aside", "Mr Chairman, he is back.")


def test_section_words_across_page_break_and_procedural_aside(monkeypatch):
    # Exercise the full inventory check with one small repeated section.
    # Only the actual 2023 topic has a reviewed procedural aside at #599.
    monkeypatch.setattr(history, "RECOVERED", {})
    group = [
        ("speech", "one", "(In Mandarin): [For vernacular speech, please refer to"),
        ("page", "", "Column: 3789"),
        ("speech", "one", "Appendix A*.] Actual remarks."),
        ("speech", "two", "Mr Chairman, he is back."),
    ]
    block = {i: dict(dict.fromkeys(history.EVIDENCE, ""), kind=kind, speech_id=sid,
                     event_order=str(i), text=text, source_sha256="source")
             for i, (kind, sid, text) in enumerate(group, 596)}
    template = dict(start="596", end="599", head="X", omit="",
                    events_sha256=history.span_digest(block.values()))
    spans = [dict(template, topic_id=f"2023-03-06-T-{i:03}") for i in range(1, 729)]
    data = {s["topic_id"]: block for s in spans}
    sections, _ = history.check_sections(data, spans, {("2023", "X"): "Portfolio"})
    assert Counter((r["debate_words"], r["excluded_procedure_words"]) for r in sections) == {
        (2, 5): 1, (7, 0): 727}
