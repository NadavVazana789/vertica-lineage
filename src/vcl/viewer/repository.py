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
