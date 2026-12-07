"""Who acts at the human gates. In a sandbox, demo personas: the visitor switches between them (ADR 36).
In a company product, the same fields come from real members with their own login."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

Role = Literal["sales_assistant", "sales_manager"]


class Persona(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    name: str
    role: Role
    approval_limit: float | None  # None: no limit
