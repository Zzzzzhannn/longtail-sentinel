"""Minimal .env loader (standard library only, no python-dotenv).

Reads ``.env`` in the current directory if present: ``KEY=value`` lines,
``#`` comments, optional quotes. Real environment variables always win, so
``COINGECKO_API_KEY=... python3 -m longtail_agent ...`` overrides the file.
Called by the CLI and server entry points only -- importing the library
never touches the filesystem or the environment.
"""
from __future__ import annotations

import os
from pathlib import Path


def load_dotenv(path: Path | str = ".env") -> list[str]:
    """Set unset variables from *path*; return the names that were set."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    loaded = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if key.startswith("export "):
            key = key[7:].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded
