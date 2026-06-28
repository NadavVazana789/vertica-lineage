# tests/e2e/test_csv_export.py
from pathlib import Path
import pytest

pytestmark = pytest.mark.e2e


def test_csv_escape_quotes_only_when_needed(page, live_server):
    page.goto(live_server)
    out = page.evaluate("""async () => {
      const m = await import('/js/csv.js');
      return [
        m.csvEscape('plain'),
        m.csvEscape('a,b'),
        m.csvEscape('he said "hi"'),
        m.csvEscape('line1\\nline2'),
      ];
    }""")
    assert out == ['plain', '"a,b"', '"he said ""hi"""', '"line1\nline2"']


def test_to_csv_builds_lines(page, live_server):
    page.goto(live_server)
    out = page.evaluate("""async () => {
      const m = await import('/js/csv.js');
      return m.toCsv(['schema', 'table', 'columns_used'],
                     [['dw', 'orders', 'a, b'], ['src_sales', 'orders_raw', 'amount']]);
    }""")
    assert out == ('schema,table,columns_used\n'
                   'dw,orders,"a, b"\n'
                   'src_sales,orders_raw,amount')
