"""Shared building blocks for the project's Pydantic contracts."""

from pydantic import BaseModel, ConfigDict


class StrictModel(BaseModel):
    """Base model that rejects unknown fields.

    Unknown fields are almost always a typo or an undocumented contract change,
    so we fail loudly instead of silently ignoring them.
    """

    model_config = ConfigDict(extra="forbid")
