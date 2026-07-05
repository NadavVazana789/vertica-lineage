import pytest

pytestmark = pytest.mark.e2e


def test_browse_groups_by_schema_and_excludes_staging(page, live_server):
    page.goto(live_server)
    page.wait_for_selector("#table-list .schema-folder")
    schemas = page.locator("#table-list .schema-name").all_inner_texts()
    assert "dw" in schemas
    assert "src_sales" in schemas
    ids = page.eval_on_selector_all(
        "#table-list .table-item", "els => els.map(e => e.dataset.id)")
    assert "dw.orders" in ids
    assert "src_sales.orders_raw" in ids
    assert not any(i.endswith("_stg") for i in ids)   # staging excluded from browse


def test_schema_folder_collapses(page, live_server):
    page.goto(live_server)
    page.wait_for_selector("#table-list .schema-folder")
    # dw folder starts expanded -> its items are visible
    page.wait_for_selector("#table-list .table-item[data-id='dw.orders']", state="visible")
    page.click("#table-list .schema-header[data-schema='dw']")
    page.wait_for_selector("#table-list .table-item[data-id='dw.orders']", state="hidden")


def test_search_filters_table_list(page, live_server):
    page.goto(live_server)
    page.wait_for_selector("#table-list .table-item")
    page.fill("#search", "orders_raw")
    page.wait_for_function(
        """() => {
          const items = [...document.querySelectorAll('#table-list .table-item')];
          return items.length > 0 && items.every(el => el.dataset.id.includes('orders_raw'));
        }""")
    ids = page.eval_on_selector_all(
        "#table-list .table-item", "els => els.map(e => e.dataset.id)")
    assert "src_sales.orders_raw" in ids


def test_select_table_sets_title(page, live_server):
    page.goto(live_server)
    page.click("#table-list .table-item[data-id='dw.orders']")
    page.wait_for_function(
        "document.getElementById('view-title').innerText.includes('dw.orders')")
