"""NSE public archive adapters: UDiFF derivative bhavcopies and daily index closes.

Parsers are pure functions (bytes → DataFrame) so they can be tested on stored files.

Unit facts verified against the 26-Nov-2026 F&O file (see METHODOLOGY):
* ``TtlTradgVol`` is in **contracts**; ``OpnIntrst`` / ``ChngInOpnIntrst`` are in **units**
  (contracts × lot size); ``TtlTrfVal`` is premium-plus-strike notional turnover in ₹.
* For contracts that did not trade, ``SttlmPric`` is an exchange-computed theoretical price,
  not a market price. Analytics must filter on traded volume before using it.
"""

from __future__ import annotations

import io
import re
import zipfile
from datetime import date, datetime
from email.utils import parsedate_to_datetime

import numpy as np
import pandas as pd

from nifty_vol_lab.errors import ParseError, SchemaChangedError

UDIFF_COLUMNS = {
    "TradDt", "BizDt", "Sgmt", "Src", "FinInstrmTp", "FinInstrmId", "ISIN", "TckrSymb",
    "SctySrs", "XpryDt", "FininstrmActlXpryDt", "StrkPric", "OptnTp", "FinInstrmNm", "OpnPric",
    "HghPric", "LwPric", "ClsPric", "LastPric", "PrvsClsgPric", "UndrlygPric", "SttlmPric",
    "OpnIntrst", "ChngInOpnIntrst", "TtlTradgVol", "TtlTrfVal", "TtlNbOfTxsExctd", "SsnId",
    "NewBrdLotQty", "Rmks", "Rsvd1", "Rsvd2", "Rsvd3", "Rsvd4",
}
UDIFF_REQUIRED = {
    "TradDt", "Sgmt", "FinInstrmTp", "TckrSymb", "FininstrmActlXpryDt", "StrkPric", "OptnTp",
    "OpnPric", "HghPric", "LwPric", "ClsPric", "LastPric", "PrvsClsgPric", "UndrlygPric",
    "SttlmPric", "OpnIntrst", "ChngInOpnIntrst", "TtlTradgVol", "TtlTrfVal",
    "TtlNbOfTxsExctd", "NewBrdLotQty",
}

INDEX_CLOSE_COLUMNS = {
    "Index Name", "Index Date", "Open Index Value", "High Index Value", "Low Index Value",
    "Closing Index Value", "Points Change", "Change(%)", "Volume", "Turnover (Rs. Cr.)", "P/E",
    "P/B", "Div Yield",
}

PANEL_COLUMNS = [
    "trade_date", "segment", "instrument_type", "symbol", "expiry_date", "strike",
    "option_type", "open", "high", "low", "close", "last", "prev_close", "underlying_price",
    "settlement_price", "oi_units", "oi_change_units", "volume_contracts", "turnover_inr",
    "n_trades", "lot_size", "instrument_name",
]


def fo_url(template: str, d: date) -> str:
    return template.format(yyyymmdd=d.strftime("%Y%m%d"))


def index_close_url(template: str, d: date) -> str:
    return template.format(ddmmyyyy=d.strftime("%d%m%Y"))


def _read_single_csv_from_zip(data: bytes) -> tuple[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if len(names) != 1:
            raise ParseError(f"expected exactly one CSV in archive, found {zf.namelist()}")
        return names[0], zf.read(names[0])


def parse_udiff_bhavcopy(data: bytes, source_name: str = "udiff") -> pd.DataFrame:
    """Parse a zipped UDiFF bhavcopy into the raw column layout (strings → typed)."""
    _, csv_bytes = _read_single_csv_from_zip(data)
    try:
        raw = pd.read_csv(io.BytesIO(csv_bytes), dtype=str, keep_default_na=False)
    except (pd.errors.ParserError, UnicodeDecodeError) as exc:
        raise ParseError(f"{source_name}: unreadable CSV: {exc}") from exc
    cols = {c.strip() for c in raw.columns}
    if not UDIFF_REQUIRED <= cols:
        raise SchemaChangedError(source_name, UDIFF_REQUIRED, cols)
    raw.columns = [c.strip() for c in raw.columns]
    return raw


def normalize_derivatives(raw: pd.DataFrame, instrument_types: set[str] | None = None
                          ) -> pd.DataFrame:
    """Standardise a UDiFF derivatives frame to the panel schema (``PANEL_COLUMNS``)."""
    df = raw if instrument_types is None else raw[raw["FinInstrmTp"].isin(instrument_types)]
    num = lambda c: pd.to_numeric(df[c].replace("", np.nan), errors="coerce")  # noqa: E731
    out = pd.DataFrame({
        "trade_date": pd.to_datetime(df["TradDt"], format="%Y-%m-%d").dt.date,
        "segment": df["Sgmt"].str.strip(),
        "instrument_type": df["FinInstrmTp"].str.strip(),
        "symbol": df["TckrSymb"].str.strip(),
        "expiry_date": pd.to_datetime(df["FininstrmActlXpryDt"], format="%Y-%m-%d").dt.date,
        "strike": num("StrkPric"),
        "option_type": df["OptnTp"].str.strip().replace("", None),
        "open": num("OpnPric"),
        "high": num("HghPric"),
        "low": num("LwPric"),
        "close": num("ClsPric"),
        "last": num("LastPric"),
        "prev_close": num("PrvsClsgPric"),
        "underlying_price": num("UndrlygPric"),
        "settlement_price": num("SttlmPric"),
        "oi_units": num("OpnIntrst"),
        "oi_change_units": num("ChngInOpnIntrst"),
        "volume_contracts": num("TtlTradgVol"),
        "turnover_inr": num("TtlTrfVal"),
        "n_trades": num("TtlNbOfTxsExctd"),
        "lot_size": num("NewBrdLotQty"),
        "instrument_name": df["FinInstrmNm"].str.strip(),
    })
    return out.reset_index(drop=True)[PANEL_COLUMNS]


_SLUG = re.compile(r"[^A-Z0-9]+")


def index_slug(name: str) -> str:
    """'Nifty 10 yr Benchmark G-Sec (Clean Price)' → 'NIFTY_10_YR_BENCHMARK_G_SEC_CLEAN_PRICE'."""
    return _SLUG.sub("_", name.upper()).strip("_")


def parse_index_close(data: bytes, source_name: str = "ind_close_all") -> pd.DataFrame:
    """Parse ``ind_close_all_DDMMYYYY.csv``. '-' means not applicable and becomes NaN."""
    try:
        raw = pd.read_csv(io.BytesIO(data), dtype=str, keep_default_na=False)
    except (pd.errors.ParserError, UnicodeDecodeError) as exc:
        raise ParseError(f"{source_name}: unreadable CSV: {exc}") from exc
    raw.columns = [c.strip() for c in raw.columns]
    cols = set(raw.columns)
    required = {"Index Name", "Index Date", "Closing Index Value"}
    if not required <= cols:
        raise SchemaChangedError(source_name, INDEX_CLOSE_COLUMNS, cols)

    def num(c: str) -> pd.Series:
        if c not in raw.columns:
            return pd.Series(np.nan, index=raw.index)
        return pd.to_numeric(raw[c].str.strip().replace({"-": np.nan, "": np.nan}),
                             errors="coerce")

    out = pd.DataFrame({
        "index_name": raw["Index Name"].str.strip(),
        "index_date": pd.to_datetime(raw["Index Date"].str.strip(), format="%d-%m-%Y").dt.date,
        "open": num("Open Index Value"),
        "high": num("High Index Value"),
        "low": num("Low Index Value"),
        "close": num("Closing Index Value"),
        "points_change": num("Points Change"),
        "pct_change": num("Change(%)"),
        "volume": num("Volume"),
        "turnover_inr_cr": num("Turnover (Rs. Cr.)"),
        "pe": num("P/E"),
        "pb": num("P/B"),
        "div_yield": num("Div Yield"),
    })
    out["slug"] = out["index_name"].map(index_slug)
    return out


def parse_last_modified(value: str | None) -> datetime | None:
    """HTTP Last-Modified header → aware datetime (server-reported file time)."""
    if not value:
        return None
    try:
        ts = parsedate_to_datetime(value)  # RFC 7231 / RFC 2822 date, e.g. "Thu, 26 Nov 2026 13:41:10 GMT"
    except (ValueError, TypeError, IndexError):
        return None
    return ts if ts.tzinfo is not None else None
