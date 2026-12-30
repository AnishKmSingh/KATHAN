"""Stage 2: number plates, appearance fingerprints and target search.

Runs without OpenCV or a model: recognition results are written to the database the way the worker
writes them. tests/test_video_pipeline.py runs the real plate reader and embedder on real images.
"""

import io

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from app.video import plates
from app.video.segments import Box, SegmentBuilder
from tests.test_video_intelligence import _case, _finish, _member, _session, _video


def _png(colour: str = "white") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), colour).save(buf, format="PNG")
    return buf.getvalue()


def _analysed(client: TestClient, case_id: str, name: str = "gate.mp4", recognition: bool = True, **form: str) -> dict:
    video = _video(client, case_id, name, **form).json()
    job = client.post(f"/api/video/videos/{video['id']}/analyse").json()
    _finish(job["id"], [(1, "car", 10, 20, 0.9), (2, "car", 30, 40, 0.8), (3, "truck", 50, 60, 0.7), (4, "car", 70, 80, 0.6), (5, "person", 5, 9, 0.9)])
    from app.models import VideoJob

    with _session() as db:
        job_row = db.get(VideoJob, job["id"])
        job_row.settings = {**job_row.settings, "recognition": {"plates": True} if recognition else None}
        db.commit()
    return {"video": video, "job_id": job["id"]}


def _recognised(job_id: str, plates_by_track: dict[int, dict], vectors: dict[int, list[float]] | None = None, colours: dict[int, str] | None = None) -> dict[int, str]:
    """Write plate consensus, fingerprints and colour the way the worker does; returns track -> appearance id."""
    from app.models import VideoAppearance, VideoEmbedding

    with _session() as db:
        rows = {a.track_id: a for a in db.scalars(select(VideoAppearance).where(VideoAppearance.job_id == job_id))}
        for track, fields in plates_by_track.items():
            for k, v in fields.items():
                setattr(rows[track], k, v)
        for track, vec in (vectors or {}).items():
            v = np.asarray(vec, dtype=np.float32)
            v /= np.linalg.norm(v)
            db.add(VideoEmbedding(job_id=job_id, appearance_id=rows[track].id, model="dinov2_vits14", frame_number=1, seconds=1.0, vector=v.tobytes()))
        for track, colour in (colours or {}).items():
            rows[track].colour, rows[track].colour_share = colour, 0.6
        db.commit()
        return {t: a.id for t, a in rows.items()}


def _ready_reference(target_id: str, vec: list[float], colour: str | None = None) -> None:
    from app.models import VideoTarget

    v = np.asarray(vec, dtype=np.float32)
    v /= np.linalg.norm(v)
    with _session() as db:
        t = db.get(VideoTarget, target_id)
        t.reference_status, t.reference_vector, t.reference_model, t.reference_colour = "ready", v.tobytes(), "dinov2_vits14", colour
        db.commit()


# ---- plate text -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected", "corrections"),
    [
        ("DL 8C AF 1234", "DL8CAF1234", 0),
        ("KL.49.8262", "KL498262", 0),  # old format: no series letters
        ("KL07INDBX7197", "KL07BX7197", 0),  # the IND mark between the parts
        ("RUP84AE6664INDAA2013376292", "UP84AE6664", 0),  # neighbouring text around the plate
        ("DL3CD.1210SUZUKI", "DL3CD1210", 0),
        ("MH 12 AB 12S4", "MH12AB1254", 1),  # S where a digit must be
        ("6J010Y6855", "GJ01OY6855", 2),  # 6 where a letter must be, 0 where a letter must be
        ("22 BH 1234 AA", "22BH1234AA", 0),  # Bharat series
        ("STOP", None, None),
        ("XX12AB1234", None, None),  # not a state code
    ],
)
def test_ocr_text_is_cleaned_into_indian_registration_numbers(raw: str, expected: str | None, corrections: int | None) -> None:
    p = plates.parse(raw)
    assert (p.text if p else None) == expected
    if p:
        assert p.corrections == corrections and p.raw == raw


def test_a_plate_needing_many_corrections_is_not_accepted() -> None:
    assert plates.parse("0L8CAF12S4", max_corrections=2) is None or plates.parse("0L8CAF12S4").corrections <= 2
    assert plates.parse("O1B0AF125A") is None


def test_reads_from_several_frames_are_combined() -> None:
    reads = [plates.Read("DL 8C AF 1234", 0.95, 0.8), plates.Read("DL8CAF1Z34", 0.7, 0.6), plates.Read("DL8CAF1284", 0.5, 0.5)]
    c = plates.consensus(reads)
    assert c.text == "DL8CAF1234" and c.support == 2 and c.reads == 3 and c.status == "read"
    assert c.alternatives == ["DL8CAF1284"]
    one_weak = plates.consensus([plates.Read("DL8CAF1Z34", 0.7, 0.6)])
    assert one_weak.status == "uncertain"  # one read, needing a correction
    fragments = plates.consensus([plates.Read("F1234", 0.9, 0.9), plates.Read("", 0.0, 0.5)])
    assert fragments.text is None and fragments.partial == "F1234" and fragments.status == "partial"
    assert plates.consensus([]).status == "none"


def test_target_registration_matching_keeps_exact_close_and_partial_apart() -> None:
    assert plates.match("DL8CAF1234", "DL8CAF1234").kind == "exact"
    assert plates.match("dl 8c af-1234", "DL8CAF1234").kind == "exact"
    assert plates.match("DL8CAF1234", "DL8CAF1234", uncertain=True).kind == "close"  # weak reading: never "exact"
    assert plates.match("DL8CAF12??", "DL8CAF1234").kind == "close"  # unknown characters: never "exact"
    assert plates.match("DL8CAF1234", "DL8CAF1Z34").kind == "close"  # Z / 2 confusion
    assert plates.match("GJ01DY6855", "GJ01OY6855").kind == "close"
    assert plates.match("DL8CAF1234", "MH12AB1234") is None  # a different plate, even with the same last digits
    assert plates.match("DL8CAF1234", None, "F1234").kind == "partial"
    assert plates.match("DL8CAF1234", None, "XY") is None
    assert plates.match("DL8", "DL8CAF1234") is None  # too little to compare
    assert plates.distance("B8", "88") == 0.5 and plates.distance("AB", "AC") == 1.0


# ---- segments hand over finished tracks ---------------------------------------------------


def test_finished_tracks_are_handed_over_once_and_brief_ones_are_skipped() -> None:
    b = SegmentBuilder(gap_seconds=2.0, frame_area=100 * 100)
    b.add(Box(1, 0, 0.0, "car", 0.9, (0, 0, 10, 10)))
    b.add(Box(1, 5, 1.0, "car", 0.9, (0, 0, 10, 10)))
    b.add(Box(2, 5, 1.0, "car", 0.2, (0, 0, 10, 10)))  # seen once, low confidence: will be dropped
    assert b.ready(2.5) == []
    done = b.ready(3.5)
    assert {s.track_id for s in done} == {1, 2} and b.ready(9.0) == []
    assert [SegmentBuilder.keeps(s) for s in sorted(done, key=lambda s: s.track_id)] == [True, False]
    b.add(Box(1, 50, 10.0, "car", 0.9, (0, 0, 10, 10)))  # the same track comes back: a new appearance
    assert [s.track_id for s in b.pending()] == [1]


def test_only_the_best_samples_of_a_track_are_kept() -> None:
    b = SegmentBuilder(gap_seconds=2.0, frame_area=1.0)
    seg, _ = b.add(Box(1, 0, 0.0, "car", 0.9, (0, 0, 10, 10)))
    for score in (0.1, 0.5, 0.3, 0.9, 0.2):
        if seg.wants_sample(score, keep=3):
            seg.add_sample(score, score, 0, f"crop{score}", keep=3)
    assert [s[0] for s in seg.samples] == [0.9, 0.5, 0.3]
    assert not seg.wants_sample(0.25, keep=3) and not seg.wants_sample(1.0, keep=0)


# ---- targets ----------------------------------------------------------------------------


def test_creating_a_target_needs_a_photo_or_a_registration_and_the_right_role(client: TestClient) -> None:
    case_id = _case(client)
    url = f"/api/video/cases/{case_id}/targets"
    assert "photograph, a registration number, or both" in client.post(url, data={"title": "Car"}).text
    assert "available for vehicles" in client.post(url, data={"title": "Him", "kind": "person", "registration": "DL8CAF1234"}).text
    assert "at least 4 characters" in client.post(url, data={"title": "Car", "registration": "DL"}).text
    assert "authorised" in client.post(url, data={"title": "Car"}, files={"photo": ("car.png", _png(), "image/png")}).text
    assert client.post(url, data={"title": "Car", "colour": "purple", "registration": "DL8CAF1234"}).status_code == 422

    viewer = _member(client, case_id, "V-9", "viewer")
    assert viewer.post(url, data={"title": "Car", "registration": "DL8CAF1234"}).status_code == 403
    r = client.post(url, data={"title": "Stolen Swift", "registration": "dl 8c af-1234", "colour": "White", "make_model": "Maruti Swift",
                               "permission_confirmed": "true"}, files={"photo": ("car.png", _png(), "image/png")})
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["registration"] == "DL8CAF1234" and t["registration_display"] == "DL 8 CAF 1234" and t["colour"] == "white"
    assert t["reference_status"] == "pending" and t["has_reference"] and t["reference_sha256"]
    assert [x["id"] for x in viewer.get(url).json()] == [t["id"]]
    # The photograph is a cleaned JPEG copy, served only to case members.
    img = viewer.get(f"/api/video/targets/{t['id']}/image")
    assert img.status_code == 200 and img.content[:2] == b"\xff\xd8" and "no-store" in img.headers["cache-control"]
    from tests.test_case_access import _investigator

    assert _investigator("OUT-1").get(f"/api/video/targets/{t['id']}/image").status_code == 404


def test_registration_matches_are_separate_from_visual_matches(client: TestClient) -> None:
    case_id = _case(client)
    first = _analysed(client, case_id, "gate.mp4", camera_id="CAM-01")
    second = _analysed(client, case_id, "road.mp4", camera_id="CAM-02")
    ids1 = _recognised(
        first["job_id"],
        {1: {"plate_status": "read", "plate_text": "DL8CAF1234", "plate_support": 4, "plate_reads": 5, "plate_confidence": 0.93},
         2: {"plate_status": "read", "plate_text": "DL8CAF1Z34", "plate_support": 2, "plate_reads": 2},
         3: {"plate_status": "partial", "plate_partial": "AF1234"},
         4: {"plate_status": "read", "plate_text": "MH12AB1234", "plate_support": 3, "plate_reads": 3}},
        vectors={1: [1, 0.1, 0], 2: [0.2, 1, 0], 3: [0, 0, 1], 4: [0.9, 0.3, 0.1]},
        colours={1: "white", 2: "white", 4: "red"},
    )
    ids2 = _recognised(second["job_id"], {1: {"plate_status": "uncertain", "plate_text": "DL8CAF1234", "plate_support": 1, "plate_reads": 1}},
                       vectors={1: [1, 0, 0]})
    t = client.post(f"/api/video/cases/{case_id}/targets", data={"title": "Stolen Swift", "registration": "DL8CAF1234", "colour": "white"}).json()
    _ready_reference(t["id"], [1, 0, 0])

    r = client.post(f"/api/video/targets/{t['id']}/search", json={})
    assert r.status_code == 200, r.text
    res = r.json()
    reg = [(m["appearance"]["id"], m["plate_match"]) for m in res["registration_matches"]]
    assert reg[0] == (ids1[1], "exact")
    assert set(reg[1:]) == {(ids1[2], "close"), (ids2[1], "close"), (ids1[3], "partial")}  # the uncertain read is never exact
    assert ids1[4] not in dict(reg)  # MH12AB1234: a different plate
    exact = res["registration_matches"][0]
    assert exact["video"]["camera_id"] == "CAM-01" and exact["appearance"]["plate_text"] == "DL8CAF1234"
    assert exact["similarity"] is not None and exact["colour_agrees"] is True

    vis = res["visual_matches"]
    sims = [m["similarity"] for m in vis]
    assert sims == sorted(sims, reverse=True) and vis[0]["similarity"] == pytest.approx(1.0, abs=1e-4)
    assert {m["appearance"]["id"] for m in vis} >= {ids1[1], ids2[1], ids1[4]}
    assert all(m["appearance"]["category"] == "vehicle" for m in vis)  # people are not compared with a vehicle
    red = next(m for m in vis if m["appearance"]["id"] == ids1[4])
    assert red["colour_agrees"] is False and red["plate_match"] is None and red["similarity_band"] in ("high", "medium", "low")
    assert res["vehicles_compared"] == 8 and res["confirmed"] == []

    only_second = client.post(f"/api/video/targets/{t['id']}/search", json={"video_ids": [second["video"]["id"]]}).json()
    assert [m["appearance"]["id"] for m in only_second["registration_matches"]] == [ids2[1]]


def test_old_analyses_and_unreadable_plates_are_explained(client: TestClient) -> None:
    case_id = _case(client)
    _analysed(client, case_id, "old.mp4", recognition=False)
    _video(client, case_id, "new.mp4")
    t = client.post(f"/api/video/cases/{case_id}/targets", data={"title": "Car", "registration": "KA01AB1234"}).json()
    res = client.post(f"/api/video/targets/{t['id']}/search").json()
    notes = " ".join(res["notes"])
    assert "not been analysed" in notes and "Analyse them again" in notes and "No number plate could be read" in notes
    assert "No reference photograph" in notes
    assert res["registration_matches"] == [] and res["visual_matches"] == []


def test_a_pending_reference_photo_is_waited_for(client: TestClient) -> None:
    case_id = _case(client)
    t = client.post(f"/api/video/cases/{case_id}/targets", data={"title": "Car", "permission_confirmed": "true"},
                    files={"photo": ("car.png", _png(), "image/png")}).json()
    r = client.post(f"/api/video/targets/{t['id']}/search")
    assert r.status_code == 422 and "still being analysed" in r.text


def test_investigators_confirm_or_reject_each_possible_match(client: TestClient) -> None:
    case_id = _case(client)
    a = _analysed(client, case_id)
    ids = _recognised(a["job_id"], {1: {"plate_status": "read", "plate_text": "DL8CAF1234", "plate_support": 3, "plate_reads": 3}})
    t = client.post(f"/api/video/cases/{case_id}/targets", data={"title": "Stolen Swift", "registration": "DL8CAF1234"}).json()
    url = f"/api/video/targets/{t['id']}/reviews"
    viewer = _member(client, case_id, "V-2", "viewer")
    assert viewer.post(url, json={"appearance_id": ids[1], "status": "confirmed"}).status_code == 403

    r = client.post(url, json={"appearance_id": ids[1], "status": "confirmed", "note": "Plate and dent match the complaint photo"})
    assert r.status_code == 200 and r.json()["status"] == "confirmed" and r.json()["reviewed_by_name"]
    client.post(url, json={"appearance_id": ids[2], "status": "rejected"})
    res = client.post(f"/api/video/targets/{t['id']}/search").json()
    assert [m["appearance"]["id"] for m in res["confirmed"]] == [ids[1]]
    assert res["registration_matches"][0]["review"]["note"] == "Plate and dent match the complaint photo"
    assert client.get(f"/api/video/targets/{t['id']}").json()["confirmed"] == 1
    # The appearance's own review (is the detection right?) is a separate decision.
    assert client.get(f"/api/video/appearances/{ids[1]}").json()["review_status"] == "unreviewed"
    assert client.post(url, json={"appearance_id": ids[1], "status": "unreviewed"}).json() is None
    assert client.post(f"/api/video/targets/{t['id']}/search").json()["confirmed"] == []

    other_case = _case(client, "VID-2")
    other = _analysed(client, other_case)
    foreign = _recognised(other["job_id"], {})[1]
    assert client.post(url, json={"appearance_id": foreign, "status": "confirmed"}).status_code == 404

    actions = [e["action"] for e in client.get(f"/api/audit?case_id={case_id}&limit=200").json()["items"]]
    assert {"video.target_created", "video.target_searched", "video.target_match_reviewed"} <= set(actions)


def test_registration_search_without_a_target(client: TestClient) -> None:
    case_id = _case(client)
    a = _analysed(client, case_id)
    ids = _recognised(a["job_id"], {1: {"plate_status": "read", "plate_text": "TN58AP5280", "plate_support": 2, "plate_reads": 2},
                                    2: {"plate_status": "read", "plate_text": "TN58AP5288", "plate_support": 2, "plate_reads": 2}})
    viewer = _member(client, case_id, "V-3", "viewer")
    r = viewer.post(f"/api/video/cases/{case_id}/plate-search", json={"registration": "TN 58 AP 5280"})
    assert r.status_code == 200, r.text
    res = r.json()
    assert [(m["appearance"]["id"], m["plate_match"]) for m in res["matches"]] == [(ids[1], "exact"), (ids[2], "close")]
    assert res["plates_read"] == 2 and res["registration_searched"] == "TN58AP5280"
    assert viewer.post(f"/api/video/cases/{case_id}/plate-search", json={"registration": "TN"}).status_code == 422
    last = client.get(f"/api/audit?case_id={case_id}&limit=1").json()["items"][0]
    assert last["action"] == "video.plate_searched" and last["details"]["registration"] == "TN58AP5280"


def test_deleting_a_target_deletes_its_photograph_and_reviews(client: TestClient) -> None:
    from app.models import VideoTarget, VideoTargetReview
    from app.services import storage

    case_id = _case(client)
    a = _analysed(client, case_id)
    ids = _recognised(a["job_id"], {})
    t = client.post(f"/api/video/cases/{case_id}/targets", data={"title": "Car", "permission_confirmed": "true", "registration": "DL8CAF1234"},
                    files={"photo": ("car.png", _png(), "image/png")}).json()
    client.post(f"/api/video/targets/{t['id']}/reviews", json={"appearance_id": ids[1], "status": "rejected"})
    with _session() as db:
        path = storage.absolute_path(db.get(VideoTarget, t["id"]).reference_path)
    assert path.exists()
    assert _member(client, case_id, "V-4", "viewer").delete(f"/api/video/targets/{t['id']}").status_code == 403
    assert client.delete(f"/api/video/targets/{t['id']}").status_code == 204
    assert not path.exists() and client.get(f"/api/video/targets/{t['id']}").status_code == 404
    with _session() as db:
        assert db.scalar(select(VideoTargetReview).where(VideoTargetReview.target_id == t["id"])) is None
    last = client.get(f"/api/audit?case_id={case_id}&limit=1").json()["items"][0]
    assert last["action"] == "video.target_deleted" and last["details"]["reviews_deleted"] == 1


def test_editing_a_target_and_replacing_its_photo(client: TestClient) -> None:
    case_id = _case(client)
    t = client.post(f"/api/video/cases/{case_id}/targets", data={"title": "Car", "registration": "DL8CAF1234"}).json()
    r = client.patch(f"/api/video/targets/{t['id']}", json={"registration": "DL8CAF12??", "colour": "silver/grey"})
    assert r.json()["registration"] == "DL8CAF12??" and r.json()["colour"] == "silver/grey"
    assert client.patch(f"/api/video/targets/{t['id']}", json={"registration": ""}).status_code == 422  # nothing left to search with
    url = f"/api/video/targets/{t['id']}/photo"
    assert "authorised" in client.post(url, files={"photo": ("c.png", _png(), "image/png")}).text
    r = client.post(url, data={"permission_confirmed": "true"}, files={"photo": ("c.png", _png("red"), "image/png")})
    assert r.status_code == 200 and r.json()["reference_status"] == "pending"
    assert "not supported" in client.post(url, data={"permission_confirmed": "true"}, files={"photo": ("c.gif", b"GIF89a", "image/gif")}).text


def test_analyses_record_whether_recognition_ran(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings

    case_id = _case(client)
    video = _video(client, case_id).json()
    job = client.post(f"/api/video/videos/{video['id']}/analyse").json()
    assert job["settings"]["recognition"] == {"plates": True, "samples_per_track": 12, "categories": ["vehicle"],
                                              "plate_extra_frames": 0, "plate_ocr_frames": 6, "sample_max_side": 960}
    client.post(f"/api/video/jobs/{job['id']}/cancel")
    monkeypatch.setattr(get_settings(), "video_recognition", False)
    assert client.post(f"/api/video/videos/{video['id']}/analyse").json()["settings"]["recognition"] is None


def test_plate_images_are_served_like_other_appearance_images(client: TestClient) -> None:
    from app.models import VideoAppearance
    from app.services import storage

    case_id = _case(client)
    a = _analysed(client, case_id)
    ids = _recognised(a["job_id"], {})
    url = f"/api/video/appearances/{ids[1]}/image?kind=plate"
    assert client.get(url).status_code == 404
    with _session() as db:
        row = db.get(VideoAppearance, ids[1])
        row.plate_crop_path = f"cases/{case_id}/video/{a['job_id']}/00001_plate.jpg"
        storage.save_bytes(b"\xff\xd8plate", row.plate_crop_path)
        db.commit()
    assert client.get(url).content == b"\xff\xd8plate"
    assert client.get(f"/api/video/appearances/{ids[1]}").json()["has_plate_crop"] is True
