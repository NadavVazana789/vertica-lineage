import pytest

pytestmark = pytest.mark.e2e


def test_browse_lists_tables_and_excludes_staging(page, live_server):
    page.goto(live_server)
    page.wait_for_selector("#table-list .table-item")
    text = " ".join(page.locator("#table-list .table-item").all_inner_texts())
    assert "dw.orders" in text
    assert "src_sales.orders_raw" in text
    assert "orders_stg" not in text      # staging excluded from browse
    assert "report_stg" not in text


def test_search_filters_table_list(page, live_server):
    page.goto(live_server)
    page.fill("#search", "orders_raw")
    page.wait_for_function(
        "document.querySelectorAll('#table-list .table-item').length === 1")
    items = page.locator("#table-list .table-item").all_inner_texts()
    assert items == ["src_sales.orders_raw"]


def test_select_table_sets_title(page, live_server):
    page.goto(live_server)
    page.click("#table-list .table-item[data-id='dw.orders']")
    page.wait_for_function(
        "document.getElementById('view-title').innerText.includes('dw.orders')")
