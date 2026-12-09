"""/metrics exposes request counts and latency, labelled by route template."""
from fastapi.testclient import TestClient

from common import web


def make_client(service: str) -> TestClient:
    app = web.create_app(service)

    @app.get("/items/{item_id}")
    def item(item_id: int):
        return {"id": item_id}

    return TestClient(app)


def test_metrics_endpoint_returns_prometheus_text():
    client = make_client("testsvc")
    response = client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "http_requests_total" in response.text


def test_requests_are_counted_by_route_template():
    client = make_client("countsvc")
    client.get("/items/1")
    client.get("/items/2")
    text = client.get("/metrics").text
    assert 'http_requests_total{method="GET",route="/items/{item_id}",service="countsvc",status="200"} 2.0' in text


def test_health_and_metrics_are_not_counted():
    client = make_client("quietsvc")
    client.get("/health")
    client.get("/metrics")
    assert 'service="quietsvc"' not in client.get("/metrics").text
