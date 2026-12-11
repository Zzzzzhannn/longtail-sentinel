"""LongTail Sentinel: grounded due diligence for Solana long-tail tokens.

CoinGecko onchain DEX data at the core, public Solana JSON-RPC for mint
truth, deterministic scoring, bilingual (EN/ID) memos where every number
names its source. Standard library only, read-only, no wallet, no keys
required (a CoinGecko key upgrades the data tier automatically).

    from longtail_agent import analyze
    result = analyze("DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263")  # BONK
"""

from .agent import InvalidAddress, analysis_payload, analyze, validate_address
from .memo import render_memo
from .scoring import score_token

__version__ = "0.1.0"
__author__ = "Zzzzzhannn"
__all__ = ["analyze", "analysis_payload", "validate_address", "InvalidAddress",
           "score_token", "render_memo", "__version__"]
