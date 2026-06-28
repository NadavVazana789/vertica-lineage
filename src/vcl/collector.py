from __future__ import annotations
import ast
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from vcl.model import Origin
from vcl.render import render_params


@dataclass
class RawSqlUnit:
    sql: str
    origin: Origin
    seq: int
    unresolved_reason: Optional[str] = None


def _split_statements(sql: str):
    # naive ';' split is fine for the org's statement-per-line ETL style
    return [s.strip() for s in sql.split(";") if s.strip()]


def _literal_str(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _literal_params(node) -> dict:
    """Extract a literal {str: str} dict from an ast.Dict; skip non-literal entries."""
    out: dict = {}
    if isinstance(node, ast.Dict):
        for k, v in zip(node.keys, node.values):
            ks, vs = _literal_str(k), _literal_str(v)
            if ks is not None and vs is not None:
                out[ks] = vs
    return out


def _emit(text: str, params: dict, origin: Origin, out: list, counter: list):
    rendered, missing = render_params(text, params)
    reason = None
    if missing:
        keys = ", ".join("{{params.%s}}" % m for m in missing)
        reason = (f"unresolved param(s) {keys} "
                  f"(file={origin.file}, dag={origin.dag_id}, task={origin.task_id})")
    for stmt in _split_statements(rendered):
        # only the statements that still carry an unrendered placeholder are unresolved
        out.append(RawSqlUnit(sql=stmt, origin=origin, seq=counter[0],
                              unresolved_reason=(reason if "{{" in stmt else None)))
        counter[0] += 1


def _collect_sql_file(path: Path, repo_root: Path, out: list, counter: list):
    rel = str(path.relative_to(repo_root))
    for stmt in _split_statements(path.read_text(encoding="utf-8")):
        out.append(RawSqlUnit(sql=stmt, origin=Origin(file=rel), seq=counter[0]))
        counter[0] += 1


def _collect_dag_file(path: Path, repo_root: Path, out: list, counter: list, referenced: set):
    rel = str(path.relative_to(repo_root))
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call)
                and getattr(node.func, "id", None) == "SQLExecuteQueryOperator"):
            continue
        kwargs = {k.arg: k.value for k in node.keywords}
        sql_val = _literal_str(kwargs.get("sql"))
        if sql_val is None:
            continue  # only literal sql= supported
        dag_id = _literal_str(kwargs.get("dag_id"))
        task_id = _literal_str(kwargs.get("task_id"))
        params = _literal_params(kwargs.get("params"))
        if sql_val.endswith(".sql"):
            referenced.add(sql_val.replace("\\", "/"))
            origin = Origin(file=sql_val, dag_id=dag_id, task_id=task_id)
            sql_path = repo_root / sql_val
            if not sql_path.is_file():
                out.append(RawSqlUnit(
                    sql="", origin=origin, seq=counter[0],
                    unresolved_reason=f"sql file not found: {sql_val} (dag={dag_id}, task={task_id})"))
                counter[0] += 1
                continue
            _emit(sql_path.read_text(encoding="utf-8"), params, origin, out, counter)
        else:
            _emit(sql_val, params, Origin(file=rel, dag_id=dag_id, task_id=task_id),
                  out, counter)


def collect(repo_root: str) -> list[RawSqlUnit]:
    root = Path(repo_root)
    out: list = []
    counter = [0]
    referenced: set = set()
    # DAGs first, so we know which .sql files an operator runs.
    for path in sorted(root.rglob("*.py")):
        _collect_dag_file(path, root, out, counter, referenced)
    # Standalone .sql NOT run by an operator (retained until the Task 4 cutover).
    for path in sorted(root.rglob("*.sql")):
        rel = str(path.relative_to(root)).replace("\\", "/")
        if rel in referenced:
            continue
        _collect_sql_file(path, root, out, counter)
    return out
