# Superteam submission — LongTail Sentinel

> Every figure here traces to `validation/results.json`, the recorded
> snapshots, or the recorded demo payloads; the CoinGecko key status is
> stated as it stood on 2026-12-11.

**Title:** LongTail Sentinel — a due-diligence agent for Solana long-tail tokens

**One-liner:** Paste a Solana token, get the evidence not a vibe: CoinGecko
onchain data plus the mint itself on Solana, 11 mechanical risk checks with
hard caps, a bilingual EN/ID memo where every number names its source — and
an agent that keeps watching between visits.

**Track:** AI Agents (CoinGecko × Superteam Long Tail)

**Repo:** https://github.com/Zzzzzhannn/longtail-sentinel
**Demo video (≤3 min):** https://youtu.be/xi_ZPziESes

## Description

The traps that take retail money in Solana's long tail are mostly mechanical
and mostly public: a live mint authority, a Token-2022 permanent delegate, a
transfer hook that can block sells, a few thousand dollars of real liquidity
under a multi-million FDV, volume manufactured by a dozen traders. Checking
them by hand means a DEX aggregator, an explorer, an extension decoder, and
knowing which reserve field means what — often in a second language, under
time pressure. LongTail Sentinel does that work as an agent, and shows it.

Give it one mint address. It pulls CoinGecko onchain DEX data (token, pools
with unique traders, 90 daily candles for the deepest pool), reads the mint
over Solana JSON-RPC (authorities, every Token-2022 extension with state,
largest accounts), and scores 11 checks deterministically — liquidity depth,
pool concentration and age, volume sanity and a wash heuristic, buy–sell
balance, holder concentration, mint/freeze authority, dangerous extensions,
drawdown, volatility. Hard caps sit on top of the weighted score, because
real losses are not averages: a permanent delegate caps a token at 24/100
however liquid it is. Our demo case is exactly that — CASH, $137M FDV, a
$2.67M deepest Orca pool, and a permanent delegate plus live mint and freeze
authorities verified on-chain: **24/100 EXTREME**, where a liquidity rank
sees nothing wrong. BONK, same code: 88/100 LOW, no hard flags, drawdown
failure and all — this is due diligence, not a buy signal.

Three design commitments run through it. **Grounded:** no LLM in the scoring
or memo path, no figure an API did not return or that is not labelled
arithmetic, source and fetch time on every check, and a "what we could NOT
verify" section (LP lock first) in every memo. **Reliable on its own:** watch
mode re-checks a watchlist on a schedule and alerts only on material change —
band change, new hard flag, liquidity down ≥30%, an authority or hook program
changing on-chain — while rate-limited checks degrade confidence instead of
inventing data or overwriting baselines. **Usable by its actual user:** full
English and Bahasa Indonesia from the same evidence, standard-library Python
with no pip install, no wallet, no account, read-only.

We validated on 42 real Solana tokens with labels fixed before the scorer
existed, and we report it the way we would want to read it: AUC 0.9766
surviving-vs-dead on 8 of 11 checks (both public providers 429-stopped the
recorded run), no dead token LOW, no survivor EXTREME — and, in the README
itself, that the labels are partly circular, a liquidity-only baseline scores
1.0000 on them, two dead tokens still score MODERATE on $2–3 of daily volume,
and the run caught our own reserve unit error (`total_reserve_in_usd` is
token-side; pool `reserve_in_usd` is both-sides TVL), fixed from CoinGecko's
documentation with before/after numbers archived. The agent's added value is
the question liquidity cannot answer: can somebody inflate, freeze, tax or
seize this token, and can you actually get out?

## How it fits the track

- **CoinGecko data at the core:** the only market source; 7 of 11 checks are
  built on the onchain token/pools/OHLCV endpoints, including unique-trader
  wash signals and reserve semantics handled per CoinGecko's own definitions.
  Keyed Analyst path included; public GeckoTerminal tier honestly labelled.
  Straight about the key: the hackathon Analyst access form was submitted on
  2026-12-11 and the Analyst key arrived the same day (valid to 2026-12-31).
  The keyed path was smoke-tested live on 2026-12-11 14:47 WIB (07:47 UTC):
  ping on `pro-api.coingecko.com` returned 200, and a real BONK fetch came
  back labelled "CoinGecko API onchain (analyst plan)" — price
  $0.0000018392, FDV/market cap $161,835,868, token-side total reserve
  $1,301,665, 24h volume $407,997, 20 first-page pools (deepest Bonk/USDC,
  $186,447), 90 daily OHLCV candles, 7,975 buys / 8,708 sells in 24h, with
  the holder count honestly left null because this tier did not return it.
  One ping plus one token, not a re-validation: everything shown in the demo
  and validation is still the public tier, labelled as such.
- **Meaningful Solana use:** mint/freeze authorities, Token-2022 extension
  state (including present-but-null transfer hooks), largest accounts, raw
  TLV parsing fallback — read-only JSON-RPC.
- **An agent, not a lookup:** unattended watch mode with baselines,
  material-change judgement, bilingual alert memos, and failure behaviour
  designed for cron.
- **Works end to end from the README:** `python3 -m longtail_agent.server`,
  nothing to install, 97 offline tests, validation reproducible with zero
  requests from recorded snapshots.

## Built during the hackathon

New project, from scratch, December 2026: data layer, scorer, bilingual
memo, web UI, CLI, watch mode, validation dataset and documentation. No
template and no fabricated results; every figure traces to recorded
snapshots or results files in the repo.

*Not financial advice. Data provided by CoinGecko (onchain DEX data;
GeckoTerminal public tier when no key is set). On-chain data: Solana
JSON-RPC. Built by Zzzzzhannn.*
