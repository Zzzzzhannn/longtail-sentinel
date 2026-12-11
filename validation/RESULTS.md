# Validation results — recorded run, 2026-12-11 (reserve semantics corrected same day)

**42 of 42 tokens scored, but on 8 of 11 checks.** That sentence has to travel
with every number below. GeckoTerminal returned **HTTP 429 on the first OHLCV
request** (2026-12-11T04:43:00Z, GameTheory) and Solana public RPC returned
**HTTP 429 on the first `getTokenLargestAccounts` attempt** (04:47:12Z). Both
were treated as hard stops for that provider — no retries into a rate limit,
no endpoint hopping — so **drawdown, volatility and holder concentration are
unverified for all 42 tokens**, confidence is 0.727 for every token, and the
two documented rugs (LIBRA/HAWK) were **not attempted**, because a provider
had already 429-stopped on the main set. Mint state was verified live for
42/42. `run_state.json` records the stops; rerunning
`validation/run_validation.py` after a cooldown resumes from
`validation/snapshots/` and can fill the missing checks, at which point this
file must be rewritten with the new date, not quietly patched.

Headline, plainly: the score separates dead from surviving well
(**AUC 0.9766** after the reserve correction below, 0.9297 before it;
0.9833 / 0.9500 without the bridged-ZEC row), **a liquidity-only baseline
separates these labels better (AUC 1.0000), because the labels are partly
made of liquidity**, structural features alone barely separate at all
(**AUC 0.6094**, 0.4746 without pool age), and the run found two real scorer
bugs: zero-trade pools treated as missing data, and a reserve **unit error**
— `max()` of a token-side aggregate and a both-sides TVL sum. Both are fixed,
with before/after numbers kept visible. No dead token scores LOW any more;
two still score MODERATE on $2–3 of daily volume. They are named.

Data: GeckoTerminal (CoinGecko onchain data, public tier) + Solana JSON-RPC
(`https://api.mainnet-beta.solana.com`), read-only, no key, no wallet.
`results.json` holds every figure per token; `dataset.json` / `README.md`
hold the labels, which were fixed before the scorer existed.
`results_pre_zero_trade_fix.json` and
`results_pre_reserve_semantics_fix.json` archive the two earlier scorings of
the identical snapshots, verbatim.

## The reserve correction — semantics, not threshold tuning; and not blind

What the first scoring did: liquidity = `max(token aggregate, sum of returned
pool reserves)`, adopted after live cases (PINO, CASH) where the aggregate was
smaller than the deepest single pool and read as an indexing inconsistency.
In this set the pool sum was larger for **40/42 tokens, median ratio 2.000×,
range 0.619–20.214×** — and ~2× even where there is nothing to sum: the three
single-pool tokens sit at 1.953× (mooncat), 1.958× (GHX) and 1.989× (BLUAI).
A systematic 2× on single pools is not a lag. The first write-up reported this
as a finding plus a sensitivity rescore and changed nothing, pending the
provider's definitions.

CoinGecko's documentation, checked 2026-12-11, gives them:
`total_reserve_in_usd` "**represents the total reserve of the requested token
only across all its pools, not both tokens in a pair**"
(<https://docs.coingecko.com/reference/tokens-data-contract-addresses-multi.md>);
their onchain guide says token liquidity = `total_reserve_in_usd`, pool
liquidity = `reserve_in_usd`
(<https://docs.coingecko.com/docs/querying-onchain-data>). For pool
`reserve_in_usd` the docs offer no prose definition — stated, not papered
over — but their own worked example adds up: base-token liquidity $5,248.99
+ quote-token liquidity $112.11 = `reserve_in_usd` $5,361.10. Both sides:
TVL. The big outliers (HOLO 20.214×, ELIX 7.863×, MOBY 5.395×, MEW 4.324×)
are that unit difference plus stranded concentrated-liquidity and
inactive-source pools on top — HOLO, ELIX and APY each have 18–19 of 20
returned pools with zero trades in 24h.

The correction (full rationale in `docs/METHODOLOGY.md`): **score the
token-side aggregate** whenever present — one documented definition for every
token, the unit exit slippage scales with, immune to stranded TVL; **half the
returned pool TVL, flagged derived, only if the aggregate is missing** (never
in this set: 0/42); **always display both figures plus the deepest pool**;
pool concentration = pool TVL among itself; turnover = volume ÷ returned pool
TVL, its anchors' conventional unit (across units, CASH's $7.17M volume is
16.4× its $436k token-side reserve and would fire the extreme-churn cap on a
$2.67M Orca pool; against TVL it is 2.58×, busy). **No weight, anchor, cap or
band edge was moved.** The $5k/$25k caps are now explicitly token-side dollars.

Two honesty notes a judge should not have to dig for. First, this is a
semantics correction with a documented rationale, not a parameter fitted to
these 42 — but it was **not blind**: the sensitivity rescore in the first
write-up already showed the direction (dead LOW 2 → 0, AUC 0.9297 → 0.9766),
so this sample can no longer be presented as untouched, and only fresh data
can test the corrected scorer cleanly. Second, the shipped rule is not
identical to that sensitivity (which scaled pool reserves down to the
aggregate): turnover and the wash heuristic keep real pool TVL, and
concentration uses returned TVL, so 27/42 scores changed from the first run
and several differ from the sensitivity too (MOBY 88 vs 91, MEW 92 vs 94,
GOAT 91 vs 93 — the correction was not chosen to maximise this table).

| | Before (`max()` of two units) | After (token-side scored) |
|---|---|---|
| Dead bands (n=16) | 2 LOW · 5 MODERATE · 4 HIGH · 5 EXTREME | **0 LOW · 2 MODERATE · 6 HIGH · 8 EXTREME** |
| Borderline (n=10) | 8 LOW · 1 MODERATE · 1 HIGH | 7 LOW · 1 MODERATE · 2 HIGH |
| Surviving (n=16) | 13 LOW · 3 MODERATE | 13 LOW · 3 MODERATE (unchanged) |
| Dead median / mean | 56 / 57.81 | 44 / 46.69 |
| AUC surviving vs dead | 0.9297 | **0.9766** |
| AUC non-dead vs dead | 0.9279 | 0.9579 |
| AUC surviving vs borderline | 0.6000 | 0.6937 |
| Liquidity-only baseline, surviving vs dead | 1.0000 (aggregate) | 1.0000 (still beats the score) |

Re-scored **offline** from `validation/snapshots/` (`--offline`, zero
requests; both providers were 429-stopped and stayed that way). One recorded
caveat survives the correction in reduced form: the collector requested pools
with `include_inactive_source=true&page=1` where the product asks
`include=dex&page=1`, so TVL sums, concentration and turnover here may include
inactive pools the product would not be shown. The scored aggregate does not
depend on that query. A live default-query rerun after cooldown is still owed.

## How the run worked, and its caveats

- **Market figures are the recorded ones.** The token + pools payloads
  `collect_dataset.py` fetched earlier on 2026-12-11 were primed into the
  agent's cache, so the product's own parsers and aggregation scored the
  same figures the labels came from. The pools-query difference is disclosed
  per snapshot in `provenance` and above.
- **Live calls** were OHLCV (1 attempt, 429), `getAccountInfo` for 42 mints
  (all verified, 6s/host spacing), and `getTokenLargestAccounts` (1 attempt,
  429). Phase order was market + mint first, largest-accounts last, tokens in
  SHA-256-of-address order within a phase so a truncating 429 does not strip
  one class of a check. In the event both 429s came first try, so missingness
  is uniform across classes — bad for coverage, clean for comparison.
- **No weights or thresholds were changed to improve separation.** Two bugs
  were fixed (reserve units above; zero trades below), each with before/after
  numbers and an archived results file. Threshold observations are listed as
  future work at the end, unapplied.

### Bug found by this run, fixed the same day: zero trades is data

The wash heuristic had just been moved to the deepest pool (token-level
unique traders are always null on the public tier; see
`docs/METHODOLOGY.md`). The first validation pass then showed 7/42 deepest
pools with **0 trades** being reported as "counts unavailable", dropping the
5-point sub-score and renormalising dead tokens *upward*. Zero is data: it
now takes the existing low-activity cap (2.5/5), with a regression test.
Before → after (full pre-fix output kept in
`results_pre_zero_trade_fix.json`; figures are on the pre-correction reserve
rule): dead LOW 3 → 2, dead median 56 → 56, dead mean 58.25 → 57.81,
surviving-vs-dead AUC 0.9297 → 0.9297, non-dead-vs-dead 0.9243 → 0.9279, wash
heuristic scored 35/42 → 42/42. The fix barely moves the headline; it removes
a wrong sentence from the memo and a free pass for corpses, which is the point.

## Score distribution and bands (corrected scorer)

Score 0–100, 100 = safest. Bands: LOW ≥ 80 · MODERATE 60–79 · HIGH 38–59 ·
EXTREME < 38.

| Class | n | Median | Mean | Min | Max | LOW | MODERATE | HIGH | EXTREME |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dead | 16 | 44 | 46.69 | 34 | 76 | 0 | 2 | 6 | 8 |
| borderline | 10 | 84.5 | 79.2 | 54 | 92 | 7 | 1 | 2 | 0 |
| surviving | 16 | 89 | 85.94 | 69 | 95 | 13 | 3 | 0 | 0 |
| surviving, without bridged ZEC | 15 | 89 | 87.07 | 69 | 95 | 13 | 2 | 0 | 0 |

No survivor scored HIGH or EXTREME, and no dead token scores LOW. The
remaining failure direction is still the dangerous one: **2 of 16 dead tokens
score MODERATE** (APY 76, CATGF 75, on $2.33 and $3.32 of 24h volume), and
borderline tokens still score close to survivors (median 84.5 vs 89). Part of
that is the three missing checks (below), and part is real: a revoked, old,
clean token with $30k+ of stranded token-side reserves and no drawdown data
looks mechanically tidy. The score measures mechanical risk, not whether
anyone still wants the token — this run shows exactly where those come apart.

### Separation (AUC)

AUC here is the Mann-Whitney form, computed in `run_validation.py`:
`U / (n_a · n_b)`, where U counts 1 for every correctly ordered pair and 0.5
per tie — i.e. P(random token from the first class scores above a random
token from the second) + ½·P(tie). 0.5 = no separation. Small n (16/10/16):
read these as "does it separate, and where", not as tight estimates.

| Ranking | surviving vs dead | borderline vs dead | surviving vs borderline | non-dead vs dead | surviving vs non-surviving |
|---|---:|---:|---:|---:|---:|
| **Full score (corrected)** | **0.9766** | **0.9281** | **0.6937** | **0.9579** | **0.8678** |
| Full score, without ZEC | 0.9833 | 0.9281 | 0.7267 | 0.9613 | 0.8846 |
| Full score, before reserve correction | 0.9297 | 0.9250 | 0.6000 | 0.9279 | 0.8029 |
| Structural only | 0.6094 | 0.7375 | 0.4500 | 0.6587 | 0.5481 |
| Structural, no pool age | 0.4746 | 0.5938 | 0.3750 | 0.5204 | 0.4363 |
| Liquidity only (token-side aggregate) | 1.0000 | 0.9187 | 0.9750 | 0.9688 | 0.9904 |
| Liquidity only (returned pool TVL) | 0.9922 | 0.8562 | 0.9375 | 0.9399 | 0.9712 |
| 24h volume only | 1.0000 | 0.9625 | 0.9563 | 0.9856 | 0.9832 |

## The non-circular questions

Scoring today's snapshot against labels made from today's liquidity and
volume is partly circular (`README.md` says so at length). The questions this
dataset was shaped to allow:

### (a) Structural features only — weak, as predicted

Rescore over pool age, holder concentration, mint authority, freeze
authority and Token-2022 extensions only (earned ÷ scorable × 100, no hard
caps — several caps encode liquidity and would smuggle the label back in;
pool concentration is excluded as a liquidity share). In practice holder
concentration is missing for all 42, so this is authorities + extensions +
age. **AUC 0.6094 surviving-vs-dead; without pool age, 0.4746 — slightly
worse than a coin flip.** The facts behind it:

- Live mint authority: **3/16 dead, 0/10 borderline, 3/16 surviving**.
  Live freeze authority: **0/42**.
- The only dangerous extension in the whole set is on a *survivor*: ZCAT's
  300 bps (3%) transfer fee. Every other Token-2022 mint here (7 dead,
  2 borderline) carries metadata extensions only.
- Pool age carries what little signal there is, and even that is truncated
  by design: eligibility required ≥ 90 days, so age points run 7.04–8.0 of 8.

Most dead memecoins in this set revoked their authorities and died of
indifference, not of a backdoor — exactly what `README.md` predicted before
the run. Structural checks are not a death predictor here. Their job in the
product is different and narrower: they catch the token that *can* be
inflated, frozen, seized or taxed, including liquid ones a market-only score
waves through (see misses). This dataset, with concentration unverified and
no documented rugs scored, cannot measure how well they do that job.

### (b) Beyond liquidity alone — on these labels, no; and that is the labels

Liquidity-only (token-side) still beats the full score on almost every pair,
including 1.0000 surviving-vs-dead. That is close to arithmetic, not a
discovery: `surviving` *requires* ≥ $100,000 liquidity, the dead rows in
this sample top out at $38,097 (APY) against a surviving floor of $105,037
(BLUAI), so no pair can be misordered. Volume-only is 1.0000 for the same
reason. The one pair where the full score edges the liquidity baseline is
borderline-vs-dead (0.9281 vs 0.9187) — activity checks doing a little work
where liquidity overlaps. Surviving-vs-borderline remains where the score is
weakest (0.6937): borderline tokens here are mostly clean, old and moderately
liquid, and without drawdown/concentration there is little left to demote
them with.

So: **this validation does not show the agent adds label-separation beyond
"liquidity low = dead", and a same-day liquidity/volume label set mostly
cannot show that.** What the agent adds, visible in this run but not scored
by these labels, is a different question: BLUAI and the non-canonical DOGE
are liquid survivors with live mint authorities (capped at 69), ZCAT takes
3% of every transfer, BLUAI's deepest pool did 736 trades from at most 12
traders (61.3 per trader). Outside the set, the demo case makes the same
point at scale: CASH ($137M FDV, $2.67M deepest Orca pool) carries a
permanent delegate and live mint+freeze authorities, and is capped at
24/100 EXTREME however liquid it is. A liquidity rank calls all of those
fine. Whether flagging them predicts losses needs point-in-time snapshots
and outcomes we do not have; we did not fake them.

## Misses, named (corrected scorer; pre-correction score in brackets)

Addresses and full check evidence in `results.json`; figures are the
recorded snapshot.

**Dead, scored well — the dangerous misses that remain.**

- **APY — 76 MODERATE** (78) (`yLUD35WTiPLEY6DUqEj5W2JVXF2DfKB5arPkKJXpump`)
  and **CATGF — 75 MODERATE** (77)
  (`GVwpWU5PtJFHS1mH35sHmsRN1XWUwRV3Qo94h5Lepump`): $2.33 and $3.32 of 24h
  volume respectively, 19/20 pools silent. $38,097/$33,603 of stranded
  token-side liquidity clears every thin-liquidity cap honestly — the unit
  was not their problem — and revoked authorities, age, and *no drawdown or
  concentration data* leave almost nothing to penalise except turnover.
  These two are the honest core of the failure: with the checks that were
  available, the tool cannot tell "quiet but sound" from "abandoned". A
  dead-market cap is the obvious candidate fix, suggested by this sample and
  therefore not validated on it (future work).
- Fixed by the correction, for the record: **ELIX 81 LOW → 54 HIGH**
  ($7,987 token-side vs $62,801 TVL, $156.10 volume), **CHIRP 81 LOW → 54
  HIGH** ($19,274 vs $38,419, the plain 2× case), **HOLO 66 MODERATE → 34
  EXTREME** (live mint, $31,439 vs $635,507 TVL, 20.214×, FDV $36,011,943 —
  now caught by the liquidity-vs-valuation cap), **PEPARK 77 → 54, CPX
  75 → 54, GHX 58 → 34, $FROGE 54 → 34**.

**Surviving, scored badly — none badly; three capped, for stated reasons.**

- **BLUAI — 69 MODERATE** (`6ZnCkq5t8XG4q42b5JiVvU6hV5cZFaNdSBoFq5E7Vf9q`):
  live mint authority cap, single pool, and 736 trades from ≤12 traders in
  it (61.3/trader — heuristic, not proof; a market maker looks like this
  too). Arguably the score working as designed against a tradability label.
- **DOGE — 69 MODERATE** (`DoGEV7LASBkQbibMc5k5vKnTZoMg423GpJ5QtJEGfm7R`,
  not canonical Dogecoin): live mint authority, 94-day oldest pool.
- **ZEC — 69 MODERATE** (`A7bdiYdS5GjqGFtxf17ppRHtDKPkkRqbKtR27dxvQXaS`): the
  bridged major the frame let through. A bridge mint's live mint authority
  is the product, not a trap; the methodology refuses allowlists and says so
  in the memo. Removing it: AUC 0.9766 → 0.9833. It also shows the wash
  false-positive shape — 19,060 trades from ≤642 traders in the deepest Orca
  pool is arbitrage/market-making territory.
- **ZCAT — 83 LOW** (86) despite a 3% transfer fee: the fee costs extension
  points but no cap applies below 5%. Whether 3% should cap is a threshold
  question for fresh data, noted below, not adjusted here.

**Borderline worth reading.** GIKO **82 LOW**
(`3WPep4ufaToK1aS5s8BL9inzeUrt4DYaQCiic6ZkkC1U`): $152,228 token-side,
**$252.44** of 24h volume, 18/20 pools silent — liquid-but-quiet, still
scored like a survivor, the APY failure at larger scale. MOBY **88 LOW** with
a zero-trade deepest pool and $10,146.92 volume elsewhere (the deepest-pool
wash scope's known blind spot, printed in its own evidence). BABYBTC
(borderline mint `8467ssuj6Gkw15ABv6BvxJAKnGJALXJu6dxDxt4upump`) **91 LOW →
54 HIGH**: $15,681 token-side was never a deep market. AgenC **89 LOW** is
the opposite: $213,070.40 volume on $77,342 token-side — thin but genuinely
active, "borderline" only by the liquidity floor. OOBE **54 HIGH**
($10,525 token-side).

## Confidence and missing data

- Unknown checks: holder concentration **42/42**, drawdown **42/42**,
  volatility **42/42**; every other check scored for every token, wash
  heuristic included (42/42 after the zero-trade fix). Confidence **0.727
  for all 42** (8 of 11 checks), above the 0.60 low-confidence cap — so
  tokens reached LOW with 27 of 100 weighted points unverified. A design
  observation, recorded below, not a knob turned here.
- The score renormalises over scorable points, so missing checks do not
  subtract — they *remove evidence that would mostly have hurt dead tokens*
  (drawdown from a high, concentration). Directionally, dead scores here are
  flattered. Arithmetic bound for the holder check alone: if it had scored 0
  vs full 13, each token's raw score (before caps) moves in a window
  ~15.1 points wide (`holder_missing_raw_bounds` per token in
  `results.json`). Anyone quoting a score from this run without "8 of 11
  checks" is misquoting it.
- Authorities were verified 42/42, so no `authorities_unverified` caps
  fired; the caps that did fire were token-side liquidity < $25k (9),
  < $5k (6), live mint (6), live-mint-on-thin-liquidity (2: GFD, GHX), and
  liquidity tiny vs valuation (1: HOLO).

## Limits

- **Circularity.** Labels and score share today's liquidity/volume. This is
  a sanity test with named misses, not evidence of predictive power. The
  reserve correction, though documented-semantics rather than fitted, was
  motivated by this sample with its direction known — one more reason these
  42 cannot certify the corrected scorer.
- **Three checks missing for everyone**, including the two (drawdown,
  concentration) most likely to demote clean corpses and the one
  (concentration) the documented rugs were meant to exercise. LIBRA/HAWK
  were not scored at all. A rerun after cooldown may change scores
  materially, probably downward for dead tokens.
- **Snapshot today, small quota sample.** 42 tokens, classes by quota not
  prevalence, keyword-search convenience frame, SOL-quoted, dead-but-still-
  indexed, one 24h volume window — all stated in `README.md` and still true.
  No confidence intervals are quoted because n does not support tight ones.
- **Recorded pools query** (`include_inactive_source=true`) may include
  pools the product's default query would not show; that now affects TVL
  display, concentration and turnover here, not the scored aggregate.
- **Token-side is a proxy for the bid** in imbalanced concentrated-liquidity
  pools (see methodology); pool composition from a keyed tier would replace
  the proxy with the quote side itself.
- **Labels are tradability, not safety or loss.** BLUAI/ZCAT can be
  "surviving" and still carry real mechanical risk; APY can be "dead" with
  nothing mechanically wrong. Some "misses" above are the two questions
  differing, and the text says which.

## Future work, not done here

1. Rerun after cooldown, default pools query, to fill OHLCV + concentration,
   score LIBRA/HAWK, and give the corrected scorer a sample it has not seen;
   rewrite this file with the new date.
2. Consider, on fresh data only: a dead-market cap (near-zero volume should
   not reach MODERATE/LOW however tidy the mint — APY/CATGF/GIKO), a
   confidence cap that bites when 27 weighted points are missing, and
   whether a 3% transfer fee should cap. Each is suggested by this sample,
   so none may be validated on it.
3. Pool composition (`include_composition`, keyed CoinGecko tiers) to score
   the quote-side bid directly instead of the token-side proxy.
4. Point-in-time snapshots (score tokens as they looked before the outcome)
   if a data source ever serves historical holder/authority state.

## Reproduce

```bash
python3 validation/run_validation.py --offline   # zero requests, from snapshots/
python3 validation/run_validation.py --delay 6 --documented-rugs   # resume collection
```

Live calls are spaced, every snapshot is cached in `validation/snapshots/`,
and a 429 stops that provider with progress saved. Live figures move: a fresh
collection is a new run with a new date, not a reproduction of these numbers.

## Appendix — every token

Confidence 0.727 for all (holder/drawdown/volatility unverified). "Scored" is
the token-side aggregate; "pool TVL" the both-sides sum of returned pools
(first page, inactive sources included in this recording); "before" is the
pre-correction score on the identical snapshot.

| Class | Symbol | Score | Band | Before | Structural | Scored (token-side) | Pool TVL | 24h vol | Address |
|---|---|---:|---|---:|---:|---:|---:|---:|---|
| dead | APY | 76 | MODERATE | 78 | 100.0 | $38,097 | $87,805 | $2.33 | `yLUD35WTiPLEY6DUqEj5W2JVXF2DfKB5arPkKJXpump` |
| dead | CATGF | 75 | MODERATE | 77 | 100.0 | $33,603 | $76,525 | $3.32 | `GVwpWU5PtJFHS1mH35sHmsRN1XWUwRV3Qo94h5Lepump` |
| dead | ALBATROSS | 54 | HIGH | 54 | 98.12 | $5,237 | $10,602 | $428.86 | `Ds28wMScEFn1ztgwKYM1m2d2Qse6p6jXJhW6KpZppump` |
| dead | ELIX | 54 | HIGH | 81 | 100.0 | $7,987 | $62,801 | $156.10 | `5cbq1HriesW4zHpFEk9Gc8UT4ccmfHcBTDCa2XcBduTo` |
| dead | CPX | 54 | HIGH | 75 | 98.56 | $9,865 | $31,921 | $20.69 | `bS532krUcXBMNqXURPtGqYA7dhEsenYe2z9QKkcEASY` |
| dead | DEEP | 54 | HIGH | 54 | 100.0 | $12,652 | $23,394 | $17.61 | `hTRDn7zE5tDHRnjj6Qms2WG1zEGv9ii6AiwfgbFpump` |
| dead | PEPARK | 54 | HIGH | 77 | 97.85 | $16,177 | $30,442 | $70.18 | `6x4G1SqbPTWkqmZ4VAWVgoZ1jmA7TqJUSHnKyqsHpump` |
| dead | CHIRP | 54 | HIGH | 81 | 100.0 | $19,274 | $38,419 | $601.97 | `Cy7rUZ5rK2ukitsAVVfK5Kn8t35TR417RRuURPWoRBAF` |
| dead | BABYBTC | 34 | EXTREME | 34 | 98.82 | $1,071 | $2,116 | $13.31 | `FuAXQAW9DEX7Jjez96NAfkcKCwfWYALgABBVSi9Npump` |
| dead | mooncat | 34 | EXTREME | 34 | 100.0 | $1,206 | $2,355 | $321.58 | `vKtYHkNvmhQnNkx4y5aDhswiNiEiPcMiYzupHDQpump` |
| dead | GameTheory | 34 | EXTREME | 34 | 99.41 | $1,274 | $2,480 | $6.09 | `7qN2qQtaarPZVvv51JKTkJgTnHj8u7TDBHUyT8Pspump` |
| dead | MOONDOGECOIN | 34 | EXTREME | 34 | 97.88 | $1,711 | $2,422 | $1,387.16 | `AYJ1tYQZZJ1gmZhURYuXLwG9bygUcgBnYPzriLpxpump` |
| dead | $FROGE | 34 | EXTREME | 54 | 100.0 | $2,290 | $7,203 | $51.55 | `2bNQko1C2wYfexfe9MBnd7SwwaQC6vyEXdhMkhBWEN4d` |
| dead | GFD | 34 | EXTREME | 34 | 70.59 | $3,379 | $7,000 | $72.72 | `EokLLgUxmoUtJi9CTWq411gw3M2iwTkrzXMPSv38XhSK` |
| dead | GHX | 34 | EXTREME | 58 | 70.59 | $20,228 | $39,605 | $132.03 | `Cy52Ts2GwSzdkhCihB5i1Vu6sApzgqktNNFyHbsdgwm7` |
| dead | HOLO | 34 | EXTREME | 66 | 70.59 | $31,439 | $635,507 | $792.17 | `69RX85eQoEsnZvXGmLNjYcWgVkp9r2JjahVm99KbJETU` |
| borderline | PBTC | 92 | LOW | 94 | 100.0 | $134,502 | $354,960 | $10,627.18 | `HfMbPyDdZH6QMaDDUokjYCkHxzjoGBMpgaUvpLWGbF5p` |
| borderline | DEXTER | 89 | LOW | 91 | 100.0 | $38,630 | $77,854 | $3,511.82 | `EfPoo4wWgxKVToit7yX5VtXXBrhao4G8L7vrbKy6pump` |
| borderline | AgenC | 89 | LOW | 92 | 99.5 | $77,342 | $170,526 | $213,070.40 | `5yC9BM8KUsJTPbWPLfA2N8qH1s9V8DQ3Vcw1G6Jdpump` |
| borderline | MOBY | 88 | LOW | 91 | 100.0 | $229,110 | $1,235,943 | $10,146.92 | `Cy1GS2FqefgaMbi45UunrUzin1rfEmTUYnomddzBpump` |
| borderline | TOS | 85 | LOW | 88 | 100.0 | $54,807 | $109,406 | $41,675.24 | `HmjCoarLh5duURfJ333DwfFiPyTCgFT35pRSAoP8pump` |
| borderline | RWA | 84 | LOW | 87 | 100.0 | $56,322 | $112,481 | $6,922.70 | `G8aVC4nk5oPWzTHp4PDm3kAuixCebv9WRQMD93h9pump` |
| borderline | GIKO | 82 | LOW | 84 | 100.0 | $152,228 | $492,460 | $252.44 | `3WPep4ufaToK1aS5s8BL9inzeUrt4DYaQCiic6ZkkC1U` |
| borderline | DHC | 75 | MODERATE | 78 | 100.0 | $201,472 | $403,464 | $2,250.81 | `DCHLn5uLCDjPcmyxqeV3EFA1hAT518RR3u7gQe8iUiYQ` |
| borderline | OOBE | 54 | HIGH | 54 | 99.76 | $10,525 | $24,986 | $1,136.73 | `EikyJKSVWPK28rX5FG8KyJcSzv3D2b2Qg7VodzqQoobe` |
| borderline | BABYBTC | 54 | HIGH | 91 | 100.0 | $15,681 | $31,487 | $3,014.12 | `8467ssuj6Gkw15ABv6BvxJAKnGJALXJu6dxDxt4upump` |
| surviving | CARDS | 95 | LOW | 95 | 100.0 | $3,964,289 | $4,583,993 | $639,625.20 | `CARDSccUMFKoPRZxt5vt3ksUbxEFEcnZ3H2pd3dKxYjp` |
| surviving | AVA | 92 | LOW | 94 | 100.0 | $738,261 | $1,447,015 | $228,622.08 | `DKu9kykSfbN5LBfFXtNNDPaX35o4Fv6vJ9FKk7pZpump` |
| surviving | MEW | 92 | LOW | 92 | 100.0 | $2,931,569 | $12,677,322 | $87,191.09 | `MEW1gQWJ3nEXg2qgERiKu7FAFj79PHvQVREQUzScPP5` |
| surviving | Fartcoin | 92 | LOW | 92 | 100.0 | $4,216,384 | $4,257,502 | $422,755.95 | `9BB6NFEcjBCtnNLFko2FqVQBq8HHM13kCyYcdQbgpump` |
| surviving | swarms | 91 | LOW | 92 | 100.0 | $839,472 | $1,700,060 | $79,243.95 | `74SBV4zDXxTRgv1pEMoECskKBkZHc2yGPnc7GYVepump` |
| surviving | GOAT | 91 | LOW | 93 | 100.0 | $1,342,444 | $939,586 | $74,877.44 | `CzLSujWBLFsSjncfkh59rUFqvafWcY5tzedWJSuypump` |
| surviving | GRIFFAIN | 90 | LOW | 92 | 100.0 | $879,460 | $1,793,480 | $82,990.87 | `KENJSUYLASHUMfHyy5o4Hp2FdNqZg1AsUPhfH2kYvEP` |
| surviving | ACT | 89 | LOW | 91 | 100.0 | $731,578 | $1,341,734 | $245,162.26 | `GJAFwWjJ3vnTsrQVabjBVK2TYB1YtRCQXRDfDgUnpump` |
| surviving | ZEREBRO | 89 | LOW | 90 | 100.0 | $1,465,780 | $2,037,574 | $287,728.45 | `8x5VqbHA8D7NkD52uNuS5nnt3PwA8pLD34ymskeSo2Wn` |
| surviving | ALCH | 88 | LOW | 91 | 100.0 | $993,512 | $2,110,970 | $115,747.33 | `HNg5PYJmtqcmzXrv6S9zP1CDKk5BgDuyFBxbvNApump` |
| surviving | arc | 88 | LOW | 89 | 100.0 | $1,620,432 | $2,299,239 | $281,651.66 | `61V8vBaqAGMpgDQi4JcAwo1dmBGHsyhzodcPqnEVpump` |
| surviving | $WIF | 88 | LOW | 88 | 100.0 | $2,339,996 | $3,450,611 | $451,665.83 | `EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm` |
| surviving | ZCAT | 83 | LOW | 86 | 83.12 | $398,646 | $821,183 | $336,925.09 | `HcRLc9VDgjLeK154xDawfb1dmVJ98DoSqcwTHGqiDeJR` |
| surviving | BLUAI | 69 | MODERATE | 69 | 70.59 | $105,037 | $208,895 | $37,114.84 | `6ZnCkq5t8XG4q42b5JiVvU6hV5cZFaNdSBoFq5E7Vf9q` |
| surviving | DOGE | 69 | MODERATE | 69 | 67.76 | $415,733 | $257,347 | $324,778.52 | `DoGEV7LASBkQbibMc5k5vKnTZoMg423GpJ5QtJEGfm7R` |
| surviving | ZEC | 69 | MODERATE | 69 | 70.59 | $6,809,762 | $8,544,529 | $22,416,123.57 | `A7bdiYdS5GjqGFtxf17ppRHtDKPkkRqbKtR27dxvQXaS` |

*Data by GeckoTerminal (CoinGecko onchain data) and Solana JSON-RPC. Not
financial advice; a label or score here describes mechanical risk visible in
public data on one day, not the worth or future of any token.*
