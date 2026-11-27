"""Derived (analytical) datasets: Parquet files rebuilt deterministically from the store.

``data/processed/derived/<project>/<name>.parquet`` plus ``_manifest.json`` recording when
each was built and from which inputs. Derived files are disposable — delete and rebuild.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from nifty_vol_lab.calendars import now_utc
from nifty_vol_lab.config import Settings


def derived_dir(settings: Settings, project: str) -> Path:
    d = settings.processed_dir / "derived" / project
    d.mkdir(parents=True, exist_ok=True)
    return d


def save(
    settings: Settings,
    project: str,
    name: str,
    df: pd.DataFrame,
    info: dict[str, Any] | None = None,
) -> Path:
    d = derived_dir(settings, project)
    path = d / f"{name}.parquet"
    df.to_parquet(path, index=True)
    man_path = d / "_manifest.json"
    man = json.loads(man_path.read_text(encoding="utf-8")) if man_path.exists() else {}
    man[name] = {"built_at": now_utc().isoformat(), "rows": len(df), **(info or {})}
    man_path.write_text(json.dumps(man, indent=2, default=str), encoding="utf-8")
    return path


def load(settings: Settings, project: str, name: str) -> pd.DataFrame | None:
    path = settings.processed_dir / "derived" / project / f"{name}.parquet"
    return pd.read_parquet(path) if path.exists() else None


def manifest(settings: Settings, project: str) -> dict[str, Any]:
    p = settings.processed_dir / "derived" / project / "_manifest.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def built_at(settings: Settings, project: str) -> datetime | None:
    m = manifest(settings, project)
    stamps = [str(v["built_at"]) for v in m.values() if isinstance(v, dict) and v.get("built_at")]
    return datetime.fromisoformat(max(stamps)) if stamps else None
