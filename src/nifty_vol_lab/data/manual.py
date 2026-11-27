"""Manual import of official files the user downloaded themselves.

Used where automated download is not permitted or not possible (FBIL history behind
registration + reCAPTCHA; CCIL date-range exports; NSDL archive pages; RBI releases older than
the RSS window).

Convention: drop files into ``data/raw/<source>/manual/inbox/`` named
``<dataset>__<anything>.<ext>``, e.g. ``ccil_zcyc__2026H1.xlsx`` or
``fbil_tbill__oct2026.csv``. The importer copies the bytes into the immutable raw store
(``acquisition='manual'``), parses and loads them. The inbox file is left untouched;
re-running is a no-op because files are content-addressed.

Supported datasets
------------------
``ccil_zcyc | ccil_tenor_yields | ccil_money_market | ccil_spot_usdinr``
    CCIL "Excel" export (or saved page) of the same table shown on the website.
``nsdl_fpi_daily``    saved NSDL daily-trends / archive page (HTML).
``rbi_mmo``           saved RBI "Money Market Operations" press-release page (HTML).
``fbil_<product>``    FBIL historical export (CSV/XLSX) with Date / Tenor / Rate columns.
``generic``           CSV with the canonical observation columns (series_id, observation_date,
                      value, unit, currency, status) — for any other official table the user
                      has transcribed *verbatim*. ``source`` must be given in the file.

The FBIL parser maps column-name aliases taken from the field names FBIL's own website uses
(``processRunDate``, ``tenorName``, ``rate``, ``subProdName`` and their display labels). It has
not been validated against a real FBIL export file yet — see BUILD_STATUS.md.
"""

from __future__ import annotations

import io
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from nifty_vol_lab.calendars import now_utc
from nifty_vol_lab.config import Settings
from nifty_vol_lab.data import loaders
from nifty_vol_lab.errors import ParseError, SchemaChangedError
from nifty_vol_lab.logging import get_logger
from nifty_vol_lab.storage import (
    MarketStore,
    RawFileMeta,
    RawFileStore,
    SeriesDef,
    Unit,
)
from nifty_vol_lab.validation import ValidationReport, check_range

log = get_logger(__name__)

FBIL_UNITS = {
    "fbil_tbill": (Unit.PCT, "T-Bill benchmark rate"),
    "fbil_cd": (Unit.PCT, "Certificate of Deposit benchmark rate"),
    "fbil_ovn_mibor": (Unit.PCT, "Overnight MIBOR"),
    "fbil_term_mibor": (Unit.PCT, "Term MIBOR"),
    "fbil_mibor_ois": (Unit.PCT, "MIBOR-OIS benchmark"),
    "fbil_fwd_premia": (Unit.PCT, "USD/INR forward premia (annualised %)"),
    "fbil_mifor": (Unit.PCT, "MIFOR"),
    "fbil_refrate": (Unit.INR_PER_USD, "FBIL reference rate"),
}
_DATE_ALIASES = ["Date", "DATE", "processRunDate", "Process Run Date", "Rate Date"]
_TENOR_ALIASES = ["Tenor", "TENOR", "tenorName", "Tenor Name", "Period", "tenor"]
_RATE_ALIASES = ["Rate", "Rate(%)", "RATE", "rate", "Rates", "FBIL MIFOR(%)",
                 "USD/INR Premia(%)", "Overnight MIBOR(%)", "Term MIBOR", "Rate (%)"]
_PAIR_ALIASES = ["Currency Pairs", "subProdName", "Products", "Currency Pair"]


def _pick(cols: list[str], aliases: list[str]) -> str | None:
    norm = {c.strip(): c for c in cols}
    for a in aliases:
        if a in norm:
            return norm[a]
    return None


def _read_table(data: bytes, name: str) -> pd.DataFrame:
    lower = name.lower()
    if lower.endswith((".xlsx", ".xlsm")):
        return pd.read_excel(io.BytesIO(data), dtype=str, engine="openpyxl")
    if lower.endswith(".csv"):
        return pd.read_csv(io.BytesIO(data), dtype=str, keep_default_na=False)
    raise ParseError(f"unsupported manual file type: {name}")


def parse_fbil_export(df: pd.DataFrame, dataset: str) -> pd.DataFrame:
    """FBIL export → columns date, key (tenor or currency pair), rate."""
    cols = [str(c) for c in df.columns]
    dcol = _pick(cols, _DATE_ALIASES)
    rcol = _pick(cols, _RATE_ALIASES)
    kcol = _pick(cols, _PAIR_ALIASES if dataset == "fbil_refrate" else _TENOR_ALIASES)
    if dcol is None or rcol is None or kcol is None:
        raise SchemaChangedError(dataset, {"Date", "Tenor/Currency Pair", "Rate"}, set(cols))
    out = pd.DataFrame({
        "date": pd.to_datetime(df[dcol].astype(str).str.slice(0, 10), dayfirst=False,
                               errors="coerce").dt.date,
        "key": df[kcol].astype(str).str.strip(),
        "rate": pd.to_numeric(df[rcol].astype(str).str.replace(",", "").str.strip(),
                              errors="coerce"),
    })
    if out["date"].isna().any():
        raise ParseError(f"{dataset}: {int(out['date'].isna().sum())} unparseable dates")
    return out


def load_fbil(store: MarketStore, settings: Settings, meta: RawFileMeta,
              table: pd.DataFrame) -> dict[str, Any]:
    unit, label = FBIL_UNITS[meta.dataset]
    df = parse_fbil_export(table, meta.dataset)
    report = ValidationReport(meta.dataset)
    if unit == Unit.PCT:
        report.extend(check_range(df, "rate", settings.validation.yield_min_pct,
                                  settings.validation.yield_max_pct))
    recs, series = [], {}
    product = meta.dataset.removeprefix("fbil_").upper()
    for r in df.itertuples(index=False):
        sid = f"FBIL.{product}.{loaders._slug(r.key)}"
        recs.append({"series_id": sid, "observation_date": r.date, "value": r.rate,
                     "unit": unit.value, "currency": "INR", "attributes": {"key": r.key}})
        series.setdefault(sid, SeriesDef(series_id=sid, description=f"FBIL {label} — {r.key}",
                                         unit=unit, currency="INR", source="FBIL",
                                         dataset=meta.dataset, category="fbil_benchmark"))
    frame = loaders._obs_frame(recs, meta, loaders.source_label(meta, "FBIL"), None)
    return loaders._finish(store, meta.dataset, meta, report, frame, list(series.values()))


def load_generic(store: MarketStore, settings: Settings, meta: RawFileMeta,
                 table: pd.DataFrame) -> dict[str, Any]:
    need = {"series_id", "observation_date", "value", "unit", "source"}
    if not need <= set(table.columns):
        raise SchemaChangedError("generic", need, set(table.columns))
    df = table.copy()
    if (df["source"].str.upper() == "SYNTHETIC_TEST_FIXTURE").any():
        raise ParseError("synthetic rows cannot be imported into the market store")
    df["observation_date"] = pd.to_datetime(df["observation_date"]).dt.date
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df["currency"] = df.get("currency")
    df["status"] = df.get("status", "confirmed")
    df["attributes"] = [{"manual_file": meta.original_name} for _ in range(len(df))]
    df["source_file"] = meta.file_id
    df["published_at"] = None
    df["retrieved_at"] = meta.retrieved_at
    df["methodology_version"] = loaders.METHODOLOGY_VERSION
    report = ValidationReport(meta.dataset)
    return loaders._finish(store, meta.dataset, meta, report,
                           df[list(loaders.OBSERVATION_COLUMNS)], [])


def import_file(path: Path, settings: Settings, store: MarketStore, raw: RawFileStore,
                source: str, dataset: str, for_date: date | None = None) -> dict[str, Any]:
    data = path.read_bytes()
    kind = "xlsx" if path.suffix.lower() in {".xlsx", ".xlsm"} else (
        "html" if path.suffix.lower() in {".html", ".htm"} else "any")
    meta, created = raw.put(data, source=source, dataset=dataset, for_date=for_date,
                            original_name=path.name, retrieved_at=now_utc(),
                            acquisition="manual", expected_kind=kind)
    store.record_raw_file(meta)
    if dataset.startswith("ccil_"):
        if kind == "html":
            result = loaders.load_ccil_page(store, settings, meta, data)
        else:
            table = loaders.CCIL_TABLE_NORMALIZERS[dataset](_read_table(data, path.name))
            result = loaders.load_ccil_table(store, settings, meta, table)
    elif dataset == "rbi_mmo":
        result = loaders.load_rbi_mmo(store, settings, meta, data)
    elif dataset in FBIL_UNITS:
        result = load_fbil(store, settings, meta, _read_table(data, path.name))
    elif dataset == "generic":
        result = load_generic(store, settings, meta, _read_table(data, path.name))
    else:
        raise ParseError(f"no manual importer for dataset '{dataset}'")
    result["new_raw_file"] = created
    log.info("manual_import", file=path.name, dataset=dataset, created=created)
    return result


def import_inbox(settings: Settings, store: MarketStore, raw: RawFileStore
                 ) -> list[dict[str, Any]]:
    """Import every ``<dataset>__*.ext`` file under ``data/raw/*/manual/inbox``."""
    results = []
    for inbox in sorted(settings.raw_dir.glob("*/manual/inbox")):
        source = inbox.parent.parent.name
        for f in sorted(p for p in inbox.iterdir() if p.is_file() and "__" in p.name):
            dataset = f.name.split("__", 1)[0]
            try:
                results.append(import_file(f, settings, store, raw, source, dataset))
            except (ParseError, SchemaChangedError) as exc:
                log.error("manual_import_failed", file=f.name, error=str(exc))
                results.append({"file": f.name, "error": str(exc)})
    return results
