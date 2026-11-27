"""Command-line ingestion for nifty-options-volatility-lab.

Examples (from the repository root)::

    uv run python scripts/ingest.py --all            # NSE history + snapshots + manual inbox
    uv run python scripts/ingest.py --nse <dataset> --start 2026-11-01
    uv run python scripts/ingest.py --snapshots      # current official pages only
    uv run python scripts/ingest.py --manual         # files in data/raw/<source>/manual/inbox/
    uv run python scripts/ingest.py --import-dir D:/nse_files --nse <dataset>  # local NSE files
    uv run python scripts/ingest.py --reprocess <dataset>
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from nifty_vol_lab.config import load_settings
from nifty_vol_lab.data.ingest import NSE_DATASETS, Ingestor
from nifty_vol_lab.data.manual import import_inbox
from nifty_vol_lab.logging import configure_logging, get_logger


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--all", action="store_true", help="NSE history + snapshots + manual inbox")
    p.add_argument("--nse", choices=sorted(NSE_DATASETS), action="append", default=[])
    p.add_argument("--snapshots", action="store_true", help="current official snapshot pages")
    p.add_argument("--manual", action="store_true", help="import manual inbox files")
    p.add_argument("--import-dir", type=Path, help="load official NSE files from a folder")
    p.add_argument("--reprocess", metavar="DATASET")
    p.add_argument("--start", type=date.fromisoformat)
    p.add_argument("--end", type=date.fromisoformat)
    p.add_argument("--force", action="store_true", help="re-attempt dates already fetched")
    args = p.parse_args(argv)

    settings = load_settings()
    configure_logging(settings.runtime.log_level, settings.runtime.log_format)
    log = get_logger("scripts.ingest")
    ing = Ingestor(settings)
    summaries = []
    nse_sets = sorted(NSE_DATASETS) if args.all else args.nse
    if args.import_dir:
        for ds in nse_sets or sorted(NSE_DATASETS):
            summaries.append(ing.import_dir(ds, args.import_dir))
        nse_sets = []
    if args.all or args.snapshots:
        summaries += ing.ccil_snapshots() + ing.rbi_latest()
    for ds in nse_sets:
        summaries.append(ing.nse_daily(ds, args.start, args.end, force=args.force))
    if args.all or args.manual:
        for r in import_inbox(settings, ing.store, ing.raw):
            log.info("manual", **{k: v for k, v in r.items() if k != "file"})
    if args.reprocess:
        summaries.append(ing.reprocess(args.reprocess))
    ing.store.close()

    errors = 0
    for s in summaries:
        print(s)
        for e in s.errors[:10]:
            print("   ", e)
        errors += len(s.errors)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
