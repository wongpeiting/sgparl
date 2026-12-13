# tests/test_presiding.py
import pandas as pd

from sgparl.presiding import resolve_presiding


def _df(date, rows):
    return pd.DataFrame([{"date": date, "member_name_original": l, "member_name": n, "text": t, "is_chairing": False, "is_appointment": False} for l, n, t in rows])


def test_named_speaker_label_keeps_printed_name_in_canonical_spelling():
    df = resolve_presiding(_df("1961-11-23", [("Sir George Oehlers (Mr Speaker)", "", "Order.")]))
    assert df.member_name.tolist() == ["G. E. N. Oehlers"]
    assert df.is_chairing.tolist() == [True]


def test_bare_speaker_uses_the_sittings_own_named_speaker():
    df = resolve_presiding(_df("1967-12-18", [("Mr P. Coomaraswamy (Mr Speaker)", "", "Order."), ("Speaker", "", "Mr Teong.")]))
    assert df.member_name.tolist() == ["P. Coomaraswamy", "P. Coomaraswamy"]


def test_bare_speaker_post_2011_from_dated_list():
    df = resolve_presiding(_df("2024-02-26", [("Mr Speaker", "Speaker", "Let us move on.")]))
    assert df.member_name.tolist() == ["Seah Kian Peng"]


def test_honorific_that_contradicts_the_holder_stays_unlinked():
    df = resolve_presiding(_df("2023-02-07", [("Mdm Speaker", "Speaker", "Order.")]))
    assert df.member_name.tolist() == ["Speaker"]


def test_deputy_from_last_chair_note():
    df = resolve_presiding(_df("2022-11-09", [
        ("", "", "[Deputy Speaker (Mr Christopher de Souza) in the Chair]"),
        ("Mr Gan Thiam Poh", "Gan Thiam Poh", "Sir, ..."),
        ("Mr Deputy Speaker", "Deputy Speaker", "No further supplementary questions?"),
    ]))
    assert df.member_name.tolist()[2] == "Christopher de Souza"


def test_deputy_honorific_must_fit():
    df = resolve_presiding(_df("2023-03-21", [
        ("", "", "[Deputy Speaker (Ms Jessica Tan Soon Neo) in the Chair]"),
        ("Mr Deputy Speaker", "Deputy Speaker", "Order."),
    ]))
    assert df.member_name.tolist()[1] == "Deputy Speaker"


def test_speaker_by_role_breaks_the_deputy_chain():
    df = resolve_presiding(_df("2019-01-14", [
        ("", "", "[Deputy Speaker (Mr Lim Biow Chuan) in the Chair]"),
        ("Mr Speaker", "Speaker", "Mr Ng."),
        ("Mr Deputy Speaker", "Deputy Speaker", "Order."),
    ]))
    assert df.member_name.tolist()[2] == "Deputy Speaker"


def test_suspension_breaks_the_chain():
    df = resolve_presiding(_df("2019-01-14", [
        ("", "", "[Deputy Speaker (Mr Lim Biow Chuan) in the Chair]"),
        ("", "", "Sitting accordingly suspended at 4.33 pm until 4.50 pm."),
        ("Mr Deputy Speaker", "Deputy Speaker", "Order."),
    ]))
    assert df.member_name.tolist()[2] == "Deputy Speaker"


def test_chairman_from_speaker_note():
    df = resolve_presiding(_df("2021-03-04", [
        ("", "", "[Mr Speaker in the Chair]"),
        ("The Chairman", "", "Clarification. Mr Pritam Singh."),
    ]))
    assert df.member_name.tolist()[1] == "Tan Chuan-Jin"


def test_chairman_without_a_note_stays_unlinked():
    df = resolve_presiding(_df("2021-03-04", [("The Chairman", "", "Please proceed.")]))
    assert df.member_name.tolist() == [""]


def test_suspension_inside_the_chairs_own_row_breaks_the_chain():
    df = resolve_presiding(_df("2018-10-02", [
        ("", "", "[Deputy Speaker (Mr Lim Biow Chuan) in the Chair]"),
        ("Mr Deputy Speaker", "Deputy Speaker", "Order. I suspend the Sitting. Sitting accordingly suspended at 4.05 pm until 4.25 pm. Sitting resumed at 4.25 pm"),
        ("Mr Deputy Speaker:", "Deputy Speaker", "Mr Louis Ng."),
    ]))
    assert df.member_name.tolist()[1] == "Lim Biow Chuan"
    assert df.member_name.tolist()[2] == "Deputy Speaker"


def test_rerun_clears_a_link_the_rules_no_longer_support():
    df = _df("2018-10-02", [("Mr Deputy Speaker:", "Lim Biow Chuan", "Mr Louis Ng.")])
    df["is_chairing"] = True
    out = resolve_presiding(df)
    assert out.member_name.tolist() == ["Deputy Speaker"]
