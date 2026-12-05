# NIFTY Options Volatility Lab

Implied-volatility surfaces for NIFTY and BANKNIFTY from NSE end-of-day data, priced with a C++17 Black-76 core exposed through pybind11.

![preview](reports/charts/nifty_smile.png)

## Features
* C++17 pricing core `nvlcore` (Black-76 / Black-Scholes price, delta, gamma, vega, theta, vanna, volga, safeguarded-Newton implied vol) — CMake, pybind11, scikit-build-core, CTest
* Put-call-parity forwards per expiry (no dividend assumption)
* Discount rate: optional external risk-free curve → own CCIL/RBI rates → documented config fallback, source recorded per date
* Quasi-explicit SVI smiles, ATM vol, RR25, BF25, 30-day constant-maturity ATM vol
* India VIX replication (model-free variance) as an end-to-end validation
* Realised vol (close-to-close, Parkinson) and ex-post implied-vs-realised comparison
* PCR, open interest by strike, max pain, static-arbitrage diagnostics; interactive pricer (C++ vs reference)
* Delta-hedged ATM straddle backtest by monthly cycle with explicit cost assumptions
* Portfolio risk: Greeks in ₹, full-revaluation scenario grid, historical-simulation VaR/ES; editable positions in the dashboard

Measured results, regenerated on every build: [docs/RESEARCH_NOTE.md](docs/RESEARCH_NOTE.md).

## Data sources

| Dataset | What | Access |
|---|---|---|
| `nse_fo_bhavcopy` | NSE F&O UDiFF bhavcopy (index options & futures) | automated, daily archive |
| `nse_index_close` | NSE `ind_close_all` (Nifty 50, Nifty Bank, India VIX) | automated, daily archive |
| `ccil_money_market / ccil_tenor_yields` | CCIL TREPS rate, T-Bill yields (discount rate) | automated snapshots |
| `rbi_policy_rates / rbi_mmo` | RBI policy and overnight rates (discount-rate fallback) | automated snapshots |
| `external curve (optional)` | risk-free curve exported by indian-gsec-rates-monitor | file path in config / env var |

Automated fetching is limited to public files and pages that need no login, captcha or
client-side decryption, throttled to one request per second per host. Everything else goes
through manual import (below). Raw and processed data are **not** in this repository. Source
terms restrict redistribution (CCIL: no commercial use without written permission). The
scripts re-download everything. See [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md).

## Install

Requires Python ≥ 3.11 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync                      # creates .venv from uv.lock and compiles the C++ extension
```

## Run

```bash
uv run python scripts/ingest.py --all          # download official data (history window in config/settings.toml)
uv run python scripts/build_reports.py         # derived datasets, charts, research note
uv run streamlit run app.py                    # dashboard
```

Useful variants:

```bash
uv run python scripts/ingest.py --snapshots                     # only the current official pages
uv run python scripts/ingest.py --nse nse_fo_bhavcopy --start 2026-11-01
uv run python scripts/ingest.py --import-dir <folder> --nse nse_fo_bhavcopy   # official NSE files you already have
uv run python scripts/ingest.py --manual                        # files in data/raw/<source>/manual/inbox/
```

Manual import: save the official file as `data/raw/<source>/manual/inbox/<dataset>__<name>.<ext>`
(for example `ccil_money_market__2026.xlsx`, `rbi_mmo__2026-11-26.html`)
and run `--manual`. Files are copied into the immutable raw store; re-running is a no-op.

## Optional link to indian-gsec-rates-monitor

The discount factor for option pricing can use the zero curve exported by
the companion repository `indian-gsec-rates-monitor` (`data/processed/exports/risk_free_curve.parquet`).
This is a **data file contract, not a code dependency**: set

```toml
# config/settings.toml
[rates]
external_curve_path = "C:/path/to/indian-gsec-rates-monitor/data/processed/exports/risk_free_curve.parquet"
```

or the environment variable `NIFTYVOL_RISK_FREE_CURVE`. Required columns: `date`,
`tenor_years`, `zero_pct` (continuously compounded), `compounding` (= `continuous`). If unset or
missing, the lab uses its own CCIL/RBI rate ingestion, then `[options] fallback_discount_rate_pct`.
The rate used and its source are stored for every trade date. Implied vol is nearly insensitive
to the discount rate (100 bp → < 0.02 vol pts at 30-day ATM), see docs/METHODOLOGY.md.

## C++ build

`uv sync` compiles the extension via scikit-build-core (needs a C++17 compiler: MSVC Build
Tools on Windows, gcc/clang elsewhere; CMake is fetched automatically if absent).
C++ unit tests:

```bash
cmake -S . -B build/cpp-tests -DNVLCORE_BUILD_TESTS=ON
cmake --build build/cpp-tests --config Release
ctest --test-dir build/cpp-tests -C Release --output-on-failure
```

On Windows `powershell -ExecutionPolicy Bypass -File scripts/build_cpp_tests.ps1` locates the
Visual Studio CMake for you.

**Windows path length.** MSVC's build tracker fails with `FTK1011` when the clone sits in a very
deep folder (paths over 260 characters). Clone to a short path, or point the build directory
somewhere short:

```powershell
uv sync --config-setting "build-dir=C:/b/nvl/{wheel_tag}"
```

## Quality gates

```bash
uv run pytest            # unit + integration tests on synthetic fixtures (no network)
uv run ruff check .
uv run ruff format --check .
uv run mypy src
```

## Configuration

`config/settings.toml` (sources, history windows, thresholds). Environment variables override
runtime keys: see `.env.example` (`NIFTYVOL_DATA_DIR`, `NIFTYVOL_LOG_LEVEL`, `NIFTYVOL_LOG_FORMAT`,
`NIFTYVOL_HTTP_TIMEOUT_S`, `NIFTYVOL_HTTP_MIN_INTERVAL_S`, `NIFTYVOL_HTTP_MAX_RETRIES`, `NIFTYVOL_REPO_ROOT`, `NIFTYVOL_RISK_FREE_CURVE`, `NIFTYVOL_FORCE_REFERENCE`).

## Repository layout

```
src/nifty_vol_lab/   config · logging · calendars · storage · validation · data (sources, loaders, ingest) ·
                analytics · visualization · pipeline · pricing (C++ bindings + reference)
app.py          Streamlit dashboard (layout only)
scripts/        ingest.py · build_reports.py · report_outputs.py
tests/          unit · integration · fixtures (synthetic, generated in memory)
docs/           METHODOLOGY · DATA_DICTIONARY · DATA_SOURCES · ARCHITECTURE · RESEARCH_NOTE · INTERVIEW_GUIDE
reports/        generated charts, CSV tables, research note
design/         presentation layer: web deck, one-pager and dashboard concept (build_design.py)
data/           raw/ processed/ reference/   (contents git-ignored)
cpp/           nvlcore C++ sources, bindings, tests;  CMakeLists.txt at the root
```

## Presentation design

`design/` adds a presentation layer in the same navy and blue palette as the dashboard.
`python design/build_design.py` regenerates it from the committed `reports/` outputs (daily vol table, the latest expiry table and the research note); it fetches nothing and changes no data, and it checks that the note's straddle totals tie to its own table.

- `design/slides/project/`: an 8-slide web deck (one HTML file per slide plus a shared `deck.css`)
- `design/canvas/project/`: a one-pager (`Main.dc.html`) and a dashboard concept (`Dashboard.dc.html`)

Every figure is a measured result from NSE data to 2026-11-27; the straddle results are descriptive, not a strategy.

| One-pager | Deck |
|---|---|
| ![One-pager](design/preview/one_pager.png) | ![Deck slides](design/preview/deck_slides_1.png) |

## Limitations

End-of-day official data only (no intraday, no bid/ask). Snapshot sources give short histories
until daily runs accumulate or manual exports are imported. Not investment advice; model
residuals are not trade recommendations.

## Data use

Non-commercial research. Data © the respective publishers (NSE, CCIL, RBI, NSDL, FBIL).
