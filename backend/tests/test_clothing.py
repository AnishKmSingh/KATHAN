"""Clothing descriptions from statements and ranking people in the CCTV by clothing.

The pictures here are drawn by the test (plain coloured blocks), not real footage; they check the rules,
not real-world accuracy. Measured results on real footage are reported separately."""

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.services import clothing as c
from tests.test_workflow import _create_case

MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + b"\x00" * 4096
FRAME_W, FRAME_H = 400, 300
BOX = [100.0, 40.0, 160.0, 240.0]  # a person 200 px tall in the original frame


def _person(top: str, bottom: str, head: str, wall: str = "#d8d8d8") -> Image.Image:
    """A saved crop as the analysis writes it: the box plus a 15 % margin on each side."""
    x1, y1, x2, y2 = BOX
    mx, my = (x2 - x1) * 0.15, (y2 - y1) * 0.15
    cx1, cy1, cx2, cy2 = int(x1 - mx), int(y1 - my), int(x2 + mx), int(y2 + my)
    img = Image.new("RGB", (cx2 - cx1, cy2 - cy1), wall)
    d = ImageDraw.Draw(img)
    bx1, by1, h = x1 - cx1, y1 - cy1, y2 - y1
    d.rectangle([bx1, by1, bx1 + (x2 - x1), by1 + h * 0.15], fill=head)
    d.rectangle([bx1, by1 + h * 0.15, bx1 + (x2 - x1), by1 + h * 0.55], fill=top)
    d.rectangle([bx1, by1 + h * 0.55, bx1 + (x2 - x1), by1 + h], fill=bottom)
    return img


def _frame(brightness: int = 200) -> Image.Image:
    return Image.new("RGB", (FRAME_W, FRAME_H), (brightness, brightness, brightness))


def _measure(top: str, bottom: str, head: str, *, brightness: int = 200, box: list[float] | None = None) -> c.Measured:
    box = box or BOX
    x1, y1, x2, y2 = box
    mx, my = (x2 - x1) * 0.15, (y2 - y1) * 0.15
    return c.measure_image(_person(top, bottom, head), _frame(brightness), box, (int(x1 - mx), int(y1 - my)), 1.0)


def _desc(**kw) -> c.ClothingDescription:  # noqa: ANN003
    return c.ClothingDescription(person_name="Test", top_colour=kw.get("top"), bottom_colour=kw.get("bottom"),
                                 headwear_colour=kw.get("head"), carried=kw.get("carried", []))


def _status(result: dict) -> dict[str, str]:
    return {i["part"]: i["status"] for i in result["items"]}


# ---- measuring and comparing -----------------------------------------------------------------


def test_clear_colours_are_measured_per_body_part() -> None:
    m = _measure("#c0182a", "#1d3f9a", "#111111")
    assert m.parts["top"].top(1)[0][0] == "red"
    assert m.parts["bottom"].top(1)[0][0] == "blue"
    assert m.parts["head"].top(1)[0][0] == "black/dark"
    assert not m.low_light and not m.too_small


def test_matching_items_are_ticked_and_others_are_not() -> None:
    m = _measure("#c0182a", "#1d3f9a", "#111111")
    assert _status(c.compare(_desc(top="red", bottom="blue"), m)) == {"top": "match", "bottom": "match"}
    r = c.compare(_desc(top="black"), m)
    assert _status(r) == {"top": "no_match"} and r["matched"] == 0


def test_black_and_white_tops() -> None:
    dark = _measure("#151515", "#202020", "#111111")
    assert _status(c.compare(_desc(top="black"), dark))["top"] == "match"
    light = _measure("#f2f2f2", "#202020", "#111111")
    assert _status(c.compare(_desc(top="white"), light))["top"] == "match"
    assert _status(c.compare(_desc(top="black"), light))["top"] == "no_match"


def test_two_colour_top_needs_both_for_a_full_match() -> None:
    red_only = _measure("#c0182a", "#202020", "#111111")
    assert _status(c.compare(_desc(top="red/white"), red_only))["top"] == "partial"


def test_bags_are_never_claimed_as_seen() -> None:
    r = c.compare(_desc(top="red", carried=["laptop bag"]), _measure("#c0182a", "#202020", "#111111"))
    carried = next(i for i in r["items"] if i["part"] == "carried")
    assert carried["status"] == "not_measured" and "not measured" in carried["note"]
    assert r["compared"] == 1


def test_a_light_cap_is_never_ticked_because_a_wall_looks_the_same() -> None:
    m = _measure("#c0182a", "#202020", "#f0f0f0")
    head = next(i for i in c.compare(_desc(head="white"), m)["items"] if i["part"] == "head")
    assert head["status"] == "unclear" and "wall" in head["note"]


def test_a_dark_head_rules_out_a_light_cap() -> None:
    head = next(i for i in c.compare(_desc(head="white"), _measure("#c0182a", "#202020", "#111111"))["items"])
    assert head["status"] == "no_match"


def test_people_too_small_are_not_judged() -> None:
    small = [100.0, 40.0, 115.0, 90.0]  # 50 px tall
    m = _measure("#c0182a", "#202020", "#111111", box=small)
    item = c.compare(_desc(top="red"), m)["items"][0]
    assert m.too_small and item["status"] == "unclear" and "too small" in item["note"]


def test_dark_video_is_flagged_and_dark_blue_is_partial() -> None:
    m = _measure("#c0182a", "#0b0b10", "#111111", brightness=60)
    assert m.low_light
    bottom = c.compare(_desc(bottom="blue"), m)["items"][0]
    assert bottom["status"] == "partial" and "black on CCTV" in bottom["note"]


def test_unknown_colours_are_refused() -> None:
    with pytest.raises(Exception, match="choose one or two"):
        c._check_colour("sky", "Top")
    assert c._check_colour("Red/White", "Top") == "red/white"
    with pytest.raises(Exception, match="choose one or two"):
        c._check_colour("red/white/blue", "Top")


# ---- suggestions from statements -------------------------------------------------------------


PEOPLE = [("p-arjun", "Arjun Mehta"), ("p-rohan", "Rohan"), ("p-rahul", "Rahul")]


def test_suggestions_from_the_complainants_words() -> None:
    text = ("I met Arjun when I was working on my laptop, and he was wearing a black jacket, and I was wearing whitish shirt. "
            "My laptop was stolen at 5 PM.")
    s = c.suggest(text, PEOPLE)
    assert len(s) == 1  # "My laptop was stolen" describes nobody
    assert s[0]["top_colour"] == "black" and s[0]["people"][0]["name"] == "Arjun Mehta"


def test_suggestions_with_two_colours_and_a_bag() -> None:
    s = c.suggest("Rohan saw a person in a red and whitish hoodie carrying a laptop bag and wearing a white cap.", PEOPLE)
    assert s[0]["top_colour"] == "red/white"
    assert s[0]["headwear_colour"] == "white"
    assert s[0]["carried"] == ["laptop bag"]


def test_no_suggestions_without_clothing_words() -> None:
    assert c.suggest("I reached the library at 4:45 PM and left at 5:30 PM.", PEOPLE) == []


# ---- through the API -------------------------------------------------------------------------


def _jpeg(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=95)
    return buf.getvalue()


def _video_with_people(client: TestClient, case_id: str, people: list[tuple[str, str, str]]) -> list[str]:
    from app.db.session import get_sessionmaker
    from app.models import VideoAppearance, VideoJob
    from app.services import storage

    video = client.post(f"/api/cases/{case_id}/evidence", data={"category": "video"}, files={"file": ("cam.mp4", MP4, "video/mp4")})
    assert video.status_code == 201, video.text
    vid = video.json()["id"]
    ids = []
    with get_sessionmaker()() as db:
        job = VideoJob(case_id=case_id, evidence_item_id=vid, kind="analysis", status="completed", stage="completed", params={},
                       settings={}, stats={}, source_sha256="0" * 64, video_info={"width": FRAME_W, "height": FRAME_H})
        db.add(job)
        db.flush()
        for n, (top, bottom, head) in enumerate(people, start=1):
            a = VideoAppearance(job_id=job.id, case_id=case_id, evidence_item_id=vid, number=n, track_id=n, category="person",
                                label="person", start_seconds=n * 10, end_seconds=n * 10 + 5, start_frame=0, end_frame=10, detection_count=5,
                                max_confidence=0.9, mean_confidence=0.8, best_frame=5, best_seconds=n * 10 + 2, best_box=BOX,
                                crop_path=f"cases/{case_id}/video/{job.id}/{n:05d}_crop.jpg",
                                frame_path=f"cases/{case_id}/video/{job.id}/{n:05d}_frame.jpg")
            storage.save_bytes(_jpeg(_person(top, bottom, head)), a.crop_path)
            storage.save_bytes(_jpeg(_frame()), a.frame_path)
            db.add(a)
            db.flush()
            ids.append(a.id)
        db.commit()
    return ids


def test_describe_rank_edit_and_remove(client: TestClient) -> None:
    case = _create_case(client)
    cid = case["id"]
    st = client.post(f"/api/cases/{cid}/statements", data={"title": "Rohan", "text": "I saw a person in a red hoodie with a laptop bag."}).json()
    ids = _video_with_people(client, cid, [("#151515", "#202020", "#111111"), ("#c0182a", "#1d3f9a", "#111111"), ("#f2f2f2", "#202020", "#111111")])

    sug = client.get(f"/api/statements/{st['id']}/clothing-suggestions").json()
    assert sug["source"] == "original" and sug["suggestions"][0]["top_colour"] == "red"
    assert sug["suggestions"][0]["carried"] == ["laptop bag"]

    r = client.post(f"/api/cases/{cid}/clothing", json={"person_name": "Unknown person", "statement_id": st["id"], "top_colour": "red",
                                                        "carried": ["laptop bag"], "quote": sug["suggestions"][0]["quote"]})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["statement_title"] == "Rohan" and d["carried"] == ["laptop bag"]

    m = client.get(f"/api/clothing/{d['id']}/matches").json()
    assert m["notice"] == "Clothing match only – not an identification. Requires investigator confirmation."
    assert [p["appearance_id"] for p in m["people"]][0] == ids[1]  # the red top ranks first
    first = m["people"][0]
    assert first["matched"] == 1 and {i["part"]: i["status"] for i in first["items"]} == {"top": "match", "carried": "not_measured"}
    assert all("%" not in str(p) and "probab" not in str(p).lower() for p in m["people"])
    assert all(p["matched"] == 0 for p in m["people"][1:])

    r = client.patch(f"/api/clothing/{d['id']}", json={"top_colour": "white", "person_name": "Person in white"})
    assert r.status_code == 200 and r.json()["top_colour"] == "white" and r.json()["updated_at"]
    assert client.get(f"/api/clothing/{d['id']}/matches").json()["people"][0]["appearance_id"] == ids[2]

    assert client.delete(f"/api/clothing/{d['id']}").status_code == 204
    assert client.get(f"/api/cases/{cid}/clothing").json() == []

    from sqlalchemy import select

    from app.db.session import get_sessionmaker
    from app.models import AuditLog

    with get_sessionmaker()() as db:
        actions = [a.action for a in db.scalars(select(AuditLog).where(AuditLog.case_id == cid, AuditLog.action.like("clothing.%"))
                                                 .order_by(AuditLog.created_at))]
        changed = db.scalar(select(AuditLog).where(AuditLog.case_id == cid, AuditLog.action == "clothing.description_updated"))
    assert actions == ["clothing.description_added", "clothing.description_updated", "clothing.description_deleted"]
    assert changed.details["before"]["top_colour"] == "red" and changed.details["after"]["top_colour"] == "white"


def test_bad_descriptions_are_refused(client: TestClient) -> None:
    cid = _create_case(client)["id"]
    assert client.post(f"/api/cases/{cid}/clothing", json={"person_name": "Arjun", "top_colour": "sky"}).status_code == 422
    assert client.post(f"/api/cases/{cid}/clothing", json={"person_name": "Arjun"}).status_code == 422
    assert client.post(f"/api/cases/{cid}/clothing", json={"person_name": "Arjun", "top_colour": "black",
                                                           "statement_id": "not-in-this-case"}).status_code == 422


def test_a_case_without_analysed_video_says_so(client: TestClient) -> None:
    cid = _create_case(client)["id"]
    client.post(f"/api/cases/{cid}/evidence", data={"category": "video"}, files={"file": ("cam.mp4", MP4, "video/mp4")})
    d = client.post(f"/api/cases/{cid}/clothing", json={"person_name": "Arjun", "top_colour": "black"}).json()
    m = client.get(f"/api/clothing/{d['id']}/matches").json()
    assert m["people"] == [] and "Analyse it" in m["videos"][0]["message"]


def test_originals_and_saved_frames_are_not_changed(client: TestClient) -> None:
    import hashlib

    from app.services import storage

    cid = _create_case(client)["id"]
    ids = _video_with_people(client, cid, [("#c0182a", "#1d3f9a", "#111111")])
    from app.db.session import get_sessionmaker
    from app.models import VideoAppearance

    with get_sessionmaker()() as db:
        a = db.get(VideoAppearance, ids[0])
        path = storage.absolute_path(a.crop_path)
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    d = client.post(f"/api/cases/{cid}/clothing", json={"person_name": "Arjun", "top_colour": "red"}).json()
    client.get(f"/api/clothing/{d['id']}/matches")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
