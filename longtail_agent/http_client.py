"""Polite JSON-over-HTTP helper, standard library first.

Behaviour that matters for judges and for the APIs we depend on:

* Disk cache first (see cache.py); a cached answer makes no network call.
* A minimum delay between uncached calls to the same host.
* HTTP 429 raises :class:`RateLimited` immediately.  Callers must stop
  talking to that provider -- we never retry, rotate endpoints, or hammer.
* ``urllib`` is the transport.  In some sandboxed VMs urllib repeatedly
  raises ``http.client.IncompleteRead`` against api.geckoterminal.com while
  the same URL succeeds with curl (observed 2026-12-11).  So after one
  polite urllib retry we fall back to the system ``curl`` binary *if it
  exists*, and remember that host for the rest of the process so we do not
  waste rate-limit budget re-proving the breakage.  On a normal machine the
  fallback never runs.  API keys are passed to curl via stdin config, never
  argv, so they do not show up in a process list.
"""
from __future__ import annotations

import http.client
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from .cache import DiskCache

USER_AGENT = "LongTailSentinel/0.1 (CoinGecko x Superteam hackathon; read-only)"
_last_call: dict[str, float] = {}
_urllib_broken_hosts: set[str] = set()


class HttpError(Exception):
    def __init__(self, status: int, url: str):
        super().__init__(f"HTTP {status} from {urllib.parse.urlparse(url).netloc}")
        self.status = status
        self.url = url


class RateLimited(HttpError):
    """HTTP 429. Hard stop for that provider in this run."""


class TransportError(Exception):
    pass


def _delay() -> float:
    try:
        return max(0.0, float(os.environ.get("LONGTAIL_REQUEST_DELAY", "1.5")))
    except ValueError:
        return 1.5


def _throttle(host: str) -> None:
    wait = _delay() - (time.time() - _last_call.get(host, 0.0))
    if wait > 0:
        time.sleep(wait)
    _last_call[host] = time.time()


def _urllib(url: str, headers: dict, body: bytes | None, timeout: float):
    req = urllib.request.Request(url, data=body, headers=headers,
                                 method="POST" if body else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:  # a real answer, not a transport fault
        return exc.code, exc.read() if exc.fp else b""


def _curl(url: str, headers: dict, body: bytes | None, timeout: float):
    curl = shutil.which("curl")
    if not curl:
        raise TransportError("urllib transport failed and curl is not available")
    lines = [f'url = "{url}"', "silent", "show-error",
             f"max-time = {int(timeout)}", 'write-out = "\\n%{http_code}"']
    for name, value in headers.items():
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        lines.append(f'header = "{name}: {escaped}"')
    body_file = None
    try:
        if body:
            fd, body_file = tempfile.mkstemp(prefix="longtail-body-")
            with os.fdopen(fd, "wb") as fh:
                fh.write(body)  # RPC request bodies only; never secrets
            lines.append(f'data-binary = "@{body_file}"')
        proc = subprocess.run([curl, "--config", "-"], input="\n".join(lines),
                              capture_output=True, text=True, timeout=timeout + 10)
    except (OSError, subprocess.SubprocessError) as exc:
        raise TransportError(f"curl fallback failed: {exc}") from exc
    finally:
        if body_file:
            try:
                os.unlink(body_file)
            except OSError:
                pass
    out = proc.stdout or ""
    payload, _, code = out.rpartition("\n")
    if proc.returncode != 0 or not code.strip().isdigit():
        raise TransportError(f"curl fallback failed (exit {proc.returncode})")
    return int(code.strip()), payload.encode("utf-8")


def request_json(url: str, *, headers: dict | None = None, body: dict | None = None,
                 cache: DiskCache | None = None, ttl: int | None = None,
                 timeout: float = 20.0):
    """Return (payload, fetched_at_epoch). Raises RateLimited/HttpError/TransportError."""
    raw_body = json.dumps(body).encode("utf-8") if body is not None else None
    key = f"{'POST' if raw_body else 'GET'} {url} {raw_body.decode() if raw_body else ''}"
    cache = cache or DiskCache()
    hit = cache.get(key, ttl=ttl)
    if hit is not None:
        return hit

    all_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if raw_body:
        all_headers["Content-Type"] = "application/json"
    all_headers.update(headers or {})
    host = urllib.parse.urlparse(url).netloc

    if host in _urllib_broken_hosts:
        _throttle(host)
        status, raw = _curl(url, all_headers, raw_body, timeout)
    else:
        status = raw = None
        last_exc: Exception | None = None
        for _attempt in range(2):  # one polite retry, then curl if present
            _throttle(host)
            try:
                status, raw = _urllib(url, all_headers, raw_body, timeout)
                break
            except (urllib.error.URLError, http.client.IncompleteRead,
                    ConnectionError, TimeoutError, OSError) as exc:
                last_exc = exc
        if status is None:
            if shutil.which("curl"):
                _urllib_broken_hosts.add(host)
                _throttle(host)
                status, raw = _curl(url, all_headers, raw_body, timeout)
            else:
                raise TransportError(f"{type(last_exc).__name__}: {last_exc}")

    if status == 429:
        raise RateLimited(status, url)
    if status >= 400:
        raise HttpError(status, url)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise TransportError(f"non-JSON response from {host}") from exc
    return payload, cache.put(key, payload)
