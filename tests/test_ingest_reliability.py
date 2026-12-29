"""Offline regression cases for date discovery, validation and resumable exports."""
from datetime import datetime
import json
import sys
from unittest.mock import patch

import pandas as pd
import pytest

from sgparl import api, cli

DAY = "2026-03-04"
NEXT = "2026-03-05"
HIT = {"reportId": "budget-987#", "sittingDate": "4-3-2026"}
FULL = {**HIT, "content": "<p><b>Mr Pritam Singh</b>: Hello.</p>", "parlNo": "15"}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(api.time, "sleep", lambda _: None)

    def unexpected_network(*args, **kwargs):
        pytest.fail("Unexpected request to Parliament")

    monkeypatch.setattr(api._session, "post", unexpected_network)


def run(output, *args):
    with patch.object(sys, "argv", ["sgparl", "--output", str(output), *args]):
        cli.main()


def fake_sitting(date):
    return {
        "metadata": dict(sittingDate=api._to_ddmmyyyy(date), parlimentNO="15",
                         sessionNO="1", volumeNO="96", sittingNO="1"),
        "attendanceList": [],
        "takesSectionVOList": [{**FULL, "title": "Test", "sectionType": "BP"}],
    }


def test_seed_retry_does_not_advance_past_unverified_day(tmp_path, monkeypatch):
    class Clock(datetime):
        @classmethod
        def today(cls):
            return cls(2026, 3, 5)

    path = tmp_path / "seeds.csv"
    path.write_text("Sitting_Date,Version,Date_Added\n2026-03-03,2,2026-03-03\n")
    monkeypatch.setattr(cli, "_seeds_path", lambda: path)
    monkeypatch.setattr(cli, "datetime", Clock)
    with patch.object(api, "_post", side_effect=TimeoutError()):
        with pytest.raises(SystemExit, match=DAY):
            run(tmp_path, "--update-seeds")
    assert pd.read_csv(path).Sitting_Date.tolist() == ["2026-03-03"]
    payloads = [{"maxResult": 1, "0": HIT},
                [{"maxResult": "1", **HIT, "sittingDate": "5-3-2026"}]]
    with patch.object(api, "_post", side_effect=payloads) as retry:
        run(tmp_path, "--update-seeds")
    assert retry.call_args_list[0].args[1]["dateRange"].startswith(DAY)
    assert pd.read_csv(path).Sitting_Date.tolist() == ["2026-03-03", DAY, NEXT]


def test_seed_probe_distinguishes_no_results_from_an_unresolved_response():
    with patch.object(api, "_post", return_value={"maxResult": 1, "0": HIT}):
        assert api.check_sitting(DAY) is True
    with patch.object(api, "_post", side_effect=[[], {}, {"maxResult": 0}]):
        assert api.check_sitting(DAY, strict=True) is False
    with patch.object(api, "_post", side_effect=[[], {"error": "busy"}]):
        with pytest.raises(api.IncompleteSittingError):
            api.check_sitting(DAY, strict=True)


@pytest.mark.parametrize("override", [
    {"reportId": "budget-998#"}, {"sittingDate": "5-3-2026"}, {"sittingDate": "n/a"},
])
def test_mismatched_topic_is_rejected(override):
    def post(endpoint, payload):
        if endpoint == "searchResult":
            return {"maxResult": 1, "0": HIT}
        return {"resultHTML": {**FULL, **override}}

    with patch.object(api, "_post", side_effect=post):
        with pytest.raises(api.IncompleteSittingError, match=DAY):
            api.fetch(DAY)


def test_wrong_date_on_search_result_is_rejected_before_fetching_body():
    with patch.object(api, "_post", return_value=[{**HIT, "maxResult": 1}]) as post:
        with pytest.raises(api.IncompleteSittingError, match=NEXT):
            api.fetch(NEXT)
        assert post.call_count == 1


@pytest.mark.parametrize("args", [("--date", DAY), ("--from", DAY, "--to", DAY)])
def test_empty_known_sitting_fails_and_remains_retryable(tmp_path, args):
    with patch.object(api, "_post", return_value=[]):
        with pytest.raises(SystemExit) as error:
            run(tmp_path, *args)
    assert error.value.code
    assert not (tmp_path / ".sgparl.json").exists()
    with patch.object(cli, "fetch", side_effect=fake_sitting):
        run(tmp_path, *args)
    assert pd.read_csv(tmp_path / "sittings.csv").date.tolist() == [DAY]


@pytest.mark.parametrize("args", [
    ("--date", "2012-03-05"), ("--from", "2012-08-13", "--to", "2012-09-10"),
])
def test_legacy_date_rejected_before_fetch_or_fresh_deletion(tmp_path, args, capsys):
    prior = tmp_path / "topics.csv"
    prior.write_text("old\n")
    with patch.object(cli, "fetch") as fetch, pytest.raises(SystemExit):
        run(tmp_path, *args, "--fresh")
    fetch.assert_not_called()
    assert "sgparl.pre2012" in capsys.readouterr().err
    assert prior.read_text() == "old\n"


def test_cannot_append_to_old_or_truncated_output(tmp_path):
    prior = tmp_path / "speeches.csv"
    prior.write_text("date,party,gender,is_appointment,is_chairing,is_noise\n")
    before = prior.read_bytes()
    with patch.object(cli, "fetch") as fetch, pytest.raises(SystemExit):
        run(tmp_path, "--date", DAY)
    fetch.assert_not_called()
    assert prior.read_bytes() == before
    with patch.object(cli, "fetch", side_effect=fake_sitting):
        run(tmp_path, "--date", DAY, "--with-events", "--fresh")
    prior.write_bytes(prior.read_bytes().splitlines(keepends=True)[0])
    with patch.object(cli, "fetch") as fetch, pytest.raises(SystemExit):
        run(tmp_path, "--date", DAY, "--with-events")
    fetch.assert_not_called()


def test_different_column_order_is_rejected_without_modifying_export(tmp_path):
    frames = {"sittings": pd.DataFrame({"date": [DAY]}),
              "speeches": pd.DataFrame({"date": [DAY], "party": ["WP"]})}
    cli.append_csv(frames, tmp_path, schema="test")
    before = {f.name: f.read_bytes() for f in tmp_path.iterdir()}
    next_frames = {k: v.assign(date=NEXT) for k, v in frames.items()}
    next_frames["speeches"] = next_frames["speeches"][["party", "date"]]
    with pytest.raises(ValueError, match="Column mismatch"):
        cli.append_csv(next_frames, tmp_path, schema="test")
    assert before == {f.name: f.read_bytes() for f in tmp_path.iterdir()}
    with pytest.raises(ValueError):
        cli._resume(tmp_path, frames, schema="other")


def test_manifest_failure_rolls_back_all_tables(tmp_path):
    frames = {"sittings": pd.DataFrame({"date": [DAY]}),
              "speeches": pd.DataFrame({"date": [DAY], "party": ["WP"]})}
    cli.append_csv(frames, tmp_path, schema="test")
    before = {f.name: f.read_bytes() for f in tmp_path.iterdir()}
    with patch.object(cli.os, "replace", side_effect=OSError("disk full")):
        with pytest.raises(OSError):
            cli.append_csv({k: v.assign(date=NEXT) for k, v in frames.items()},
                           tmp_path, schema="test")
    assert before == {f.name: f.read_bytes() for f in tmp_path.iterdir()}


def test_json_only_retry_skips_successful_day_and_finishes_both(tmp_path):
    args = ("--date", DAY, NEXT, "--format", "json")
    with patch.object(cli, "fetch", side_effect=[fake_sitting(DAY), api.IncompleteSittingError()]):
        with pytest.raises(SystemExit):
            run(tmp_path, *args)
    assert not list(tmp_path.glob("*.json"))
    with patch.object(cli, "fetch", side_effect=fake_sitting) as fetch:
        run(tmp_path, *args)
        run(tmp_path, *args)
    fetch.assert_called_once_with(NEXT)
    assert not list(tmp_path.glob("*.csv"))
    assert [r["date"] for r in json.loads((tmp_path / "speeches.json").read_text())] == [DAY, NEXT]


def test_roll_call_is_not_changed_by_written_answer():
    data = fake_sitting(DAY)
    data["attendanceList"] = [{"mpName": "Mr Pritam Singh", "attendance": False}]
    data["takesSectionVOList"][0]["sectionType"] = "WA"
    with patch.object(cli, "fetch", return_value=data):
        result = cli._process_one_date(DAY)
    assert result["attendance"].is_present.tolist() == [False]


def test_checkpoint_must_match_sitting_dates(tmp_path):
    frames = {"sittings": pd.DataFrame({"date": [DAY]})}
    cli.append_csv(frames, tmp_path, schema="test")
    # A same-length date edit can otherwise pass byte count and header checks.
    (tmp_path / "sittings.csv").write_text(f"date\n{NEXT}\n")
    with pytest.raises(ValueError, match="Inconsistent sitting dates"):
        cli._resume(tmp_path, frames, schema="test")
