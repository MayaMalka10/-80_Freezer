"""Automated pytest suite for the Sterling -80°C freezer API and database."""
import pytest
from app import create_app


@pytest.fixture
def client(tmp_path):
    db_file = tmp_path / "test_freezer.db"
    app = create_app(str(db_file))
    app.config["TESTING"] = True
    with app.test_client() as client:
        client.post("/login", data={"username": "admin", "password": "admin123"})
        yield client


def test_index_page_loads(client):
    res = client.get("/")
    assert res.status_code == 200
    assert b"Sterling -80" in res.data


def test_freezer_overview_has_25_racks_and_seed_data(client):
    res = client.get("/api/freezer")
    assert res.status_code == 200
    data = res.get_json()
    assert data["name"] == "Sterling -80"
    assert len(data["racks"]) == 25

    rack_4_1 = next(r for r in data["racks"] if r["code"] == "4-1")
    assert rack_4_1["boxes"] == 2
    assert rack_4_1["vials"] > 0


def test_get_rack_and_validation(client):
    res = client.get("/api/rack/4/1")
    assert res.status_code == 200
    codes = {b["code"] for b in res.get_json()["boxes"]}
    assert {"4-1-A1", "4-1-A2"} == codes

    bad = client.get("/api/rack/6/1")
    assert bad.status_code == 400


def test_get_seeded_boxes_9x9_and_10x10(client):
    b9 = client.get("/api/box/4-1-A1").get_json()
    assert b9["size"] == 9
    assert b9["capacity"] == 81
    assert b9["vials"]["A1"]["name"] == "mCherry"

    b10 = client.get("/api/box/4-1-A2").get_json()
    assert b10["size"] == 10
    assert b10["capacity"] == 100
    assert b10["style"] == "Pink box"

    missing = client.get("/api/box/1-1-A1")
    assert missing.status_code == 404


def test_create_update_and_delete_box(client):
    res = client.post("/api/box", json={
        "code": "1-1-A1",
        "title": "Test 10x10 Box",
        "style": "Blue box",
        "size": 10,
    })
    assert res.status_code == 201
    assert res.get_json()["capacity"] == 100

    # Duplicate coordinate rejected
    dup = client.post("/api/box", json={"code": "1-1-A1", "size": 9})
    assert dup.status_code == 400

    # Invalid box size rejected
    bad_size = client.post("/api/box", json={"code": "1-1-A2", "size": 8})
    assert bad_size.status_code == 400

    # Update metadata
    upd = client.put("/api/box/1-1-A1", json={"title": "Renamed Box", "style": "Green box"})
    assert upd.status_code == 200
    assert upd.get_json()["title"] == "Renamed Box"

    # Delete box
    dele = client.delete("/api/box/1-1-A1")
    assert dele.status_code == 200
    assert client.get("/api/box/1-1-A1").status_code == 404


def test_vial_crud_and_date_validation(client):
    client.post("/api/box", json={"code": "2-2-B3", "title": "Vial Tests", "size": 9})

    # Put vial with DD/MM/YYYY date normalization
    res = client.put("/api/box/2-2-B3/vial/A1", json={
        "name": "HeLa WT",
        "freeze_date": "15/12/2026",
        "media": "DMEM + 10% DMSO",
        "person": "Maya",
    })
    assert res.status_code == 200
    assert res.get_json()["freeze_date"] == "2026-12-15"

    # Well J10 is out of bounds for a 9x9 box
    oob = client.put("/api/box/2-2-B3/vial/J10", json={"name": "HeLa WT"})
    assert oob.status_code == 400

    # Invalid date rejected
    bad_date = client.put("/api/box/2-2-B3/vial/A2", json={"name": "HeLa", "freeze_date": "39/01/2024"})
    assert bad_date.status_code == 400

    # Delete vial
    dele = client.delete("/api/box/2-2-B3/vial/A1")
    assert dele.status_code == 200
    assert dele.get_json()["deleted"] is True


def test_batch_fill_and_clear(client):
    client.post("/api/box", json={"code": "3-3-C1", "title": "Batch Box", "size": 10})
    wells = ["J1", "J2", "J10"]

    fill = client.post("/api/box/3-3-C1/batch", json={
        "wells": wells,
        "name": "U2OS-GFP",
        "freeze_date": "2026-12-15",
        "person": "Orly",
    })
    assert fill.status_code == 200
    box = client.get("/api/box/3-3-C1").get_json()
    assert box["vial_count"] == 3
    assert box["vials"]["J10"]["name"] == "U2OS-GFP"

    clr = client.post("/api/box/3-3-C1/batch", json={"action": "clear", "wells": ["J1", "J2"]})
    assert clr.status_code == 200
    box_after = client.get("/api/box/3-3-C1").get_json()
    assert box_after["vial_count"] == 1


def test_global_search(client):
    res = client.get("/api/search?q=PEX19")
    assert res.status_code == 200
    data = res.get_json()
    assert "4-1-A1" in data["boxes"]
    assert "4-1" in data["racks"]
    assert any("PEX19" in v["name"] for v in data["vials"])
import io
import pytest
from openpyxl import load_workbook
from app import create_app


@pytest.fixture
def auth_client(tmp_path):
    app = create_app(str(tmp_path / "test_freezer.db"))
    app.config["TESTING"] = True
    client = app.test_client()
    return client


def _login(client, username, password):
    return client.post("/login", data={"username": username, "password": password})


def test_viewer_cannot_edit_inventory(auth_client):
    # Register a new user (always starts as 'viewer')
    res = auth_client.post("/register", data={"username": "viewer1", "password": "password123"})
    assert res.status_code in (302, 200)

    # Attempt to create/edit/move a box or vial -> must return 403
    assert auth_client.post("/api/box", json={"code": "1-1-A1", "title": "Nope"}).status_code == 403
    assert auth_client.put("/api/box/4-1-A1/vial/A1", json={"name": "HeLa"}).status_code == 403
    assert auth_client.post("/api/box/4-1-A1/move", json={"new_code": "1-1-A1"}).status_code == 403


def test_admin_can_move_box(auth_client):
    _login(auth_client, "admin", "admin123")
    res = auth_client.post("/api/box/4-1-A1/move", json={"new_code": "1-1-B2"})
    assert res.status_code == 200
    assert res.get_json()["code"] == "1-1-B2"
    # Old coordinate should now be empty (404)
    assert auth_client.get("/api/box/4-1-A1").status_code == 404


def test_export_excel_valid_workbook(auth_client):
    _login(auth_client, "admin", "admin123")
    res = auth_client.get("/api/export")
    assert res.status_code == 200
    assert res.mimetype == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    wb = load_workbook(io.BytesIO(res.data))
    assert "Summary" in wb.sheetnames
    assert "All Vials" in wb.sheetnames


def test_import_rejects_invalid_files(auth_client):
    _login(auth_client, "admin", "admin123")
    # Wrong extension (.txt)
    res_txt = auth_client.post(
        "/api/import",
        data={"file": (io.BytesIO(b"not an excel"), "bad.txt")},
        content_type="multipart/form-data",
    )
    assert res_txt.status_code == 400

    # Corrupted .xlsx bytes
    res_corrupt = auth_client.post(
        "/api/import",
        data={"file": (io.BytesIO(b"corrupted-binary-data"), "broken.xlsx")},
        content_type="multipart/form-data",
    )
    assert res_corrupt.status_code == 400