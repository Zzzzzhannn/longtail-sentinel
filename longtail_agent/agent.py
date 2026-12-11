"""The agent: one address in, one grounded analysis out.

``analyze(address)`` merges the two data sources -- CoinGecko onchain DEX
data (core) and public Solana JSON-RPC (mint truth) -- into the shared
``TokenSnapshot`` from ``docs/SPEC.md`` and scores it.

Reliability rules, because this runs unattended in watch mode too:

* A bad address is a clear, immediate error -- no network call is wasted
  on something that cannot be a Solana mint.
* Partial failure is normal, not fatal. If CoinGecko rate-limits us but
  RPC answers (or the reverse), the token is still scored on what came
  back, with the failure in ``warnings``, lower confidence, and the
  missing checks ``unknown``. We never fill a gap with a guess, and we
  never route around a 429 (the fetchers stop; see ``http_client.py``).
* If *everything* fails the result is ``INSUFFICIENT_DATA``, not a crash
  and not a zero.
"""

from __future__ import annotations

from .cache import DiskCache
from .coingecko import fetch_market
from .memo import BAND_LABEL, BAND_MEANING, UNVERIFIED_TEXT, evidence_rows, render_memo
from .scoring import HARD_FLAGS, liquidity_figures, score_token, total_liquidity
from .solana_rpc import fetch_onchain

_BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


class InvalidAddress(ValueError):
    """The input cannot be a Solana address. Message is user-facing."""


def validate_address(address: str) -> str:
    """Return the stripped address, or raise :class:`InvalidAddress`.

    A Solana public key is 32 bytes, base58-encoded (32-44 characters, no
    ``0``/``O``/``I``/``l``). We decode it rather than pattern-matching, so
    an EVM ``0x...`` address, a transaction signature (64 bytes) or a
    truncated paste all fail here with a reason, not downstream as a
    confusing empty API response.
    """
    if not isinstance(address, str) or not address.strip():
        raise InvalidAddress("No address given. Paste a Solana token (mint) address.")
    text = address.strip()
    if text.lower().startswith("0x"):
        raise InvalidAddress(
            "That looks like an EVM (0x...) address. This tool checks Solana "
            "tokens; paste the Solana mint address instead.")
    bad = sorted({c for c in text if c not in _BASE58})
    if bad:
        raise InvalidAddress(
            f"Not a Solana address: {' '.join(repr(c) for c in bad)} "
            "never appears in base58. Check for a truncated or mistyped paste.")
    number = 0
    for char in text:
        number = number * 58 + _BASE58.index(char)
    leading_zeros = len(text) - len(text.lstrip("1"))
    decoded = leading_zeros + (number.bit_length() + 7) // 8
    if decoded != 32:
        raise InvalidAddress(
            f"Not a Solana token address: it decodes to {decoded} bytes, a mint "
            "address is 32. A transaction signature or a truncated paste looks "
            "like this.")
    return text


def _empty_market(address: str, warning: str) -> dict:
    return {
        "address": address, "network": "solana", "name": None, "symbol": None,
        "price_usd": None, "fdv_usd": None, "market_cap_usd": None,
        "total_reserve_usd": None, "volume_24h_usd": None,
        "price_change_pct": {"m5": None, "h1": None, "h6": None, "h24": None},
        "transactions_24h": {"buys": None, "sells": None, "buyers": None, "sellers": None},
        "pools": [], "ohlcv_daily": [], "holder_count": None,
        "coingecko_coin_id": None, "sources": {}, "warnings": [warning],
    }


def _empty_onchain(warning: str) -> dict:
    return {"onchain": {
                "program": None, "decimals": None, "supply": None,
                "mint_authority": None, "freeze_authority": None,
                "mint_authority_verified": False, "freeze_authority_verified": False,
                "extensions": [], "extension_details": {}, "transfer_fee_bps": None,
                "permanent_delegate": None, "transfer_hook_program": None,
                "largest_accounts": [], "holder_count": None},
            "sources": {}, "warnings": [warning]}


def analyze(address: str, *, cache: DiskCache | None = None,
            include_ohlcv: bool = True, include_largest: bool = True) -> dict:
    """``{"snapshot": TokenSnapshot, "score": score dict}`` for one mint.

    Raises :class:`InvalidAddress` only. Data-source failures land in
    ``snapshot["warnings"]`` and in the score's confidence. The
    ``include_*`` switches exist for batch callers managing a shared rate
    limit (see ``validation/run_validation.py``); defaults fetch everything.
    """
    address = validate_address(address)
    cache = cache or DiskCache()

    # The fetchers already turn API faults into warnings; this guard is for
    # the unexpected (a parser meeting a shape it has never seen), so one
    # source exploding can never take the other source's evidence with it.
    try:
        market = fetch_market(address, cache=cache, include_ohlcv=include_ohlcv)
    except Exception as exc:  # noqa: BLE001 - deliberate partial-failure wall
        market = _empty_market(
            address, f"Market fetch failed unexpectedly ({type(exc).__name__}: {exc}); "
                     "scored on on-chain data only.")
    try:
        chain = fetch_onchain(address, cache=cache, include_largest=include_largest)
    except Exception as exc:  # noqa: BLE001
        chain = _empty_onchain(
            f"Solana RPC fetch failed unexpectedly ({type(exc).__name__}: {exc}); "
            "authorities and extensions are unverified this run.")

    onchain = dict(chain.get("onchain") or {})
    holder_count_source = None
    if market.get("holder_count") is not None and onchain.get("holder_count") is None:
        # CoinGecko's paid tiers return a holder count; plain RPC cannot.
        # Record whose number it is so no table credits it to the RPC.
        onchain["holder_count"] = market["holder_count"]
        holder_count_source = "market"

    snapshot = {k: v for k, v in market.items()
                if k not in ("holder_count", "sources", "warnings")}
    snapshot.update({
        "address": address,
        "network": "solana",
        "onchain": onchain,
        "holder_count_source": holder_count_source,
        "sources": {**(market.get("sources") or {}), **(chain.get("sources") or {})},
        # Order preserved, exact duplicates dropped.
        "warnings": list(dict.fromkeys(
            [w for w in (market.get("warnings") or []) + (chain.get("warnings") or []) if w])),
    })
    return {"snapshot": snapshot, "score": score_token(snapshot)}


def analysis_payload(result: dict, *, include_memo: bool = False) -> dict:
    """Snapshot + score + the bilingual text a UI needs, in one JSON object.

    Hard flags and unverified items travel as stable ids in the score; the
    human text comes from the same tables scoring and memo use
    (``scoring.HARD_FLAGS``, ``memo.UNVERIFIED_TEXT``), so the CLI, the web
    UI and the Markdown memo can never describe a flag three different ways.
    Both languages are included so the EN/ID toggle needs no second fetch --
    which also means no second slice of anybody's rate limit.
    """
    snapshot, score = result["snapshot"], result["score"]
    liquidity, derived = total_liquidity(snapshot)
    aggregate, pool_sum = liquidity_figures(snapshot)
    band = score.get("band") or "INSUFFICIENT_DATA"
    payload = {
        "snapshot": snapshot,
        "score": score,
        "band_label": {"en": BAND_LABEL.get(band, (band, band))[0],
                       "id": BAND_LABEL.get(band, (band, band))[1]},
        "band_meaning": {"en": BAND_MEANING.get(band, BAND_MEANING["INSUFFICIENT_DATA"])[0],
                         "id": BAND_MEANING.get(band, BAND_MEANING["INSUFFICIENT_DATA"])[1]},
        "liquidity": {"usd": liquidity, "derived_from_pools": derived,
                      "aggregate_usd": aggregate, "pool_sum_usd": pool_sum},
        "hard_flag_details": [
            {"id": f, "cap": HARD_FLAGS[f][0], "en": HARD_FLAGS[f][1], "id_text": HARD_FLAGS[f][2]}
            for f in sorted((f for f in score.get("hard_flags") or [] if f in HARD_FLAGS),
                            key=lambda f: HARD_FLAGS[f][0])],
        "unverified_details": [
            {"id": item,
             "en": UNVERIFIED_TEXT.get(item, (item, item))[0],
             "id_text": UNVERIFIED_TEXT.get(item, (item, item))[1]}
            for item in score.get("unverified") or []],
        "evidence_rows": {
            lang: [{"figure": a, "value": b, "source": c}
                   for a, b, c in evidence_rows(snapshot, lang)]
            for lang in ("en", "id")},
    }
    if include_memo:
        payload["memo"] = {lang: render_memo(snapshot, score, lang)
                           for lang in ("en", "id")}
    return payload
