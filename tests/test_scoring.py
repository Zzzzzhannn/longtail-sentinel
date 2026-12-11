"""Offline scoring tests on SYNTHETIC fixtures (see synthetic_fixtures.py).

Run: python3 -m unittest discover -s tests   (or pytest)
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from longtail_agent.scoring import HARD_FLAGS, WEIGHTS, score_token  # noqa: E402
from synthetic_fixtures import empty_token, rug_shaped_token, safe_token  # noqa: E402

CHECK_KEYS = {"id", "label_en", "label_id", "points", "max_points", "status",
              "evidence_en", "evidence_id", "source"}


def check(result, cid):
    return next(c for c in result["checks"] if c["id"] == cid)


class SchemaTests(unittest.TestCase):
    def test_output_schema_exactly_as_spec(self):
        r = score_token(safe_token())
        self.assertEqual(set(r), {"score", "band", "confidence", "checks",
                                  "hard_flags", "unverified"})
        self.assertEqual([c["id"] for c in r["checks"]], list(WEIGHTS))
        for c in r["checks"]:
            self.assertEqual(set(c), CHECK_KEYS, c["id"])
            self.assertIn(c["status"], ("pass", "warn", "fail", "unknown"))
            self.assertTrue(c["evidence_en"] and c["evidence_id"] and c["source"])
            self.assertGreater(c["max_points"], 0)  # UI can always divide
            self.assertLessEqual(c["points"], c["max_points"] + 1e-9)
        self.assertEqual(sum(WEIGHTS.values()), 100.0)

    def test_deterministic(self):
        self.assertEqual(score_token(safe_token()), score_token(safe_token()))


class BandTests(unittest.TestCase):
    def test_safe_token_scores_low_risk(self):
        r = score_token(safe_token())
        self.assertEqual(r["band"], "LOW", r)
        self.assertGreaterEqual(r["score"], 80)
        self.assertEqual(r["hard_flags"], [])
        self.assertGreater(r["confidence"], 0.9)

    def test_rug_shaped_token_is_extreme(self):
        r = score_token(rug_shaped_token())
        self.assertEqual(r["band"], "EXTREME", r)
        self.assertLessEqual(r["score"], 24)
        for flag in ("permanent_delegate", "transfer_hook", "live_mint_thin_liquidity",
                     "liquidity_below_5k", "pool_under_6h", "turnover_extreme"):
            self.assertIn(flag, r["hard_flags"])
        self.assertEqual(check(r, "mint_authority")["status"], "fail")
        self.assertEqual(check(r, "token_extensions")["points"], 0.0)

    def test_empty_token_is_insufficient_not_zero(self):
        r = score_token(empty_token())
        self.assertEqual(r["band"], "INSUFFICIENT_DATA")
        self.assertIsNone(r["score"])  # refuse to guess rather than print 0
        self.assertEqual(r["confidence"], 0.0)
        self.assertTrue(all(c["status"] == "unknown" for c in r["checks"]))


class HardCapTests(unittest.TestCase):
    """A single severe fact must not be averaged away by a clean token."""

    def assert_capped(self, snap, flag):
        r = score_token(snap)
        self.assertIn(flag, r["hard_flags"], r["hard_flags"])
        self.assertLessEqual(r["score"], HARD_FLAGS[flag][0])
        return r

    def test_permanent_delegate_caps_otherwise_safe_token(self):
        snap = safe_token()
        snap["onchain"].update(program="token-2022", extensions=["permanentDelegate"],
                               permanent_delegate="SYNTHDELEGATE")
        r = self.assert_capped(snap, "permanent_delegate")
        self.assertEqual(r["band"], "EXTREME")

    def test_live_mint_can_never_be_low(self):
        snap = safe_token()
        snap["onchain"]["mint_authority"] = "SYNTHMINTAUTH"
        r = self.assert_capped(snap, "live_mint_authority")
        self.assertNotEqual(r["band"], "LOW")

    def test_live_mint_plus_thin_liquidity(self):
        snap = safe_token()
        snap["onchain"]["mint_authority"] = "SYNTHMINTAUTH"
        snap["total_reserve_usd"] = 20_000.0
        snap["pools"] = [dict(snap["pools"][0], reserve_usd=20_000.0)]
        r = self.assert_capped(snap, "live_mint_thin_liquidity")
        self.assertEqual(r["band"], "EXTREME")

    def test_transfer_hook_and_fee_caps(self):
        snap = safe_token()
        snap["onchain"].update(program="token-2022", extensions=["transferHook"],
                               transfer_hook_program="SYNTHHOOKPROGRAM")
        self.assert_capped(snap, "transfer_hook")
        snap = safe_token()
        snap["onchain"].update(program="token-2022", extensions=["transferFeeConfig"],
                               transfer_fee_bps=2500)
        self.assert_capped(snap, "transfer_fee_extreme")

    def test_brand_new_pool_capped(self):
        snap = safe_token()
        for p in snap["pools"]:
            p["created_at"] = "2026-12-11T02:00:00Z"  # 2h before fetched_at
        self.assert_capped(snap, "pool_under_6h")

    def test_concentrated_supply_capped(self):
        snap = safe_token()
        snap["onchain"]["largest_accounts"] = [
            {"address": f"A{i}", "amount": p, "pct_supply": p}
            for i, p in enumerate([30.0, 20.0, 15.0, 10.0, 8.0, 5.0, 4.0, 3.0, 2.0, 1.0, 1.0])]
        self.assert_capped(snap, "holder_concentration_extreme")


class MissingDataTests(unittest.TestCase):
    def test_unverified_authorities_block_low_and_lower_confidence(self):
        full = score_token(safe_token())
        snap = safe_token()
        snap["onchain"].update(mint_authority_verified=False, freeze_authority_verified=False)
        r = score_token(snap)
        self.assertEqual(check(r, "mint_authority")["status"], "unknown")
        self.assertIn("authorities_unverified", r["hard_flags"])
        self.assertLessEqual(r["score"], 74)
        self.assertLess(r["confidence"], full["confidence"])
        self.assertIn("mint_authority", r["unverified"])

    def test_revoked_only_when_verified(self):
        snap = safe_token()
        snap["onchain"]["mint_authority_verified"] = False  # authority is None
        c = check(score_token(snap), "mint_authority")
        self.assertEqual(c["status"], "unknown")
        self.assertNotIn("revoked (verified", c["evidence_en"])

    def test_partial_check_reports_scorable_max(self):
        snap = safe_token()
        snap["fdv_usd"] = snap["market_cap_usd"] = None
        c = check(score_token(snap), "liquidity_depth")
        self.assertEqual(c["max_points"], 12.0)  # 6 ratio points not scorable
        self.assertIn("not scored", c["evidence_en"])

    def test_missing_history_is_unknown_not_pass(self):
        snap = safe_token()
        snap["ohlcv_daily"] = []
        r = score_token(snap)
        self.assertEqual(check(r, "drawdown")["status"], "unknown")
        self.assertEqual(check(r, "volatility")["status"], "unknown")
        self.assertIn("price_history", r["unverified"])

    def test_market_only_snapshot_still_banded_but_never_low(self):
        snap = safe_token()
        snap["onchain"] = empty_token()["onchain"]
        r = score_token(snap)
        self.assertLess(r["confidence"], 0.75)
        if r["score"] is not None:
            self.assertNotEqual(r["band"], "LOW")

    def test_structural_blind_spots_always_declared(self):
        for snap in (safe_token(), rug_shaped_token(), empty_token()):
            unverified = score_token(snap)["unverified"]
            self.assertIn("lp_lock_or_burn", unverified)
            self.assertIn("wallet_linkage", unverified)


class MethodTests(unittest.TestCase):
    def test_holder_evidence_reports_raw_and_ex_largest(self):
        c = check(score_token(safe_token()), "holder_concentration")
        self.assertIn("35.0%", c["evidence_en"])       # largest account
        self.assertIn("raw top 10", c["evidence_en"])
        self.assertIn("Excluding that one account", c["evidence_en"])
        self.assertIn("identity not verified", c["evidence_en"])

    def test_liquidity_falls_back_to_half_pool_tvl_and_says_so(self):
        snap = safe_token()
        snap["total_reserve_usd"] = None
        c = check(score_token(snap), "liquidity_depth")
        self.assertIn("$1,250,000", c["evidence_en"])  # scored: half of TVL
        self.assertIn("$2,500,000", c["evidence_en"])  # TVL still shown
        self.assertIn("derived", c["evidence_en"])

    def test_big_token_not_punished_for_low_liquidity_ratio_alone(self):
        snap = safe_token()
        snap["fdv_usd"] = 5_000_000_000.0  # $2.5M liquidity = 0.05% of FDV
        r = score_token(snap)
        self.assertNotIn("liquidity_tiny_vs_fdv", r["hard_flags"])
        self.assertGreater(check(r, "liquidity_depth")["points"], 13.0)

    def test_wash_heuristic_flags_bot_shaped_volume(self):
        # Bot shape lives in the DEEPEST pool (pool 1); token-level uniques
        # are null, as on the public tier, and must not be needed.
        snap = safe_token()
        snap["pools"][0]["transactions_24h"] = {"buys": 20_000, "sells": 20_000,
                                                "buyers": 50, "sellers": 50}
        c = check(score_token(snap), "volume_sanity")
        self.assertIn("looks automated", c["evidence_en"])
        self.assertIn("deepest pool only", c["evidence_en"])
        self.assertIn("pool terdalam saja", c["evidence_id"])
        self.assertIn("not proof of wash trading", c["evidence_en"])
        self.assertIn("bukan bukti wash trading", c["evidence_id"])
        self.assertLess(c["points"], check(score_token(safe_token()), "volume_sanity")["points"])

    def test_wash_heuristic_runs_live_shaped_data_null_token_uniques(self):
        # Regression (2026-12-11): token-level buyers/sellers are always
        # null on the public tier, so a token-level heuristic never ran.
        snap = safe_token()
        self.assertIsNone(snap["transactions_24h"]["buyers"])
        c = check(score_token(snap), "volume_sanity")
        self.assertEqual(c["max_points"], 10.0)  # turnover 5 + wash 5
        self.assertIn("deepest pool only", c["evidence_en"])
        # Deepest pool's own figures ($500k, 5,200 trades), not token totals.
        self.assertIn("$500,000", c["evidence_en"])
        self.assertIn("5,200 trades", c["evidence_en"])

    def test_wash_heuristic_ignores_shallower_pool_and_says_so(self):
        snap = safe_token()
        snap["pools"][2]["transactions_24h"] = {"buys": 90_000, "sells": 90_000,
                                                "buyers": 3, "sellers": 3}
        c = check(score_token(snap), "volume_sanity")
        self.assertNotIn("looks automated", c["evidence_en"])
        self.assertIn("shallower pools is not covered", c["evidence_en"])

    def test_wash_zero_trades_is_data_not_missing(self):
        # Validation bug 2026-12-11: a deepest pool with 0 trades was
        # "unavailable", so dead tokens lost the sub-score entirely and
        # renormalised upward instead of taking the low-activity cap.
        snap = safe_token()
        snap["pools"][0]["volume_24h_usd"] = 0.0
        snap["pools"][0]["transactions_24h"] = {"buys": 0, "sells": 0,
                                                "buyers": 0, "sellers": 0}
        c = check(score_token(snap), "volume_sanity")
        self.assertEqual(c["max_points"], 10.0)
        self.assertIn("0 trades", c["evidence_en"])
        self.assertNotIn("unavailable", c["evidence_en"])

    def test_wash_fallback_only_when_api_returns_token_uniques(self):
        snap = safe_token()
        for pool in snap["pools"]:
            pool["transactions_24h"] = {"buys": 100, "sells": 100,
                                        "buyers": None, "sellers": None}
        c = check(score_token(snap), "volume_sanity")
        self.assertEqual(c["max_points"], 5.0)  # turnover only, no invention
        self.assertIn("wash heuristic was not scored", c["evidence_en"])
        snap["transactions_24h"] = {"buys": 4_800, "sells": 4_200,
                                    "buyers": 2_200, "sellers": 1_900}
        c = check(score_token(snap), "volume_sanity")
        self.assertEqual(c["max_points"], 10.0)
        self.assertIn("token-level counts as returned by the API", c["evidence_en"])

    def test_extension_spellings_normalised(self):
        for spelling in ("transferHook", "transfer_hook", "TransferHook", "transfer-hook"):
            snap = safe_token()
            snap["onchain"].update(program="token-2022", extensions=[spelling],
                                   transfer_hook_program="SYNTHHOOKPROGRAM")
            self.assertIn("transfer_hook", score_token(snap)["hard_flags"], spelling)

    def test_age_measured_against_fetch_time_not_wall_clock(self):
        snap = safe_token()
        for p in snap["pools"]:
            p["created_at"] = "2026-12-10T04:00:00Z"  # exactly 24h before fetch
        self.assertIn("1 days", check(score_token(snap), "pool_age")["evidence_en"])

    def test_indonesian_evidence_uses_indonesian_numbers(self):
        c = check(score_token(safe_token()), "liquidity_depth")
        self.assertIn("$2.500.000", c["evidence_id"])
        self.assertIn("$2,500,000", c["evidence_en"])


if __name__ == "__main__":
    unittest.main()
