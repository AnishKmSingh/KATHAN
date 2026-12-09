"""Unit tests for evidence parsing (no database)."""

from app.evidence.parsers import parse_rows, parse_timestamp


def test_timezone_aware_timestamps_are_kept() -> None:
    ts, warning = parse_timestamp("2026-03-15T00:07:22+05:30", "Asia/Kolkata")
    assert ts is not None and ts.utcoffset().total_seconds() == 19800  # type: ignore[union-attr]
    assert warning is None


def test_naive_timestamps_use_case_timezone_with_warning() -> None:
    ts, warning = parse_timestamp("2026-03-15 00:07:22", "Asia/Kolkata")
    assert ts is not None and ts.tzinfo is not None
    assert warning and "Asia/Kolkata" in warning


def test_call_rows_with_aliases_and_malformed_rows() -> None:
    rows = [
        {"Date": "2026-03-15", "Time": "00:07:22", "A_Party": "+91-90000-00001", "B_Party": "+91-90000-00002",
         "Call_Type": "MO", "Duration": "94"},
        {"Date": "", "Time": "", "A_Party": "x", "B_Party": "y", "Call_Type": "MT", "Duration": "1"},
    ]
    result = parse_rows(rows, "call", "Asia/Kolkata")
    assert len(result.records) == 1 and result.rejected == 1
    rec = result.records[0]
    assert rec.fields["direction"] == "outgoing"
    assert rec.fields["duration_seconds"] == 94
    assert rec.raw["A_Party"] == "+91-90000-00001"  # original row preserved


def test_gps_rows_without_coordinates_are_rejected() -> None:
    rows = [
        {"timestamp": "2026-03-14T23:48:12+05:30", "device_id": "D1", "lat": "12.95", "lon": "77.64"},
        {"timestamp": "2026-03-14T23:49:12+05:30", "device_id": "D1", "lat": "abc", "lon": ""},
    ]
    result = parse_rows(rows, "gps", "UTC")
    assert len(result.records) == 1 and result.rejected == 1
    assert result.records[0].fields["latitude"] == 12.95
