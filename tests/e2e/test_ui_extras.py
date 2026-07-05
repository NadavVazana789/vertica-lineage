# tests/e2e/test_ui_extras.py
import pytest

pytestmark = pytest.mark.e2e


def test_table_info_lists_columns_with_types(page, live_server):
    page.goto(live_server)
    page.click("#table-list .table-item[data-id='dw.orders']")
    page.wait_for_selector("#col-list .col-row")
    assert page.inner_text("#table-name").strip().startswith("dw.orders")
    text = page.inner_text("#col-list")
    assert "amount" in text          # a real column of dw.orders
    assert "INT" in text.upper()     # ...with its data type


def test_dark_mode_toggle(page, live_server):
    page.goto(live_server)
    assert page.evaluate("document.body.classList.contains('dark')") is False
    page.click("#theme-btn")
    assert page.evaluate("document.body.classList.contains('dark')") is True
    assert page.inner_text("#theme-btn").strip() == "Light"
    page.click("#theme-btn")
    assert page.evaluate("document.body.classList.contains('dark')") is False


def test_copy_button_hidden_until_sql(page, live_server):
    page.goto(live_server)
    assert page.locator("#copy-btn").is_hidden()       # nothing to copy on load
    page.click("#table-list .table-item[data-id='dw.orders']")
    page.wait_for_function("window.__cy && window.__cy.nodes().length > 0")
    page.evaluate("window.__cy.getElementById('dw.orders.amount').emit('tap')")
    page.wait_for_function(
        "document.getElementById('sql-text').innerText.trim().length > 0")
    assert page.locator("#copy-btn").is_visible()


def test_back_button_navigates(page, live_server):
    page.goto(live_server)
    assert page.locator("#back-btn").is_disabled()      # no history yet
    page.click("#table-list .table-item[data-id='dw.orders']")
    page.wait_for_function("window.__cy && window.__cy.nodes().length > 0")
    # open the source via the right-click menu -> Back returns to dw.orders
    page.evaluate("window.__cy.getElementById('src_sales.orders_raw').emit('cxttap')")
    page.click("#ctx-menu .ctx-item:has-text('Go to table')")
    page.wait_for_function(
        "document.getElementById('view-title').innerText === 'src_sales.orders_raw'")
    page.click("#back-btn")
    page.wait_for_function(
        "document.getElementById('view-title').innerText === 'dw.orders'")
