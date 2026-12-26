from fastapi.testclient import TestClient
from app_server.api.app import app

def test_healthz():
    client = TestClient(app)
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert "X-Trace-Id" in response.headers
