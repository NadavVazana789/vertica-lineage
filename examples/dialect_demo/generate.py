r"""Generate examples/dialect_demo — a many-DAG, Vertica-dialect showcase.

Every table reference is parameterized ({{params.*}}); ~half the pipelines use
a split schema/table param style and half a single qualified 'schema.table'
param. See docs/superpowers/specs/2026-07-02-dialect-demo-design.md.

Regenerate + build + serve (from project root):
    .\.venv\Scripts\python.exe examples\dialect_demo\generate.py
    .\.venv\Scripts\vcl.exe build --repo examples\dialect_demo --out examples\dialect_demo\lineage.duckdb --catalog examples\dialect_demo\catalog.snapshot.json
    .\.venv\Scripts\vcl.exe serve --artifact examples\dialect_demo\lineage.duckdb
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Table:
    schema: str
    table: str
    cols: list[tuple[str, str]]  # (name, vertica_type)

    @property
    def fq(self) -> str:
        return f"{self.schema}.{self.table}"


@dataclass
class Pipeline:
    dag_id: str
    name: str                       # file stem, e.g. "01_orders_daily"
    style: str                      # "split" | "qualified"
    roles: dict[str, Table]
    sql_template: str               # str.format placeholders: {tgt} {src} ...


def _ref(role: str, style: str) -> str:
    if style == "split":
        return f"{{{{params.{role}_schema}}}}.{{{{params.{role}_table}}}}"
    return f"{{{{params.{role}}}}}"


def render_pipeline(p: Pipeline) -> tuple[str, dict[str, str]]:
    params: dict[str, str] = {}
    refs: dict[str, str] = {}
    for role, tbl in p.roles.items():
        refs[role] = _ref(role, p.style)
        if p.style == "split":
            params[f"{role}_schema"] = tbl.schema
            params[f"{role}_table"] = tbl.table
        else:
            params[role] = tbl.fq
    return p.sql_template.format(**refs), params


def dag_source(p: Pipeline, params: dict) -> str:
    return (
        "from airflow.providers.common.sql.operators.sql import "
        "SQLExecuteQueryOperator\n\n"
        f"op = SQLExecuteQueryOperator(\n"
        f"    task_id={p.dag_id!r}, dag_id={p.dag_id!r},\n"
        f"    sql={f'sql/{p.name}.sql'!r}, params={params!r})\n"
    )


PIPELINES: list[Pipeline] = [
    Pipeline(
        dag_id="orders_daily", name="01_orders_daily", style="qualified",
        roles={
            "tgt": Table("sales", "orders_daily",
                         [("order_date", "TIMESTAMP"), ("amount", "NUMERIC")]),
            "src": Table("sales", "orders_raw",
                         [("order_date", "TIMESTAMP"), ("amount", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT order_date, SUM(amount) AS amount\n"
            "FROM {src}\n"
            "GROUP BY order_date;"
        ),
    ),
    Pipeline(
        dag_id="page_views_daily", name="02_page_views_daily", style="split",
        roles={
            "tgt": Table("web", "page_views_daily",
                         [("view_date", "TIMESTAMP"), ("views", "BIGINT")]),
            "src": Table("web", "page_hits",
                         [("view_date", "TIMESTAMP"), ("hit_id", "BIGINT")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT view_date, COUNT(hit_id) AS views\n"
            "FROM {src}\n"
            "GROUP BY view_date;"
        ),
    ),
    Pipeline(
        dag_id="customers_upsert", name="03_customers_upsert", style="split",
        roles={
            "tgt": Table("sales", "customers",
                         [("customer_id", "INT"), ("full_name", "VARCHAR"), ("country", "VARCHAR")]),
            "tgt_stg": Table("sales", "customers_stg",
                             [("customer_id", "INT"), ("full_name", "VARCHAR"), ("country", "VARCHAR")]),
            "src": Table("sales", "customers_raw",
                         [("customer_id", "INT"), ("full_name", "VARCHAR"), ("country", "VARCHAR")]),
        },
        sql_template=(
            "INSERT INTO {tgt_stg}\n"
            "SELECT customer_id, full_name, country\n"
            "FROM {src};\n\n"
            "ALTER TABLE {tgt}, {tgt_stg}\n"
            "    RENAME TO {tgt_stg}, {tgt};"
        ),
    ),
    # ---- iot / sensors ----
    Pipeline(
        dag_id="sensor_gap_fill", name="04_sensor_gap_fill", style="qualified",
        roles={
            "tgt": Table("metrics", "sensor_gap_filled",
                         [("slice_ts", "TIMESTAMP"), ("reading_val", "NUMERIC")]),
            "src": Table("iot", "readings_raw",
                         [("reading_ts", "TIMESTAMP"), ("reading_val", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT slice_ts, TS_FIRST_VALUE(reading_val) AS reading_val\n"
            "FROM {src}\n"
            "TIMESERIES slice_ts AS '1 minute' OVER (ORDER BY reading_ts);"
        ),
    ),
    Pipeline(
        dag_id="sensor_interpolate", name="05_sensor_interpolate", style="split",
        roles={
            "tgt": Table("metrics", "sensor_joined",
                         [("reading_ts", "TIMESTAMP"), ("reading_val", "NUMERIC"), ("threshold", "NUMERIC")]),
            "src": Table("iot", "readings_raw",
                         [("reading_ts", "TIMESTAMP"), ("reading_val", "NUMERIC")]),
            "src2": Table("iot", "thresholds",
                          [("threshold_ts", "TIMESTAMP"), ("threshold", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT r.reading_ts, r.reading_val, t.threshold\n"
            "FROM {src} r\n"
            "FULL OUTER JOIN {src2} t\n"
            "  ON r.reading_ts INTERPOLATE PREVIOUS VALUE t.threshold_ts;"
        ),
    ),
    Pipeline(
        dag_id="sensor_dwell", name="06_sensor_dwell", style="qualified",
        roles={
            "tgt": Table("metrics", "sensor_dwell",
                         [("reading_ts", "TIMESTAMP"), ("dwell_days", "INT")]),
            "src": Table("iot", "readings_raw",
                         [("reading_ts", "TIMESTAMP"), ("first_ts", "TIMESTAMP")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT reading_ts, DATEDIFF('day', first_ts, reading_ts) AS dwell_days\n"
            "FROM {src};"
        ),
    ),
    Pipeline(
        dag_id="sensor_delta", name="07_sensor_delta", style="split",
        roles={
            "tgt": Table("metrics", "sensor_delta",
                         [("reading_ts", "TIMESTAMP"), ("delta_val", "NUMERIC")]),
            "src": Table("iot", "readings_raw",
                         [("reading_ts", "TIMESTAMP"), ("reading_val", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT reading_ts,\n"
            "       reading_val - LAG(reading_val) OVER (ORDER BY reading_ts) AS delta_val\n"
            "FROM {src};"
        ),
    ),
    # ---- web / clickstream ----
    Pipeline(
        dag_id="clickstream_funnel", name="08_clickstream_funnel", style="qualified",
        roles={
            "tgt": Table("analytics", "clickstream_funnel",
                         [("user_id", "INT"), ("match_id", "INT")]),
            "src": Table("web", "clicks",
                         [("user_id", "INT"), ("event_ts", "TIMESTAMP"), ("page", "VARCHAR")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT user_id, MATCH_ID() AS match_id\n"
            "FROM {src}\n"
            "MATCH (PARTITION BY user_id ORDER BY event_ts\n"
            "  DEFINE land AS page = 'landing', buy AS page = 'checkout'\n"
            "  PATTERN p AS (land buy));"
        ),
    ),
    Pipeline(
        dag_id="clickstream_funnel_q", name="09_clickstream_funnel_q", style="split",
        roles={
            "tgt": Table("analytics", "clickstream_funnel_q",
                         [("user_id", "INT"), ("event_name", "VARCHAR")]),
            "src": Table("web", "clicks",
                         [("user_id", "INT"), ("event_ts", "TIMESTAMP"), ("page", "VARCHAR")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT user_id, EVENT_NAME() AS event_name\n"
            "FROM {src}\n"
            "MATCH (PARTITION BY user_id ORDER BY event_ts\n"
            "  DEFINE land AS page = 'landing', mid AS page = 'browse', buy AS page = 'checkout'\n"
            "  PATTERN p AS (land mid* buy));"
        ),
    ),
    Pipeline(
        dag_id="top_pages", name="10_top_pages", style="qualified",
        roles={
            "tgt": Table("analytics", "top_pages",
                         [("page", "VARCHAR"), ("hits", "BIGINT")]),
            "src": Table("web", "page_hits_daily",
                         [("page", "VARCHAR"), ("hits", "BIGINT")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT page, hits\n"
            "FROM {src}\n"
            "LIMIT 10 OVER (PARTITION BY page ORDER BY hits DESC);"
        ),
    ),
    Pipeline(
        dag_id="sessionize", name="11_sessionize", style="split",
        roles={
            "tgt": Table("analytics", "sessions",
                         [("user_id", "INT"), ("event_ts", "TIMESTAMP"), ("seq", "INT")]),
            "src": Table("web", "clicks",
                         [("user_id", "INT"), ("event_ts", "TIMESTAMP")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT user_id, event_ts,\n"
            "       ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY event_ts) AS seq\n"
            "FROM {src};"
        ),
    ),
    # ---- sales / orders ----
    Pipeline(
        dag_id="orders_merge", name="12_orders_merge", style="qualified",
        roles={
            "tgt": Table("sales", "orders",
                         [("order_id", "INT"), ("customer_id", "INT"), ("amount", "NUMERIC"), ("country", "VARCHAR")]),
            "src": Table("sales", "orders_delta",
                         [("order_id", "INT"), ("amount", "NUMERIC")]),
        },
        sql_template=(
            "MERGE INTO {tgt} t\n"
            "USING {src} s ON t.order_id = s.order_id\n"
            "WHEN MATCHED THEN UPDATE SET amount = s.amount\n"
            "WHEN NOT MATCHED THEN INSERT (order_id, amount) VALUES (s.order_id, s.amount);"
        ),
    ),
    Pipeline(
        dag_id="orders_enrich", name="13_orders_enrich", style="split",
        roles={
            "tgt": Table("sales", "orders",
                         [("order_id", "INT"), ("country", "VARCHAR")]),
            "src": Table("sales", "customers",
                         [("customer_id", "INT"), ("country", "VARCHAR")]),
        },
        sql_template=(
            "UPDATE {tgt} t\n"
            "SET country = s.country\n"
            "FROM {src} s\n"
            "WHERE t.order_id = s.customer_id;"
        ),
    ),
    Pipeline(
        dag_id="order_facts", name="14_order_facts", style="qualified",
        roles={
            "tgt": Table("sales", "order_facts",
                         [("order_id", "INT"), ("customer_id", "INT"), ("amount", "NUMERIC")]),
            "src": Table("sales", "orders",
                         [("order_id", "INT"), ("customer_id", "INT"), ("amount", "NUMERIC")]),
            "src2": Table("sales", "customers",
                          [("customer_id", "INT"), ("country", "VARCHAR")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "WITH joined AS (\n"
            "  SELECT o.order_id, o.customer_id, o.amount\n"
            "  FROM {src} o JOIN {src2} c ON o.customer_id = c.customer_id)\n"
            "SELECT order_id, customer_id, amount FROM joined;"
        ),
    ),
    Pipeline(
        dag_id="order_rank", name="15_order_rank", style="split",
        roles={
            "tgt": Table("sales", "order_rank",
                         [("customer_id", "INT"), ("amount", "NUMERIC"), ("rnk", "INT")]),
            "src": Table("sales", "orders",
                         [("customer_id", "INT"), ("amount", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT customer_id, amount,\n"
            "       RANK() OVER (PARTITION BY customer_id ORDER BY amount DESC) AS rnk\n"
            "FROM {src};"
        ),
    ),
    Pipeline(
        dag_id="revenue_upsert", name="16_revenue_upsert", style="qualified",
        roles={
            "tgt": Table("sales", "revenue",
                         [("customer_id", "INT"), ("revenue", "NUMERIC")]),
            "tgt_stg": Table("sales", "revenue_stg",
                             [("customer_id", "INT"), ("revenue", "NUMERIC")]),
            "src": Table("sales", "order_facts",
                         [("customer_id", "INT"), ("amount", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt_stg}\n"
            "SELECT customer_id, SUM(amount) AS revenue\n"
            "FROM {src} GROUP BY customer_id;\n\n"
            "ALTER TABLE {tgt}, {tgt_stg}\n"
            "    RENAME TO {tgt_stg}, {tgt};"
        ),
    ),
    # ---- finance / marts ----
    Pipeline(
        dag_id="ledger_ctas", name="17_ledger_ctas", style="qualified",
        roles={
            "tgt": Table("finance", "ledger",
                         [("account_id", "INT"), ("balance", "NUMERIC")]),
            "src": Table("finance", "postings",
                         [("account_id", "INT"), ("balance", "NUMERIC")]),
        },
        sql_template=(
            "CREATE TABLE {tgt} AS\n"
            "SELECT account_id, SUM(balance) AS balance\n"
            "FROM {src} GROUP BY account_id;"
        ),
    ),
    Pipeline(
        dag_id="ledger_union", name="18_ledger_union", style="split",
        roles={
            "tgt": Table("finance", "all_postings",
                         [("account_id", "INT"), ("amount", "NUMERIC")]),
            "src": Table("finance", "postings_2023",
                         [("account_id", "INT"), ("amount", "NUMERIC")]),
            "src2": Table("finance", "postings_2024",
                          [("account_id", "INT"), ("amount", "NUMERIC")]),
        },
        sql_template=(
            "CREATE TABLE {tgt} AS\n"
            "SELECT account_id, amount FROM {src}\n"
            "UNION ALL\n"
            "SELECT account_id, amount FROM {src2};"
        ),
    ),
    Pipeline(
        dag_id="trial_balance", name="19_trial_balance", style="qualified",
        roles={
            "tgt": Table("finance", "trial_balance",
                         [("account_id", "INT"), ("balance", "NUMERIC")]),
            "src": Table("finance", "ledger",
                         [("account_id", "INT"), ("balance", "NUMERIC")]),
        },
        sql_template=(
            "SELECT account_id, balance INTO {tgt}\n"
            "FROM {src}\n"
            "WHERE balance <> 0;"
        ),
    ),
    Pipeline(
        dag_id="account_consolidate", name="20_account_consolidate", style="split",
        roles={
            "tgt": Table("finance", "accounts",
                         [("account_id", "INT"), ("name", "VARCHAR")]),
            "src": Table("finance", "accounts_us",
                         [("account_id", "INT"), ("name", "VARCHAR")]),
            "src2": Table("finance", "accounts_eu",
                          [("account_id", "INT"), ("name", "VARCHAR")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT account_id, name FROM {src}\n"
            "UNION\n"
            "SELECT account_id, name FROM {src2};"
        ),
    ),
    Pipeline(
        dag_id="fx_normalize", name="21_fx_normalize", style="qualified",
        roles={
            "tgt": Table("finance", "revenue_usd",
                         [("customer_id", "INT"), ("revenue_usd", "NUMERIC")]),
            "src": Table("sales", "revenue",
                         [("customer_id", "INT"), ("revenue", "NUMERIC")]),
            "src2": Table("finance", "fx_rates",
                          [("rate", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT r.customer_id, r.revenue * f.rate AS revenue_usd\n"
            "FROM {src} r CROSS JOIN {src2} f;"
        ),
    ),
    Pipeline(
        dag_id="daily_snapshot", name="22_daily_snapshot", style="split",
        roles={
            "tgt": Table("finance", "revenue_snapshot",
                         [("customer_id", "INT"), ("revenue_usd", "NUMERIC"), ("ntile", "INT")]),
            "src": Table("finance", "revenue_usd",
                         [("customer_id", "INT"), ("revenue_usd", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT customer_id, revenue_usd,\n"
            "       NTILE(4) OVER (ORDER BY revenue_usd DESC) AS ntile\n"
            "FROM {src};"
        ),
    ),
    Pipeline(
        dag_id="customer_360", name="23_customer_360", style="qualified",
        roles={
            "tgt": Table("mart", "customer_360",
                         [("customer_id", "INT"), ("country", "VARCHAR"), ("revenue_usd", "NUMERIC")]),
            "src": Table("sales", "customers",
                         [("customer_id", "INT"), ("country", "VARCHAR")]),
            "src2": Table("finance", "revenue_usd",
                          [("customer_id", "INT"), ("revenue_usd", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT c.customer_id, c.country, r.revenue_usd\n"
            "FROM {src} c LEFT JOIN {src2} r ON c.customer_id = r.customer_id;"
        ),
    ),
    Pipeline(
        dag_id="cohort_ctas_union", name="24_cohort_ctas_union", style="split",
        roles={
            "tgt": Table("mart", "cohorts",
                         [("customer_id", "INT"), ("cohort", "VARCHAR")]),
            "src": Table("mart", "cohorts_new",
                         [("customer_id", "INT"), ("cohort", "VARCHAR")]),
            "src2": Table("mart", "cohorts_returning",
                          [("customer_id", "INT"), ("cohort", "VARCHAR")]),
        },
        sql_template=(
            "CREATE TABLE {tgt} AS\n"
            "SELECT customer_id, cohort FROM {src}\n"
            "UNION ALL\n"
            "SELECT customer_id, cohort FROM {src2};"
        ),
    ),
    # ---- plumbing (no-crash guard): no data-flow lineage, build stays rc=0 ----
    Pipeline(
        dag_id="create_projection", name="25_create_projection", style="qualified",
        roles={"tgt": Table("dba", "orders_proj", [("order_id", "INT")]),
               "src": Table("sales", "orders", [("order_id", "INT")])},
        sql_template="CREATE PROJECTION {tgt} AS SELECT order_id FROM {src};",
    ),
    Pipeline(
        dag_id="grant_select", name="26_grant_select", style="qualified",
        roles={"tgt": Table("sales", "orders", [("order_id", "INT")])},
        sql_template="GRANT SELECT ON {tgt} TO reporting;",
    ),
]


STRAY_PY: dict[str, bytes] = {
    "__init__.py": b"",
    "_helpers.py": (
        b"# non-DAG helper module; the DAG-only collector must ignore this.\n"
        b"def target_table(env: str) -> str:\n"
        b"    return f'{env}_sales.orders'\n"
    ),
    "config.py": b"DEFAULT_RETRIES = 3\nOWNER = 'data-eng'\n",
    # deliberately broken: a SyntaxError -> flagged 'unparseable Python file', build stays rc=0
    "broken_dag.py": b"def oops(:\n    pass\n",
    # deliberately undecodable: non-UTF-8 bytes -> UnicodeDecodeError -> same guard
    "bad_encoding_dag.py": b"\xff\xfe\x00 not utf-8 \x80\x81\n",
}


def _snapshot(pipelines: list[Pipeline]) -> dict:
    # First-occurrence contract: when a table appears in multiple pipelines, only
    # the FIRST occurrence's column list is used. That first occurrence must therefore
    # declare the SUPERSET of all columns any later pipeline reads from it (e.g.
    # sales.orders in orders_merge lists customer_id/country for orders_enrich).
    tables: dict[str, list[dict]] = {}
    for p in pipelines:
        for tbl in p.roles.values():
            if tbl.fq in tables:
                continue
            tables[tbl.fq] = [
                {"name": n, "data_type": t, "ordinal": i + 1}
                for i, (n, t) in enumerate(tbl.cols)
            ]
    return {"catalog_snapshot": {"version": 1, "tables": tables}}


def generate(root: Path) -> None:
    root = Path(root)
    (root / "dags").mkdir(parents=True, exist_ok=True)
    (root / "sql").mkdir(parents=True, exist_ok=True)
    # newline="\n" forces LF on every OS so the byte-for-byte drift guard holds
    # cross-platform (Path.write_text defaults to os.linesep, i.e. CRLF on Windows).
    # STRAY_PY is written via write_bytes below and is already LF.
    for p in PIPELINES:
        sql, params = render_pipeline(p)
        (root / "sql" / f"{p.name}.sql").write_text(sql + "\n", encoding="utf-8", newline="\n")
        (root / "dags" / f"{p.name}.py").write_text(dag_source(p, params), encoding="utf-8", newline="\n")
    for fname, data in STRAY_PY.items():
        (root / "dags" / fname).write_bytes(data)
    (root / "catalog.snapshot.json").write_text(
        json.dumps(_snapshot(PIPELINES), indent=2), encoding="utf-8", newline="\n")
    print(f"generated {len(PIPELINES)} pipelines under {root}")


if __name__ == "__main__":
    generate(Path(__file__).parent)
