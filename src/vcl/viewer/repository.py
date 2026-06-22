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

    def _table_node(self, table_id: str) -> dict:
        node = self.get_table(table_id)
        if node is not None:
            return node
        # Defensive: an edge endpoint not registered in `tables`. The Plan-1
        # assembler registers every endpoint, so this is a safety net only.
        schema, _, name = table_id.partition(".")
        return {"id": table_id, "schema": schema, "name": name, "kind": "table",
                "is_staging": name.lower().endswith("_stg"),
                "is_source": schema.lower().startswith("src_"),
                "self_ref": False, "no_swap": False}

    def _walk_tables(self, start: str, direction: str,
                     node_ids: set, edges: list, edge_seen: set) -> None:
        if direction == "upstream":
            where, step = "dst_table_id = ?", "src"
        else:
            where, step = "src_table_id = ?", "dst"
        frontier = [start]
        visited = {start}
        while frontier:
            cur = frontier.pop()
            rows = self._rows(
                "SELECT src_table_id AS src, dst_table_id AS dst, transform_kind "
                f"FROM table_edges WHERE {where}", [cur])
            for r in rows:
                key = (r["src"], r["dst"], r["transform_kind"])
                if key not in edge_seen:
                    edge_seen.add(key)
                    edges.append({"src": r["src"], "dst": r["dst"],
                                  "transform_kind": r["transform_kind"]})
                nxt = r[step]
                node_ids.add(nxt)
                if nxt not in visited:        # cycle-safe: never re-expand a node
                    visited.add(nxt)
                    frontier.append(nxt)

    def table_graph(self, table_id: str, direction: str = "both") -> dict:
        table_id = table_id.lower()
        node_ids: set = {table_id}
        edges: list = []
        edge_seen: set = set()
        if direction in ("upstream", "both"):
            self._walk_tables(table_id, "upstream", node_ids, edges, edge_seen)
        if direction in ("downstream", "both"):
            self._walk_tables(table_id, "downstream", node_ids, edges, edge_seen)
        return {"focus": table_id,
                "nodes": [self._table_node(i) for i in sorted(node_ids)],
                "edges": edges}
