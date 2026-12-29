"""Regression examples from the 2012 sections replayed through both readers."""
import pytest

from sgparl.legacy import parse_topics_and_speeches


def legacy(body, title="Committee of Supply – Head T"):
    source = f'<html><head><meta name="title" content="{title}"></head><body>{body}</body></html>'
    return parse_topics_and_speeches(source, "2012-03-05", with_events=True)


def test_historical_cut_mover_retains_subsequent_paragraphs():
    name = "Asst Prof Tan Kheng Boon Eugene (Nominated Member)"
    _, speeches, events = legacy(
        f"<p><strong>{name}</strong>: Sir, I beg to move,</p>"
        "<p>That the total sum to be allocated for Head T of the Estimates be reduced by $100.</p>"
        "<p>Thank you for the opportunity.</p><p>Chairman: Next.</p>"
    )
    assert [e["kind"] for e in events] == ["motion", "motion", "speech", "chair"]
    assert all(e["member_name_original"] == name for e in events[:3])
    assert all(not e["speech_id"] for e in events[:2])
    assert speeches[0]["member_name"] == "Tan Kheng Boon Eugene"
    assert speeches[0]["text"] == "Thank you for the opportunity."


@pytest.mark.parametrize("prose", [
    "Mr Gan also suggested standardising childcare fees. Sir, there is a problem: costs.",
    "Mr Zainal Sapari called for the Government to review contracts. He said: reform.",
    "Dr Chia Shi-Lu asked the Government to liberalise the use of Medisave.",
    "The second question on the PEG: we have recruited 89 students.",
    "Mr Heng brought up the example of the financial sector: let me explain.",
    "Ms Rajah expressed the concern regarding exploitation: this is our reply.",
])
def test_historical_reply_mentions_do_not_take_the_floor(prose):
    _, speeches, events = legacy(
        f"<p>Mr Gan Kim Yong: Sir, thank you.</p><p>{prose}</p><p>We will look at that.</p>"
    )
    assert len(speeches) == 1
    assert events[1]["text"] == prose
    assert all(e["member_name_original"] == "Mr Gan Kim Yong" for e in events)


def test_formal_question_outside_supply_keeps_own_label():
    _, _, events = legacy(
        "<p>Mr Lim: Sir, thank you.</p><p>Dr Foo asked the Minister what happens next.</p>",
        title="Oral Answers to Questions",
    )
    assert events[-1]["kind"] == "question"
    assert events[-1]["member_name_original"] == "Dr Foo"


def test_plain_labels_with_how_and_printed_names_are_preserved():
    _, _, events = legacy(
        "<p>Mr How: Thank you.</p><p><b>Mr Can:</b> A different point.</p>"
    )
    assert [e["member_name_original"] for e in events] == ["Mr How", "Mr Can"]
