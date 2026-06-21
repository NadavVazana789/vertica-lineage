import sqlglot
import vcl.sql.dialect  # noqa: F401  (registers "vertica")

def test_plain_select_roundtrips():
    sql = "SELECT a, b FROM dw.t WHERE a > 1"
    assert sqlglot.parse_one(sql, read="vertica").sql(dialect="vertica").upper().startswith("SELECT")

def test_limit_over_roundtrips():
    sql = "SELECT id, ts FROM dw.events LIMIT 1 OVER (PARTITION BY id ORDER BY ts DESC)"
    out = sqlglot.parse_one(sql, read="vertica").sql(dialect="vertica")
    assert "LIMIT 1 OVER (PARTITION BY" in out.upper()
    # the partition/order columns survive (needed for lineage)
    assert "ID" in out.upper() and "TS" in out.upper()
