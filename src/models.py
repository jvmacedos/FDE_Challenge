"""Pydantic models for the output JSON. Unknown keys (e.g. any price field) are rejected."""
from typing import Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MatchMethod = Literal["ridgeline_part_number", "cross_reference", "description", "llm"]


class Line(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line: int = Field(ge=1)
    as_written: str
    quantity: Optional[Union[int, float]] = None
    unit: Optional[str] = None
    ridgeline_part_number: Optional[str] = None
    match_method: Optional[MatchMethod] = None
    confidence: Optional[float] = Field(default=None, ge=0, le=1)
    needs_review: bool
    flags: list[str] = Field(default_factory=list)
    note: Optional[str] = None
    # Internal only (exclude=True keeps it out of the JSON): text the matcher should use when it
    # differs from as_written (relative lines, chain overrides).
    match_text: Optional[str] = Field(default=None, exclude=True)

    @field_validator("as_written")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("as_written must not be empty")
        return v

    @field_validator("quantity", mode="before")
    @classmethod
    def _no_bool_quantity(cls, v):
        if isinstance(v, bool):
            raise ValueError("quantity must be a number")
        return v

    @field_validator("quantity")
    @classmethod
    def _non_negative(cls, v):
        if v is not None and v < 0:
            raise ValueError("quantity must not be negative")
        return v


class RfqOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rfq_id: str
    customer_id: Optional[str] = None
    customer_name: Optional[str] = None
    non_item_rows: list[str] = Field(default_factory=list)
    lines: list[Line]

    @field_validator("rfq_id")
    @classmethod
    def _no_extension(cls, v: str) -> str:
        if v.endswith(".json") or not v:
            raise ValueError("rfq_id must be the file name without .json")
        return v

    @model_validator(mode="after")
    def _sequential_lines(self):
        if [ln.line for ln in self.lines] != list(range(1, len(self.lines) + 1)):
            raise ValueError("lines must be numbered 1, 2, 3 ... in order")
        return self
