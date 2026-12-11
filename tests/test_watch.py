"""Offline watch-mode tests: synthetic snapshots in sequence, temp state.

The point under test is judgement, not plumbing: alert on the four material
changes, stay quiet on noise, and never let a degraded (rate-limited) check
overwrite a good baseline or invent an authority change.
"""

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from longtail_agent.scoring import score_token  # noqa: E402
from longtail_agent.watch import (check_once, diff_summaries, parse_watchlist,  # noqa: E402
                                  summarize)
from synthetic_fixtures import empty_token, safe_token  # noqa: E402
from test_agent import ADDRESS  # noqa: E402


def result_of(snap):
    snap = copy.deepcopy(snap)
    snap["address"] = ADDRESS
    return {"snapshot": snap, "score": score_token(snap)}


def with_liquidity(snap, usd):
    snap = copy.deepcopy(snap)
    snap["total_reserve_usd"] = usd
    snap["pools"] = [dict(snap["pools"][0], reserve_usd=usd)]
    return snap


class DiffTests(unittest.TestCase):
    def setUp(self):
        self.base = summarize(result_of(safe_token()))

    def test_identical_is_quiet_and_small_moves_are_noise(self):
        self.assertEqual(diff_summaries(self.base, dict(self.base)), [])
        noisy = dict(self.base, price_usd=self.base["price_usd"] * 0.8,
                     liquidity_usd=self.base["liquidity_usd"] * 0.85,  # -15%
                     score=self.base["score"] - 3)
        self.assertEqual(diff_summaries(self.base, noisy), [])

    def test_liquidity_down_30_percent_alerts_with_both_figures(self):
        new = dict(self.base, liquidity_usd=self.base["liquidity_usd"] * 0.6)
        (change,) = diff_summaries(self.base, new)
        self.assertEqual(change["kind"], "liquidity_drop")
        self.assertIn("40.0%", change["en"])
        self.assertIn("$2,500,000", change["en"])
        self.assertIn("$1,500,000", change["en"])
        self.assertIn("$2.500.000", change["id"])
        # Exactly -30% counts; a rise never does.
        self.assertTrue(diff_summaries(self.base, dict(
            self.base, liquidity_usd=self.base["liquidity_usd"] * 0.7)))
        self.assertEqual(diff_summaries(self.base, dict(
            self.base, liquidity_usd=self.base["liquidity_usd"] * 2)), [])

    def test_liquidity_source_switch_is_not_a_drop(self):
        # Aggregate one check, derived half-of-TVL the next: same unit,
        # different measurement -- never alert on the switch itself.
        new = dict(self.base, liquidity_usd=self.base["liquidity_usd"] * 0.5,
                   liquidity_derived_from_pools=not self.base["liquidity_derived_from_pools"])
        self.assertEqual([c for c in diff_summaries(self.base, new)
                          if c["kind"] == "liquidity_drop"], [])

    def test_band_change_and_new_hard_flag(self):
        new = dict(self.base, band="HIGH", score=44,
                   hard_flags=["liquidity_below_25k"])
        kinds = [c["kind"] for c in diff_summaries(self.base, new)]
        self.assertEqual(kinds, ["band_change", "new_hard_flag"])
        # A flag that was already there is not news again.
        self.assertEqual(diff_summaries(new, dict(new)), [])

    def test_hook_program_being_set_is_an_authority_change(self):
        # The CASH shape: extension present, program null -> later, a program.
        old = dict(self.base, program="token-2022", transfer_hook_program=None)
        new = dict(old, transfer_hook_program="SYNTHHOOKPROGRAM")
        (change,) = diff_summaries(old, new)
        self.assertEqual((change["kind"], change["field"]),
                         ("authority_change", "transfer_hook_program"))
        self.assertIn("SYNTHHOOKPROGRAM", change["en"])

    def test_unverified_field_is_never_diffed(self):
        # RPC rate-limited this run: mint unknown, not "mint revoked/added".
        blind = dict(self.base, mint_authority="SYNTHAUTH",
                     mint_authority_verified=False, program=None,
                     permanent_delegate="SYNTHDELEGATE")
        self.assertEqual(diff_summaries(self.base, blind), [])


class CheckOnceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / "watch-state.json"
        self.queue = []

    def tearDown(self):
        self.tmp.cleanup()

    def analyzer(self, address):
        return self.queue.pop(0)

    def check(self, snap):
        self.queue.append(result_of(snap))
        return check_once([ADDRESS], state_path=self.state,
                          analyzer=self.analyzer)[0]

    def test_baseline_then_quiet_then_alert_memo_on_disk(self):
        self.assertEqual(self.check(safe_token())["status"], "baseline")
        self.assertEqual(self.check(safe_token())["status"], "unchanged")
        self.assertFalse((self.state.parent / "alerts").exists())

        drained = with_liquidity(safe_token(), 20_000.0)  # $2.5M -> $20k
        report = self.check(drained)
        self.assertEqual(report["status"], "alert")
        kinds = {c["kind"] for c in report["changes"]}
        self.assertIn("liquidity_drop", kinds)
        self.assertIn("new_hard_flag", kinds)
        memo = Path(report["alert_path"]).read_text(encoding="utf-8")
        self.assertIn("changed materially", memo)
        self.assertIn("Apa yang berubah", memo)      # bilingual alert
        self.assertIn("Risk memo", memo)             # full memo attached
        state = json.loads(self.state.read_text())
        self.assertEqual(state[ADDRESS]["liquidity_usd"], 20_000.0)

    def test_degraded_check_keeps_baseline_and_does_not_alert(self):
        self.check(safe_token())
        report = self.check(empty_token())           # both providers down
        self.assertEqual(report["status"], "degraded")
        state = json.loads(self.state.read_text())
        self.assertEqual(state[ADDRESS]["liquidity_usd"], 2_500_000.0)  # untouched
        # ...so the recovery check still diffs against the good baseline.
        self.assertEqual(self.check(safe_token())["status"], "unchanged")

    def test_watchlist_parsing(self):
        other = "CASHx9KJUStyftLFWGvEVf59SGeG9sh5FfcnZMVPCASH"
        self.assertEqual(parse_watchlist(f"# mine\n{ADDRESS}  # bonk\n\n{other}\n"),
                         [ADDRESS, other])
        self.assertEqual(parse_watchlist(json.dumps([ADDRESS, {"address": other}])),
                         [ADDRESS, other])


if __name__ == "__main__":
    unittest.main()
