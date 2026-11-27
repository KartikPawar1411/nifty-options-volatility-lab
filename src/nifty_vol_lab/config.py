"""Typed configuration: ``config/settings.toml`` plus ``NIFTYVOL_*`` env-var overrides."""

from __future__ import annotations

import os
import tomllib
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from nifty_vol_lab.errors import ConfigError


def find_repo_root(start: Path | None = None) -> Path:
    """Walk up from ``start`` until a directory containing ``config/settings.toml`` is found."""
    env = os.environ.get("NIFTYVOL_REPO_ROOT")
    if env:
        return Path(env).resolve()
    for origin in (start or Path(__file__), Path.cwd()):
        here = origin.resolve()
        for parent in [here, *here.parents]:
            if (parent / "config" / "settings.toml").is_file():
                return parent
    raise ConfigError("Could not locate repository root (config/settings.toml not found).")


class RuntimeSettings(BaseModel):
    data_dir: Path = Path("data")
    log_level: str = "INFO"
    log_format: str = "console"
    http_timeout_s: float = 30.0
    http_min_interval_s: float = 1.0
    http_max_retries: int = 3
    user_agent: str = "nifty-options-volatility-lab/1.0"
    market_timezone: str = "Asia/Kolkata"


class HistorySettings(BaseModel):
    index_close_start: date | None = None
    fo_bhavcopy_start: date | None = None
    cd_bhavcopy_start: date | None = None


class OptionsSettings(BaseModel):
    underlyings: list[str] = Field(default_factory=lambda: ["NIFTY", "BANKNIFTY"])
    min_premium_points: float = 0.5
    min_contracts_traded: int = 1
    expiry_cutoff_hour: int = 15
    expiry_cutoff_minute: int = 30
    min_days_to_expiry: int = 2
    fallback_discount_rate_pct: float = 5.5


class RatesSettings(BaseModel):
    external_curve_path: str = ""


class BacktestSettings(BaseModel):
    side: int = -1  # -1 short straddle, +1 long
    option_half_spread_points: float = 0.5
    futures_cost_bp: float = 0.5
    stt_sell_option_pct: float = 0.1


class ValidationSettings(BaseModel):
    yield_min_pct: float = -1.0
    yield_max_pct: float = 20.0
    usdinr_min: float = 40.0
    usdinr_max: float = 200.0
    iv_min: float = 0.01
    iv_max: float = 3.0
    robust_z_outlier: float = 6.0
    stale_days_warning: int = 3


class Settings(BaseModel):
    repo_root: Path
    runtime: RuntimeSettings
    sources: dict[str, dict[str, Any]]
    history: HistorySettings
    options: OptionsSettings
    rates: RatesSettings = RatesSettings()
    backtest: BacktestSettings = BacktestSettings()
    validation: ValidationSettings

    @property
    def data_dir(self) -> Path:
        d = self.runtime.data_dir
        return d if d.is_absolute() else self.repo_root / d

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def processed_dir(self) -> Path:
        return self.data_dir / "processed"

    @property
    def reference_dir(self) -> Path:
        return self.data_dir / "reference"

    @property
    def db_path(self) -> Path:
        return self.processed_dir / "market.duckdb"

    def source(self, name: str) -> dict[str, Any]:
        try:
            return self.sources[name]
        except KeyError as exc:
            raise ConfigError(f"No [sources.{name}] section in settings.toml") from exc


_ENV_MAP = {
    "NIFTYVOL_DATA_DIR": "data_dir",
    "NIFTYVOL_LOG_LEVEL": "log_level",
    "NIFTYVOL_LOG_FORMAT": "log_format",
    "NIFTYVOL_HTTP_TIMEOUT_S": "http_timeout_s",
    "NIFTYVOL_HTTP_MIN_INTERVAL_S": "http_min_interval_s",
    "NIFTYVOL_HTTP_MAX_RETRIES": "http_max_retries",
}


def _load_dotenv(root: Path) -> None:
    """Minimal .env reader (KEY=VALUE lines). Existing environment variables win."""
    env_file = root / ".env"
    if not env_file.is_file():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


def load_settings(path: Path | None = None) -> Settings:
    """Load settings. ``path`` overrides the default ``<repo>/config/settings.toml``."""
    root = find_repo_root()
    _load_dotenv(root)
    cfg_path = path or root / "config" / "settings.toml"
    try:
        raw = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"Cannot read {cfg_path}: {exc}") from exc
    runtime = dict(raw.get("runtime", {}))
    for env_key, field in _ENV_MAP.items():
        if env_key in os.environ:
            runtime[field] = os.environ[env_key]
    try:
        return Settings(
            repo_root=root,
            runtime=RuntimeSettings(**runtime),
            sources=raw.get("sources", {}),
            history=HistorySettings(**raw.get("history", {})),
            options=OptionsSettings(**raw.get("options", {})),
            rates=RatesSettings(**raw.get("rates", {})),
            backtest=BacktestSettings(**raw.get("backtest", {})),
            validation=ValidationSettings(**raw.get("validation", {})),
        )
    except (KeyError, ValueError) as exc:
        raise ConfigError(f"Invalid settings in {cfg_path}: {exc}") from exc


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide cached settings."""
    return load_settings()
