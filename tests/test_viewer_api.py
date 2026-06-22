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


def test_table_detail_404(built_artifact):
    c = _client(built_artifact)
    assert c.get("/api/tables/dw.orders").json()["id"] == "dw.orders"
    # staging table is reachable by direct id (graph navigation)
    assert c.get("/api/tables/dw.orders_stg").status_code == 200
    assert c.get("/api/tables/dw.nope").status_code == 404


def test_table_columns(built_artifact):
    c = _client(built_artifact)
    cols = c.get("/api/tables/dw.orders/columns").json()
    assert {x["name"] for x in cols} >= {"order_id", "amount"}
    assert c.get("/api/tables/dw.nope/columns").status_code == 404


def test_table_graph_endpoint(built_artifact):
    c = _client(built_artifact)
    g = c.get("/api/tables/dw.report_stg/graph?direction=upstream").json()
    assert {n["id"] for n in g["nodes"]} >= {"dw.orders", "src_sales.orders_raw"}
    # default direction is both
    assert c.get("/api/tables/dw.orders/graph").status_code == 200
    # invalid direction -> 422
    assert c.get("/api/tables/dw.orders/graph?direction=sideways").status_code == 422
    # missing table -> 404
    assert c.get("/api/tables/dw.nope/graph").status_code == 404
    # wire key must be "schema" (not "schema_") on graph nodes
    assert all("schema" in n for n in g["nodes"])
