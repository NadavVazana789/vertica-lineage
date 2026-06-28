from __future__ import annotations
import ast
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from vcl.model import Origin

@dataclass
class RawSqlUnit:
    sql: str
    origin: Origin
    seq: int
    unresolved_reason: Optional[str] = None

def _split_statements(sql: str):
    # naive ';' split is fine for the org's statement-per-line ETL style
    return [s.strip() for s in sql.split(";") if s.strip()]

def _collect_sql_file(path: Path, repo_root: Path, out: list, counter: list):
    rel = str(path.relative_to(repo_root))
    for stmt in _split_statements(path.read_text(encoding="utf-8")):
        out.append(RawSqlUnit(sql=stmt, origin=Origin(file=rel), seq=counter[0]))
        counter[0] += 1

def _collect_dag_file(path: Path, repo_root: Path, out: list, counter: list):
    rel = str(path.relative_to(repo_root))
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "SQLExecuteQueryOperator"):
            continue
        kwargs = {k.arg: k.value for k in node.keywords}
        sql_node = kwargs.get("sql")
        if not isinstance(sql_node, ast.Constant) or not isinstance(sql_node.value, str):
            continue  # only literal sql= supported; non-literal flagged later if needed
        dag_id = kwargs.get("dag_id")
        task_id = kwargs.get("task_id")
        origin = Origin(
            file=rel,
            dag_id=dag_id.value if isinstance(dag_id, ast.Constant) else None,
            task_id=task_id.value if isinstance(task_id, ast.Constant) else None,
        )
        for stmt in _split_statements(sql_node.value):
            out.append(RawSqlUnit(sql=stmt, origin=origin, seq=counter[0]))
            counter[0] += 1

def collect(repo_root: str) -> list[RawSqlUnit]:
    root = Path(repo_root)
    out: list[RawSqlUnit] = []
    counter = [0]
    for path in sorted(root.rglob("*.sql")):
        _collect_sql_file(path, root, out, counter)
    for path in sorted(root.rglob("*.py")):
        _collect_dag_file(path, root, out, counter)
    return out
