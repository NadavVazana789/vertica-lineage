# tests/test_viewer_repository.py
from vcl.viewer.repository import ArtifactRepository

def test_build_meta_and_report(built_artifact):
    repo = ArtifactRepository(built_artifact)
    try:
        meta = repo.build_meta()
        assert "timestamp" in meta and meta["timestamp"]
        report = repo.build_report()
        # report is the JSON build report dict (spec §8) — keys from BuildReport
        assert isinstance(report, dict)
        assert "no_swap" in report and "cycles" in report
    finally:
        repo.close()

def test_schemas_excludes_staging(built_artifact):
    repo = ArtifactRepository(built_artifact)
    try:
        # repo_min has dw.orders (real), src_sales.orders_raw (source),
        # dw.orders_stg + dw.report_stg (staging). Schemas come from non-staging only.
        assert repo.schemas() == ["dw", "src_sales"]
    finally:
        repo.close()

def test_tables_excludes_staging_and_filters(built_artifact):
    repo = ArtifactRepository(built_artifact)
    try:
        ids = {t["id"] for t in repo.tables()}
        assert "dw.orders" in ids
        assert "src_sales.orders_raw" in ids
        assert "dw.orders_stg" not in ids       # staging excluded from browse
        assert "dw.report_stg" not in ids
        # schema filter
        assert {t["id"] for t in repo.tables(schema="dw")} == {"dw.orders"}
        # case-insensitive substring search over id
        assert {t["id"] for t in repo.tables(q="ORDERS_RAW")} == {"src_sales.orders_raw"}
    finally:
        repo.close()

def test_get_table_and_columns(built_artifact):
    repo = ArtifactRepository(built_artifact)
    try:
        # get_table works for staging tables too (graph navigation), case-insensitive
        stg = repo.get_table("DW.ORDERS_STG")
        assert stg is not None and stg["is_staging"] is True
        assert repo.get_table("dw.nope") is None
        cols = repo.get_columns("dw.orders")
        names = {c["name"] for c in cols}
        assert {"order_id", "amount"} <= names
        assert all("recreate_sql" not in c for c in cols)
    finally:
        repo.close()


def test_table_graph_upstream_reaches_src_through_stg_swap(built_artifact):
    repo = ArtifactRepository(built_artifact)
    try:
        g = repo.table_graph("dw.report_stg", direction="upstream")
        node_ids = {n["id"] for n in g["nodes"]}
        # report_stg <- orders <- [swap] orders_stg <- src_sales.orders_raw
        assert {"dw.report_stg", "dw.orders", "dw.orders_stg", "src_sales.orders_raw"} <= node_ids
        kinds = {(e["src"], e["dst"]): e["transform_kind"] for e in g["edges"]}
        assert kinds[("dw.orders_stg", "dw.orders")] == "swap"
        assert kinds[("src_sales.orders_raw", "dw.orders_stg")] == "select"
        # staging node is present and flagged for the SPA badge
        stg = next(n for n in g["nodes"] if n["id"] == "dw.orders_stg")
        assert stg["is_staging"] is True
    finally:
        repo.close()

def test_table_graph_downstream_and_both(built_artifact):
    repo = ArtifactRepository(built_artifact)
    try:
        down = repo.table_graph("src_sales.orders_raw", direction="downstream")
        assert {"dw.orders_stg", "dw.orders", "dw.report_stg"} <= {n["id"] for n in down["nodes"]}
        both = repo.table_graph("dw.orders", direction="both")
        ids = {n["id"] for n in both["nodes"]}
        assert "src_sales.orders_raw" in ids   # upstream
        assert "dw.report_stg" in ids          # downstream
        assert both["focus"] == "dw.orders"
    finally:
        repo.close()
