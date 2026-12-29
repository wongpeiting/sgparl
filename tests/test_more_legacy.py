"""Source and attribution checks for mixed editions of the historical HTML."""
from bs4 import BeautifulSoup

from sgparl.legacy import _events, _reports


def read(body, roster=""):
    html = ("<html><body><table><tr><td>MPs Speaking:</td><td>" + roster +
            "</td></tr></table>" + body + "</body></html>")
    events = list(_events(next(_reports(html))[2]))
    visible = BeautifulSoup(html, "html.parser").get_text()
    assert "".join(visible.split()) == "".join("".join(e.source_text for e in events).split())
    return events


def test_column_interrupting_a_bold_office_does_not_add_words_to_a_reply():
    events = read("""<!-- The Minister for Transport (Dr Lian Mei) -->
        <b>The Minister for Transport (Dr Lian</b><p>Column: 345</p>
        <p><b>Mei)</b></p><b>(for the Minister for Finance):</b> Yes.""")
    assert [e.kind for e in events[1:]] == ["label", "label", "page", "label", "speech"]
    assert events[-1].speaker == "The Minister for Transport (Dr Lian Mei) (for the Minister for Finance)"
    assert events[-1].text == "Yes."


def test_constituency_office_and_quoted_worker_survive_a_bare_hidden_name():
    events = read("""<!-- Mr Chan --><b>Mr Chan (North)</b>(In Mandarin): A worker told me:
        <br>Mr Ong: "No."
        <br><!-- Ms Lim --><b>Ms Lim (for the Minister for Trade):</b> Reply.""")
    spoken = [e for e in events if e.group]
    assert [(e.speaker, e.group) for e in spoken] == [
        ("Mr Chan (North)", 1), ("Mr Chan (North)", 1), ("Ms Lim (for the Minister for Trade)", 2)]
    assert spoken[1].text == 'Mr Ong: "No."'
    assert spoken[0].language == "Mandarin"


def test_roster_and_direct_address_support_damaged_labels_without_respellings():
    body = """<b>Mr Tan:</b> Was it?
        <br>Tan Lee Han: No.<br>Dr Lim Roew On a point of order, Mr Speaker.
        <br>The Chief Minister Had it been so, Sir, I would have said so.
        <br>Mr Wu; Sir, yes.
        <br>Mr Deputy Speaker; Order!"""
    names = "Tun Lee Han; Dr Lim Roe; Mr Wu (Chief Minister and Minister for Labour);"
    events = read(body, names)
    assert [e.speaker for e in events if e.group] == [
        "Mr Tan", "Tan Lee Han", "Dr Lim Roew", "The Chief Minister", "Mr Wu", "Mr Deputy Speaker"]
    assert [e.text for e in events if e.group][1] == "No."
    assert {e.speaker for e in read(body) if e.group} == {"Mr Tan", "Mr Deputy Speaker"}
    # Full sittings usually lack a roster table but do have hidden labels.
    assert any(e.speaker == "Mr Wu" and e.attribution == "corroborated"
               for e in read("<!-- Mr Wu (Minister for Trade) -->" + body))


def test_single_listed_speaker_only_for_an_explicit_first_person_opening():
    body = "I thank Members.<br>BILLS INTRODUCED<br>Bill presented by Mr Lim."
    assert [e.text for e in read(body, "Mr Lim;") if e.group] == ["I thank Members."]
    assert not any(e.group for e in read(body, "Mr Lim; Mr Chan;"))
    assert not any(e.group for e in read("BILLS INTRODUCED<br>Bill presented by Mr Lim.", "Mr Lim;"))


def test_adjournment_mover_and_resolved_minutes_are_not_spoken_words():
    motion = '"That Parliament do now adjourn." &ndash; [Mr Tan].'
    events = read(motion + "<br>Adjourned accordingly at<br>5.30 p.m.")
    assert [(e.kind, e.speaker) for e in events if e.speaker] == [("motion", "Mr Tan")]
    assert not any(e.group for e in events)
    events = read("<!-- Mr Tan -->With the consent of Mr Speaker and the general assent of "
                  "Members present,<br>Question put and agreed to.<br>Resolved.<br>" + motion)
    assert not any(e.group for e in events)
    assert events[-1].kind == "procedure" and not events[-1].speaker
