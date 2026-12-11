"""Watch mode: the agent re-checks tokens on its own and only speaks up
when something material changed.

A dashboard answers when asked. The thing that actually hurts long-tail
holders happens between visits: liquidity leaves, a hook program gets set
on an extension that was null, a mint authority appears. So watch mode
records a baseline summary per token and, on every re-check, diffs four
material things -- and only those four, because an agent that alerts on
noise gets muted before the real alert:

1. **Band change** (e.g. MODERATE -> HIGH).
2. **A new hard flag** (a cap that was not there last time).
3. **Liquidity down 30% or more** since the last check (the classic rug
   signature is liquidity leaving faster than price falls).
4. **An authority change**: mint/freeze authority, permanent delegate,
   transfer-hook program, or transfer-fee rate. Compared only when both
   checks actually verified that field -- a rate-limited run that could
   not see the mint is not evidence the mint changed.

No material change = one quiet line, state updated, no memo. Material
change = an alert memo (what changed, in English and Indonesian, then the
full risk memo) printed and written to disk.

Reliability details: the first check of a token is a baseline, never an
alert; a degraded check (``INSUFFICIENT_DATA``, e.g. both providers
rate-limited) never overwrites a good baseline and never alerts; state is
written atomically; the loop respects the fetchers' caching and 429 hard
stops, and the interval has a floor so it cannot be turned into a hammer.

    python3 -m longtail_agent watch <address> [<address> ...] --once
    python3 -m longtail_agent watch --watchlist watchlist.txt --interval 3600

State: ``.cache/watch-state.json`` (``LONGTAIL_WATCH_STATE`` to move it).
Alert memos: ``.cache/alerts/`` (``--alerts-dir`` to move them).
Read-only throughout: no wallet, no keys, no transactions, no posting.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from .agent import analyze, validate_address
from .cache import default_cache_dir
from .memo import render_memo
from .scoring import HARD_FLAGS, format_usd, snapshot_time, total_liquidity

LIQUIDITY_DROP_PCT = 30.0
MIN_INTERVAL_SECONDS = 60

# summary key -> (English, Indonesian) for authority-change alerts
_AUTHORITY_LABELS = {
    "mint_authority": ("mint authority", "mint authority"),
    "freeze_authority": ("freeze authority", "freeze authority"),
    "permanent_delegate": ("permanent delegate", "permanent delegate"),
    "transfer_hook_program": ("transfer-hook program", "program transfer hook"),
    "transfer_fee_bps": ("transfer fee (bps)", "transfer fee (bps)"),
}


def default_state_path() -> Path:
    return Path(os.environ.get("LONGTAIL_WATCH_STATE",
                               default_cache_dir() / "watch-state.json"))


def parse_watchlist(text: str) -> list[str]:
    """One address per line (``#`` comments allowed) or a JSON list."""
    text = text.strip()
    if text.startswith("["):
        items = json.loads(text)
        raw = [i if isinstance(i, str) else i.get("address", "") for i in items]
    else:
        raw = [line.split("#", 1)[0].strip() for line in text.splitlines()]
    return [validate_address(a) for a in raw if a and str(a).strip()]


def summarize(result: dict) -> dict:
    """The small, diffable record kept between checks. Everything in it is
    copied from the snapshot/score -- nothing recomputed differently."""
    snap, score = result["snapshot"], result["score"]
    onchain = snap.get("onchain") or {}
    liquidity, derived = total_liquidity(snap)
    return {
        "address": snap.get("address"),
        "symbol": snap.get("symbol"),
        "checked_at": snapshot_time(snap).isoformat().replace("+00:00", "Z"),
        "score": score.get("score"),
        "band": score.get("band"),
        "confidence": score.get("confidence"),
        "hard_flags": sorted(score.get("hard_flags") or []),
        "liquidity_usd": liquidity,
        "liquidity_derived_from_pools": derived,
        "price_usd": snap.get("price_usd"),
        "program": onchain.get("program"),
        "mint_authority": onchain.get("mint_authority"),
        "freeze_authority": onchain.get("freeze_authority"),
        "mint_authority_verified": bool(onchain.get("mint_authority_verified")),
        "freeze_authority_verified": bool(onchain.get("freeze_authority_verified")),
        "permanent_delegate": onchain.get("permanent_delegate"),
        "transfer_hook_program": onchain.get("transfer_hook_program"),
        "transfer_fee_bps": onchain.get("transfer_fee_bps"),
        "sources": snap.get("sources") or {},
    }


def _authority_comparable(key: str, old: dict, new: dict) -> bool:
    """Only diff a field both checks actually saw."""
    if key in ("mint_authority", "freeze_authority"):
        return bool(old.get(f"{key}_verified")) and bool(new.get(f"{key}_verified"))
    return bool(old.get("program")) and bool(new.get("program"))


def diff_summaries(old: dict, new: dict) -> list[dict]:
    """Material changes only: ``[{"kind", "en", "id"}, ...]``, possibly []."""
    changes: list[dict] = []
    if old.get("band") != new.get("band"):
        changes.append({
            "kind": "band_change",
            "en": (f"Risk band {old.get('band')} -> {new.get('band')} "
                   f"(score {old.get('score')} -> {new.get('score')})."),
            "id": (f"Band risiko {old.get('band')} -> {new.get('band')} "
                   f"(skor {old.get('score')} -> {new.get('score')}).")})
    for flag in sorted(set(new.get("hard_flags") or []) - set(old.get("hard_flags") or [])):
        cap, en, idn = HARD_FLAGS.get(flag, (None, flag, flag))
        changes.append({
            "kind": "new_hard_flag", "flag": flag,
            "en": f"New hard flag: {en}" + (f" (caps the score at {cap}/100)." if cap else "."),
            "id": f"Tanda bahaya keras baru: {idn}" + (f" (membatasi skor maksimal {cap}/100)." if cap else ".")})
    before, after = old.get("liquidity_usd"), new.get("liquidity_usd")
    # Same figure both times, or no diff: the token-side aggregate and the
    # derived half-of-TVL fallback are the same unit but not the same
    # measurement, and a source switch is not liquidity leaving.
    comparable = (bool(old.get("liquidity_derived_from_pools"))
                  == bool(new.get("liquidity_derived_from_pools")))
    if comparable and before and after is not None and after <= before * (1 - LIQUIDITY_DROP_PCT / 100):
        drop = (1 - after / before) * 100
        changes.append({
            "kind": "liquidity_drop",
            "en": (f"Token-side liquidity down {drop:.1f}% since the last check: "
                   f"{format_usd(before)} -> {format_usd(after)}."),
            "id": (f"Likuiditas sisi token turun {str(round(drop, 1)).replace('.', ',')}% sejak "
                   f"pemeriksaan terakhir: {format_usd(before, 'id')} -> "
                   f"{format_usd(after, 'id')}.")})
    for key, (label_en, label_id) in _AUTHORITY_LABELS.items():
        if _authority_comparable(key, old, new) and old.get(key) != new.get(key):
            show = lambda v, lang: (  # noqa: E731
                ("none" if lang == "en" else "tidak ada") if v is None else str(v))
            changes.append({
                "kind": "authority_change", "field": key,
                "en": (f"{label_en.capitalize()} changed: {show(old.get(key), 'en')} "
                       f"-> {show(new.get(key), 'en')} (verified on-chain both times)."),
                "id": (f"{label_id.capitalize()} berubah: {show(old.get(key), 'id')} "
                       f"-> {show(new.get(key), 'id')} (terverifikasi on-chain dua-duanya).")})
    return changes


def load_state(path: Path) -> dict:
    try:
        state = json.loads(Path(path).read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(path: Path, state: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)  # atomic: a killed loop never leaves half a state file


def _alert_memo(result: dict, old: dict, new: dict, changes: list[dict], lang: str) -> str:
    symbol = new.get("symbol") or new.get("address")
    lines = [f"# Alert: {symbol} changed materially", "",
             f"Previous check: {old.get('checked_at')} · score {old.get('score')} "
             f"({old.get('band')}) · liquidity {format_usd(old.get('liquidity_usd'))}",
             f"This check:     {new.get('checked_at')} · score {new.get('score')} "
             f"({new.get('band')}) · liquidity {format_usd(new.get('liquidity_usd'))}",
             "", "## What changed / Apa yang berubah", ""]
    for change in changes:
        lines.append(f"- {change['en']}")
        lines.append(f"  {change['id']}")
    lines += ["", "---", "", render_memo(result["snapshot"], result["score"], lang)]
    return "\n".join(lines)


def check_once(addresses: list[str], *, state_path: Path | None = None,
               alerts_dir: Path | None = None, lang: str = "en",
               analyzer=analyze) -> list[dict]:
    """One pass over the watchlist. Returns one report dict per token:
    ``status`` is baseline | unchanged | alert | degraded."""
    state_path = Path(state_path) if state_path else default_state_path()
    alerts_dir = Path(alerts_dir) if alerts_dir else state_path.parent / "alerts"
    state = load_state(state_path)
    reports = []
    for address in addresses:
        address = validate_address(address)
        result = analyzer(address)
        new = summarize(result)
        old = state.get(address)
        report = {"address": address, "summary": new, "changes": [],
                  "alert_memo": None, "alert_path": None,
                  "warnings": result["snapshot"].get("warnings") or []}
        if new["score"] is None:
            # Rate-limited or vanished data. Keeping the last good baseline
            # is what makes the *next* diff meaningful.
            report["status"] = "degraded"
            reports.append(report)
            continue
        if old is None:
            report["status"] = "baseline"
        else:
            report["changes"] = diff_summaries(old, new)
            if report["changes"]:
                report["status"] = "alert"
                report["alert_memo"] = _alert_memo(result, old, new,
                                                   report["changes"], lang)
                alerts_dir.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                path = alerts_dir / f"{address[:8]}-{stamp}.md"
                path.write_text(report["alert_memo"], encoding="utf-8")
                report["alert_path"] = str(path)
            else:
                report["status"] = "unchanged"
        state[address] = new
        reports.append(report)
    save_state(state_path, state)
    return reports


def run_watch(addresses: list[str], *, interval: int = 3600, once: bool = False,
              state_path: Path | None = None, alerts_dir: Path | None = None,
              lang: str = "en", analyzer=analyze, emit=print) -> list[dict]:
    """Loop (or one pass), printing a line per token and full alert memos."""
    interval = max(int(interval), MIN_INTERVAL_SECONDS)
    while True:
        reports = check_once(addresses, state_path=state_path,
                             alerts_dir=alerts_dir, lang=lang, analyzer=analyzer)
        for report in reports:
            s = report["summary"]
            name = s.get("symbol") or report["address"][:8] + "…"
            if report["status"] == "alert":
                emit(report["alert_memo"])
                emit(f"[watch] alert memo written to {report['alert_path']}")
            elif report["status"] == "degraded":
                emit(f"[watch] {name}: insufficient data this check "
                     f"({'; '.join(report['warnings'][:1]) or 'no data returned'}); "
                     "last good baseline kept, no alert.")
            else:
                emit(f"[watch] {name}: {s['score']}/100 {s['band']} · liquidity "
                     f"{format_usd(s.get('liquidity_usd'))} · "
                     + ("baseline recorded." if report["status"] == "baseline"
                        else "no material change."))
        if once:
            return reports
        emit(f"[watch] next check in {interval}s (Ctrl-C to stop)")
        time.sleep(interval)
