# tests/e2e/test_table_view.py
import pytest

pytestmark = pytest.mark.e2e


def _open_table(page, live_server, table_id="dw.orders"):
    page.goto(live_server)
    page.click(f"#table-list .table-item[data-id='{table_id}']")
    page.wait_for_function("window.__cy && window.__cy.nodes().length > 0")


def test_table_graph_renders_lineage_to_source(page, live_server):
    _open_table(page, live_server)
    ids = page.evaluate("window.__cy.nodes().map(n => n.id())")
    # dw.orders upstream reaches src through the staging swap (default direction=both)
    assert "dw.orders" in ids
    assert "dw.orders_stg" in ids        # staging node present in the graph
    assert "src_sales.orders_raw" in ids


def test_staging_node_marked(page, live_server):
    _open_table(page, live_server)
    is_staging = page.evaluate(
        "window.__cy.getElementById('dw.orders_stg').hasClass('staging')")
    assert is_staging is True
    label = page.evaluate("window.__cy.getElementById('dw.orders_stg').data('label')")
    assert "stg" in label.lower()        # visible staging badge in the label


def test_swap_edge_marked(page, live_server):
    _open_table(page, live_server)
    swap_count = page.evaluate(
        "window.__cy.edges().filter(e => e.data('transform_kind') === 'swap').length")
    assert swap_count >= 1


def test_node_tap_recenters(page, live_server):
    _open_table(page, live_server)
    # tap the source node; the view-title should recenter onto it
    page.evaluate("window.__cy.getElementById('src_sales.orders_raw').emit('tap')")
    page.wait_for_function(
        "document.getElementById('view-title').innerText.includes('src_sales.orders_raw')")
