# src/vcl/viewer/app.py
from __future__ import annotations
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from vcl.viewer.repository import ArtifactRepository
from vcl.viewer.models import (
    Health, TableSummary, ColumnSummary, Graph, ColumnGraph,
    RecreateSql, HopSql, Direction,
)


def create_app(repo: ArtifactRepository) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        repo.close()

    app = FastAPI(title="vcl viewer",
                  description="Read-only Vertica column-lineage viewer",
                  lifespan=lifespan)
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

    @app.get("/api/columns/{column_id}/graph", response_model=ColumnGraph)
    def column_graph(column_id: str, direction: Direction = Direction.both) -> ColumnGraph:
        if not repo.column_exists(column_id):
            raise HTTPException(status_code=404, detail=f"column not found: {column_id}")
        return ColumnGraph(**repo.column_graph(column_id, direction=direction.value))

    @app.get("/api/tables/{table_id}/column-graph", response_model=ColumnGraph)
    def table_column_graph(table_id: str,
                           direction: Direction = Direction.upstream) -> ColumnGraph:
        if repo.get_table(table_id) is None:
            raise HTTPException(status_code=404, detail=f"table not found: {table_id}")
        return ColumnGraph(**repo.table_column_graph(table_id, direction=direction.value))

    @app.get("/api/columns/{column_id}/recreate", response_model=RecreateSql)
    def recreate(column_id: str) -> RecreateSql:
        if not repo.column_exists(column_id):
            raise HTTPException(status_code=404, detail=f"column not found: {column_id}")
        return RecreateSql(column_id=column_id.lower(),
                           recreate_sql=repo.get_recreate_sql(column_id))

    @app.get("/api/column-edges/hop", response_model=HopSql)
    def hop(src: str = Query(...), dst: str = Query(...)) -> HopSql:
        edge = repo.get_hop_sql(src, dst)
        if edge is None:
            raise HTTPException(status_code=404, detail=f"no edge {src} -> {dst}")
        return HopSql(**edge)

    # Serve the SPA. Mounted LAST so the /api/* routes above take precedence.
    static_dir = Path(__file__).parent / "static"
    if static_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="spa")

    return app
