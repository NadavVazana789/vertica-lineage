# src/vcl/viewer/repository.py
from __future__ import annotations
import json
import duckdb


class ArtifactRepository:
    """Read-only access to a lineage artifact (spec §8). Issues only SELECTs."""

    def __init__(self, path: str):
        self._con = duckdb.connect(path, read_only=True)

    def close(self) -> None:
        self._con.close()

    def _rows(self, sql: str, params: list | None = None) -> list[dict]:
        cur = self._con.cursor()
        cur.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]

    def build_meta(self) -> dict:
        return {r["key"]: r["value"] for r in self._rows("SELECT key, value FROM build_meta")}

    def build_report(self) -> dict:
        raw = self.build_meta().get("report")
        return json.loads(raw) if raw else {}

    _TABLE_COLS = "id, schema, name, kind, is_staging, is_source, self_ref, no_swap"

    def schemas(self) -> list[str]:
        rows = self._rows(
            "SELECT DISTINCT schema FROM tables WHERE NOT is_staging ORDER BY schema")
        return [r["schema"] for r in rows]

    def tables(self, schema: str | None = None, q: str | None = None) -> list[dict]:
        sql = f"SELECT {self._TABLE_COLS} FROM tables WHERE NOT is_staging"
        params: list = []
        if schema:
            sql += " AND schema = ?"
            params.append(schema)
        if q:
            sql += " AND lower(id) LIKE ?"
            params.append(f"%{q.lower()}%")
        sql += " ORDER BY schema, name"
        return self._rows(sql, params)

    def get_table(self, table_id: str) -> dict | None:
        rows = self._rows(
            f"SELECT {self._TABLE_COLS} FROM tables WHERE id = ?", [table_id.lower()])
        return rows[0] if rows else None

    def get_columns(self, table_id: str) -> list[dict]:
        return self._rows(
            "SELECT id, table_id, name, ordinal, data_type, resolved "
            "FROM columns WHERE table_id = ? ORDER BY ordinal, name",
            [table_id.lower()])
