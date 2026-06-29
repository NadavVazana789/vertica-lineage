import pytest
import sqlglot
import vcl.sql.dialect  # noqa: F401  registers "vertica"
from vcl.sql.parse import _classify
from vcl.schema import ColumnDef, FakeCatalog, SchemaResolver
from vcl.expand import qualify_expression
from vcl.lineage import build_statement_lineage
from vcl.model import Statement, Origin
from tests.corpus.cases import CASES

def _resolver(schema):
    data = {
        key: [ColumnDef(c, t, o) for (c, t, o) in cols]
        for key, cols in schema.items()
    }
    return SchemaResolver(primary=FakeCatalog(data), fallback=None)

def _stmt(sql):
    return Statement(id="stmt-0", origin=Origin(file="corpus.sql"), raw_sql=sql, kind="data")

@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_corpus_case(case):
    # 1) parse
    tree = sqlglot.parse_one(case.sql, read="vertica")
    assert tree is not None

    # plumbing: classify + no crash, no lineage
    if case.expected_kind == "plumbing":
        assert _classify(tree) == "plumbing"
        return

    assert _classify(tree) == "data"

    # 2) round-trip + 3) re-parse stability
    regen = tree.sql(dialect="vertica")
    tree2 = sqlglot.parse_one(regen, read="vertica")
    if case.roundtrip == "tree":
        assert tree2 == tree, f"re-parse not stable:\n  in : {case.sql}\n  out: {regen}"
    else:
        assert tree2.sql(dialect="vertica") == regen

    # 4) lineage (parse a FRESH tree; qualify_expression may mutate)
    fresh = sqlglot.parse_one(case.sql, read="vertica")
    qualified = qualify_expression(fresh, _resolver(case.schema))
    lin = build_statement_lineage(_stmt(case.sql), qualified)
    if case.expected_columns:
        assert set(lin.output_columns) == set(case.expected_columns)
    pairs = {(ce.src_column_id, ce.dst_column_id) for ce in lin.column_edges}
    assert pairs == set(case.expected_edges), f"edge mismatch for {case.id}: {pairs}"
