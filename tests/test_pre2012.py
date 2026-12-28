"""Synthetic HTML regression tests for the two legacy speaker conventions."""
from sgparl.pre2012 import parse_topics_and_speeches


def parse(body):
    html = '<html><meta name="Title" content="Budget"><body>' + body + '</body></html>'
    return parse_topics_and_speeches(html, "2008-03-04")[1]


def test_mixed_comment_and_printed_labels_keep_distinct_members():
    rows = parse("""
        <!-- MP_NAME:Mr Tan Soo-Kee -->
        <p><b>Mr Tan Soo-Kee (East Coast)</b>: When?</p>
        <p><strong>Dr Alice Ch'ng:</strong> At <span>1:20 pm</span>.</p>
        <!-- Mr D. S. Marshall (Cairnhill) -->No
    """)
    assert [r["member_name_original"] for r in rows] == [
        "Mr Tan Soo-Kee", "Dr Alice Ch'ng", "Mr D. S. Marshall (Cairnhill)",
    ]
    assert [r["member_name"] for r in rows] == ["Tan Soo-Kee", "Alice Ch'ng", "D. S. Marshall"]
    assert [r["text"] for r in rows] == ["When?", "At 1:20 pm.", "No"]
    assert [r["speech_order"] for r in rows] == [1, 2, 3]
    assert rows[-1]["speech_id"] == "2008-03-04-T-001-S-00003"
    assert rows[-1]["num_words"] == 1


def test_printed_label_after_comment_can_be_plain_text():
    rows = parse("""
        <!-- MP_NAME:Ms Lee Mei-Ling -->
        <p>Ms Lee Mei-Ling (West Coast): The ratio is 1:2.</p>
        <p>Ms Lee Mei-Ling is my name.</p>
    """)
    assert len(rows) == 1
    assert rows[0]["text"] == "The ratio is 1:2. Ms Lee Mei-Ling is my name."


def test_names_in_prose_and_unrelated_comments_are_not_markers():
    rows = parse("""
        <p><b>Mr Smith:</b> I agree with <b>Mr Tan</b> on <b>housing</b>.</p>
        <!-- Section: Summary -->
        <p>Mr Tan spoke at 2:30.</p><p>Column: 123</p>
        <p>Further <em>details</em> follow.</p>
    """)
    assert [r["text"] for r in rows] == [
        "I agree with Mr Tan on housing. Mr Tan spoke at 2:30. Further details follow."
    ]


def test_empty_marker_and_procedure_do_not_create_gaps_or_false_attribution():
    rows = parse("""
        <!-- Mr Absent -->
        <p><b>Miss Young:</b> No</p>
        <p><i>Question put and agreed to.</i></p>
        <p>Unlabelled business.</p>
        <!-- MP_NAME:Mr Speaker --><p>Go</p>
        <p>Amendment, by leave, withdrawn.</p>
        <p>The sum of $99 ordered to stand part of the Main Estimates.</p>
    """)
    assert [(r["speech_order"], r["member_name_original"], r["text"]) for r in rows] == [
        (1, "Miss Young", "No"), (2, "Mr Speaker", "Go")
    ]


def test_inline_speaker_changes_without_paragraphs():
    rows = parse("<b>Mr Ng</b>: Go <b>Ms Lee</b>: No")
    assert [(r["member_name"], r["text"]) for r in rows] == [("Ng", "Go"), ("Lee", "No")]


def test_preserve_original_spelling_and_separate_constituency():
    rows = parse("""
        <p><b>Assoc. Prof. Dr Ong Mei‑Lin</b> (East Coast): Yes.</p>
        <p><!-- MP_NAME:Mr Chan -->(In Mandarin): Thank you.</p>
    """)
    assert rows[0]["member_name_original"] == "Assoc. Prof. Dr Ong Mei‑Lin"
    assert rows[0]["member_name"] == "Ong Mei-Lin"
    assert rows[0]["text"] == "Yes."
    assert rows[1]["text"] == "(In Mandarin): Thank you."


def test_standalone_role_label_and_separate_member_never_merge():
    rows = parse("""
        <!-- The Minister for Education (Dr Lim) -->
        <p><b>Dr Lim:</b> No.</p>
        <p><b>The Chairman:</b> Next.</p>
    """)
    assert rows[0]["member_name_original"] == "The Minister for Education (Dr Lim)"
    assert rows[0]["text"] == "No."
    assert rows[1]["member_name_original"] == "The Chairman"
    assert rows[1]["text"] == "Next."


def test_short_topics_and_case_insensitive_block_boundaries():
    html = ('<html><meta name="Title" content="A"><body><!-- Mr Tan -->No</body></html>'
            '<HTML lang="en"><meta name="Title" content="B"><body><b>Ms Li:</b>1</body></HTML>')
    topics, rows = parse_topics_and_speeches(html, "1967-01-02")
    assert [t["title"] for t in topics] == ["A", "B"]
    assert [r["text"] for r in rows] == ["No", "1"]
    assert [r["speech_order"] for r in rows] == [1, 1]
