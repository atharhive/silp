"""Data shapes shared between skills (what flows through envelopes from task to task)."""

from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class _Shape(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BomItem(_Shape):
    """One line of a bill of materials."""

    line_id: str
    description: str
    spec: str = ""
    quantity: float = Field(gt=0)
    unit: str
    category: str = "other"
    is_code: bool = False  # the row carried a schedule-of-rates item code (e.g. DSR 5.9.1)
    bag_kg: float | None = None  # weight of one bag when the unit is bags
    source_ref: dict[str, Any] = Field(default_factory=dict)


class QuoteItem(_Shape):
    """What one vendor quoted for one BOM line."""

    line_id: str
    unit_price: float = Field(ge=0)
    unit: str
    gst_pct: float = Field(default=18.0, ge=0, le=40)
    freight: float = Field(default=0.0, ge=0)  # total freight for the line, INR
    lead_time_days: int = Field(default=0, ge=0)


class Quote(_Shape):
    """A parsed vendor quote."""

    vendor_id: str
    vendor_name: str
    items: list[QuoteItem]
    validity_date: date | None = None
    exclusions: list[str] = Field(default_factory=list)
    source_ref: dict[str, Any] = Field(default_factory=dict)
