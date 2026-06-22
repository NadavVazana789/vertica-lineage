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
    rc = main(["build", "--repo", str(fixture_repo), "--out", str(out)])
    assert rc == 0
    return str(out)
