"""Regression cases for patterns in historical parliamentary HTML, using invented text."""

from hashlib import sha256

import pytest
from bs4 import BeautifulSoup

from sgparl.parse import _EVENT_COLUMNS
from sgparl.pre2012 import parse_topics_and_speeches


def topic(body, title="Budget"):
    return f'<html><meta name="Title" content="{title}"><body>{body}</body></html>'


def parse(html):
    return parse_topics_and_speeches(html, "2001-03-09", with_events=True)


def test_page_wrapper_preserves_a_turn_but_a_new_topic_resets_it():
    # In the March 2011 debate a second <HTML> wrapper has no new metadata.
    html = (topic("<!-- MP_NAME:Dr Ng --><b>Dr Ng:</b> First.<hr>*Cols. 31-32.")
            + "<HTML><body><!--MP_NAME:--><p>2.15 pm</p>More.<p>Column: 35</p>"
              "Even more.<p><b>The Chairman:</b> Order.</p></body></HTML>"
            + topic("Unassigned.<br><b>Ms Tan:</b> Next.", "Health"))
    topics, speeches, events = parse(html)
    assert [r["title"] for r in topics] == ["Budget", "Health"]
    assert [r["text"] for r in speeches] == ["First. More. Even more.", "Order.", "Next."]
    assert [e["text"] for e in events if e["kind"] == "unattributed"] == ["Unassigned."]
    assert [e["kind"] for e in events if not e["speech_id"]][:4] == ["label", "note", "time", "page"]
    assert [e["event_order"] for e in events if e["topic_id"] == topics[1]["topic_id"]] == [1, 2]
    for row in speeches:
        related = [e["text"] for e in events if e["speech_id"] == row["speech_id"]]
        assert " ".join(related) == row["text"]


@pytest.mark.parametrize("punctuation", [":", " :"])
def test_plain_change_of_speaker_keeps_every_paragraph_and_excludes_label(punctuation):
    html = topic("<b>Mr Wu:</b> I agree.<br>Mr Fung" + punctuation +
                 " Sir, another point.<br>And more.<br>The cost is 2:1.")
    _, speeches, trace = parse(html)
    assert [r["text"] for r in speeches] == ["I agree.", "Sir, another point. And more. The cost is 2:1."]
    assert speeches[1]["member_name_original"] == "Mr Fung"
    assert trace[1]["source_text"].startswith("Mr Fung")
    assert trace[1]["attribution"] == "plain"


def test_v1_table_with_plain_member_span_and_later_bold_label():
    html = """<html><body>
       <table><tr><td>Section Name:</td><td>Budget</td></tr>
       <tr><td>Title:</td><td>Committee of Supply – Head T (Housing)</td></tr>
       <tr><td>MPs Speaking:</td><td>Mr Tan (East), Ms Tan (West)</td></tr></table>
       <p><span class="hcMember">Mr Tan (East)</span>: Sir, my point.</p>
       <p class="p hcHeading">Rentals</p>
       <p><strong>Ms Tan (West)</strong>: We have two suggestions.</p>
       </body></html>"""
    topics, speeches, events = parse(html)
    assert topics[0]["title"] == "Committee of Supply – Head T (Housing)"
    assert topics[0]["section_type"] == "BU"
    assert [s["member_name_original"] for s in speeches] == ["Mr Tan (East)", "Ms Tan (West)"]
    assert events[-1]["heading"] == "Rentals"


def test_footnote_between_rules_and_single_page_footnote_are_not_speeches():
    html = topic("<b>Madam Foo:</b> This is my contribution."
                 "<hr>* The amendments read:<br>(2) Reduce by ten dollars.<hr>"
                 "<b>The Second Minister for Finance (Mr Li):</b> Reply here."
                 "<hr><p><sup>1 </sup>Reference only.</p><p>Column No : 77</p>More here.")
    _, speeches, events = parse(html)
    assert [s["num_words"] for s in speeches] == [4, 4]
    assert speeches[1]["member_name"] == "Li"
    assert sum(e["kind"] == "note" for e in events) == 3


def test_heading_between_comment_and_print_never_creates_a_speech():
    html = topic("<!--MP_NAME:Ms Yeo--><p><em>Head Q - Education</em></p>"
                 "<p><b>The Chairman:</b> Please start.</p>"
                 "<!--MP_NAME:Mr Tay--><p><em>Transport</em></p>"
                 "<p><b>Mr Tay:</b> My question.</p>")
    _, speeches, events = parse(html)
    assert [s["member_name_original"] for s in speeches] == ["The Chairman", "Mr Tay"]
    assert [e["text"] for e in events if e["kind"] == "heading"] == ["Head Q - Education", "Transport"]
    assert events[-1]["heading"] == "Transport"


def test_source_events_retain_non_speech_and_split_off_chamber_cues():
    html = topic("""<p>Unaffiliated line.</p>
       <p><!-- Mr Lim --><b>The Minister for Health</b> (<b>Mr Lim</b>): More. [Laughter.] Next.</p>
       <p>Question put and agreed to.</p>""")
    _, speeches, events = parse(html)
    assert speeches[0]["member_name_original"] == "The Minister for Health (Mr Lim)"
    assert speeches[0]["text"] == "More. Next."
    assert [e["kind"] for e in events] == ["unattributed", "label", "speech", "stage", "speech", "procedure"]
    assert all(list(e) == list(_EVENT_COLUMNS) for e in events)
    assert all(e["source_sha256"] == sha256(html.encode()).hexdigest() for e in events)
    visible = BeautifulSoup(html, "html.parser").get_text()
    emitted = "".join(e["source_text"] for e in events)
    assert "".join(visible.split()) == "".join(emitted.split())


def test_quoted_record_and_amendment_notices_do_not_create_personal_turns():
    html = topic("<b>Mr Chan:</b> May I quote Hansard:<br>"
                 "'The Chairman: Yes?<br>Dr Lim: Thank you.'<br>"
                 "The following amendments were not proceeded with.<br>"
                 "Mr Tan:<br>(1) Reduce the sum by a dollar.<br>"
                 "<b>Mr Lee:</b> Thank you.")
    _, speeches, events = parse(html)
    assert [s["member_name"] for s in speeches] == ["Chan", "Lee"]
    assert "Dr Lim: Thank you." in speeches[0]["text"]
    assert not any(e["speech_id"] for e in events if e["source_text"].startswith("(1)"))


def test_dated_attendance_header_does_not_become_a_topic():
    attendance = ('<html><meta name="Sit_Date" content="2001-03-09"><body>'
                  '<p><b>PRESENT</b></p><p>Dr Foo (East)</p></body></html>')
    topics, speeches, _ = parse(attendance + topic("<b>Dr Foo:</b> Thank you."))
    assert len(topics) == len(speeches) == 1
    assert topics[0]["title"] == "Budget"


def test_reprinted_question_in_a_footnote_does_not_start_a_speech():
    html = topic("<b>Mr Tan:</b> See question 10.<hr>*Question 10 reads as follows:"
                 "<br>Mr Lee: To ask the Minister what happened.<hr>"
                 "<b>Mr Speaker:</b> Next.")
    _, speeches, events = parse(html)
    assert [s["member_name_original"] for s in speeches] == ["Mr Tan", "Mr Speaker"]
    assert [e["kind"] for e in events] == ["speech", "note", "note", "chair"]


def test_xml_declaration_in_next_report_does_not_leak_into_the_previous_speech():
    xml = '<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE html>'
    html = topic("<b>Mr Chan:</b> Yes.") + xml + topic("<b>Dr Yap:</b> No.", "Health")
    _, speeches, _ = parse(html)
    assert [s["text"] for s in speeches] == ["Yes.", "No."]


def test_legacy_python_api_returns_resolved_roles_and_keeps_uppercase_prose():
    html = (topic("<b>The Chairman:</b> Next.<br>"
                  "<b>The Minister for Education (Dr Lim):</b> A proposal.")
            + "<html><body><p>I PRESENT this report.</p><b>Mr Tan:</b> Why?"
              "<p>Dr Lim: For context.</p></body></html>")
    _, rows, _ = parse(html)
    assert rows[1]["text"] == "A proposal. I PRESENT this report."
    assert [s["appointment_source"] for s in rows] == ["explicit", "explicit", "", "inferred"]
    assert rows[0]["is_chairing"]
