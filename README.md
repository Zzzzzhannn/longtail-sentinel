# LongTail Sentinel

**Paste a Solana token. Get the evidence, not a vibe.**

A due-diligence agent for Solana long-tail tokens, built for the
**CoinGecko × Superteam Long Tail Hackathon — AI Agents track**. It reads
CoinGecko onchain DEX data and the mint itself on Solana, runs 11 mechanical
risk checks with hard caps a good average cannot hide, and writes a bilingual
(English / Bahasa Indonesia) risk memo where **every number names its source**
and everything it could not verify is listed as a finding, not smoothed over.
Then it can keep watching the token on its own and alert only when something
material changes.

Standard-library Python only. No `pip install`, no wallet, no account, no key
required to run it. Read-only, always.

> **The demo in one line.** CASH has a $137M FDV and a $2.67M deepest Orca
> pool — and a Token-2022 **permanent delegate** (an authority that can move
> or burn holder tokens without their signature) plus live mint and freeze
> authorities, verified on-chain. A liquidity rank calls that fine. LongTail
> Sentinel caps it at **24/100, EXTREME**, and shows its work. BONK, same
> code, same day: **88/100, LOW**, no hard flags — with holder concentration
> honestly marked unverified because the public RPC rate-limited it.

![CASH: 24/100 EXTREME, permanent delegate cap, both liquidity units shown](docs/screenshots/02-cash-extreme.png)

*Screenshots are the real UI on payloads recorded 2026-12-11 (fetch
timestamps visible in the page), re-rendered offline after the reserve-unit
correction described under Validation. Live runs show whatever the APIs
return now.*

## The problem, and who it is for

The user is a retail trader in Indonesia or anywhere else who gets a Solana
contract address from X, Telegram or a friend, usually with minutes to decide
and a chart designed to make them feel late. The traps that actually take
their money are mostly mechanical and mostly public: a live mint authority, a
permanent delegate, a transfer hook that can block sells, $31,439 of
token-side liquidity under a $36M FDV (a real token in our validation set),
volume manufactured by twelve traders (another one). Checking all of that by hand means a DEX
aggregator, an explorer, a Token-2022 extension decoder and the discipline to
know which reserve field means what — in a second language, under time
pressure.

Existing answers tend to fail in one of two directions: a single unexplained
"safety score" you cannot audit, or an LLM summary that sounds confident about
numbers it may have invented. This agent is deliberately neither. Scoring is
deterministic code with published weights and thresholds
([docs/METHODOLOGY.md](docs/METHODOLOGY.md)); the memo is generated from the
snapshot, so no figure can appear that an API did not return or that is not
labelled arithmetic on one; and missing data lowers confidence and caps the
band instead of passing silently.

It does not predict prices, does not recommend trades, and has no view on
whether anything will go up. Its claim is narrower and checkable: *these
mechanical risks were, or were not, visible in this public data at this time,
and here is the evidence.*

## What it does

**1. Check a token** (web UI, CLI, or library). One address in; out comes:

- a 0–100 score (100 = safest) and band — LOW / MODERATE / HIGH / EXTREME /
  INSUFFICIENT_DATA — plus a confidence figure (share of checks that had data);
- **hard flags first**: permanent delegate caps at 24, non-transferable at 19,
  active transfer hook at 49, live mint authority at 69, token-side liquidity
  under $5k at 34, a pool under 6 hours old at 37, unverified authorities at
  74, and more. Deep liquidity cannot average away a seizure key;
- 11 checks with evidence sentences in both languages: liquidity depth
  (absolute + vs valuation), pool concentration, pool age, volume sanity and
  a deepest-pool wash heuristic, buy–sell balance, holder concentration, mint
  authority, freeze authority, Token-2022 extensions, drawdown, volatility;
- an evidence table (figure · value · source), illustrative invalidation
  levels labelled as arithmetic, not advice, and a **"what we could NOT
  verify"** section — LP lock/burn, wallet linkage, team, CEX liquidity, the
  future — in every memo;
- a downloadable Markdown memo, identical in facts in English and Indonesian.

**2. Watch it between visits** — the agent behaviour, not just a lookup.
Rugs happen between checks: liquidity leaves, a null transfer-hook extension
gets a program set, a fee is raised. Watch mode re-checks a watchlist on a
schedule (or once, for cron) and writes a bilingual alert memo **only** on
material change: band change, a new hard flag, token-side liquidity down
≥30%, or an authority/extension change verified on-chain both times. Price
noise never alerts. A rate-limited, degraded check never overwrites the last
good baseline and never invents a change. Details:
[docs/WATCH.md](docs/WATCH.md).

![BONK: 88/100 LOW, no hard flags, concentration unverified](docs/screenshots/03-bonk.png)

![The same CASH memo in Bahasa Indonesia](docs/screenshots/04-cash-bahasa.png)

## Quickstart

Requires Python 3.11+. Nothing to install.

```bash
git clone https://github.com/Zzzzzhannn/longtail-sentinel.git
cd longtail-sentinel

# Web UI (then open the printed URL; example tokens are on the page)
python3 -m longtail_agent.server            # http://127.0.0.1:8765/

# CLI — BONK (deep, old, liquid)
python3 -m longtail_agent DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263

# CLI — CASH (Token-2022, permanent delegate), full memo in Indonesian
python3 -m longtail_agent CASHx9KJUStyftLFWGvEVf59SGeG9sh5FfcnZMVPCASH --lang id --memo

# CLI — a dead token from the validation set, machine-readable
python3 -m longtail_agent FuAXQAW9DEX7Jjez96NAfkcKCwfWYALgABBVSi9Npump --json

# Watch mode: baseline now, alert memos only on material change
python3 -m longtail_agent watch DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263 --interval 3600
# ...or a watchlist file (one mint address per line, # comments allowed):
#   echo DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263 > watchlist.txt
python3 -m longtail_agent watch --watchlist watchlist.txt --once   # cron-friendly

# Tests: 97, fully offline
python3 -m unittest discover -s tests

# Validation, re-scored from the recorded snapshots: zero requests
python3 validation/run_validation.py --offline
```

With a CoinGecko key (Analyst or any plan), copy `.env.example` to `.env` and
set `COINGECKO_API_KEY` / `COINGECKO_API_PLAN=analyst` — the same code
switches to the keyed CoinGecko onchain endpoints and labels the source
accordingly. Without one it runs on the public tier described next. Public
tiers are rate-limited, so responses are cached on disk (`.cache/`), calls are
spaced per host, and an HTTP 429 is a hard stop for that provider in that run —
the memo says what is unverified instead of hammering or guessing.

## How CoinGecko API is used

CoinGecko onchain DEX data is the core of the product: it is the only market
source, and 7 of the 11 checks are built directly on it.

| Endpoint (network = `solana`) | What we take | Checks it feeds |
|---|---|---|
| `GET /networks/solana/tokens/{address}` | price, FDV, market cap, **`total_reserve_in_usd`**, 24h volume, holder count when the tier returns it, CoinGecko coin id | liquidity depth, liquidity vs valuation, turnover |
| `GET /networks/solana/tokens/{address}/pools?include=dex&page=1` | per-pool `reserve_in_usd`, 24h volume, buys/sells/**unique buyers/sellers**, price change, `pool_created_at`, DEX | pool concentration, pool age, wash heuristic, buy–sell balance |
| `GET /networks/solana/pools/{pool}/ohlcv/day` | 90 daily candles for the deepest pool, token side selected explicitly | drawdown, volatility, UI chart |

Two tiers, same resource model, honestly labelled in every output:

1. **`COINGECKO_API_KEY` set** → CoinGecko API onchain endpoints:
   `https://api.coingecko.com/api/v3/onchain` with `x-cg-demo-api-key` for
   demo, `https://pro-api.coingecko.com/api/v3/onchain` with
   `x-cg-pro-api-key` for paid plans including **Analyst**
   (`COINGECKO_API_PLAN=analyst`). Hosts, headers and paths were verified
   against docs.coingecko.com on 2026-12-11. Straight about the state of it:
   we did not hold a CoinGecko key while building. The hackathon Analyst
   access form was submitted on 2026-12-11 and the Analyst key arrived the
   same day (valid to 2026-12-31). The keyed path was then smoke-tested
   live on 2026-12-11 14:47 WIB (07:47 UTC): `GET /api/v3/ping` on
   `pro-api.coingecko.com` returned 200, and one real token fetch (BONK)
   came back under the source label "CoinGecko API onchain (analyst
   plan)" — price $0.0000018392, FDV/market cap $161,835,868, token-side
   total reserve $1,301,665, 24h volume $407,997, CoinGecko coin id
   `bonk`, 20 pools on the first page (deepest Bonk/USDC, $186,447), 90
   daily OHLCV candles, and 7,975 buys / 8,708 sells in 24h. The honest
   warnings stayed: this tier did not return a holder count, and pools
   are the first page only. That is one ping plus one token, not a
   re-validation — the demo and validation below remain the public tier,
   labelled as such.
2. **No key** → the GeckoTerminal public API
   (`https://api.geckoterminal.com/api/v2`), CoinGecko's onchain dataset,
   labelled everywhere as *"GeckoTerminal (CoinGecko onchain data, public
   tier)"*. This is the tier the screenshots, demo scores and validation were
   recorded on.

Attribution travels with the data: source label and fetch timestamp on the
page, per-check and per-figure in the memo, and a "Data provided by
CoinGecko" line on keyed runs.

Data semantics we had to get right, and did not at first (see Validation):
`total_reserve_in_usd` is, per CoinGecko's docs, "the total reserve of the
requested token only across all its pools, not both tokens in a pair", while a
pool's `reserve_in_usd` is both sides (TVL). The scorer uses the token-side
aggregate, displays pool TVL and the deepest pool next to it, and never mixes
the units in a ratio. Other live gotchas handled in code: unique
buyers/sellers are never summed across pools (that double-counts people), so
the wash heuristic runs on the deepest pool and says so; price-change
percentages describe the base token, so they are dropped when our token is the
quote side; pool age is phrased "as indexed by CoinGecko/GeckoTerminal",
because some creation times look re-indexed.

## How Solana is used

Market data cannot tell you whether somebody holds a key that can inflate,
freeze, tax or seize the token. That truth is read from the mint itself over
public Solana JSON-RPC (`https://api.mainnet-beta.solana.com` by default,
`SOLANA_RPC_URL` to change; one fallback on transport failure, never on 429):

| RPC method | What we take |
|---|---|
| `getAccountInfo` (jsonParsed) | program (SPL Token vs Token-2022), decimals, supply, **mint authority, freeze authority**, every Token-2022 extension with full state |
| `getTokenLargestAccounts` | largest token accounts and share of supply, for holder concentration |
| `getEpochInfo` | only when a transfer-fee config has older/newer fee pairs, to know which fee is actually in force |

Details that matter: a `None` authority means "revoked" **only** with its
explicit `*_verified` flag — unverified stays unverified and caps the band.
Token-2022 extensions are scored by capability, not name: permanent delegate,
non-transferable and pausable are severe; a transfer hook caps the score only
when a hook **program is actually set** (CASH's hook extension exists with
`programId: null` — a warning naming the authority that could set one later,
which is precisely what watch mode re-checks); transfer fees are scored from
the real basis-point rate; an extension type this tool does not recognise
costs points, because unknown is not safe. If a node returns raw mint bytes
instead of jsonParsed, we parse the mint layout and Token-2022 TLV ourselves.
Holder concentration reports the raw top-10, scores the ex-largest view (the
largest account is usually a pool vault), and lists "identity of the largest
account" under what could not be verified. No wallet, no signing, no
transactions — Solana is read, never written.

## Architecture

```
address ──► agent.analyze() ──┬─► coingecko.py   CoinGecko onchain / GeckoTerminal public
                               ├─► solana_rpc.py  mint, authorities, extensions, largest accounts
                               └─► scoring.py     11 checks + hard caps + confidence (deterministic)
                                        │
              ┌─────────────────────────┼──────────────────────────┐
          memo.py                   server.py                  watch.py
       EN/ID Markdown memo      stdlib web UI + JSON API    scheduled re-checks,
       (same evidence rows      (no CDN, no framework)      material-change alerts
        the UI renders)                                      __main__.py  CLI
```

- `http_client.py` / `cache.py` — per-host throttle, disk cache with TTL,
  429 as a hard stop, cache keys that can never contain an API key.
- One `TokenSnapshot` dict is the shared schema ([docs/SPEC.md](docs/SPEC.md));
  every field may be `None`, nothing is imputed, `sources` and `warnings`
  travel with the data. Partial failure is normal: if one provider
  rate-limits, the token is scored on what came back, with lower confidence.
  If everything fails, the answer is INSUFFICIENT_DATA, not a crash or a zero.
- Scoring has no wall clock (pool age is measured against the snapshot's
  `fetched_at`), so re-scoring a recorded snapshot months later gives the
  identical answer. That is what makes the validation auditable.
- 97 offline tests: synthetic fixtures for code paths, recorded real API
  payloads for parsers, regression tests for both bugs validation found.

## Scoring in brief

Weights: liquidity depth 18 · holder concentration 13 · mint authority 10 ·
Token-2022 extensions 10 · volume sanity/wash 10 · pool age 8 · drawdown 8 ·
pool concentration 6 · freeze authority 6 · volatility 6 · buy–sell balance
5. Sub-scores interpolate continuously (log scale for money and time) so there
are no cliffs at round numbers; hard caps then sit on top, because real losses
are not averages. Missing data never passes: unknown checks lower confidence,
confidence under 0.60 caps at 74, and too little evidence returns
INSUFFICIENT_DATA instead of a confident-looking number. Issuer-controlled
tokens (stablecoins, bridged majors) will score poorly on authority checks by
design, and the memo says so rather than keeping an allowlist — an allowlist
is exactly the unverifiable trust this tool exists to avoid. Full anchors,
rationale, biases and blind spots: [docs/METHODOLOGY.md](docs/METHODOLOGY.md).

## Validation — the honest headline

42 real Solana tokens (16 dead / 10 borderline / 16 surviving), labels fixed
by objective liquidity/volume rules **before the scorer existed**, candidates
ordered by SHA-256 of address so selection was scorer-blind, every snapshot
recorded in `validation/snapshots/`. Full report:
[validation/RESULTS.md](validation/RESULTS.md); dataset, funnel and biases:
[validation/README.md](validation/README.md).

- **42/42 scored, but on 8 of 11 checks.** Both public providers 429-stopped
  the recorded run, so drawdown, volatility and holder concentration are
  unverified for everyone (confidence 0.727), and the two documented rugs
  (LIBRA, HAWK) were not attempted. That sentence travels with every number.
- Separation: **AUC 0.9766 surviving-vs-dead** (0.9833 without a bridged-ZEC
  row the frame let through); 0 dead tokens LOW, 0 survivors HIGH/EXTREME.
- **The caveats, here and not buried:** labels made from today's
  liquidity/volume make this partly circular, and a **liquidity-only baseline
  scores AUC 1.0000** on these labels — close to arithmetic, since
  "surviving" requires ≥$100k liquidity. Structural features alone
  (authorities, extensions, age) manage 0.6094, and 0.4746 without age:
  most dead memecoins revoked their authorities and died of indifference.
  This set is a sanity test with named misses, not evidence of predictive
  power, and it cannot show label-separation beyond "liquidity low = dead".
- **What it does show** is the different question the agent answers: liquid
  survivors a liquidity rank waves through — BLUAI and a non-canonical DOGE
  with live mint authorities (capped 69), ZCAT taking 3% of every transfer,
  BLUAI's deepest pool doing 736 trades from at most 12 traders — plus CASH's
  permanent delegate at $137M FDV outside the set.
- **Misses, named:** APY (76 MODERATE on $2.33 of 24h volume) and CATGF (75 on
  $3.32) — clean, old, stranded, and indistinguishable from "quiet but sound"
  without the three missing checks. GIKO, borderline, 82 LOW on $252.44 of
  volume. A dead-market cap is the obvious fix; it is suggested by this
  sample, so it will be tested on fresh data, not tuned on this one.
- **Two bugs the run found, fixed with before/after kept visible:** zero-trade
  pools treated as missing data (dead tokens renormalised upward), and the
  reserve unit error — `max()` of token-side aggregate and pool TVL, larger
  for 40/42 tokens at a median 2.000×. CoinGecko's documentation settled the
  semantics; the correction moved no weight, anchor or cap (dead LOW 2 → 0,
  AUC 0.9297 → 0.9766, survivors' bands unchanged), but it was not blind —
  the direction was known from a sensitivity rescore — so these 42 cannot
  certify the corrected scorer. A fresh run after cooldown, filling the
  missing checks and scoring LIBRA/HAWK, is the real test.

## Bilingual, properly

English and Indonesian are rendered from the same score dict and the same
evidence strings emitted at scoring time, so the two versions cannot drift
apart in facts. Numbers are localised ($2,500,000 / $2.500.000; 12.5% /
12,5%). The Indonesian is written as Indonesian and keeps the terms Indonesian
traders actually use — *likuiditas, pool, holder, mint authority, slippage,
rug* — where translation would obscure them. `--lang id` on the CLI, EN/ID
toggle on the page (no second fetch, so no second slice of anyone's rate
limit), bilingual watch alerts.

## Configuration

All optional; see `.env.example`. Real environment variables win over `.env`.

| Variable | Default | Purpose |
|---|---|---|
| `COINGECKO_API_KEY` | — | switches market data to keyed CoinGecko onchain endpoints |
| `COINGECKO_API_PLAN` | `demo` | `demo`, or a paid plan name (`analyst`, `pro`, …) for the pro host/header |
| `SOLANA_RPC_URL` | `https://api.mainnet-beta.solana.com` | Solana JSON-RPC endpoint |
| `SOLANA_RPC_FALLBACK_URL` | `https://solana-rpc.publicnode.com` | one fallback on transport failure only |
| `LONGTAIL_CACHE_DIR` / `LONGTAIL_CACHE_TTL` | `.cache` / `300` | disk cache for public API responses |
| `LONGTAIL_REQUEST_DELAY` | `1.5` | minimum seconds between calls to one host |
| `LONGTAIL_HOST` / `LONGTAIL_PORT` | `127.0.0.1` / `8765` | web UI bind |
| `LONGTAIL_WATCH_STATE` | `.cache/watch-state.json` | watch-mode state file |

## Limits

- **LP lock or burn is not verified** — the largest known gap between a good
  score here and actual safety. Public aggregates plus plain RPC do not expose
  it reliably across every AMM, and we refuse to guess in the reassuring
  direction. It is printed in every memo.
- Token accounts are not people: supply split across fifty wallets looks
  cleaner than it is. Wallet clustering is out of scope and declared.
- The token-side reserve is a proxy for the quote-side bid in imbalanced
  concentrated-liquidity pools; pool composition on keyed CoinGecko tiers is
  the planned upgrade. Pools are the first page (20); OHLCV is the deepest
  pool's daily candles, so intraday wicks and off-page pools can hide.
- No team, socials, roadmap, audit, CEX liquidity or off-chain vesting data.
  A token can look clean here with a large unlock agreed in a spreadsheet.
- Young-but-legitimate launches score badly, on purpose: at three hours old a
  fair launch and a rug are observationally almost identical in public data.
  Read the check breakdown, not the band.
- Thresholds are judgement from exit-slippage arithmetic and observed ranges,
  not parameters fitted to a labelled corpus. We would rather publish
  defensible anchors than overfit 42 tokens and call it a model.
- Public tiers rate-limit. The agent caches, spaces calls and stops on 429;
  a keyed CoinGecko plan and a dedicated RPC are the production answer.

## Built during the hackathon

New project, built from scratch in December 2026 for CoinGecko × Superteam
Long Tail (AI Agents track): data layer, scorer, bilingual memo, web UI, CLI,
watch mode, validation dataset and this documentation. No template, no prior
codebase, no fabricated results — every figure in this README traces to
`validation/results.json`, the recorded snapshots, or the recorded demo
payloads behind the screenshots. Demo script:
[docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

## Disclaimer

Not financial advice, and not a recommendation to buy or sell anything.
Long-tail tokens can lose most or all of their value quickly, including ones
that score well here. A score describes mechanical risk visible in public
data at one moment; authorities, fees and liquidity can change minutes later.
Verify anything that matters yourself before risking money.

*Data provided by [CoinGecko](https://www.coingecko.com/) — onchain DEX data
(GeckoTerminal public tier when no key is set). On-chain data: Solana
JSON-RPC. Built by [Zzzzzhannn](https://github.com/Zzzzzhannn). MIT licence —
see [LICENSE](LICENSE).*
