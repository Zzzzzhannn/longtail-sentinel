# Validation dataset — real Solana tokens with known outcomes

Data: GeckoTerminal (CoinGecko onchain data, public tier), read-only, no API key,
no wallet. Collected 2026-12-11. `dataset.json` is the recorded snapshot;
`collect_dataset.py` rebuilds the frame and rules; `collection_report.json` is the
funnel from the recorded run (how many pools/tokens were seen, dropped, verified,
rejected, and why).

**Counts in the recorded snapshot: 42 tokens — 16 dead, 10 borderline, 16 surviving, 0 documented_rug (the two documented cases are coded and sourced below, but the live run hit HTTP 429 on the first one's pools call and stopped, as designed; see Documented cases).**

## Labeling criteria (v1, fixed before scoring or selection)

These rules were written down on 2026-12-11 before the risk scorer existed and
before any token was selected, precisely so they could not be tuned to flatter the
scorer. The same constants live at the top of `collect_dataset.py`. If they ever
change, that is a new version with a stated reason — not a quiet edit.

**Eligibility.** Solana token; the earliest pool returned by
`GET /networks/solana/tokens/{address}/pools` is **≥ 90 days old** at collection
(old enough to have an outcome); price, total reserve and 24h volume are all
reported by `GET /networks/solana/tokens/{address}`. Liquidity below is the token
endpoint's `total_reserve_in_usd`, volume is its `volume_usd.h24` — one source,
same fields for every row.

| Label | Rule (today's snapshot) |
|---|---|
| `dead` | 24h volume < **$100** at any liquidity, **or** volume < $1,000 **and** liquidity < $50,000, **or** liquidity < $2,000 **and** volume < $5,000 |
| `surviving` | liquidity ≥ **$100,000** and 24h volume ≥ **$25,000** |
| `borderline` | eligible, but neither rule: thin-but-active, liquid-but-quiet, mid-sized |
| `documented_rug` | separate tag for publicly documented collapse / insider-extraction cases (below); the objective rule's verdict on today's snapshot is still recorded in `objective_label` |

Design choices worth defending:

- **Volume < $100 is dead even with big "liquidity".** Stranded
  concentrated-liquidity positions keep showing six-figure reserves long after
  trading stops. A liquidity-only floor would call those tokens alive and would
  also make the dataset useless for testing whether a score sees past liquidity.
- **Borderline is a real class, not a discard pile.** A set of only corpses and
  blue chips separates trivially and proves nothing.
- **No drawdown-from-ATH in the label.** Free-tier OHLCV highs on thin or
  concentrated-liquidity pools can be set by a single spoofed print, and pulling
  history for every candidate would burn the public rate limit. So `dead` means
  *"no longer meaningfully tradable today"*, not *"early buyers lost money"*. The
  documented cases cover the second meaning.

## The circularity problem, plainly

Scoring **today's** snapshot of a token labeled by **today's** liquidity and volume
is partly circular: a scorer that rewards deep liquidity and real volume will
"predict" these labels partly by restating them. Any confusion matrix or AUC built
on this set must be reported with that sentence attached. It is a sanity test —
does the score at least not call corpses safe or liquid survivors extreme? — not
evidence of predictive power.

The non-circular questions this dataset is shaped to allow:

1. **Structural features only.** Re-score with liquidity/volume checks removed and
   see whether mint/freeze authority, Token-2022 extensions (permanent delegate,
   transfer fee/hook), holder concentration and pool concentration separate the
   classes at all. Those features largely predate death — a live mint authority was
   live at launch too. Expect weak separation and report it as found; most dead
   memecoins revoked their authorities and died of indifference, not of a backdoor.
2. **Beyond liquidity alone.** Compare the full score against a one-feature
   baseline (rank by liquidity). The `dead` rule's "volume < $100 at any liquidity"
   arm and the `borderline` class exist so the baseline can actually lose: there
   are dead tokens with real-looking reserves and thin tokens that still trade.
3. **Misses, named.** List every dead token scored low-risk and every survivor
   scored extreme, with the check that misled the score. That list is worth more
   than the headline number.

What would remove the circularity — snapshots taken *before* the outcome (e.g.
scoring tokens as they looked 90 days ago) — needs historical holder/authority
state that free public APIs do not serve. We did not fake it.

## How the tokens were found (and what that biases)

Top/trending pool lists rank by current volume, so by construction they cannot
surface dead tokens. The fixed discovery frame in `collect_dataset.py` is therefore:

- **Keyword search** over Solana pool names (`GET /search/pools`), terms
  `cat dog pepe frog moon baby ai agent finance protocol dao game`, pages 1–4 each.
  Old, quiet pools still appear on later search pages.
- **Top pools** by 24h volume, pages 1–5, for liquid survivors.
- SOL-quoted pools only; wrapped majors, stables and liquid-staking symbols
  excluded (not the long-tail tokens this product assesses).
- A token enters the candidate frame only if at least one *discovered* pool is
  ≥ 90 days old. Candidates are pre-stratified by the label their discovered pools
  imply, ordered **by SHA-256 of address** (deterministic and scorer-blind — not by
  fame, quality, or "good example"), then verified one by one through the token +
  pools endpoints until quotas fill (16 dead / 10 borderline / 16 surviving).
  The final label always comes from the verified token endpoint, never from the
  discovery pools; `collection_report.json` records preliminary-vs-actual moves
  and every rejection reason.

Every address in `dataset.json` was verified live through the API in the recorded
run. No address came from memory.

### Biases and limits — read before quoting any number

- **Convenience frame, not a random sample.** Keyword search over-samples
  memecoins with English animal/AI names and whatever GeckoTerminal's search
  ranking surfaces in four pages. Prevalence in this set (roughly balanced classes)
  is by quota, not by nature — in reality the overwhelming majority of 90-day-old
  Solana tokens are dead. Never report accuracy without the class counts.
- **Survivorship inside the index.** Tokens whose pools GeckoTerminal no longer
  indexes at all cannot appear, so the truly vanished are missing and `dead` here
  means "dead but still indexed".
- **Old token, new pools.** An old token whose only discovered pools are recent
  (e.g. a fresh pool for an established token) misses the frame.
- **`pool_created_at` is the earliest pool the endpoint returns** (first page,
  inactive sources included), not a proven mint date. For tokens with many pools
  an older pool may exist off-page; age is therefore a lower bound in spirit, and
  `pool_count_returned` is recorded per row.
- **Reserve figures are the API's.** Concentrated-liquidity reserves can overstate
  executable depth; `total_reserve_in_usd` can also differ from summing pool
  `reserve_in_usd`. We use the token endpoint consistently and say so.
- **One 24h window.** Volume is a single day's. A quiet survivor on a slow day can
  land in `borderline`, and a dead token with one wash print can escape `dead`.
  The $100 / $1,000 / $25,000 gaps make single-print flips unlikely, not impossible.
- **SOL-quoted only** in the systematic frame (documented cases exempt), so
  USDC-only long-tail tokens are unrepresented.
- **Small n.** 42 tokens support "does it separate, and where does it miss", not
  tight confidence intervals. Report counts, not just percentages.
- **One bridged major slipped the symbol list.** The exclusion list fixed up front
  named WBTC/CBBTC/ETH/stables/LSTs but not ZEC, so bridged Zcash
  (`A7bdiYdS5GjqGFtxf17ppRHtDKPkkRqbKtR27dxvQXaS`, CoinGecko id
  `omnibridge-bridged-zcash-solana` in the API response) is a `surviving` row. It was
  kept rather than quietly editing the frame after seeing the sample; report results
  with and without it if it drives a conclusion, since a bridge mint's authorities
  are not a memecoin's. Similarly, names are the API's, not identity claims: the
  `DOGE` / "Dogecoin" row (94 days old, $920k FDV at collection) is plainly not
  canonical Dogecoin, and two different mints share the symbol `BABYBTC`.
- **Recorded funnel (2026-12-11).** 1,060 pools seen; 413 dropped as not SOL-quoted,
  3 for excluded symbols; 569 unique tokens; 273 with a discovered pool ≥ 90 days
  (preliminary 191 dead / 61 borderline / 21 surviving — note how dead-heavy the
  frame is before quotas); 45 candidates verified live, 3 rejected for missing
  price/liquidity/volume, 42 kept. Preliminary-vs-actual: 39 unchanged, 2
  surviving→borderline, 1 borderline→dead. Dead rows span $1,071–$38,097 liquidity
  (so this sample has dead-with-reserves, but no six-figure corpse; the liquid-but-
  quiet cases landed in borderline, e.g. GIKO at $152,228 liquidity and $252 volume).
- **Labels expire.** Figures are as of each row's `collected_at`. A borderline token
  can die next week; that does not retroactively change this snapshot.

## Documented cases

**Status in this snapshot: not included.** Two cases are coded in
`collect_dataset.py` with addresses taken from the cited public sources, and the
script verifies them through the same token + pools endpoints as every other row
before adding them. In the recorded 2026-12-11 run the systematic 42 tokens
completed, then GeckoTerminal returned **HTTP 429** on LIBRA's pools call; the
script stopped immediately rather than retrying into a rate limit, and the snapshot
was assembled from cache (`--cache-only`, zero further requests). We did not hand-add
unverified rows to make the set look complete. Rerunning the script after a cooldown
reuses the cache, verifies these two live, and adds them only if the API confirms
them — at which point the counts and this section must be updated with the new date.
`documented_rug` tags a well-documented collapse / insider extraction; it is not a
claim of criminal conviction.

- **LIBRA** (`Bo9jh3wsmcC2AjakLWzNmKJ3SgtZmXEcSaW7L2FAvUsU`, Feb 2025) — TRM Labs,
  *The $LIBRA Affair*: the contract address as promoted, a >96% fall from peak,
  ~$90M in consolidation addresses at time of writing.
  <https://www.trmlabs.com/resources/blog/the-libra-affair-tracking-the-memecoin-that-launched-a-scandal-in-argentina>
- **HAWK** (`HAWKThXRcNL9ZGZKqgUXLm4W8tnRZ7U6MVdEepSutj34`, Dec 2024) — Bubblemaps,
  *HAWK: Anatomy of a Celebrity Rug*: ~96% of supply in one cluster at launch,
  insider selling into a ~3% public pool, ~98% fall from peak. Address cross-checked
  against Solflare's token page (recorded as `address_source_url`).
  <https://blog.bubblemaps.io/hawk-anatomy-of-a-celebrity-rug/>

More cases were not added because the next candidates found were automated
"likely rug" scanner pages or articles without a verifiable mint address. Two
well-sourced cases beat six shaky ones. What they are meant to test, once verified:
documented insider concentration and collapse, which a liquidity-only score can
miss if reserves remain — concentration and activity checks have to do the work.

## Row schema (`dataset.json`)

`address, symbol, name, label, objective_label, tags, label_reason,
pool_created_at, age_days_at_collection, pool_count_returned,
liquidity_usd_at_collection, volume_24h_at_collection, price_usd, fdv_usd,
collected_at, discovery, source` — plus `source_url` / `address_source_url` on
documented cases. `label_reason` restates the exact figures and the rule arm that
fired, so every label can be audited without rerunning anything. `fdv_usd` may be
`null` if the API did not report it; nothing is imputed.

## Reproduce

```bash
python3 validation/collect_dataset.py            # standard library only
python3 validation/collect_dataset.py --delay 5  # be even politer
python3 validation/collect_dataset.py --cache-only  # zero requests, assemble from cache
```

Live requests are spaced (default 2.5s, ≤24/min against a ~30/min public limit),
every response is cached in `validation/.cache/`, and the script **stops immediately
on HTTP 429** — rerun later and the cache resumes where it left off. Delete
`.cache/` to recollect from scratch. One transport note: in a proxied VM, urllib
repeatedly received truncated bodies on large search responses while curl returned
them whole, so after a first truncation the script falls back to curl if present
(standard-library code either way; curl is transport, never a data source).

Reproduction caveat, honestly: live figures move and search ranking changes, so a
fresh run rebuilds the same frame and rules, not necessarily the identical rows or
labels. `dataset.json` + `collection_report.json` are the recorded evidence for any
results reported from this snapshot; if you recollect, report the new date and funnel.

*Data by GeckoTerminal (CoinGecko onchain data). Not financial advice; a label here
describes tradability on one day, not the worth or safety of any token.*
