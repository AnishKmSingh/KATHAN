"""Person profile photographs: upload, replace, remove, access, Evidence Map and PDF report."""

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader


def _image(fmt: str = "PNG", size: tuple[int, int] = (60, 80), mode: str = "RGB", color: str = "teal", **save) -> bytes:  # noqa: ANN003
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, format=fmt, **save)
    return buf.getvalue()


def _upload(c: TestClient, person_id: str, data: bytes, name: str = "face.png", permission: bool = True):  # noqa: ANN202
    return c.post(
        f"/api/persons/{person_id}/photo",
        data={"permission_confirmed": "true" if permission else "false"},
        files={"file": (name, data, "image/png")},
    )


@pytest.fixture()
def case(client: TestClient) -> dict:
    r = client.post(
        "/api/cases",
        json={
            "case_number": "PHOTO-1", "title": "Photo case", "category": "Theft",
            "persons": [
                {"name": "Vikram Rao", "role": "complainant"},
                {"name": "Meera", "role": "victim"},
                {"name": "Arjun", "role": "person_of_interest"},
                {"name": "Old Client", "role": "subject"},
            ],
        },
    )
    assert r.status_code == 201, r.text
    data = r.json()
    data["by_name"] = {p["name"]: p for p in data["persons"]}
    _CURRENT["case_id"] = data["id"]
    return data


_CURRENT: dict[str, str] = {}


def _storage_files() -> set[str]:
    """Photo files of the current test's case (storage is shared by all tests)."""
    from app.core.config import get_settings

    root = get_settings().storage_dir
    return {str(p.relative_to(root)) for p in (root / "cases" / _CURRENT["case_id"]).glob("photos/*") if p.is_file()}


def test_new_roles_and_the_old_subject_role(case: dict) -> None:
    roles = {n: p["role"] for n, p in case["by_name"].items()}
    assert roles == {"Vikram Rao": "complainant", "Meera": "victim", "Arjun": "person_of_interest", "Old Client": "person_of_interest"}
    assert all(p["has_photo"] is False and p["photo_updated_at"] is None for p in case["persons"])
    assert "photo_path" not in case["persons"][0]  # the storage path is never sent to the browser


def test_upload_replace_and_remove(client: TestClient, case: dict) -> None:
    pid = case["by_name"]["Meera"]["id"]
    r = _upload(client, pid, _image("PNG"))
    assert r.status_code == 200, r.text
    assert r.json()["has_photo"] is True
    first = _storage_files()
    assert len(first) == 1

    got = client.get(f"/api/persons/{pid}/photo")
    assert got.status_code == 200
    assert got.headers["content-type"] == "image/jpeg"
    assert "no-store" in got.headers["cache-control"]
    assert Image.open(io.BytesIO(got.content)).size == (60, 80)  # not stretched

    r = _upload(client, pid, _image("WEBP", color="red"), name="new.webp")
    assert r.status_code == 200, r.text
    second = _storage_files()
    assert len(second) == 1 and second != first  # the replaced file is gone

    r = client.delete(f"/api/persons/{pid}/photo")
    assert r.status_code == 200 and r.json()["has_photo"] is False
    assert _storage_files() == set()
    assert client.get(f"/api/persons/{pid}/photo").status_code == 404
    assert client.delete(f"/api/persons/{pid}/photo").status_code == 200  # removing twice is harmless

    actions = [a["action"] for a in client.get("/api/audit", params={"case_id": case["id"]}).json()["items"]]
    assert {"person.photo_added", "person.photo_replaced", "person.photo_removed"} <= set(actions)


def test_jpeg_with_transparency_and_large_photos_are_cleaned(client: TestClient, case: dict) -> None:
    pid = case["by_name"]["Arjun"]["id"]
    assert _upload(client, pid, _image("PNG", size=(3000, 1500), mode="RGBA", color=(0, 0, 0, 0))).status_code == 200
    img = Image.open(io.BytesIO(client.get(f"/api/persons/{pid}/photo").content))
    assert img.format == "JPEG" and img.size == (1024, 512)  # scaled down, aspect kept
    assert img.getpixel((10, 10)) == (255, 255, 255)  # transparency placed on white


def test_location_metadata_is_removed(client: TestClient, case: dict) -> None:
    exif = Image.Exif()
    exif[0x010F] = "SecretCamera"  # Make
    exif[0x8825] = {1: "N", 2: (12.0, 56.0, 4.2)}  # GPS
    pid = case["by_name"]["Meera"]["id"]
    assert _upload(client, pid, _image("JPEG", exif=exif.tobytes()), name="gps.jpg").status_code == 200
    stored = client.get(f"/api/persons/{pid}/photo").content
    assert b"SecretCamera" not in stored
    assert not Image.open(io.BytesIO(stored)).getexif()


@pytest.mark.parametrize(
    ("data", "name", "message"),
    [
        (b"%PDF-1.7 not an image", "face.pdf", "not supported"),
        (b"GIF89a....", "face.gif", "not supported"),
        (b"MZ this is not a picture", "face.jpg", "could not be read"),
        (_image("GIF"), "face.png", "not a JPG, PNG or WEBP"),  # renamed file: the content decides
        (_image("PNG")[:60], "face.png", "could not be read"),  # truncated
        (b"", "face.png", "empty"),
    ],
)
def test_invalid_files_are_refused(client: TestClient, case: dict, data: bytes, name: str, message: str) -> None:
    r = _upload(client, case["by_name"]["Meera"]["id"], data, name=name)
    assert r.status_code == 422, r.text
    assert message in r.json()["detail"]
    assert _storage_files() == set()


def test_size_limit(client: TestClient, case: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "max_photo_mb", 0)
    r = _upload(client, case["by_name"]["Meera"]["id"], _image())
    assert r.status_code == 422 and "larger than" in r.json()["detail"]


def test_permission_must_be_confirmed(client: TestClient, case: dict) -> None:
    r = _upload(client, case["by_name"]["Meera"]["id"], _image(), permission=False)
    assert r.status_code == 422 and "permission" in r.json()["detail"]
    assert _storage_files() == set()


def test_removing_the_person_removes_the_photo(client: TestClient, case: dict) -> None:
    pid = case["by_name"]["Meera"]["id"]
    _upload(client, pid, _image())
    assert client.delete(f"/api/persons/{pid}").status_code == 200
    assert _storage_files() == set()


def test_evidence_map_marks_people_with_photos(client: TestClient, case: dict) -> None:
    pid = case["by_name"]["Vikram Rao"]["id"]
    _upload(client, pid, _image())
    nodes = {n["id"]: n for n in client.get(f"/api/cases/{case['id']}/network").json()["nodes"]}
    vikram, arjun = nodes[f"person:{pid}"], nodes[f"person:{case['by_name']['Arjun']['id']}"]
    assert vikram["sublabel"] == "Complainant" and vikram["data"]["photo_version"]
    assert arjun["sublabel"] == "Person of interest" and arjun["data"]["photo_version"] == ""


def _report_pdf(client: TestClient, case_id: str) -> PdfReader:
    r = client.post(f"/api/cases/{case_id}/reports")
    assert r.status_code in (200, 201), r.text
    pdf = client.get(f"/api/reports/{r.json()['id']}/download")
    return PdfReader(io.BytesIO(pdf.content))


def _portraits(reader: PdfReader) -> list[tuple[int, int]]:
    """Sizes of the people photographs in the PDF (the logo is the only other image)."""
    return [img.image.size for page in reader.pages for img in page.images if img.image.size == (300, 400)]


def test_report_with_and_without_photos(client: TestClient, case: dict) -> None:
    without = _report_pdf(client, case["id"])
    text = " ".join(" ".join(p.extract_text() for p in without.pages).split())
    assert "People and entities" in text and "Person of interest" in text and "Name and role" not in text
    assert _portraits(without) == []

    for name in ("Vikram Rao", "Meera"):
        _upload(client, case["by_name"][name]["id"], _image("PNG", size=(800, 400)))  # wide: cropped to 3:4, not stretched
    with_photos = _report_pdf(client, case["id"])
    assert _portraits(with_photos) == [(300, 400), (300, 400)]  # only the two provided; none for the others
    text = " ".join(" ".join(p.extract_text() for p in with_photos.pages).split())
    assert "Name and role" in text and "Victim" in text and "Arjun" in text


def test_report_survives_a_missing_photo_file(client: TestClient, case: dict) -> None:
    from app.core.config import get_settings

    _upload(client, case["by_name"]["Meera"]["id"], _image())
    for rel in _storage_files():
        (get_settings().storage_dir / rel).unlink()
    reader = _report_pdf(client, case["id"])
    assert "Meera" in "".join(p.extract_text() for p in reader.pages)
