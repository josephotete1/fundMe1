from fastapi.testclient import TestClient

from fundme.api import create_app
from fundme.config import Settings


# Check public readiness separately from the protected metrics endpoint used by operators.
def test_readiness_and_metrics_protect_private_operational_data(tmp_path):
    secret = "monitoring-token-with-at-least-32-characters"
    app = create_app(
        Settings(
            environment="test", database_path=tmp_path / "monitor.sqlite3", metrics_token=secret
        )
    )
    with TestClient(app) as client:
        assert client.get("/health/ready").json() == {"status": "ready"}
        assert client.get("/metrics").status_code == 401
        response = client.get("/metrics", headers={"Authorization": f"Bearer {secret}"})
        assert response.status_code == 200
        assert "fundme_http_requests_total" in response.text
        assert "/health/ready" in response.text
        assert secret not in response.text
        assert response.headers["Cache-Control"] == "no-store"


def test_metrics_are_disabled_without_configuration(tmp_path):
    with TestClient(
        create_app(Settings(environment="test", database_path=tmp_path / "empty.sqlite3"))
    ) as client:
        assert client.get("/metrics").status_code == 404
