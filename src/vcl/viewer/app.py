# src/vcl/viewer/app.py
from __future__ import annotations
from fastapi import FastAPI, HTTPException
from vcl.viewer.repository import ArtifactRepository
from vcl.viewer.models import Health, TableSummary, ColumnSummary, Graph, Direction


def create_app(repo: ArtifactRepository) -> FastAPI:
    app = FastAPI(title="vcl viewer", description="Read-only Vertica column-lineage viewer")
    app.state.repo = repo

    @app.get("/api/health", response_model=Health)
    def health() -> Health:
        meta = repo.build_meta()
        return Health(timestamp=meta.get("timestamp"), report=repo.build_report())

    @app.get("/api/schemas", response_model=list[str])
    def schemas() -> list[str]:
        return repo.schemas()

    @app.get("/api/tables", response_model=list[TableSummary], response_model_by_alias=True)
    def tables(schema: str | None = None, q: str | None = None) -> list[TableSummary]:
        return [TableSummary(**t) for t in repo.tables(schema=schema, q=q)]

    @app.get("/api/tables/{table_id}", response_model=TableSummary, response_model_by_alias=True)
    def table_detail(table_id: str) -> TableSummary:
        t = repo.get_table(table_id)
        if t is None:
            raise HTTPException(status_code=404, detail=f"table not found: {table_id}")
        return TableSummary(**t)

    @app.get("/api/tables/{table_id}/columns", response_model=list[ColumnSummary])
    def table_columns(table_id: str) -> list[ColumnSummary]:
        if repo.get_table(table_id) is None:
            raise HTTPException(status_code=404, detail=f"table not found: {table_id}")
        return [ColumnSummary(**c) for c in repo.get_columns(table_id)]

    @app.get("/api/tables/{table_id}/graph", response_model=Graph, response_model_by_alias=True)
    def table_graph(table_id: str, direction: Direction = Direction.both) -> Graph:
        if repo.get_table(table_id) is None:
            raise HTTPException(status_code=404, detail=f"table not found: {table_id}")
        return Graph(**repo.table_graph(table_id, direction=direction.value))

    return app
