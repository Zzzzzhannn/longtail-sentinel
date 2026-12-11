# Product spec — LongTail Sentinel (working name)

Solana token due-diligence agent for CoinGecko x Superteam Long Tail, AI Agents track.
Paste a Solana token address -> grounded bilingual (EN/ID) risk memo where every number
names its source. Python 3.11+ STANDARD LIBRARY ONLY (judge runs it with no pip install).

## Verified listing requirements (superteam.fun, read 11 Dec 2026)
- Working build built during hackathon (from 1 Dec); CoinGecko API data core; uses Solana
  (onchain data is enough); public GitHub repo; demo video <=3 min; README with setup,
  .env.example (no real keys), "How Coingecko API is used", "How Solana is used",
  2-4 screenshots/GIFs; CoinGecko data attributed wherever shown.
- Judges: usefulness, CoinGecko data at work, works end to end from README, meaningful
  Solana use, clear UX/demo. Track lens: acts reliably on its own, answers grounded.
- Never commit keys; fabricated results disqualify. Not a reskinned template.

## Data strategy
Core = CoinGecko onchain DEX data. Client order:
1. If COINGECKO_API_KEY set: CoinGecko API onchain endpoints
   (api.coingecko.com/api/v3/onchain/... with x-cg-demo-api-key, or pro-api host +
   x-cg-pro-api-key if COINGECKO_API_PLAN=pro/analyst — verify exact hosts/headers from docs).
2. No key: GeckoTerminal public API (CoinGecko's onchain dataset, same resource model),
   clearly labeled in output as "GeckoTerminal (CoinGecko onchain data, public tier)".
This keeps the demo live today and upgrades automatically when the Analyst key arrives.
Supplement: public Solana JSON-RPC (mint/freeze authority, Token-2022 extensions, supply,
largest accounts). DexScreener only as optional cross-check if easy; not required.
Cache responses on disk (.cache/, TTL), respect rate limits, stop/back off on 429, never hammer.

## Shared schema (all modules code against this)

`TokenSnapshot` = plain dict (JSON-serializable), every field may be None if unavailable;
NEVER invent a value. `sources` maps field-group -> source label + fetched_at ISO.

{
 "address": str, "network": "solana",
 "name": str|None, "symbol": str|None,
 "price_usd": float|None, "fdv_usd": float|None, "market_cap_usd": float|None,
 "total_reserve_usd": float|None,          # liquidity across pools (CoinGecko)
 "volume_24h_usd": float|None,
 "price_change_pct": {"m5":..,"h1":..,"h6":..,"h24":..},
 "transactions_24h": {"buys": int|None, "sells": int|None, "buyers": int|None, "sellers": int|None},
 "pools": [ { "address": str, "dex": str|None, "name": str|None,
              "reserve_usd": float|None, "volume_24h_usd": float|None,
              "created_at": str|None, "price_change_24h_pct": float|None,
              "transactions_24h": {...} } ],   # sorted by reserve desc
 "ohlcv_daily": [ [ts, o,h,l,c,v], ... ],       # top pool, if available
 "onchain": {
   "program": "spl-token"|"token-2022"|None,
   "decimals": int|None, "supply": float|None,
   "mint_authority": str|None, "freeze_authority": str|None,   # None = revoked ONLY if verified; use "unknown" sentinel? NO: use *_verified booleans
   "mint_authority_verified": bool, "freeze_authority_verified": bool,
   "extensions": [str],            # Token-2022 extension names present
   "transfer_fee_bps": int|None, "permanent_delegate": str|None,
   "largest_accounts": [ {"address": str, "amount": float, "pct_supply": float} ],
   "holder_count": int|None        # only if a real source provides it
 },
 "sources": { "market": {"label": str, "fetched_at": str}, "onchain": {...} },
 "warnings": [str]                 # partial-data notes, honest
}

## Scoring (longtail_agent/scoring.py)
`score_token(snapshot) -> dict`:
{ "score": 0-100 (100 = safest) or None if too little data,
  "band": "LOW"|"MODERATE"|"HIGH"|"EXTREME"|"INSUFFICIENT_DATA",
  "confidence": 0-1 (share of checks that had data),
  "checks": [ {"id","label_en","label_id","points","max_points","status": "pass|warn|fail|unknown",
               "evidence_en","evidence_id","source"} ],
  "hard_flags": [str ids], "unverified": [str] }

Checks must include: liquidity depth (absolute + vs FDV), pool concentration (top pool share),
pool age, volume/liquidity sanity + wash heuristic (volume per unique trader / tx),
buy-sell balance, holder concentration ex-largest-pool-like accounts (honest method note),
mint authority, freeze authority, Token-2022 dangerous extensions (permanent delegate,
transfer fee, transfer hook), price drawdown from OHLCV high, volatility.
Hard caps: e.g. live mint authority + thin liquidity cannot score "LOW" risk. Methodology
documented in docs/METHODOLOGY.md with weights and rationale. No profit promises.

## Memo (longtail_agent/memo.py)
`render_memo(snapshot, score, lang="en"|"id") -> str` (Markdown).
Verdict first, strongest points for/against, evidence table with source per figure,
illustrative risk levels (e.g. invalidation = -X% / liquidity floor) clearly labeled
illustrative not advice, "what we could NOT verify", CoinGecko attribution line, timestamp.
Deterministic template + rules (no LLM key needed to run; optional LLM polish is out of scope).

## Interfaces
- longtail_agent/coingecko.py: `fetch_market(address) -> dict` (market part of snapshot)
- longtail_agent/solana_rpc.py: `fetch_onchain(address) -> dict` (onchain part + warnings)
- longtail_agent/agent.py: `analyze(address) -> {"snapshot":..,"score":..}` merges + caches
- CLI: `python3 -m longtail_agent <address> [--lang id] [--json]`
- Web: `python3 -m longtail_agent.server` stdlib http.server, one page, paste address,
  EN/ID toggle, score gauge, evidence table, attribution. No external CDN assets.

## Validation (validation/)
Real labeled set of Solana tokens with known outcomes (dead/rugged/illiquid vs surviving
liquid), addresses verified from public data, labels defined by objective criteria stated
up front (e.g. current liquidity/volume thresholds + age), run scorer, report confusion
matrix / AUC-ish separation honestly including misses. Reproducible script + recorded
results JSON with date. NO fabricated backtest; survivorship/look-ahead limits stated plainly
(scoring today's snapshot of dead tokens is partly circular — say so, and mitigate where
possible, e.g. authority/extension/concentration features that predate death).

## Rules
$0, read-only, no wallets/keys/transactions, no X posting, no new accounts. Env vars only
for keys. Tests must run offline (fixtures). English code/docs; memo EN+ID.
