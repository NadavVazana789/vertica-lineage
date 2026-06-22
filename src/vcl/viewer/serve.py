from __future__ import annotations
import os
from pathlib import Path
from fastapi import FastAPI
from vcl.viewer.repository import ArtifactRepository
from vcl.viewer.app import create_app


def build_app(artifact_path: str | None = None) -> FastAPI:
    path = artifact_path or os.environ.get("VCL_ARTIFACT")
    if not path:
        raise RuntimeError("no artifact: pass artifact_path or set VCL_ARTIFACT")
    if not Path(path).is_file():
        raise RuntimeError(f"artifact not found: {path}")
    return create_app(ArtifactRepository(path))


def run(artifact_path: str, host: str = "127.0.0.1", port: int = 8000) -> None:
    import uvicorn
    uvicorn.run(build_app(artifact_path), host=host, port=port)
