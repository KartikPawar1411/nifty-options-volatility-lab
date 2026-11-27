"""Shared test fixtures. Every store created here lives in pytest's tmp_path."""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from nifty_vol_lab.config import Settings, load_settings
from nifty_vol_lab.storage import SYNTHETIC_SOURCE, MarketStore, RawFileStore


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    base = load_settings()
    rt = base.runtime.model_copy(update={"data_dir": tmp_path / "data"})
    return base.model_copy(update={"runtime": rt})


@pytest.fixture
def store(settings: Settings) -> MarketStore:
    s = MarketStore(settings.db_path)
    yield s
    s.close()


@pytest.fixture
def raw(settings: Settings) -> RawFileStore:
    return RawFileStore(settings.raw_dir)


def put_fixture(
    raw: RawFileStore,
    store: MarketStore,
    data: bytes,
    dataset: str,
    for_date: date,
    name: str,
    kind: str = "any",
):
    """Store synthetic bytes under the SYNTHETIC source and register them in the manifest."""
    meta, _ = raw.put(
        data,
        source=SYNTHETIC_SOURCE,
        dataset=dataset,
        for_date=for_date,
        original_name=name,
        retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
        expected_kind=kind,
    )
    store.record_raw_file(meta)
    return meta
