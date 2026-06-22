import os
import pytest
from fastapi.testclient import TestClient
from vcl.viewer.serve import build_app
from vcl.viewer.repository import ArtifactRepository
from vcl.viewer.app import create_app
from vcl.cli import build_parser

def test_build_app_from_arg_serves_health(built_artifact):
    client = TestClient(build_app(built_artifact))
    assert client.get("/api/health").status_code == 200

def test_build_app_from_env(built_artifact, monkeypatch):
    monkeypatch.setenv("VCL_ARTIFACT", built_artifact)
    client = TestClient(build_app())
    assert client.get("/api/schemas").json() == ["dw", "src_sales"]

def test_build_app_missing_raises(monkeypatch):
    monkeypatch.delenv("VCL_ARTIFACT", raising=False)
    with pytest.raises(RuntimeError):
        build_app()

def test_build_app_file_not_found_raises():
    """build_app raises RuntimeError when the artifact path does not exist."""
    with pytest.raises(RuntimeError):
        build_app("C:/no/such/file.duckdb")

def test_shutdown_hook_closes_repo(built_artifact):
    """Using TestClient as context manager triggers startup/shutdown; shutdown must not error."""
    with TestClient(create_app(ArtifactRepository(built_artifact))) as client:
        assert client.get("/api/health").status_code == 200
    # If the shutdown hook raised, TestClient.__exit__ would have propagated the exception.

def test_cli_has_serve_subcommand():
    args = build_parser().parse_args(["serve", "--artifact", "x.duckdb", "--port", "9001"])
    assert args.command == "serve"
    assert args.artifact == "x.duckdb"
    assert args.port == 9001
    assert args.host == "127.0.0.1"
