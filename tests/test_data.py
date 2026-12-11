"""Offline data-layer tests. Run: python3 -m unittest tests.test_data -v

Fixtures in tests/fixtures/ are real public responses recorded 2026-12-11
(GeckoTerminal + Solana mainnet-beta), trimmed only for size.  Two shapes
are synthetic and labelled as such where they appear: raw Token-2022 mint
bytes (mainnet-beta returns jsonParsed, so no real raw sample exists in our
recordings) and getTokenLargestAccounts (the public RPC answered HTTP 429
for that method on recording day, so we have no real sample to record).
"""
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from longtail_agent import coingecko, solana_rpc  # noqa: E402
from longtail_agent.cache import DiskCache  # noqa: E402
from longtail_agent.http_client import RateLimited  # noqa: E402

FX = Path(__file__).parent / "fixtures"
BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
PINO = "6d9fD5SxvN4DAG4SHQD8pebm8TM6XeSbYezPDjdapump"
CASH = "CASHx9KJUStyftLFWGvEVf59SGeG9sh5FfcnZMVPCASH"


def fixture(name):
    return json.loads((FX / name).read_text())["payload"]


class MarketParsing(unittest.TestCase):
    def test_token_real_bonk(self):
        t = coingecko.parse_token(fixture("geckoterminal_token_bonk.json"))
        self.assertEqual(t["symbol"], "Bonk")
        self.assertAlmostEqual(t["price_usd"], 0.000001873518213)
        self.assertAlmostEqual(t["fdv_usd"], 164858837.322159)
        self.assertEqual(t["coingecko_coin_id"], "bonk")
        self.assertIsNone(t["holder_count"])  # public tier does not return it

    def test_token_missing_mcap_stays_none(self):
        self.assertIsNone(coingecko.parse_token(
            fixture("geckoterminal_token_pino.json"))["market_cap_usd"])

    def test_pools_and_quote_side_price_change_is_none(self):
        pools = [coingecko.parse_pool(p, PINO)
                 for p in fixture("geckoterminal_pools_pino.json")["data"]]
        self.assertEqual(pools[0]["dex"], "pumpswap")
        self.assertAlmostEqual(pools[0]["reserve_usd"], 93419.6679)
        self.assertIsNotNone(pools[0]["price_change_24h_pct"])
        dot = next(p for p in pools if p["name"] == "Dot / PINO")
        self.assertEqual(dot["_side"], "quote")
        self.assertIsNone(dot["price_change_24h_pct"])  # base-token % is not PINO's

    def test_ohlcv_sorted_oldest_first(self):
        rows = coingecko.parse_ohlcv(fixture("geckoterminal_ohlcv_cash.json"))
        self.assertEqual(len(rows), 5)
        self.assertEqual([r[0] for r in rows], sorted(r[0] for r in rows))
        self.assertTrue(all(len(r) == 6 for r in rows))

    def test_config_tiers(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIn("geckoterminal", coingecko._config()[0])
        env = {"COINGECKO_API_KEY": "test-only", "COINGECKO_API_PLAN": "demo"}
        with mock.patch.dict(os.environ, env, clear=True):
            base, headers, _ = coingecko._config()
            self.assertEqual(base, "https://api.coingecko.com/api/v3/onchain")
            self.assertIn("x-cg-demo-api-key", headers)
        env["COINGECKO_API_PLAN"] = "analyst"
        with mock.patch.dict(os.environ, env, clear=True):
            base, headers, _ = coingecko._config()
            self.assertEqual(base, "https://pro-api.coingecko.com/api/v3/onchain")
            self.assertIn("x-cg-pro-api-key", headers)

    def test_429_is_hard_stop_one_call(self):
        calls = []

        def boom(url, **kw):
            calls.append(url)
            raise RateLimited(429, url)

        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(coingecko, "request_json", boom):
            out = coingecko.fetch_market(BONK)
        self.assertEqual(len(calls), 1)  # no retry, no endpoint hopping
        self.assertIsNone(out["price_usd"])
        self.assertTrue(any("429" in w for w in out["warnings"]))

    def test_fetch_market_offline_from_fixtures(self):
        def fake(url, **kw):
            if "/ohlcv/" in url:
                return fixture("geckoterminal_ohlcv_pino.json"), 1797000000.0
            if url.endswith("/pools?include=dex&page=1"):
                return fixture("geckoterminal_pools_pino.json"), 1797000000.0
            return fixture("geckoterminal_token_pino.json"), 1797000000.0

        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(coingecko, "request_json", fake):
            out = coingecko.fetch_market(PINO)
        self.assertEqual(out["symbol"], "PINO")
        self.assertEqual(out["pools"][0]["reserve_usd"],
                         max(p["reserve_usd"] for p in out["pools"]))
        self.assertIsNone(out["transactions_24h"]["buyers"])  # never double-counted
        self.assertIsNotNone(out["transactions_24h"]["buys"])
        # PINO's token-side aggregate is smaller than its deepest pool's
        # both-sides TVL. Different units (CoinGecko docs), so both are kept
        # verbatim and NO inconsistency warning is raised any more.
        self.assertLess(out["total_reserve_usd"], out["pools"][0]["reserve_usd"])
        self.assertFalse(any("inconsistency" in w for w in out["warnings"]))
        self.assertIn("GeckoTerminal", out["sources"]["market"]["label"])
        json.dumps(out)  # schema must stay JSON-serializable


class OnchainParsing(unittest.TestCase):
    def _mint(self, name):
        value = fixture(name)["result"]["value"]
        onchain = solana_rpc._empty()
        ext = solana_rpc.parse_parsed_mint(value["data"]["parsed"]["info"], onchain)
        solana_rpc.apply_extensions(onchain, ext)
        return value, onchain

    def test_bonk_spl_revoked_and_verified(self):
        value, o = self._mint("solana_getaccountinfo_bonk.json")
        self.assertEqual(value["owner"], solana_rpc.SPL_TOKEN)
        self.assertEqual(o["decimals"], 5)
        self.assertIsNone(o["mint_authority"])
        self.assertTrue(o["mint_authority_verified"] and o["freeze_authority_verified"])

    def test_pino_token2022_metadata_only(self):
        value, o = self._mint("solana_getaccountinfo_pino.json")
        self.assertEqual(value["owner"], solana_rpc.TOKEN_2022)
        self.assertEqual(o["extensions"], ["metadataPointer", "tokenMetadata"])
        self.assertIsNone(o["permanent_delegate"])

    def test_cash_dangerous_extensions_but_null_hook(self):
        _, o = self._mint("solana_getaccountinfo_cash.json")
        self.assertEqual(o["permanent_delegate"],
                         "E7JdFMP5AqdndJKstZV2mHdekLwAQbNWRHMpoozyB3qw")
        self.assertIn("transferHook", o["extensions"])
        self.assertIsNone(o["transfer_hook_program"])  # present != active
        self.assertIsNotNone(o["mint_authority"])

    def test_largest_synthetic_documented_shape(self):
        # Synthetic: public RPC 429'd this method on recording day (see header).
        rows = solana_rpc.parse_largest(
            {"value": [{"address": "A", "amount": "250000000", "decimals": 6,
                        "uiAmount": 250.0},
                       {"address": "B", "amount": "100000000", "decimals": 6,
                        "uiAmount": None}]}, supply=1000.0)
        self.assertEqual([r["pct_supply"] for r in rows], [25.0, 10.0])

    def test_raw_token2022_tlv_synthetic(self):
        # Synthetic mint bytes: jsonParsed is what mainnet-beta returns.
        data = bytearray(166)
        struct.pack_into("<Q", data, 36, 1_000_000_000)  # supply
        data[44] = 6
        delegate = bytes(range(1, 33))

        def tlv(kind, body):
            return struct.pack("<HH", kind, len(body)) + body

        fee = bytearray(108)
        struct.pack_into("<QQH", fee, 72, 100, 5000, 50)    # older 50 bps
        struct.pack_into("<QQH", fee, 90, 200, 5000, 300)   # newer 300 bps @epoch200
        data += tlv(12, delegate) + tlv(14, bytes(32) + bytes(32)) + tlv(1, bytes(fee))
        o = solana_rpc._empty()
        ext = solana_rpc.parse_raw_mint(bytes(data), "token-2022", o)
        solana_rpc.apply_extensions(o, ext, epoch=250)
        self.assertTrue(o["mint_authority_verified"])
        self.assertIsNone(o["mint_authority"])
        self.assertEqual(o["supply"], 1000.0)
        self.assertEqual(o["permanent_delegate"], solana_rpc.b58encode(delegate))
        self.assertIsNone(o["transfer_hook_program"])
        self.assertEqual(o["transfer_fee_bps"], 300)
        o2 = solana_rpc._empty()
        solana_rpc.apply_extensions(o2, ext, epoch=150)
        self.assertEqual(o2["transfer_fee_bps"], 50)  # newer not yet in force

    def test_rpc_429_hard_stop(self):
        calls = []

        def boom(url, **kw):
            calls.append(url)
            raise RateLimited(429, url)

        with mock.patch.object(solana_rpc, "request_json", boom):
            out = solana_rpc.fetch_onchain(BONK)
        self.assertEqual(len(calls), 1)
        self.assertFalse(out["onchain"]["mint_authority_verified"])


class Cache(unittest.TestCase):
    def test_roundtrip_and_ttl(self):
        with tempfile.TemporaryDirectory() as d:
            c = DiskCache(d, ttl=300)
            c.put("GET https://example.invalid/x ", {"ok": 1})
            self.assertEqual(c.get("GET https://example.invalid/x ")[0], {"ok": 1})
            self.assertIsNone(c.get("GET https://example.invalid/x ", ttl=0))


if __name__ == "__main__":
    unittest.main()
