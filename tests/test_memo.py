"""Offline memo tests on SYNTHETIC fixtures (see synthetic_fixtures.py).

Run: python3 -m unittest discover -s tests   (or pytest)
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from longtail_agent.memo import render_memo  # noqa: E402
from longtail_agent.scoring import score_token  # noqa: E402
from synthetic_fixtures import empty_token, rug_shaped_token, safe_token  # noqa: E402


def memo(snap, lang="en"):
    return render_memo(snap, score_token(snap), lang=lang)


class MemoTests(unittest.TestCase):
    def test_both_languages_render_with_same_facts(self):
        en, idn = memo(safe_token(), "en"), memo(safe_token(), "id")
        self.assertIn("LOW risk", en)
        self.assertIn("Risiko RENDAH", idn)
        self.assertIn("$2,500,000", en)     # same liquidity...
        self.assertIn("$2.500.000", idn)    # ...Indonesian formatting
        score = score_token(safe_token())["score"]
        self.assertIn(f"{score} out of 100", en)
        self.assertIn(f"{score} dari 100", idn)
        for text in (en, idn):
            self.assertIn("SYNTHETIC1111111111111111111111111111111", text)
            self.assertIn("2026-12-11 04:00 UTC", text)

    def test_verdict_comes_before_evidence(self):
        text = memo(rug_shaped_token())
        self.assertLess(text.index("## Verdict"), text.index("## Evidence"))
        self.assertLess(text.index("Hard flags"), text.index("## Evidence"))
        self.assertIn("EXTREME risk", text)
        self.assertIn("Permanent delegate present", text)

    def test_required_sections_both_languages(self):
        en, idn = memo(rug_shaped_token(), "en"), memo(rug_shaped_token(), "id")
        for s in ("Strongest points in its favour", "Strongest points against it",
                  "What we could NOT verify", "not financial advice",
                  "Illustrative invalidation levels", "| Figure | Value | Source |"):
            self.assertIn(s, en)
        for s in ("Yang paling menguatkan", "Yang paling mengkhawatirkan",
                  "Yang BELUM bisa kami verifikasi", "bukan saran keuangan",
                  "Contoh level pembatalan", "| Data | Nilai | Sumber |"):
            self.assertIn(s, idn)

    def test_every_figure_row_names_a_source(self):
        text = memo(safe_token())
        rows = [l for l in text.splitlines() if l.startswith("| ")][2:]
        self.assertGreater(len(rows), 15)
        for row in rows:
            cells = [c.strip() for c in row.strip("|").split("|")]
            self.assertTrue(cells[-1], row)  # last column = source, never blank

    def test_geckoterminal_tier_labelled_honestly(self):
        text = memo(safe_token())
        self.assertIn("GeckoTerminal (CoinGecko onchain data, public tier)", text)
        self.assertNotIn("Data provided by CoinGecko", text)

    def test_coingecko_attribution_when_keyed_source(self):
        snap = safe_token()
        snap["sources"]["market"]["label"] = "CoinGecko API (onchain DEX data)"
        self.assertIn("Data provided by CoinGecko", memo(snap, "en"))
        self.assertIn("Data provided by CoinGecko", memo(snap, "id"))

    def test_missing_fields_say_unavailable_and_invent_nothing(self):
        en, idn = memo(empty_token(), "en"), memo(empty_token(), "id")
        self.assertIn("INSUFFICIENT DATA", en)
        self.assertIn("DATA TIDAK CUKUP", idn)
        self.assertIn("unavailable", en)
        self.assertIn("tidak tersedia", idn)
        self.assertIn("Price unavailable, so no price level", en)
        for text in (en, idn):
            self.assertNotIn("None", text)
            self.assertNotIn("$0", text)       # no fabricated zero price/liquidity
            self.assertNotIn("out of 100", text) if text is en else None

    def test_unverified_authority_not_rendered_as_revoked(self):
        snap = safe_token()
        snap["onchain"].update(mint_authority_verified=False, freeze_authority_verified=False)
        text = memo(snap)
        self.assertIn("not verified", text)
        self.assertNotIn("revoked (verified)", text)

    def test_levels_are_arithmetic_on_snapshot(self):
        text = memo(safe_token())  # price $0.20, liquidity $2,500,000
        self.assertIn("$0.15", text)           # -25%
        self.assertIn("$0.10", text)           # -50%
        self.assertIn("$1,250,000", text)      # half the liquidity
        self.assertIn("not predictions", text)

    def test_no_profit_language_anywhere(self):
        banned = ("guaranteed", "will go up", "buy now", "price target", "moon",
                  "pasti naik", "dijamin", "cuan pasti")
        for snap in (safe_token(), rug_shaped_token(), empty_token()):
            for lang in ("en", "id"):
                text = memo(snap, lang).lower()
                for word in banned:
                    if word == "will go up":  # appears only as "no view on whether..."
                        self.assertIn("no view on whether the price", text) if lang == "en" else None
                        continue
                    self.assertNotIn(word, text, (lang, word))

    def test_lp_lock_blind_spot_always_stated(self):
        self.assertIn("locked or burned", memo(safe_token(), "en"))
        self.assertIn("dikunci atau dibakar", memo(safe_token(), "id"))

    def test_bad_language_rejected(self):
        with self.assertRaises(ValueError):
            render_memo(safe_token(), score_token(safe_token()), lang="fr")

    def test_deterministic(self):
        self.assertEqual(memo(rug_shaped_token(), "id"), memo(rug_shaped_token(), "id"))


if __name__ == "__main__":
    unittest.main()
