#!/usr/bin/env python3
"""Score the recorded validation set and analyse the separation, honestly.

Standard library only. Read-only, no wallet, no key required.

    python3 validation/run_validation.py                 # collect + analyse
    python3 validation/run_validation.py --documented-rugs
    python3 validation/run_validation.py --analyze-only  # zero requests
    python3 validation/run_validation.py --delay 8       # be even politer

What this does, and the choices a reader should be able to audit:

* **Market figures are the recorded ones where the cache has them.** The
  token + pools payloads that ``collect_dataset.py`` fetched on 2026-12-11
  (``validation/.cache/``) are primed into the agent's disk cache, so the
  product's own parsers/aggregation score the same figures the labels were
  assigned from, instead of whatever the market did an hour later. One
  difference, disclosed per snapshot in ``provenance``: the collector
  requested pools with ``include_inactive_source=true&page=1`` where the
  product asks ``include=dex&page=1``; the payloads carry the same fields
  (dex relationship included), but an inactive-source pool the product
  might not have been shown can be present. Daily OHLCV and the Solana mint
  are fetched live by the product code. If ``COINGECKO_API_KEY`` is set,
  nothing is primed and market data is fetched live from CoinGecko instead.
* **Rate limits are a hard stop, per provider, with progress saved.** Live
  calls are spaced (default 6s/host via ``LONGTAIL_REQUEST_DELAY``). A
  GeckoTerminal 429 stops all further GeckoTerminal requests in the run
  (remaining tokens are assembled from cache with OHLCV unverified, or
  deferred if not cached); a Solana RPC 429 stops RPC. No endpoint
  hopping, no retry-into-a-429. Rerun later: ``validation/snapshots/``
  resumes where the run left off.
* **Phase order protects coverage.** Market + mint first for every token,
  ``getTokenLargestAccounts`` last: that method rate-limits far sooner
  than ``getAccountInfo`` on the public endpoint, and a concentration 429
  must not cost mint coverage. Within a phase tokens run in SHA-256-of-
  address order, not label order, so a 429 that truncates a phase does not
  systematically strip one class of a check.
* **No tuning.** The scorer is imported as shipped. Thresholds were fixed
  before this set was scored; observations about them belong in
  ``RESULTS.md`` as future work, not in a quiet weight change.

Analysis (``results.json``): score distribution and band confusion per
class; pairwise AUC (Mann-Whitney form, formula in ``auc()``) for the full
score, a structural-features-only rescore, and a liquidity-only baseline;
with and without the bridged-ZEC row; confidence / missing-check coverage;
and every token's figures so misses can be named, not averaged away.
``RESULTS.md`` is the written report on the recorded run; this script
regenerates ``results.json`` from the snapshots at any time.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from longtail_agent.agent import analyze  # noqa: E402
from longtail_agent.cache import DiskCache  # noqa: E402
from longtail_agent.coingecko import fetch_market  # noqa: E402
from longtail_agent.http_client import RateLimited  # noqa: E402
from longtail_agent.scoring import WEIGHTS, pool_tvl, score_token, total_liquidity  # noqa: E402
from longtail_agent.solana_rpc import fetch_largest_accounts  # noqa: E402
import collect_dataset  # noqa: E402  (criteria + documented cases, one source)

SNAPSHOTS = HERE / "snapshots"
GT_BASE = "https://api.geckoterminal.com/api/v2"
ZEC = "A7bdiYdS5GjqGFtxf17ppRHtDKPkkRqbKtR27dxvQXaS"  # bridged major, see README
# Structural = features that largely predate the outcome. Liquidity, volume,
# price history, buy/sell and pool concentration (a liquidity share) are out.
STRUCTURAL = ("pool_age", "holder_concentration", "mint_authority",
              "freeze_authority", "token_extensions")
STRUCTURAL_NO_AGE = tuple(c for c in STRUCTURAL if c != "pool_age")
CLASSES = ("dead", "borderline", "surviving")
BANDS = ("LOW", "MODERATE", "HIGH", "EXTREME", "INSUFFICIENT_DATA")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def hash_order(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: hashlib.sha256(r["address"].encode()).hexdigest())


# ---------------------------------------------------------------------------
# Collection
# ---------------------------------------------------------------------------

def prime_agent_cache(cache: DiskCache, addresses: list[str]) -> dict:
    """Seed the agent cache from the collector's recorded GT payloads.

    Returns {address: provenance}. Only exact token payloads and the
    collector's pools payload (query difference disclosed) are primed;
    OHLCV is never in that cache and is fetched live.
    """
    if os.environ.get("COINGECKO_API_KEY", "").strip():
        return {a: {"market_cache": "not primed (CoinGecko key set; live)"}
                for a in addresses}
    recorded = {}
    for path in (HERE / ".cache").glob("*.json"):
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
            recorded[rec["url"]] = rec
        except (OSError, ValueError, KeyError):
            continue
    cache.directory.mkdir(parents=True, exist_ok=True)
    provenance = {}
    for address in addresses:
        token_url = f"{GT_BASE}/networks/solana/tokens/{address}"
        pools_recorded = f"{token_url}/pools?page=1&include_inactive_source=true"
        pools_product = f"{token_url}/pools?include=dex&page=1"
        got = {}
        for name, recorded_url, product_url in (
                ("token", token_url, token_url),
                ("pools", pools_recorded, pools_product)):
            rec = recorded.get(recorded_url)
            if not rec:
                continue
            # Key format mirrors http_client.request_json: "GET <url> ".
            key = f"GET {product_url} "
            digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
            fetched = datetime.fromisoformat(
                rec["fetched_at"].replace("Z", "+00:00")).timestamp()
            (cache.directory / f"{digest}.json").write_text(json.dumps(
                {"fetched_at_epoch": fetched, "payload": rec["payload"]}),
                encoding="utf-8")
            got[name] = {"recorded_url": recorded_url, "fetched_at": rec["fetched_at"]}
        provenance[address] = {
            "market_cache": got or "nothing recorded; fetched live",
            "pools_query_note": ("collector used include_inactive_source=true&page=1; "
                                 "product asks include=dex&page=1"
                                 if "pools" in got else None),
        }
    return provenance


def snapshot_path(address: str) -> Path:
    return SNAPSHOTS / f"{address}.json"


def load_snapshot(address: str) -> dict | None:
    path = snapshot_path(address)
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return None
    return None


def save_snapshot(record: dict) -> None:
    SNAPSHOTS.mkdir(parents=True, exist_ok=True)
    path = snapshot_path(record["address"])
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=1), encoding="utf-8")
    tmp.replace(path)


def _is_gt_429(warnings: list[str]) -> bool:
    return any("429" in w and "Solana RPC" not in w for w in warnings)


def _is_rpc_429(warnings: list[str]) -> bool:
    return any("429" in w and ("Solana RPC" in w or "getEpochInfo" in w)
               for w in warnings)


def collect(rows: list[dict], cache: DiskCache, provenance: dict,
            state: dict, *, kind: str) -> None:
    """Market + mint for each row not already done. Mutates ``state`` stops."""
    for row in hash_order(rows):
        address = row["address"]
        existing = load_snapshot(address)
        if existing and (existing.get("phases") or {}).get("market_mint"):
            snap0 = existing["snapshot"]
            mint_ok = (snap0.get("onchain") or {}).get("mint_authority_verified")
            if mint_ok and snap0.get("ohlcv_daily"):
                continue
            if mint_ok and not state["geckoterminal_stopped"]:
                # Backfill OHLCV only: token/pools come from cache, so this
                # is one live GeckoTerminal call and no RPC call at all.
                market = fetch_market(address, cache=cache, include_ohlcv=True)
                warns = market.get("warnings") or []
                existing["phases"]["ohlcv_backfill"] = {
                    "at": now_iso(), "candles": len(market.get("ohlcv_daily") or []),
                    "geckoterminal_429": _is_gt_429(warns)}
                if market.get("ohlcv_daily"):
                    snap0["ohlcv_daily"] = market["ohlcv_daily"]
                    snap0.setdefault("sources", {})["market"] = \
                        (market.get("sources") or {}).get("market", snap0["sources"].get("market"))
                    snap0["warnings"] = [w for w in snap0.get("warnings") or []
                                         if "OHLCV not requested" not in w
                                         and "429 on OHLCV" not in w]
                save_snapshot(existing)
                if _is_gt_429(warns):
                    state["geckoterminal_stopped"] = {
                        "at": now_iso(), "on": address,
                        "warnings": [w for w in warns if "429" in w]}
                continue
            if mint_ok or state["solana_rpc_stopped"]:
                continue
            # Mint never verified (earlier RPC stop): fall through and redo.
        primed = provenance.get(address, {}).get("market_cache")
        fully_cached = isinstance(primed, dict) and "token" in primed and "pools" in primed
        if state["geckoterminal_stopped"] and not fully_cached:
            state["deferred"].append({"address": address,
                                      "reason": "GeckoTerminal 429 earlier this run; "
                                                "market not in recorded cache"})
            continue
        if state["solana_rpc_stopped"]:
            state["deferred"].append({"address": address,
                                      "reason": "Solana RPC 429 earlier this run"})
            continue
        ohlcv = not state["geckoterminal_stopped"]
        print(f"[{kind}] {row.get('symbol') or address[:8]} {address} "
              f"ohlcv={'live' if ohlcv else 'skipped (GT stopped)'}", flush=True)
        result = analyze(address, cache=cache, include_ohlcv=ohlcv,
                         include_largest=False)
        snap, warnings = result["snapshot"], result["snapshot"].get("warnings") or []
        record = {
            "address": address, "kind": kind,
            "dataset_row": row if kind == "dataset" else None,
            "documented_case": row if kind == "documented_rug" else None,
            "provenance": provenance.get(address),
            "phases": {"market_mint": {
                "at": now_iso(), "ohlcv_requested": ohlcv,
                "ohlcv_candles": len(snap.get("ohlcv_daily") or []),
                "geckoterminal_429": _is_gt_429(warnings),
                "solana_rpc_429": _is_rpc_429(warnings)}},
            "snapshot": snap,
        }
        save_snapshot(record)
        if _is_gt_429(warnings) and not state["geckoterminal_stopped"]:
            state["geckoterminal_stopped"] = {"at": now_iso(), "on": address,
                                              "warnings": [w for w in warnings if "429" in w]}
            print("  !! GeckoTerminal 429 - no further GeckoTerminal requests this run",
                  flush=True)
        if _is_rpc_429(warnings) and not state["solana_rpc_stopped"]:
            state["solana_rpc_stopped"] = {"at": now_iso(), "on": address,
                                           "warnings": [w for w in warnings if "429" in w]}
            print("  !! Solana RPC 429 - no further RPC requests this run", flush=True)


def collect_largest(addresses: list[str], cache: DiskCache, state: dict,
                    extra_delay: float) -> None:
    """getTokenLargestAccounts, last and slowly; first 429 ends the phase."""
    if state["solana_rpc_stopped"]:
        state["largest_phase"] = "not attempted (Solana RPC already 429-stopped)"
        return
    rows = [{"address": a} for a in addresses]
    attempted = 0
    for row in hash_order(rows):
        record = load_snapshot(row["address"])
        if not record or (record.get("phases") or {}).get("largest", {}).get("status") == "ok":
            continue
        onchain = record["snapshot"].get("onchain") or {}
        if not onchain.get("mint_authority_verified"):
            continue  # no verified mint/supply to attach concentration to
        if attempted:
            time.sleep(extra_delay)
        attempted += 1
        symbol = record["snapshot"].get("symbol") or row["address"][:8]
        print(f"[largest] {symbol} {row['address']}", flush=True)
        try:
            accounts, warnings = fetch_largest_accounts(
                row["address"], onchain.get("supply"), cache=cache)
        except RateLimited:
            record["phases"]["largest"] = {"status": "429_stopped_here", "at": now_iso()}
            record["snapshot"]["warnings"] = [
                w for w in record["snapshot"].get("warnings") or []
                if "not requested this run" not in w] + [
                "Solana RPC: HTTP 429 on getTokenLargestAccounts - hard stop; "
                "concentration unverified this run."]
            save_snapshot(record)
            state["solana_rpc_stopped"] = {"at": now_iso(), "on": row["address"],
                                           "method": "getTokenLargestAccounts"}
            state["largest_phase"] = (f"stopped on HTTP 429 at attempt {attempted} "
                                      f"({symbol}); no further RPC requests")
            print("  !! Solana RPC 429 on getTokenLargestAccounts - phase stopped",
                  flush=True)
            return
        onchain["largest_accounts"] = accounts
        record["snapshot"]["warnings"] = [
            w for w in record["snapshot"].get("warnings") or []
            if "getTokenLargestAccounts not requested" not in w] + warnings
        record["phases"]["largest"] = {"status": "ok" if accounts else "empty",
                                       "at": now_iso(), "accounts": len(accounts)}
        save_snapshot(record)
    state["largest_phase"] = f"completed ({attempted} attempts this run)"


# ---------------------------------------------------------------------------
# Analysis (stdlib; every formula stated)
# ---------------------------------------------------------------------------

def auc(higher: list[float], lower: list[float]) -> float | None:
    """P(random `higher` > random `lower`) + 0.5 * P(tie).

    The Mann-Whitney U form of AUC: U / (n_higher * n_lower), where U counts
    1 per correctly ordered pair and 0.5 per tie. 0.5 = no separation,
    1.0 = every `higher` value above every `lower` value. Pairs with a
    missing value are excluded by the caller and the counts reported.
    """
    if not higher or not lower:
        return None
    u = sum(1.0 if h > l else 0.5 if h == l else 0.0 for h in higher for l in lower)
    return round(u / (len(higher) * len(lower)), 4)


def rescore(checks: list[dict], ids: tuple) -> float | None:
    """Earned / scorable * 100 over a subset of checks, no hard caps.

    Caps are excluded on purpose: several encode liquidity, and a
    structural rescore that kept them would smuggle the label back in.
    A check with no data (status unknown) contributes neither side.
    """
    earned = scorable = 0.0
    for c in checks:
        if c["id"] in ids and c["status"] != "unknown":
            earned += c["points"]
            scorable += c["max_points"]
    return round(earned / scorable * 100, 2) if scorable else None


def describe(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    values = sorted(values)
    return {"n": len(values), "min": values[0], "max": values[-1],
            "median": statistics.median(values),
            "mean": round(statistics.fmean(values), 2),
            "values": values}


def token_result(record: dict) -> dict:
    snap = record["snapshot"]
    score = score_token(snap)
    checks = {c["id"]: c for c in score["checks"]}
    liq, derived = total_liquidity(snap)
    row = record.get("dataset_row") or {}
    onchain = snap.get("onchain") or {}
    # Reserve units (corrected 2026-12-11, see RESULTS.md "before/after"):
    # the scored figure is the token-side aggregate (CoinGecko docs:
    # total_reserve_in_usd is the requested token only); pool reserves are
    # both-sides TVL and are recorded here, never mixed into that figure.
    # The pre-correction run, which scored max(aggregate, pool TVL sum) and
    # reported this aggregate rescore as a sensitivity, is archived verbatim
    # in results_pre_reserve_semantics_fix.json.
    aggregate = snap.get("total_reserve_usd")
    tvl, _tvl_derived = pool_tvl(snap)
    pool_sum = sum(q["reserve_usd"] for q in snap.get("pools") or []
                   if q.get("reserve_usd") is not None)
    earned = sum(c["points"] for c in score["checks"] if c["status"] != "unknown")
    scorable = sum(c["max_points"] for c in score["checks"] if c["status"] != "unknown")
    out = {
        "address": record["address"], "kind": record["kind"],
        "symbol": snap.get("symbol") or row.get("symbol"),
        "name": snap.get("name") or row.get("name"),
        "label": row.get("label") or "documented_rug",
        "score": score["score"], "band": score["band"],
        "confidence": score["confidence"], "hard_flags": score["hard_flags"],
        "structural_score": rescore(score["checks"], STRUCTURAL),
        "structural_no_age_score": rescore(score["checks"], STRUCTURAL_NO_AGE),
        "liquidity_scored_usd": liq, "liquidity_derived_from_pools": derived,
        "liquidity_token_endpoint_usd": snap.get("total_reserve_usd"),
        "volume_24h_usd": snap.get("volume_24h_usd"),
        "fdv_usd": snap.get("fdv_usd"),
        "pool_count": len(snap.get("pools") or []),
        "ohlcv_candles": len(snap.get("ohlcv_daily") or []),
        "program": onchain.get("program"),
        "mint_authority_live": (bool(onchain.get("mint_authority"))
                                if onchain.get("mint_authority_verified") else None),
        "freeze_authority_live": (bool(onchain.get("freeze_authority"))
                                  if onchain.get("freeze_authority_verified") else None),
        "extensions": onchain.get("extensions") or [],
        "largest_accounts": len(onchain.get("largest_accounts") or []),
        "reserve_pool_sum_over_aggregate": (round(pool_sum / aggregate, 3)
                                            if aggregate and pool_sum else None),
        "pools_zero_trades_24h": sum(
            1 for q in snap.get("pools") or []
            if not ((q.get("transactions_24h") or {}).get("buys") or 0)
            + ((q.get("transactions_24h") or {}).get("sells") or 0)),
        "wash_heuristic_scored": checks["volume_sanity"]["max_points"] == 10.0,
        "pool_tvl_usd": tvl,
        "checks": {cid: {"points": c["points"], "max_points": c["max_points"],
                         "status": c["status"], "evidence_en": c["evidence_en"]}
                   for cid, c in checks.items()},
        "unknown_checks": [cid for cid, c in checks.items() if c["status"] == "unknown"],
        "warnings": snap.get("warnings") or [],
        "phases": record.get("phases"),
        "sources": snap.get("sources"),
        "dataset": {k: row.get(k) for k in
                    ("label_reason", "age_days_at_collection",
                     "liquidity_usd_at_collection", "volume_24h_at_collection",
                     "collected_at")} if row else None,
        "documented_case": record.get("documented_case"),
        # Arithmetic bound, not a prediction: raw score if the missing
        # holder check (13 pts) had scored 0 vs full, before hard caps.
        "holder_missing_raw_bounds": (
            [round(earned / (scorable + WEIGHTS["holder_concentration"]) * 100, 1),
             round((earned + WEIGHTS["holder_concentration"])
                   / (scorable + WEIGHTS["holder_concentration"]) * 100, 1)]
            if checks["holder_concentration"]["status"] == "unknown" and scorable
            else None),
    }
    if record["kind"] == "documented_rug" and liq is not None \
            and snap.get("volume_24h_usd") is not None:
        out["objective_label_token_endpoint"] = collect_dataset.classify(
            snap.get("total_reserve_usd") or liq, snap["volume_24h_usd"])
    return out


def pairwise(tokens: list[dict], key: str) -> dict:
    def vals(*labels):
        return [t[key] for t in tokens if t["label"] in labels and t[key] is not None]
    return {
        "surviving_vs_dead": auc(vals("surviving"), vals("dead")),
        "borderline_vs_dead": auc(vals("borderline"), vals("dead")),
        "surviving_vs_borderline": auc(vals("surviving"), vals("borderline")),
        "non_dead_vs_dead": auc(vals("borderline", "surviving"), vals("dead")),
        "surviving_vs_non_surviving": auc(vals("surviving"), vals("dead", "borderline")),
        "n": {c: len(vals(c)) for c in CLASSES},
    }


def analyse(dataset: list[dict], state: dict | None) -> dict:
    records, missing = [], []
    for row in dataset:
        record = load_snapshot(row["address"])
        (records if record else missing).append(record or row["address"])
    tokens = [token_result(r) for r in records]
    rugs = [token_result(r) for case in collect_dataset.DOCUMENTED_RUGS
            if (r := load_snapshot(case["address"]))]
    no_zec = [t for t in tokens if t["address"] != ZEC]
    metrics = {"full_score": "score", "structural_only": "structural_score",
               "structural_no_age": "structural_no_age_score",
               "liquidity_only_token_endpoint": "liquidity_token_endpoint_usd",
               "liquidity_only_scored": "liquidity_scored_usd",
               "liquidity_only_pool_tvl": "pool_tvl_usd",
               "volume_only": "volume_24h_usd"}
    result = {
        "generated_at": now_iso(),
        "dataset_n": len(dataset), "snapshots_n": len(tokens),
        "scored_n": sum(1 for t in tokens if t["score"] is not None),
        "missing_snapshots": missing,
        "class_counts": {c: sum(1 for t in tokens if t["label"] == c) for c in CLASSES},
        "run_state": state,
        "score_distribution": {c: describe([t["score"] for t in tokens
                                            if t["label"] == c and t["score"] is not None])
                               for c in CLASSES},
        "score_distribution_without_zec": {
            c: describe([t["score"] for t in no_zec
                         if t["label"] == c and t["score"] is not None]) for c in CLASSES},
        "structural_distribution": {
            c: describe([t["structural_score"] for t in tokens
                         if t["label"] == c and t["structural_score"] is not None])
            for c in CLASSES},
        "band_confusion": {c: {b: sum(1 for t in tokens
                                      if t["label"] == c and t["band"] == b) for b in BANDS}
                           for c in CLASSES},
        "auc": {name: pairwise(tokens, key) for name, key in metrics.items()},
        "auc_without_zec": {name: pairwise(no_zec, key) for name, key in metrics.items()},
        "coverage": {
            "unknown_check_counts": {cid: sum(1 for t in tokens
                                              if cid in t["unknown_checks"])
                                     for cid in WEIGHTS},
            "confidence": describe([t["confidence"] for t in tokens]),
            "confidence_by_class": {c: describe([t["confidence"] for t in tokens
                                                if t["label"] == c]) for c in CLASSES},
            "ohlcv_candles_zero": sum(1 for t in tokens if not t["ohlcv_candles"]),
            "holder_concentration_verified": sum(
                1 for t in tokens if "holder_concentration" not in t["unknown_checks"]),
            "authorities_verified": sum(1 for t in tokens
                                        if t["mint_authority_live"] is not None),
        },
        "structural_facts_by_class": {c: {
            "n": sum(1 for t in tokens if t["label"] == c),
            "mint_live": sum(1 for t in tokens if t["label"] == c and t["mint_authority_live"]),
            "freeze_live": sum(1 for t in tokens if t["label"] == c and t["freeze_authority_live"]),
            "token_2022": sum(1 for t in tokens if t["label"] == c and t["program"] == "token-2022"),
            "with_extensions": sum(1 for t in tokens if t["label"] == c and t["extensions"]),
        } for c in CLASSES},
        "reserve_semantics": {
            "scored_figure": "token-side aggregate (total_reserve_in_usd); "
                             "derived half-of-TVL only if missing",
            "derived_fallback_n": sum(1 for t in tokens
                                      if t["liquidity_derived_from_pools"]),
            "ratio_pool_tvl_over_aggregate": describe(
                [t["reserve_pool_sum_over_aggregate"] for t in tokens
                 if t["reserve_pool_sum_over_aggregate"] is not None]),
            "single_pool_tokens": [
                {"symbol": t["symbol"], "label": t["label"],
                 "ratio": t["reserve_pool_sum_over_aggregate"]}
                for t in tokens if t["pool_count"] == 1],
            "wash_heuristic_scored_n": sum(1 for t in tokens
                                           if t["wash_heuristic_scored"]),
            "wash_scored_by_class": {c: sum(1 for t in tokens if t["label"] == c
                                            and t["wash_heuristic_scored"])
                                     for c in CLASSES},
        },
        "tokens": sorted(tokens, key=lambda t: (CLASSES.index(t["label"]),
                                                -(t["score"] or -1))),
        "documented_rugs": rugs,
    }
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--delay", type=float, default=6.0,
                    help="minimum seconds between live calls to one host (default 6)")
    ap.add_argument("--largest-delay", type=float, default=10.0,
                    help="extra seconds between getTokenLargestAccounts attempts")
    ap.add_argument("--documented-rugs", action="store_true",
                    help="also try LIBRA/HAWK, only if no provider has 429-stopped")
    ap.add_argument("--analyze-only", "--offline", action="store_true",
                    help="zero requests; rebuild results.json from snapshots/")
    args = ap.parse_args()
    os.environ["LONGTAIL_REQUEST_DELAY"] = str(args.delay)
    dataset = json.loads((HERE / "dataset.json").read_text(encoding="utf-8"))
    state = None
    if not args.analyze_only:
        cache = DiskCache(HERE / ".cache" / "agent", ttl=30 * 86400)
        rug_rows = collect_dataset.DOCUMENTED_RUGS if args.documented_rugs else []
        provenance = prime_agent_cache(
            cache, [r["address"] for r in dataset + rug_rows])
        state = {"started_at": now_iso(), "delay_s_per_host": args.delay,
                 "largest_extra_delay_s": args.largest_delay,
                 "geckoterminal_stopped": None, "solana_rpc_stopped": None,
                 "deferred": [], "largest_phase": None,
                 "documented_rugs_requested": bool(args.documented_rugs)}
        collect(dataset, cache, provenance, state, kind="dataset")
        if rug_rows and not state["geckoterminal_stopped"] \
                and not state["solana_rpc_stopped"]:
            collect(rug_rows, cache, provenance, state, kind="documented_rug")
        elif rug_rows:
            state["documented_rugs"] = "skipped: a provider 429-stopped on the main set"
        collect_largest([r["address"] for r in dataset + rug_rows], cache, state,
                        args.largest_delay)
        state["finished_at"] = now_iso()
        (HERE / "run_state.json").write_text(json.dumps(state, indent=1),
                                             encoding="utf-8")
    elif (HERE / "run_state.json").exists():
        state = json.loads((HERE / "run_state.json").read_text(encoding="utf-8"))
    results = analyse(dataset, state)
    (HERE / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(json.dumps({k: results[k] for k in
                      ("dataset_n", "snapshots_n", "scored_n", "class_counts",
                       "band_confusion", "coverage")}, indent=1))
    print("AUC:", json.dumps(results["auc"], indent=1))
    print(f"documented rugs scored: {len(results['documented_rugs'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
