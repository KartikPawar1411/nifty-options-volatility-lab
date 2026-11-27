# Architecture — nifty-options-volatility-lab

```
official sources ──► ingestion ──► data/raw/<source>/<dataset>/<year>/<date>__<sha12>__<name>   (immutable)
 (NSE F&O bhavcopy (index options/futures), NSE index closes (Nifty, India VIX), CCIL/RBI INR rates)        + raw_files manifest, fetch_log (ok / not_published / error)
                 ──► validation ──► validation_log (error blocks the load; warning/info surfaced)
                 ──► normalisation ──► observations (DuckDB, provenance + vintages) and Parquet panels
                 ──► analytics (pure functions) ──► pipeline ──► data/processed/derived/*.parquet
                 ──► app.py (Streamlit, layout only) and scripts/report_outputs.py (reports/)
```

| Module | Responsibility |
|---|---|
| `nifty_vol_lab.data` | polite HTTP client, source parsers (pure bytes → DataFrame), loaders, ingestion, manual and local-folder import |
| `nifty_vol_lab.validation` | checks returning `Issue`s; never mutate data |
| `nifty_vol_lab.calendars` | IST timestamps, evidence-based trading calendar, ACT/365 |
| `nifty_vol_lab.storage` | immutable raw store, DuckDB observation store (idempotent upserts, vintages, as-of queries), Parquet panels, derived datasets, synthetic-data guard |
| `nifty_vol_lab.analytics` | options (parity forwards, IV, SVI, RR/BF, model-free variance, diagnostics), timeseries; pricing = C++ nvlcore via pybind11 + NumPy reference |
| `nifty_vol_lab.visualization` | Plotly house style, unit-explicit formatting, shared Streamlit components |
| `nifty_vol_lab.pipeline` | store → derived datasets: daily, expiry, points, realised |
| `cpp/` + `CMakeLists.txt` | C++17 `nvlcore` library, pybind11 bindings (`nifty_vol_lab.pricing._core`), CTest unit tests |

## Design decisions

1. Raw files are content-addressed and immutable; identical bytes → identical path (idempotent).
2. Observations are append-only with vintages; `observations(as_of=…)` gives point-in-time views.
3. Instrument-level data lives in per-trade-date Parquet partitions indexed in DuckDB.
4. The trading calendar is observed: weekdays where NSE returned 404 are `not_published`.
5. Parsers are pure, so download, manual import, `--import-dir` and `--reprocess` produce
   identical rows from identical bytes.
6. Schema drift fails loudly (`SchemaChangedError`, `ParseError`); other dates continue.
7. Synthetic fixtures are generated in memory, tagged `SYNTHETIC_TEST_FIXTURE` end to end and
   refused by the dashboard guard.
8. DuckDB allows one writer: ingestion/build hold the write connection, the dashboard reads.

## Storage schema (DuckDB `data/processed/market.duckdb`)

`raw_files`, `fetch_log`, `series`, `observations` (PK series_id, observation_date, source,
vintage), `panel_partitions`, `validation_log` — columns documented in docs/DATA_DICTIONARY.md.
