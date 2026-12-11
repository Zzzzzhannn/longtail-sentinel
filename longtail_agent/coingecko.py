"""Market data: CoinGecko onchain DEX data (the core of this product).

Two tiers, same resource model, honestly labelled in ``sources``:

1. ``COINGECKO_API_KEY`` set -> CoinGecko API onchain endpoints.
   Hosts/headers/paths verified against docs.coingecko.com on 2026-12-11:
   demo  = https://api.coingecko.com/api/v3/onchain     + ``x-cg-demo-api-key``
   paid  = https://pro-api.coingecko.com/api/v3/onchain + ``x-cg-pro-api-key``
   (``COINGECKO_API_PLAN`` in {demo, basic, analyst, pro, enterprise};
   anything other than "demo" uses the pro host/header.)
   Endpoints: /networks/solana/tokens/{address},
   /networks/solana/tokens/{address}/pools,
   /networks/solana/pools/{pool}/ohlcv/day.
   NOTE: we did not have a CoinGecko key while building this; the hackathon
   Analyst key arrived 2026-12-11. This path is code-correct per the docs
   and shares the parser live-tested against GeckoTerminal (the same
   onchain dataset and JSON:API shape); see README for the keyed-path
   live smoke-test status.
2. No key -> GeckoTerminal public API (CoinGecko's onchain dataset),
   https://api.geckoterminal.com/api/v2, live-tested.

Missing data stays ``None`` with a warning.  Nothing is estimated, except
two clearly-labelled aggregations of returned pools (see warnings):
24h buys/sells are summed across returned pools, and price-change
percentages come from the deepest pool because the token endpoint does not
carry them in the public tier.  Unique buyers/sellers are NOT summed across
pools (that would double-count people), so they stay None at token level
unless the API itself returns them.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from urllib.parse import quote

from .cache import DiskCache
from .http_client import HttpError, RateLimited, TransportError, request_json

NETWORK = "solana"
_PERIODS = ("m5", "h1", "h6", "h24")


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _f(value):
    try:
        return float(value) if value is not None and value != "" else None
    except (TypeError, ValueError):
        return None


def _i(value):
    try:
        return int(value) if value is not None and value != "" else None
    except (TypeError, ValueError):
        return None


def _config():
    key = os.environ.get("COINGECKO_API_KEY", "").strip()
    if not key:
        return ("https://api.geckoterminal.com/api/v2", {},
                "GeckoTerminal (CoinGecko onchain data, public tier)")
    plan = os.environ.get("COINGECKO_API_PLAN", "demo").strip().lower()
    if plan == "demo":
        return ("https://api.coingecko.com/api/v3/onchain",
                {"x-cg-demo-api-key": key}, "CoinGecko API onchain (demo plan)")
    return ("https://pro-api.coingecko.com/api/v3/onchain",
            {"x-cg-pro-api-key": key}, f"CoinGecko API onchain ({plan} plan)")


def _empty_tx():
    return {"buys": None, "sells": None, "buyers": None, "sellers": None}


def _tx(raw):
    raw = raw or {}
    return {k: _i(raw.get(k)) for k in ("buys", "sells", "buyers", "sellers")}


def parse_pool(item: dict, address: str) -> dict:
    """One JSON:API pool -> schema pool. Keeps a private _side for OHLCV."""
    a = item.get("attributes") or {}
    rel = item.get("relationships") or {}

    def rel_id(name):
        return ((rel.get(name) or {}).get("data") or {}).get("id")

    base_id, quote_id = rel_id("base_token") or "", rel_id("quote_token") or ""
    side = "base" if base_id.endswith(address) else "quote" if quote_id.endswith(address) else None
    # price_change_percentage describes the BASE token in USD. If our token
    # is the quote side it does not describe our token at all, and there is
    # no honest arithmetic to recover it from this payload -> None.
    changes = a.get("price_change_percentage") or {}
    return {
        "address": a.get("address"),
        "dex": rel_id("dex"),
        "name": a.get("name"),
        "reserve_usd": _f(a.get("reserve_in_usd")),
        "volume_24h_usd": _f((a.get("volume_usd") or {}).get("h24")),
        "created_at": a.get("pool_created_at"),
        "price_change_24h_pct": _f(changes.get("h24")) if side == "base" else None,
        "transactions_24h": _tx((a.get("transactions") or {}).get("h24")),
        "_side": side,
        "_price_change_pct": {p: (_f(changes.get(p)) if side == "base" else None)
                              for p in _PERIODS},
    }


def parse_token(payload: dict) -> dict:
    a = ((payload or {}).get("data") or {}).get("attributes") or {}
    holders = a.get("holders") if isinstance(a.get("holders"), dict) else {}
    holder_count = _i(holders.get("count")) if holders else _i(a.get("holders_count"))
    tx = (a.get("transactions") or {}).get("h24") if isinstance(a.get("transactions"), dict) else None
    changes = a.get("price_change_percentage") or {}
    return {
        "name": a.get("name"), "symbol": a.get("symbol"),
        "price_usd": _f(a.get("price_usd")), "fdv_usd": _f(a.get("fdv_usd")),
        "market_cap_usd": _f(a.get("market_cap_usd")),
        "total_reserve_usd": _f(a.get("total_reserve_in_usd")),
        "volume_24h_usd": _f((a.get("volume_usd") or {}).get("h24")),
        "holder_count": holder_count,  # only if the tier actually returns it
        "_transactions_24h": _tx(tx) if tx else None,
        "_price_change_pct": ({p: _f(changes.get(p)) for p in _PERIODS}
                              if changes else None),
        "coingecko_coin_id": a.get("coingecko_coin_id"),
    }


def parse_ohlcv(payload: dict) -> list:
    rows = (((payload or {}).get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []
    clean = []
    for row in rows:
        if isinstance(row, (list, tuple)) and len(row) >= 6:
            ts, vals = _i(row[0]), [_f(v) for v in row[1:6]]
            if ts is not None and all(v is not None for v in vals):
                clean.append([ts, *vals])
    return sorted(clean)  # oldest first, whatever order the API used


def fetch_market(address: str, *, cache: DiskCache | None = None,
                 ohlcv_limit: int = 90, include_ohlcv: bool = True) -> dict:
    """Market part of TokenSnapshot (docs/SPEC.md). Never raises for API faults.

    ``include_ohlcv=False`` makes no OHLCV request at all (batch callers
    that have already hit a 429, or that only need the current market);
    the omission is recorded in ``warnings``, never silently filled.
    """
    base, headers, label = _config()
    warnings: list[str] = []
    fetched = None
    result = {
        "address": address, "network": NETWORK, "name": None, "symbol": None,
        "price_usd": None, "fdv_usd": None, "market_cap_usd": None,
        "total_reserve_usd": None, "volume_24h_usd": None,
        "price_change_pct": {p: None for p in _PERIODS},
        "transactions_24h": _empty_tx(), "pools": [], "ohlcv_daily": [],
        "holder_count": None, "coingecko_coin_id": None,
        "sources": {}, "warnings": warnings,
    }
    addr = quote(address, safe="")

    def get(path):
        nonlocal fetched
        payload, when = request_json(f"{base}{path}", headers=headers, cache=cache)
        fetched = when if fetched is None else max(fetched, when)
        return payload

    token = {}
    try:
        token = parse_token(get(f"/networks/{NETWORK}/tokens/{addr}"))
    except RateLimited:
        warnings.append(f"{label}: HTTP 429 rate limit - stopped, no further "
                        "market calls this run. Try again later or set a CoinGecko key.")
        result["sources"]["market"] = {"label": label, "fetched_at": None}
        return result
    except HttpError as exc:
        warnings.append(f"{label}: token endpoint HTTP {exc.status}"
                        + (" (token not indexed / no pool?)" if exc.status == 404 else ""))
    except TransportError as exc:
        warnings.append(f"{label}: token endpoint unreachable ({exc})")
    for k in ("name", "symbol", "price_usd", "fdv_usd", "market_cap_usd",
              "total_reserve_usd", "volume_24h_usd", "holder_count", "coingecko_coin_id"):
        result[k] = token.get(k)

    pools: list[dict] = []
    try:
        payload = get(f"/networks/{NETWORK}/tokens/{addr}/pools?include=dex&page=1")
        pools = [parse_pool(p, address) for p in payload.get("data") or []]
        pools = [p for p in pools if p["address"]]
        pools.sort(key=lambda p: p["reserve_usd"] or 0.0, reverse=True)
        if len(pools) >= 20:
            warnings.append("Only the first page of pools (20) was fetched; "
                            "the token-endpoint aggregate (token-side, the scored "
                            "figure) covers all pools; pool TVL sums below cover "
                            "this page only.")
    except RateLimited:
        warnings.append(f"{label}: HTTP 429 on pools - stopped market calls this run.")
        result["sources"]["market"] = {"label": label,
                                       "fetched_at": _iso(fetched) if fetched else None}
        return result
    except (HttpError, TransportError) as exc:
        warnings.append(f"{label}: pools unavailable ({exc})")

    if pools:
        # Different units, not an inconsistency (docs checked 2026-12-11,
        # see scoring.liquidity_figures): total_reserve_in_usd is the
        # requested token only across all pools; a pool's reserve_in_usd is
        # both sides (TVL), so the aggregate is routinely smaller than the
        # deepest pool (PINO, CASH). Both kept verbatim; no warning, because
        # nothing is wrong -- the memo labels each unit where it is shown.
        if token.get("_price_change_pct"):
            result["price_change_pct"] = token["_price_change_pct"]
        elif any(v is not None for v in pools[0]["_price_change_pct"].values()):
            result["price_change_pct"] = pools[0]["_price_change_pct"]
            warnings.append("price_change_pct is from the deepest pool "
                            f"({pools[0]['name'] or pools[0]['address']}), the token "
                            "endpoint does not carry it in this tier.")
        if token.get("_transactions_24h"):
            result["transactions_24h"] = token["_transactions_24h"]
        else:
            for side in ("buys", "sells"):
                vals = [p["transactions_24h"][side] for p in pools
                        if p["transactions_24h"][side] is not None]
                result["transactions_24h"][side] = sum(vals) if vals else None
            warnings.append("transactions_24h buys/sells are summed across the "
                            f"{len(pools)} returned pools; unique buyers/sellers are "
                            "left null at token level (summing would double-count) - "
                            "per-pool buyers/sellers are in pools[].")
        top = pools[0]
        if not include_ohlcv:
            warnings.append("Daily OHLCV not requested this run; drawdown and "
                            "volatility are unverified.")
        else:
            try:
                side = top["_side"] or "base"
                result["ohlcv_daily"] = parse_ohlcv(get(
                    f"/networks/{NETWORK}/pools/{quote(top['address'], safe='')}"
                    f"/ohlcv/day?aggregate=1&limit={int(ohlcv_limit)}&currency=usd&token={side}"))
                if not result["ohlcv_daily"]:
                    warnings.append("OHLCV endpoint returned no daily candles for the top pool.")
            except RateLimited:
                warnings.append(f"{label}: HTTP 429 on OHLCV - stopped market calls this run.")
            except (HttpError, TransportError) as exc:
                warnings.append(f"{label}: daily OHLCV unavailable ({exc})")
    else:
        warnings.append("No pools returned: liquidity, pool age and OHLCV cannot be verified.")

    if result["holder_count"] is None:
        warnings.append("Holder count not provided by this API tier (left null, not estimated).")
    for p in pools:
        p.pop("_side", None)
        p.pop("_price_change_pct", None)
    result["pools"] = pools
    result["sources"]["market"] = {"label": label,
                                   "fetched_at": _iso(fetched) if fetched else None}
    return result
