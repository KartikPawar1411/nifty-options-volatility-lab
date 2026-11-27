# CLAUDE.md — nifty-options-volatility-lab

Permanent rules for anyone (human or agent) changing this repository.

## What this is
Implied-volatility surfaces for NIFTY and BANKNIFTY from NSE end-of-day data, priced with a C++17 Black-76 core exposed through pybind11. Single Python package `src/nifty_vol_lab`; dashboard `app.py`; CLI in `scripts/`.
This repository is self-contained: it must never import from, or read files in, any other
repository. The only cross-project link is the optional risk-free-curve *data file* configured in `[rates] external_curve_path`.

## Data integrity — mandatory
1. Never fabricate financial observations. If a number is not in a source file it does not exist here.
2. Never fill gaps silently; missing stays missing and is reported by validation.
3. Synthetic data lives only in `tests/fixtures/`, is generated in memory, carries
   `source="SYNTHETIC_TEST_FIXTURE"` end to end and is loaded only into `tmp_path` stores.
   Dashboards refuse any store containing synthetic rows.
4. Raw files are immutable and content-addressed; ingestion is idempotent; changed values
   become new vintages (`status="revised"`).
5. Every observation carries provenance: date, source, source_file (SHA-256), published_at,
   retrieved_at, status, unit, currency, methodology_version.
6. Timestamps are timezone-aware (`Asia/Kolkata` for market times). The trading calendar is the
   set of dates the exchange actually published.
7. No look-ahead: rolling statistics are trailing; anything forward-looking is labelled ex-post.
8. Automated fetching only from public pages/files without login, captcha or client-side
   decryption (FBIL is manual-import only). Respect the 1 request/second throttle.

## Conventions
Rates in percent, spreads/changes in bp, units on every displayed number. Analytics are pure
functions in `nifty_vol_lab.analytics`; Streamlit only lays out results. Errors subclass
`MarketDataError`. Logging via `nifty_vol_lab.logging.get_logger`. Configuration via
`config/settings.toml` + `NIFTYVOL_*` environment variables. No secrets in the repository.

## Commands
```bash
uv sync
uv run python scripts/ingest.py --all
uv run python scripts/build_reports.py
uv run streamlit run app.py
uv run pytest ; uv run ruff check . ; uv run ruff format --check . ; uv run mypy src
```
C++: `cmake -S . -B build/cpp-tests -DNVLCORE_BUILD_TESTS=ON && cmake --build build/cpp-tests && ctest --test-dir build/cpp-tests`

## Commits
Commit as the repository owner only; no co-author or tool-attribution trailers.
