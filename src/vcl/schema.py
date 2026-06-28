from __future__ import annotations
from dataclasses import dataclass
from typing import Optional, Protocol
import sqlglot
from sqlglot import exp
import vcl.sql.dialect  # noqa: F401
from vcl.model import table_id

@dataclass
class ColumnDef:
    name: str
    data_type: str
    ordinal: int

class CatalogReader(Protocol):
    def columns(self, schema: str, name: str) -> Optional[list[ColumnDef]]: ...

class FakeCatalog:
    def __init__(self, data: dict):
        self._data = {table_id(s, n): cols for (s, n), cols in data.items()}
    def columns(self, schema: str, name: str):
        return self._data.get(table_id(schema, name))

class DdlCatalog:
    def __init__(self, data: dict):
        self._data = data
    @classmethod
    def from_sql_texts(cls, texts: list[str]) -> "DdlCatalog":
        data: dict = {}
        for text in texts:
            try:
                e = sqlglot.parse_one(text, read="vertica")
            except Exception:  # noqa: BLE001
                continue
            if not isinstance(e, exp.Create) or e.find(exp.Select):
                continue
            tbl = e.find(exp.Table)
            schema_def = e.find(exp.Schema)
            if not tbl or not schema_def:
                continue
            cols = []
            for i, cdef in enumerate(schema_def.find_all(exp.ColumnDef), start=1):
                cols.append(ColumnDef(name=cdef.name, data_type=cdef.args["kind"].sql(dialect="vertica"), ordinal=i))
            data[table_id(tbl.db or "", tbl.name)] = cols
        return cls(data)
    def columns(self, schema: str, name: str):
        return self._data.get(table_id(schema, name))

class SnapshotCatalog:
    """Offline catalog from a JSON snapshot. Same reader interface as
    FakeCatalog/VerticaCatalog; used by tests and offline builds."""
    def __init__(self, data: dict):
        self._data = data  # keyed by table_id(schema, name)

    @classmethod
    def from_obj(cls, obj: dict) -> "SnapshotCatalog":
        tables = obj["catalog_snapshot"].get("tables", {})
        data: dict = {}
        for key, cols in tables.items():
            if "." not in key:
                raise ValueError(
                    f"snapshot table key must be 'schema.name', got {key!r}")
            schema, name = key.split(".", 1)
            data[table_id(schema, name)] = [
                ColumnDef(name=c["name"], data_type=c["data_type"],
                          ordinal=int(c["ordinal"]))
                for c in cols
            ]
        return cls(data)

    def columns(self, schema: str, name: str):
        return self._data.get(table_id(schema, name))

class VerticaCatalog:
    """Read-only catalog reader over a dbadmin connection. Only SELECT is allowed."""
    def __init__(self, connect):
        self._connect = connect  # callable -> DB-API connection
    def _select(self, sql: str, params):
        if not sql.lstrip().lower().startswith("select"):
            raise PermissionError("VerticaCatalog issues only SELECT statements")
        conn = self._connect()
        cur = conn.cursor()
        cur.execute(sql, params)
        return cur.fetchall()
    def columns(self, schema: str, name: str):
        rows = self._select(
            "SELECT column_name, data_type, ordinal_position "
            "FROM v_catalog.columns WHERE table_schema = ? AND table_name = ? "
            "ORDER BY ordinal_position", (schema, name))
        if not rows:
            return None
        return [ColumnDef(name=r[0], data_type=r[1], ordinal=int(r[2])) for r in rows]

class SchemaResolver:
    def __init__(self, primary: Optional[CatalogReader], fallback: Optional[CatalogReader]):
        self._primary = primary
        self._fallback = fallback
    def resolve(self, schema: str, name: str):
        for cat in (self._primary, self._fallback):
            if cat is None:
                continue
            cols = cat.columns(schema, name)
            if cols:
                return cols
        return None
