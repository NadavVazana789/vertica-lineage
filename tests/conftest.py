import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

import pytest
from pathlib import Path

@pytest.fixture(scope="session")
def built_artifact(tmp_path_factory):
    """Build a real artifact from repo_min via the Plan-1 pipeline (contract test)."""
    from vcl.cli import main
    fixture_repo = Path(__file__).parent / "fixtures" / "repo_min"
    out = tmp_path_factory.mktemp("artifact") / "lineage.duckdb"
    snap = fixture_repo / "catalog.snapshot.json"
    rc = main(["build", "--repo", str(fixture_repo), "--out", str(out),
               "--catalog", str(snap)])
    assert rc == 0
    return str(out)


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "e2e: browser end-to-end tests (require pytest-playwright + chromium)")


def pytest_collection_modifyitems(config, items):
    try:
        import playwright  # noqa: F401
        have_pw = True
    except Exception:
        have_pw = False
    if have_pw:
        return
    skip = pytest.mark.skip(reason="pytest-playwright/chromium not installed")
    for item in items:
        if "e2e" in item.keywords:
            item.add_marker(skip)
