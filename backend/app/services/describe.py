"""Human-readable one-line descriptions of evidence records (shared by UI APIs and reports)."""

from app.models import EvidenceRecord

RECORD_TYPE_LABELS = {
    "location": "Location record",
    "call": "Call record",
    "sms": "SMS record",
    "wifi": "Wi-Fi record",
    "device_event": "Device activity record",
    "cctv": "CCTV metadata record",
    "other": "Record",
}


def describe_record(r: EvidenceRecord) -> str:
    if r.record_type == "location":
        where = r.location_label or f"{r.latitude:.5f}, {r.longitude:.5f}"
        acc = f" (±{r.accuracy_m:.0f} m)" if r.accuracy_m else ""
        return f"Device {r.device_id or '?'} located near {where}{acc}"
    if r.record_type in {"call", "sms"}:
        kind = "Call" if r.record_type == "call" else "SMS"
        direction = f"{r.direction.capitalize()} " if r.direction else ""
        dur = f", {r.duration_seconds} s" if r.duration_seconds is not None and r.record_type == "call" else ""
        return f"{direction}{kind.lower() if direction else kind} {r.phone_from or '?'} → {r.phone_to or '?'}{dur}"
    if r.record_type == "wifi":
        return f"Device {r.device_id or '?'} Wi-Fi {r.event or 'event'}: {r.location_label or '?'}"
    if r.record_type == "device_event":
        detail = f" — {r.description}" if r.description else ""
        return f"Device {r.device_id or '?'}: {r.event or 'event'}{detail}"
    if r.record_type == "cctv":
        where = f" at {r.location_label}" if r.location_label else ""
        return f"Camera {r.device_id or '?'}{where}: {r.description or r.event or 'observation'}"
    return r.description or r.event or "Record"
