"""SYNTHETIC fixtures for offline unit tests only.

Every token, address and number in this file is invented to exercise code
paths. Nothing here is a real token, a real measurement, or a result that may
be presented anywhere as one. Real-token evaluation lives in validation/.
"""

from __future__ import annotations

import copy
import math

FETCHED = "2026-12-11T04:00:00Z"
MARKET_LABEL = "GeckoTerminal (CoinGecko onchain data, public tier)"
ONCHAIN_LABEL = "Solana JSON-RPC (public endpoint)"


def _candles(closes, high_mult=1.05, first_high=None):
    rows = []
    start = 1_760_000_000
    for i, close in enumerate(closes):
        high = close * high_mult
        if i == 0 and first_high:
            high = first_high
        rows.append([start + i * 86400, close, high, close * 0.95, close, 100_000.0])
    return rows


def _base():
    return {
        "address": "SYNTHETIC1111111111111111111111111111111",
        "network": "solana",
        "name": "Synthetic Test Token",
        "symbol": "SYNTH",
        "price_usd": 0.20,
        "fdv_usd": 20_000_000.0,
        "market_cap_usd": 18_000_000.0,
        "total_reserve_usd": 2_500_000.0,
        "volume_24h_usd": 800_000.0,
        "price_change_pct": {"m5": 0.1, "h1": 0.5, "h6": -1.2, "h24": 2.0},
        # Public-tier shape: buys/sells summed across pools, uniques null at
        # token level (never summed); per-pool uniques live in pools[] below.
        "transactions_24h": {"buys": 4_800, "sells": 4_200, "buyers": None, "sellers": None},
        "pools": [
            {"address": "SYNTHPOOL1", "dex": "raydium", "name": "SYNTH / SOL",
             "reserve_usd": 1_375_000.0, "volume_24h_usd": 500_000.0,
             "created_at": "2025-01-15T00:00:00Z", "price_change_24h_pct": 2.0,
             "transactions_24h": {"buys": 2_800, "sells": 2_400, "buyers": 1_400, "sellers": 1_200}},
            {"address": "SYNTHPOOL2", "dex": "orca", "name": "SYNTH / USDC",
             "reserve_usd": 750_000.0, "volume_24h_usd": 200_000.0,
             "created_at": "2025-03-01T00:00:00Z", "price_change_24h_pct": 1.8,
             "transactions_24h": {"buys": 1_200, "sells": 1_100, "buyers": 700, "sellers": 600}},
            {"address": "SYNTHPOOL3", "dex": "meteora", "name": "SYNTH / SOL",
             "reserve_usd": 375_000.0, "volume_24h_usd": 100_000.0,
             "created_at": "2025-06-01T00:00:00Z", "price_change_24h_pct": 2.1,
             "transactions_24h": {"buys": 800, "sells": 700, "buyers": 450, "sellers": 400}},
        ],
        # Mild daily moves, last close ~26% below the window high.
        "ohlcv_daily": _candles(
            [0.20 * (1 + 0.05 * math.sin(i / 3.0)) for i in range(60)], first_high=0.28),
        "onchain": {
            "program": "spl-token", "decimals": 6, "supply": 100_000_000.0,
            "mint_authority": None, "freeze_authority": None,
            "mint_authority_verified": True, "freeze_authority_verified": True,
            "extensions": [], "transfer_fee_bps": None, "permanent_delegate": None,
            "largest_accounts": [
                {"address": f"SYNTHACCT{i}", "amount": p * 1_000_000.0, "pct_supply": p}
                for i, p in enumerate([35.0, 3.0, 2.0, 1.5, 1.2, 1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4])
            ],
            "holder_count": None,
        },
        "sources": {
            "market": {"label": MARKET_LABEL, "fetched_at": FETCHED},
            "onchain": {"label": ONCHAIN_LABEL, "fetched_at": FETCHED},
        },
        "warnings": [],
    }


def safe_token():
    """Synthetic well-behaved token: deep liquidity, revoked authorities."""
    return copy.deepcopy(_base())


def rug_shaped_token():
    """Synthetic worst case: live mint+freeze, $3k liquidity, hours old,
    concentrated supply, permanent delegate + hook + 10% transfer fee,
    volume many multiples of the pool from a handful of wallets."""
    snap = _base()
    snap.update(
        address="SYNTHETICRUG1111111111111111111111111111", name="Synthetic Rug Shape",
        symbol="SYNRUG", price_usd=0.002, fdv_usd=2_000_000.0, market_cap_usd=None,
        total_reserve_usd=3_000.0, volume_24h_usd=200_000.0,
        price_change_pct={"m5": -12.0, "h1": -40.0, "h6": -80.0, "h24": -90.0},
        transactions_24h={"buys": 850, "sells": 50, "buyers": 8, "sellers": 4},
        pools=[{"address": "SYNTHPOOLRUG", "dex": "raydium", "name": "SYNRUG / SOL",
                "reserve_usd": 3_000.0, "volume_24h_usd": 200_000.0,
                "created_at": "2026-12-11T01:00:00Z", "price_change_24h_pct": -90.0,
                "transactions_24h": {"buys": 850, "sells": 50, "buyers": 8, "sellers": 4}}],
        ohlcv_daily=_candles([0.05, 0.09, 0.03, 0.06, 0.015, 0.03, 0.008, 0.002],
                             high_mult=1.4, first_high=0.10),
    )
    snap["onchain"].update(
        program="token-2022",
        mint_authority="SYNTHMINTAUTH", freeze_authority="SYNTHFREEZEAUTH",
        extensions=["permanentDelegate", "transferHook", "transferFeeConfig"],
        transfer_fee_bps=1000, permanent_delegate="SYNTHDELEGATE",
        transfer_hook_program="SYNTHHOOKPROGRAM",
        largest_accounts=[
            {"address": f"SYNTHRUGACCT{i}", "amount": p * 1_000_000.0, "pct_supply": p}
            for i, p in enumerate([40.0, 18.0, 12.0, 8.0, 6.0, 4.0, 3.0, 2.0, 1.5, 1.0, 0.8, 0.5])
        ],
    )
    return copy.deepcopy(snap)


def empty_token():
    """Synthetic address-only snapshot: every data field missing."""
    return {
        "address": "SYNTHETICEMPTY11111111111111111111111111", "network": "solana",
        "name": None, "symbol": None, "price_usd": None, "fdv_usd": None,
        "market_cap_usd": None, "total_reserve_usd": None, "volume_24h_usd": None,
        "price_change_pct": {"m5": None, "h1": None, "h6": None, "h24": None},
        "transactions_24h": {"buys": None, "sells": None, "buyers": None, "sellers": None},
        "pools": [], "ohlcv_daily": [],
        "onchain": {"program": None, "decimals": None, "supply": None,
                    "mint_authority": None, "freeze_authority": None,
                    "mint_authority_verified": False, "freeze_authority_verified": False,
                    "extensions": [], "transfer_fee_bps": None, "permanent_delegate": None,
                    "largest_accounts": [], "holder_count": None},
        "sources": {"market": {"label": MARKET_LABEL, "fetched_at": FETCHED},
                    "onchain": {"label": ONCHAIN_LABEL, "fetched_at": FETCHED}},
        "warnings": ["synthetic fixture: nothing returned"],
    }
