# src/vcl/sql/parse.py
from __future__ import annotations
from dataclasses import dataclass
from typing import Optional
import sqlglot
from sqlglot import exp
import vcl.sql.dialect  # noqa: F401  registers "vertica"
from vcl.collector import RawSqlUnit
from vcl.model import Statement

DIALECT = "vertica"

@dataclass
class ParsedStatement:
    statement: Statement
    expression: Optional[exp.Expression]

def statement_id(unit: RawSqlUnit) -> str:
    return f"stmt-{unit.seq}"

def _classify(e: exp.Expression) -> str:
    if isinstance(e, exp.Insert):
        return "data" if e.find(exp.Select) else "plumbing"
    if isinstance(e, exp.Create):
        kind = (e.args.get("kind") or "").upper()
        if e.find(exp.Select):           # CTAS / CREATE VIEW AS
            return "data"
        return "plumbing"                # bare CREATE TABLE
    if isinstance(e, (exp.Merge, exp.Update)):
        return "data"
    # Vertica SELECT ... INTO <newtable> FROM ... creates a table (sqlglot models it as a
    # Select carrying an `into` arg). A bare SELECT with no INTO stays plumbing.
    if isinstance(e, exp.Select) and e.args.get("into") is not None:
        return "data"
    # ALTER TABLE a, b RENAME TO b, a is multi-table syntax sqlglot does not model;
    # it falls back to exp.Command. TRUNCATE parses as exp.TruncateTable.
    if isinstance(e, (exp.Alter, exp.Drop, exp.TruncateTable, exp.Command)):
        return "plumbing"
    return "plumbing"

def parse_unit(unit: RawSqlUnit) -> ParsedStatement:
    sid = statement_id(unit)
    if unit.unresolved_reason:
        st = Statement(id=sid, origin=unit.origin, raw_sql=unit.sql,
                       kind="plumbing", parse_status="unresolved",
                       error=unit.unresolved_reason)
        return ParsedStatement(statement=st, expression=None)
    try:
        e = sqlglot.parse_one(unit.sql, read=DIALECT)
    except Exception as ex:  # noqa: BLE001 — fail loud, never guess
        st = Statement(id=sid, origin=unit.origin, raw_sql=unit.sql,
                       kind="plumbing", parse_status="unresolved", error=str(ex))
        return ParsedStatement(statement=st, expression=None)
    st = Statement(id=sid, origin=unit.origin, raw_sql=unit.sql, kind=_classify(e))
    return ParsedStatement(statement=st, expression=e)
