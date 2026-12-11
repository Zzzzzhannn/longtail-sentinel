"""Command line.

    python3 -m longtail_agent <solana-address> [--lang en|id] [--json] [--memo]
    python3 -m longtail_agent watch <address> [...] [--once] [--interval 3600]
    python3 -m longtail_agent watch --watchlist watchlist.txt
    python3 -m longtail_agent serve [--port 8765]     # same as -m longtail_agent.server

Exit codes: 0 = analysis ran (including INSUFFICIENT_DATA -- that is an
honest answer, not a failure), 2 = bad input.
"""

from __future__ import annotations

import argparse
import json
import sys
import textwrap
from pathlib import Path

from .agent import InvalidAddress, analysis_payload, analyze
from .env import load_dotenv
from .memo import BAND_LABEL, render_memo
from .scoring import format_number, format_pct, format_usd

_BAND_COLOUR = {"LOW": "32", "MODERATE": "33", "HIGH": "38;5;208",
                "EXTREME": "31", "INSUFFICIENT_DATA": "90"}
_STATUS_MARK = {"pass": ("✓", "32"), "warn": ("!", "33"),
                "fail": ("✗", "31"), "unknown": ("?", "90")}

T = {
    "en": {"confidence": "confidence", "liquidity": "liquidity", "volume": "24h volume",
           "flags": "HARD FLAGS (these cap the score)", "caps": "caps at",
           "checks": "CHECKS", "unverified": "COULD NOT VERIFY",
           "warnings": "Data warnings", "derived": "derived from pools, see evidence",
           "more": "Full memo with evidence table and sources: re-run with --memo. "
                   "Machine-readable: --json. Keep an eye on it: "
                   "python3 -m longtail_agent watch <address>",
           "not_advice": "Automated due diligence on public data, not financial advice."},
    "id": {"confidence": "keyakinan data", "liquidity": "likuiditas", "volume": "volume 24 jam",
           "flags": "TANDA BAHAYA KERAS (ini membatasi skor)", "caps": "maksimal",
           "checks": "PEMERIKSAAN", "unverified": "BELUM BISA DIVERIFIKASI",
           "warnings": "Catatan masalah data", "derived": "turunan dari pool, lihat bukti",
           "more": "Memo lengkap dengan tabel bukti dan sumber: jalankan lagi dengan --memo. "
                   "Format mesin: --json. Pantau terus: "
                   "python3 -m longtail_agent watch <alamat>",
           "not_advice": "Uji tuntas otomatis dari data publik, bukan saran keuangan."},
}


def _colour(text: str, code: str, enabled: bool) -> str:
    return f"\033[{code}m{text}\033[0m" if enabled else text


def _bar(ratio: float, width: int = 24) -> str:
    filled = max(0, min(width, round(ratio * width)))
    return "█" * filled + "░" * (width - filled)


def render_terminal(result: dict, lang: str = "en", colour: bool = True) -> str:
    payload = analysis_payload(result)
    snap, score, t = payload["snapshot"], payload["score"], T[lang]
    idx = 0 if lang == "en" else 1
    band = score.get("band") or "INSUFFICIENT_DATA"
    code = _BAND_COLOUR.get(band, "90")
    lines = ["", "  LongTail Sentinel — Solana token due diligence", "  " + "─" * 68]
    name = " · ".join(dict.fromkeys(x for x in (snap.get("symbol"), snap.get("name")) if x)) or "?"
    lines += [f"  {name}", f"  {snap.get('address')}", ""]
    if score.get("score") is None:
        lines.append("  " + _colour(f"  — /100   {BAND_LABEL[band][idx]}", code, colour))
    else:
        lines.append("  " + _colour(
            f"{score['score']:>3} /100   {_bar(score['score'] / 100, 32)}   "
            f"{BAND_LABEL.get(band, (band, band))[idx]}", code, colour))
    liquidity = payload["liquidity"]
    liq = format_usd(liquidity["usd"], lang)
    if liquidity["derived_from_pools"]:
        liq += f" ({t['derived']})"
    lines += ["",
              f"  {t['confidence']} {format_pct((score.get('confidence') or 0) * 100, lang, 0)}"
              f"   ·   {t['liquidity']} {liq}"
              f"   ·   {t['volume']} {format_usd(snap.get('volume_24h_usd'), lang)}"
              f"   ·   FDV {format_usd(snap.get('fdv_usd'), lang)}", ""]
    lines += ["  " + line for line in textwrap.wrap(payload["band_meaning"][lang], 72)] + [""]

    if payload["hard_flag_details"]:
        lines.append("  " + _colour(t["flags"], "31", colour))
        for flag in payload["hard_flag_details"]:
            text = flag["en"] if lang == "en" else flag["id_text"]
            lines += ["   ✗ " + line if i == 0 else "     " + line
                      for i, line in enumerate(
                          textwrap.wrap(f"{text} ({t['caps']} {flag['cap']}/100)", 68))]
        lines.append("")

    lines.append(f"  {t['checks']}")
    for check in score.get("checks") or []:
        mark, mark_code = _STATUS_MARK.get(check["status"], ("?", "90"))
        label = check.get(f"label_{lang}") or check["id"]
        if check["status"] == "unknown":
            bar, points = "·" * 24, "   —   "
        else:
            bar = _bar(check["points"] / check["max_points"] if check["max_points"] else 0)
            points = (f"{format_number(check['points'], lang, 1):>5}/"
                      f"{format_number(check['max_points'], lang, 1):<5}")
        lines.append(f"   {_colour(mark, mark_code, colour)} {label[:38]:<38} "
                     f"{_colour(bar, mark_code, colour)} {points}")
        lines += ["       " + line
                  for line in textwrap.wrap(check.get(f"evidence_{lang}") or "", 66)]
    lines += ["", f"  {t['unverified']}"]
    for item in payload["unverified_details"]:
        text = item["en"] if lang == "en" else item["id_text"]
        lines += ["   · " + line if i == 0 else "     " + line
                  for i, line in enumerate(textwrap.wrap(text, 68))]
    if snap.get("warnings"):
        lines += ["", f"  {t['warnings']}:"]
        lines += ["   - " + line for w in snap["warnings"]
                  for line in textwrap.wrap(w, 68)]
    sources = snap.get("sources") or {}
    lines += ["", "  " + "─" * 68]
    for group in ("market", "onchain"):
        entry = sources.get(group) or {}
        if entry.get("label"):
            lines.append(f"  {group}: {entry['label']}"
                         + (f" · {entry['fetched_at']}" if entry.get("fetched_at") else ""))
    lines += ["  " + line for line in textwrap.wrap(t["more"], 72)]
    lines += [f"  {t['not_advice']}", ""]
    return "\n".join(lines)


def _analyze_cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m longtail_agent",
        description="Grounded risk check for one Solana token "
                    "(CoinGecko onchain data + Solana RPC). "
                    "Subcommands: watch, serve.")
    parser.add_argument("address", help="Solana token (mint) address")
    parser.add_argument("--lang", choices=("en", "id"), default="en",
                        help="en = English, id = Bahasa Indonesia")
    parser.add_argument("--json", action="store_true", help="full JSON payload")
    parser.add_argument("--memo", action="store_true", help="full Markdown risk memo")
    parser.add_argument("--no-colour", "--no-color", action="store_true")
    args = parser.parse_args(argv)
    result = analyze(args.address)
    if args.json:
        print(json.dumps(analysis_payload(result, include_memo=args.memo),
                         indent=2, ensure_ascii=False))
    elif args.memo:
        print(render_memo(result["snapshot"], result["score"], args.lang))
    else:
        print(render_terminal(result, args.lang,
                              colour=sys.stdout.isatty() and not args.no_colour))
    return 0


def _watch_cli(argv: list[str]) -> int:
    from .watch import MIN_INTERVAL_SECONDS, parse_watchlist, run_watch
    parser = argparse.ArgumentParser(
        prog="python3 -m longtail_agent watch",
        description="Re-check tokens on a schedule and alert only on material "
                    "change: band change, new hard flag, liquidity -30%, or an "
                    "authority change. First check records a baseline.")
    parser.add_argument("addresses", nargs="*", help="Solana token addresses")
    parser.add_argument("--watchlist", help="file: one address per line (# comments) or JSON list")
    parser.add_argument("--interval", type=int, default=3600,
                        help=f"seconds between checks (default 3600, floor {MIN_INTERVAL_SECONDS})")
    parser.add_argument("--once", action="store_true", help="one pass, then exit (cron-friendly)")
    parser.add_argument("--lang", choices=("en", "id"), default="en")
    parser.add_argument("--state", help="state file (default .cache/watch-state.json)")
    parser.add_argument("--alerts-dir", help="where alert memos are written")
    args = parser.parse_args(argv)
    addresses = list(args.addresses)
    if args.watchlist:
        addresses += parse_watchlist(Path(args.watchlist).read_text(encoding="utf-8"))
    if not addresses:
        parser.error("give at least one address or --watchlist")
    try:
        run_watch(addresses, interval=args.interval, once=args.once, lang=args.lang,
                  state_path=Path(args.state) if args.state else None,
                  alerts_dir=Path(args.alerts_dir) if args.alerts_dir else None)
    except KeyboardInterrupt:
        print("\n[watch] stopped.")
    return 0


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if argv and argv[0] == "watch":
            return _watch_cli(argv[1:])
        if argv and argv[0] == "serve":
            from .server import main as serve
            return serve(argv[1:])
        return _analyze_cli(argv)
    except InvalidAddress as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
