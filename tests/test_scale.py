"""Scale / stress coverage:
  * many schemas (60+),
  * wide tables (50+ columns) feeding wide tables down a multi-layer chain,
  * the Vertica analytic ``LIMIT n OVER (...)`` clause.

Built as 6 parallel chains of 10 layers (= 60 schemas). Every table is named 't'
(same name reused across schemas, as real warehouses do) to exercise recreate
CTE-alias disambiguation at depth.
"""
import json
import time
from pathlib import Path

from vcl.cli import main
from vcl.viewer.repository import ArtifactRepository

N_CHAINS = 6
DEPTH = 10           # layers per chain -> N_CHAINS * DEPTH = 60 schemas
N_COLS = 50


def _gen_repo(root: Path):
    (root / "dags").mkdir(parents=True)
    (root / "sql").mkdir()
    cols = [f"c{i:02d}" for i in range(N_COLS)]
    collist = ", ".join(cols)

    sql, tables = [], {}
    coldefs = [{"name": c, "data_type": "INT", "ordinal": i + 1} for i, c in enumerate(cols)]
    for k in range(N_CHAINS):
        schemas = [f"src_c{k}"] + [f"wh_c{k}_{j}" for j in range(1, DEPTH)]
        for j, sch in enumerate(schemas):
            tables[f"{sch}.t"] = coldefs
            if j > 0:
                sql.append(f"INSERT INTO {sch}.t SELECT {collist} FROM {schemas[j-1]}.t;")

    tables["src_c0.topk"] = [
        {"name": cols[0], "data_type": "INT", "ordinal": 1},
        {"name": cols[1], "data_type": "INT", "ordinal": 2}]
    sql.append(
        f"INSERT INTO src_c0.topk SELECT {cols[0]}, {cols[1]} FROM src_c0.t "
        f"LIMIT 1 OVER (PARTITION BY {cols[0]} ORDER BY {cols[1]} DESC);")

    (root / "sql" / "build.sql").write_text("\n".join(sql), encoding="utf-8")
    (root / "dags" / "build.py").write_text(
        "from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator\n"
        "op = SQLExecuteQueryOperator(task_id='build', dag_id='scale', sql='sql/build.sql')\n",
        encoding="utf-8")
    (root / "catalog.snapshot.json").write_text(
        json.dumps({"catalog_snapshot": {"version": 1, "tables": tables}}), encoding="utf-8")


def test_scale_many_schemas_wide_chains(tmp_path, capsys):
    repo = tmp_path / "repo"
    _gen_repo(repo)
    out = tmp_path / "lineage.duckdb"

    t0 = time.time()
    snap = repo / "catalog.snapshot.json"
    rc = main(["build", "--repo", str(repo), "--out", str(out), "--catalog", str(snap)])
    dur = time.time() - t0
    assert rc == 0

    r = ArtifactRepository(str(out))
    try:
        report = r.build_report()
        assert report["unresolved"] == []
        assert report["unresolved_star"] == []
        assert report["cycles"] == []

        assert len(r.schemas()) >= N_CHAINS * DEPTH         # >= 60 schemas
        n_tables = len(r.tables())

        # deepest layer of chain 0 still inlines all the way back to its source,
        # even though every table in the chain is named 't' (alias disambiguation)
        deep = f"wh_c0_{DEPTH-1}.t.c00"
        rec = r.get_recreate_sql(deep)
        assert rec and "src_c0" in rec
        # the chain did not collapse: recreate references the deepest source table
        assert "src_c0.t" in rec

        # upstream table graph from the deepest table reaches the source table
        g = r.table_graph(f"wh_c0_{DEPTH-1}.t", direction="upstream")
        assert "src_c0.t" in {n["id"] for n in g["nodes"]}

        # the Vertica LIMIT .. OVER statement produced lineage without crashing
        assert r.get_recreate_sql("src_c0.topk.c00") is not None
    finally:
        r.close()

    with capsys.disabled():
        print(f"\n[scale] {N_CHAINS*DEPTH} schemas, {N_COLS}-col tables, "
              f"{n_tables} tables built in {dur:.1f}s")
