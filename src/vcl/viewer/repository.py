# src/vcl/viewer/repository.py
from __future__ import annotations
import json
import duckdb


class ArtifactRepository:
    """Read-only access to a lineage artifact (spec §8). Issues only SELECTs.

    Thread-safety: a single read-only connection is shared; each query runs on
    its own ``self._con.cursor()``, DuckDB's documented pattern for concurrent
    reads across threads.
    """

    def __init__(self, path: str):
        self._con = duckdb.connect(path, read_only=True)

    def close(self) -> None:
        self._con.close()

    def _rows(self, sql: str, params: list | None = None) -> list[dict]:
        # cursor() returns an independent connection sharing the same database —
        # safe to call concurrently from multiple threads (DuckDB documented pattern).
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

    def _column_node(self, column_id: str) -> dict:
        column_id = column_id.lower()
        rows = self._rows(
            "SELECT c.id AS id, c.table_id AS table_id, c.name AS name, "
            "t.is_staging AS is_staging, t.is_source AS is_source "
            "FROM columns c LEFT JOIN tables t ON c.table_id = t.id "
            "WHERE c.id = ?", [column_id])
        if rows:
            return rows[0]
        # Defensive fallback: column not registered in DB (should not happen in practice).
        table_id = column_id.rsplit(".", 1)[0]
        col_name = column_id.rsplit(".", 1)[-1]
        schema = table_id.split(".")[0] if "." in table_id else table_id
        table_name = table_id.split(".")[-1]
        return {"id": column_id, "table_id": table_id, "name": col_name,
                "is_staging": table_name.endswith("_stg"),
                "is_source": schema.startswith("src_")}

    def _walk_columns(self, start: str, direction: str,
                      node_ids: set, edges: list, edge_seen: set) -> None:
        # upstream: walk from dst back to src; downstream: walk from src forward to dst.
        # SQL aliases src_column_id AS src, dst_column_id AS dst — use those keys.
        if direction == "upstream":
            where, step = "dst_column_id = ?", "src"
        else:
            where, step = "src_column_id = ?", "dst"
        frontier = [start]
        visited = {start}
        while frontier:
            cur = frontier.pop()
            rows = self._rows(
                "SELECT src_column_id AS src, dst_column_id AS dst, transform_kind "
                f"FROM column_edges WHERE {where}", [cur])
            for r in rows:
                key = (r["src"], r["dst"], r["transform_kind"])
                if key not in edge_seen:
                    edge_seen.add(key)
                    edges.append({"src": r["src"], "dst": r["dst"],
                                  "transform_kind": r["transform_kind"]})
                nxt = r[step]
                node_ids.add(nxt)
                if nxt not in visited:
                    visited.add(nxt)
                    frontier.append(nxt)

    def column_graph(self, column_id: str, direction: str = "both") -> dict:
        column_id = column_id.lower()
        node_ids: set = {column_id}
        edges: list = []
        edge_seen: set = set()
        if direction in ("upstream", "both"):
            self._walk_columns(column_id, "upstream", node_ids, edges, edge_seen)
        if direction in ("downstream", "both"):
            self._walk_columns(column_id, "downstream", node_ids, edges, edge_seen)
        return {"focus": column_id,
                "nodes": [self._column_node(i) for i in sorted(node_ids)],
                "edges": edges}

    def table_column_graph(self, table_id: str, direction: str = "upstream") -> dict:
        table_id = table_id.lower()
        node_ids: set = set()
        edges: list = []
        edge_seen: set = set()
        for col in self.get_columns(table_id):
            cid = col["id"]
            node_ids.add(cid)  # always include focus-table columns as nodes
            if direction in ("upstream", "both"):
                self._walk_columns(cid, "upstream", node_ids, edges, edge_seen)
            if direction in ("downstream", "both"):
                self._walk_columns(cid, "downstream", node_ids, edges, edge_seen)
        return {"focus": table_id,
                "nodes": [self._column_node(i) for i in sorted(node_ids)],
                "edges": edges}

    def get_recreate_sql(self, column_id: str) -> str | None:
        rows = self._rows(
            "SELECT recreate_sql FROM columns WHERE id = ?", [column_id.lower()])
        return rows[0]["recreate_sql"] if rows else None

    def get_hop_sql(self, src_column_id: str, dst_column_id: str) -> dict | None:
        rows = self._rows(
            "SELECT src_column_id AS src, dst_column_id AS dst, transform_kind, hop_sql "
            "FROM column_edges WHERE src_column_id = ? AND dst_column_id = ?",
            [src_column_id.lower(), dst_column_id.lower()])
        return rows[0] if rows else None

    def column_exists(self, column_id: str) -> bool:
        return bool(self._rows(
            "SELECT 1 FROM columns WHERE id = ? LIMIT 1", [column_id.lower()]))
