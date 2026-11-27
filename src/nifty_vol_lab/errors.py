"""Exception hierarchy. Every failure the system can anticipate has a named type."""

from __future__ import annotations


class MarketDataError(Exception):
    """Base class for all errors raised by this package."""


class ConfigError(MarketDataError):
    """Invalid or missing configuration."""


class SourceUnavailableError(MarketDataError):
    """The official source could not be reached or refused the request (network, 5xx, 403)."""


class NotPublishedError(MarketDataError):
    """The source has no file for the requested date (e.g. HTTP 404 on an exchange holiday).

    This is *information*, not a failure: it is recorded in the fetch log and is evidence used
    by the trading calendar.
    """


class ParseError(MarketDataError):
    """A source file was retrieved but its content could not be parsed."""


class SchemaChangedError(ParseError):
    """A source file's columns / layout differ from the schema the parser was written for."""

    def __init__(self, source: str, expected: set[str], found: set[str]) -> None:
        self.source = source
        self.missing = sorted(expected - found)
        self.unexpected = sorted(found - expected)
        super().__init__(
            f"{source}: schema changed. missing={self.missing} unexpected={self.unexpected}"
        )


class IntegrityError(MarketDataError):
    """A file failed an integrity check (empty, truncated zip, checksum mismatch)."""


class ValidationFailedError(MarketDataError):
    """A dataset failed a blocking validation check and was not loaded."""


class SyntheticDataError(MarketDataError):
    """Synthetic test fixtures were found where only real market data is allowed."""


class InsufficientDataError(MarketDataError):
    """An analytic needs more observations than are available; the caller should display why."""
