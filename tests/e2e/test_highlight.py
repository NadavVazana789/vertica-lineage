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
    # nit 2: keep-set includes the tapped column's own table box (mirrors column test)
    lit_ok = page.evaluate(f"""() => {{
      const n = window.__cy.getElementById('{col}');
      const keep = n.union(n.predecessors()).union(n.union(n.predecessors()).parents());
      return keep.every(e => !e.hasClass('dimmed'));
    }}""")
    assert lit_ok is True
    # nit 3: hop (or recreate) SQL still shows after the edge tap
    page.wait_for_function(
        "document.getElementById('sql-text').innerText.trim().length > 0")
    assert page.inner_text("#sql-title").lower().startswith(("hop", "recreate"))


def _tap_first_ancestor_col(page):
    col = _first_col_with_ancestor(page)
    page.evaluate(f"window.__cy.getElementById('{col}').emit('tap')")
    page.wait_for_function("window.__cy.elements('.dimmed').length > 0")
    return col


def test_dimmed_elements_have_reduced_opacity(page, live_server):
    _open_table(page, live_server)
    _tap_first_ancestor_col(page)
    # a dimmed element renders at the configured low opacity; a lit one at full.
    dim_op = page.evaluate(
        "parseFloat(window.__cy.elements('.dimmed')[0].style('opacity'))")
    assert dim_op < 0.3
    lit_op = page.evaluate("""() => {
      const lit = window.__cy.elements().filter(e => !e.hasClass('dimmed'))[0];
      return parseFloat(lit.style('opacity'));
    }""")
    assert lit_op > 0.8


def test_highlight_works_in_dark_mode(page, live_server):
    _open_table(page, live_server)
    # Mark the current cy so we can detect when the dark-mode re-render replaces it.
    page.evaluate("if (window.__cy) window.__cy._prev = true")
    page.click("#theme-btn")  # toggle to dark; triggers async re-render
    page.wait_for_function("document.body.classList.contains('dark')")
    # Wait until the re-render has produced a NEW cy (without the _prev marker).
    page.wait_for_function(
        "window.__cy && !window.__cy._prev && window.__cy.nodes().length > 0")
    _tap_first_ancestor_col(page)
    assert page.evaluate("window.__cy.elements('.dimmed').length > 0")
