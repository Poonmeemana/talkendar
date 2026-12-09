from fastapi.testclient import TestClient

from api.index import app


def test_health():
    res = TestClient(app).get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"ok": True}
