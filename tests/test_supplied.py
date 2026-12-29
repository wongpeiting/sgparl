"""Historical printed questions, supplied answers and addenda, using invented wording."""
from itertools import groupby

import pytest

from sgparl.legacy import _events, _reports, parse_topics_and_speeches
from sgparl.parse import _grouped
from sgparl.supplied import supplied_events


def parse(body, roster="", section="WRITTEN ANSWERS TO QUESTIONS"):
    html = f"""<html><head><meta name="sect_name" content="{section}"></head>
        <body><table><tr><td>MPs Speaking:</td><td>{roster}</td></tr></table>
        {body}</body></html>"""
    (_, code, pages), = _reports(html)
    original = list(_events(pages))
    events = supplied_events(pages, code, original)
    # A notice and answer on the same line may split, preserving every word.
    assert " ".join(e.source_text for e in events if e.source_text) == (
        " ".join(e.source_text for e in original if e.source_text))
    turns = list(_grouped(events))
    assert [n for n, _, _ in turns] == list(range(1, len(turns) + 1))
    for _, grouped in groupby((e for e in events if e.group), key=lambda e: e.group):
        assert len({e.speaker for e in grouped}) == 1
    return [(name, text) for _, name, text in turns], events


@pytest.mark.parametrize("roster, office, expected", [
    ("Mr A (Minister for Finance);", "Minister for Finance", "Mr A (Minister for Finance)"),
    ("Mr A (Acting Chief Secretary);", "Chief Secretary", "Mr A (Acting Chief Secretary)"),
    ("Ms B (Minister for Lands, Housing and Developement);", "Minister for Lands, Housing and Development",
     "Ms B (Minister for Lands, Housing and Developement)"),
    ("Mr A (Minister for Finance); Ms B (Minister for Finance);", "Minister for Finance",
     "The Minister for Finance"),
    ("Mr A (Parliamentary Secretary to the Minister for Finance); Ms B (Minister for Education);",
     "Minister for Finance", "The Minister for Finance"),
    ("", "Minister for Foreign Affairs and Minister for Labour",
     "The Minister for Foreign Affairs and Minister for Labour"),
])
def test_unique_full_portfolio_or_office_only(roster, office, expected):
    turns, events = parse(f"""
        <p>Mr Lim: To ask the {office} when it opens.</p>
        <p>Pursuant to Standing Order No. 20 (2) , the {office} supplied the following answer: -</p>
        <p>Tomorrow.</p><p>Column: 91</p><p>At noon.</p>
        <p><b>Ms Lim:</b> Next.</p>""", roster)
    assert turns == [("Mr Lim", f"To ask the {office} when it opens."),
                     (expected, "Tomorrow. At noon."), ("Ms Lim", "Next.")]
    answers = [e for e in events if e.kind == "supplied_answer"]
    assert len(answers) == 2
    basis = "supplied_office" if expected.startswith("The ") else "supplied_header"
    assert all(e.attribution == basis for e in answers)
    assert not next(e for e in events if e.kind == "procedure").group


def test_absent_asker_across_column_retains_target_without_guessing_a_person():
    turns, events = parse("""
        <p>Mr Lim: To ask the Minister for Finance whether it is free.</p>
        <p>The Member for West (Mr Lim) not being present to ask the</p>
        <p>Column: 33</p><p>question, the following answer was supplied on 1st June.</p>
        <p>It is free.</p>""", "Ms Lee (Minister for Finance);", "Written Answer to Question")
    assert turns[-1] == ("The Minister for Finance", "It is free.")
    assert events[-1].attribution == "supplied_target"
    assert [e.kind for e in events[-4:-1]] == ["procedure", "page", "procedure"]


def test_absent_minister_then_explicit_answer_and_new_order_paper():
    turns, events = parse("""
        <p>The following Question for Oral Answer stood on the Order Paper of 1st May:-</p>
        <!-- Mr Li --><p>"Mr Li: To ask the Prime Minister what happened."</p>
        <p>The Prime Minister, not being present to answer the question, the following answer was supplied:-</p>
        <p>First answer.</p>
        <p>The following Question for Oral Answer stood on the Order Paper of 2nd May:-</p>
        <p>Next topic</p><p>Ms Lai: To ask the Minister for Law when this starts.</p>
        <p>Pursuant to Standing Order 16 (2), the Minister for Law supplied the following answer.-</p>
        <p><b>Mr Ong:</b> Next year.</p>""", section="")
    assert turns == [("Mr Li", 'To ask the Prime Minister what happened."'),
                     ("The Prime Minister", "First answer."),
                     ("Ms Lai", "To ask the Minister for Law when this starts."),
                     ("Mr Ong", "Next year.")]
    assert not next(e for e in events if e.source_text == "Next topic").group


def test_addendum_glued_to_answer_not_the_askers_words():
    turns, events = parse("""
        <p>Mr. Y. Lim, with reference to the reply given by his Parliamentary Secretary:</p>
        <p><!-- Ms Ng --><b>Ms Ng:</b> How many?</p>
        <p>supplied the following additional answer on 1st March, 1960: East: 12. West: 7.</p>""",
        "Mr Y. Lim (Minister for Education); Ms Ng;", "ORAL ANSWERS TO QUESTIONS")
    assert turns[-2:] == [("Ms Ng", "How many?"), ("Mr Y. Lim (Minister for Education)", "East: 12. West: 7.")]
    assert events[-1].attribution == "supplied_header"
    assert events[-2].kind == "procedure"


def test_unlabelled_addendum_has_no_invented_speaker():
    turns, events = parse("""
        <p>Mr Lim, with reference to his replies to the following questions:</p>
        <p>(a) Ms Ng: When?</p><p>(b) Ms Ng: Why?</p>
        <p>supplied the following additional answers on 1st March, 1960:</p><p>Next year.</p>""")
    assert turns == []
    assert events[-1].attribution == "supplied_unresolved"


def test_preface_name_and_reprinted_question_without_an_independent_turn():
    turns, events = parse("""
        <p>Mr Lim, pursuant to his reply to the following question:</p>
        <p>Ms Ng asked the Chief Secretary when the work would start.</p>
        <p>supplied the following answer on 1st March:</p><p>It started on Monday.</p>""")
    assert turns == [("Mr Lim", "It started on Monday.")]
    assert events[-1].attribution == "supplied_preface"
    assert not next(e for e in events if e.kind == "quoted_question").group


def test_furnished_material_does_not_belong_to_the_chair_or_alter_tables():
    turns, events = parse("""
        <p><b>Mr Speaker:</b> Please circulate the figures.</p>
        <p>* The following information was furnished by the Parliamentary Secretary to the Minister for Finance:-</p>
        <p>Annual figures.</p><table><tr><td>200</td></tr></table>""",
        "Ms Ho (Parliamentary Secretary to the Minister for Finance);", "ORAL ANSWERS TO QUESTIONS")
    assert turns == [("Mr Speaker", "Please circulate the figures."),
                     ("Ms Ho (Parliamentary Secretary to the Minister for Finance)", "Annual figures.")]
    assert events[-1].kind == "table" and not events[-1].group


@pytest.mark.parametrize("number", ["", "11. "])
def test_notices_of_questions_preserve_column_breaks_and_next_speaker(number):
    turns, events = parse(f"""
        <p>Mr Speaker: Previous matter.</p><p>The following Questions stood in the name of Dr Tan –</p>
        <p><i>Housing</i></p><p>{number}To ask the Minister for</p><p>Column: 32</p>
        <p>Housing when the flats open.</p><p><i>Travel</i></p>
        <p>12. To ask the Minister for Transport when the station opens.</p>
        <p><b>Mr Lim:</b> Question twelve, Sir.</p>""", section="ORAL ANSWERS TO QUESTIONS")
    assert turns == [("Mr Speaker", "Previous matter."), ("Dr Tan", "To ask the Minister for Housing when the flats open."),
                     ("Dr Tan", "To ask the Minister for Transport when the station opens."),
                     ("Mr Lim", "Question twelve, Sir.")]
    assert sum(e.attribution == "introduced" for e in events) == 2


def test_missing_name_does_not_credit_previous_member():
    turns, _ = parse("""
        <p>Mr Lim: Earlier.</p><p>The following Question stood in the name of -</p>
        <p>3. To ask the Minister for Trade what happened.</p>""", section="")
    assert turns == [("Mr Lim", "Earlier.")]


def test_full_parser_keeps_documentary_provenance_without_crossing_titles():
    html = """<html><meta name="sect_name" content="ORAL ANSWER TO QUESTION">
        <body>The following Question stood in the name of Dr Tan -
        <p>To ask the Minister for Health what happened.</p></body></html>
        <html><meta name="sect_name" content="OS"><body>
        <p>Mr Ng: To ask the Minister for Law when this starts.</p>
        <p>Pursuant to Standing Order 16 (2), the Minister for Law supplied the following answer:-</p>
        <p>Next week.</p></body></html>
        <html><meta name="Title" content="New matter"><body><p>Other text.</p></body></html>"""
    _, rows, trace = parse_topics_and_speeches(html, "1966-12-05", with_events=True)
    assert [r["member_name_original"] for r in rows] == ["Dr Tan", "Mr Ng", "The Minister for Law"]
    linked = [e for e in trace if e["speech_id"]]
    assert [e["speech_id"] for e in linked] == [r["speech_id"] for r in rows]
    assert linked[0]["attribution"] == "introduced"
    assert linked[-1]["attribution"] == "supplied_office"
    assert trace[-1]["kind"] == "unattributed"


def test_normal_prose_and_other_sections_are_not_relabelled():
    turns, _ = parse("<p>Mr Ng: They supplied the following answer last year.</p><p>It was brief.</p>")
    assert turns == [("Mr Ng", "They supplied the following answer last year. It was brief.")]
    turns, _ = parse("<p>Mr Ng: I quote.</p><p>The following Question stood in the name of Ms Li -</p>"
                     "<p>To ask the Minister for Law what happened.</p>", section="BUDGET")
    assert [name for name, _ in turns] == ["Mr Ng"]
