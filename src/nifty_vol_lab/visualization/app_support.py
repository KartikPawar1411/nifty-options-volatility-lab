"""Helpers shared by the three Streamlit apps: store access, freshness rows, DQ tables."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime

import duckdb
import pandas as pd
import streamlit as st

from nifty_vol_lab.config import Settings, load_settings
from nifty_vol_lab.errors import MarketDataError, SyntheticDataError
from nifty_vol_lab.storage import MarketStore, assert_real_market_store
from nifty_vol_lab.storage import derived as D


@st.cache_resource
def settings() -> Settings:
    return load_settings()


def open_store() -> MarketStore | None:
    """Read-only store; refuses synthetic data; returns None (with a message) if unavailable."""
    s = settings()
    try:
        store = MarketStore(s.db_path, read_only=True)
        assert_real_market_store(store)
        return store
    except SyntheticDataError as exc:
        st.error(str(exc))
        st.stop()
    except (MarketDataError, duckdb.IOException) as exc:
        st.warning(
            f"Market store unavailable ({exc}). If ingestion is running, retry when it "
            "finishes. Derived datasets below are still shown."
        )
    return None


@st.cache_data(ttl=300, show_spinner=False)
def derived(project: str, name: str) -> pd.DataFrame | None:
    return D.load(settings(), project, name)


def require(project: str, names: Sequence[str]) -> dict[str, pd.DataFrame]:
    out = {}
    for n in names:
        df = derived(project, n)
        if df is None:
            st.error(
                f"Derived dataset '{project}/{n}' not found. Build it with:\n\n"
                "`uv run python scripts/ingest.py --all` then "
                "`uv run python scripts/build_reports.py`"
            )
            st.stop()
        out[n] = df
    return out


@st.cache_data(ttl=300, show_spinner=False)
def freshness_rows(
    series_like: tuple[tuple[str, str], ...],
) -> list[tuple[str, date | None, datetime | None]]:
    """[(label, last observation date, last retrieval)] for series_id LIKE patterns."""
    store = open_store()
    rows: list[tuple[str, date | None, datetime | None]] = []
    if store is None:
        return [(lbl, None, None) for lbl, _ in series_like]
    fr = store.latest_dates()
    for label, pattern in series_like:
        prefix = pattern.rstrip("%")
        sub = fr[fr["series_id"].str.startswith(prefix)]
        if sub.empty:
            rows.append((label, None, None))
        else:
            rows.append(
                (
                    label,
                    pd.Timestamp(sub["last_date"].max()).date(),
                    pd.Timestamp(sub["last_retrieved"].max()).to_pydatetime(),
                )
            )
    return rows


@st.cache_data(ttl=300, show_spinner=False)
def dq_tables(
    datasets: tuple[str, ...], series_prefixes: tuple[str, ...]
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    store = open_store()
    if store is None:
        e = pd.DataFrame()
        return e, e, e, e
    fetch = store.fetch_summary(list(datasets))
    val = store.validation_summary(list(datasets))
    fr = store.latest_dates()
    fr = fr[fr["series_id"].str.startswith(series_prefixes)]
    cat = store.series_catalog()[["series_id", "description", "unit"]]
    fr = fr.merge(cat, on="series_id", how="left")[
        ["series_id", "description", "unit", "last_date", "n_obs", "last_retrieved"]
    ]
    raw = store.raw_files()
    raw = raw[raw["dataset"].isin(datasets)][
        [
            "dataset",
            "for_date",
            "original_name",
            "url",
            "size_bytes",
            "retrieved_at",
            "acquisition",
            "parse_status",
            "file_id",
        ]
    ].sort_values("for_date", ascending=False)
    return fetch, val, fr, raw
