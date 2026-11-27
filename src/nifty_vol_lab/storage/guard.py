"""Guards that keep synthetic fixtures away from anything presented as market information."""

from __future__ import annotations

from nifty_vol_lab.errors import SyntheticDataError
from nifty_vol_lab.storage.database import MarketStore


def assert_real_market_store(store: MarketStore) -> None:
    """Raise if the store contains any synthetic test-fixture rows.

    Dashboards call this on start-up. Synthetic fixtures exist only for automated tests and
    are only ever loaded into temporary stores created by the test-suite.
    """
    if store.contains_synthetic():
        raise SyntheticDataError(
            f"{store.db_path} contains rows with source=SYNTHETIC_TEST_FIXTURE. "
            "Synthetic fixtures must never be displayed as market data. "
            "Point the dashboard at the production store (data/processed/market.duckdb)."
        )
