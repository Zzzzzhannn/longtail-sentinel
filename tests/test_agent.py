"""Offline tests for the agent merge, partial failure and CLI rendering.

Fetchers are monkeypatched with SYNTHETIC snapshots (synthetic_fixtures.py);
no network, no real token, nothing here is a result.
"""

import copy
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from longtail_agent import agent  # noqa: E402
from longtail_agent.__main__ import main, render_terminal  # noqa: E402
from longtail_agent.agent import InvalidAddress, analysis_payload, validate_address  # noqa: E402
from synthetic_fixtures import safe_token  # noqa: E402

# A real-shaped 32-byte base58 string (the BONK mint) used purely as a
# syntactically valid address; the data returned for it here is synthetic.
ADDRESS = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"


def split(snap):
    """Synthetic snapshot -> (fetch_market return, fetch_onchain return)."""
    market = {k: copy.deepcopy(v) for k, v in snap.items()
              if k not in ("onchain", "sources", "warnings")}
    market.update(holder_count=None, coingecko_coin_id="synthetic-coin",
                  sources={"market": snap["sources"]["market"]},
                  warnings=["synthetic market warning"])
    chain = {"onchain": copy.deepcopy(snap["onchain"]),
             "sources": {"onchain": snap["sources"]["onchain"]},
             "warnings": ["synthetic rpc warning"]}
    return market, chain


def run_analyze(market=None, chain=None, market_exc=None, chain_exc=None):
    def fake_market(address, cache=None, **_kw):
        if market_exc:
            raise market_exc
        return copy.deepcopy(market)

    def fake_chain(address, cache=None, **_kw):
        if chain_exc:
            raise chain_exc
        return copy.deepcopy(chain)

    with mock.patch.object(agent, "fetch_market", fake_market), \
            mock.patch.object(agent, "fetch_onchain", fake_chain):
        return agent.analyze(ADDRESS)


class AddressTests(unittest.TestCase):
    def test_valid_mint_passes_and_is_stripped(self):
        self.assertEqual(validate_address(f"  {ADDRESS} "), ADDRESS)
        self.assertEqual(validate_address("11111111111111111111111111111111"),
                         "11111111111111111111111111111111")  # 32 zero bytes

    def test_bad_input_fails_with_a_reason_before_any_network(self):
        for bad, phrase in (("", "No address"),
                            ("0x000000000000000000000000000000000000dEaD", "EVM"),
                            ("DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB26O", "base58"),
                            (ADDRESS[:20], "32"),
                            (ADDRESS + ADDRESS, "32")):
            with self.assertRaises(InvalidAddress) as ctx:
                validate_address(bad)
            self.assertIn(phrase, str(ctx.exception), bad)

    def test_cli_bad_address_exits_2(self):
        self.assertEqual(main(["0xdeadbeef"]), 2)


class MergeTests(unittest.TestCase):
    def test_merge_keeps_both_sources_warnings_and_extras(self):
        market, chain = split(safe_token())
        market["holder_count"] = 12_345
        result = run_analyze(market, chain)
        snap = result["snapshot"]
        self.assertEqual(snap["address"], ADDRESS)
        self.assertEqual(snap["coingecko_coin_id"], "synthetic-coin")
        self.assertEqual(set(snap["sources"]), {"market", "onchain"})
        self.assertEqual(snap["warnings"],
                         ["synthetic market warning", "synthetic rpc warning"])
        self.assertEqual(snap["onchain"]["holder_count"], 12_345)
        self.assertEqual(snap["holder_count_source"], "market")
        self.assertNotIn("holder_count", {k for k in snap if k != "holder_count_source"}
                         - {"onchain"})  # no stray top-level copy
        self.assertEqual(result["score"]["band"], "LOW")

    def test_holder_count_is_credited_to_coingecko_not_the_rpc(self):
        market, chain = split(safe_token())
        market["holder_count"] = 12_345
        payload = analysis_payload(run_analyze(market, chain))
        row = next(r for r in payload["evidence_rows"]["en"]
                   if r["figure"] == "Holder count")
        self.assertIn("GeckoTerminal", row["source"])

    def test_market_failure_still_scores_onchain_with_lower_confidence(self):
        market, chain = split(safe_token())
        full = run_analyze(market, chain)
        result = run_analyze(chain=chain, market_exc=RuntimeError("synthetic boom"))
        self.assertTrue(any("Market fetch failed" in w
                            for w in result["snapshot"]["warnings"]))
        self.assertLess(result["score"]["confidence"], full["score"]["confidence"])
        checks = {c["id"]: c for c in result["score"]["checks"]}
        self.assertEqual(checks["liquidity_depth"]["status"], "unknown")
        self.assertEqual(checks["mint_authority"]["status"], "pass")  # RPC evidence kept

    def test_rpc_failure_still_scores_market_but_never_low(self):
        market, _ = split(safe_token())
        result = run_analyze(market=market, chain_exc=RuntimeError("synthetic boom"))
        self.assertIn("authorities_unverified", result["score"]["hard_flags"])
        self.assertNotEqual(result["score"]["band"], "LOW")
        checks = {c["id"]: c for c in result["score"]["checks"]}
        self.assertEqual(checks["liquidity_depth"]["status"], "pass")
        self.assertEqual(checks["mint_authority"]["status"], "unknown")

    def test_both_failing_is_insufficient_data_not_a_crash_or_a_zero(self):
        result = run_analyze(market_exc=RuntimeError("x"), chain_exc=RuntimeError("y"))
        self.assertEqual(result["score"]["band"], "INSUFFICIENT_DATA")
        self.assertIsNone(result["score"]["score"])
        self.assertEqual(len(result["snapshot"]["warnings"]), 2)

    def test_rate_limit_warnings_from_fetchers_survive_verbatim(self):
        market, chain = split(safe_token())
        market["warnings"] = ["GeckoTerminal: HTTP 429 rate limit - stopped"]
        result = run_analyze(market, chain)
        self.assertIn("GeckoTerminal: HTTP 429 rate limit - stopped",
                      result["snapshot"]["warnings"])


class PayloadAndCliTests(unittest.TestCase):
    def setUp(self):
        market, chain = split(safe_token())
        chain["onchain"]["mint_authority"] = "SYNTHMINTAUTH"
        self.result = run_analyze(market, chain)

    def test_payload_carries_bilingual_flag_and_unverified_text(self):
        payload = analysis_payload(self.result, include_memo=True)
        flag = next(f for f in payload["hard_flag_details"]
                    if f["id"] == "live_mint_authority")
        self.assertEqual(flag["cap"], 69)
        self.assertIn("Mint authority", flag["en"])
        self.assertIn("masih aktif", flag["id_text"])
        self.assertTrue(payload["unverified_details"])
        self.assertEqual(payload["liquidity"]["usd"], 2_500_000.0)
        self.assertIn("Risk memo", payload["memo"]["en"])
        self.assertIn("Memo risiko", payload["memo"]["id"])
        import json
        json.dumps(payload)  # the API must be able to serialise all of it

    def test_terminal_render_both_languages(self):
        en = render_terminal(self.result, "en", colour=False)
        idn = render_terminal(self.result, "id", colour=False)
        for text in ("LongTail Sentinel", "HARD FLAGS", "Liquidity depth",
                     "COULD NOT VERIFY", "GeckoTerminal", "not financial advice"):
            self.assertIn(text, en)
        for text in ("TANDA BAHAYA KERAS", "Kedalaman likuiditas",
                     "BELUM BISA DIVERIFIKASI", "bukan saran keuangan"):
            self.assertIn(text, idn)
        self.assertNotIn("\033[", en)


if __name__ == "__main__":
    unittest.main()


class DotenvTests(unittest.TestCase):
    def test_loads_unset_only_and_ignores_comments(self):
        import os, tempfile
        from longtail_agent.env import load_dotenv
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / ".env"
            path.write_text('# note\nCOINGECKO_API_PLAN=analyst\n'
                            'export LONGTAIL_PORT="9000"\nBROKEN LINE\n',
                            encoding="utf-8")
            with mock.patch.dict(os.environ, {"LONGTAIL_PORT": "1234"}, clear=True):
                self.assertEqual(load_dotenv(path), ["COINGECKO_API_PLAN"])
                self.assertEqual(os.environ["COINGECKO_API_PLAN"], "analyst")
                self.assertEqual(os.environ["LONGTAIL_PORT"], "1234")  # env wins
        self.assertEqual(load_dotenv("/nonexistent/.env"), [])
