"""Regression checks for print evidence, parliamentary roles and historical rebuilds."""
import json

import pandas as pd
import pytest

from sgparl import cli, reparse
from sgparl.enrich import resolve_role_titles
from sgparl.parse import parse_debate
from sgparl.utils import get_mp_name


def debate(html):
    return parse_debate("2026-03-04", [{"title": "Committee of Supply", "content": html}])


@pytest.mark.parametrize("ending", ["<b>Ms Lim –</b>", "<strong> Ms Lim </strong>—",
                                     "<b>Ms Lim</b> <b>–</b>", "Ms Lim:"])
def test_printed_question_intro_is_evidence_not_part_of_speech(ending):
    speeches, e = debate("<p>The following questions stood in the name of " + ending + "</p>"
                         "<p>8 <b>To ask</b> the Minister when.</p>"
                         "<p><b>9</b> To ask the Minister why.</p>"
                         "<p><b>Ms Tay:</b> That is under review.</p>"
                         "<p>10 To ask the Minister whether.</p>")
    assert e.kind.tolist() == ["procedure", "question", "question", "speech", "unattributed"]
    assert e.attribution.iloc[1] == "introduced"
    assert speeches.member_name.tolist() == ["Lim", "Lim", "Tay"]
    assert speeches.text.iloc[0] == "To ask the Minister when."
    assert e.source_text.iloc[1].startswith("8 ")
    assert e.speech_id.iloc[0] == ""


def test_single_question_does_not_licence_a_second_question():
    s, e = debate("<p>The following question stood in the name of Mr A –</p>"
                  "<p>1 To ask the Minister when.</p><p>2 To ask the Minister why.</p>")
    assert len(s) == 1
    assert e.kind.iloc[-1] == "unattributed"


def test_inline_chamber_events_and_quoted_prose_are_not_speakers():
    s, e = debate('<p><b>Ms Lim</b>: First [<em>Laughter.</em>] second '
                  '[Hon Members say "aye".] third.</p>'
                  '<p><b>Dr Chan asked yesterday:</b> Why now?</p>')
    assert s.member_name.tolist() == ["Lim"]
    assert e.kind.tolist() == ["speech", "stage", "speech", "stage", "speech", "speech"]
    assert s.text.iloc[0] == "First second third. Dr Chan asked yesterday: Why now?"
    assert e.loc[e.kind == "stage", "speech_id"].eq("").all()


def test_heading_and_inferred_role_have_different_scopes():
    s, e = debate("<h6>Flats</h6><p>Mr Lee: More supply?</p>"
                  "<p>The Chairman: Minister.</p>"
                  "<p>The Minister for Housing (Ms Ho): Yes.</p>"
                  "<p>Mr Lee: When?</p><p>Ms Ho: Soon.</p>")
    assert e.heading.tolist() == ["Flats", "Flats", "", "", "", ""]
    df = resolve_role_titles(s)
    assert df.appointment_source.tolist() == ["", "explicit", "explicit", "", "inferred"]
    assert df.is_appointment.tolist() == [False, True, True, False, True]
    pd.testing.assert_frame_equal(df, resolve_role_titles(df))


def test_role_inference_is_scoped_and_only_forward():
    labels = ["Ms Ho", "The Minister for Housing (Ms Ho)", "Ms Ho", "Ms Ho (West)", "Ms Ho",
              "Ms Ho", "The Chairman (Mr Goh)", "Mr Goh", "The Leader of the House (Ms Doe)"]
    df = pd.DataFrame({"member_name_original": labels, "member_name": list(map(get_mp_name, labels)),
                       "topic_id": ["A"] * 4 + ["B"] + ["A"] * 4,
                       "date": ["2026-03-04"] * 5 + ["2026-03-05"] * 4})
    got = resolve_role_titles(df)
    assert got.appointment_source.tolist() == [
        "", "explicit", "inferred", "", "", "", "explicit", "", "explicit"]
    assert get_mp_name("Mr Tan Soo Khoon (Mr Speaker)") == "Tan Soo Khoon"


def test_language_suffix_in_label():
    s, e = debate("<p>Mr Tan (In Malay): Good morning.</p>")
    assert s.member_name_original.tolist() == ["Mr Tan"]
    assert e.language.tolist() == ["Malay"]
    assert "(In Malay)" in e.source_text.iloc[0]


def test_refresh_hyphen_and_literal_text(tmp_path):
    path = tmp_path / "history.csv"
    old, _ = debate("<p>Ms Ong Mei‑Lin: NA</p>")
    old.to_csv(path, index=False)
    new = reparse.reparse(path)
    assert new.member_name.tolist() == ["Ong Mei-Lin"]
    assert new.text.tolist() == ["NA"]


def test_default_rebuild_includes_both_sources_and_rejects_conflicts(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    legacy = tmp_path / "data/all/pre2012_v2"
    legacy.mkdir(parents=True)
    modern = tmp_path / "data/speeches.csv"
    old = legacy / "speeches.csv"
    target = legacy.parent / "speeches_all.csv"
    old_data = parse_debate("2001-03-09", [{"content": "<p>Mr A: One.</p><p>Ms B: Two.</p>"}])[0]
    old_data.to_csv(old, index=False)
    debate("<p>Ms C: Three.</p>")[0].to_csv(modern, index=False)
    extra = legacy.parent / "speeches_post2012.csv"
    old_data.iloc[:1].to_csv(extra, index=False)
    monkeypatch.setattr("sys.argv", ["sgparl.reparse", "--all"])
    reparse.main()
    assert pd.read_csv(target).text.tolist() == ["One.", "Two.", "Three."]
    before = target.read_bytes()
    old_data.iloc[:1].assign(text="Conflicting").to_csv(extra, index=False)
    with pytest.raises(SystemExit):
        reparse.main()
    assert target.read_bytes() == before
    extra.unlink()
    modern.unlink()
    with pytest.raises(SystemExit):
        reparse.main()
    assert target.read_bytes() == before


def test_managed_export_rejects_mutation_and_truncation(tmp_path):
    src = tmp_path / "speeches.csv"
    out = tmp_path / "combined.csv"
    df = debate("<p>Mr A: One.</p>")[0]
    cli.append_csv({"speeches": df, "sittings": df[["date"]]}, tmp_path, schema="modern-v1")
    before = src.read_bytes()
    with pytest.raises(ValueError, match="managed"):
        reparse.reparse(src)
    reparse.rebuild([src], out)
    assert src.read_bytes() == before
    assert json.loads((tmp_path/".sgparl.json").read_text())["dates"] == ["2026-03-04"]
    src.write_bytes(before[:-4])
    with pytest.raises(ValueError, match="incomplete"):
        reparse.rebuild([src], out)
