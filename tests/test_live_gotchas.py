"""Regression tests for two inconsistencies verified live on 2026-12-11.

The snapshots here are SYNTHETIC (see synthetic_fixtures.py) reshaped to the
*shape* of what the live APIs returned; the observed live figures are named
in docs/METHODOLOGY.md, not presented as results here.

1. CoinGecko/GeckoTerminal token-level ``total_reserve_in_usd`` (the
   requested token only, per CoinGecko's docs) is routinely smaller than
   the deepest single pool's both-sides TVL (seen on PINO and CASH).
   Different units: the aggregate is scored, TVL is displayed, and no
   ratio mixes them. An earlier max() of the two was the bug.
2. A Token-2022 ``transferHook`` extension can be present with
   ``programId`` null (seen on CASH): present is not active.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from longtail_agent.scoring import (liquidity_figures, pool_tvl,  # noqa: E402
                                      score_token, total_liquidity)
from synthetic_fixtures import safe_token  # noqa: E402


def check(result, cid):
    return next(c for c in result["checks"] if c["id"] == cid)


def understated_aggregate():
    """Synthetic PINO shape: $55,930 token-side, $120,000 pool TVL, top $93,420."""
    snap = safe_token()
    snap["total_reserve_usd"] = 55_930.0
    snap["pools"] = [dict(snap["pools"][0], reserve_usd=93_420.0),
                     dict(snap["pools"][1], reserve_usd=26_580.0)]
    return snap


class ReserveSemanticsTests(unittest.TestCase):
    def test_aggregate_is_scored_even_when_pool_tvl_is_larger(self):
        snap = understated_aggregate()   # $55,930 token-side, $120k pool TVL
        self.assertEqual(liquidity_figures(snap), (55_930.0, 120_000.0))
        self.assertEqual(total_liquidity(snap), (55_930.0, False))
        self.assertEqual(pool_tvl(snap), (120_000.0, False))

    def test_evidence_names_both_units_and_the_deepest_pool(self):
        c = check(score_token(understated_aggregate()), "liquidity_depth")
        self.assertIn("$55,930", c["evidence_en"])    # scored, token-side
        self.assertIn("$120,000", c["evidence_en"])   # TVL, not hidden
        self.assertIn("$93,420", c["evidence_en"])    # deepest pool
        self.assertIn("token only", c["evidence_en"])
        self.assertIn("not scored", c["evidence_en"])
        self.assertNotIn("indexing inconsistency", c["evidence_en"])
        self.assertIn("$55.930", c["evidence_id"])
        self.assertIn("$120.000", c["evidence_id"])
        self.assertIn("$93.420", c["evidence_id"])

    def test_pool_concentration_is_pool_tvl_among_itself(self):
        # 93,420 / 55,930 would be 167% across units; 93,420/120,000 is 77.8%.
        c = check(score_token(understated_aggregate()), "pool_concentration")
        self.assertIn("77.8%", c["evidence_en"])
        self.assertNotIn("167", c["evidence_en"])
        snap = safe_token()
        snap["total_reserve_usd"] = 4_000_000.0   # aggregate covers off-page pools
        c = check(score_token(snap), "pool_concentration")
        self.assertIn("55.0%", c["evidence_en"])  # 1.375M / 2.5M returned TVL,
        self.assertIn("first page", c["evidence_en"])  # not diluted by the aggregate

    def test_missing_aggregate_falls_back_to_half_tvl_derived(self):
        snap = understated_aggregate()
        snap["total_reserve_usd"] = None
        self.assertEqual(total_liquidity(snap), (60_000.0, True))  # one-sided unit
        c = check(score_token(snap), "liquidity_depth")
        self.assertIn("derived", c["evidence_en"])
        self.assertIn("$120,000", c["evidence_en"])

    def test_thin_token_side_caps_even_with_stranded_pool_tvl(self):
        # The validation shape (HOLO-like): big stranded TVL, thin token side.
        snap = understated_aggregate()
        snap["total_reserve_usd"] = 4_000.0
        r = score_token(snap)
        self.assertIn("liquidity_below_5k", r["hard_flags"])

    def test_turnover_uses_pool_tvl_not_token_side(self):
        # CASH shape: $7.17M volume, $436k token-side (16.4x -- would fire the
        # extreme-churn cap across units), $2.78M pool TVL (2.6x, just busy).
        snap = safe_token()
        snap["total_reserve_usd"] = 436_139.0
        snap["volume_24h_usd"] = 7_174_144.0
        snap["pools"] = [dict(snap["pools"][0], reserve_usd=2_671_759.0,
                              volume_24h_usd=3_636_697.0),
                         dict(snap["pools"][1], reserve_usd=103_629.0)]
        r = score_token(snap)
        self.assertNotIn("turnover_extreme", r["hard_flags"])
        c = check(r, "volume_sanity")
        self.assertIn("pool TVL", c["evidence_en"])
        self.assertIn("$2,775,388", c["evidence_en"])

    def test_no_pools_turnover_tvl_is_derived_and_labelled(self):
        snap = safe_token()
        snap["pools"] = []
        self.assertEqual(pool_tvl(snap), (5_000_000.0, True))
        self.assertIn("derived pool TVL",
                      check(score_token(snap), "volume_sanity")["evidence_en"])

class TransferHookTests(unittest.TestCase):
    def hook_token(self, **onchain):
        snap = safe_token()
        snap["onchain"].update(program="token-2022", extensions=["transferHook"], **onchain)
        return snap

    def test_active_hook_is_hard_capped(self):
        r = score_token(self.hook_token(transfer_hook_program="SYNTHHOOKPROGRAM"))
        self.assertIn("transfer_hook", r["hard_flags"])
        self.assertLessEqual(r["score"], 49)
        c = check(r, "token_extensions")
        self.assertEqual(c["points"], 4.0)           # 10 - 6
        self.assertIn("ACTIVE", c["evidence_en"])
        self.assertIn("SYNTHHOOKPROGRAM", c["evidence_en"])

    def test_present_but_null_program_is_warning_not_cap(self):
        r = score_token(self.hook_token(
            transfer_hook_program=None,
            extension_details={"transferHook": {"authority": "SYNTHHOOKAUTH",
                                                "programId": None}}))
        self.assertNotIn("transfer_hook", r["hard_flags"])
        c = check(r, "token_extensions")
        self.assertEqual(c["points"], 8.0)           # 10 - 2, not 10 - 6
        self.assertIn("no hook program is set", c["evidence_en"])
        self.assertIn("SYNTHHOOKAUTH", c["evidence_en"])   # who could set one
        self.assertIn("could set one later", c["evidence_en"])
        self.assertIn("SYNTHHOOKAUTH", c["evidence_id"])

    def test_unset_hook_without_authority_costs_less(self):
        r = score_token(self.hook_token(
            transfer_hook_program=None,
            extension_details={"transferHook": {"authority": None, "programId": None}}))
        self.assertNotIn("transfer_hook", r["hard_flags"])
        self.assertEqual(check(r, "token_extensions")["points"], 9.5)

    def test_snapshot_without_program_id_is_unverified_not_assumed(self):
        r = score_token(self.hook_token())           # key absent entirely
        self.assertNotIn("transfer_hook", r["hard_flags"])
        c = check(r, "token_extensions")
        self.assertEqual(c["points"], 7.0)
        self.assertIn("unverified", c["evidence_en"])

    def test_pool_age_is_phrased_as_indexed(self):
        c = check(score_token(safe_token()), "pool_age")
        self.assertIn("as indexed by CoinGecko/GeckoTerminal", c["evidence_en"])
        self.assertIn("re-indexed", c["evidence_en"])


if __name__ == "__main__":
    unittest.main()
