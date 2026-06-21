from __future__ import annotations
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from vcl.schema import SchemaResolver

class StarUnresolved(Exception):
    def __init__(self, table: str):
        super().__init__(f"cannot expand SELECT * — unknown schema for {table}")
        self.table = table

def _schema_dict(expression: exp.Expression, resolver: SchemaResolver) -> dict:
    schema: dict = {}
    has_star = bool(expression.find(exp.Star))
    for tbl in expression.find_all(exp.Table):
        # Skip INSERT/MERGE targets — they are write destinations, not schema sources.
        if isinstance(tbl.parent, (exp.Insert, exp.Into)):
            continue
        db, name = tbl.db, tbl.name
        cols = resolver.resolve(db, name)
        if cols is None:
            if has_star:
                raise StarUnresolved(f"{db}.{name}")
            continue
        schema.setdefault(db, {})[name] = {c.name: c.data_type for c in cols}
    return schema

def qualify_expression(select: exp.Expression, resolver: SchemaResolver) -> exp.Expression:
    schema = _schema_dict(select, resolver)
    return qualify(select.copy(), schema=schema, dialect="vertica",
                   qualify_columns=True, expand_stars=True, validate_qualify_columns=False)
