import pytest

from sgparl.cos import single_head
from sgparl.parse import parse_debate


@pytest.mark.parametrize("dash", list("-‐‑‒–—―−─"))
def test_archive_title_separators(dash):
    title = f"Committee\u00a0 of  Supply {dash} Head V (Trade)"
    assert single_head(title) == "V"
    speeches, events = parse_debate("2019-03-04", [{
        "title": title,
        "content": "<p>The Chairman: Mr Teo, please take both cuts together.</p>"
                   "<h6>Agreements</h6><p>Mr Teo: First.</p>"
                   "<h6>Workers</h6><p>Second.</p>",
    }])
    assert events.iloc[-1].attribution == "after_heading"
    assert speeches.iloc[-1].member_name_original == "Mr Teo"


@pytest.mark.parametrize("title", [
    None, "Committee of Supply Reporting Progress", "Committee of Supply – Heads B, C and J",
    "Committee of Supply – Head XX", "An unrelated Head T",
])
def test_exclude_procedure_and_plural_heads(title):
    assert single_head(title) is None


@pytest.mark.parametrize("body", [
    "Ms Lee also asked the Ministry to study the proposal.",
    "Mr Lim asked the Government to review this.",
    "Mr Tan quoted from a book: This is a test.",
    "Mr Lee further asked the Minister what happens next.",
])
def test_mentions_are_not_floor_transfers(body):
    _, events = parse_debate("2025-02-28", [{
        "title": "Committee of Supply – Head U",
        "content": f"<p>Ms Wong: Thank you.</p><p>{body}</p>",
    }])
    assert events.iloc[-1].member_name_original == "Ms Wong"
    assert events.iloc[-1].text == body


def test_unstyled_formal_question_keeps_its_own_speaker():
    _, events = parse_debate("2025-02-28", [{
        "content": "<p>Dr Foo asked the Prime Minister whether he agreed.</p>",
    }])
    assert events.iloc[0].kind == "question"
    assert events.iloc[0].member_name_original == "Dr Foo"
