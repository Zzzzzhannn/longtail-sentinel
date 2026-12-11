"""Offline web-UI tests: real http.server on an ephemeral port, synthetic
analysis behind it. No external network -- and a test that the page itself
asks for none either (no CDN, fonts or analytics)."""

import json
import re
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from longtail_agent import server  # noqa: E402
from longtail_agent.agent import InvalidAddress  # noqa: E402
from longtail_agent.scoring import score_token  # noqa: E402
from synthetic_fixtures import safe_token  # noqa: E402
from test_agent import ADDRESS  # noqa: E402


def fake_analyze(address):
    if address != ADDRESS:
        raise InvalidAddress("synthetic: not a Solana token address")
    snap = safe_token()
    snap["address"] = ADDRESS
    return {"snapshot": snap, "score": score_token(snap)}


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = mock.patch.object(server, "analyze", fake_analyze)
        cls.patch.start()
        cls.httpd = server.make_server("127.0.0.1", 0)  # ephemeral port
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.patch.stop()

    def get(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as resp:
                return resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def test_page_is_self_contained_and_attributed(self):
        status, page = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("LongTail Sentinel", page)
        self.assertIn("Market data provided by CoinGecko", page)
        self.assertIn("Data pasar disediakan CoinGecko", page)
        for example in server.EXAMPLES:
            self.assertIn(example["address"], page)
        # No external assets at all: no CDN script/style/font/image.
        self.assertEqual(re.findall(r'(?:src|href)\s*=\s*"https?://[^"]+"', page), [])
        self.assertNotIn("@import", page)
        self.assertNotIn("fonts.", page)

    def test_api_analyze_returns_full_bilingual_payload(self):
        status, body = self.get(f"/api/analyze?address={ADDRESS}")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["snapshot"]["address"], ADDRESS)
        self.assertEqual(data["score"]["band"], "LOW")
        self.assertEqual(len(data["score"]["checks"]), 11)
        self.assertTrue(data["evidence_rows"]["en"] and data["evidence_rows"]["id"])
        self.assertTrue(data["unverified_details"])
        self.assertIn("GeckoTerminal", data["snapshot"]["sources"]["market"]["label"])

    def test_bad_address_is_400_with_a_reason_and_unknown_path_404(self):
        status, body = self.get("/api/analyze?address=0xdeadbeef")
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body)["kind"], "invalid_address")
        self.assertEqual(self.get("/api/nope")[0], 404)
        status, body = self.get("/api/health")
        self.assertTrue(json.loads(body)["ok"])


if __name__ == "__main__":
    unittest.main()
