# tests/e2e/test_column_view.py
import pytest

pytestmark = pytest.mark.e2e


def _open_columns(page, live_server, table_id="dw.orders"):
    page.goto(live_server)
    page.click(f"#table-list .table-item[data-id='{table_id}']")
    page.click("#tab-columns")
    page.wait_for_function("window.__cy && window.__cy.nodes().length > 0")


def test_column_graph_shows_focus_table_columns(page, live_server):
    _open_columns(page, live_server)
    ids = page.evaluate("window.__cy.nodes().map(n => n.id())")
    assert "dw.orders.amount" in ids
    # upstream chain reaches the source column
    assert "src_sales.orders_raw.amount" in ids


def test_select_column_node_shows_recreate_sql(page, live_server):
    _open_columns(page, live_server)
    page.evaluate("window.__cy.getElementById('dw.orders.amount').emit('tap')")
    page.wait_for_function(
        "document.getElementById('sql-text').innerText.trim().length > 0")
    sql = page.inner_text("#sql-text")
    assert "WITH" in sql.upper()                 # full inline-to-src recreate SQL
    assert "src_sales.orders_raw" in sql


def test_click_select_edge_shows_hop_sql(page, live_server):
    _open_columns(page, live_server)
    # tap a non-swap edge (its hop_sql is non-null)
    page.evaluate("""() => {
      const e = window.__cy.edges()
        .filter(x => x.data('transform_kind') === 'select')[0];
      e.emit('tap');
    }""")
    page.wait_for_function(
        "document.getElementById('sql-text').innerText.trim().length > 0")
    assert page.inner_text("#sql-title").lower().startswith("hop")


def test_copy_button_copies_sql(page, live_server, context):
    context.grant_permissions(["clipboard-read", "clipboard-write"])
    _open_columns(page, live_server)
    page.evaluate("window.__cy.getElementById('dw.orders.amount').emit('tap')")
    page.wait_for_function(
        "document.getElementById('sql-text').innerText.trim().length > 0")
    page.click("#copy-btn")
    clip = page.evaluate("navigator.clipboard.readText()")
    assert "WITH" in clip.upper()
