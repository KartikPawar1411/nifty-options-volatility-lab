"""Raw-store immutability, idempotent upserts, revisions/vintages, as-of queries, guards."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pandas as pd
import pytest

from nifty_vol_lab.errors import IntegrityError, MarketDataError, SyntheticDataError
from nifty_vol_lab.storage import (
    OBSERVATION_COLUMNS,
    SYNTHETIC_SOURCE,
    MarketStore,
    RawFileStore,
    assert_real_market_store,
    check_integrity,
)

T0 = datetime(2026, 3, 1, 12, tzinfo=UTC)


def obs(
    value: float,
    retrieved: datetime = T0,
    d: date = date(2026, 3, 2),
    source: str = SYNTHETIC_SOURCE,
) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "series_id": "TEST.SERIES",
                "observation_date": d,
                "value": value,
                "unit": "pct",
                "currency": "INR",
                "source": source,
                "source_file": "abc",
                "published_at": None,
                "retrieved_at": retrieved,
                "status": "confirmed",
                "methodology_version": "1",
                "attributes": {},
            }
        ]
    )[list(OBSERVATION_COLUMNS)]


def test_raw_store_idempotent_and_immutable(raw: RawFileStore) -> None:
    kw = dict(
        source="s",
        dataset="d",
        for_date=date(2026, 3, 2),
        original_name="f.csv",
        retrieved_at=T0,
        expected_kind="csv",
    )
    m1, created1 = raw.put(b"a,b\n1,2\n", **kw)
    m2, created2 = raw.put(b"a,b\n1,2\n", **kw)
    m3, created3 = raw.put(b"a,b\n1,3\n", **kw)  # revised content for the same date
    assert created1 and not created2 and created3
    assert m1.file_id == m2.file_id != m3.file_id
    assert raw.read(m1.relative_path) == b"a,b\n1,2\n"
    assert raw.read(m3.relative_path) == b"a,b\n1,3\n"  # both versions preserved


def test_raw_store_requires_aware_timestamp(raw: RawFileStore) -> None:
    with pytest.raises(ValueError):
        raw.put(
            b"x\n",
            source="s",
            dataset="d",
            for_date=None,
            original_name="f",
            retrieved_at=datetime(2026, 1, 1),
        )


@pytest.mark.parametrize(
    ("data", "kind"),
    [(b"", "any"), (b"<html>oops</html>", "csv"), (b"PK\x03\x04garbage", "zip"), (b"abc", "zip")],
)
def test_integrity_rejects_bad_payloads(data: bytes, kind: str) -> None:
    with pytest.raises(IntegrityError):
        check_integrity(data, kind)


def test_upsert_is_idempotent(store: MarketStore) -> None:
    r1 = store.upsert_observations(obs(5.0))
    r2 = store.upsert_observations(obs(5.0))
    assert (r1.inserted, r2.inserted, r2.unchanged) == (1, 0, 1)
    assert len(store.observations(["TEST.SERIES"])) == 1


def test_revision_creates_vintage_and_as_of_view(store: MarketStore) -> None:
    store.upsert_observations(obs(5.0, T0))
    r = store.upsert_observations(obs(5.25, T0 + timedelta(days=1)))
    assert r.revised == 1
    latest = store.observations(["TEST.SERIES"])
    assert latest["value"].tolist() == [5.25]
    assert latest["status"].tolist() == ["revised"]
    assert latest["vintage"].tolist() == [2]
    past = store.observations(["TEST.SERIES"], as_of=T0 + timedelta(hours=1))
    assert past["value"].tolist() == [5.0]  # point-in-time view: no look-ahead


def test_as_of_requires_aware(store: MarketStore) -> None:
    store.upsert_observations(obs(5.0))
    with pytest.raises(ValueError):
        store.observations(["TEST.SERIES"], as_of=datetime(2026, 3, 5))


def test_conflicting_batch_rejected(store: MarketStore) -> None:
    with pytest.raises(MarketDataError):
        store.upsert_observations(pd.concat([obs(5.0), obs(6.0)]))


def test_missing_columns_rejected(store: MarketStore) -> None:
    with pytest.raises(MarketDataError):
        store.upsert_observations(obs(5.0).drop(columns=["unit"]))


def test_wide_keeps_gaps(store: MarketStore) -> None:
    store.upsert_observations(
        pd.concat([obs(5.0, d=date(2026, 3, 2)), obs(5.1, d=date(2026, 3, 4))])
    )
    w = store.wide(["TEST.SERIES"])
    assert len(w) == 2  # 3-Mar absent, not forward-filled


def test_synthetic_guard(store: MarketStore) -> None:
    store.upsert_observations(obs(5.0))
    with pytest.raises(SyntheticDataError):
        assert_real_market_store(store)


def test_guard_passes_for_real_source(store: MarketStore) -> None:
    store.upsert_observations(obs(5.0, source="NSE"))
    assert_real_market_store(store)


def test_rewriting_existing_panel_then_registering_series(store: MarketStore) -> None:
    # regression: an unconsumed fetchone() result on the shared writer connection made the
    # next statement fail when a panel partition already existed (seen on re-import).
    from datetime import date as _date

    from nifty_vol_lab.storage import SeriesDef, Unit

    df = pd.DataFrame({"symbol": ["X"], "value": [1.0]})
    assert store.write_panel("p", _date(2026, 3, 2), df, "a" * 64)
    assert not store.write_panel("p", _date(2026, 3, 2), df, "a" * 64)
    store.register_series(
        [
            SeriesDef(
                series_id="T.S",
                description="t",
                unit=Unit.PCT,
                source="NSE",
                dataset="d",
                category="c",
            )
        ]
    )
    assert "T.S" in set(store.series_catalog()["series_id"])
