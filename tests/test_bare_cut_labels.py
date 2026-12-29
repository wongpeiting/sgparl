"""Label markup seen in the 2021 Health and 2022 Education debates."""
import pytest

from sgparl.parse import parse_debate
from sgparl.utils import get_mp_name


@pytest.mark.parametrize("name,seat,html,title", [
    ("Lim Wee Kiak", "Sembawang", "Lim Wee Kiak", "Dr"),
    ("Shawn Huang Wei Zhong", "Jurong", "<em>S</em>hawn Huang Wei Zhong", "Mr"),
])
def test_bare_label_after_heading_starts_own_turn(name, seat, html, title):
    original = f"{name} ({seat})"
    speeches, events = parse_debate("2022-03-07", [{
        "title": "Committee of Supply – Head K",
        "content": f"<p>Mr Ng: First.</p><h6>Second cut</h6>"
                   f"<p><strong>{html} ({seat})</strong>: Second.</p><p>More.</p>"
                   f"<p>The Chairman: Please proceed.</p>"
                   f"<p><b>{title} {name}:</b> Final.</p>",
    }])
    assert get_mp_name(original) == name
    assert speeches.member_name.tolist() == ["Ng", name, "", name]
    assert speeches.member_name_original.iloc[1] == original
    assert speeches.text.tolist()[:2] == ["First.", "Second. More."]
    assert events.source_text.iloc[2] == f"{original}: Second."
    assert events.heading.iloc[2] == "Second cut"
    assert events.attribution.tolist()[2:4] == ["printed", "continued"]
    assert events.speech_id.tolist()[2:4] == [speeches.speech_id.iloc[1]] * 2


@pytest.mark.parametrize("prefix,other", [
    ("Lim Wee Kiak (Sembawang):", "Dr Lim Wee Kiak"),
    ("<b>Lim Wee Kiak</b>:", "Dr Lim Wee Kiak"),
    ("<b>Lim Wee Kiak (Sembawang)</b>", "Dr Lim Wee Kiak"),
    ("<b>Lim Wee Kiak (Sembawang)</b>:", "Dr Lim"),
    ("<strong>Future Skills Initiative (Singapore)</strong>:", "Dr Lim Wee Kiak"),
])
def test_unverified_bare_label_does_not_change_person(prefix, other):
    _, events = parse_debate("2022-03-07", [{
        "title": "Committee of Supply – Head K",
        "content": f"<p>Mr Ng: First.</p><h6>Topic</h6><p>{prefix} More.</p>"
                   f"<p><strong>{other}</strong>: Next.</p>",
    }])
    assert events.member_name_original.iloc[2] == "Mr Ng"
    assert events.attribution.iloc[2] == "after_heading"
    assert get_mp_name("Future Skills Initiative (Singapore)") == ""
