import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    data_dir = tmp_path_factory.mktemp("pfb-data")
    os.environ["PFB_DATA_DIR"] = str(data_dir)
    sys.path.insert(0, ROOT)
    from app.main import app
    app.config["TESTING"] = True
    return app.test_client()


def test_health_and_status(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.get_json()["bind"] == "127.0.0.1"
    s = client.get("/api/status").get_json()
    assert "semantic" in s and "ocr" in s and "visual_search" in s


def test_index_page(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Personal File Brain" in r.get_data(as_text=True)


def test_folder_validation(client, tmp_path):
    assert client.post("/api/folders", json={}).status_code == 400
    assert client.post("/api/folders", json={"path": "/no/such/folder/xyz"}).status_code == 404
    sensitive = tmp_path / ".ssh"; sensitive.mkdir()
    assert client.post("/api/folders", json={"path": str(sensitive)}).status_code == 403


def test_sample_index_and_search_flow(client):
    import time
    r = client.post("/api/sample/index")
    assert r.status_code == 200
    for _ in range(120):
        p = client.get("/api/index/progress").get_json()
        if p["state"] in ("done", "error", "cancelled"):
            break
        time.sleep(1)
    assert p["state"] == "done", p
    dash = client.get("/api/dashboard").get_json()
    assert dash["total_files"] >= 13
    out = client.get("/api/search", query_string={"q": "ميزانية الرحلة", "mode": "hybrid"}).get_json()
    assert out["results"] and "ميزانية" in out["results"][0]["name"]
    assert out["results"][0]["why"]
    # Invalid input -> readable Arabic JSON error.
    bad = client.get("/api/search", query_string={"q": ""})
    assert bad.status_code == 400 and bad.get_json()["error"]
    bad2 = client.get("/api/search", query_string={"q": "x", "mode": "nope"})
    assert bad2.status_code == 400
    # Duplicates + history endpoints.
    assert client.get("/api/duplicates").status_code == 200
    assert client.get("/api/history").status_code == 200
    # Open action rejects non-indexed ids.
    assert client.post("/api/open", json={"file_id": 999999, "action": "file"}).status_code == 404
    assert client.post("/api/open", json={"file_id": "x", "action": "evil"}).status_code == 400
