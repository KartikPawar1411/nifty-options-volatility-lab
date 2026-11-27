"""DuckDB-backed analytical store.

Tables
------
``raw_files``        manifest of every stored source file (one row per content hash)
``fetch_log``        every fetch attempt and its outcome (ok / not_published / error)
``series``           series catalogue (description, unit, currency, category)
``observations``     long-format scalar time series with full provenance and vintages
``panel_partitions`` index of instrument-level Parquet partitions (option chains, futures)
``validation_log``   persisted validation issues

Vintages and idempotency
------------------------
The logical key of an observation is ``(series_id, observation_date, source)``. Loading a value
identical to the latest vintage is a no-op. Loading a *different* value creates vintage n+1 with
``status='revised'`` and flips ``is_latest`` on the old row — nothing is overwritten, so any
historical state can be reconstructed with :meth:`MarketStore.observations` ``as_of=...``.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from nifty_vol_lab.calendars import UTC, now_utc
from nifty_vol_lab.errors import MarketDataError
from nifty_vol_lab.storage.raw_store import RawFileMeta
from nifty_vol_lab.storage.schema import OBSERVATION_COLUMNS, SYNTHETIC_SOURCE, SeriesDef

_DDL = """
CREATE TABLE IF NOT EXISTS raw_files (
    file_id        VARCHAR PRIMARY KEY,
    source         VARCHAR NOT NULL,
    dataset        VARCHAR NOT NULL,
    for_date       DATE,
    url            VARCHAR,
    original_name  VARCHAR,
    relative_path  VARCHAR NOT NULL,
    size_bytes     BIGINT,
    retrieved_at   TIMESTAMPTZ NOT NULL,
    http_status    INTEGER,
    content_type   VARCHAR,
    last_modified  VARCHAR,
    acquisition    VARCHAR,
    parse_status   VARCHAR DEFAULT 'stored',
    parse_message  VARCHAR
);
CREATE TABLE IF NOT EXISTS fetch_log (
    source        VARCHAR NOT NULL,
    dataset       VARCHAR NOT NULL,
    for_date      DATE,
    url           VARCHAR,
    attempted_at  TIMESTAMPTZ NOT NULL,
    outcome       VARCHAR NOT NULL,
    http_status   INTEGER,
    file_id       VARCHAR,
    message       VARCHAR
);
CREATE TABLE IF NOT EXISTS series (
    series_id            VARCHAR PRIMARY KEY,
    description          VARCHAR,
    unit                 VARCHAR,
    currency             VARCHAR,
    frequency            VARCHAR,
    source               VARCHAR,
    dataset              VARCHAR,
    category             VARCHAR,
    tenor_years          DOUBLE,
    methodology_version  VARCHAR
);
CREATE TABLE IF NOT EXISTS observations (
    series_id            VARCHAR NOT NULL,
    observation_date     DATE NOT NULL,
    value                DOUBLE,
    unit                 VARCHAR NOT NULL,
    currency             VARCHAR,
    source               VARCHAR NOT NULL,
    source_file          VARCHAR NOT NULL,
    published_at         TIMESTAMPTZ,
    retrieved_at         TIMESTAMPTZ NOT NULL,
    status               VARCHAR NOT NULL,
    methodology_version  VARCHAR NOT NULL,
    attributes           VARCHAR,
    vintage              INTEGER NOT NULL,
    is_latest            BOOLEAN NOT NULL,
    loaded_at            TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (series_id, observation_date, source, vintage)
);
CREATE TABLE IF NOT EXISTS panel_partitions (
    dataset      VARCHAR NOT NULL,
    trade_date   DATE NOT NULL,
    file_id      VARCHAR NOT NULL,
    n_rows       BIGINT NOT NULL,
    path         VARCHAR NOT NULL,
    written_at   TIMESTAMPTZ NOT NULL,
    is_latest    BOOLEAN NOT NULL,
    PRIMARY KEY (dataset, trade_date, file_id)
);
CREATE TABLE IF NOT EXISTS validation_log (
    run_at       TIMESTAMPTZ NOT NULL,
    dataset      VARCHAR NOT NULL,
    check_name   VARCHAR NOT NULL,
    severity     VARCHAR NOT NULL,
    n_affected   BIGINT,
    detail       VARCHAR,
    file_id      VARCHAR
);
"""


@dataclass(frozen=True)
class UpsertResult:
    inserted: int
    revised: int
    unchanged: int

    def __str__(self) -> str:
        return f"inserted={self.inserted} revised={self.revised} unchanged={self.unchanged}"


class MarketStore:
    """Facade over the DuckDB file and the Parquet panel directory."""

    def __init__(
        self, db_path: Path, panels_dir: Path | None = None, read_only: bool = False
    ) -> None:
        self.db_path = db_path
        self.panels_dir = panels_dir or db_path.parent / "panels"
        self.read_only = read_only
        self._writer: duckdb.DuckDBPyConnection | None = None
        if not read_only:
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self.panels_dir.mkdir(parents=True, exist_ok=True)
            # One persistent connection for writers (ingestion is single-process).
            self._writer = duckdb.connect(str(self.db_path))
            self._writer.execute("SET TimeZone='UTC'")
            self._writer.execute(_DDL)

    def close(self) -> None:
        if self._writer is not None:
            self._writer.close()
            self._writer = None

    def __enter__(self) -> MarketStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @contextmanager
    def connect(self) -> Iterator[duckdb.DuckDBPyConnection]:
        if self._writer is not None:
            # A fresh cursor per operation: an unconsumed result (e.g. after fetchone()) can
            # never leak into the next statement on the shared writer connection.
            cur = self._writer.cursor()
            cur.execute("SET TimeZone='UTC'")
            try:
                yield cur
            finally:
                cur.close()
            return
        if not self.db_path.exists():
            raise MarketDataError(
                f"No market store at {self.db_path}. Run `uv run python scripts/ingest.py --all`."
            )
        con = duckdb.connect(str(self.db_path), read_only=True)
        try:
            con.execute("SET TimeZone='UTC'")
            yield con
        finally:
            con.close()

    # ------------------------------------------------------------------ manifest
    def record_raw_file(self, meta: RawFileMeta) -> None:
        with self.connect() as con:
            con.execute(
                """INSERT INTO raw_files (file_id, source, dataset, for_date, url, original_name,
                       relative_path, size_bytes, retrieved_at, http_status, content_type,
                       last_modified, acquisition)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT (file_id) DO NOTHING""",
                [
                    meta.file_id,
                    meta.source,
                    meta.dataset,
                    meta.for_date,
                    meta.url,
                    meta.original_name,
                    meta.relative_path,
                    meta.size_bytes,
                    meta.retrieved_at,
                    meta.http_status,
                    meta.content_type,
                    meta.last_modified,
                    meta.acquisition,
                ],
            )

    def set_parse_status(self, file_id: str, status: str, message: str | None = None) -> None:
        with self.connect() as con:
            con.execute(
                "UPDATE raw_files SET parse_status=?, parse_message=? WHERE file_id=?",
                [status, message, file_id],
            )

    def record_fetch(
        self,
        *,
        source: str,
        dataset: str,
        for_date: date | None,
        url: str | None,
        outcome: str,
        http_status: int | None = None,
        file_id: str | None = None,
        message: str | None = None,
    ) -> None:
        with self.connect() as con:
            con.execute(
                "INSERT INTO fetch_log VALUES (?,?,?,?,?,?,?,?,?)",
                [source, dataset, for_date, url, now_utc(), outcome, http_status, file_id, message],
            )

    def fetch_outcomes(self, dataset: str) -> pd.DataFrame:
        """Latest fetch outcome per date for a dataset."""
        with self.connect() as con:
            return con.execute(
                """SELECT for_date, outcome, http_status, file_id, message, attempted_at
                   FROM fetch_log WHERE dataset=? AND for_date IS NOT NULL
                   QUALIFY row_number() OVER (PARTITION BY for_date ORDER BY attempted_at DESC)=1
                   ORDER BY for_date""",
                [dataset],
            ).df()

    def raw_files(self, dataset: str | None = None) -> pd.DataFrame:
        with self.connect() as con:
            if dataset:
                return con.execute(
                    "SELECT * FROM raw_files WHERE dataset=? ORDER BY for_date", [dataset]
                ).df()
            return con.execute("SELECT * FROM raw_files ORDER BY source, dataset, for_date").df()

    def file_ids_parsed(self, dataset: str) -> set[str]:
        with self.connect() as con:
            rows = con.execute(
                "SELECT file_id FROM raw_files WHERE dataset=? AND parse_status='parsed'",
                [dataset],
            ).fetchall()
        return {r[0] for r in rows}

    # ------------------------------------------------------------------ series catalogue
    def register_series(self, defs: Iterable[SeriesDef]) -> None:
        by_id = {d.series_id: d for d in defs}  # last definition wins
        if not by_id:
            return
        frame = pd.DataFrame(
            [
                {
                    "series_id": d.series_id,
                    "description": d.description,
                    "unit": str(d.unit),
                    "currency": d.currency,
                    "frequency": d.frequency,
                    "source": d.source,
                    "dataset": d.dataset,
                    "category": d.category,
                    "tenor_years": d.tenor_years,
                    "methodology_version": d.methodology_version,
                }
                for d in by_id.values()
            ]
        )
        frame["tenor_years"] = frame["tenor_years"].astype("float64")
        with self.connect() as con:
            con.register("incoming_series", frame)
            con.execute(
                """INSERT INTO series SELECT * FROM incoming_series
                   ON CONFLICT (series_id) DO UPDATE SET description=excluded.description,
                     unit=excluded.unit, currency=excluded.currency, category=excluded.category,
                     tenor_years=excluded.tenor_years"""
            )
            con.unregister("incoming_series")

    def series_catalog(self) -> pd.DataFrame:
        with self.connect() as con:
            return con.execute("SELECT * FROM series ORDER BY series_id").df()

    # ------------------------------------------------------------------ observations
    def upsert_observations(self, frame: pd.DataFrame) -> UpsertResult:
        """Idempotent, revision-aware load of a canonical observation frame."""
        missing = set(OBSERVATION_COLUMNS) - set(frame.columns)
        if missing:
            raise MarketDataError(f"observation frame missing columns: {sorted(missing)}")
        if frame.empty:
            return UpsertResult(0, 0, 0)
        df = frame[list(OBSERVATION_COLUMNS)].copy()
        df["attributes"] = df["attributes"].map(
            lambda a: json.dumps(a, sort_keys=True, default=str) if isinstance(a, dict) else a
        )
        df["observation_date"] = pd.to_datetime(df["observation_date"]).dt.date
        for col in ("published_at", "retrieved_at"):
            df[col] = pd.to_datetime(df[col], utc=True)
        key = ["series_id", "observation_date", "source"]
        dup = df.duplicated(key, keep=False)
        if dup.any():
            conflicting = df[dup].groupby(key)["value"].nunique(dropna=False)
            if (conflicting > 1).any():
                bad = conflicting[conflicting > 1].index[:5].tolist()
                raise MarketDataError(f"conflicting values for the same key in one batch: {bad}")
            df = df.drop_duplicates(key, keep="last")
        loaded_at = now_utc()
        with self.connect() as con:
            con.register("incoming", df)
            con.execute("""
                CREATE OR REPLACE TEMP TABLE cmp AS
                SELECT i.*, o.value AS old_value, o.vintage AS old_vintage,
                       (o.series_id IS NULL) AS is_new,
                       (o.series_id IS NOT NULL AND NOT (
                           (i.value IS NULL AND o.value IS NULL) OR
                           (abs(i.value - o.value) <= 1e-12 * greatest(1.0, abs(o.value)))
                       )) AS is_changed
                FROM incoming i
                LEFT JOIN observations o
                  ON o.series_id = i.series_id AND o.observation_date = i.observation_date
                 AND o.source = i.source AND o.is_latest
            """)
            n_new, n_changed, n_same = con.execute(
                """SELECT count(*) FILTER (WHERE is_new), count(*) FILTER (WHERE is_changed),
                          count(*) FILTER (WHERE NOT is_new AND NOT is_changed) FROM cmp"""
            ).fetchone() or (0, 0, 0)
            con.execute("""
                UPDATE observations SET is_latest = FALSE
                FROM cmp
                WHERE cmp.is_changed AND observations.series_id = cmp.series_id
                  AND observations.observation_date = cmp.observation_date
                  AND observations.source = cmp.source AND observations.is_latest
            """)
            con.execute(
                """INSERT INTO observations
                   SELECT series_id, observation_date, value, unit, currency, source, source_file,
                          published_at, retrieved_at,
                          CASE WHEN is_changed THEN 'revised' ELSE status END,
                          methodology_version, attributes,
                          CASE WHEN is_new THEN 1 ELSE old_vintage + 1 END, TRUE, ?
                   FROM cmp WHERE is_new OR is_changed""",
                [loaded_at],
            )
            con.unregister("incoming")
        return UpsertResult(int(n_new), int(n_changed), int(n_same))

    def observations(
        self,
        series_ids: Sequence[str] | None = None,
        start: date | None = None,
        end: date | None = None,
        as_of: datetime | None = None,
        like: str | None = None,
    ) -> pd.DataFrame:
        """Long-format observations.

        ``as_of`` (aware datetime) returns the point-in-time view: for each key, the latest
        vintage retrieved on/before ``as_of`` whose ``published_at`` (when known) is also on/before
        ``as_of``. Without ``as_of`` the latest vintage is returned.
        """
        clauses: list[str] = []
        params: list[Any] = []
        if series_ids:
            clauses.append(f"series_id IN ({','.join('?' * len(series_ids))})")
            params.extend(series_ids)
        if like:
            clauses.append("series_id LIKE ?")
            params.append(like)
        if start:
            clauses.append("observation_date >= ?")
            params.append(start)
        if end:
            clauses.append("observation_date <= ?")
            params.append(end)
        if as_of is not None:
            if as_of.tzinfo is None:
                raise ValueError("as_of must be timezone-aware")
            clauses.append("retrieved_at <= ? AND (published_at IS NULL OR published_at <= ?)")
            params.extend([as_of, as_of])
            where = " AND ".join(clauses) or "TRUE"
            sql = f"""SELECT * EXCLUDE (rn) FROM (
                        SELECT *, row_number() OVER (
                                   PARTITION BY series_id, observation_date, source
                                                     ORDER BY vintage DESC) rn
                        FROM observations WHERE {where}) WHERE rn = 1"""
        else:
            clauses.append("is_latest")
            sql = f"SELECT * FROM observations WHERE {' AND '.join(clauses)}"
        sql += " ORDER BY series_id, observation_date"
        with self.connect() as con:
            return con.execute(sql, params).df()

    def wide(
        self, series_ids: Sequence[str], start: date | None = None, end: date | None = None
    ) -> pd.DataFrame:
        """Date-indexed frame, one column per series (latest vintages). Gaps stay NaN."""
        long = self.observations(series_ids, start, end)
        if long.empty:
            return pd.DataFrame(columns=list(series_ids))
        out = long.pivot_table(
            index="observation_date", columns="series_id", values="value", aggfunc="last"
        )
        out.index = pd.to_datetime(out.index)
        return out.reindex(columns=[s for s in series_ids if s in out.columns]).sort_index()

    def latest_dates(self) -> pd.DataFrame:
        """Last observation date and last retrieval per series — drives freshness displays."""
        with self.connect() as con:
            return con.execute(
                """SELECT series_id, source, max(observation_date) AS last_date,
                          max(retrieved_at) AS last_retrieved, count(*) AS n_obs
                   FROM observations WHERE is_latest GROUP BY series_id, source
                   ORDER BY series_id"""
            ).df()

    def sources_present(self) -> set[str]:
        with self.connect() as con:
            return {
                r[0] for r in con.execute("SELECT DISTINCT source FROM observations").fetchall()
            }

    # ------------------------------------------------------------------ panels
    def write_panel(self, dataset: str, trade_date: date, df: pd.DataFrame, file_id: str) -> bool:
        """Write one trade date of an instrument-level dataset. Returns False if unchanged."""
        with self.connect() as con:
            existing = con.execute(
                "SELECT file_id FROM panel_partitions "
                "WHERE dataset=? AND trade_date=? AND is_latest",
                [dataset, trade_date],
            ).fetchone()
        if existing and existing[0] == file_id:
            return False
        out_dir = self.panels_dir / dataset
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{trade_date.isoformat()}__{file_id[:12]}.parquet"
        df.to_parquet(path, index=False)
        rel = path.relative_to(self.panels_dir).as_posix()
        with self.connect() as con:
            con.execute(
                "UPDATE panel_partitions SET is_latest=FALSE WHERE dataset=? AND trade_date=?",
                [dataset, trade_date],
            )
            con.execute(
                """INSERT INTO panel_partitions VALUES (?,?,?,?,?,?,TRUE)
                   ON CONFLICT (dataset, trade_date, file_id) DO UPDATE SET is_latest=TRUE""",
                [dataset, trade_date, file_id, len(df), rel, now_utc()],
            )
        return True

    def panel_dates(self, dataset: str) -> list[date]:
        with self.connect() as con:
            rows = con.execute(
                "SELECT trade_date FROM panel_partitions WHERE dataset=? AND is_latest "
                "ORDER BY trade_date",
                [dataset],
            ).fetchall()
        return [r[0] for r in rows]

    def read_panel(
        self,
        dataset: str,
        start: date | None = None,
        end: date | None = None,
        where: str | None = None,
        params: Sequence[Any] = (),
    ) -> pd.DataFrame:
        """Read latest partitions of a panel dataset, optionally filtered with SQL ``where``."""
        with self.connect() as con:
            q = "SELECT path FROM panel_partitions WHERE dataset=? AND is_latest"
            args: list[Any] = [dataset]
            if start:
                q += " AND trade_date >= ?"
                args.append(start)
            if end:
                q += " AND trade_date <= ?"
                args.append(end)
            paths = [str(self.panels_dir / r[0]) for r in con.execute(q, args).fetchall()]
            if not paths:
                return pd.DataFrame()
            sql = "SELECT * FROM read_parquet(?, union_by_name=true)"
            if where:
                sql += f" WHERE {where}"
            return con.execute(sql, [paths, *params]).df()

    # ------------------------------------------------------------------ validation log
    def record_validation(
        self, dataset: str, issues: Iterable[dict[str, Any]], file_id: str | None = None
    ) -> None:
        rows = [
            [
                now_utc(),
                dataset,
                i["check"],
                i["severity"],
                i.get("n_affected"),
                i.get("detail"),
                file_id,
            ]
            for i in issues
        ]
        if rows:
            with self.connect() as con:
                con.executemany("INSERT INTO validation_log VALUES (?,?,?,?,?,?,?)", rows)

    def validation_log(self, limit: int = 500) -> pd.DataFrame:
        with self.connect() as con:
            return con.execute(
                "SELECT * FROM validation_log ORDER BY run_at DESC LIMIT ?", [limit]
            ).df()

    def fetch_summary(self, datasets: Sequence[str] | None = None) -> pd.DataFrame:
        """Per dataset: dates attempted by latest outcome, first/last successful date."""
        flt = ""
        params: list[Any] = []
        if datasets:
            flt = f"WHERE dataset IN ({','.join('?' * len(datasets))})"
            params = list(datasets)
        with self.connect() as con:
            return con.execute(
                f"""WITH latest AS (
                        SELECT * FROM fetch_log {flt}
                        QUALIFY row_number() OVER (PARTITION BY dataset, for_date, url
                                                   ORDER BY attempted_at DESC) = 1)
                    SELECT dataset,
                           count(*) FILTER (WHERE outcome='ok') AS ok,
                           count(*) FILTER (WHERE outcome='not_published') AS not_published,
                           count(*) FILTER (WHERE outcome='error') AS errors,
                           min(for_date) FILTER (WHERE outcome='ok') AS first_ok,
                           max(for_date) FILTER (WHERE outcome='ok') AS last_ok,
                           max(attempted_at) AS last_attempt
                    FROM latest GROUP BY dataset ORDER BY dataset""",
                params,
            ).df()

    def validation_summary(self, datasets: Sequence[str] | None = None) -> pd.DataFrame:
        """Most recent occurrence of each (dataset, check, severity) with counts."""
        flt = ""
        params: list[Any] = []
        if datasets:
            flt = f"WHERE dataset IN ({','.join('?' * len(datasets))})"
            params = list(datasets)
        with self.connect() as con:
            return con.execute(
                f"""SELECT dataset, check_name, severity, count(*) AS loads_flagged,
                           max(run_at) AS last_seen, arg_max(detail, run_at) AS latest_detail
                    FROM validation_log {flt}
                    GROUP BY dataset, check_name, severity
                    ORDER BY CASE severity WHEN 'error' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END,
                             dataset, check_name""",
                params,
            ).df()

    def contains_synthetic(self) -> bool:
        with self.connect() as con:
            n = con.execute(
                "SELECT count(*) FROM observations WHERE source=?", [SYNTHETIC_SOURCE]
            ).fetchone()
            m = con.execute(
                "SELECT count(*) FROM raw_files WHERE source=?", [SYNTHETIC_SOURCE]
            ).fetchone()
        return bool((n and n[0]) or (m and m[0]))


def utc_from_any(ts: Any) -> datetime | None:
    """Coerce pandas/py timestamps to aware UTC datetimes (None for missing)."""
    if ts is None or (isinstance(ts, float) and pd.isna(ts)) or ts is pd.NaT:
        return None
    t = pd.Timestamp(ts)
    if pd.isna(t):
        return None
    if t.tzinfo is None:
        raise ValueError("naive timestamp")
    return t.tz_convert(UTC).to_pydatetime()
