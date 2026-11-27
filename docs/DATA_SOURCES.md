# Data sources and access policy

**Policy.** Automated fetching is limited to publicly linked files and pages that need no
login, registration, captcha or client-side decryption, with a 1-second per-host throttle.
Anything else goes through **manual import**: the user downloads the official file, places
it in `data/raw/<source>/manual/inbox/<dataset>__<name>.<ext>`, and runs
`uv run python scripts/ingest.py --manual`.

Raw and processed data are git-ignored. Sources' terms restrict redistribution (CCIL states on
every page: *"CCIL does not authorize commercial use of the data available in its website
without written permission"*). This repository is non-commercial research, and anyone
reproducing it downloads the data themselves.

| Source | Dataset id | What | Access | History available |
|---|---|---|---|---|
| NSE | `nse_fo_bhavcopy` | F&O UDiFF bhavcopy (zip) | automated, `nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_<YYYYMMDD>_F_0000.csv.zip` | daily archive (loaded from May-2026) |
| NSE | `nse_index_close` | All index closes incl. India VIX, G-Sec indices | automated, `…/content/indices/ind_close_all_<DDMMYYYY>.csv` | daily archive (loaded from Jan-2025) |
| CCIL | `ccil_tenor_yields` | Tenor-wise indicative yields (T-Bill, G-Sec, SDL) | automated GET (latest date) | manual |
| CCIL | `ccil_money_market` | Call / TREP / basket / special repo summary | automated GET (latest 2 dates) | manual |
| RBI | `rbi_policy_rates` | "Current Rates" panel of rbi.org.in | automated GET | rate in force on retrieval date only |
| RBI | `rbi_mmo` | Money Market Operations press release | automated via press-release RSS (latest ~10 releases) | older releases: manual (save page) |

## Verified source facts (26–27 Nov 2026)

* UDiFF `TtlTradgVol` = contracts, `OpnIntrst` = units. `SttlmPric` equals `ClsPric` only for
  options that traded in the closing window; otherwise it is theoretical — including 27 % of
  options that *did* trade earlier in the day (26-Nov-2026). Untraded contracts are theoretical too (e.g. untraded weekly USDINR futures settled at
  92.50–93.64 while their stale `ClsPric` was 94.9–97.3).
* NSE publishes the day's bhavcopy in the evening (IST). Fetching earlier returns 404, which is
  recorded as `not_published` and retried on the next run.
* 24-Nov-2026 was not published by NSE (exchange holiday). NSDL also has no report for it.
* CCIL served the same table with dates as `2026-11-26 00:00:00.0` and `26-11-2026` within one
  afternoon. Both formats are parsed explicitly.
* NSDL's USD conversion rate for 27-Nov-2026 (92.4799) equals the November USDINR future's
  final settlement price, i.e. the FBIL reference rate.

## FBIL manual import format

The importer maps the column names FBIL's own website uses (`Date`/`processRunDate`,
`Tenor`/`tenorName`, `Rate`/`Rate(%)`, `Currency Pairs`/`subProdName`). It has not yet been
validated against a real FBIL Excel export (none available without registration). See
BUILD_STATUS.md.
