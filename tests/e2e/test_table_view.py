# tests/e2e/test_table_view.py
import pytest

pytestmark = pytest.mark.e2e


def _open_table(page, live_server, table_id="dw.orders"):
    page.goto(live_server)
    page.click(f"#table-list .table-item[data-id='{table_id}']")
    page.wait_for_function("window.__cy && window.__cy.nodes().length > 0")


def test_table_graph_collapses_staging_by_default(page, live_server):
    _open_table(page, live_server)
    ids = page.evaluate("window.__cy.nodes().map(n => n.id())")
    # Staging is collapsed by default: the graph reads straight source -> real.
    assert "dw.orders" in ids
    assert "src_sales.orders_raw" in ids
    assert "dw.orders_stg" not in ids


def test_expand_reveals_staging_node(page, live_server):
    _open_table(page, live_server)
    # Tapping the focus table (built via a staging swap) expands its stg node.
    page.evaluate("window.__cy.getElementById('dw.orders').emit('tap')")
    page.wait_for_function("window.__cy.getElementById('dw.orders_stg').length === 1")
    is_staging = page.evaluate(
        "window.__cy.getElementById('dw.orders_stg').hasClass('staging')")
    assert is_staging is True
    label = page.evaluate("window.__cy.getElementById('dw.orders_stg').data('label')")
    assert "stg" in label.lower()        # staging badge visible after expansion


def test_swap_edge_marked_when_expanded(page, live_server):
    _open_table(page, live_server)
    page.evaluate("window.__cy.getElementById('dw.orders').emit('tap')")
    page.wait_for_function("window.__cy.getElementById('dw.orders_stg').length === 1")
    swap_count = page.evaluate(
        "window.__cy.edges().filter(e => e.data('transform_kind') === 'swap').length")
    assert swap_count >= 1


def test_collapse_again_hides_staging(page, live_server):
    _open_table(page, live_server)
    page.evaluate("window.__cy.getElementById('dw.orders').emit('tap')")  # expand
    page.wait_for_function("window.__cy.getElementById('dw.orders_stg').length === 1")
    page.evaluate("window.__cy.getElementById('dw.orders').emit('tap')")  # collapse
    page.wait_for_function("window.__cy.getElementById('dw.orders_stg').length === 0")


def test_right_click_opens_menu_then_opens_table(page, live_server):
    _open_table(page, live_server)
    # Right-click (cxttap) a table box opens a menu; choosing "Go to table" opens it.
    page.evaluate("window.__cy.getElementById('src_sales.orders_raw').emit('cxttap')")
    page.wait_for_selector("#ctx-menu .ctx-item")
    page.click("#ctx-menu .ctx-item:has-text('Go to table')")
    page.wait_for_function(
        "document.getElementById('view-title').innerText === 'src_sales.orders_raw'")
    # menu dismisses after choosing
    assert page.locator("#ctx-menu").is_hidden()


def test_columns_are_child_nodes_with_types(page, live_server):
    _open_table(page, live_server)
    # Columns render as child nodes inside their table box, labelled name : TYPE.
    parent = page.evaluate("window.__cy.getElementById('dw.orders.amount').data('parent')")
    assert parent == "dw.orders"
    label = page.evaluate("window.__cy.getElementById('dw.orders.amount').data('label')")
    assert "amount" in label
    assert "INT" in label.upper()


def test_column_lineage_edges_present(page, live_server):
    _open_table(page, live_server)
    # Edges connect columns to the columns that produced them (not just tables).
    endpoints = page.evaluate(
        "window.__cy.edges().map(e => [e.source().id(), e.target().id()])")
    # every edge endpoint is a column id (schema.table.column = 2 dots), not a table
    assert endpoints, "expected column-level edges"
    assert all(s.count(".") >= 2 and t.count(".") >= 2 for s, t in endpoints)


def test_column_tap_shows_recreate_sql(page, live_server):
    _open_table(page, live_server)
    # Tapping a column shows its recreate SQL in the detail panel.
    page.evaluate("window.__cy.getElementById('dw.orders.amount').emit('tap')")
    page.wait_for_function(
        "document.getElementById('sql-text').innerText.trim().length > 0")
    assert "orders_raw" in page.inner_text("#sql-text")
    assert page.inner_text("#sql-title").lower().startswith("recreate")


def test_edge_tap_collapsed_falls_back_to_recreate(page, live_server):
    _open_table(page, live_server)
    # A collapsed line spans hidden staging, so it shows the produced column's
    # recreate SQL (there is no single hop to show).
    page.evaluate("""() => {
      const e = window.__cy.edges()
        .filter(x => x.target().id() === 'dw.orders.amount')[0];
      e.emit('tap');
    }""")
    page.wait_for_function(
        "document.getElementById('sql-text').innerText.trim().length > 0")
    assert "orders_raw" in page.inner_text("#sql-text")
    assert page.inner_text("#sql-title").lower().startswith("recreate")


def test_edge_tap_after_expand_shows_hop_sql(page, live_server):
    _open_table(page, live_server)
    page.evaluate("window.__cy.getElementById('dw.orders').emit('tap')")  # expand staging
    page.wait_for_function(
        "window.__cy.getElementById('dw.orders_stg.amount').length === 1")
    # tap the real single hop: source column -> staging column
    page.evaluate("""() => {
      const e = window.__cy.edges().filter(x =>
        x.data('transform_kind') === 'select' &&
        x.target().id() === 'dw.orders_stg.amount')[0];
      e.emit('tap');
    }""")
    page.wait_for_function(
        "document.getElementById('sql-text').innerText.trim().length > 0")
    assert page.inner_text("#sql-title").lower().startswith("hop")
