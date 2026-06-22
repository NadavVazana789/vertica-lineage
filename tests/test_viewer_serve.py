import os
import pytest
from fastapi.testclient import TestClient
from vcl.viewer.serve import build_app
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

def test_cli_has_serve_subcommand():
    args = build_parser().parse_args(["serve", "--artifact", "x.duckdb", "--port", "9001"])
    assert args.command == "serve"
    assert args.artifact == "x.duckdb"
    assert args.port == 9001
    assert args.host == "127.0.0.1"
