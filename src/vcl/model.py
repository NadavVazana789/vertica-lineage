from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional

STG_SUFFIX = "_stg"
SRC_SCHEMA_PREFIX = "src_"

def is_staging_name(name: str) -> bool:
    return name.lower().endswith(STG_SUFFIX)

def base_name(name: str) -> str:
    return name[: -len(STG_SUFFIX)] if is_staging_name(name) else name

def is_source_schema(schema: str) -> bool:
    return schema.lower().startswith(SRC_SCHEMA_PREFIX)

def table_id(schema: str, name: str) -> str:
    return f"{schema}.{name}".lower()

def column_id(schema: str, name: str, column: str) -> str:
    return f"{schema}.{name}.{column}".lower()

@dataclass(frozen=True)
class Origin:
    file: Optional[str] = None
    dag_id: Optional[str] = None
    task_id: Optional[str] = None

@dataclass
class Statement:
    id: str
    origin: Origin
    raw_sql: str
    kind: str
    parse_status: str = "ok"
    error: Optional[str] = None

@dataclass
class Table:
    id: str
    schema: str
    name: str
    kind: str = "table"
    is_staging: bool = False
    is_source: bool = False
    self_ref: bool = False
    no_swap: bool = False
    origin: Optional[Origin] = None

@dataclass
class Column:
    id: str
    table_id: str
    name: str
    ordinal: int
    data_type: Optional[str] = None
    recreate_sql: Optional[str] = None
    resolved: bool = True

@dataclass
class TableEdge:
    src_table_id: str
    dst_table_id: str
    statement_id: str
    transform_kind: str = "select"

@dataclass
class ColumnEdge:
    src_column_id: str
    dst_column_id: str
    statement_id: str
    transform_kind: str = "select"
    hop_sql: Optional[str] = None

@dataclass
class Graph:
    tables: dict
    columns: dict
    table_edges: list
    column_edges: list

@dataclass
class BuildReport:
    unresolved: list = field(default_factory=list)
    no_swap: list = field(default_factory=list)
    cycles: list = field(default_factory=list)
    unresolved_star: list = field(default_factory=list)
    repo_revision: Optional[str] = None
    catalog_snapshot_id: Optional[str] = None
    timestamp: Optional[str] = None
