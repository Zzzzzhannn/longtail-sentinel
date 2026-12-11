"""Tiny disk cache for public API responses (standard library only).

Only successful, public JSON responses are cached.  Cache keys are hashes of
method + URL + request body; headers are deliberately excluded so an API key
can never end up in a cache filename or file.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path


def default_cache_dir() -> Path:
    return Path(os.environ.get("LONGTAIL_CACHE_DIR", ".cache"))


def default_ttl() -> int:
    try:
        return max(0, int(os.environ.get("LONGTAIL_CACHE_TTL", "300")))
    except ValueError:
        return 300


class DiskCache:
    def __init__(self, directory: Path | str | None = None, ttl: int | None = None):
        self.directory = Path(directory) if directory is not None else default_cache_dir()
        self.ttl = default_ttl() if ttl is None else ttl

    def _path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return self.directory / f"{digest}.json"

    def get(self, key: str, ttl: int | None = None):
        """Return (payload, fetched_at_epoch) if fresh, else None."""
        effective = self.ttl if ttl is None else ttl
        if effective <= 0:
            return None
        path = self._path(key)
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            fetched_at = float(record["fetched_at_epoch"])
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if time.time() - fetched_at > effective:
            return None
        return record.get("payload"), fetched_at

    def put(self, key: str, payload) -> float:
        fetched_at = time.time()
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            tmp = self._path(key).with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"fetched_at_epoch": fetched_at, "payload": payload}),
                encoding="utf-8",
            )
            tmp.replace(self._path(key))
        except OSError:
            pass  # cache is an optimisation, never a reason to fail an analysis
        return fetched_at
