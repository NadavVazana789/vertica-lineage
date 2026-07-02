"""End-to-end coverage for the generated examples/dialect_demo showcase.

Regenerates the demo into a tmp dir, builds it through the real CLI, and
asserts the graph, parameterization, staging swaps, Vertica-construct lineage,
and that broken stray .py files are flagged unresolved without failing the build.
Also guards that the committed artifacts match the generator output (no drift).
"""
import json
import re
from pathlib import Path

from vcl.cli import main
from vcl.viewer.repository import ArtifactRepository

GEN = Path(__file__).resolve().parents[1] / "examples" / "dialect_demo" / "generate.py"


def _load_generate():
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location("dialect_demo_generate", GEN)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _build(tmp_path):
    mod = _load_generate()
    repo = tmp_path / "repo"
    mod.generate(repo)
    out = tmp_path / "lineage.duckdb"
    rep = tmp_path / "report.json"
    rc = main(["build", "--repo", str(repo), "--out", str(out),
               "--report", str(rep), "--catalog", str(repo / "catalog.snapshot.json")])
    return rc, out, json.loads(rep.read_text()), mod


def test_generates_and_builds_clean(tmp_path):
    rc, out, report, mod = _build(tmp_path)
    assert rc == 0
    r = ArtifactRepository(str(out))
    try:
        # the one seed pipeline's target table made it into the graph
        assert "sales.orders_daily" in {t["id"] for t in r.tables()}
    finally:
        r.close()


def test_both_param_styles_resolve_to_edges(tmp_path):
    rc, out, report, mod = _build(tmp_path)
    assert rc == 0
    # both a qualified-style and a split-style pipeline exist in the catalog
    styles = {p.style for p in mod.PIPELINES}
    assert {"split", "qualified"} <= styles
    # no literal schema.table leaked into any generated SQL (all refs are params)
    repo = tmp_path / "repo"
    for sql_file in (repo / "sql").glob("*.sql"):
        text = sql_file.read_text()
        assert "{{params." in text, f"{sql_file.name} has no param refs"
        stripped = re.sub(r"\{\{params\.[^}]+\}\}", "", text)
        leaked = re.search(r"\b(sales|web|finance|metrics|iot|analytics|mart|dba)\.\w+", stripped)
        assert leaked is None, f"{sql_file.name} has a literal schema.table: {leaked.group(0)}"
    r = ArtifactRepository(str(out))
    try:
        ids = {t["id"] for t in r.tables()}
        # split-style target resolved into the graph
        assert "web.page_views_daily" in ids
        # its column inlines back to the split-style source
        rec = r.get_recreate_sql("web.page_views_daily.views")
        assert rec and "page_hits" in rec.lower()
    finally:
        r.close()


def test_staging_swap_present(tmp_path):
    import duckdb
    rc, out, report, mod = _build(tmp_path)
    assert rc == 0
    con = duckdb.connect(str(out), read_only=True)
    try:
        stg = con.execute(
            "SELECT is_staging FROM tables WHERE id='sales.customers_stg'").fetchone()
        assert stg and stg[0] is True
        swaps = con.execute(
            "SELECT count(*) FROM table_edges WHERE transform_kind='swap'").fetchone()[0]
        assert swaps >= 1
    finally:
        con.close()


def test_full_catalog_scale_and_signature_lineage(tmp_path):
    rc, out, report, mod = _build(tmp_path)
    assert rc == 0
    # "many DAGs": one dag_id per pipeline, ~28
    dag_ids = {p.dag_id for p in mod.PIPELINES}
    assert len(dag_ids) >= 24
    r = ArtifactRepository(str(out))
    try:
        ids = {t["id"] for t in r.tables()}
        # TIMESERIES gap-fill target inlines back to its source time series
        assert "metrics.sensor_gap_filled" in ids
        gap = r.get_recreate_sql("metrics.sensor_gap_filled.reading_val")
        assert gap and "readings_raw" in gap.lower()
        # MATCH funnel target present with lineage
        assert "analytics.clickstream_funnel" in ids
        assert r.get_recreate_sql("analytics.clickstream_funnel.match_id") is not None
    finally:
        r.close()


def test_stray_py_flagged_but_build_clean(tmp_path):
    rc, out, report, mod = _build(tmp_path)
    assert rc == 0                                   # broken .py do NOT fail the build
    repo = tmp_path / "repo"
    # benign non-DAG files exist and were ignored (build still rc=0, no crash)
    assert (repo / "dags" / "_helpers.py").exists()
    assert (repo / "dags" / "config.py").exists()
    # both broken files are flagged unresolved with a clear reason
    errs = " ".join(u.get("error", "") for u in report["unresolved"])
    assert "unparseable Python" in errs
    assert "broken_dag.py" in errs
    assert "bad_encoding_dag.py" in errs


def test_committed_tree_matches_generator(tmp_path):
    """The committed dags/sql/snapshot must equal a fresh regeneration."""
    mod = _load_generate()
    committed = GEN.parent
    fresh = tmp_path / "fresh"
    mod.generate(fresh)
    for sub in ("dags", "sql"):
        c = {p.name: p.read_bytes() for p in (committed / sub).iterdir() if p.is_file()}
        f = {p.name: p.read_bytes() for p in (fresh / sub).iterdir() if p.is_file()}
        assert c == f, f"committed {sub}/ differs from generator output — rerun generate.py"
    assert (committed / "catalog.snapshot.json").read_bytes() == \
           (fresh / "catalog.snapshot.json").read_bytes(), \
           "committed catalog.snapshot.json is stale — rerun generate.py"
