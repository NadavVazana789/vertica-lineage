# src/vcl/viewer/models.py
from __future__ import annotations
from enum import Enum
from pydantic import BaseModel, ConfigDict, Field


class Direction(str, Enum):
    upstream = "upstream"
    downstream = "downstream"
    both = "both"


class Health(BaseModel):
    timestamp: str | None = None
    report: dict


class TableSummary(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    schema_: str = Field(alias="schema", serialization_alias="schema")
    name: str
    kind: str
    is_staging: bool
    is_source: bool
    self_ref: bool
    no_swap: bool


class GraphNode(TableSummary):
    pass


class GraphEdge(BaseModel):
    src: str
    dst: str
    transform_kind: str


class Graph(BaseModel):
    focus: str
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class ColumnNode(BaseModel):
    id: str
    table_id: str
    name: str
    is_staging: bool
    is_source: bool


class ColumnGraph(BaseModel):
    focus: str
    nodes: list[ColumnNode]
    edges: list[GraphEdge]


class ColumnSummary(BaseModel):
    id: str
    table_id: str
    name: str
    ordinal: int
    data_type: str | None = None
    resolved: bool


class RecreateSql(BaseModel):
    column_id: str
    recreate_sql: str | None = None


class HopSql(BaseModel):
    src: str
    dst: str
    transform_kind: str
    hop_sql: str | None = None
