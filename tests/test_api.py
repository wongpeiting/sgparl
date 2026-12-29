# tests/test_api.py
from unittest.mock import patch

import pytest

from sgparl import api
from sgparl.api import (
    fetch,
    check_sitting,
    _to_ddmmyyyy,
    _solr_daterange,
    _section_type,
    NoSittingError,
    IncompleteSittingError,
)


@pytest.fixture(autouse=True)
def no_delays(monkeypatch):
    monkeypatch.setattr(api.time, "sleep", lambda seconds: None)


class TestDateConversion:
    def test_converts_yyyy_mm_dd_to_dd_mm_yyyy(self):
        assert _to_ddmmyyyy("2024-05-07") == "07-05-2024"

    def test_converts_different_date(self):
        assert _to_ddmmyyyy("1955-04-22") == "22-04-1955"

    def test_solr_daterange_wraps_a_single_day(self):
        assert _solr_daterange("2020-01-06") == (
            "2020-01-06T00:00:00Z TO 2020-01-06T23:59:59Z"
        )


class TestSectionType:
    def test_maps_known_prefixes(self):
        assert _section_type("oral-answer-2101#") == "OA"
        assert _section_type("written-answer-5477#") == "WA"
        assert _section_type("written-answer-na-5494#") == "WANA"
        assert _section_type("bill-753#") == "BI"
        assert _section_type("bill-intro-367#") == "BI"

    def test_unknown_prefix_falls_back_to_os(self):
        assert _section_type("motion-1257#") == "OS"
        assert _section_type("matter-adj-2656#") == "OS"


def _fake_post(endpoint, payload):
    """Stand-in for api._post: one report, one speech."""
    if endpoint == "searchResult":
        return [{
            "reportId": "bill-1#",
            "maxResult": "1",
            "title": "Test Bill",
            "sittingDate": "7-5-2024",
        }]
    if endpoint == "getHansardTopic":
        return {"resultHTML": {
            "content": "<p><strong>Mr Test Speaker (Ang Mo Kio)</strong>: Hello world.</p>",
            "title": "Test Bill",
            "parlNo": "14", "sessionNo": "1", "volumeNo": "95", "sittingNo": "1",
            "sittingDate": "7-5-2024",
        }}
    return None


class TestFetch:
    @pytest.mark.parametrize("bills", [None, [], [{}], [{"bill": "   "}], [{"bill": "Public Bill"}]])
    def test_assents_are_structured_and_never_fabricate_debate(self, bills):
        def post(endpoint, payload):
            if endpoint == "searchResult":
                return [{"reportId": "atbp-07052024#", "maxResult": "2"}, {"reportId": "bill-1#"}]
            if payload["id"] == "atbp-07052024":
                return {"resultHTML": None, "resultData": {"atbpList": bills}}
            return _fake_post(endpoint, payload)

        with patch("sgparl.api._post", side_effect=post):
            if bills != [{"bill": "Public Bill"}]:
                with pytest.raises(IncompleteSittingError, match="atbp-07052024"):
                    fetch("2024-05-07")
            else:
                data = fetch("2024-05-07")
                assert data["a2bList"] == bills
                assert [t["reportId"] for t in data["takesSectionVOList"]] == ["bill-1"]

    def test_returns_old_shape_from_new_endpoints(self):
        with patch("sgparl.api._post", side_effect=_fake_post):
            result = fetch("2024-05-07")

        assert set(result) == {"metadata", "attendanceList", "takesSectionVOList"}
        assert result["metadata"]["parlimentNO"] == "14"
        assert result["metadata"]["sittingDate"] == "07-05-2024"
        # Attendance is not exposed by the sprs3 API -> empty, best-effort.
        assert result["attendanceList"] == []
        assert len(result["takesSectionVOList"]) == 1
        topic = result["takesSectionVOList"][0]
        assert topic["reportId"] == "bill-1"
        assert topic["sectionType"] == "BI"
        assert "<strong>" in topic["content"]

    def test_raises_no_sitting_when_no_reports(self):
        with patch("sgparl.api._post", return_value={}):
            try:
                fetch("2024-01-01")
                assert False, "Should have raised NoSittingError"
            except NoSittingError:
                pass


class TestCheckSitting:
    def test_true_when_reports_exist(self):
        with patch("sgparl.api._post", side_effect=_fake_post):
            assert check_sitting("2024-05-07") is True

    def test_false_on_error(self):
        with patch("sgparl.api._post", side_effect=RuntimeError("boom")):
            assert check_sitting("2024-05-07") is False


class TestIncompleteSitting:
    @pytest.mark.parametrize("bad_search", [
        None, {"error": "unavailable"}, [{"reportId": "budget-1#"}],
        [{"reportId": "budget-1#", "maxResult": "unavailable"}],
    ])
    def test_missing_or_unusable_total_is_retryable(self, bad_search):
        with patch("sgparl.api._post", return_value=bad_search):
            with pytest.raises(IncompleteSittingError, match="2024-05-07"):
                fetch("2024-05-07")

    def test_failed_probes_do_not_mean_no_sitting(self):
        with patch("sgparl.api._post", side_effect=TimeoutError("unavailable")):
            with pytest.raises(IncompleteSittingError):
                fetch("2024-05-07")

    @pytest.mark.parametrize("empty", [[], {}, {"maxResult": "0"}])
    def test_confirmed_empty_search_is_no_sitting(self, empty):
        with patch("sgparl.api._post", return_value=empty):
            with pytest.raises(NoSittingError):
                fetch("2024-05-07")

    def test_largest_total_remains_binding_after_repeated_duplicates(self, monkeypatch):
        monkeypatch.setattr(api, "NO_GAIN_LIMIT", 1)
        probes = iter([1, 2, 1])

        def post(endpoint, payload):
            return [{"reportId": "budget-1#", "maxResult": next(probes, 1)}]

        with patch("sgparl.api._post", side_effect=post), patch("sgparl.api._fetch_topic") as topic:
            with pytest.raises(IncompleteSittingError, match="1 of 2"):
                fetch("2024-05-07")
            topic.assert_not_called()

    def test_positive_total_without_rows_is_not_no_sitting(self):
        with patch("sgparl.api._post", return_value={"maxResult": "2"}):
            with pytest.raises(IncompleteSittingError, match="0 of 2"):
                fetch("2024-05-07")

    def test_retry_recovers_a_page_and_keeps_canonical_ids(self, monkeypatch):
        monkeypatch.setattr(api, "PAGE_SIZE", 1)
        attempts = 0

        def post(endpoint, payload):
            nonlocal attempts
            if endpoint == "getHansardTopic":
                return _fake_post(endpoint, payload)
            if payload["startIndex"] == "1":
                attempts += 1
                if attempts == 1:
                    raise TimeoutError("missing page")
                return {"0": {"reportId": "bill-1", "maxResult": 2}}
            return {"maxResult": "2", "0": {"reportId": "bill-2#"}}

        with patch("sgparl.api._post", side_effect=post):
            result = fetch("2024-05-07")
        assert attempts == 2
        assert [r["reportId"] for r in result["takesSectionVOList"]] == ["bill-1", "bill-2"]

    def test_union_can_exceed_reported_total(self):
        ids = iter(["bill-2#", "bill-1#", "bill-1"])

        def post(endpoint, payload):
            if endpoint == "searchResult":
                return [{"reportId": next(ids), "maxResult": 1}]
            return _fake_post(endpoint, payload)

        with patch("sgparl.api._post", side_effect=post):
            assert len(fetch("2024-05-07")["takesSectionVOList"]) == 2

    @pytest.mark.parametrize("workers", [1, 2])
    @pytest.mark.parametrize("bad_topic", [
        None, {}, {"resultHTML": {}}, {"resultHTML": []},
        {"resultHTML": {"title": "Budget", "content": None}},
        {"resultHTML": {"content": "  "}},
        {"resultHTML": {"content": "<p>&nbsp;<br></p>"}},
        TimeoutError("download failed"),
    ])
    def test_failed_topic_never_uses_search_snippet(self, monkeypatch, workers, bad_topic):
        monkeypatch.setattr(api, "WORKERS", workers)

        def post(endpoint, payload):
            if endpoint == "searchResult":
                return [
                    {"reportId": "bill-1#", "maxResult": 2},
                    {"reportId": "budget-2#", "content": "truncated search text"},
                ]
            if payload["id"] == "budget-2":
                if isinstance(bad_topic, Exception):
                    raise bad_topic
                return bad_topic
            return _fake_post(endpoint, payload)

        with patch("sgparl.api._post", side_effect=post):
            with pytest.raises(IncompleteSittingError, match="budget-2"):
                fetch("2024-05-07")
