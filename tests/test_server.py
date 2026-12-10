import importlib
import io

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PITCH_ANALYZER_DATA", str(tmp_path))
    import pitch_analyzer.server as server
    importlib.reload(server)
    with TestClient(server.app) as c:
        yield c


def test_health_and_page(client):
    assert client.get("/api/health").json() == {"ok": True}
    r = client.get("/")
    assert r.status_code == 200 and "Pitch Analyzer" in r.text


def test_empty_history(client):
    assert client.get("/api/analyses").json() == []


def test_rejects_non_video(client):
    r = client.post("/api/analyses", files={"file": ("notes.txt", io.BytesIO(b"hi"), "text/plain")})
    assert r.status_code == 400


def test_rejects_unreadable_video(client):
    r = client.post("/api/analyses", files={"file": ("clip.mov", io.BytesIO(b"not a video"), "video/quicktime")})
    assert r.status_code == 400
    assert client.get("/api/analyses").json() == []  # nothing left behind


def test_unknown_and_malformed_ids(client):
    assert client.get("/api/analyses/0123456789ab").status_code == 404
    assert client.get("/api/analyses/..%2F..%2Fetc").status_code == 404
    assert client.get("/api/analyses/0123456789ab/files/meta.json").status_code == 404
