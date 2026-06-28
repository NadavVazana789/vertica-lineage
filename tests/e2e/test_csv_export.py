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


# A synthetic upstream graph for focus dw.orders:
#   src_sales.orders_raw.{order_id,amount} -> dw.orders_stg.{...} (staging) -> dw.orders.{...}
_GRAPH = """{
  focus: 'dw.orders',
  nodes: [
    {id:'dw.orders.order_id', table_id:'dw.orders', name:'order_id', is_staging:false, is_source:false},
    {id:'dw.orders.amount',   table_id:'dw.orders', name:'amount',   is_staging:false, is_source:false},
    {id:'dw.orders_stg.order_id', table_id:'dw.orders_stg', name:'order_id', is_staging:true, is_source:false},
    {id:'dw.orders_stg.amount',   table_id:'dw.orders_stg', name:'amount',   is_staging:true, is_source:false},
    {id:'src_sales.orders_raw.order_id', table_id:'src_sales.orders_raw', name:'order_id', is_staging:false, is_source:true},
    {id:'src_sales.orders_raw.amount',   table_id:'src_sales.orders_raw', name:'amount',   is_staging:false, is_source:true}
  ],
  edges: [
    {src:'src_sales.orders_raw.order_id', dst:'dw.orders_stg.order_id', transform_kind:'select'},
    {src:'src_sales.orders_raw.amount',   dst:'dw.orders_stg.amount',   transform_kind:'select'},
    {src:'dw.orders_stg.order_id', dst:'dw.orders.order_id', transform_kind:'swap'},
    {src:'dw.orders_stg.amount',   dst:'dw.orders.amount',   transform_kind:'swap'}
  ]
}"""


def test_upstream_rows_group_by_excluding_staging_and_focus(page, live_server):
    page.goto(live_server)
    rows = page.evaluate("""async () => {
      const m = await import('/js/csvexport.js');
      return m.upstreamRows(%s, 'dw.orders');
    }""" % _GRAPH)
    # Staging (dw.orders_stg) and focus (dw.orders) excluded; real source remains.
    assert rows == [['src_sales', 'orders_raw', 'amount, order_id']]


def test_downstream_rows_list_selected_columns_through_staging(page, live_server):
    page.goto(live_server)
    rows = page.evaluate("""async () => {
      const m = await import('/js/csvexport.js');
      return m.downstreamRows(%s, 'src_sales.orders_raw');
    }""" % _GRAPH)
    # Consumer dw.orders is reached through staging; columns are the SELECTED
    # (src_sales.orders_raw) table's columns, and staging is not a row.
    assert rows == [['dw', 'orders', 'amount, order_id']]
