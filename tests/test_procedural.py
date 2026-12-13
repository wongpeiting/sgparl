# tests/test_procedural.py
from sgparl.procedural import split_procedural


class TestBracketedPost2012:
    def test_lifts_bracketed_record_and_keeps_speech_after_it(self):
        text = ('[() Question put, and agreed to. ()] [() Bill accordingly read a Second time. ()] '
                'Mdm Speaker, as the Bill is a hybrid Bill, it will be referred to a Select Committee.')
        speech, proc = split_procedural(text, bracketed=True)
        assert speech == 'Mdm Speaker, as the Bill is a hybrid Bill, it will be referred to a Select Committee.'
        assert proc.startswith('[() Question put') and 'read a Second time' in proc

    def test_speech_before_brackets_kept(self):
        speech, proc = split_procedural('Any clarifications? [() Question put, and agreed to. ()]', bracketed=True)
        assert speech == 'Any clarifications?'
        assert proc == '[() Question put, and agreed to. ()]'

    def test_no_brackets_no_change(self):
        assert split_procedural('Sir, I beg to move.', bracketed=True) == ('Sir, I beg to move.', '')


class TestAnchoredPre2012:
    def test_cuts_from_turn_ending_line_to_end(self):
        text = ('Mr Speaker, Sir, the point could be looked into by the Select Committee. '
                'Question put, and agreed to. Bill accordingly committed to a Select Committee.')
        speech, proc = split_procedural(text, label='Mr Ong Pang Boon', name='Ong Pang Boon')
        assert speech == 'Mr Speaker, Sir, the point could be looked into by the Select Committee.'
        assert proc.startswith('Question put, and agreed to.')

    def test_whole_row_procedural(self):
        text = 'The House divided: Ayes, 28; Noes, 14. Ayes. Noes. Chan Sun Wing.'
        assert split_procedural(text, label='Dr Lee Siew Choh', name='Lee Siew Choh') == ('', text)

    def test_speech_resumes_at_own_label(self):
        text = ('Order for Second Reading read. 3.05 pm The Minister for Finance (Mr Tharman Shanmugaratnam): '
                'Mr Speaker, Sir, I beg to move.')
        speech, proc = split_procedural(text, label='The Minister for Finance (Mr Tharman Shanmugaratnam)', name='Tharman Shanmugaratnam')
        assert speech == 'Mr Speaker, Sir, I beg to move.'
        assert proc == 'Order for Second Reading read. 3.05 pm'

    def test_anchor_must_start_a_sentence(self):
        text = 'I hope the Bill accordingly read a Second time today will pass.'
        assert split_procedural(text, label='Mr X', name='X') == (text, '')

    def test_turn_keeping_line_left_alone(self):
        text = 'Sir, I beg to move. Question proposed. Sir, the amendment is simple.'
        assert split_procedural(text, label='Mr X', name='X') == (text, '')


    def test_chair_resumes_at_role_label(self):
        text = ('Thereupon Mr Speaker left the Chair of the Committee and took the Chair of the House. '
                'Mr Speaker : I suspend the Sitting.')
        speech, proc = split_procedural(text, label='Mr Abdullah Tarmugi (Mr Speaker)', name='Abdullah Tarmugi', chair=True)
        assert speech == 'I suspend the Sitting.'
        assert proc.startswith('Thereupon')


    def test_bracketed_mode_is_idempotent(self):
        text = '[() Question put, and agreed to. ()] Sitting accordingly suspended at 4.11 pm. Mr Speaker, thank you.'
        speech, _ = split_procedural(text, bracketed=True)
        assert split_procedural(speech, bracketed=True) == (speech, '')
