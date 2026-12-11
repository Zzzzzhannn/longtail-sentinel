# Watch mode — the agent between visits

A one-off check is a photograph. The events that hurt long-tail holders —
liquidity leaving, a transfer-hook program being set on an extension that
was null, a fee being raised — happen between visits, so the agent can keep
watch on its own:

```bash
python3 -m longtail_agent watch <address> [<address> ...] --once      # cron-friendly
python3 -m longtail_agent watch --watchlist watchlist.txt --interval 3600
```

`watchlist.txt` is one address per line (`#` comments) or a JSON list.
State lives in `.cache/watch-state.json` (`--state` / `LONGTAIL_WATCH_STATE`
to move it), alert memos in `.cache/alerts/` (`--alerts-dir`).

## What counts as material (and nothing else alerts)

1. **Band change** — e.g. MODERATE → HIGH.
2. **A new hard flag** — a score cap that was not there last check.
3. **Token-side liquidity down ≥30%** since the last check (the scored
   figure — CoinGecko's `total_reserve_in_usd`, this token only; see
   METHODOLOGY.md). Diffed only when both checks used the same figure
   (aggregate vs derived half-of-TVL fallback): a source switch is not
   liquidity leaving. Rises never alert.
4. **An authority change** — mint/freeze authority, permanent delegate,
   transfer-hook program, or transfer-fee rate — compared **only when both
   checks verified that field**. A rate-limited run that could not see the
   mint is not evidence the mint changed.

Price moves, small score drift and repeated old flags are noise: one quiet
line, state updated, no memo. An agent that alerts on noise gets muted
before the real alert.

## Reliability rules

- First check of a token records a **baseline**, never an alert.
- A **degraded** check (`INSUFFICIENT_DATA`, e.g. both providers
  rate-limited) never overwrites the last good baseline and never alerts,
  so the next good check still diffs against something meaningful.
- Alerts are bilingual (EN/ID) "what changed" plus the full risk memo with
  sources, printed and written to `.cache/alerts/<address>-<timestamp>.md`.
- State is written atomically; the interval has a 60s floor; fetches use the
  same disk cache, per-host throttle and 429 hard stop as everything else.
  No endpoint hopping, no wallet, no keys, no transactions, no posting —
  delivering the memo somewhere (email, Telegram) is deliberately left to
  the operator's own cron, not baked in with credentials.

Offline tests: `tests/test_watch.py` (baseline → quiet → alert, degraded
checks, unverified fields never diffed, hook-program-set detection).
