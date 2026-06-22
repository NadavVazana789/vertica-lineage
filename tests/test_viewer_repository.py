# tests/test_viewer_repository.py
from vcl.viewer.repository import ArtifactRepository

def test_build_meta_and_report(built_artifact):
    repo = ArtifactRepository(built_artifact)
    try:
        meta = repo.build_meta()
        assert "timestamp" in meta and meta["timestamp"]
        report = repo.build_report()
        # report is the JSON build report dict (spec §8) — keys from BuildReport
        assert isinstance(report, dict)
        assert "no_swap" in report and "cycles" in report
    finally:
        repo.close()
