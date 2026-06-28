import json
from pathlib import Path
from vcl.catalog_config import load_catalog
from vcl.schema import SnapshotCatalog


def test_load_catalog_returns_snapshot_for_snapshot_file(tmp_path):
    snap = {"catalog_snapshot": {"version": 1, "tables": {
        "dw.orders": [{"name": "order_id", "data_type": "INT", "ordinal": 1}],
    }}}
    p = tmp_path / "cat.snapshot.json"
    p.write_text(json.dumps(snap), encoding="utf-8")
    cat = load_catalog(str(p))
    assert isinstance(cat, SnapshotCatalog)
    assert [c.name for c in cat.columns("dw", "orders")] == ["order_id"]
