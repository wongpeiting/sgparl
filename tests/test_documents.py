"""Signatures on printed documents must never add MPs' speaking time."""
import pytest
from bs4 import BeautifulSoup

from sgparl.documents import document_events
from sgparl.legacy import _events
from sgparl.parse import _grouped
from sgparl.transcript import iter_events


def read(title, body, *, modern=False):
    soup = BeautifulSoup(f"<html><body>{body}</body></html>", "html.parser")
    before = list(iter_events(soup, budget=True) if modern else _events([soup.body]))
    after = document_events(title, before)
    assert [e.source_text for e in after] == [e.source_text for e in before]
    assert not list(_grouped(after))
    assert all(e.attribution == "signature" and e.kind in {"document", "signature"}
               for e in after if e.speaker)
    return after


def test_two_closing_signatures_apply_backwards_to_their_own_parts_only():
    events = read("ADDENDA, MINISTRY OF EDUCATION", """
      <p><b>MINISTRY OF EDUCATION</b></p><p>We will build schools.</p>
      <p>Column: 44</p><p>We will recruit teachers.</p>
      <p>LIM AH TAN</p><p><i>Minister for Education</i></p>
      <p><b>INDUSTRIAL TRAINING BOARD</b></p><p>We will expand training.</p>
      <p>DR TAN LI</p><p><i>Minister i/c of Industrial Training Board</i></p>""")
    assert [e.speaker for e in events if e.kind == "document"] == [
        "LIM AH TAN", "LIM AH TAN", "DR TAN LI"]
    assert [e.source_text for e in events if e.kind == "signature"] == [
        "LIM AH TAN", "Minister for Education", "DR TAN LI", "Minister i/c of Industrial Training Board"]
    assert all(not e.speaker for e in events if e.kind in {"heading", "page"})


@pytest.mark.parametrize("modern", [True, False])
def test_opening_byline_can_have_a_split_office_and_non_ministry_heading(modern):
    events = read("ADDENDA, NATIONAL SECRETARIAT", """
      <p><strong>NATIONAL SECRETARIAT</strong></p>
      <p>PROF A. LIM</p><p>Deputy Prime Minister and<br>Co-ordinating Minister for Infrastructure</p>
      <p>Work will begin in January.</p>""", modern=modern)
    assert [e.speaker for e in events if e.kind == "signature"] == ["PROF A. LIM"] * 3
    assert events[-1].kind == "document" and events[-1].speaker == "PROF A. LIM"


def test_assent_uses_signed_table_not_metadata_or_a_speaking_role():
    events = read("ASSENTS TO BILLS PASSED", """
      <table><tr><td>MPs Speaking:</td><td>Mr Ong</td></tr></table>
      <p>ASSENTS TO BILLS PASSED</p><p>The following Bills were assented to.</p>
      <p>Column: 5</p><p>The Banking Bill.</p>
      <table><tr><td>CHUA AH KEE<br>Speaker, Parliament of Singapore</td></tr></table>""")
    assert events[0].kind == "table" and not events[0].speaker
    assert [e.speaker for e in events if e.kind == "document"] == ["CHUA AH KEE"] * 2
    assert events[-1].kind == "signature" and events[-1].speaker == "CHUA AH KEE"


def test_unsigned_department_and_isolated_name_are_not_authors():
    events = read("ADDENDA, SOCIAL AFFAIRS", """
      <p><b>SOCIAL AFFAIRS</b></p><p>The department will open two new homes.</p>
      <p>MINISTRY OF EDUCATION</p><p>Minister for Education</p><p>MR LIM</p>""")
    assert not any(e.speaker or e.kind == "signature" for e in events)
    assert any(e.kind == "document" for e in events)


def test_mid_document_signature_does_not_guess_which_side_it_signed():
    events = read("ADDENDA, MINISTRY OF LAW", """
      <p>Earlier text.</p><p>DR LIM</p><p>Minister for Law</p><p>Later text.</p>""")
    assert [e.speaker for e in events if e.kind == "document"] == ["", ""]
    assert [e.speaker for e in events if e.kind == "signature"] == ["DR LIM", "DR LIM"]


def test_debate_or_reprinted_debate_with_labels_keeps_its_speakers():
    body = BeautifulSoup("""<body><p><b>Mr Ng:</b> The letter reads.</p><p>DR LIM</p>
        <p>Minister for Law</p></body>""", "html.parser").body
    events = list(_events([body]))
    assert document_events("Committee of Supply", events) is events
    assert document_events("ADDENDUM", events) is events
    assert document_events("ADDENDA, MINISTRY OF LAW", events) is events
