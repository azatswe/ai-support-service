"""Shared input schema that rejects unexpected request fields."""

from pydantic import BaseModel, ConfigDict


class InputModel(BaseModel):
    """Reject unexpected input fields on every request contract."""

    model_config = ConfigDict(extra="forbid")
