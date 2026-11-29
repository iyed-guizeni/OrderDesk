"""Postgres-backed LangGraph checkpoint setup and connections."""

from typing import get_args

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg.rows import dict_row
from pydantic import BaseModel

from orderdesk.workflow.state import WorkflowState


def _models_in(annotation) -> set[type[BaseModel]]:
    """Every Pydantic model named in a type annotation, and in those models' fields (e.g. `DraftOrder | None`)."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        found = {annotation}
        for field in annotation.model_fields.values():
            found |= _models_in(field.annotation)
        return found
    return set().union(*(_models_in(arg) for arg in get_args(annotation)))


# Only our own state types may be loaded back from a checkpoint (LangGraph will soon block unlisted types).
# Derived from WorkflowState, so a new state field is allowed automatically.
STATE_TYPES = _models_in(WorkflowState)


def open_checkpointer(database_url: str) -> PostgresSaver:
    """Open a PostgresSaver on its own long-lived, autocommit connection."""
    conn = psycopg.connect(
        database_url,
        autocommit=True,
        prepare_threshold=0,
        row_factory=dict_row,
    )
    return PostgresSaver(conn, serde=JsonPlusSerializer(allowed_msgpack_modules=STATE_TYPES))


def setup_checkpointer(database_url: str) -> None:
    """Create LangGraph's Postgres checkpoint tables; safe to call repeatedly."""
    saver = open_checkpointer(database_url)
    try:
        saver.setup()
    finally:
        saver.conn.close()
