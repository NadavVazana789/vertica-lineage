# tests/e2e/test_health.py
import pytest

pytestmark = pytest.mark.e2e


def test_health_panel_shows_build_report(page, live_server):
    page.goto(live_server)
    page.click("#health-btn")
    page.wait_for_function(
        "!document.getElementById('health-panel').hasAttribute('hidden')")
    text = page.inner_text("#health-panel")
    # repo_min has dw.report_stg with no swap -> appears in the report's no_swap list
    assert "no_swap" in text
    assert "report_stg" in text
