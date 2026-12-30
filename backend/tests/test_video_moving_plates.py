"""Moving-vehicle number plates: combining readings from several frames, character by character.

Pure Python (no OpenCV, no model): the rules that decide what KATHAN reports for a plate.
"""

import pytest

from app.services.video_targets import match_label
from app.video import plates
from app.video.segments import Box


def _read(raw: str, frame: int, ocr: float = 0.9, det: float = 0.8) -> plates.Read:
    return plates.Read(raw, ocr, det, frame=frame)


def test_a_plate_no_single_frame_read_correctly_is_recovered_from_characters_agreed_across_frames() -> None:
    # Motion blur spoils a different character in each frame. No frame is right on its own.
    reads = [_read("MH12AB1284", 1), _read("MH12AD1234", 2), _read("MH17AB1234", 3)]
    assert all(r.raw != "MH12AB1234" for r in reads)
    c = plates.consensus(reads)
    assert c.text == "MH12AB1234" and c.recovered and c.status == "read"
    assert c.fusion.frames == 3 and c.fusion.masked == "MH12AB1234"
    assert c.support == 0  # honest: no frame read the whole number
    assert c.evidence == "possible"  # every character agreed, but never in one full frame: not "high"


def test_three_frames_reading_the_same_plate_are_a_high_confidence_candidate() -> None:
    c = plates.consensus([_read("MH12AB1234", f) for f in (1, 2, 3)] + [_read("MH12AB1Z34", 4)])
    assert c.text == "MH12AB1234" and c.evidence == "high" and c.status == "read" and not c.recovered
    assert c.fusion.frames == 4 and c.fusion.agreement == 1.0


def test_a_character_seen_in_only_one_frame_is_not_filled_in() -> None:
    # Two frames: they agree everywhere except one position. That position stays unknown.
    c = plates.consensus([_read("MH12AB1234", 1), _read("MH12AB1834", 2)])
    assert c.fusion.masked == "MH12AB1?34" and c.fusion.text is None
    assert c.evidence == "uncertain" and c.status == "uncertain"
    assert plates.match("MH12AB1234", c.fusion.masked).kind == "close"  # never "exact" with an unknown character


def test_contradictory_frames_are_not_forced_into_a_reading() -> None:
    # Two different vehicles merged into one track (or two equally strong readings): no agreement.
    reads = [_read("MH12AB1234", 1), _read("MH12AB1234", 2), _read("KA05CD9876", 3), _read("KA05CD9876", 4)]
    c = plates.consensus(reads)
    assert c.fusion.text is None and c.evidence == "uncertain" and c.status == "uncertain"
    assert "?" in c.fusion.masked


def test_no_valid_reading_is_insufficient_evidence() -> None:
    c = plates.consensus([_read("H12", 1), _read("", 2)])
    assert c.text is None and c.evidence == "insufficient" and c.status == "partial" and c.partial == "H12"
    assert plates.consensus([]).evidence == "insufficient"


def test_one_frame_votes_once_even_with_two_plates_read_in_it() -> None:
    # A neighbouring vehicle's plate inside the same crop must not double the vote of that frame.
    reads = [_read("MH12AB1234", 1, 0.95), _read("MH12AB1234", 1, 0.5), _read("MH12AB1234", 2)]
    assert plates.fuse(reads).frames == 2


def test_one_clean_frame_is_only_a_possible_match() -> None:
    c = plates.consensus([_read("MH12AB1234", 1, ocr=0.95)])
    assert c.status == "read" and c.evidence == "possible"


def test_readings_with_a_missed_character_count_as_dissent() -> None:
    reads = [_read("MH12AB1234", f) for f in (1, 2, 3)] + [_read("MH12A1234", 4), _read("MH12A1234", 5)]
    f = plates.fuse(reads)
    assert f.layout == plates.layout("MH12AB1234") and f.dissent > plates.HIGH_MAX_DISSENT
    assert f.evidence == "possible"  # all characters agree, but too many frames saw a different layout


@pytest.mark.parametrize(("kind", "evidence", "status", "label"), [
    ("exact", "high", "read", "High-confidence candidate"),
    ("exact", "possible", "read", "Possible match"),
    ("close", "high", "read", "Possible match"),
    ("close", "uncertain", "uncertain", "Uncertain reading"),
    ("partial", None, "partial", "Uncertain reading"),
    ("exact", None, "read", "Possible match"),  # older analyses are never called high-confidence
    (None, "high", "read", None),
])
def test_match_labels(kind: str | None, evidence: str | None, status: str, label: str | None) -> None:
    assert match_label(kind, evidence, status) == label


def test_frames_between_analysed_frames_get_an_interpolated_box_and_edge_boxes_rank_lower() -> None:
    pytest.importorskip("cv2")
    from app.video.pipeline import _interpolate, sample_score

    a = Box(7, 10, 0.4, "car", 0.8, (100, 100, 200, 160))
    b = Box(7, 15, 0.6, "car", 0.6, (200, 120, 300, 180))
    mid = _interpolate(a, b, 12, 0.48)
    assert mid.box == pytest.approx((140, 108, 240, 168)) and mid.frame_number == 12 and mid.confidence == 0.6
    inside = Box(1, 0, 0.0, "car", 0.8, (100, 100, 300, 200))
    cut = Box(1, 0, 0.0, "car", 0.8, (0, 100, 200, 200))
    assert sample_score(cut, 1000 * 1000, 1000, 1000) == pytest.approx(sample_score(inside, 1000 * 1000, 1000, 1000) / 2)


# ---- through the API ------------------------------------------------------------------------

from fastapi.testclient import TestClient  # noqa: E402

from tests.test_video_intelligence import _case, _member, _session  # noqa: E402
from tests.test_video_targets import _analysed, _recognised  # noqa: E402


def test_moving_vehicle_search_labels_evidence_and_lists_each_frames_reading(client: TestClient) -> None:
    from app.models import VideoPlateRead
    from app.services import storage

    case_id = _case(client)
    a = _analysed(client, case_id)
    ids = _recognised(a["job_id"], {
        # Read in full across four frames.
        1: {"plate_status": "read", "plate_text": "TN58AP5280", "plate_support": 3, "plate_reads": 4, "plate_evidence": "high",
            "plate_masked": "TN58AP5280", "plate_frames": 4, "plate_frames_with_plate": 4, "plate_agreement": 0.9},
        # A fast car: one character never agreed across frames.
        2: {"plate_status": "uncertain", "plate_text": "TN58AP5780", "plate_support": 1, "plate_reads": 2, "plate_evidence": "uncertain",
            "plate_masked": "TN58AP5?80", "plate_frames": 2, "plate_frames_with_plate": 2, "plate_agreement": 0.5},
        # Plate seen, nothing legible.
        3: {"plate_status": "none", "plate_reads": 1, "plate_evidence": "insufficient", "plate_frames": 0, "plate_frames_with_plate": 0},
    })
    viewer = _member(client, case_id, "V-9", "viewer")
    res = viewer.post(f"/api/video/cases/{case_id}/plate-search", json={"registration": "TN 58 AP 5280"}).json()
    found = {m["appearance"]["id"]: m for m in res["matches"]}
    assert found[ids[1]]["plate_match"] == "exact" and found[ids[1]]["match_label"] == "High-confidence candidate"
    assert found[ids[2]]["plate_match"] == "close" and found[ids[2]]["match_label"] == "Uncertain reading"
    assert "could not be read consistently" in found[ids[2]]["plate_detail"]
    assert ids[3] not in found and res["insufficient_evidence"] == 1
    assert found[ids[1]]["appearance"]["plate_evidence_label"] == "High-confidence candidate"

    # Each frame's observation, with its own plate image, for case members only.
    rel = f"cases/{case_id}/video/{a['job_id']}/00001_plate_00.jpg"
    storage.save_bytes(b"\xff\xd8frame", rel)
    with _session() as db:
        db.add(VideoPlateRead(job_id=a["job_id"], appearance_id=ids[1], frame_number=12, seconds=0.48, raw="TN58AP528O", text="TN58AP5280",
                              corrections=1, ocr_confidence=0.8, detector_confidence=0.7, sharpness=210.0, quality=0.5, variant="plain",
                              used=True, crop_path=rel))
        db.commit()
    reads = viewer.get(f"/api/video/appearances/{ids[1]}/plate-reads").json()
    assert [(r["frame_number"], r["text"], r["used"], r["has_crop"]) for r in reads] == [(12, "TN58AP5280", True, True)]
    assert viewer.get(f"/api/video/plate-reads/{reads[0]['id']}/image").content == b"\xff\xd8frame"
    outsider = _member(client, _case(client, "KTH-OTHER"), "O-1", "viewer")
    assert outsider.get(f"/api/video/plate-reads/{reads[0]['id']}/image").status_code == 404


def test_a_plate_cut_off_at_the_image_edge_is_never_more_than_uncertain() -> None:
    # Every frame loses the same characters off the edge, so the frames agree on a shorter, wrong number.
    reads = [plates.Read("TN190083", 0.95, 0.8, frame=f, cut=True) for f in (1, 2, 3)]
    c = plates.consensus(reads)
    assert c.text == "TN190083" and c.evidence == "uncertain" and c.status == "uncertain"
    assert match_label("exact", c.evidence, c.status) == "Uncertain reading"
    # One frame where the whole plate is inside the picture is enough to lift the cap.
    assert plates.fuse(reads + [plates.Read("TN190083", 0.95, 0.8, frame=4)]).evidence == "high"


def test_the_test_only_chinese_format_is_off_unless_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    # KATHAN reads Indian plates. The Chinese format exists only to measure on the LSV-LP video dataset.
    assert plates.PLATE_FORMAT == "india" and plates.parse("陕A·8X88R") is None
    monkeypatch.setattr(plates, "PLATE_FORMAT", "cn")
    assert plates.parse("陕A·8X88R").text == "A8X88R" and plates.parse("京N82X2O").corrections == 1
    assert plates.parse("MH12AB1234") is None or plates.parse("MH12AB1234").format == "cn"
