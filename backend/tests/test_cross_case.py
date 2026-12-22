"""Search across cases: matching, normalising, access and investigator decisions."""

from fastapi.testclient import TestClient

from tests.test_case_access import _investigator, _photo, _share

GPS = "timestamp,device_id,latitude,longitude\n2026-03-14T22:20:00+05:30,DEV-D401,12.9,77.6\n2026-03-14T22:40:00+05:30,DEV-D401,12.9,77.6\n"
CDR = "timestamp,caller,callee,duration_s\n2026-03-14T21:00:00+05:30,+91 10000-01004,9999999999,60\n"
VEHICLE = "timestamp,device_id,vehicle_registration,event\n2026-03-14T21:30:00+05:30,CAM-1,MH 12-AB 1234,entered\n"


def _case(c: TestClient, number: str, title: str, people: list[dict]) -> dict:
    r = c.post("/api/cases", json={"case_number": number, "title": title, "category": "Theft", "incident_date": "2026-03-14", "persons": people})
    assert r.status_code == 201, r.text
    return r.json()


def _upload(c: TestClient, case_id: str, name: str, text: str, category: str) -> None:
    r = c.post(f"/api/cases/{case_id}/evidence", data={"category": category}, files={"file": (name, text.encode(), "text/csv")})
    assert r.status_code == 201, r.text


def _statement(c: TestClient, case_id: str, text: str, person_id: str | None = None) -> None:
    data = {"title": "Statement", "text": text} | ({"person_id": person_id} if person_id else {})
    assert c.post(f"/api/cases/{case_id}/statements", data=data).status_code == 201


def _search(c: TestClient, kind: str, q: str) -> list[dict]:
    r = c.get("/api/cross-case/search", params={"kind": kind, "q": q})
    assert r.status_code == 200, r.text
    return r.json()["entities"]


def _three_cases(c: TestClient) -> list[dict]:
    """Rohan Verma in three cases with one phone and device; two different people called Rahul Sharma."""
    rohan = {"name": "Rohan Verma", "role": "witness", "phone_numbers": ["1000001004"], "device_ids": ["DEV-D401"]}
    a = _case(c, "A-1", "Missing laptop", [rohan, {"name": "Rahul Sharma", "role": "complainant", "phone_numbers": ["1000001001"]}])
    b = _case(c, "B-1", "Internship fraud", [{**rohan, "phone_numbers": ["+91 10000 01004"], "aliases": ["Ro"]}])
    d = _case(c, "C-1", "Gold theft", [{"name": "rahul  SHARMA", "role": "person_of_interest", "phone_numbers": ["9910296153"]},
                                       {"name": "Rohan Verma", "role": "witness", "device_ids": ["dev-d401"]}])
    _upload(c, a["id"], "gps.csv", GPS, "gps")
    _upload(c, b["id"], "cdr.csv", CDR, "call")
    _statement(c, b["id"], "Rohan Verma called me from 1000001004 at 9 PM. His bike MH12AB1234 was outside. Mail: r.verma@example.com")
    return [a, b, d]


def test_one_person_in_three_cases_is_a_possible_identity_match(client: TestClient) -> None:
    _three_cases(client)
    [rohan] = _search(client, "person", "  ROHAN   verma ")
    assert rohan["case_count"] == 3 and rohan["classifications"] == ["possible_identity"]
    assert {x["case_number"] for x in rohan["cases"]} == {"A-1", "B-1", "C-1"}
    assert all(link["match_type"] == "possible_identity" for link in rohan["links"])
    assert any("Same phone number" in r for link in rohan["links"] for r in link["reasons"])
    assert rohan["statement_count"] == 1 and rohan["evidence_count"] == 2  # the statement, the GPS file and the CDR
    sources = {o["source_type"] for case in rohan["cases"] for o in case["occurrences"]}
    assert sources == {"person", "statement", "evidence"}
    gps = next(o for case in rohan["cases"] for o in case["occurrences"] if o["label"].startswith("EV-001 · gps"))
    assert gps["rows"] == 2 and gps["first_at"] and gps["last_at"]
    assert "Rohan Verma appears in 3 of your cases" in rohan["insight"] and "not a finding" in rohan["insight"]
    assert [e["label"] for e in _search(client, "person", "roh ver")] == ["Rohan Verma"]  # partial words


def test_the_same_name_alone_does_not_join_two_people(client: TestClient) -> None:
    _three_cases(client)
    rahuls = _search(client, "person", "rahul sharma")
    assert len(rahuls) == 2 and [r["case_count"] for r in rahuls] == [1, 1]
    assert {r["cases"][0]["case_number"] for r in rahuls} == {"A-1", "C-1"}
    assert {tuple(r["phone_numbers"]) for r in rahuls} == {("1000001001",), ("9910296153",)}  # never mixed
    assert all("Another person named" in r["warnings"][0] and "may be a different person" in r["warnings"][0] for r in rahuls)
    assert len({r["key"] for r in rahuls}) == 2
    assert _search(client, "person", "Rohit Sharma") == []  # nobody is invented


def test_a_shared_device_joins_people_with_the_same_name(client: TestClient) -> None:
    a, b, d = _three_cases(client)
    [rohan] = _search(client, "person", "Rohan Verma")  # case C has no phone, only the same device
    assert rohan["case_count"] == 3 and rohan["warnings"] == []


def test_identifiers_are_normalised(client: TestClient) -> None:
    _three_cases(client)
    for q in ("1000001004", "+91-10000-01004", "(1000) 001 004", "0091 1000001004"):
        [phone] = _search(client, "phone", q)
        assert phone["label"] == "1000001004" and phone["classifications"] == ["exact_identifier"], q
        assert {x["case_number"] for x in phone["cases"]} == {"A-1", "B-1"}
    found = {o["source_type"] for case in phone["cases"] for o in case["occurrences"]}
    assert found == {"person", "statement", "evidence"}  # recorded for Rohan, said in a statement, a CDR row
    [device] = _search(client, "device", " Dev-D401 ")
    assert device["case_count"] == 3 and device["evidence_count"] == 1
    assert client.get("/api/cross-case/search", params={"kind": "phone", "q": "12"}).status_code in (400, 422)
    assert _search(client, "device", "DEV-NOPE") == []


def test_other_identifiers_are_found_in_records_and_statements(client: TestClient) -> None:
    cases = _three_cases(client)
    _upload(client, cases[2]["id"], "anpr.csv", VEHICLE, "other")
    [vehicle] = _search(client, "other", "mh-12 ab 1234")
    assert {x["case_number"] for x in vehicle["cases"]} == {"B-1", "C-1"}
    assert {o["source_type"] for case in vehicle["cases"] for o in case["occurrences"]} == {"statement", "evidence"}
    [mail] = _search(client, "other", "R.Verma@Example.com")
    assert mail["case_count"] == 1 and mail["classifications"] == []  # one case: nothing to compare


def test_face_search_finds_only_the_same_photograph(client: TestClient) -> None:
    a, b, _ = _three_cases(client)
    pa, pb = a["persons"][0]["id"], b["persons"][0]["id"]
    for pid in (pa, pb):
        assert client.post(f"/api/persons/{pid}/photo", **_photo()).status_code == 200
    choices = client.get("/api/cross-case/photos").json()
    assert {c["person_id"] for c in choices} == {pa, pb}
    r = client.get("/api/cross-case/search", params={"kind": "face", "q": pa}).json()
    assert r["entities"][0]["case_count"] == 2 and "does not compare faces" in r["notes"][0]
    stranger = _investigator("FACE-1")
    assert stranger.get("/api/cross-case/search", params={"kind": "face", "q": pa}).status_code == 404


def test_cases_without_access_are_invisible(client: TestClient) -> None:
    a, b, d = _three_cases(client)
    stranger = _investigator("STR-9")
    for kind, q in (("person", "Rohan Verma"), ("phone", "1000001004"), ("device", "DEV-D401"), ("other", "MH12AB1234")):
        assert _search(stranger, kind, q) == [], kind
    assert stranger.get("/api/cross-case/photos").json() == []
    _share(client, a["id"], "STR-9", "viewer")
    _share(client, d["id"], "STR-9", "viewer")
    [rohan] = _search(stranger, "person", "Rohan Verma")
    assert {x["case_number"] for x in rohan["cases"]} == {"A-1", "C-1"}
    assert "B-1" not in str(rohan) and "Internship" not in str(rohan) and "01004 at 9 PM" not in str(rohan)


def test_decisions_are_kept_with_who_made_them(client: TestClient) -> None:
    a, b, d = _three_cases(client)
    body = {"kind": "person", "query": "Rohan Verma", "key": "person:rohan verma", "status": "confirmed", "note": "Same phone and device"}
    r = client.post("/api/cross-case/verifications", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["classifications"][0] == "human_verified" and r.json()["verification"]["actor_name"] == "Test Investigator"
    r = client.post("/api/cross-case/verifications", json=body | {"status": "rejected", "note": "Different people"})
    assert r.json()["classifications"][0] == "rejected" and [v["status"] for v in r.json()["history"]] == ["rejected", "confirmed"]

    viewer = _investigator("VIEW-9")
    for case in (a, b, d):
        _share(client, case["id"], "VIEW-9", "viewer")
    assert viewer.post("/api/cross-case/verifications", json=body).status_code == 403  # a viewer cannot decide
    assert _search(viewer, "person", "Rohan Verma")[0]["verification"]["status"] == "rejected"

    partial = _investigator("PART-9")
    _share(client, a["id"], "PART-9", "analyst")
    _share(client, d["id"], "PART-9", "analyst")
    seen = _search(partial, "person", "Rohan Verma")[0]
    assert seen["verification"] is None and seen["history"] == []  # decided about a case they cannot see

    trail = client.get("/api/cross-case/activity", params={"kind": "person", "q": "Rohan Verma", "key": "person:rohan verma"}).json()
    actions = [e["action"] for e in trail]
    assert actions[:2] == ["cross_case.rejected", "cross_case.confirmed"] and "case.created" in actions and "evidence.uploaded" in actions
    assert client.get("/api/cross-case/activity", params={"kind": "person", "q": "Rohan Verma", "key": "person:nobody"}).status_code == 404


def test_searches_are_in_the_investigators_own_audit_log(client: TestClient) -> None:
    _three_cases(client)
    _search(client, "phone", "1000001004")
    mine = client.get("/api/audit?action=cross_case").json()["items"]
    assert mine and "1000001004" in mine[0]["summary"]
    assert _investigator("OTHER-9").get("/api/audit?action=cross_case").json()["total"] == 0


def test_evidence_waiting_for_the_owner_is_not_searched(client: TestClient) -> None:
    a, b, _ = _three_cases(client)
    editor = _investigator("ED-9")
    _share(client, b["id"], "ED-9", "editor")
    r = editor.post(f"/api/cases/{b['id']}/evidence", data={"category": "gps"}, files={"file": ("late.csv", GPS.encode(), "text/csv")})
    assert r.status_code == 201 and r.json()["approval_status"] == "pending"
    [device] = _search(client, "device", "DEV-D401")
    files = [o["label"] for case in device["cases"] for o in case["occurrences"] if o["source_type"] == "evidence"]
    assert files == ["EV-001 · gps.csv"] and device["evidence_count"] == 1  # case A's approved file only
    case = next(c for c in device["cases"] if c["case_number"] == "A-1")
    assert case["lead"] == "Test Investigator" and case["occurrences"][-1]["category"] == "gps"
    assert "Recorded as" not in device["insight"]  # identifier searches name the holders instead
    [rohan] = _search(client, "person", "Rohan Verma")
    assert "Recorded as Witness in all 3 cases" in rohan["insight"]
