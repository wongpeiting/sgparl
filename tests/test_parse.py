# tests/test_parse.py
import json
from pathlib import Path

import pandas as pd

from sgparl.enrich import resolve_role_titles
from sgparl.parse import parse_sittings, parse_attendance, parse_topics, parse_speeches


FIXTURES = Path(__file__).parent / "fixtures"


def _load_fixture():
    return json.loads((FIXTURES / "sample_response.json").read_text())


class TestParseSittings:
    def test_returns_dataframe_with_expected_columns(self):
        data = _load_fixture()
        df = parse_sittings(data["metadata"])
        assert list(df.columns) == [
            "date", "datetime", "parliament", "session", "volume", "sittings"
        ]
        assert len(df) == 1

    def test_date_format_is_yyyy_mm_dd(self):
        data = _load_fixture()
        df = parse_sittings(data["metadata"])
        date_val = df["date"].iloc[0]
        assert len(date_val) == 10
        assert date_val[4] == "-"


class TestParseAttendance:
    def test_returns_dataframe_with_expected_columns(self):
        data = _load_fixture()
        df = parse_attendance("2024-05-07", data["attendanceList"])
        assert list(df.columns) == ["date", "member_name", "is_present"]
        assert len(df) > 0

    def test_all_rows_have_same_date(self):
        data = _load_fixture()
        df = parse_attendance("2024-05-07", data["attendanceList"])
        assert (df["date"] == "2024-05-07").all()


class TestParseTopics:
    def test_returns_dataframe_with_expected_columns(self):
        data = _load_fixture()
        df = parse_topics("2024-05-07", data["takesSectionVOList"])
        assert list(df.columns) == [
            "topic_id", "date", "topic_order", "title", "section_type"
        ]
        assert len(df) > 0

    def test_topic_id_format(self):
        data = _load_fixture()
        df = parse_topics("2024-05-07", data["takesSectionVOList"])
        first_id = df["topic_id"].iloc[0]
        assert first_id.startswith("2024-05-07-T-")


class TestParseSpeeches:
    def test_returns_dataframe_with_expected_columns(self):
        data = _load_fixture()
        df = parse_speeches("2024-05-07", data["takesSectionVOList"])
        expected_cols = [
            "date", "speech_id", "topic_id", "speech_order",
            "member_name_original", "member_name", "text",
            "num_words", "num_characters", "num_sentences", "num_syllables",
            "subheading", "languages", "vernacular_words",
        ]
        assert list(df.columns) == expected_cols
        assert len(df) > 0

    def test_speech_id_format(self):
        data = _load_fixture()
        df = parse_speeches("2024-05-07", data["takesSectionVOList"])
        first_id = df["speech_id"].iloc[0]
        assert "-T-" in first_id
        assert "-S-" in first_id

    def test_text_has_no_html_tags(self):
        data = _load_fixture()
        df = parse_speeches("2024-05-07", data["takesSectionVOList"])
        for text in df["text"].head(20):
            assert "<p>" not in text
            assert "<strong>" not in text


class TestEnrichment:
    """Test that resolve_role_titles adds correct flag columns."""

    def test_enrichment_adds_all_flag_columns(self):
        data = _load_fixture()
        df = parse_speeches("2024-05-07", data["takesSectionVOList"])
        enriched = resolve_role_titles(df)
        assert "is_appointment" in enriched.columns
        assert "is_noise" in enriched.columns
        assert "is_chairing" in enriched.columns

    def test_no_nan_in_boolean_flags(self):
        data = _load_fixture()
        df = parse_speeches("2024-05-07", data["takesSectionVOList"])
        enriched = resolve_role_titles(df)
        assert not enriched["is_appointment"].isna().any()
        assert not enriched["is_noise"].isna().any()
        assert not enriched["is_chairing"].isna().any()

    def test_ministerial_speeches_flagged_as_appointment(self):
        df = pd.DataFrame({
            "date": ["2024-05-07"],
            "member_name_original": ["The Minister for Health (Mr Ong Ye Kung)"],
            "member_name": ["Ong Ye Kung"],
        })
        enriched = resolve_role_titles(df)
        assert enriched["is_appointment"].iloc[0] == True

    def test_pm_name_resolved(self):
        df = pd.DataFrame({
            "date": ["2024-01-01"],
            "member_name_original": ["The Prime Minister"],
            "member_name": [""],
        })
        enriched = resolve_role_titles(df)
        assert enriched["member_name"].iloc[0] == "Lee Hsien Loong"
        assert enriched["is_appointment"].iloc[0] == True

    def test_chairman_flagged_as_chairing(self):
        df = pd.DataFrame({
            "date": ["2024-05-07"],
            "member_name_original": ["The Chairman"],
            "member_name": [""],
        })
        enriched = resolve_role_titles(df)
        assert enriched["is_chairing"].iloc[0] == True
        assert enriched["is_appointment"].iloc[0] == True

    def test_hon_member_flagged_as_noise(self):
        df = pd.DataFrame({
            "date": ["2024-05-07"],
            "member_name_original": ["An hon. Member"],
            "member_name": [""],
        })
        enriched = resolve_role_titles(df)
        assert enriched["is_noise"].iloc[0] == True


def _speeches(html):
    return parse_speeches("2025-03-04", [{"title": "t", "sectionType": "OS", "content": html}])


class TestSpeechText:
    def test_whole_paragraph_after_label_is_kept(self):
        df = _speeches(
            '<p><strong>Mr Gan Thiam Poh (Pasir Ris-Punggol)&nbsp;</strong>(<em>In Mandarin</em>)'
            '<em>: </em>[<em>Please refer to <a href="x">Vernacular Speech</a></em>.] '
            'It was announced in the Budget that more anchor operators will come in.</p>'
        )
        assert df["text"].iloc[0] == "It was announced in the Budget that more anchor operators will come in."
        assert df["member_name"].iloc[0] == "Gan Thiam Poh"

    def test_language_tags_removed_and_recorded(self):
        df = _speeches(
            "<p><strong>Mr A Tan (Bishan)</strong>: Sir, may I speak in Malay?</p>"
            "<p>(In Malay): Terima kasih translated as thank you all.</p>"
            "<p>Second Malay paragraph here.</p>"
            "<p>(In English): Back to English now.</p>"
        )
        row = df.iloc[0]
        assert "(In" not in row["text"]
        assert row["languages"] == "Malay"
        assert row["vernacular_words"] == len("Terima kasih translated as thank you all. Second Malay paragraph here.".split())

    def test_editorial_notes_and_page_markers_removed(self):
        df = _speeches(
            "<p><strong>Mr A Tan (Bishan)</strong>: I support the Bill. [Applause.]</p>"
            "<p><span>Page: 79</span></p>"
            "<p>[(proc text) Question put, and agreed to. (proc text)]</p>"
            "<p>None of us disagree.</p>"
        )
        text = df["text"].iloc[0]
        assert text == "I support the Bill. None of us disagree."

    def test_split_label_and_question_number(self):
        df = _speeches(
            "<p><strong>Mr Liang Eng Hwa (Holland-Bukit </strong><strong>Timah)</strong>: Chairman, sir.</p>"
            "<p>3 <strong>Ms B Lim</strong> asked the Minister for Health whether X.</p>"
        )
        assert df["member_name_original"].tolist() == ["Mr Liang Eng Hwa (Holland-Bukit Timah)", "Ms B Lim"]
        assert df["text"].iloc[1].startswith("asked the Minister")

    def test_bold_mid_paragraph_is_not_a_speaker(self):
        df = _speeches(
            "<p><strong>Mr A Tan (Bishan)</strong>: First point.</p>"
            "<p>The scheme is called <strong>Healthier SG</strong> and it works.</p>"
        )
        assert len(df) == 1
        assert "Healthier SG and it works" in df["text"].iloc[0]

    def test_subheading_from_italic_h6_and_splits_speeches(self):
        df = _speeches(
            "<h6><em>Childcare Anchor Operators</em></h6>"
            "<p><strong>Mr A Tan (Bishan)</strong>: Cut one.</p>"
            "<h6>3.15 pm</h6>"
            "<p>Still cut one.</p>"
            "<h6><em>Levies</em></h6>"
            "<p>Cut two.</p>"
        )
        assert df["subheading"].tolist() == ["Childcare Anchor Operators", "Levies"]
        assert df["text"].tolist() == ["Cut one. Still cut one.", "Cut two."]
