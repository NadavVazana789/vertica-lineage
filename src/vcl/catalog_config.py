from __future__ import annotations
import json
from pathlib import Path
from vcl.schema import VerticaCatalog, SnapshotCatalog


def load_catalog(config_path: str):
    """Load a schema catalog. A JSON file with a top-level ``catalog_snapshot``
    key is an offline snapshot (no DB). Anything else is treated as a
    vertica_python connection config and connects live."""
    obj = json.loads(Path(config_path).read_text(encoding="utf-8"))
    if isinstance(obj, dict) and "catalog_snapshot" in obj:
        return SnapshotCatalog.from_obj(obj)
    import vertica_python  # prod-only dependency; only imported on the live path

    def connect():
        return vertica_python.connect(**obj)
    return VerticaCatalog(connect)


# Back-compat alias for the original loader name.
def load_vertica_catalog(config_path: str):
    return load_catalog(config_path)
