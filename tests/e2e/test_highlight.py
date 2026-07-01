# tests/e2e/test_highlight.py
import pytest

pytestmark = pytest.mark.e2e


def _open_table(page, live_server, table_id="dw.orders"):
    page.goto(live_server)
    page.click(f"#table-list .table-item[data-id='{table_id}']")
    page.wait_for_function("window.__cy && window.__cy.nodes().length > 0")


def _first_col_with_ancestor(page):
    # Return a column node id that has at least one predecessor (so an ancestry exists).
    return page.evaluate("""() => {
      const n = window.__cy.nodes().filter(x =>
        x.data('parent') && x.predecessors().nodes().length > 0)[0];
      return n ? n.id() : null;
    }""")


def test_tap_column_dims_non_ancestors_and_keeps_chain_lit(page, live_server):
    _open_table(page, live_server)
    col = _first_col_with_ancestor(page)
    assert col, "fixture should have a column with an ancestor"
    page.evaluate(f"window.__cy.getElementById('{col}').emit('tap')")
    page.wait_for_function("window.__cy.elements('.dimmed').length > 0")
    # the tapped column and its whole ancestor chain (+ their table boxes) stay lit
    lit_ok = page.evaluate(f"""() => {{
      const n = window.__cy.getElementById('{col}');
      const keep = n.union(n.predecessors());
      const withBoxes = keep.union(keep.parents());
      return withBoxes.every(e => !e.hasClass('dimmed'));
    }}""")
    assert lit_ok is True
    # at least one non-ancestor element is dimmed
    assert page.evaluate("window.__cy.elements('.dimmed').length > 0")
    # recreate SQL still shows (existing behavior preserved)
    page.wait_for_function(
        "document.getElementById('sql-text').innerText.trim().length > 0")
    assert page.inner_text("#sql-title").lower().startswith("recreate")


def test_tap_background_clears_highlight(page, live_server):
    _open_table(page, live_server)
    col = _first_col_with_ancestor(page)
    page.evaluate(f"window.__cy.getElementById('{col}').emit('tap')")
    page.wait_for_function("window.__cy.elements('.dimmed').length > 0")
    # tapping empty canvas (core tap: ev.target === cy) clears the dim
    page.evaluate("window.__cy.emit('tap')")
    page.wait_for_function("window.__cy.elements('.dimmed').length === 0")


def test_tap_edge_highlights_target_ancestry(page, live_server):
    _open_table(page, live_server)
    col = _first_col_with_ancestor(page)
    # tap an edge whose target is that column -> highlight the target's ancestry
    page.evaluate(f"""() => {{
      const e = window.__cy.edges().filter(x => x.target().id() === '{col}')[0];
      e.emit('tap');
    }}""")
    page.wait_for_function("window.__cy.elements('.dimmed').length > 0")
    lit_ok = page.evaluate(f"""() => {{
      const n = window.__cy.getElementById('{col}');
      const keep = n.union(n.predecessors()).union(n.predecessors().parents());
      return keep.every(e => !e.hasClass('dimmed'));
    }}""")
    assert lit_ok is True
