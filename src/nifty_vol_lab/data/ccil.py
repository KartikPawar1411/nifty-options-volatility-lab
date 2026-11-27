"""CCIL public data pages (snapshot of what each page shows by default) and Excel exports.

Fetching is limited to a plain GET of each public page. Date-range history is *not*
scraped; CCIL's own Excel export of the same table (same headers) can be imported through
``nifty_vol_lab.data.manual``. Both paths share the table-normalisation functions below.

CCIL note on every page: "CCIL does not authorize commercial use of the data available in its
website without written permission." This project is non-commercial research; raw files are
never committed or redistributed.
"""

from __future__ import annotations

import re
from datetime import date

import numpy as np
import pandas as pd
from lxml import html as lxml_html

from nifty_vol_lab.errors import ParseError, SchemaChangedError

ZCYC_HEADERS = ["Date", "ß0", "ß1", "ß2", "ß3", "tau1", "tau2"]
TENOR_HEADERS = ["Date", "Tenor Bucket", "Security", "YTM (%)"]
MONEY_MARKET_HEADERS = ["SR NO", "Date", "Type", "Open", "High", "Low", "Last Trade", "Wtd Avg",
                        "Volume('Cr.)"]
SPOT_HEADERS = ["Date", "Rate", "High", "Low", "Volatility"]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def html_tables(data: bytes) -> list[list[list[str]]]:
    """All tables in an HTML document as lists of rows of cell texts."""
    # Decode explicitly: without a <meta charset> lxml assumes Latin-1 and turns 'ß0' into
    # 'Ã0'. Official pages are UTF-8; fall back to lxml's own detection otherwise.
    try:
        doc: str | bytes = data.decode("utf-8")
    except UnicodeDecodeError:
        doc = data
    try:
        tree = lxml_html.fromstring(doc)
    except (ValueError, TypeError) as exc:
        raise ParseError(f"unparseable HTML: {exc}") from exc
    out = []
    for tb in tree.xpath("//table"):
        rows = []
        for tr in tb.xpath(".//tr"):
            cells = [_norm(c.text_content()) for c in tr.xpath("./th|./td")]
            if any(cells):
                rows.append(cells)
        if rows:
            out.append(rows)
    return out


def _table_with_header(data: bytes, header: list[str], name: str) -> pd.DataFrame:
    for rows in html_tables(data):
        if rows[0] == header:
            body = [r for r in rows[1:] if len(r) == len(header)]
            return pd.DataFrame(body, columns=header)
    found = [rows[0] for rows in html_tables(data)]
    raise SchemaChangedError(name, set(header), {c for h in found for c in h})


#: Date layouts CCIL has been observed to use. The same page served "2026-11-26 00:00:00.0"
#: and "26-11-2026" on the same day (27-Nov-2026), so both are accepted explicitly. A format
#: that matches neither raises ParseError rather than being guessed.
_CCIL_DATE_FORMATS = (("%Y-%m-%d", 10), ("%d-%m-%Y", 10), ("%d/%m/%Y", 10), ("%d-%b-%Y", 11))


def _ccil_date(s: pd.Series) -> pd.Series:
    txt = s.astype(str).str.strip()
    for fmt, width in _CCIL_DATE_FORMATS:
        parsed = pd.to_datetime(txt.str.slice(0, width), format=fmt, errors="coerce")
        if parsed.notna().all():
            return parsed.dt.date
    raise ParseError(f"CCIL dates in an unrecognised format: {txt.head(3).tolist()}")


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(",", "").str.strip()
                         .replace({"": np.nan, "-": np.nan}), errors="coerce")


# ----------------------------------------------------------------------------- ZCYC
def normalize_zcyc(table: pd.DataFrame) -> pd.DataFrame:
    """NSS parameter table → columns date, beta0..beta3 (percent), tau1, tau2 (years)."""
    t = table.rename(columns=lambda c: _norm(str(c)))
    t = t.rename(columns={"ß0": "beta0", "ß1": "beta1", "ß2": "beta2", "ß3": "beta3",
                          "β0": "beta0", "β1": "beta1", "β2": "beta2", "β3": "beta3"})
    need = {"Date", "beta0", "beta1", "beta2", "beta3", "tau1", "tau2"}
    if not need <= set(t.columns):
        raise SchemaChangedError("ccil_zcyc", need, set(t.columns))
    out = pd.DataFrame({"date": _ccil_date(t["Date"])})
    for c in ["beta0", "beta1", "beta2", "beta3", "tau1", "tau2"]:
        out[c] = _num(t[c]).to_numpy()
    return out


def parse_zcyc_page(data: bytes) -> pd.DataFrame:
    return normalize_zcyc(_table_with_header(data, ZCYC_HEADERS, "ccil_zcyc"))


# ----------------------------------------------------------------------------- tenor yields
_TBILL = re.compile(r"^(?P<days>\d+)\s*DTB\s*\((?P<mat>\d{2}/\d{2}/\d{4})\)")
_GSEC = re.compile(r"^(?P<cpn>\d+(?:\.\d+)?)%\s*(?:GS|GOI)\s*(?P<yr>\d{4})")
_SDL = re.compile(r"^(?P<cpn>\d+(?:\.\d+)?)%\s*(?P<state>.+?)\s+SGS\s*(?P<yr>\d{4})")


def classify_security(name: str) -> dict[str, object]:
    """Parse CCIL security names into instrument class, coupon and maturity information.

    Only information literally contained in the name is extracted. G-Sec and SDL names carry
    the maturity *year* only, so ``maturity_date`` is left empty for them.
    """
    n = _norm(name).upper()
    if m := _TBILL.match(n):
        d, mth, y = m.group("mat").split("/")
        return {"instrument_class": "TBILL", "coupon_pct": 0.0,
                "maturity_date": date(int(y), int(mth), int(d)), "maturity_year": int(y),
                "issuer": "GOI", "original_tenor_days": int(m.group("days"))}
    if m := _SDL.match(n):
        return {"instrument_class": "SDL", "coupon_pct": float(m.group("cpn")),
                "maturity_date": None, "maturity_year": int(m.group("yr")),
                "issuer": m.group("state").title(), "original_tenor_days": None}
    if m := _GSEC.match(n):
        return {"instrument_class": "GSEC", "coupon_pct": float(m.group("cpn")),
                "maturity_date": None, "maturity_year": int(m.group("yr")),
                "issuer": "GOI", "original_tenor_days": None}
    return {"instrument_class": "OTHER", "coupon_pct": None, "maturity_date": None,
            "maturity_year": None, "issuer": None, "original_tenor_days": None}


def normalize_tenor_yields(table: pd.DataFrame) -> pd.DataFrame:
    t = table.rename(columns=lambda c: _norm(str(c)))
    need = set(TENOR_HEADERS)
    if not need <= set(t.columns):
        raise SchemaChangedError("ccil_tenor_yields", need, set(t.columns))
    out = pd.DataFrame({
        "date": _ccil_date(t["Date"]),
        "tenor_bucket": t["Tenor Bucket"].astype(str).str.strip(),
        "security": t["Security"].astype(str).str.strip(),
        "ytm_pct": _num(t["YTM (%)"]),
    })
    meta = pd.DataFrame([classify_security(s) for s in out["security"]], index=out.index)
    return pd.concat([out, meta], axis=1)


def parse_tenor_yields_page(data: bytes) -> pd.DataFrame:
    return normalize_tenor_yields(_table_with_header(data, TENOR_HEADERS, "ccil_tenor_yields"))


# ----------------------------------------------------------------------------- money market
def normalize_money_market(table: pd.DataFrame) -> pd.DataFrame:
    t = table.rename(columns=lambda c: _norm(str(c)))
    need = set(MONEY_MARKET_HEADERS) - {"SR NO"}
    if not need <= set(t.columns):
        raise SchemaChangedError("ccil_money_market", need, set(t.columns))
    return pd.DataFrame({
        "date": _ccil_date(t["Date"]),
        "segment": t["Type"].astype(str).str.strip(),
        "open_pct": _num(t["Open"]),
        "high_pct": _num(t["High"]),
        "low_pct": _num(t["Low"]),
        "last_pct": _num(t["Last Trade"]),
        "wavg_pct": _num(t["Wtd Avg"]),
        "volume_inr_cr": _num(t["Volume('Cr.)"]),
    })


def parse_money_market_page(data: bytes) -> pd.DataFrame:
    return normalize_money_market(
        _table_with_header(data, MONEY_MARKET_HEADERS, "ccil_money_market"))


# ----------------------------------------------------------------------------- spot USD/INR
def normalize_spot(table: pd.DataFrame) -> pd.DataFrame:
    t = table.rename(columns=lambda c: _norm(str(c)))
    if not set(SPOT_HEADERS) <= set(t.columns):
        raise SchemaChangedError("ccil_spot_usdinr", set(SPOT_HEADERS), set(t.columns))
    return pd.DataFrame({
        "date": _ccil_date(t["Date"]),
        "rate": _num(t["Rate"]),
        "high": _num(t["High"]),
        "low": _num(t["Low"]),
        "volatility": _num(t["Volatility"]),
    })


def parse_spot_page(data: bytes) -> pd.DataFrame:
    return normalize_spot(_table_with_header(data, SPOT_HEADERS, "ccil_spot_usdinr"))
