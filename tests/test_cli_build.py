# tests/test_cli_build.py
# NOTE (controller-approved deviation from plan):
#   The fixture repo_min has NO rename swap for `report_stg`, so `dw.report`
#   never enters the graph as a real table. The plan's assertion on
#   `dw.report.total` was replaced with an assertion on `dw.orders.amount`,
#   which DOES inline through the orders_stg swap to src_sales.
import json, duckdb
from pathlib import Path
from vcl.cli import main

FIX = Path(__file__).parent / "fixtures" / "repo_min"

def test_build_end_to_end_ddl_only(tmp_path):
    art = tmp_path / "art.duckdb"
    rep = tmp_path / "report.json"
    snap = FIX / "catalog.snapshot.json"
    rc = main(["build", "--repo", str(FIX), "--out", str(art), "--report", str(rep),
               "--catalog", str(snap)])
    assert rc == 0
    con = duckdb.connect(str(art), read_only=True)
    # stg preserved + swap edge present
    staging = con.execute("SELECT is_staging FROM tables WHERE id='dw.orders_stg'").fetchone()
    assert staging and staging[0] is True
    swaps = con.execute("SELECT count(*) FROM table_edges WHERE transform_kind='swap'").fetchone()[0]
    assert swaps >= 1
    # dw.orders.amount inlines through the orders_stg swap back to src_sales
    # (controller-approved replacement for the plan's dw.report.total assertion)
    sql = con.execute("SELECT recreate_sql FROM columns WHERE id='dw.orders.amount'").fetchone()
    assert sql and sql[0] is not None
    assert "src_sales" in sql[0].lower()        # reaches source through the stg swap
    import sqlglot, vcl.sql.dialect              # noqa: F401
    sqlglot.parse_one(sql[0], read="vertica")    # valid SQL (raises if not)
    report = json.loads(rep.read_text())
    assert "unresolved" in report

def test_build_missing_repo_returns_2(tmp_path):
    rc = main(["build", "--repo", str(tmp_path / "nope"), "--out", str(tmp_path / "a.duckdb")])
    assert rc == 2

def test_param_repo_builds_two_targets_and_flags_missing(tmp_path):
    art = tmp_path / "art.duckdb"
    rep = tmp_path / "report.json"
    repo = Path(__file__).parent / "fixtures" / "repo_params"
    snap = repo / "catalog.snapshot.json"
    rc = main(["build", "--repo", str(repo), "--out", str(art),
               "--report", str(rep), "--catalog", str(snap)])
    assert rc == 0
    con = duckdb.connect(str(art), read_only=True)
    tables = {r[0] for r in con.execute("SELECT id FROM tables").fetchall()}
    assert "dw.a" in tables and "dw.b" in tables          # two-operator split resolved
    # :date bind preserved in the reconstructed SQL
    rec = con.execute("SELECT recreate_sql FROM columns WHERE id='dw.a.id'").fetchone()
    assert rec and rec[0] and ":date" in rec[0]
    con.close()
    report = json.loads(rep.read_text())
    assert any("{{params.missing}}" in u.get("error", "") for u in report["unresolved"])


def test_build_uses_catalog_snapshot_types(tmp_path):
    art = tmp_path / "art.duckdb"
    snap = Path(__file__).parent / "fixtures" / "catalog_min.snapshot.json"
    rc = main(["build", "--repo", str(FIX), "--out", str(art),
               "--catalog", str(snap)])
    assert rc == 0
    con = duckdb.connect(str(art), read_only=True)
    # The snapshot declares order_id as BIGINT; the DDL fallback says INT.
    # Snapshot is primary, so BIGINT must win.
    dt = con.execute(
        "SELECT data_type FROM columns WHERE id='dw.orders.order_id'").fetchone()
    assert dt and dt[0] == "BIGINT"
