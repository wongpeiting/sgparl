"""Offline checks of the Version 1 importer and its on-disk export."""
import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import pandas as pd
import pytest
import requests

from sgparl import pre2012 as old


DAY = "1967-12-15"
HTML = f"""
<html><head>
<meta name="Sit_Date" content="{DAY}"><meta name="Parl_No" content="1">
<meta name="Sess_No" content="1"><meta name="Vol_No" content="26">
<meta name="Sit_No" content="11"><meta name="Title" content="Budget">
</head><body>
<p><b>The Chairman:</b> Next.</p>
<p><b>The Prime Minister:</b> We will review the matter.</p>
</body></html>"""
OUT = old.OUTPUT_DIR


def response(html=HTML, status=200):
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps({"htmlFullContent": html}).encode()
    return result


@pytest.fixture
def fetch(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("seeds").mkdir()
    Path("seeds/dates.csv").write_text(
        f"Sitting_Date,Version\n{DAY},1\n2012-03-05,1\n2012-09-10,2\n"
    )
    stub = Mock(return_value=response())
    monkeypatch.setattr(old.requests, "post", stub)
    monkeypatch.setattr(old.time, "sleep", lambda _: None)
    return stub


def test_roll_call_stops_before_speeches_and_keeps_initials():
    roll = ("<html><body><p>Present</p>Mr A. B. Ng (West)<br>"
            "<p>Absent: Ms Tan (East)</p>")
    debate = "<p><b>Mr A. B. Ng (West)</b>: Thank you.</p><p>Ms Other (North)</p>"
    expected = [{"member_name": "A. B. Ng", "is_present": True},
                {"member_name": "Tan", "is_present": False}]
    assert old.parse_attendance(roll + debate) == expected
    assert old.parse_attendance(roll + "</body></html><html><body>" + debate) == expected
    assert old.parse_attendance(roll + "<h3>ORAL ANSWERS</h3>" + debate) == expected
    assert old.parse_attendance("PRESENT Mr A. B. Ng (West) ABSENT Ms Tan (East)") == expected


def test_metadata_supports_both_header_formats():
    assert old.parse_sitting_metadata(" " * 5200 + HTML) == {
        "parliament": 1, "session": 1, "volume": 26, "sittings": 11, "date": DAY,
    }
    visible = "<table><tr><td>Sitting Date:</td><td>05-03-2012</td></tr>" \
              "<tr><td>Parliament No:</td><td>12</td></tr></table>"
    info = old.parse_sitting_metadata(visible)
    assert (info["date"], info["parliament"]) == ("2012-03-05", 12)
    with pytest.raises(ValueError, match="Conflicting"):
        old.parse_sitting_metadata(HTML + visible)


@pytest.mark.parametrize(("html", "status"), [
    (HTML, 500), (None, 200), ("", 200),
    ("<html><body>Temporary error</body></html>", 200),
    (HTML.replace(DAY, "1967-12-14"), 200),
    (HTML.split("<body>")[0] + "<body></body></html>", 200),
])
def test_bad_responses_never_checkpoint_and_retry(fetch, html, status):
    fetch.side_effect = [response(html, status), response()]
    assert old.main(["--date", DAY]) == 1
    assert not (OUT / ".sgparl.json").exists()
    assert not (OUT / "sittings.csv").exists()
    assert old.main(["--date", DAY]) == 0
    assert fetch.call_count == 2


def test_version_one_range_uses_late_sittings_only(fetch):
    fetch.return_value = response(HTML.replace(DAY, "2012-03-05"))
    assert old.main(["--from", "2012-01-01", "--to", "2012-12-31"]) == 0
    fetch.assert_called_once_with(
        "https://sprs.parl.gov.sg/search/getHansardReport/",
        json={"sittingDate": "05-03-2012"}, headers=old.api.HEADERS, timeout=60,
    )
    assert old.main(["--date", "2012-09-10"]) == 2
    assert fetch.call_count == 1


def test_conflicting_response_metadata_fails_even_with_correct_html(fetch):
    fetch.return_value._content = json.dumps({
        "htmlFullContent": HTML, "metadata": {"sittingDate": "16-12-1967"},
    }).encode()
    assert old.main(["--date", DAY]) == 1
    assert not (OUT / ".sgparl.json").exists()


def test_roll_call_is_not_overwritten_by_speech_activity(fetch):
    roll = ("<html><body><p>PRESENT</p><p>Mr Tan (West)</p>"
            "<p>ABSENT</p><p>Mr Lee Kuan Yew (Tanjong Pagar)</p></body></html>")
    fetch.return_value = response(roll + HTML)
    assert old.main(["--date", DAY]) == 0
    rows = pd.read_csv(OUT / "attendance.csv")
    assert rows.member_name.tolist() == ["Tan", "Lee Kuan Yew"]
    assert rows.is_present.tolist() == [True, False]
    assert rows.party.iloc[1] == "PAP"


def test_first_export_includes_roles_members_and_joinable_evidence(fetch):
    args = ["--date", DAY, "--with-events"]
    assert old.main(args) == 0
    speech = pd.read_csv(OUT / "speeches.csv", keep_default_na=False)
    assert speech.is_chairing.tolist() == [True, False]
    assert speech.is_appointment.tolist() == [True, True]
    assert speech.member_name.iloc[1] == "Lee Kuan Yew"
    assert speech.party.iloc[1] == "PAP"
    events = pd.read_csv(OUT / "events.csv", keep_default_na=False)
    assert events.speech_id.tolist() == speech.speech_id.tolist()
    assert events.source_sha256.unique().tolist() == [hashlib.sha256(HTML.encode()).hexdigest()]
    assert old.main(args) == 0
    assert fetch.call_count == 1
    assert old.main(["--date", DAY]) == 2
    (OUT / "speeches.csv").unlink()
    assert old.main(args) == 2
    assert fetch.call_count == 1


def test_interrupted_write_rolls_back_before_resume(fetch, monkeypatch):
    original = pd.DataFrame.to_csv

    def write(frame, path, *args, **kwargs):
        original(frame, path, *args, **kwargs)
        if Path(path).name == "sittings.csv":
            raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(pd.DataFrame, "to_csv", write)
        with pytest.raises(KeyboardInterrupt):
            old.main(["--date", DAY])
    assert not list(OUT.glob("*.csv"))
    assert old.main(["--date", DAY]) == 0
    assert old.main(["--date", DAY]) == 0
    assert len(pd.read_csv(OUT / "speeches.csv")) == 2
    assert fetch.call_count == 2


def test_checkpoint_from_old_parser_cannot_skip_unverified_exports(fetch):
    OUT.mkdir(parents=True)
    (OUT / ".checkpoint.json").write_text(json.dumps({"done": [DAY]}))
    assert old.main(["--date", DAY]) == 2
    fetch.assert_not_called()
