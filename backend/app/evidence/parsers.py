"""Parse structured evidence files into normalised records.

* The original file is read, never modified.
* Every record keeps its original row (`raw`) and 1-based row number.
* Column names are matched against common aliases per evidence category.
* Timestamps without a timezone are interpreted in the case timezone and the
  record carries a warning saying so.
* Malformed rows are skipped and counted, never silently "fixed".
"""

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from app.core.timeutil import get_zone

CATEGORY_RECORD_TYPE = {
    "gps": "location",
    "call": "call",
    "wifi": "wifi",
    "device": "device_event",
    "cctv": "cctv",
    "other": "other",
}

ALIASES: dict[str, list[str]] = {
    "timestamp": ["timestamp", "datetime", "date_time", "event_time", "time_stamp", "recorded_at", "start_time",
                  "call_start", "start", "time_utc", "time"],
    "date": ["date", "call_date", "event_date", "recording_date"],
    "device_id": ["device_id", "device", "imei", "handset_id", "device_identifier", "msisdn_device"],
    "latitude": ["latitude", "lat"],
    "longitude": ["longitude", "lon", "lng", "long"],
    "accuracy_m": ["accuracy_m", "accuracy", "horizontal_accuracy", "accuracy_meters"],
    "location_label": ["location_label", "location", "place", "address", "camera_location", "area", "cell_location"],
    "phone_from": ["caller", "from", "from_number", "a_party", "calling_number", "originating_number", "source_number"],
    "phone_to": ["callee", "to", "to_number", "b_party", "called_number", "destination_number", "dest_number"],
    "direction": ["direction", "call_direction", "call_type"],
    "duration_seconds": ["duration_seconds", "duration_s", "duration", "call_duration"],
    "kind": ["record_type", "service", "type", "event_type"],
    "event": ["event", "action", "activity", "detection", "connection_event"],
    "description": ["description", "event_description", "detail", "details", "notes", "remarks", "summary"],
    "ssid": ["ssid", "network_name", "wifi_ssid"],
    "bssid": ["bssid", "mac", "access_point"],
    "camera_id": ["camera_id", "camera", "cam_id"],
}

_TS_FORMATS = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d-%m-%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"]


@dataclass
class ParsedRecord:
    row_index: int
    record_type: str
    timestamp: datetime
    timestamp_text: str
    raw: dict[str, Any]
    fields: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass
class ParseResult:
    records: list[ParsedRecord]
    rejected: int
    notes: list[str]
    columns: list[str]


class EvidenceParseError(Exception):
    pass


def _norm_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(key).strip().lower()).strip("_")


def _pick(row: dict[str, Any], name: str) -> Any:
    for alias in ALIASES[name]:
        if alias in row and row[alias] not in (None, "", "nan"):
            return row[alias]
    return None


def parse_timestamp(value: Any, tz_name: str) -> tuple[datetime | None, str | None]:
    """Return (aware datetime, warning). Naive values are read in the case timezone."""
    if value is None:
        return None, None
    text = str(value).strip()
    if not text:
        return None, None
    parsed: datetime | None = None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        for fmt in _TS_FORMATS:
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
    if parsed is None:
        try:
            ts = pd.to_datetime(text, errors="raise")
            parsed = ts.to_pydatetime()
        except (ValueError, TypeError, OverflowError):
            return None, None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=get_zone(tz_name)), f"No timezone in source; interpreted as {tz_name} (case timezone)."
    return parsed, None


def _to_float(value: Any) -> float | None:
    try:
        f = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return f if f == f else None  # NaN check


def _to_int(value: Any) -> int | None:
    f = _to_float(value)
    return int(f) if f is not None else None


def load_rows(path: Path, file_type: str) -> list[dict[str, Any]]:
    if file_type == "csv":
        try:
            frame = pd.read_csv(path, dtype=str, keep_default_na=False, skipinitialspace=True)
        except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as exc:
            raise EvidenceParseError(f"Could not read CSV: {exc}") from exc
        return [{str(k): (v.strip() if isinstance(v, str) else v) for k, v in r.items()} for r in frame.to_dict("records")]
    if file_type == "json":
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise EvidenceParseError(f"Could not read JSON: {exc}") from exc
        if isinstance(data, dict):
            data = next((v for v in data.values() if isinstance(v, list)), None)
        if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
            raise EvidenceParseError("JSON must be a list of objects (or an object containing such a list).")
        return data
    raise EvidenceParseError(f"Structured parsing is not available for .{file_type} files.")


def parse_rows(rows: list[dict[str, Any]], category: str, tz_name: str) -> ParseResult:
    records: list[ParsedRecord] = []
    rejected = 0
    notes: list[str] = []
    columns = list(rows[0].keys()) if rows else []
    base_type = CATEGORY_RECORD_TYPE.get(category, "other")

    for index, original in enumerate(rows, start=1):
        row = {_norm_key(k): v for k, v in original.items()}
        ts_value = _pick(row, "timestamp")
        date_value = _pick(row, "date")
        if ts_value and date_value and re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", str(ts_value).strip()):
            ts_value = f"{date_value} {ts_value}"
        elif ts_value is None and date_value:
            ts_value = date_value
        timestamp, tz_warning = parse_timestamp(ts_value, tz_name)
        if timestamp is None:
            rejected += 1
            if len(notes) < 8:
                notes.append(f"Row {index}: missing or unreadable timestamp ({ts_value!r}) — row skipped.")
            continue

        warnings: list[str] = [tz_warning] if tz_warning else []
        f: dict[str, Any] = {"device_id": _pick(row, "device_id")}
        record_type = base_type

        if category in {"gps", "cctv", "other"}:
            lat, lon = _to_float(_pick(row, "latitude")), _to_float(_pick(row, "longitude"))
            if (lat is None) != (lon is None) or (lat is not None and not (-90 <= lat <= 90 and -180 <= lon <= 180)):  # type: ignore[operator]
                warnings.append("Invalid coordinates ignored.")
                lat = lon = None
            if category == "gps" and lat is None:
                rejected += 1
                if len(notes) < 8:
                    notes.append(f"Row {index}: GPS record without valid coordinates — row skipped.")
                continue
            f.update(latitude=lat, longitude=lon, accuracy_m=_to_float(_pick(row, "accuracy_m")))
            f["location_label"] = _pick(row, "location_label")
        if category == "call":
            kind = str(_pick(row, "kind") or "voice").lower()
            record_type = "sms" if "sms" in kind or "text" in kind else "call"
            direction = str(_pick(row, "direction") or "").lower()
            direction = {"mo": "outgoing", "mt": "incoming", "out": "outgoing", "in": "incoming"}.get(direction, direction)
            f.update(
                phone_from=_pick(row, "phone_from"),
                phone_to=_pick(row, "phone_to"),
                direction=direction or None,
                duration_seconds=_to_int(_pick(row, "duration_seconds")),
                location_label=_pick(row, "location_label"),
            )
            if not f["phone_from"] or not f["phone_to"]:
                warnings.append("Caller or callee number missing.")
        if category == "wifi":
            ssid, bssid = _pick(row, "ssid"), _pick(row, "bssid")
            f["event"] = str(_pick(row, "event") or "connected").lower()
            f["location_label"] = ssid
            f["description"] = f"SSID {ssid}" + (f" (BSSID {bssid})" if bssid else "")
        if category == "device":
            f["event"] = str(_pick(row, "event") or "unknown").lower()
            f["description"] = _pick(row, "description")
        if category == "cctv":
            camera = _pick(row, "camera_id")
            f["event"] = str(_pick(row, "event") or "observation").lower()
            f["description"] = _pick(row, "description")
            f["device_id"] = camera or f["device_id"]
        if category == "other":
            f["event"] = _pick(row, "event")
            f["description"] = _pick(row, "description")

        records.append(
            ParsedRecord(
                row_index=index,
                record_type=record_type,
                timestamp=timestamp,
                timestamp_text=str(ts_value),
                raw={str(k): v for k, v in original.items()},
                fields=f,
                warnings=warnings,
            )
        )
    if rows and not records:
        notes.append(f"No usable rows. Columns found: {', '.join(columns)}.")
    return ParseResult(records=records, rejected=rejected, notes=notes, columns=columns)
