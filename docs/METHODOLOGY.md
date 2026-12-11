# Methodology — how the risk score is built, and what it cannot do

This document describes exactly what `longtail_agent/scoring.py` does. If the two ever
disagree, the code is the truth and this file is a bug.

## What the score is, and is not

The score (0–100, 100 = safest) measures **mechanical risk visible in public data at one
moment**: can you get out, can somebody inflate/freeze/seize the token, how concentrated is
supply, how young and how violent is the market. It is deliberately **not**:

- a prediction of price direction (it contains no bullish/bearish view at all),
- a judgement of the team, product, community or roadmap,
- a safety guarantee. A token can score well and still go to zero because nobody wants it,
  because liquidity is pulled (see *LP lock* below), or because a key we cannot see is abused.

Bands: **LOW ≥ 80 · MODERATE 60–79 · HIGH 38–59 · EXTREME < 38 · INSUFFICIENT_DATA** when
there is too little evidence to band honestly (see *Missing data*).

The target universe is Solana long-tail tokens — memecoins and small DEX-traded tokens.
Issuer-controlled instruments (fiat stablecoins, tokenised equities, wrapped assets) will
score poorly on authority checks *by design*: for them a live mint authority is the product,
not a trap. The memo says so in the evidence line rather than special-casing a list of
"known good" addresses, because an allowlist is exactly the kind of unverifiable trust this
tool exists to avoid.

## Design principles

1. **Every number names its source.** Each check carries the source label recorded in the
   snapshot (CoinGecko onchain DEX data, or GeckoTerminal public tier when no key is set, and
   Solana JSON-RPC for on-chain facts). Derived numbers say they are derived.
2. **Missing data never passes.** A check without data is `unknown`, lowers confidence, and
   some unknowns cap the band outright. We would rather print INSUFFICIENT_DATA than a
   confident-looking number built on three fields.
3. **Severe facts cannot be averaged away.** Weighted averages let deep liquidity "pay for" a
   permanent delegate. Real losses do not work that way, so hard caps (below) sit on top of
   the weighted score.
4. **No cliffs at round numbers.** Sub-scores interpolate continuously between anchor points
   (log-scale for money and time), so $99k of liquidity is not treated very differently from
   $101k. The anchors below are the actual ones in the code.
5. **Deterministic and reproducible.** No LLM, no randomness, no wall clock: pool age is
   measured against the snapshot's `fetched_at`, so re-scoring a recorded snapshot months
   later gives the identical answer. That is what makes the validation set auditable.

## Weights

| Check | Weight | Why this weight |
|---|---:|---|
| Liquidity depth (absolute 12 + vs valuation 6) | 18 | The single best predictor of whether an exit exists at all. Everything else is secondary if you cannot sell. |
| Holder concentration | 13 | A few accounts holding most of supply can end the market in one transaction, even with revoked authorities. |
| Mint authority | 10 | Unlimited dilution at one key's discretion. |
| Token-2022 dangerous extensions | 10 | Permanent delegate / hook / fee can seize, block or tax holders; classic SPL mints get full marks because the capability does not exist. |
| Volume sanity + wash heuristic | 10 | Catches both dead markets and manufactured activity, the two ways volume lies. |
| Pool age | 8 | Time survived is real evidence; hours-old pools have none. Capped weight because old ≠ safe (dead tokens are old too). |
| Drawdown from OHLCV high | 8 | Where the token sits in its own history; −95% tokens rarely recover, and the figure disciplines "it's cheap now" reasoning. |
| Pool concentration | 6 | Single-pool dependence is normal on Solana, so this penalises rather than condemns. |
| Freeze authority | 6 | Can block individual sellers; less total than mint, and common in legitimate regulated tokens. |
| Volatility | 6 | Position-sizing reality, not fraud evidence — hence modest. |
| Buy–sell balance | 5 | Counts, not value, over 24h: the weakest signal here, weighted accordingly. |
| **Total** | **100** | |

Check status: `pass` ≥ 75% of scorable points, `warn` ≥ 40%, else `fail`; `unknown` when
nothing was scorable. `max_points` in the output is the *scorable* maximum (a liquidity check
with no FDV reports 12, not 18), except that a fully unknown check keeps its full weight so
consumers never divide by zero.

## Thresholds, check by check

### Liquidity depth (18)
Absolute (12 pts, log interpolation): $500 → 0 · $5k → 3 · $25k → 6 · $100k → 8.5 ·
$500k → 10.5 · $2M → 12. Rationale, in exit terms: under ~$5k there is no realistic retail
exit; at $25k a $1k sell is already several percent of the pool; $100k is workable for
long-tail size; above $500k slippage stops being the dominant risk, so the curve flattens
instead of rewarding whales forever.

Versus valuation (6 pts, liquidity ÷ FDV, market cap if FDV is missing): 0.1% → 0 · 0.5% → 1 ·
1% → 2 · 3% → 3.5 · 8% → 5 · 20% → 6. A $10M FDV on $50k of liquidity is a valuation nobody
can actually realise. **Correction for big tokens:** absolute depth dominates at scale — $2M of
liquidity is a real exit even at 0.05% of a multi-billion FDV — so the ratio sub-score is
floored at 3/6 above $500k liquidity and 4/6 above $1M. Without this, the check would punish
the most liquid tokens on Solana, which is the opposite of its job.

**Which liquidity figure? Two units, never mixed (corrected 11 Dec 2026).** This
section used to say `max(token aggregate, sum of pool reserves)`, adopted after live cases
where the token-level `total_reserve_in_usd` was smaller than the deepest single pool
(PINO $55,930 vs $93,420; CASH $436,139 vs $2,671,759) and read as an indexing
inconsistency. The validation run then showed the pool sum larger for 40/42 tokens,
median 2.000×, and 1.95–1.99× even for single-pool tokens, where there is nothing to sum
and no lag to blame. CoinGecko's documentation, checked the same day, settles it:

- `total_reserve_in_usd` "**represents the total reserve of the requested token only
  across all its pools, not both tokens in a pair**"
  (<https://docs.coingecko.com/reference/tokens-data-contract-addresses-multi.md>), and
  their onchain guide's common-patterns table says token liquidity =
  `total_reserve_in_usd`, pool liquidity = `reserve_in_usd`
  (<https://docs.coingecko.com/docs/querying-onchain-data>).
- For pool `reserve_in_usd` the docs give no prose definition — that silence is worth
  stating — but their own worked example does the arithmetic: base-token liquidity
  $5,248.99 + quote-token liquidity $112.11 = `reserve_in_usd` $5,361.10. Both sides.
  Pool reserve is TVL.

So the two fields are different units, an aggregate below the deepest pool is expected,
and `max()` was a unit error that systematically picked the larger unit. The rule now,
with the reasoning a reader can check rather than trust:

1. **Scored liquidity = the token-side aggregate** whenever the API returns it. One
   documented, consistent definition for every token, covering all pools rather than a
   first page; the unit exit slippage scales with (on a balanced constant-product pool
   the token side equals the quote side at spot, and selling 5% of one side moves spot
   price ~9% — TVL counts the tokens you are selling as if they were the bid); and
   liquidity ÷ FDV becomes the share of supply value actually sitting in pools. It also
   refuses stranded reserves a seller cannot necessarily hit: in validation, returned
   pool TVL ran up to 20.2× the aggregate (HOLO, 18 of 20 pools with zero trades).
   Thresholds above and the $5k/$25k caps are therefore token-side dollars — roughly
   double them for balanced-pool TVL. No threshold was moved by this correction; the
   anchors were written in exit terms, and this is the unit those terms describe.
2. **Fallback only when the aggregate is missing: half the returned pool TVL**, flagged
   derived. Half, not the raw sum, so the fallback stays in the thresholds' one-sided
   unit (exact for balanced pools, an approximation otherwise) instead of rewarding
   missing data with the larger unit.
3. **Both figures, plus the deepest pool, are always displayed** — check evidence,
   evidence table and UI stat. CASH is why: $436,139 token-side scored, $2,775,388 of
   returned pool TVL, deepest Orca pool $2,671,759. Hiding the pool would under-read a
   deep market; scoring the TVL would over-read stranded ones. The memo says which is
   which and why.
4. **Ratios stay in their own unit.** Pool concentration is pool TVL among itself
   (below). Turnover is volume ÷ returned pool TVL, the conventional unit its anchors
   were set in: CASH's $7.17M of 24h volume is 2.58× its pool TVL (busy) but 16.4× its
   token-side reserve, which across units would have fired the extreme-churn hard cap
   on a deep Orca pool. The wash heuristic already used the deepest pool's own reserve.

Honest limits of the scored figure: in an imbalanced concentrated-liquidity pool the
token side is a *proxy* for the quote-side bid a seller actually hits, not the bid
itself — it can understate a USDC-heavy pool and overstate a token-heavy corpse, and
the public tier does not return pool composition to do better (CoinGecko's
`include_composition` on keyed tiers is the obvious upgrade). The aggregate is also
only as good as the indexer's pool coverage, and validation's recorded pools were
requested with `include_inactive_source=true`, so TVL sums there may include pools the
product's default query would not show; the scored aggregate is unaffected by that
query difference. This was a semantics correction grounded in the provider's
documentation, applied after validation exposed the unit error and disclosed with
before/after numbers in `validation/RESULTS.md` — not a threshold tuned to the sample,
and the sample can no longer be called untouched by it. Fresh data is the real test.

### Pool concentration (6)
Largest pool's share of the **returned pools' TVL** (pool reserves among themselves,
one unit; first page only, which the evidence says): 40% → 6 · 60% → 5.2 · 75% → 4.4 · 90% → 3.4 ·
100% → 2.5. One pool is the norm for a young Solana token, so 100% loses about half the
points, not all of them. What it flags is dependence on one pool and whoever funds it.

### Pool age (8)
Oldest known pool, age at fetch time (log): ~1h → 0 · 1d → 1.5 · 7d → 3.5 · 30d → 5.5 ·
90d → 7 · 365d → 8. Pool age is not token age — a token can be re-pooled, and the memo says
so — but a pool that has survived months of selling is evidence a hours-old pool cannot offer.
Dates are phrased "**as indexed by CoinGecko/GeckoTerminal**": some returned `pool_created_at`
values look re-indexed rather than original, so the date is the indexer's record, not chain
truth, and an implausibly young date on an old token should be read that way.

### Volume sanity / wash heuristic (10)
Turnover (5 pts, 24h volume ÷ returned pool TVL — both sides, see *Which liquidity
figure?*; twice the token-side aggregate, labelled derived, if no pools came back; log): 0.001× → 0 · 0.01× → 1.5 · 0.05× → 3.5 ·
0.2×–2× → 5 · 5× → 3.5 · 15× → 1.5 · 50× → 0. Both tails are bad: near-zero is a dead market;
many multiples of the entire pool changing hands daily is churn a retail crowd does not
produce. The plateau is wide because concentrated-liquidity pools (Orca/Meteora-style) can
legitimately turn over several times their reserves.

Wash heuristic (5 pts, deductions): trades per trader > 3 / > 5 / > 10 (−0.8 / −1.8 / −3);
average trader moving > 20% of the pool per day on > $25k volume (−1.5); > $50k of
volume from fewer than 20 traders (−1.5); fewer than 20 trades or under $1k volume caps the
sub-score at 2.5 (too little activity to read a pattern into — dead tokens should not collect
free "no wash trading detected" points). Trader count is buyers + sellers, which double-counts
wallets that did both, so it is an *upper bound* on unique traders and the heuristic is
conservative in the token's favour.

**Scope: the deepest pool, and why (fixed 11 Dec 2026, before validation was run).** On the
public tier, token-level unique buyers/sellers are always null — the data layer refuses to sum
uniques across pools, because that double-counts people — so the original token-level version
of this heuristic silently never ran on live data; the check was turnover-only in practice.
The heuristic is now scored on the **deepest pool** (largest reserve): its own 24h volume,
trades, buyers and sellers, with the 20% test against its own reserve, labelled "deepest pool
only" / "pool terdalam saja" in both evidence lines. Turnover stays token-level (total volume
÷ returned pool TVL). Honest limits of the fix: the deepest pool need not be the most active one,
manufactured activity in a shallower pool is invisible to this check, and a token whose deepest
pool is quiet while a shallow pool churns will look calmer here than it is — the token-level
turnover tail (> 15× caps) is the backstop, not a full answer. Fallback: if the deepest pool
lacks trader counts, token-level counts are used **only** when the API itself returned unique
buyers/sellers (a paid tier may; summed buys/sells with null uniques never qualify), and the
evidence says which scope was used. If neither exists, the heuristic is not scored and
confidence drops. Thresholds were not changed by this fix — only the scope the data actually
supports. One follow-on bug, found by the validation run itself and fixed the same day (before/
after numbers in `validation/RESULTS.md`): a deepest pool with **zero** trades was treated as
"counts unavailable", dropping the sub-score and renormalising dead tokens upward. Zero is
data — it now takes the existing low-activity cap (2.5/5).

**Known false positives, stated in every memo:** market makers, arbitrage bots between pools,
and liquidation/rebalancing flow all trade often and look automated — because they are. High
trades-per-trader on a token with several pools and a CEX listing is usually arbitrage, not
wash trading. This check can raise a question; it cannot answer it. That is why it is 5 points
of a 10-point check and never a hard cap on its own (only extreme turnover > 15× caps).

### Buy–sell balance (5)
Distance of the buy share from 50% over 24h: ≤10 pts of distance → 5 · 20 → 4 · 30 → 2.5 ·
40 → 1.2 · 50 → 0; capped at 2.5 when there were under 20 trades. Counts, not value: one
large sell can outweigh many small buys, and the evidence line says exactly that.

### Holder concentration (13)
From Solana RPC largest token accounts. **The honest-method problem:** the largest account is
usually the pool vault, a bonding curve, an exchange hot wallet or a burn account — scoring it
as "one whale holds 45%" would condemn nearly every healthy memecoin, since most supply
sitting in the LP is what you *want*. But we generally cannot prove the largest account is a
pool (a pool's token vault is not the pool address in the market data), so silently excluding
it would hide the case where it really is the deployer.

What we do instead, all of it printed in the memo:

- report the largest account, whether it matches a known pool address, and the **raw** top-10;
- score the **ex-largest** view: next 10 accounts (8 pts: 10% → 8 · 20% → 6.5 · 30% → 5 ·
  45% → 3 · 60% → 1.2 · 80% → 0) and the largest of those (5 pts: 2% → 5 · 5% → 4 · 10% → 2.5 ·
  20% → 1 · 35% → 0);
- deduct 2 points when the excluded account holds over half the supply *and* is unidentified,
  because that uncertainty is itself risk;
- list "identity of the largest account" under *what we could NOT verify*.

Limits that remain: token accounts are not people. One person can split supply across fifty
wallets (concentration looks better than it is — the dangerous direction), and one exchange
account can represent thousands of users (looks worse than it is). Wallet-clustering analysis
(funding-source graphs) is the real fix and is out of scope here; we declare the blind spot
instead of pretending the top-10 list is a cap table. RPC also returns only the largest
accounts, so the tail of the distribution and a true holder count are usually unavailable —
holder count is reported only when a source actually provides it, never estimated.

### Mint authority (10) and freeze authority (6)
Binary, verified on-chain: revoked = full points, live = zero, unverified = `unknown`
(never read as revoked — the snapshot schema carries explicit `*_verified` booleans for
exactly this). No partial credit: a mint authority held by a "trusted" key is still a key
that can be sold, phished or subpoenaed, and we cannot audit trust from RPC.

### Token-2022 extensions (10)
Classic SPL Token = 10/10 (the capabilities do not exist). Token-2022 starts at 10 and loses
points per extension, matched on normalised names so RPC spellings agree:

- **Severe (−10):** permanent delegate (move/burn holder tokens without their signature),
  non-transferable, pausable transfers.
- **High (−6):** an *active* transfer hook — a hook program actually set (custom program on
  every transfer; can block sells — the modern honeypot), default account state (accounts may
  start frozen).
- **Transfer hook present ≠ active.** Verified live 11 Dec 2026 on CASH: the `transferHook`
  extension exists with `programId: null`. No program set means no custom logic runs on
  transfers today, so the −6 and the 49 hard cap are gated on `transfer_hook_program` being
  set. Present-but-null is a warning instead: **−2** when a hook authority is recorded in
  `extension_details` (that key, named in the evidence, could point the hook at a program
  later — precisely what watch mode re-checks), **−0.5** when no authority is recorded either.
  A snapshot that never recorded the program id at all is *unverified* (**−3**, no cap, no
  pass): we do not assume either state.
- **Medium (−2):** mint close authority, scaled UI amount (displayed amounts rescalable).
- **Low (−0.5):** interest-bearing config, confidential transfers.
- **Transfer fee:** scored from the actual rate — 0 bps −1 (the config usually lets an
  authority raise it later) · 50 bps −2 · 200 −4 · 500 −6.5 · 2000 −9 · 10000 −10. A fee
  extension whose rate was not returned costs 3 and is flagged as unknown-rate.
- **Unrecognised extension (−1.5):** a newer extension type this tool does not know is not
  evidence of safety. Metadata/grouping extensions are the only ones treated as benign.

Caveat: a transfer hook is not automatically malicious (royalties, compliance, game logic are
real uses) — but its program can usually be upgraded or repointed, and auditing that program
is beyond public-data due diligence. We cap and explain rather than accuse.

### Drawdown (8) and volatility (6)
Drawdown: last daily close versus the highest daily high **in the OHLCV window the API
returned** (0% → 8 · 20% → 7 · 40% → 5.5 · 60% → 4 · 80% → 2 · 90% → 1 · 97% → 0; minimum 3
candles). Not an all-time high, and one thin-pool wick can set the high — both caveats are in
the evidence line. Volatility: standard deviation of daily log returns (3% → 6 · 6% → 5 ·
10% → 4 · 18% → 2.5 · 30% → 1.2 · 50% → 0; minimum 5 closes), with the worst single day
reported. Daily candles hide intraday swings, which on thin pools are usually the bigger ones.

## Hard caps

Applied after the weighted score; the lowest applicable cap wins, and rounding can never lift
a token above its cap. Every triggered cap is printed in the memo with its reason.

| Cap | Condition |
|---:|---|
| 19 | Non-transferable |
| 24 | Permanent delegate present |
| 29 | Transfer fee ≥ 20% |
| 34 | Transfers pausable · live mint authority on < $25k token-side liquidity · token-side liquidity < $5k · token-side liquidity < 0.3% of valuation (and < $500k) · ex-largest top-10 ≥ 60% |
| 37 | Oldest pool < 6 hours |
| 49 | Transfer hook **active** (hook program set; present-but-null does not cap) · oldest pool < 24 hours |
| 54 | Transfer fee ≥ 5% · token-side liquidity < $25k · ex-largest top-10 ≥ 45% · 24h volume > 15× returned pool TVL |
| 64 | Mint **and** freeze authority live |
| 69 | Mint authority live · oldest pool < 7 days |
| 74 | Freeze authority live · authorities unverified · confidence < 0.60 |

Read as sentences: *a token somebody can seize tokens from is EXTREME no matter how liquid it
is; a live mint authority can never be LOW; unverified authorities can never be LOW either;
nothing hours old has earned a good band yet.*

## Missing data and confidence

Confidence = mean over the 11 checks of (scorable points ÷ full weight), so a half-scored
check counts half. The headline score is earned ÷ scorable points — otherwise a token would be
punished twice for one missing API field — **but** confidence < 0.60 caps the score at 74,
unverified authorities cap at 74, and below confidence 0.40 or fewer than 4 checks with any
data the result is `INSUFFICIENT_DATA` with `score: None`. Absence of data is reported as a
finding, not smoothed over: for a token asking strangers for money, "the APIs return almost
nothing about it" is information.

## What this tool cannot verify (printed in every memo)

- **LP lock or burn.** The classic rug is pulling liquidity, and public DEX aggregates plus
  plain Solana RPC do not reliably expose LP lock/burn status and duration across every AMM
  (each has different LP mechanics; some "burned" claims are a lock with a short fuse, some
  locks are a contract the deployer controls). We refuse to guess from heuristics that would
  be wrong in the reassuring direction. This is the largest known gap between a good score
  here and actual safety, and it is why the memo's illustrative levels include a liquidity
  floor to re-check, not just price levels.
- **Wallet linkage** (fifty wallets, one person), **largest-account identity**, **true holder
  count** — see holder concentration.
- **Team, socials, roadmap, audits.** Off-chain claims are not read at all.
- **CEX/off-chain liquidity, market-maker deals, off-chain vesting/unlock schedules.** A token
  can look clean on DEX data with a large unlock agreed in a spreadsheet.
- **The future.** Authorities can be used, fees raised, liquidity pulled minutes after the
  snapshot. The memo is timestamped and says to re-run.

## Known biases and failure modes

- **Survivor-shaped thresholds.** Liquidity and age anchors reflect what surviving long-tail
  tokens look like, so the score partly measures "resembles a survivor today", not "will
  survive". The validation set states its own circularity limits; authority, extension and
  concentration features are the ones that genuinely predate outcomes.
- **Young-but-legitimate tokens score badly.** A fair launch three hours old *should* come
  back HIGH/EXTREME from this tool: at that age a fair launch and a rug are observationally
  almost identical in public data. Users who trade launches should read the check breakdown,
  not the band.
- **Dead-but-clean tokens.** Revoked authorities and no extensions earn 26 points forever;
  liquidity, turnover and drawdown checks plus the < $5k token-side cap are what drag corpses down. A
  dead token with $30k+ of forgotten token-side liquidity can still land in MODERATE
  when drawdown/concentration data is missing (validation: APY 76, CATGF 75).
- **FDV games.** Inflated supply with a tiny float distorts the liquidity ratio (in the
  penalising direction, at least); a low FDV from a stale price can flatter it.
- **Single-source market data.** If CoinGecko/GeckoTerminal indexing lags a new pool or
  misprices a thin one, the memo inherits it. Source labels and fetch timestamps are printed
  so a reader can check the same figures at the same place.
- **Thresholds are judgement, not fitted parameters.** They were set from exit-slippage
  arithmetic and observed long-tail ranges, not trained on a labelled corpus — a corpus big
  enough to train on, with point-in-time snapshots, is exactly what public tiers do not
  provide. We would rather publish defensible anchors than overfit a few dozen tokens and
  call it a model.

## Bilingual output

English and Indonesian memos are rendered from the same score dict and the same evidence
strings produced by the scorer (each check emits both languages at scoring time), so the two
versions cannot drift apart in facts. Numbers are localised ($2,500,000 / $2.500.000;
12.5% / 12,5%). The Indonesian is written as Indonesian, not translated word-for-word, and
keeps the terms Indonesian traders actually use untranslated where translation would obscure
them (*likuiditas*, *pool*, *holder*, *mint authority*, *slippage*, *rug*).

## Not financial advice

Nothing here recommends buying or selling anything, and the illustrative invalidation levels
in the memo are arithmetic on the snapshot (−25%/−50% price, half-liquidity floor, a
constant-product exit-size approximation labelled as such), not targets or predictions. The
tool has no view on whether any price will go up. Its only claim is narrower and checkable:
*these mechanical risks were, or were not, visible in this public data at this time, and here
is the evidence.*
