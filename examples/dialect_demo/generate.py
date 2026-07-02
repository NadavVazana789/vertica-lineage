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
from dataclasses import dataclass, field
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
]


def _snapshot(pipelines: list[Pipeline]) -> dict:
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
    for p in PIPELINES:
        sql, params = render_pipeline(p)
        (root / "sql" / f"{p.name}.sql").write_text(sql + "\n", encoding="utf-8")
        (root / "dags" / f"{p.name}.py").write_text(dag_source(p, params), encoding="utf-8")
    (root / "catalog.snapshot.json").write_text(
        json.dumps(_snapshot(PIPELINES), indent=2), encoding="utf-8")
    print(f"generated {len(PIPELINES)} pipelines under {root}")


if __name__ == "__main__":
    generate(Path(__file__).parent)
