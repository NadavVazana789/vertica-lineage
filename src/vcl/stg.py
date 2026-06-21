from __future__ import annotations
import re
from vcl.model import TableEdge, is_staging_name

_SWAP_RE = re.compile(r"(?is)^\s*alter\s+table\s+(.+?)\s+rename\s+to\s+(.+?)\s*;?\s*$")

def _norm(tok: str) -> str:
    return tok.strip().strip('"').lower()

def is_rename_swap(sql: str) -> bool:
    return _SWAP_RE.match(sql) is not None

def parse_swap(sql: str) -> list[tuple[str, str]]:
    m = _SWAP_RE.match(sql)
    if not m:
        return []
    lhs = [_norm(t) for t in m.group(1).split(",")]
    rhs = [_norm(t) for t in m.group(2).split(",")]
    if len(lhs) != len(rhs) or not lhs:
        return []
    return list(zip(lhs, rhs))

def swap_edges(swap_pairs: list[tuple[str, str]]) -> list[TableEdge]:
    edges = []
    for from_id, to_id in swap_pairs:
        stg_name = from_id.split(".")[-1]
        if is_staging_name(stg_name):
            edges.append(TableEdge(src_table_id=from_id, dst_table_id=to_id,
                                   statement_id="swap", transform_kind="swap"))
    return edges

def validate_swaps(stg_targets: set[str], swap_pairs: list[tuple[str, str]]) -> list[str]:
    swapped = {f for f, _ in swap_pairs}
    return sorted(t for t in stg_targets if t not in swapped)
