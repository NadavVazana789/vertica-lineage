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


def test_column_graph_endpoint(built_artifact):
    c = _client(built_artifact)
    g = c.get("/api/columns/dw.report_stg.total/graph?direction=upstream").json()
    assert {n["id"] for n in g["nodes"]} >= {"dw.orders.amount", "src_sales.orders_raw.amount"}
    assert c.get("/api/columns/dw.nope.col/graph").status_code == 404
    assert c.get("/api/columns/dw.report_stg.total/graph?direction=x").status_code == 422

def test_table_column_graph_endpoint(built_artifact):
    c = _client(built_artifact)
    g = c.get("/api/tables/dw.report_stg/column-graph?direction=upstream").json()
    assert g["focus"] == "dw.report_stg"
    assert {n["id"] for n in g["nodes"]} >= {"dw.report_stg.total", "dw.report_stg.order_id"}
    assert c.get("/api/tables/dw.nope/column-graph").status_code == 404

def test_recreate_endpoint(built_artifact):
    c = _client(built_artifact)
    body = c.get("/api/columns/dw.report_stg.total/recreate").json()
    assert body["recreate_sql"].upper().startswith("WITH")
    # exists but unproduced -> recreate_sql null, still 200
    src = c.get("/api/columns/src_sales.orders_raw.amount/recreate")
    assert src.status_code == 200 and src.json()["recreate_sql"] is None
    # missing column -> 404
    assert c.get("/api/columns/dw.nope.col/recreate").status_code == 404

def test_hop_endpoint(built_artifact):
    c = _client(built_artifact)
    hop = c.get("/api/column-edges/hop?src=dw.orders.amount&dst=dw.report_stg.total").json()
    assert "SUM(" in hop["hop_sql"]
    swap = c.get("/api/column-edges/hop?src=dw.orders_stg.amount&dst=dw.orders.amount").json()
    assert swap["transform_kind"] == "swap" and swap["hop_sql"] is None
    assert c.get("/api/column-edges/hop?src=a.b.c&dst=d.e.f").status_code == 404
