# tests/test_viewer_api.py
from fastapi.testclient import TestClient
from vcl.viewer.repository import ArtifactRepository
from vcl.viewer.app import create_app


def _client(path):
    return TestClient(create_app(ArtifactRepository(path)))


def test_health(built_artifact):
    r = _client(built_artifact).get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["timestamp"]
    assert "no_swap" in body["report"]


def test_schemas(built_artifact):
    r = _client(built_artifact).get("/api/schemas")
    assert r.status_code == 200
    assert r.json() == ["dw", "src_sales"]


def test_tables_browse_and_filters(built_artifact):
    c = _client(built_artifact)
    ids = {t["id"] for t in c.get("/api/tables").json()}
    assert "dw.orders" in ids and "dw.orders_stg" not in ids
    assert {t["id"] for t in c.get("/api/tables?schema=dw").json()} == {"dw.orders"}
    assert {t["id"] for t in c.get("/api/tables?q=ORDERS_RAW").json()} == {"src_sales.orders_raw"}
