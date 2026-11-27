"""Canonical record schemas shared by every source adapter."""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any

import pandas as pd
from pydantic import BaseModel, Field, field_validator

SYNTHETIC_SOURCE = "SYNTHETIC_TEST_FIXTURE"


class Status(StrEnum):
    CONFIRMED = "confirmed"
    PROVISIONAL = "provisional"
    REVISED = "revised"
    ESTIMATED = "estimated"


class Unit(StrEnum):
    PCT = "pct"  # percent per annum, e.g. 6.25 means 6.25 %
    BP = "bp"  # basis points
    INDEX_POINTS = "index_points"
    INR_PER_USD = "inr_per_usd"
    INR_CR = "inr_cr"  # ₹ crore (1e7 rupees)
    USD_MN = "usd_mn"  # US$ million
    YEARS = "years"
    CONTRACTS = "contracts"
    RATIO = "ratio"
    UNSPECIFIED = "unspecified"  # source does not state the unit; shown verbatim


#: Columns every observation frame passed to ``MarketStore.upsert_observations`` must carry.
OBSERVATION_COLUMNS: tuple[str, ...] = (
    "series_id",
    "observation_date",
    "value",
    "unit",
    "currency",
    "source",
    "source_file",
    "published_at",
    "retrieved_at",
    "status",
    "methodology_version",
    "attributes",
)


class SeriesDef(BaseModel):
    """Catalogue entry describing one time series."""

    series_id: str
    description: str
    unit: Unit
    currency: str | None = None
    frequency: str = "daily"
    source: str
    dataset: str
    category: str
    tenor_years: float | None = None
    methodology_version: str = "1"


class Observation(BaseModel):
    """One published value. ``published_at`` is None when the source does not state it."""

    series_id: str
    observation_date: date
    value: float | None
    unit: Unit
    currency: str | None = None
    source: str
    source_file: str
    published_at: datetime | None = None
    retrieved_at: datetime
    status: Status = Status.CONFIRMED
    methodology_version: str = "1"
    attributes: dict[str, Any] = Field(default_factory=dict)

    @field_validator("retrieved_at", "published_at")
    @classmethod
    def _aware(cls, v: datetime | None) -> datetime | None:
        if v is not None and v.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        return v


def observations_frame(rows: list[Observation]) -> pd.DataFrame:
    """Convert validated Observation models to the canonical DataFrame layout."""
    if not rows:
        return pd.DataFrame(columns=list(OBSERVATION_COLUMNS))
    df = pd.DataFrame([r.model_dump() for r in rows])
    df["unit"] = df["unit"].astype(str)
    df["status"] = df["status"].astype(str)
    return df[list(OBSERVATION_COLUMNS)]
