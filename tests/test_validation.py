"""Offline tests for validation maths + batch fetch switches.

Synthetic numbers only; real results live in validation/results.json.
Run: python3 -m unittest discover -s tests
"""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "validation"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import run_validation as rv  # noqa: E402
from longtail_agent import coingecko, solana_rpc  # noqa: E402
from longtail_agent.http_client import RateLimited  # noqa: E402
from longtail_agent.scoring import score_token  # noqa: E402
from synthetic_fixtures import safe_token  # noqa: E402


class AucTests(unittest.TestCase):
    def test_perfect_chance_and_reversed(self):
        self.assertEqual(rv.auc([3, 4], [1, 2]), 1.0)
        self.assertEqual(rv.auc([1, 2], [1, 2]), 0.5)
        self.assertEqual(rv.auc([1], [2]), 0.0)
        self.assertIsNone(rv.auc([], [1]))

    def test_ties_count_half(self):
        # Pairs: (2,2)=.5 (2,1)=1 (0,2)=0 (0,1)=0  -> 1.5/4
        self.assertEqual(rv.auc([2, 0], [2, 1]), 0.375)


class StructuralRescoreTests(unittest.TestCase):
    def test_liquidity_and_volume_cannot_move_structural_score(self):
        snap = safe_token()
        before = rv.rescore(score_token(snap)["checks"], rv.STRUCTURAL)
        snap["total_reserve_usd"] = 900.0
        snap["volume_24h_usd"] = 3.0
        for pool in snap["pools"]:
            pool["reserve_usd"] = 300.0
            pool["volume_24h_usd"] = 1.0
        snap["ohlcv_daily"] = []
        self.assertEqual(rv.rescore(score_token(snap)["checks"], rv.STRUCTURAL), before)

    def test_unknown_checks_contribute_neither_side(self):
        snap = safe_token()
        snap["onchain"]["largest_accounts"] = []
        checks = score_token(snap)["checks"]
        self.assertIsNotNone(rv.rescore(checks, rv.STRUCTURAL))
        self.assertIsNone(rv.rescore(checks, ("holder_concentration",)))


class BatchSwitchTests(unittest.TestCase):
    def test_include_ohlcv_false_makes_no_ohlcv_request(self):
        calls = []

        def fake(url, **_kw):
            calls.append(url)
            if "/pools?" in url:
                return {"data": [{"attributes": {
                    "address": "POOL", "reserve_in_usd": "1000",
                    "volume_usd": {"h24": "10"}, "transactions": {"h24": {}}},
                    "relationships": {}}]}, 1797000000.0
            return {"data": {"attributes": {"symbol": "X"}}}, 1797000000.0

        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(coingecko, "request_json", fake):
            out = coingecko.fetch_market("ADDR", include_ohlcv=False)
        self.assertFalse(any("/ohlcv/" in u for u in calls))
        self.assertTrue(any("OHLCV not requested" in w for w in out["warnings"]))

    def test_largest_accounts_raises_rate_limited_for_batch_stop(self):
        def boom(url, **_kw):
            raise RateLimited(429, url)

        with mock.patch.object(solana_rpc, "request_json", boom):
            with self.assertRaises(RateLimited):
                solana_rpc.fetch_largest_accounts("ADDR", 1_000.0)


if __name__ == "__main__":
    unittest.main()
