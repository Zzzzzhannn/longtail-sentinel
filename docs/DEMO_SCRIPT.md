# Demo video script — 3 minutes, LongTail Sentinel

One take if possible, screen recording + voice. Every number below is from
payloads recorded 2026-12-11; **rehearse once on live data and update the
spoken figures to whatever the screen actually shows** — never narrate a
number the viewer cannot see. If a public provider rate-limits during
recording, keep it in: the memo marking a check unverified is the product
working, and saying so is stronger than a clean fake run. Do not pre-stage
alerts or edits that imply a change happened live when it did not.

## Before recording

```bash
cd longtail-sentinel
python3 -m unittest discover -s tests        # 97 tests, offline — optional B-roll
python3 -m longtail_agent.server             # http://127.0.0.1:8765/
```

- Browser at the home page, EN, zoom so the gauge and hard flags fill frame.
- Terminal in a second window, large font, in the repo root.
- Addresses (also the example chips on the page):
  - CASH `CASHx9KJUStyftLFWGvEVf59SGeG9sh5FfcnZMVPCASH`
  - BONK `DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263`
  - BABYBTC (dead, validation set) `FuAXQAW9DEX7Jjez96NAfkcKCwfWYALgABBVSi9Npump`
- If a CoinGecko key is configured by recording day, say so on camera; the
  source label in the UI will already show it. If not, the public-tier label
  is visible and honest — do not crop it out.

## Shot list and narration

### 0:00–0:20 — Hook: the token a liquidity rank waves through

**Shot:** home page → click the CASH chip → gauge lands.

> "This token has a 137 million dollar FDV and a 2.7 million dollar Orca
> pool. By liquidity, it looks fine. LongTail Sentinel gives it 24 out of
> 100 — extreme. Here's why, and here's the evidence."

### 0:20–1:05 — CASH: hard caps and sourced evidence

**Shot:** hard-flags card, then slow scroll to liquidity + extensions checks.
Point at the caps, the two liquidity figures, and a source line.

> "The agent reads CoinGecko's onchain DEX data — pools, reserves, volume,
> unique traders, daily candles — and then reads the mint itself on Solana.
> On-chain, CASH is Token-2022 with a permanent delegate: an authority that
> can move or burn holder tokens without their signature. Mint and freeze
> authorities are live too. So the score is hard-capped at 24, whatever the
> chart looks like. Deep liquidity cannot average away a seizure key.
>
> Notice the liquidity line. CoinGecko's token reserve is the requested
> token only — 436 thousand dollars — while pool TVL is both sides, 2.78
> million. Most tools mix those units. We score one, display both, name the
> deepest pool, and every figure carries its source and fetch time. What we
> could not verify — LP lock, holder concentration if RPC rate-limits — is
> listed, not hidden."

**Shot (2 seconds):** click ID. Same memo, Bahasa Indonesia.

> "And the whole memo exists in Bahasa Indonesia, from the same evidence —
> because the trader this is for shouldn't need a second language to avoid a
> trap."

### 1:05–1:35 — BONK contrast, then a corpse

**Shot:** EN → BONK chip. Gauge, no hard flags, drawdown check visible.

> "Same code, BONK: 88, low risk, no hard flags. Authorities revoked,
> classic SPL, liquidity across many pools. It still fails drawdown — it's
> 91 percent below its 90-day window high — because this is due diligence,
> not a buy signal. It has no opinion on price."

**Shot:** BABYBTC chip (recorded snapshot: $1,071 token-side liquidity,
$13.31 of 24h volume, 34 EXTREME; live figures will differ — narrate the
screen).

> "And a dead long-tail token from our validation set: about a thousand
> dollars of token-side liquidity. Extreme, capped, with the exit arithmetic
> in the memo. No realistic way out is the finding."

### 1:35–2:10 — The agent between visits (watch mode)

**Shot:** terminal.

```bash
python3 -m longtail_agent watch DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263 CASHx9KJUStyftLFWGvEVf59SGeG9sh5FfcnZMVPCASH --once
# run it again: quiet lines, no alert — nothing material changed
python3 -m longtail_agent watch DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263 CASHx9KJUStyftLFWGvEVf59SGeG9sh5FfcnZMVPCASH --once
```

> "A check is a photograph; rugs happen between visits. So the agent keeps
> watch on its own — cron or interval — and alerts only on material change:
> a band change, a new hard flag, liquidity down thirty percent, or an
> authority changing on-chain. Remember CASH's transfer hook exists with no
> program set. If that authority ever sets one, this is what catches it.
> Price noise never alerts, and a rate-limited check never overwrites a good
> baseline or invents a change. First run records a baseline; second run,
> quiet. That silence is the feature."

*(Do not fake an alert. If a real alert memo exists by recording day, show
that file instead of the second quiet run and say when it fired.)*

### 2:10–2:45 — Validation, with the caveats on camera

**Shot:** `validation/RESULTS.md` headline + before/after table, or terminal:

```bash
python3 validation/run_validation.py --offline
```

> "We validated on 42 real Solana tokens — dead, borderline, surviving —
> labels fixed before the scorer existed. AUC 0.977, no dead token scored
> low, no survivor extreme. And the honest part, in the README, not buried:
> those labels are partly made of liquidity, so liquidity alone scores a
> perfect 1.0 on them; three checks were rate-limited out of the recorded
> run; and two dead tokens still score moderate on three dollars of daily
> volume. They're named. The run also caught our own unit error — max of
> token-side reserve and pool TVL — which we fixed from CoinGecko's
> documentation, with before and after numbers kept visible. The value here
> isn't beating liquidity at predicting liquidity. It's the structural
> flags liquidity misses: permanent delegates, live mints, transfer fees,
> twelve-trader volume."

### 2:45–3:00 — Close

**Shot:** home page, then repo tree / quickstart.

> "Standard-library Python, no pip install, no wallet, read-only. CoinGecko
> onchain data at the core, Solana RPC for mint truth, deterministic scoring
> you can audit line by line. Paste a Solana token. Get the evidence, not a
> vibe."

## If something goes wrong live

- **429 from a provider:** narrate it — "the public tier just rate-limited
  holder concentration, so the memo marks it unverified and confidence drops.
  It stops; it doesn't guess." Then continue with the checks that landed.
- **A score moved since rehearsal:** say the number on screen. Bands and caps
  are the story, not a memorised integer.
- **Slow fetch:** the cache makes the second run instant; record the check
  once before the take if needed, but do not edit out the fetch timestamps.
