"""Deterministic risk scoring for Solana long-tail tokens.

Input is the shared ``TokenSnapshot`` dict defined in ``docs/SPEC.md``; output
is the score dict defined there. Standard library only, no network, no LLM.

Design rules (see ``docs/METHODOLOGY.md`` for weights, thresholds and limits):

* Every check that lacks data is ``unknown`` -- missing data lowers confidence
  and can cap the band, it never silently passes.
* The headline score is earned points over *scorable* points, then hard caps
  are applied, so a single severe fact (permanent delegate, live mint
  authority on thin liquidity, ...) cannot be averaged away by good marks
  elsewhere.
* ``max_points`` in a check is the scorable maximum for that check (a check
  scored on half its inputs reports half its full weight), except that a fully
  unknown check keeps its full weight so consumers never divide by zero.
* No value is ever invented: if a field is ``None`` the evidence says so.
"""

from __future__ import annotations

import math
import re
import statistics
from datetime import datetime, timezone

# --------------------------------------------------------------------------
# Formatting helpers (shared with memo.py). Indonesian uses "." for thousands
# and "," for decimals; English the reverse.
# --------------------------------------------------------------------------


def _localise(text: str, lang: str) -> str:
    if lang != "id":
        return text
    return text.replace(",", "\0").replace(".", ",").replace("\0", ".")


def format_number(value: float | int | None, lang: str = "en", decimals: int = 0) -> str:
    if value is None:
        return "tidak tersedia" if lang == "id" else "unavailable"
    return _localise(f"{value:,.{decimals}f}", lang)


def format_usd(value: float | None, lang: str = "en") -> str:
    """USD amount, exact enough to audit (no $1.2M-style rounding)."""
    if value is None:
        return "tidak tersedia" if lang == "id" else "unavailable"
    if abs(value) >= 1000:
        text = f"{value:,.0f}"
    elif abs(value) >= 1:
        text = f"{value:,.2f}"
    elif value == 0:
        text = "0"
    else:  # sub-dollar: keep ~4 significant digits
        decimals = max(4, -math.floor(math.log10(abs(value))) + 3)
        text = f"{value:,.{min(decimals, 12)}f}".rstrip("0").rstrip(".")
        if "." not in text:
            text += ".00"
        elif len(text.split(".")[1]) == 1:
            text += "0"
    return "$" + _localise(text, lang)


def format_pct(value: float | None, lang: str = "en", decimals: int = 1) -> str:
    if value is None:
        return "tidak tersedia" if lang == "id" else "unavailable"
    return _localise(f"{value:,.{decimals}f}", lang) + "%"


def _fmt_ratio(value: float, lang: str) -> str:
    return _localise(f"{value:,.2f}", lang) + ("x" if lang == "en" else "x")


# --------------------------------------------------------------------------
# Small shared utilities
# --------------------------------------------------------------------------

WEIGHTS = {
    "liquidity_depth": 18.0,
    "pool_concentration": 6.0,
    "pool_age": 8.0,
    "volume_sanity": 10.0,
    "buy_sell_balance": 5.0,
    "holder_concentration": 13.0,
    "mint_authority": 10.0,
    "freeze_authority": 6.0,
    "token_extensions": 10.0,
    "drawdown": 8.0,
    "volatility": 6.0,
}
assert sum(WEIGHTS.values()) == 100.0

LABELS = {
    "liquidity_depth": ("Liquidity depth", "Kedalaman likuiditas"),
    "pool_concentration": ("Pool concentration", "Konsentrasi pool"),
    "pool_age": ("Pool age", "Umur pool"),
    "volume_sanity": ("Volume sanity / wash heuristic", "Kewajaran volume / indikasi wash trading"),
    "buy_sell_balance": ("Buy-sell balance (24h)", "Keseimbangan beli-jual (24 jam)"),
    "holder_concentration": ("Holder concentration", "Konsentrasi holder"),
    "mint_authority": ("Mint authority", "Mint authority (hak mencetak token baru)"),
    "freeze_authority": ("Freeze authority", "Freeze authority (hak membekukan akun)"),
    "token_extensions": ("Token-2022 extensions", "Ekstensi Token-2022"),
    "drawdown": ("Drawdown from OHLCV high", "Penurunan dari harga tertinggi di data OHLCV"),
    "volatility": ("Volatility (daily)", "Volatilitas (harian)"),
}

# A token needs at least this much scorable evidence before we will band it.
MIN_CONFIDENCE = 0.40
MIN_CHECKS_WITH_DATA = 4


def _interp(x: float, anchors: list[tuple[float, float]], log_x: bool = False) -> float:
    """Piecewise-linear score between (value, points) anchors, clamped.

    Continuous interpolation (rather than cliffs at round numbers) so a token
    at $99k liquidity is not treated very differently from one at $101k.
    """
    if log_x:
        x = math.log10(max(x, 1e-9))
        anchors = [(math.log10(max(a, 1e-9)), p) for a, p in anchors]
    if x <= anchors[0][0]:
        return anchors[0][1]
    if x >= anchors[-1][0]:
        return anchors[-1][1]
    for (x0, y0), (x1, y1) in zip(anchors, anchors[1:]):
        if x0 <= x <= x1:
            if x1 == x0:
                return y1
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return anchors[-1][1]  # pragma: no cover - unreachable


def _parse_ts(value) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def snapshot_time(snapshot: dict) -> datetime:
    """Reference 'now' = when the data was fetched, so scoring a recorded
    snapshot later gives the same answer as scoring it live."""
    times = []
    for group in (snapshot.get("sources") or {}).values():
        if isinstance(group, dict):
            dt = _parse_ts(group.get("fetched_at"))
            if dt:
                times.append(dt)
    return max(times) if times else datetime.now(timezone.utc)


def _source_label(snapshot: dict, group: str, fallback: str) -> str:
    entry = (snapshot.get("sources") or {}).get(group) or {}
    label = entry.get("label") if isinstance(entry, dict) else None
    return label or fallback


def market_source(snapshot: dict) -> str:
    return _source_label(snapshot, "market", "market data (source label not recorded)")


def onchain_source(snapshot: dict) -> str:
    return _source_label(snapshot, "onchain", "Solana JSON-RPC (source label not recorded)")


def liquidity_figures(snapshot: dict) -> tuple[float | None, float | None]:
    """(token_side_aggregate_usd, sum_of_returned_pool_tvl_usd), both verbatim.

    These are DIFFERENT UNITS, not two estimates of one number -- the
    correction of 2026-12-11, after the validation run found the pool sum
    larger for 40/42 tokens (median 2.000x, ~1.95-1.99x even for
    single-pool tokens). CoinGecko's docs state it outright:
    ``total_reserve_in_usd`` "represents the total reserve of the requested
    token only across all its pools, not both tokens in a pair"
    (docs.coingecko.com/reference/tokens-data-contract-addresses-multi),
    and their onchain guide says token liquidity = ``total_reserve_in_usd``,
    pool liquidity = ``reserve_in_usd``. For pool ``reserve_in_usd`` the
    docs give no prose definition, but their own worked example settles it:
    base_token_liquidity_usd $5,248.99 + quote_token_liquidity_usd $112.11
    = reserve_in_usd $5,361.10 -- both sides, i.e. pool TVL. So a token
    aggregate smaller than its deepest pool (PINO $55,930 vs $93,420;
    CASH $436,139 vs $2,671,759) is expected arithmetic, not an indexing
    inconsistency, and ``max()`` of the two was a unit error that
    systematically picked the larger unit. Neither figure is edited or
    hidden; the evidence text always names both. See docs/METHODOLOGY.md.
    """
    total = snapshot.get("total_reserve_usd")
    reserves = [float(p["reserve_usd"]) for p in snapshot.get("pools") or []
                if isinstance(p, dict) and p.get("reserve_usd") is not None]
    return (float(total) if total is not None else None,
            float(sum(reserves)) if reserves else None)


def total_liquidity(snapshot: dict) -> tuple[float | None, bool]:
    """(scored_liquidity_usd, derived_from_pools) -- always TOKEN-SIDE.

    The token aggregate whenever the API returns it: one consistent,
    documented definition for every token (the requested token's reserve
    across all its pools), in the unit exit slippage actually scales with
    (on a balanced constant-product pool the token side equals the quote
    side at spot, and selling 5% of one side moves spot price ~9%; TVL
    counts the tokens you are selling as if they were the bid). Pool TVL
    summed over a first page also adds stranded/inactive
    concentrated-liquidity reserves a seller cannot necessarily hit
    (validation: up to 20.2x the aggregate). Caveat, printed in the memo:
    in an imbalanced concentrated-liquidity pool the token side is a
    proxy for the quote-side bid, not the bid itself, and can understate
    or overstate it -- which is why pool TVL and the deepest pool are
    always displayed next to the scored figure.

    Fallback, aggregate missing only: HALF the returned pool TVL,
    ``derived=True``. Half, not the raw sum, so the fallback stays in the
    same one-sided unit as every threshold (exact for balanced pools, an
    approximation otherwise) instead of rewarding missing data with the
    larger unit.
    """
    aggregate, pool_tvl = liquidity_figures(snapshot)
    if aggregate is not None:
        return aggregate, False
    if pool_tvl is not None:
        return pool_tvl / 2.0, True
    return None, False


def pool_tvl(snapshot: dict) -> tuple[float | None, bool]:
    """(both_sides_tvl_usd, derived) for ratios whose unit is TVL.

    Turnover (24h volume / liquidity) is conventionally volume over pool
    TVL, and its anchors were set that way: CASH did $7.17M of volume
    through $2.78M of returned pool TVL (2.6x, busy) but 16.4x its
    $436k token-side reserve, which would have fired the "extreme churn"
    hard cap on a deep Orca pool -- a false sentence caused by mixing
    units, exactly the bug being fixed. Returned pools only (first page);
    if none were returned, twice the token-side aggregate, derived.
    """
    aggregate, tvl = liquidity_figures(snapshot)
    if tvl is not None:
        return tvl, False
    if aggregate is not None:
        return aggregate * 2.0, True
    return None, False

class _Check:
    __slots__ = ("id", "points", "scorable", "evidence_en", "evidence_id", "source", "status")

    def __init__(self, cid, points, scorable, en, idn, source, status=None):
        self.id, self.points, self.scorable = cid, points, scorable
        self.evidence_en, self.evidence_id, self.source = en, idn, source
        if status:
            self.status = status
        elif scorable <= 0:
            self.status = "unknown"
        else:
            ratio = points / scorable
            self.status = "pass" if ratio >= 0.75 else "warn" if ratio >= 0.40 else "fail"

    @property
    def data_fraction(self) -> float:
        return self.scorable / WEIGHTS[self.id] if WEIGHTS[self.id] else 0.0

    def as_dict(self) -> dict:
        label_en, label_id = LABELS[self.id]
        return {
            "id": self.id,
            "label_en": label_en,
            "label_id": label_id,
            "points": round(self.points, 2),
            "max_points": round(self.scorable if self.scorable > 0 else WEIGHTS[self.id], 2),
            "status": self.status,
            "evidence_en": self.evidence_en,
            "evidence_id": self.evidence_id,
            "source": self.source,
        }


def _unknown(cid: str, en: str, idn: str, source: str) -> _Check:
    return _Check(cid, 0.0, 0.0, en, idn, source, status="unknown")


# --------------------------------------------------------------------------
# Individual checks. Each returns (_Check, facts) where facts feeds hard caps.
# --------------------------------------------------------------------------


def _check_liquidity(snap, src):
    liq, derived = total_liquidity(snap)
    if liq is None:
        return _unknown("liquidity_depth",
                        "No liquidity figure was returned, so exit depth cannot be judged.",
                        "Tidak ada data likuiditas yang kembali, jadi kedalaman pasar untuk keluar belum bisa dinilai.",
                        src), {}
    # Absolute depth: 12 pts, log scale. $5k barely absorbs a retail exit,
    # $25k is thin, $100k workable, $500k+ comfortable for long-tail size.
    points = _interp(liq, [(500, 0.0), (5_000, 3.0), (25_000, 6.0), (100_000, 8.5),
                           (500_000, 10.5), (2_000_000, 12.0)], log_x=True) if liq > 0 else 0.0
    scorable = 12.0
    fdv, fdv_name_en, fdv_name_id = snap.get("fdv_usd"), "FDV", "FDV"
    if fdv is None:
        fdv, fdv_name_en, fdv_name_id = snap.get("market_cap_usd"), "market cap", "market cap"
    ratio_pct = None
    aggregate, tvl = liquidity_figures(snap)
    pools = [q for q in snap.get("pools") or []
             if isinstance(q, dict) and q.get("reserve_usd") is not None]
    deepest = max(pools, key=lambda q: q["reserve_usd"], default=None)
    if derived:
        en = (f"Scored liquidity {format_usd(liq)} (derived: the token-level "
              f"aggregate was missing, so this is half of the {format_usd(tvl)} "
              f"both-sides TVL of the returned pools -- the one-sided unit the "
              f"thresholds use, exact only for balanced pools)")
        idn = (f"Likuiditas yang dinilai {format_usd(liq, 'id')} (turunan: angka "
               f"total di level token tidak tersedia, jadi ini separuh dari "
               f"{format_usd(tvl, 'id')} TVL dua sisi pool yang dikembalikan -- "
               f"satuan satu sisi yang dipakai ambang batasnya, tepat hanya "
               f"untuk pool yang seimbang)")
    else:
        en = (f"Scored liquidity {format_usd(liq)} (token-side reserve across "
              f"all pools, as CoinGecko defines total_reserve_in_usd: the "
              f"requested token only, not both sides of the pair)")
        idn = (f"Likuiditas yang dinilai {format_usd(liq, 'id')} (cadangan sisi "
               f"token di semua pool, sesuai definisi CoinGecko untuk "
               f"total_reserve_in_usd: token yang ditanya saja, bukan dua sisi "
               f"pair-nya)")
    if tvl is not None and deepest is not None:
        # Never hide the other unit: a seller reading only the token side
        # would under-read a deep imbalanced pool (CASH: $436k token-side,
        # $2.67M deepest Orca pool), and only the TVL would over-read
        # stranded reserves. Both, labelled, every time.
        where = deepest.get("dex") or deepest.get("name")
        en += (f". For scale, the returned pools (first page) hold {format_usd(tvl)} of "
               f"both-sides TVL, deepest pool"
               + (f" ({where})" if where else "")
               + f" {format_usd(deepest['reserve_usd'])}; TVL is not scored "
               f"because it counts the tokens being sold as if they were the "
               f"bid and can include stranded reserves, and in an imbalanced "
               f"concentrated-liquidity pool the token side is a proxy for "
               f"the quote-side bid, not the bid itself")
        idn += (f". Sebagai pembanding, pool yang dikembalikan (halaman pertama) memegang "
                f"{format_usd(tvl, 'id')} TVL dua sisi, pool terdalam"
                + (f" ({where})" if where else "")
                + f" {format_usd(deepest['reserve_usd'], 'id')}; TVL tidak "
                f"dinilai karena menghitung token yang dijual seolah itu "
                f"bid-nya dan bisa termasuk cadangan yang terdampar, dan di "
                f"pool likuiditas terkonsentrasi yang tidak seimbang sisi "
                f"token cuma pendekatan bid sisi quote, bukan bid-nya sendiri")
    if fdv:
        ratio_pct = liq / fdv * 100
        sub = _interp(ratio_pct, [(0.1, 0.0), (0.5, 1.0), (1.0, 2.0), (3.0, 3.5),
                                  (8.0, 5.0), (20.0, 6.0)], log_x=True) if ratio_pct > 0 else 0.0
        # Absolute depth dominates for big tokens: $2M of liquidity is a real
        # exit even if it is <1% of a multi-billion FDV, so floor the ratio part.
        if liq >= 1_000_000:
            sub = max(sub, 4.0)
        elif liq >= 500_000:
            sub = max(sub, 3.0)
        points += sub
        scorable += 6.0
        en += f". The scored figure is {format_pct(ratio_pct, decimals=2)} of {fdv_name_en} {format_usd(fdv)}."
        idn += f". Angka yang dinilai itu setara {format_pct(ratio_pct, 'id', 2)} dari {fdv_name_id} {format_usd(fdv, 'id')}."
        if ratio_pct < 1.0 and liq < 500_000:
            en += " Under 1% of valuation is actually tradeable; a modest sell moves the price a lot."
            idn += " Kurang dari 1% valuasinya yang benar-benar bisa diperdagangkan; penjualan kecil saja sudah menggeser harga jauh."
    else:
        en += ". FDV/market cap unavailable, so liquidity versus valuation was not scored."
        idn += ". FDV/market cap tidak tersedia, jadi perbandingan likuiditas terhadap valuasi tidak dinilai."
    if liq < 25_000:
        en += " Below $25,000, slippage on exit is usually severe and one wallet can dominate the pool."
        idn += " Di bawah $25.000, slippage saat keluar biasanya parah dan satu wallet saja bisa mendominasi pool."
    return _Check("liquidity_depth", points, scorable, en, idn, src), \
        {"liquidity": liq, "liquidity_pct_fdv": ratio_pct}


def _check_pool_concentration(snap, src):
    pools = [p for p in snap.get("pools") or [] if isinstance(p, dict) and p.get("reserve_usd")]
    # Denominator = the returned pools' own TVL: pool reserves among
    # themselves, one unit. Against the token-side aggregate this share
    # routinely exceeded 100% (different units, see liquidity_figures);
    # against max() it was diluted whenever the aggregate covered pools
    # the first page did not return. Limit, in the evidence: first page.
    liq = float(sum(p["reserve_usd"] for p in pools)) if pools else None
    if not pools or not liq:
        return _unknown("pool_concentration",
                        "No pool-level reserves returned, so pool concentration is unknown.",
                        "Data cadangan per pool tidak kembali, jadi konsentrasi pool belum diketahui.",
                        src), {}
    pools.sort(key=lambda p: p["reserve_usd"], reverse=True)
    # The clamp stays as a belt-and-braces guard against float dust.
    share = min(100.0, pools[0]["reserve_usd"] / liq * 100)
    # One pool is normal on Solana, so 100% is penalised, not condemned.
    points = _interp(share, [(40, 6.0), (60, 5.2), (75, 4.4), (90, 3.4), (100, 2.5)])
    dex = pools[0].get("dex") or pools[0].get("name")
    en = (f"{len(pools)} pool(s) with reserves; the largest"
          + (f" ({dex})" if dex else "")
          + f" holds {format_pct(share)} of the returned pools' TVL "
            f"({format_usd(pools[0]['reserve_usd'])} of {format_usd(liq)}, both sides; "
            f"first page of pools only).")
    idn = (f"{len(pools)} pool punya cadangan; yang terbesar"
           + (f" ({dex})" if dex else "")
           + f" memegang {format_pct(share, 'id')} TVL pool yang dikembalikan "
            f"({format_usd(pools[0]['reserve_usd'], 'id')} dari {format_usd(liq, 'id')}, dua sisi; "
            f"cuma halaman pertama pool).")
    if share >= 90:
        en += " Trading effectively depends on a single pool and whoever provides its liquidity."
        idn += " Praktisnya perdagangan bergantung pada satu pool dan siapa pun yang menyediakan likuiditasnya."
    return _Check("pool_concentration", points, 6.0, en, idn, src), {"top_pool_share": share}


def _check_pool_age(snap, src, now):
    dates = [d for d in (_parse_ts(p.get("created_at")) for p in snap.get("pools") or []
                         if isinstance(p, dict)) if d]
    if not dates:
        return _unknown("pool_age",
                        "No pool creation time returned, so age is unknown (a brand-new pool and an old one look the same here).",
                        "Waktu pembuatan pool tidak kembali, jadi umurnya belum diketahui (pool yang baru lahir dan yang sudah lama terlihat sama di sini).",
                        src), {}
    oldest = min(dates)
    age_days = max(0.0, (now - oldest).total_seconds() / 86400)
    points = _interp(age_days, [(0.04, 0.0), (1, 1.5), (7, 3.5), (30, 5.5),
                                (90, 7.0), (365, 8.0)], log_x=True) if age_days > 0 else 0.0
    if age_days < 1:
        age_en, age_id = f"{age_days * 24:.1f} hours", f"{_localise(f'{age_days * 24:.1f}', 'id')} jam"
    else:
        age_en, age_id = f"{age_days:,.0f} days", f"{format_number(age_days, 'id')} hari"
    en = (f"Oldest known pool created {oldest.date().isoformat()} ({age_en} before the data "
          f"was fetched), as indexed by CoinGecko/GeckoTerminal.")
    idn = (f"Pool tertua yang diketahui dibuat {oldest.date().isoformat()} ({age_id} sebelum "
           f"data ini diambil), seperti yang terindeks di CoinGecko/GeckoTerminal.")
    if age_days < 7:
        en += " Very young pools have no track record of surviving a sell-off."
        idn += " Pool yang masih sangat muda belum punya bukti bisa bertahan saat banyak yang menjual."
    en += (" Pool age is not token age: a token can be re-pooled, and some indexed "
           "creation times look re-indexed rather than original, so treat the date as "
           "the indexer's record, not chain truth.")
    idn += (" Umur pool bukan umur token: token lama bisa saja dibuatkan pool baru, dan "
            "sebagian waktu pembuatan yang terindeks kelihatan seperti hasil pengindeksan "
            "ulang, bukan aslinya, jadi anggap tanggalnya sebagai catatan pengindeks, "
            "bukan kebenaran on-chain.")
    return _Check("pool_age", points, 8.0, en, idn, src), {"pool_age_days": age_days}


def _check_volume(snap, src):
    vol, (liq, liq_derived) = snap.get("volume_24h_usd"), pool_tvl(snap)
    if vol is None:
        return _unknown("volume_sanity",
                        "24h volume unavailable, so turnover and wash-trading signals cannot be judged.",
                        "Volume 24 jam tidak tersedia, jadi perputaran dan indikasi wash trading belum bisa dinilai.",
                        src), {}
    points = scorable = 0.0
    en_parts, id_parts, facts = [], [], {"volume_24h": vol}
    if liq:
        turnover = vol / liq
        facts["turnover"] = turnover
        # Both extremes are bad: ~0 = dead, many multiples of liquidity per day
        # = churn no retail crowd produces (concentrated-liquidity pools can
        # legitimately run hot, hence the soft middle).
        points += _interp(turnover, [(0.001, 0.0), (0.01, 1.5), (0.05, 3.5), (0.2, 5.0),
                                     (2.0, 5.0), (5.0, 3.5), (15.0, 1.5), (50.0, 0.0)], log_x=True) \
            if turnover > 0 else 0.0
        scorable += 5.0
        unit_en = ("derived pool TVL (twice the token-side aggregate; no pools returned)"
                   if liq_derived else "returned pool TVL (both sides)")
        unit_id = ("TVL pool turunan (dua kali agregat sisi token; tidak ada pool yang kembali)"
                   if liq_derived else "TVL pool yang dikembalikan (dua sisi)")
        en_parts.append(f"24h volume {format_usd(vol)} is {_fmt_ratio(turnover, 'en')} {unit_en} {format_usd(liq)}")
        id_parts.append(f"Volume 24 jam {format_usd(vol, 'id')} setara {_fmt_ratio(turnover, 'id')} {unit_id} {format_usd(liq, 'id')}")
    else:
        en_parts.append(f"24h volume {format_usd(vol)} (liquidity unavailable, turnover not scored)")
        id_parts.append(f"Volume 24 jam {format_usd(vol, 'id')} (likuiditas tidak tersedia, perputaran tidak dinilai)")

    # Wash heuristic scope (fixed 2026-12-11, before validation was run):
    # on the public tier token-level unique buyers/sellers are always null,
    # because the data layer rightly refuses to sum uniques across pools
    # (that would double-count people). Scoring the token level therefore
    # meant this half of the check silently never ran live. It is now
    # scored on the DEEPEST pool -- its own 24h volume, trades, buyers and
    # sellers, against its own reserve -- and labelled as such. Limits,
    # stated in the evidence: the deepest pool need not be the most active
    # one, and manufactured activity in a shallower pool is invisible here.
    # Fallback, only when the deepest pool lacks trader counts: token-level
    # counts IF the API itself returned unique buyers/sellers (a paid tier
    # may); summed buys/sells with null uniques never qualify. Otherwise
    # the heuristic is simply not scored and confidence drops.
    def _counts(tx):
        tx = tx or {}
        buys, sells = tx.get("buys"), tx.get("sells")
        buyers, sellers = tx.get("buyers"), tx.get("sellers")
        trades = (buys or 0) + (sells or 0) if (buys is not None or sells is not None) else None
        # buyers+sellers double-counts wallets that did both, so it is an
        # upper bound on unique traders -- conservative in the token's favour.
        traders = (buyers or 0) + (sellers or 0) if (buyers is not None or sellers is not None) else None
        return trades, traders

    pools = [q for q in snap.get("pools") or []
             if isinstance(q, dict) and q.get("reserve_usd") is not None]
    deepest = max(pools, key=lambda q: q["reserve_usd"], default=None)
    scope = wash_vol = wash_liq = trades = traders = None
    if deepest is not None:
        trades, traders = _counts(deepest.get("transactions_24h"))
        # Zero trades is data, not missing data (bug found by validation
        # 2026-12-11: 7/42 deepest pools had 0 trades and were reported
        # "counts unavailable", dropping the sub-score and renormalising
        # dead tokens upward). 0 trades scores the existing low-activity
        # cap; trades with 0 traders is inconsistent and stays unscored.
        if (trades is not None and traders is not None
                and (trades == 0 or traders > 0)
                and deepest.get("volume_24h_usd") is not None):
            scope = "deepest_pool"
            wash_vol, wash_liq = deepest["volume_24h_usd"], deepest["reserve_usd"]
    if scope is None:
        trades, traders = _counts(snap.get("transactions_24h"))
        if trades and traders:
            scope, wash_vol, wash_liq = "token_level", vol, liq
    if scope is not None:
        sub, notes_en, notes_id = 5.0, [], []
        tx_per_trader = trades / traders if traders else 0.0
        vol_per_trader = wash_vol / traders if traders else 0.0
        facts.update(tx_per_trader=tx_per_trader, vol_per_trader=vol_per_trader,
                     traders=traders, wash_scope=scope, wash_volume_24h=wash_vol,
                     wash_pool_address=(deepest.get("address") if scope == "deepest_pool" else None))
        if tx_per_trader > 10:
            sub -= 3.0; notes_en.append("over 10 trades per trader looks automated")
            notes_id.append("lebih dari 10 transaksi per trader terasa seperti bot")
        elif tx_per_trader > 5:
            sub -= 1.8; notes_en.append("trades per trader is high")
            notes_id.append("transaksi per trader tergolong tinggi")
        elif tx_per_trader > 3:
            sub -= 0.8
        if wash_liq and vol_per_trader > 0.20 * wash_liq and wash_vol > 25_000:
            sub -= 1.5; notes_en.append("average trader moves over 20% of the pool per day")
            notes_id.append("rata-rata satu trader menggerakkan lebih dari 20% isi pool dalam sehari")
        if trades < 20 or wash_vol < 1_000:
            sub = min(sub, 2.5)
            notes_en.append("so little activity that the pattern means almost nothing")
            notes_id.append("aktivitasnya terlalu sedikit untuk dibaca polanya")
        if traders < 20 and wash_vol > 50_000:
            sub -= 1.5; notes_en.append("large volume from fewer than 20 traders")
            notes_id.append("volume besar tapi tradernya kurang dari 20")
        points += max(0.0, sub)
        scorable += 5.0
        if scope == "deepest_pool":
            where = deepest.get("dex") or deepest.get("name")
            lead_en = (f"Wash heuristic, deepest pool only"
                       + (f" ({where})" if where else "")
                       + f": {format_usd(wash_vol)} of 24h volume in that pool, ")
            lead_id = (f"Indikasi wash trading, pool terdalam saja"
                       + (f" ({where})" if where else "")
                       + f": volume 24 jam {format_usd(wash_vol, 'id')} di pool itu, ")
            tail_en = (" Unique traders are only reported per pool, never summed across "
                       "pools, so activity in shallower pools is not covered by this heuristic")
            tail_id = (" Jumlah trader unik cuma dilaporkan per pool, tidak pernah dijumlahkan "
                       "antar-pool, jadi aktivitas di pool yang lebih dangkal tidak tercakup indikasi ini")
        else:
            lead_en = "Wash heuristic, token-level counts as returned by the API: "
            lead_id = "Indikasi wash trading, hitungan level token seperti yang dikembalikan API: "
            tail_en = tail_id = ""
        en_parts.append(
            lead_en
            + f"{format_number(trades)} trades from at most {format_number(traders)} traders "
              f"({_localise(f'{tx_per_trader:.1f}', 'en')} trades and {format_usd(vol_per_trader)} per trader)"
            + ("; " + "; ".join(notes_en) if notes_en else "")
            + (". " + tail_en.strip() if tail_en else ""))
        id_parts.append(
            lead_id
            + f"{format_number(trades, 'id')} transaksi dari paling banyak {format_number(traders, 'id')} trader "
              f"({_localise(f'{tx_per_trader:.1f}', 'id')} transaksi dan {format_usd(vol_per_trader, 'id')} per trader)"
            + ("; " + "; ".join(notes_id) if notes_id else "")
            + (". " + tail_id.strip() if tail_id else ""))
        en_parts.append("This is a heuristic, not proof of wash trading: market makers and "
                        "arbitrage bots also trade often")
        id_parts.append("Ini cuma indikasi, bukan bukti wash trading: market maker dan bot "
                        "arbitrase juga memang sering transaksi")
    else:
        en_parts.append("per-pool trader counts unavailable for the deepest pool (and no "
                        "token-level unique traders returned), so the wash heuristic was not scored")
        id_parts.append("jumlah trader per pool tidak tersedia untuk pool terdalam (dan tidak ada "
                        "trader unik level token yang dikembalikan), jadi indikasi wash trading tidak dinilai")
    if scorable == 0:
        return _unknown("volume_sanity", ". ".join(en_parts) + ".", ". ".join(id_parts) + ".", src), facts
    return _Check("volume_sanity", points, scorable,
                  ". ".join(en_parts) + ".", ". ".join(id_parts) + ".", src), facts


def _check_buy_sell(snap, src):
    tx = snap.get("transactions_24h") or {}
    buys, sells = tx.get("buys"), tx.get("sells")
    if buys is None or sells is None or (buys + sells) == 0:
        return _unknown("buy_sell_balance",
                        "24h buy/sell counts unavailable.",
                        "Jumlah transaksi beli/jual 24 jam tidak tersedia.", src), {}
    total = buys + sells
    share = buys / total * 100
    distance = abs(share - 50)  # 0 = perfectly two-sided
    points = _interp(distance, [(10, 5.0), (20, 4.0), (30, 2.5), (40, 1.2), (50, 0.0)])
    en = (f"{format_number(buys)} buys vs {format_number(sells)} sells in 24h "
          f"({format_pct(share)} buys). Counts, not value: one large sell can outweigh many small buys.")
    idn = (f"{format_number(buys, 'id')} transaksi beli lawan {format_number(sells, 'id')} jual dalam 24 jam "
           f"({format_pct(share, 'id')} beli). Ini hitungan transaksi, bukan nilai uangnya: satu penjualan "
           f"besar bisa mengalahkan banyak pembelian kecil.")
    if total < 20:
        points = min(points, 2.5)
        en += f" Only {total} trades, too few to read much into the balance."
        idn += f" Cuma {total} transaksi, terlalu sedikit untuk disimpulkan apa-apa."
    return _Check("buy_sell_balance", points, 5.0, en, idn, src), {"buy_share_pct": share}


def _check_holders(snap, src):
    onchain = snap.get("onchain") or {}
    accounts = []
    supply = onchain.get("supply")
    for a in onchain.get("largest_accounts") or []:
        if not isinstance(a, dict):
            continue
        pct = a.get("pct_supply")
        if pct is None and a.get("amount") is not None and supply:
            pct = a["amount"] / supply * 100
        if pct is not None:
            accounts.append({"address": a.get("address"), "pct": float(pct)})
    if len(accounts) < 2:
        return _unknown("holder_concentration",
                        "Largest-account data unavailable, so concentration is unknown -- "
                        "this is one of the biggest blind spots in the whole memo.",
                        "Data akun terbesar tidak tersedia, jadi konsentrasinya belum diketahui -- "
                        "ini salah satu titik buta terbesar di memo ini.", src), {}
    accounts.sort(key=lambda a: a["pct"], reverse=True)
    pool_addresses = {p.get("address") for p in snap.get("pools") or [] if isinstance(p, dict)}
    largest, rest = accounts[0], accounts[1:]
    largest_is_pool = largest["address"] in pool_addresses if largest["address"] else False
    raw_top10 = sum(a["pct"] for a in accounts[:10])
    ex_top10 = sum(a["pct"] for a in rest[:10])
    biggest_rest = rest[0]["pct"]

    # Scored on the ex-largest view (the largest account is usually the pool
    # vault, a bonding curve, a CEX or a burn account), but both views are
    # reported and an unidentified dominant account still costs points.
    points = _interp(ex_top10, [(10, 8.0), (20, 6.5), (30, 5.0), (45, 3.0), (60, 1.2), (80, 0.0)])
    points += _interp(biggest_rest, [(2, 5.0), (5, 4.0), (10, 2.5), (20, 1.0), (35, 0.0)])
    penalty_note_en = penalty_note_id = ""
    if largest["pct"] > 50 and not largest_is_pool:
        points = max(0.0, points - 2.0)
        penalty_note_en = (" The excluded account holds over half the supply and we could not "
                           "confirm it is a pool, so points were deducted for that uncertainty.")
        penalty_note_id = (" Akun yang dikecualikan itu memegang lebih dari separuh supply dan kami "
                           "belum bisa memastikan itu pool, jadi nilainya kami kurangi karena ketidakpastian itu.")
    en = (f"Largest account {format_pct(largest['pct'])} of supply"
          + (" (matches a known pool address)" if largest_is_pool else " (identity not verified)")
          + f"; raw top 10 {format_pct(raw_top10)}. Excluding that one account -- usually the pool "
            f"vault, bonding curve, exchange or burn account -- the next 10 hold {format_pct(ex_top10)} "
            f"and the largest of them {format_pct(biggest_rest)}.{penalty_note_en} "
            f"Token accounts are not people: one person can split across wallets, and an exchange "
            f"account can represent thousands.")
    idn = (f"Akun terbesar memegang {format_pct(largest['pct'], 'id')} supply"
           + (" (cocok dengan alamat pool yang diketahui)" if largest_is_pool else " (identitasnya belum terverifikasi)")
           + f"; 10 akun teratas apa adanya {format_pct(raw_top10, 'id')}. Kalau satu akun itu dikecualikan -- "
             f"biasanya itu vault pool, bonding curve, akun exchange, atau akun burn -- 10 akun berikutnya "
             f"memegang {format_pct(ex_top10, 'id')} dan yang terbesar di antaranya {format_pct(biggest_rest, 'id')}."
             f"{penalty_note_id} Akun token bukan orang: satu orang bisa memecah ke banyak wallet, dan satu "
             f"akun exchange bisa mewakili ribuan orang.")
    return _Check("holder_concentration", points, 13.0, en, idn, src), {
        "largest_pct": largest["pct"], "raw_top10_pct": raw_top10,
        "ex_largest_top10_pct": ex_top10, "largest_ex_pool_pct": biggest_rest,
        "largest_is_pool": largest_is_pool}


def _check_authority(snap, src, kind: str):
    onchain = snap.get("onchain") or {}
    cid = f"{kind}_authority"
    verified = bool(onchain.get(f"{kind}_authority_verified"))
    authority = onchain.get(f"{kind}_authority")
    if not verified:
        return _unknown(cid,
                        f"{kind.capitalize()} authority could not be verified on-chain, so it is "
                        f"treated as unknown, not as revoked.",
                        f"{kind.capitalize()} authority belum bisa diverifikasi on-chain, jadi "
                        f"dianggap belum diketahui, bukan dianggap sudah dicabut.", src), {}
    if authority is None:
        if kind == "mint":
            en = "Mint authority revoked (verified on-chain): nobody can create new supply."
            idn = "Mint authority sudah dicabut (terverifikasi on-chain): tidak ada yang bisa mencetak supply baru."
        else:
            en = "Freeze authority revoked (verified on-chain): nobody can freeze holder accounts."
            idn = "Freeze authority sudah dicabut (terverifikasi on-chain): tidak ada yang bisa membekukan akun holder."
        return _Check(cid, WEIGHTS[cid], WEIGHTS[cid], en, idn, src), {f"{kind}_live": False}
    if kind == "mint":
        en = (f"Mint authority is LIVE ({authority}): that key can create unlimited new supply at any "
              f"time and dilute every holder. Legitimate for some issuer-controlled tokens, a major "
              f"red flag for a long-tail token.")
        idn = (f"Mint authority masih AKTIF ({authority}): kunci itu bisa mencetak supply baru tanpa batas "
               f"kapan saja dan mengencerkan semua holder. Wajar untuk sebagian token yang memang dikontrol "
               f"penerbitnya, tapi tanda bahaya besar untuk token long-tail.")
    else:
        en = (f"Freeze authority is LIVE ({authority}): that key can freeze individual holder accounts, "
              f"which can block selling. Common for regulated/stable tokens, risky elsewhere.")
        idn = (f"Freeze authority masih AKTIF ({authority}): kunci itu bisa membekukan akun holder satu per "
               f"satu, yang bisa menghalangi orang menjual. Lazim untuk token teregulasi/stable, berisiko di luar itu.")
    return _Check(cid, 0.0, WEIGHTS[cid], en, idn, src), {f"{kind}_live": True}


# Token-2022 extensions by danger, matched on a normalised name so RPC
# spellings ("transferHook", "transfer_hook", "TransferHook") all land.
_EXTENSION_RISK = {
    "permanentdelegate": ("severe", "a permanent delegate can move or burn tokens out of any holder's account without their signature",
                          "permanent delegate bisa memindahkan atau membakar token dari akun holder mana pun tanpa tanda tangan pemiliknya"),
    "nontransferable": ("severe", "the token is non-transferable, so it cannot be sold normally",
                        "tokennya tidak bisa ditransfer, jadi tidak bisa dijual seperti biasa"),
    "pausableconfig": ("severe", "transfers can be paused by an authority",
                       "transfer bisa dihentikan sementara oleh pihak yang berwenang"),
    "pausable": ("severe", "transfers can be paused by an authority",
                 "transfer bisa dihentikan sementara oleh pihak yang berwenang"),
    "transferhook": ("high", "a transfer hook runs custom program logic on every transfer and can be used to block sells",
                     "transfer hook menjalankan logika program khusus di setiap transfer dan bisa dipakai untuk menghalangi penjualan"),
    "defaultaccountstate": ("high", "new accounts may start frozen, depending on the configured default",
                            "akun baru bisa saja mulai dalam keadaan beku, tergantung setelan awalnya"),
    "mintcloseauthority": ("medium", "an authority can close the mint once supply reaches zero",
                           "ada pihak yang bisa menutup mint begitu supply-nya nol"),
    "scaleduiamountconfig": ("medium", "displayed amounts can be rescaled by an authority, which can confuse pricing",
                             "jumlah yang ditampilkan bisa diskalakan ulang oleh pihak berwenang, yang bisa mengacaukan pembacaan harga"),
    "interestbearingconfig": ("low", "interest-bearing display amounts; mainly a pricing-display caveat",
                              "tampilan jumlahnya berbunga; terutama catatan soal cara harga ditampilkan"),
    "confidentialtransfermint": ("low", "confidential transfers are enabled, which reduces public visibility",
                                 "transfer rahasia diaktifkan, yang mengurangi keterbukaan publik"),
}


# Extensions with no holder-harming authority attached (metadata/grouping).
_BENIGN_EXTENSIONS = {"metadatapointer", "tokenmetadata", "grouppointer", "tokengroup",
                      "groupmemberpointer", "tokengroupmember", "immutableowner",
                      "cpiguard", "uninitialized"}


def _norm_ext(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _check_extensions(snap, src):
    onchain = snap.get("onchain") or {}
    program = onchain.get("program")
    extensions = [str(e) for e in onchain.get("extensions") or []]
    delegate = onchain.get("permanent_delegate")
    fee_bps = onchain.get("transfer_fee_bps")
    if program is None and not extensions and delegate is None and fee_bps is None:
        return _unknown("token_extensions",
                        "Token program could not be identified, so dangerous extensions can be neither confirmed nor ruled out.",
                        "Program tokennya belum bisa dikenali, jadi ekstensi berbahaya belum bisa dipastikan ada maupun tidak ada.",
                        src), {}
    if program == "spl-token" and not extensions and delegate is None:
        return _Check("token_extensions", 10.0, 10.0,
                      "Classic SPL Token program: Token-2022 extensions such as permanent delegate, "
                      "transfer hook and transfer fee do not exist for this mint.",
                      "Program SPL Token klasik: ekstensi Token-2022 seperti permanent delegate, "
                      "transfer hook, dan transfer fee tidak ada untuk mint ini.", src), \
            {"extensions": []}

    normalised = {_norm_ext(e): e for e in extensions}
    if delegate:
        normalised.setdefault("permanentdelegate", "permanentDelegate")
    if onchain.get("transfer_hook_program"):
        normalised.setdefault("transferhook", "transferHook")
    points, findings_en, findings_id, facts = 10.0, [], [], {"extensions": extensions}
    deductions = {"severe": 10.0, "high": 6.0, "medium": 2.0, "low": 0.5}
    for norm, original in sorted(normalised.items()):
        if norm in ("transferfeeconfig", "transferfee"):
            continue  # scored from the actual bps below
        if norm == "transferhook":
            continue  # present != active; scored from the program id below
        risk = _EXTENSION_RISK.get(norm)
        if risk:
            level, why_en, why_id = risk
            points -= deductions[level]
            findings_en.append(f"{original}: {why_en}")
            findings_id.append(f"{original}: {why_id}")
            facts[norm] = True
        elif norm not in _BENIGN_EXTENSIONS:
            # A newer extension type we do not know is not evidence of safety.
            points -= 1.5
            findings_en.append(f"{original}: extension this tool does not recognise, so its "
                               f"effect was not assessed")
            findings_id.append(f"{original}: ekstensi yang tidak dikenali alat ini, jadi "
                               f"dampaknya belum dinilai")
    if "transferhook" in normalised:
        # Verified live 2026-12-11 (CASH): a transferHook extension can exist
        # with programId null. No program set = no custom logic runs on
        # transfers today, so the hard cap is gated on an actual program id.
        # Unset is still a warning, not a pass: the hook authority can point
        # it at a program later, which is exactly what watch mode re-checks.
        hook_program = onchain.get("transfer_hook_program")
        details = onchain.get("extension_details") or {}
        hook_state = next((v for k, v in details.items()
                           if _norm_ext(k) == "transferhook" and isinstance(v, dict)), {})
        hook_authority = hook_state.get("authority")
        name = normalised["transferhook"]
        if hook_program:
            points -= deductions["high"]
            facts["transferhook"] = True
            facts["transfer_hook_program"] = hook_program
            findings_en.append(
                f"{name} ACTIVE (program {hook_program}): custom program logic runs on "
                f"every transfer and can be used to block sells")
            findings_id.append(
                f"{name} AKTIF (program {hook_program}): logika program khusus jalan di "
                f"setiap transfer dan bisa dipakai untuk menghalangi penjualan")
        elif "transfer_hook_program" in onchain:
            facts["transfer_hook_unset"] = True
            if hook_authority:
                points -= 2.0
                findings_en.append(
                    f"{name} extension present but no hook program is set (programId null "
                    f"as fetched), so no custom logic runs on transfers today -- but hook "
                    f"authority {hook_authority} could set one later, so this is a warning "
                    f"to re-check, not a clean pass")
                findings_id.append(
                    f"ekstensi {name} ada tapi belum ada program hook yang dipasang "
                    f"(programId-nya null saat data diambil), jadi hari ini tidak ada logika "
                    f"khusus yang jalan di transfer -- tapi hook authority {hook_authority} "
                    f"bisa memasangnya nanti, jadi ini peringatan untuk diperiksa ulang, "
                    f"bukan lolos bersih")
            else:
                points -= 0.5
                findings_en.append(
                    f"{name} extension present with no hook program set and no hook "
                    f"authority recorded, so no custom logic runs on transfers as fetched")
                findings_id.append(
                    f"ekstensi {name} ada tanpa program hook yang dipasang dan tanpa hook "
                    f"authority yang tercatat, jadi tidak ada logika khusus yang jalan di "
                    f"transfer saat data diambil")
        else:
            # Snapshot recorded before the program id was captured: neither
            # "active" nor "inactive" is evidenced, so no hard cap, no pass.
            points -= 3.0
            facts["transfer_hook_unverified"] = True
            findings_en.append(
                f"{name} extension present, but this snapshot did not record the hook "
                f"program id, so whether a hook is actually active is unverified")
            findings_id.append(
                f"ekstensi {name} ada, tapi snapshot ini tidak mencatat program id "
                f"hook-nya, jadi aktif atau tidaknya hook itu belum terverifikasi")
    if fee_bps is not None:
        facts["transfer_fee_bps"] = fee_bps
        # 0 bps is harmless today but the config can usually be raised later.
        points -= _interp(float(fee_bps), [(0, 1.0), (50, 2.0), (200, 4.0), (500, 6.5),
                                           (2000, 9.0), (10000, 10.0)])
        findings_en.append(f"transfer fee {fee_bps} bps ({format_pct(fee_bps / 100, decimals=2)}) taken on every transfer"
                           + ("; the rate can typically be changed by the fee authority" if fee_bps == 0 else ""))
        findings_id.append(f"transfer fee {fee_bps} bps ({format_pct(fee_bps / 100, 'id', 2)}) dipotong di setiap transfer"
                           + ("; tarifnya biasanya masih bisa diubah oleh pihak yang berwenang" if fee_bps == 0 else ""))
    elif any(n in normalised for n in ("transferfeeconfig", "transferfee")):
        points -= 3.0
        facts["transfer_fee_unknown_rate"] = True
        findings_en.append("a transfer-fee extension is present but its rate was not returned")
        findings_id.append("ekstensi transfer fee ada, tapi tarifnya tidak kembali dari data")
    if delegate:
        facts["permanentdelegate"] = True
    points = max(0.0, points)
    listed = ", ".join(extensions) if extensions else None
    if findings_en:
        en = "Token-2022. " + "; ".join(findings_en) + "."
        idn = "Token-2022. " + "; ".join(findings_id) + "."
        if delegate:
            en += f" Permanent delegate: {delegate}."
            idn += f" Permanent delegate-nya: {delegate}."
    else:
        en = ("Token-2022 with no dangerous extension found"
              + (f" (present: {listed})." if listed else " (no extensions present)."))
        idn = ("Token-2022 tanpa ekstensi berbahaya yang ditemukan"
               + (f" (yang ada: {listed})." if listed else " (tidak ada ekstensi)."))
    return _Check("token_extensions", points, 10.0, en, idn, src), facts


def _ohlcv(snap) -> list[list]:
    rows = []
    for row in snap.get("ohlcv_daily") or []:
        if isinstance(row, (list, tuple)) and len(row) >= 5 and row[2] is not None and row[4] is not None:
            rows.append(list(row))
    rows.sort(key=lambda r: r[0] if r[0] is not None else 0)
    return rows


def _check_drawdown(snap, src):
    rows = _ohlcv(snap)
    if len(rows) < 3:
        return _unknown("drawdown",
                        f"Only {len(rows)} daily candle(s) available, too few to measure a drawdown.",
                        f"Cuma ada {len(rows)} candle harian, terlalu sedikit untuk mengukur penurunan harga.",
                        src), {}
    high = max(float(r[2]) for r in rows)
    last_close = float(rows[-1][4])
    if high <= 0:
        return _unknown("drawdown", "OHLCV high is not positive, so drawdown cannot be computed.",
                        "Harga tertinggi di OHLCV tidak positif, jadi penurunannya tidak bisa dihitung.", src), {}
    dd = max(0.0, (1 - last_close / high) * 100)
    points = _interp(dd, [(0, 8.0), (20, 7.0), (40, 5.5), (60, 4.0), (80, 2.0), (90, 1.0), (97, 0.0)])
    en = (f"Last daily close {format_usd(last_close)} is {format_pct(dd)} below the highest daily high "
          f"({format_usd(high)}) in the {len(rows)}-candle window returned. That window is what the API "
          f"returned, not necessarily the token's all-time high, and one thin-pool wick can set the high.")
    idn = (f"Harga penutupan harian terakhir {format_usd(last_close, 'id')} berada {format_pct(dd, 'id')} di bawah "
           f"harga tertinggi harian ({format_usd(high, 'id')}) dalam {len(rows)} candle yang kembali dari API. "
           f"Rentang itu sebatas data yang dikembalikan API, belum tentu harga tertinggi sepanjang masa tokennya, "
           f"dan satu sumbu candle dari pool tipis saja bisa menentukan titik tertingginya.")
    return _Check("drawdown", points, 8.0, en, idn, src), {"drawdown_pct": dd, "candles": len(rows)}


def _check_volatility(snap, src):
    closes = [float(r[4]) for r in _ohlcv(snap) if float(r[4]) > 0]
    if len(closes) < 5:
        return _unknown("volatility",
                        f"Only {len(closes)} usable daily close(s); at least 5 are needed for a volatility estimate.",
                        f"Cuma ada {len(closes)} harga penutupan harian yang bisa dipakai; minimal perlu 5 untuk memperkirakan volatilitas.",
                        src), {}
    returns = [math.log(b / a) for a, b in zip(closes, closes[1:])]
    sd_pct = statistics.stdev(returns) * 100 if len(returns) > 1 else 0.0
    worst = min(returns) * 100
    points = _interp(sd_pct, [(3, 6.0), (6, 5.0), (10, 4.0), (18, 2.5), (30, 1.2), (50, 0.0)])
    en = (f"Standard deviation of daily log returns {format_pct(sd_pct)} over {len(returns)} days; "
          f"worst single day {format_pct(worst)} (log return). Daily candles hide intraday swings, "
          f"which on thin pools are usually larger.")
    idn = (f"Simpangan baku return log harian {format_pct(sd_pct, 'id')} selama {len(returns)} hari; "
           f"hari terburuk {format_pct(worst, 'id')} (return log). Candle harian menyembunyikan ayunan "
           f"di dalam hari, yang di pool tipis biasanya justru lebih besar.")
    return _Check("volatility", points, 6.0, en, idn, src), {"daily_vol_pct": sd_pct}


# --------------------------------------------------------------------------
# Hard caps and assembly
# --------------------------------------------------------------------------

# flag id -> (score cap, English, Indonesian). Memo imports this table so the
# two modules can never disagree about what a flag means.
HARD_FLAGS = {
    "permanent_delegate": (24, "Permanent delegate present: an authority can move or burn holder tokens without their signature",
                           "Ada permanent delegate: ada pihak yang bisa memindahkan atau membakar token holder tanpa tanda tangan pemiliknya"),
    "non_transferable": (19, "Token is non-transferable", "Tokennya tidak bisa ditransfer"),
    "transfers_pausable": (34, "Transfers can be paused by an authority",
                           "Transfer bisa dihentikan sementara oleh pihak yang berwenang"),
    "transfer_hook": (49, "Transfer hook ACTIVE (a hook program is set): custom program logic runs on every transfer and can block sells",
                      "Transfer hook AKTIF (ada program hook yang dipasang): logika program khusus jalan di setiap transfer dan bisa menghalangi penjualan"),
    "transfer_fee_extreme": (29, "Transfer fee of 20% or more", "Transfer fee 20% atau lebih"),
    "transfer_fee_high": (54, "Transfer fee of 5% or more", "Transfer fee 5% atau lebih"),
    "live_mint_authority": (69, "Mint authority still live: supply can be inflated at any time",
                            "Mint authority masih aktif: supply bisa digelembungkan kapan saja"),
    "live_mint_and_freeze": (64, "Both mint and freeze authority still live",
                             "Mint dan freeze authority dua-duanya masih aktif"),
    "live_mint_thin_liquidity": (34, "Live mint authority on token-side liquidity under $25,000",
                                 "Mint authority aktif di likuiditas sisi token di bawah $25.000"),
    "live_freeze_authority": (74, "Freeze authority still live: holder accounts can be frozen",
                              "Freeze authority masih aktif: akun holder bisa dibekukan"),
    "liquidity_below_5k": (34, "Token-side liquidity under $5,000: no realistic exit",
                           "Likuiditas sisi token di bawah $5.000: praktis tidak ada jalan keluar"),
    "liquidity_below_25k": (54, "Token-side liquidity under $25,000", "Likuiditas sisi token di bawah $25.000"),
    "liquidity_tiny_vs_fdv": (34, "Token-side liquidity under 0.3% of valuation on a small pool",
                              "Likuiditas di bawah 0,3% valuasi di pool yang kecil"),
    "holder_concentration_extreme": (34, "Ten accounts outside the largest hold 60% or more of supply",
                                     "Sepuluh akun di luar yang terbesar memegang 60% supply atau lebih"),
    "holder_concentration_high": (54, "Ten accounts outside the largest hold 45% or more of supply",
                                  "Sepuluh akun di luar yang terbesar memegang 45% supply atau lebih"),
    "pool_under_24h": (49, "Oldest known pool is under 24 hours old",
                       "Pool tertua yang diketahui umurnya belum 24 jam"),
    "pool_under_6h": (37, "Oldest known pool is under 6 hours old",
                      "Pool tertua yang diketahui umurnya belum 6 jam"),
    "pool_under_7d": (69, "Oldest known pool is under 7 days old: no track record yet",
                      "Pool tertua yang diketahui umurnya belum 7 hari: belum punya rekam jejak"),
    "authorities_unverified": (74, "Mint/freeze authority not verified, so a LOW-risk band is not available",
                               "Mint/freeze authority belum terverifikasi, jadi band risiko RENDAH tidak bisa diberikan"),
    "low_confidence": (74, "Too much evidence missing for a LOW-risk band",
                       "Terlalu banyak data yang hilang untuk memberi band risiko RENDAH"),
    "turnover_extreme": (54, "24h volume is more than 15x returned pool TVL",
                         "Volume 24 jam lebih dari 15x TVL pool yang dikembalikan"),
}


def _hard_caps(facts: dict, checks: list[_Check], confidence: float) -> list[str]:
    flags: list[str] = []
    liq = facts.get("liquidity")
    if facts.get("permanentdelegate"):
        flags.append("permanent_delegate")
    if facts.get("nontransferable"):
        flags.append("non_transferable")
    if facts.get("pausableconfig") or facts.get("pausable"):
        flags.append("transfers_pausable")
    if facts.get("transferhook"):
        flags.append("transfer_hook")
    fee = facts.get("transfer_fee_bps")
    if fee is not None and fee >= 2000:
        flags.append("transfer_fee_extreme")
    elif fee is not None and fee >= 500:
        flags.append("transfer_fee_high")
    if facts.get("mint_live"):
        flags.append("live_mint_authority")
        if facts.get("freeze_live"):
            flags.append("live_mint_and_freeze")
        if liq is not None and liq < 25_000:
            flags.append("live_mint_thin_liquidity")
    if facts.get("freeze_live"):
        flags.append("live_freeze_authority")
    if liq is not None:
        if liq < 5_000:
            flags.append("liquidity_below_5k")
        elif liq < 25_000:
            flags.append("liquidity_below_25k")
        ratio = facts.get("liquidity_pct_fdv")
        if ratio is not None and ratio < 0.3 and liq < 500_000:
            flags.append("liquidity_tiny_vs_fdv")
    ex10 = facts.get("ex_largest_top10_pct")
    if ex10 is not None and ex10 >= 60:
        flags.append("holder_concentration_extreme")
    elif ex10 is not None and ex10 >= 45:
        flags.append("holder_concentration_high")
    age = facts.get("pool_age_days")
    if age is not None and age < 0.25:
        flags.append("pool_under_6h")
    elif age is not None and age < 1:
        flags.append("pool_under_24h")
    elif age is not None and age < 7:
        flags.append("pool_under_7d")
    if (facts.get("turnover") or 0) > 15:
        flags.append("turnover_extreme")
    by_id = {c.id: c for c in checks}
    if by_id["mint_authority"].status == "unknown" or by_id["freeze_authority"].status == "unknown":
        flags.append("authorities_unverified")
    if confidence < 0.60:
        flags.append("low_confidence")
    return flags


# Stable ids; memo.py renders them in English or Indonesian.
def _unverified(snap: dict, checks: list[_Check], facts: dict) -> list[str]:
    items = []
    by_id = {c.id: c for c in checks}
    # Structural blind spots of public DEX + RPC data, always true here.
    items.append("lp_lock_or_burn")
    items.append("team_and_socials")
    items.append("wallet_linkage")
    if facts.get("largest_pct") is not None and not facts.get("largest_is_pool"):
        items.append("largest_account_identity")
    onchain = snap.get("onchain") or {}
    if onchain.get("holder_count") is None:
        items.append("holder_count")
    for cid, item in (("mint_authority", "mint_authority"), ("freeze_authority", "freeze_authority"),
                      ("token_extensions", "token_extensions"),
                      ("holder_concentration", "holder_concentration"),
                      ("liquidity_depth", "liquidity"), ("pool_age", "pool_age"),
                      ("drawdown", "price_history")):
        if by_id[cid].status == "unknown":
            items.append(item)
    items.append("cex_and_offchain_liquidity")
    items.append("future_authority_changes")
    return list(dict.fromkeys(items))


def band_for(score: float) -> str:
    if score >= 80:
        return "LOW"
    if score >= 60:
        return "MODERATE"
    if score >= 38:
        return "HIGH"
    return "EXTREME"


def score_token(snapshot: dict) -> dict:
    """Score a TokenSnapshot. See docs/SPEC.md for the exact output schema."""
    snap = snapshot or {}
    m_src, o_src, now = market_source(snap), onchain_source(snap), snapshot_time(snap)
    results = [
        _check_liquidity(snap, m_src),
        _check_pool_concentration(snap, m_src),
        _check_pool_age(snap, m_src, now),
        _check_volume(snap, m_src),
        _check_buy_sell(snap, m_src),
        _check_holders(snap, o_src),
        _check_authority(snap, o_src, "mint"),
        _check_authority(snap, o_src, "freeze"),
        _check_extensions(snap, o_src),
        _check_drawdown(snap, m_src),
        _check_volatility(snap, m_src),
    ]
    checks = [c for c, _ in results]
    facts: dict = {}
    for _, f in results:
        facts.update(f)

    confidence = round(sum(c.data_fraction for c in checks) / len(checks), 3)
    with_data = [c for c in checks if c.scorable > 0]
    flags = _hard_caps(facts, checks, confidence)
    unverified = _unverified(snap, checks, facts)

    if confidence < MIN_CONFIDENCE or len(with_data) < MIN_CHECKS_WITH_DATA:
        return {"score": None, "band": "INSUFFICIENT_DATA", "confidence": confidence,
                "checks": [c.as_dict() for c in checks], "hard_flags": flags,
                "unverified": unverified}

    raw = sum(c.points for c in with_data) / sum(c.scorable for c in with_data) * 100
    cap = min((HARD_FLAGS[f][0] for f in flags), default=100)
    score = int(round(max(0.0, min(raw, cap, 100.0))))
    score = min(score, cap)  # rounding must never lift a token over its cap
    return {"score": score, "band": band_for(score), "confidence": confidence,
            "checks": [c.as_dict() for c in checks], "hard_flags": flags,
            "unverified": unverified}
