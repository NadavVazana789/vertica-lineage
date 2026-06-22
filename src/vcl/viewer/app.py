# src/vcl/viewer/app.py
from __future__ import annotations
from fastapi import FastAPI
from vcl.viewer.repository import ArtifactRepository
from vcl.viewer.models import Health, TableSummary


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

    return app
