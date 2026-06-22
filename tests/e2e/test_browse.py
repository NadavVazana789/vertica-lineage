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
    page.wait_for_selector("#table-list .table-item")
    page.fill("#search", "orders_raw")
    # The filter is correct when every remaining row matches the query (no
    # leftover non-matches) and at least one row is shown. Avoid hardcoding the
    # match count, which couples the test to the exact fixture contents.
    page.wait_for_function(
        """() => {
          const items = [...document.querySelectorAll('#table-list .table-item')];
          return items.length > 0 &&
                 items.every(el => el.textContent.includes('orders_raw'));
        }""")
    items = page.locator("#table-list .table-item").all_inner_texts()
    assert "src_sales.orders_raw" in items
    assert all("orders_raw" in t for t in items)


def test_select_table_sets_title(page, live_server):
    page.goto(live_server)
    page.click("#table-list .table-item[data-id='dw.orders']")
    page.wait_for_function(
        "document.getElementById('view-title').innerText.includes('dw.orders')")
