"""Immutable, content-addressed store for original source files.

Layout::

    data/raw/<source>/<dataset>/<YYYY>/<for_date>__<sha256[:12]>__<original_name>
    data/raw/<source>/<dataset>/<YYYY>/<for_date>__<sha256[:12]>__<original_name>.meta.json

* A file is written once and never modified. Identical bytes map to the identical path, so
  storing the same download twice is a no-op (idempotent).
* If a source republishes different bytes for the same date, both versions are kept.
* The ``.meta.json`` sidecar records URL, retrieval time, HTTP headers and the SHA-256.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path

from nifty_vol_lab.errors import IntegrityError

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass(frozen=True)
class RawFileMeta:
    file_id: str  # full SHA-256 hex digest of the bytes
    source: str
    dataset: str
    for_date: date | None
    url: str | None
    original_name: str
    relative_path: str  # path relative to the raw root, forward slashes
    size_bytes: int
    retrieved_at: datetime
    http_status: int | None
    content_type: str | None
    last_modified: str | None
    acquisition: str  # "download" | "manual"

    def to_json(self) -> str:
        d = asdict(self)
        d["for_date"] = self.for_date.isoformat() if self.for_date else None
        d["retrieved_at"] = self.retrieved_at.isoformat()
        return json.dumps(d, indent=2)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check_integrity(data: bytes, expected_kind: str) -> None:
    """Reject empty / truncated / wrong-type payloads before they enter the store.

    ``expected_kind``: "zip", "csv", "html", "xml", "xlsx" or "any".
    """
    if not data:
        raise IntegrityError("empty payload")
    head = data[:512].lstrip().lower()
    if expected_kind in {"zip", "xlsx"}:
        if not data.startswith(b"PK\x03\x04"):
            raise IntegrityError(f"expected a {expected_kind} archive, got {data[:16]!r}")
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                bad = zf.testzip()
                if bad is not None:
                    raise IntegrityError(f"corrupt member in archive: {bad}")
                if not zf.namelist():
                    raise IntegrityError("archive has no members")
        except zipfile.BadZipFile as exc:
            raise IntegrityError(f"bad zip: {exc}") from exc
    elif expected_kind == "csv":
        if head.startswith((b"<!doctype", b"<html")):
            raise IntegrityError("expected CSV, received an HTML page")
        if b"\n" not in data and b"," not in data:
            raise IntegrityError("CSV payload has no rows")
    elif expected_kind == "html":
        if b"<html" not in data[:4096].lower() and b"<!doctype" not in data[:4096].lower():
            raise IntegrityError("expected HTML document")
    elif expected_kind == "xml" and not head.startswith(b"<?xml") and b"<rss" not in data[:2048]:
        raise IntegrityError("expected XML document")


class RawFileStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _target(
        self, source: str, dataset: str, for_date: date | None, name: str, digest: str
    ) -> Path:
        year = str(for_date.year) if for_date else "undated"
        stamp = for_date.isoformat() if for_date else "undated"
        safe_name = _SAFE.sub("_", name)[-120:]
        return self.root / source / dataset / year / f"{stamp}__{digest[:12]}__{safe_name}"

    def put(
        self,
        data: bytes,
        *,
        source: str,
        dataset: str,
        for_date: date | None,
        original_name: str,
        retrieved_at: datetime,
        url: str | None = None,
        http_status: int | None = None,
        content_type: str | None = None,
        last_modified: str | None = None,
        acquisition: str = "download",
        expected_kind: str = "any",
    ) -> tuple[RawFileMeta, bool]:
        """Store bytes. Returns (meta, created) — ``created`` is False if already present."""
        if retrieved_at.tzinfo is None:
            raise ValueError("retrieved_at must be timezone-aware")
        check_integrity(data, expected_kind)
        digest = sha256_bytes(data)
        target = self._target(source, dataset, for_date, original_name, digest)
        meta_path = target.with_name(target.name + ".meta.json")
        rel = target.relative_to(self.root).as_posix()
        if target.exists():
            if sha256_bytes(target.read_bytes()) != digest:
                raise IntegrityError(f"stored file {rel} does not match its content hash")
            existing = (
                json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
            )
            meta = RawFileMeta(
                file_id=digest,
                source=source,
                dataset=dataset,
                for_date=for_date,
                url=url,
                original_name=original_name,
                relative_path=rel,
                size_bytes=len(data),
                retrieved_at=datetime.fromisoformat(existing["retrieved_at"])
                if "retrieved_at" in existing
                else retrieved_at,
                http_status=http_status,
                content_type=content_type,
                last_modified=last_modified,
                acquisition=existing.get("acquisition", acquisition),
            )
            return meta, False
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".part")
        tmp.write_bytes(data)
        tmp.replace(target)
        meta = RawFileMeta(
            file_id=digest,
            source=source,
            dataset=dataset,
            for_date=for_date,
            url=url,
            original_name=original_name,
            relative_path=rel,
            size_bytes=len(data),
            retrieved_at=retrieved_at,
            http_status=http_status,
            content_type=content_type,
            last_modified=last_modified,
            acquisition=acquisition,
        )
        meta_path.write_text(meta.to_json(), encoding="utf-8")
        return meta, True

    def read(self, relative_path: str) -> bytes:
        return (self.root / relative_path).read_bytes()

    def path(self, relative_path: str) -> Path:
        return self.root / relative_path
