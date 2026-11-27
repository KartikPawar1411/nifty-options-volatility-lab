"""Ingestion orchestration: download → store raw → parse → validate → load.

Every step is idempotent. Dates already fetched successfully are skipped; dates the exchange
did not publish (HTTP 404) are logged as ``not_published`` and, once more than a week old,
not retried (they are holidays). Use ``force=True`` to re-attempt.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from nifty_vol_lab.calendars import IST, TradingCalendar, now_ist, now_utc, weekdays_between
from nifty_vol_lab.config import Settings
from nifty_vol_lab.data import loaders, nse, rbi
from nifty_vol_lab.data.http import FetchResult, PoliteHttp
from nifty_vol_lab.errors import (
    IntegrityError,
    MarketDataError,
    NotPublishedError,
    ParseError,
    SourceUnavailableError,
    ValidationFailedError,
)
from nifty_vol_lab.logging import get_logger
from nifty_vol_lab.storage import MarketStore, RawFileMeta, RawFileStore

log = get_logger(__name__)

NSE_DATASETS = {
    "nse_fo_bhavcopy": ("fo_bhavcopy_url", "zip", nse.fo_url, loaders.load_nse_derivatives),
    "nse_index_close": ("index_close_url", "csv", nse.index_close_url,
                        loaders.load_nse_index_close),
}
HISTORY_START = {
    "nse_fo_bhavcopy": "fo_bhavcopy_start",
    "nse_index_close": "index_close_start",
}


@dataclass
class IngestSummary:
    dataset: str
    ok: int = 0
    skipped: int = 0
    not_published: int = 0
    errors: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        return (f"{self.dataset}: ok={self.ok} skipped={self.skipped} "
                f"not_published={self.not_published} errors={len(self.errors)}")


class Ingestor:
    def __init__(self, settings: Settings, store: MarketStore | None = None,
                 raw: RawFileStore | None = None, http: PoliteHttp | None = None) -> None:
        self.settings = settings
        self.store = store or MarketStore(settings.db_path)
        self.raw = raw or RawFileStore(settings.raw_dir)
        self.http = http or PoliteHttp(settings)

    # ------------------------------------------------------------------ helpers
    def _store(self, res: FetchResult, *, source: str, dataset: str, for_date: date | None,
               name: str, kind: str) -> RawFileMeta:
        meta, created = self.raw.put(
            res.content, source=source, dataset=dataset, for_date=for_date, original_name=name,
            retrieved_at=res.retrieved_at, url=res.url, http_status=res.status,
            content_type=res.content_type, last_modified=res.last_modified,
            expected_kind=kind)
        self.store.record_raw_file(meta)
        log.info("raw_stored", dataset=dataset, for_date=for_date, created=created,
                 bytes=meta.size_bytes)
        return meta

    def _process(self, loader: Callable[..., dict[str, Any]], meta: RawFileMeta,
                 **kwargs: Any) -> dict[str, Any]:
        data = self.raw.read(meta.relative_path)
        try:
            return loader(self.store, self.settings, meta, data, **kwargs)
        except ValidationFailedError:
            raise
        except ParseError as exc:
            self.store.set_parse_status(meta.file_id, "parse_error", str(exc))
            raise

    # ------------------------------------------------------------------ NSE daily archives
    def nse_daily(self, dataset: str, start: date | None = None, end: date | None = None,
                  force: bool = False) -> IngestSummary:
        url_key, kind, url_fn, loader = NSE_DATASETS[dataset]
        template = self.settings.source("nse")[url_key]
        start = start or getattr(self.settings.history, HISTORY_START[dataset])
        today = now_ist().date()
        end = min(end or today, today)
        prior = self.store.fetch_outcomes(dataset)
        done = {}
        if not prior.empty:
            done = dict(zip(prior["for_date"].map(_as_date), prior["outcome"], strict=True))
        summary = IngestSummary(dataset)
        for d in weekdays_between(start, end):
            outcome = done.get(d)
            if not force and (outcome == "ok" or
                              (outcome == "not_published" and d < today - timedelta(days=7))):
                summary.skipped += 1
                continue
            url = url_fn(template, d)
            name = url.rsplit("/", 1)[-1]
            try:
                res = self.http.get(url, referer="https://www.nseindia.com/")
                meta = self._store(res, source="nse", dataset=dataset, for_date=d, name=name,
                                   kind=kind)
                result = self._process(loader, meta)
                self.store.record_fetch(source="nse", dataset=dataset, for_date=d, url=url,
                                        outcome="ok", http_status=res.status,
                                        file_id=meta.file_id)
                summary.ok += 1
                log.info("loaded", **{k: v for k, v in result.items() if k != "file"},
                         for_date=d)
            except NotPublishedError as exc:
                self.store.record_fetch(source="nse", dataset=dataset, for_date=d, url=url,
                                        outcome="not_published", http_status=404,
                                        message=str(exc))
                summary.not_published += 1
            except (SourceUnavailableError, IntegrityError, ParseError,
                    ValidationFailedError) as exc:
                self.store.record_fetch(source="nse", dataset=dataset, for_date=d, url=url,
                                        outcome="error", message=str(exc)[:500])
                summary.errors.append(f"{d}: {exc}")
                log.error("fetch_failed", dataset=dataset, for_date=d, error=str(exc)[:200])
        log.info("dataset_done", summary=str(summary))
        return summary

    # ------------------------------------------------------------------ snapshot pages
    def _snapshot(self, *, source: str, dataset: str, url: str, kind: str,
                  loader: Callable[..., dict[str, Any]], **kw: Any) -> IngestSummary:
        summary = IngestSummary(dataset)
        today = now_ist().date()
        try:
            res = self.http.get(url)
            name = f"{dataset}.{'html' if kind == 'html' else kind}"
            meta = self._store(res, source=source, dataset=dataset, for_date=today, name=name,
                               kind=kind)
            self._process(loader, meta, **kw)
            self.store.record_fetch(source=source, dataset=dataset, for_date=today, url=url,
                                    outcome="ok", http_status=res.status, file_id=meta.file_id)
            summary.ok += 1
        except MarketDataError as exc:
            self.store.record_fetch(source=source, dataset=dataset, for_date=today, url=url,
                                    outcome="error", message=str(exc)[:500])
            summary.errors.append(str(exc))
            log.error("snapshot_failed", dataset=dataset, error=str(exc)[:200])
        return summary

    def ccil_snapshots(self) -> list[IngestSummary]:
        cfg = self.settings.source("ccil")
        jobs = [("ccil_tenor_yields", cfg["tenor_yields_url"]), ("ccil_money_market", cfg["money_market_url"])]
        return [self._snapshot(source="ccil", dataset=ds, url=url, kind="html",
                               loader=loaders.load_ccil_page) for ds, url in jobs]

    def rbi_latest(self) -> list[IngestSummary]:
        cfg = self.settings.source("rbi")
        out = [self._snapshot(source="rbi", dataset="rbi_policy_rates",
                              url="https://www.rbi.org.in/", kind="html",
                              loader=loaders.load_rbi_policy)]
        summary = IngestSummary("rbi_mmo")
        try:
            res = self.http.get(cfg["press_release_rss"])
            meta = self._store(res, source="rbi", dataset="rbi_rss",
                               for_date=now_ist().date(), name="pressreleases_rss.xml",
                               kind="xml")
            items = rbi.mmo_items(rbi.parse_rss(self.raw.read(meta.relative_path)))
            for as_on, item in items:
                page = self.http.get(item.link)
                pm = self._store(page, source="rbi", dataset="rbi_mmo", for_date=as_on,
                                 name=f"mmo_{as_on.isoformat()}.html", kind="html")
                self._process(loaders.load_rbi_mmo, pm, published_at=item.published_at)
                self.store.record_fetch(source="rbi", dataset="rbi_mmo", for_date=as_on,
                                        url=item.link, outcome="ok", http_status=page.status,
                                        file_id=pm.file_id)
                summary.ok += 1
        except MarketDataError as exc:
            summary.errors.append(str(exc))
            log.error("rbi_failed", error=str(exc)[:200])
        out.append(summary)
        return out


    # ------------------------------------------------------------------ local import
    def import_dir(self, dataset: str, directory: Path) -> IngestSummary:
        """Load official NSE files that were downloaded earlier (e.g. by another machine).

        Files are matched by their official NSE names (dates are read from the name), stored
        byte-for-byte in this repo's raw store with ``acquisition='local_import'`` and processed
        exactly like downloads. The directory is only read; nothing is linked or referenced
        after the import.
        """
        url_key, kind, url_fn, loader = NSE_DATASETS[dataset]
        template = self.settings.source("nse")[url_key]
        pattern = (re.compile(r"ind_close_all_(\d{2})(\d{2})(\d{4})\.csv$")
                   if dataset == "nse_index_close"
                   else re.compile(r"BhavCopy_NSE_(?:FO|CD)_0_0_0_(\d{4})(\d{2})(\d{2})_F_0000"
                                   r"\.csv\.zip$"))
        summary = IngestSummary(dataset)
        for f in sorted(directory.rglob("*")):
            m = pattern.search(f.name)
            if not f.is_file() or not m:
                continue
            a, b, c = (int(x) for x in m.groups())
            d = date(c, b, a) if dataset == "nse_index_close" else date(a, b, c)
            url = url_fn(template, d)
            try:
                meta, _ = self.raw.put(f.read_bytes(), source="nse", dataset=dataset, for_date=d,
                                       original_name=url.rsplit("/", 1)[-1], url=url,
                                       retrieved_at=now_utc(), acquisition="local_import",
                                       expected_kind=kind)
                self.store.record_raw_file(meta)
                self._process(loader, meta)
                self.store.record_fetch(source="nse", dataset=dataset, for_date=d, url=url,
                                        outcome="ok", file_id=meta.file_id,
                                        message="local_import")
                summary.ok += 1
            except MarketDataError as exc:
                summary.errors.append(f"{f.name}: {exc}")
        log.info("import_done", summary=str(summary))
        return summary

    # ------------------------------------------------------------------ reprocess
    def reprocess(self, dataset: str) -> IngestSummary:
        """Re-parse every stored raw file of ``dataset`` (after a parser fix). Idempotent."""
        loader_map: dict[str, Callable[..., dict[str, Any]]] = {
            "nse_fo_bhavcopy": loaders.load_nse_derivatives,
            "nse_cd_bhavcopy": loaders.load_nse_derivatives,
            "nse_index_close": loaders.load_nse_index_close,
            "ccil_zcyc": loaders.load_ccil_page,
            "ccil_tenor_yields": loaders.load_ccil_page,
            "ccil_money_market": loaders.load_ccil_page,
            "ccil_spot_usdinr": loaders.load_ccil_page,
            "rbi_policy_rates": loaders.load_rbi_policy,
            "rbi_mmo": loaders.load_rbi_mmo,
        }
        summary = IngestSummary(dataset)
        files = self.store.raw_files(dataset)
        for row in files.itertuples(index=False):
            if row.acquisition == "manual":
                continue  # manual files are reprocessed by the manual importer
            meta = RawFileMeta(
                file_id=row.file_id, source=row.source, dataset=row.dataset,
                for_date=_as_date(row.for_date), url=row.url, original_name=row.original_name,
                relative_path=row.relative_path, size_bytes=int(row.size_bytes),
                retrieved_at=row.retrieved_at.to_pydatetime().astimezone(IST),
                http_status=None if row.http_status != row.http_status else int(row.http_status),
                content_type=row.content_type, last_modified=row.last_modified,
                acquisition=row.acquisition)
            try:
                self._process(loader_map[dataset], meta)
                summary.ok += 1
            except MarketDataError as exc:
                summary.errors.append(f"{meta.relative_path}: {exc}")
        return summary

    # ------------------------------------------------------------------ calendars
    def trading_calendar(self, dataset: str = "nse_index_close") -> TradingCalendar:
        return trading_calendar(self.store, dataset)


def _as_date(v: Any) -> date | None:
    if v is None:
        return None
    if isinstance(v, date):
        return v if not hasattr(v, "date") or type(v) is date else v.date()
    try:
        import pandas as pd

        ts = pd.Timestamp(v)
        return None if pd.isna(ts) else ts.date()
    except (ValueError, TypeError):
        return None


def trading_calendar(store: MarketStore, dataset: str = "nse_index_close") -> TradingCalendar:
    """Evidence-based calendar: dates with a successfully published NSE file."""
    out = store.fetch_outcomes(dataset)
    if out.empty:
        return TradingCalendar.from_dates(dataset, [])
    ok = [_as_date(d) for d in out.loc[out["outcome"] == "ok", "for_date"]]
    nonp = [_as_date(d) for d in out.loc[out["outcome"] == "not_published", "for_date"]]
    return TradingCalendar.from_dates(dataset, [d for d in ok if d],
                                      [d for d in nonp if d])
