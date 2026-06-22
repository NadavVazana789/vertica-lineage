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
