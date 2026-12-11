#!/usr/bin/env python3
"""Collect a real, labeled Solana validation set from the GeckoTerminal public API.

CoinGecko onchain data, public tier. Standard library only. Read-only, no keys,
no wallets. Responses are cached on disk; live requests are spaced out and the
script stops immediately on HTTP 429 (rerun later -- the cache resumes the run).

The labeling criteria below were fixed before the risk scorer existed and before
any token was selected for the dataset. They are also documented, with their
limits, in validation/README.md. Do not tune them to make a scorer look good;
if they ever change, version the change and say why.

Usage:
    python3 validation/collect_dataset.py            # collect (uses cache)
    python3 validation/collect_dataset.py --delay 4  # slower live requests
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

API = "https://api.geckoterminal.com/api/v2"
NETWORK = "solana"
WSOL = "So11111111111111111111111111111111111111112"
HERE = Path(__file__).resolve().parent
CACHE_DIR = HERE / ".cache"
SOURCE_LABEL = "GeckoTerminal (CoinGecko onchain data, public tier)"

# ---------------------------------------------------------------------------
# Labeling criteria v1 (fixed 2026-12-11, before scoring / selection)
# ---------------------------------------------------------------------------
# Eligibility: Solana token, earliest pool returned by the token-pools endpoint
# is >= 90 days old at collection, and price / total reserve / 24h volume are
# all reported by the token endpoint. The systematic frame is SOL-quoted pools
# only and excludes wrapped majors / stables / liquid-staking symbols (not the
# long-tail tokens this product assesses).
#
#   dead:       24h volume < $100 at any liquidity (no real trading, even if
#               stranded concentrated-liquidity reserves still show up), OR
#               volume < $1,000 AND liquidity < $50,000, OR
#               liquidity < $2,000 AND volume < $5,000.
#   surviving:  liquidity >= $100,000 AND 24h volume >= $25,000.
#   borderline: everything else eligible (thin-but-active, liquid-but-quiet,
#               mid-sized). Kept on purpose so the set is not only extremes.
#
# Price drawdown from an all-time high is deliberately NOT a label input:
# free-tier OHLCV highs for thin / concentrated-liquidity pools are easily
# spoofed by one print, and fetching history for every candidate would burn
# the rate limit. So "dead" means "no longer meaningfully tradable today",
# not "early buyers lost money" -- the documented-rug cases cover the latter.
MIN_AGE_DAYS = 90
DEAD_VOLUME_ANY_LIQUIDITY = 100.0
DEAD_VOLUME = 1_000.0
DEAD_LIQUIDITY = 50_000.0
DEAD_THIN_LIQUIDITY = 2_000.0
DEAD_THIN_VOLUME = 5_000.0
SURVIVING_LIQUIDITY = 100_000.0
SURVIVING_VOLUME = 25_000.0

EXCLUDED_SYMBOLS = {
    "SOL", "WSOL", "USDC", "USDT", "USDS", "PYUSD", "USD1", "DAI",
    "WBTC", "CBBTC", "BTC", "ETH", "WETH",
    "STSOL", "MSOL", "JITOSOL", "BSOL", "JUPSOL", "INF",
}

# Discovery frame, fixed up front. Top/trending lists alone cannot surface dead
# tokens (they rank by current volume), so the frame is deterministic keyword
# search over pool names -- old, quiet pools still appear on later pages --
# plus the top-pools list for liquid survivors. This is a convenience frame,
# not a random sample of all Solana tokens; README.md states the biases.
SEARCH_TERMS = ["cat", "dog", "pepe", "frog", "moon", "baby",
                "ai", "agent", "finance", "protocol", "dao", "game"]
SEARCH_PAGES = (1, 2, 3, 4)
TOP_POOL_PAGES = (1, 2, 3, 4, 5)
QUOTAS = {"dead": 16, "borderline": 10, "surviving": 16}
HASH_SEED = "longtail-validation-v1:"

# Documented collapse / insider-extraction cases. Addresses come from the
# cited public sources (never from memory) and are then verified live through
# the same token + pools endpoints as every other row. "documented_rug" is a
# tag for a well-documented collapse, not a claim of criminal conviction.
DOCUMENTED_RUGS = [
    {
        "address": "Bo9jh3wsmcC2AjakLWzNmKJ3SgtZmXEcSaW7L2FAvUsU",
        "case": "LIBRA (Feb 2025): TRM Labs tracked the launch, the contract "
                "address in the promoting post, a >96% fall from peak and "
                "~$90M in consolidation addresses at time of writing.",
        "source_url": "https://www.trmlabs.com/resources/blog/the-libra-affair-tracking-the-memecoin-that-launched-a-scandal-in-argentina",
        "address_source_url": "https://www.trmlabs.com/resources/blog/the-libra-affair-tracking-the-memecoin-that-launched-a-scandal-in-argentina",
    },
    {
        "address": "HAWKThXRcNL9ZGZKqgUXLm4W8tnRZ7U6MVdEepSutj34",
        "case": "HAWK (Dec 2024): Bubblemaps documented ~96% of supply in one "
                "cluster at launch, insider selling into a ~3% public pool, "
                "and a ~98% fall from peak.",
        "source_url": "https://blog.bubblemaps.io/hawk-anatomy-of-a-celebrity-rug/",
        "address_source_url": "https://www.solflare.com/prices/hawk-tuah/HAWKThXRcNL9ZGZKqgUXLm4W8tnRZ7U6MVdEepSutj34/",
    },
]


class RateLimited(RuntimeError):
    pass


class CacheMiss(RuntimeError):
    pass


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def to_float(value):
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


class Client:
    """Cached, polite GET client. Stops the whole run on 429."""

    def __init__(self, delay: float, cache_only: bool = False):
        self.delay = delay
        self.cache_only = cache_only
        self.live_calls = 0
        self.cache_hits = 0
        self._prefer_curl = False
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

    def get(self, path: str, params: dict | None = None) -> tuple[dict, str]:
        url = API + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        key = hashlib.sha256(url.encode()).hexdigest()
        cache_file = CACHE_DIR / f"{key}.json"
        if cache_file.exists():
            self.cache_hits += 1
            cached = json.loads(cache_file.read_text())
            return cached["payload"], cached["fetched_at"]
        if self.cache_only:
            raise CacheMiss(url)

        last_error = None
        for attempt in range(3):
            if self.live_calls:
                time.sleep(self.delay)
            self.live_calls += 1
            try:
                status, body = self._fetch(url)
            except Exception as exc:  # transient network / truncated body
                last_error = exc
                time.sleep(5 * (attempt + 1))
                continue
            if status == 429:
                raise RateLimited(
                    f"HTTP 429 from GeckoTerminal at {url}. Stopping now, "
                    "as designed. Cached responses are kept; rerun later "
                    "to resume.")
            if status in (400, 404, 422):
                return {"data": None, "_http_status": status}, now_iso()
            if status != 200:
                last_error = RuntimeError(f"HTTP {status}")
                time.sleep(5 * (attempt + 1))
                continue
            payload = json.loads(body)
            fetched_at = now_iso()
            cache_file.write_text(json.dumps(
                {"url": url, "fetched_at": fetched_at, "payload": payload}))
            return payload, fetched_at
        raise RuntimeError(f"GET {url} failed after retries: {last_error}")

    def _fetch(self, url: str) -> tuple[int, bytes]:
        """urllib first; curl fallback for truncated bodies.

        Observed 2026-12-11 in a proxied VM: urllib (HTTP/1.1) repeatedly got
        http.client.IncompleteRead on large search responses while curl
        (HTTP/2) returned them whole. The script stays standard-library-only;
        curl is an optional transport fallback, never a data source.
        """
        if self._prefer_curl and shutil.which("curl"):
            return self._fetch_curl(url)
        req = urllib.request.Request(url, headers={
            "Accept": "application/json",
            "Connection": "close",
            "User-Agent": "LongTailSentinel-validation/0.1 (read-only research)",
        })
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                return resp.status, body
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read() or b""
        except Exception:
            if not shutil.which("curl"):
                raise
            # One truncated body is enough: stop paying a failed request
            # against the rate limit on every call.
            self._prefer_curl = True
            return self._fetch_curl(url)

    @staticmethod
    def _fetch_curl(url: str) -> tuple[int, bytes]:
        proc = subprocess.run(
            ["curl", "-sS", "--max-time", "30", "-H", "Accept: application/json",
             "-A", "LongTailSentinel-validation/0.1 (read-only research)",
             "-w", "\n%{http_code}", url],
            capture_output=True, timeout=40)
        if proc.returncode != 0:
            raise RuntimeError(f"curl fallback failed: {proc.stderr.decode(errors='replace')[:300]}")
        body, _, status = proc.stdout.rpartition(b"\n")
        return int(status), body

def classify(liquidity: float, volume: float) -> str:
    if (volume < DEAD_VOLUME_ANY_LIQUIDITY
            or (volume < DEAD_VOLUME and liquidity < DEAD_LIQUIDITY)
            or (liquidity < DEAD_THIN_LIQUIDITY and volume < DEAD_THIN_VOLUME)):
        return "dead"
    if liquidity >= SURVIVING_LIQUIDITY and volume >= SURVIVING_VOLUME:
        return "surviving"
    return "borderline"


def label_reason(label: str, liquidity: float, volume: float, age_days: int) -> str:
    base = (f"earliest returned pool {age_days}d old (>= {MIN_AGE_DAYS}d); "
            f"liquidity ${liquidity:,.2f}, 24h volume ${volume:,.2f}")
    if label == "dead":
        if volume < DEAD_VOLUME_ANY_LIQUIDITY:
            rule = f"volume < ${DEAD_VOLUME_ANY_LIQUIDITY:,.0f} at any liquidity"
        elif volume < DEAD_VOLUME and liquidity < DEAD_LIQUIDITY:
            rule = (f"volume < ${DEAD_VOLUME:,.0f} and "
                    f"liquidity < ${DEAD_LIQUIDITY:,.0f}")
        else:
            rule = (f"liquidity < ${DEAD_THIN_LIQUIDITY:,.0f} and "
                    f"volume < ${DEAD_THIN_VOLUME:,.0f}")
        return f"{base}; dead: {rule}"
    if label == "surviving":
        return (f"{base}; surviving: liquidity >= ${SURVIVING_LIQUIDITY:,.0f} "
                f"and volume >= ${SURVIVING_VOLUME:,.0f}")
    return f"{base}; borderline: eligible but meets neither dead nor surviving rule"


def rel_id(pool: dict, name: str):
    raw = (((pool.get("relationships") or {}).get(name) or {}).get("data") or {}).get("id")
    return raw.split("_", 1)[1] if raw and "_" in raw else raw


def discover(client: Client, funnel: dict) -> dict:
    """Return {address: candidate} from the fixed search + top-pools frame."""
    candidates: dict[str, dict] = {}
    pages = []
    for term in SEARCH_TERMS:
        for page in SEARCH_PAGES:
            pages.append((f"search '{term}' p{page}", "/search/pools",
                          {"query": term, "network": NETWORK, "page": page}))
    for page in TOP_POOL_PAGES:
        pages.append((f"top pools p{page}", f"/networks/{NETWORK}/pools",
                      {"page": page, "sort": "h24_volume_usd_desc"}))

    cutoff = datetime.now(timezone.utc) - timedelta(days=MIN_AGE_DAYS)
    for origin, path, params in pages:
        payload, _ = client.get(path, params)
        for pool in payload.get("data") or []:
            funnel["pools_seen"] += 1
            attrs = pool.get("attributes") or {}
            base, quote = rel_id(pool, "base_token"), rel_id(pool, "quote_token")
            if not base or quote != WSOL:
                funnel["pools_dropped_not_sol_quoted"] += 1
                continue
            symbol = (attrs.get("name") or "").split(" / ")[0].strip()
            if symbol.upper() in EXCLUDED_SYMBOLS:
                funnel["pools_dropped_excluded_symbol"] += 1
                continue
            cand = candidates.setdefault(base, {
                "address": base, "discovery": [], "pool_reserve": 0.0,
                "pool_volume": 0.0, "earliest_pool": None, "_pool_ids": set()})
            if origin not in cand["discovery"]:
                cand["discovery"].append(origin)
            pool_id = attrs.get("address") or pool.get("id")
            if pool_id in cand["_pool_ids"]:
                continue
            cand["_pool_ids"].add(pool_id)
            cand["pool_reserve"] += to_float(attrs.get("reserve_in_usd")) or 0.0
            cand["pool_volume"] += to_float((attrs.get("volume_usd") or {}).get("h24")) or 0.0
            created = parse_ts(attrs.get("pool_created_at"))
            if created and (cand["earliest_pool"] is None or created < cand["earliest_pool"]):
                cand["earliest_pool"] = created

    funnel["unique_tokens_discovered"] = len(candidates)
    # Frame eligibility: at least one discovered pool old enough to have an
    # outcome. (An old token whose only *discovered* pools are new is missed;
    # stated in README.md.)
    old = {a: c for a, c in candidates.items()
           if c["earliest_pool"] is not None and c["earliest_pool"] <= cutoff}
    funnel["tokens_with_discovered_pool_90d_plus"] = len(old)
    for cand in old.values():
        cand["preliminary_label"] = classify(cand["pool_reserve"], cand["pool_volume"])
        cand.pop("_pool_ids", None)
    return old


def verify(client: Client, address: str):
    """Verify one token live. Returns (row_fields, None) or (None, reject_reason)."""
    token_payload, fetched_at = client.get(f"/networks/{NETWORK}/tokens/{address}")
    data = token_payload.get("data")
    if not data:
        return None, "token endpoint returned no data"
    attrs = data.get("attributes") or {}
    if attrs.get("address") != address:
        return None, "token endpoint address mismatch"
    price = to_float(attrs.get("price_usd"))
    liquidity = to_float(attrs.get("total_reserve_in_usd"))
    volume = to_float((attrs.get("volume_usd") or {}).get("h24"))
    if price is None or liquidity is None or volume is None:
        return None, "missing price/liquidity/volume on token endpoint"
    if (attrs.get("symbol") or "").upper() in EXCLUDED_SYMBOLS:
        return None, "excluded wrapped/stable/LST symbol"

    pools_payload, _ = client.get(
        f"/networks/{NETWORK}/tokens/{address}/pools",
        {"page": 1, "include_inactive_source": "true"})
    pools = pools_payload.get("data") or []
    created = [parse_ts((p.get("attributes") or {}).get("pool_created_at")) for p in pools]
    created = [c for c in created if c is not None]
    if not created:
        return None, "no pool creation date returned"
    earliest = min(created)
    collected = parse_ts(fetched_at) or datetime.now(timezone.utc)
    age_days = (collected - earliest).days
    if age_days < MIN_AGE_DAYS:
        return None, f"earliest returned pool only {age_days}d old"

    return {
        "address": address,
        "symbol": attrs.get("symbol"),
        "name": attrs.get("name"),
        "pool_created_at": earliest.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "age_days_at_collection": age_days,
        "pool_count_returned": len(pools),
        "liquidity_usd_at_collection": liquidity,
        "volume_24h_at_collection": volume,
        "price_usd": price,
        "fdv_usd": to_float(attrs.get("fdv_usd")),
        "collected_at": fetched_at,
    }, None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--delay", type=float, default=2.5,
                    help="seconds between live requests (default 2.5 = <=24/min)")
    ap.add_argument("--max-verify", type=int, default=90,
                    help="cap on candidate tokens verified live")
    ap.add_argument("--cache-only", action="store_true",
                    help="make no network requests; assemble only from .cache/ "
                         "(e.g. after a 429 stopped a run)")
    args = ap.parse_args()

    client = Client(delay=args.delay, cache_only=args.cache_only)
    funnel = {"pools_seen": 0, "pools_dropped_not_sol_quoted": 0,
              "pools_dropped_excluded_symbol": 0, "candidates_verified": 0,
              "rejected": {}, "verified_but_quota_full": 0,
              "preliminary_vs_actual": {}}
    try:
        candidates = discover(client, funnel)
        # Deterministic, scorer-blind order: hash of address, not quality,
        # not fame, not "looks like a good example".
        queues = {label: sorted(
            (c for c in candidates.values() if c["preliminary_label"] == label),
            key=lambda c: hashlib.sha256((HASH_SEED + c["address"]).encode()).hexdigest())
            for label in QUOTAS}
        funnel["preliminary_counts"] = {k: len(v) for k, v in queues.items()}
        print("frame:", funnel, flush=True)

        rows, kept = [], {label: 0 for label in QUOTAS}
        rug_addresses = {r["address"] for r in DOCUMENTED_RUGS}
        order = ["dead", "surviving", "borderline"]
        while (any(kept[k] < QUOTAS[k] for k in QUOTAS)
               and any(queues.values())
               and funnel["candidates_verified"] < args.max_verify):
            progressed = False
            for label in order:
                if kept[label] >= QUOTAS[label] or not queues[label]:
                    continue
                cand = queues[label].pop(0)
                progressed = True
                if cand["address"] in rug_addresses:
                    continue
                funnel["candidates_verified"] += 1
                try:
                    fields, reject = verify(client, cand["address"])
                except CacheMiss:
                    funnel["candidates_verified"] -= 1
                    funnel["cache_misses_skipped"] = funnel.get("cache_misses_skipped", 0) + 1
                    continue
                if reject:
                    funnel["rejected"][reject] = funnel["rejected"].get(reject, 0) + 1
                    print(f"  reject {cand['address'][:8]}.. {reject}", flush=True)
                    continue
                actual = classify(fields["liquidity_usd_at_collection"],
                                  fields["volume_24h_at_collection"])
                key = f"{label}->{actual}"
                funnel["preliminary_vs_actual"][key] = \
                    funnel["preliminary_vs_actual"].get(key, 0) + 1
                if kept[actual] >= QUOTAS[actual]:
                    funnel["verified_but_quota_full"] += 1
                    continue
                kept[actual] += 1
                rows.append({
                    **fields,
                    "label": actual,
                    "objective_label": actual,
                    "tags": [],
                    "label_reason": label_reason(
                        actual, fields["liquidity_usd_at_collection"],
                        fields["volume_24h_at_collection"],
                        fields["age_days_at_collection"]),
                    "discovery": cand["discovery"],
                    "source": (f"{SOURCE_LABEL}: GET /networks/solana/tokens/"
                               f"{cand['address']} + /pools; discovered via "
                               + ", ".join(cand["discovery"])),
                })
                print(f"  keep {actual:10s} {fields['symbol']} "
                      f"liq=${fields['liquidity_usd_at_collection']:,.0f} "
                      f"vol24=${fields['volume_24h_at_collection']:,.0f} "
                      f"age={fields['age_days_at_collection']}d", flush=True)
            if not progressed:
                break

        for rug in DOCUMENTED_RUGS:
            try:
                fields, reject = verify(client, rug["address"])
            except CacheMiss:
                fields, reject = None, "not in cache (cache-only run; live run stopped on HTTP 429 before this case was verified)"
            if reject:
                print(f"  documented case {rug['address'][:8]}.. NOT included: {reject}",
                      flush=True)
                funnel.setdefault("documented_rugs_skipped", []).append(
                    {"address": rug["address"], "reason": reject})
                continue
            actual = classify(fields["liquidity_usd_at_collection"],
                              fields["volume_24h_at_collection"])
            rows.append({
                **fields,
                "label": "documented_rug",
                "objective_label": actual,
                "tags": ["documented_rug"],
                "label_reason": (
                    rug["case"] + " Objective rule on today's snapshot would say: "
                    + label_reason(actual, fields["liquidity_usd_at_collection"],
                                   fields["volume_24h_at_collection"],
                                   fields["age_days_at_collection"])),
                "discovery": ["public post-mortem (see source_url)"],
                "source_url": rug["source_url"],
                "address_source_url": rug["address_source_url"],
                "source": (f"{SOURCE_LABEL}: GET /networks/solana/tokens/"
                           f"{rug['address']} + /pools; case documented at "
                           f"{rug['source_url']}"),
            })
            print(f"  keep documented_rug {fields['symbol']} "
                  f"(objective today: {actual})", flush=True)
    except RateLimited as exc:
        print(str(exc), file=sys.stderr)
        return 2

    rank = {"dead": 0, "borderline": 1, "surviving": 2, "documented_rug": 3}
    rows.sort(key=lambda r: (rank[r["label"]], r["liquidity_usd_at_collection"]))
    # Stable, readable field order.
    fields_order = ["address", "symbol", "name", "label", "objective_label",
                    "tags", "label_reason", "pool_created_at",
                    "age_days_at_collection", "pool_count_returned",
                    "liquidity_usd_at_collection", "volume_24h_at_collection",
                    "price_usd", "fdv_usd", "collected_at", "discovery",
                    "source_url", "address_source_url", "source"]
    rows = [{k: r[k] for k in fields_order if k in r} for r in rows]

    (HERE / "dataset.json").write_text(json.dumps(rows, indent=2) + "\n")
    report = {
        "generated_at": now_iso(),
        "criteria_version": "v1 (see collect_dataset.py header and README.md)",
        "quotas": QUOTAS,
        "counts": {label: sum(1 for r in rows if r["label"] == label)
                   for label in rank},
        "funnel": funnel,
        "live_calls_this_run": client.live_calls,
        "cache_hits_this_run": client.cache_hits,
        "cache_only_this_run": args.cache_only,
        "note": ("Live figures move. Rerunning with an empty .cache/ rebuilds "
                 "the same frame and rules, not necessarily the same rows or "
                 "labels; dataset.json is the recorded snapshot."),
    }
    (HERE / "collection_report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
