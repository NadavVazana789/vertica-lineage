from __future__ import annotations
import json
from vcl.schema import VerticaCatalog

def load_vertica_catalog(config_path: str) -> VerticaCatalog:
    cfg = json.loads(open(config_path, encoding="utf-8").read())
    import vertica_python  # prod-only dependency
    def connect():
        return vertica_python.connect(**cfg)
    return VerticaCatalog(connect)
