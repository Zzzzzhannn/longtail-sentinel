"""Bilingual (English / Indonesian) risk memo rendering.

Deterministic templates over the snapshot + score dicts from ``docs/SPEC.md``:
no LLM, no network, and no number that is not either in the snapshot or
arithmetic on it (labelled as such). Missing fields render as "unavailable",
never as a guess. Both languages carry exactly the same facts.
"""

from __future__ import annotations

from .scoring import (HARD_FLAGS, format_number, format_pct, format_usd,
                      liquidity_figures, market_source, onchain_source,
                      snapshot_time, total_liquidity)

BAND_LABEL = {
    "LOW": ("LOW risk", "Risiko RENDAH"),
    "MODERATE": ("MODERATE risk", "Risiko SEDANG"),
    "HIGH": ("HIGH risk", "Risiko TINGGI"),
    "EXTREME": ("EXTREME risk", "Risiko EKSTREM"),
    "INSUFFICIENT_DATA": ("INSUFFICIENT DATA", "DATA TIDAK CUKUP"),
}

BAND_MEANING = {
    "LOW": ("The checks we could run came back clean. That is not a safety guarantee and not a "
            "reason to buy: it means the usual mechanical traps were not found in this data.",
            "Pemeriksaan yang bisa kami jalankan hasilnya bersih. Ini bukan jaminan aman dan bukan "
            "alasan untuk membeli: artinya jebakan mekanis yang biasa ada tidak ditemukan di data ini."),
    "MODERATE": ("A mix: some real strengths, some real weaknesses. Read the weaknesses before "
                 "anything else, because they are what can actually hurt you.",
                 "Campuran: ada kekuatan yang nyata, ada juga kelemahan yang nyata. Baca kelemahannya "
                 "duluan, karena itu yang benar-benar bisa merugikanmu."),
    "HIGH": ("Several checks failed or a hard cap applied. Losing most of a position here is a "
             "normal outcome, not bad luck.",
             "Beberapa pemeriksaan gagal atau ada batas keras yang berlaku. Kehilangan sebagian besar "
             "posisi di sini adalah hasil yang wajar, bukan sekadar nasib buruk."),
    "EXTREME": ("The mechanics themselves are dangerous: thin or controllable liquidity, live "
                "authorities, concentrated supply, or similar. Price can go to near zero without "
                "anything unusual happening.",
                "Mekanismenya sendiri sudah berbahaya: likuiditas tipis atau gampang dikendalikan, "
                "authority masih aktif, supply terkonsentrasi, atau sejenisnya. Harganya bisa jatuh "
                "mendekati nol tanpa kejadian luar biasa apa pun."),
    "INSUFFICIENT_DATA": ("Too little evidence came back to band this token honestly, so we refuse "
                          "to guess a score. Absence of data is itself a risk signal for a token "
                          "asking for money.",
                          "Data yang kembali terlalu sedikit untuk menilai token ini dengan jujur, jadi "
                          "kami menolak mengarang skor. Data yang tidak ada itu sendiri sudah jadi "
                          "sinyal risiko untuk token yang meminta uang orang."),
}

UNVERIFIED_TEXT = {
    "lp_lock_or_burn": (
        "Whether LP tokens are locked or burned, and for how long. Public DEX aggregates and plain "
        "Solana RPC do not reliably expose this across every AMM, so liquidity you see now may be "
        "withdrawable at any moment.",
        "Apakah token LP-nya dikunci atau dibakar, dan berapa lama. Data agregat DEX publik dan RPC "
        "Solana biasa tidak membuka ini dengan andal di semua AMM, jadi likuiditas yang kamu lihat "
        "sekarang bisa saja ditarik kapan pun."),
    "team_and_socials": (
        "Who the team is, whether socials/website are real, and whether any roadmap claim is true. "
        "This memo only reads market and on-chain data.",
        "Siapa timnya, apakah sosmed/website-nya asli, dan apakah klaim roadmap-nya benar. Memo ini "
        "hanya membaca data pasar dan data on-chain."),
    "wallet_linkage": (
        "Whether apparently separate holder wallets belong to one person. That needs wallet-clustering "
        "analysis we do not do here, so concentration can be worse than it looks.",
        "Apakah wallet holder yang kelihatannya terpisah sebenarnya milik satu orang. Itu butuh analisis "
        "pengelompokan wallet yang tidak kami kerjakan di sini, jadi konsentrasinya bisa lebih parah "
        "daripada kelihatannya."),
    "largest_account_identity": (
        "The identity of the largest token account. We excluded it from the headline concentration "
        "figure because it is usually a pool vault, bonding curve, exchange or burn account -- but "
        "we could not prove that for this token.",
        "Identitas akun token terbesar. Akun itu kami kecualikan dari angka konsentrasi utama karena "
        "biasanya itu vault pool, bonding curve, akun exchange, atau akun burn -- tapi untuk token ini "
        "kami belum bisa membuktikannya."),
    "holder_count": (
        "The true number of holders. No source we queried returns a reliable count, and counting token "
        "accounts over RPC is not feasible for large mints.",
        "Jumlah holder yang sebenarnya. Tidak ada sumber yang kami tanya mengembalikan hitungan yang "
        "andal, dan menghitung akun token lewat RPC tidak masuk akal untuk mint yang besar."),
    "mint_authority": ("Mint authority status on-chain.", "Status mint authority on-chain."),
    "freeze_authority": ("Freeze authority status on-chain.", "Status freeze authority on-chain."),
    "token_extensions": ("Which Token-2022 extensions, if any, this mint carries.",
                         "Ekstensi Token-2022 apa saja, kalau ada, yang dibawa mint ini."),
    "holder_concentration": ("How supply is distributed across accounts.",
                             "Bagaimana supply tersebar di antara akun-akunnya."),
    "liquidity": ("How much DEX liquidity exists.", "Berapa likuiditas DEX yang ada."),
    "pool_age": ("When the pools were created.", "Kapan pool-poolnya dibuat."),
    "price_history": ("Enough price history to measure drawdown and volatility.",
                      "Riwayat harga yang cukup untuk mengukur penurunan dan volatilitas."),
    "cex_and_offchain_liquidity": (
        "Centralised-exchange and off-chain liquidity, market-maker agreements, and any vesting or "
        "unlock schedule agreed off-chain.",
        "Likuiditas di exchange terpusat dan di luar chain, perjanjian market maker, dan jadwal vesting "
        "atau unlock apa pun yang disepakati di luar chain."),
    "future_authority_changes": (
        "The future. Authorities, fees and liquidity can change after this snapshot; re-run the check "
        "before acting on it.",
        "Masa depan. Authority, fee, dan likuiditas bisa berubah setelah snapshot ini; jalankan ulang "
        "pemeriksaannya sebelum bertindak."),
}

T = {
    "en": {
        "title": "Risk memo", "verdict": "Verdict", "score": "Score", "of": "out of 100 (100 = safest)",
        "confidence": "Confidence", "confidence_note": "share of checks that had data",
        "hard_flags": "Hard flags (these cap the score, whatever else looks good)",
        "cap": "caps the score at", "for": "Strongest points in its favour",
        "against": "Strongest points against it", "none_for": "No check came back clean.",
        "none_against": "No check failed or warned. Still read what we could not verify.",
        "unknown_checks": "Checks we could not run", "evidence": "Evidence",
        "figure": "Figure", "value": "Value", "source": "Source",
        "checks": "Check-by-check breakdown", "check": "Check", "status": "Status",
        "points": "Points", "why": "Evidence",
        "levels": "Illustrative invalidation levels (not financial advice)",
        "levels_intro": ("Arithmetic on the snapshot above, nothing more. They are not predictions, "
                         "targets or recommendations, and this tool has no view on whether the price "
                         "will go up."),
        "unverified": "What we could NOT verify", "warnings": "Data warnings from the fetch",
        "fetched": "Data fetched", "unavailable": "unavailable",
        "disclaimer": ("This is an automated due-diligence summary of public data at one moment, not "
                       "financial advice and not a recommendation to buy or sell anything. Long-tail "
                       "tokens can lose most or all of their value quickly, including ones that score "
                       "well here. Verify anything that matters yourself before risking money."),
        "method": "Method, weights and known limits: `docs/METHODOLOGY.md`.",
    },
    "id": {
        "title": "Memo risiko", "verdict": "Kesimpulan", "score": "Skor", "of": "dari 100 (100 = paling aman)",
        "confidence": "Keyakinan data", "confidence_note": "porsi pemeriksaan yang datanya ada",
        "hard_flags": "Tanda bahaya keras (ini membatasi skor, sebagus apa pun sisanya)",
        "cap": "membatasi skor maksimal", "for": "Yang paling menguatkan",
        "against": "Yang paling mengkhawatirkan", "none_for": "Tidak ada pemeriksaan yang hasilnya bersih.",
        "none_against": "Tidak ada pemeriksaan yang gagal atau memberi peringatan. Tetap baca bagian yang belum bisa kami verifikasi.",
        "unknown_checks": "Pemeriksaan yang tidak bisa dijalankan", "evidence": "Bukti",
        "figure": "Data", "value": "Nilai", "source": "Sumber",
        "checks": "Rincian tiap pemeriksaan", "check": "Pemeriksaan", "status": "Status",
        "points": "Nilai", "why": "Bukti",
        "levels": "Contoh level pembatalan (bukan saran keuangan)",
        "levels_intro": ("Ini cuma hitungan dari snapshot di atas, tidak lebih. Bukan ramalan, bukan "
                         "target, bukan rekomendasi, dan alat ini tidak punya pandangan soal apakah "
                         "harganya akan naik."),
        "unverified": "Yang BELUM bisa kami verifikasi", "warnings": "Catatan masalah data saat pengambilan",
        "fetched": "Data diambil", "unavailable": "tidak tersedia",
        "disclaimer": ("Ini ringkasan uji tuntas otomatis dari data publik pada satu momen, bukan saran "
                       "keuangan dan bukan rekomendasi membeli atau menjual apa pun. Token long-tail bisa "
                       "kehilangan sebagian besar atau seluruh nilainya dengan cepat, termasuk yang "
                       "skornya bagus di sini. Periksa sendiri apa pun yang penting sebelum mempertaruhkan uang."),
        "method": "Metode, bobot, dan batasannya: `docs/METHODOLOGY.md`.",
    },
}

STATUS = {"en": {"pass": "pass", "warn": "warn", "fail": "FAIL", "unknown": "unknown"},
          "id": {"pass": "lolos", "warn": "hati-hati", "fail": "GAGAL", "unknown": "belum diketahui"}}


def _esc(text) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _attribution(snapshot: dict, lang: str) -> str:
    label = market_source(snapshot)
    if "geckoterminal" in label.lower():
        return (f"Market data: {label}. On-chain data: {onchain_source(snapshot)}."
                if lang == "en" else
                f"Data pasar: {label}. Data on-chain: {onchain_source(snapshot)}.")
    if "coingecko" in label.lower():
        return (f"Data provided by CoinGecko ({label}). On-chain data: {onchain_source(snapshot)}."
                if lang == "en" else
                f"Data provided by CoinGecko — data pasar disediakan CoinGecko ({label}). "
                f"Data on-chain: {onchain_source(snapshot)}.")
    return (f"Market data source as recorded: {label}. On-chain data: {onchain_source(snapshot)}."
            if lang == "en" else
            f"Sumber data pasar seperti yang tercatat: {label}. Data on-chain: {onchain_source(snapshot)}.")


def evidence_rows(snap: dict, lang: str) -> list[tuple[str, str, str]]:
    """(figure, value, source) rows. Public: the web UI renders these exact
    rows, so the page and the Markdown memo cannot disagree about a number
    or about who it came from."""
    m, o = market_source(snap), onchain_source(snap)
    onchain = snap.get("onchain") or {}
    liq, derived = total_liquidity(snap)
    na = T[lang]["unavailable"]
    pools = snap.get("pools") or []
    tx = snap.get("transactions_24h") or {}
    changes = snap.get("price_change_pct") or {}

    def usd(v):
        return na if v is None else format_usd(v, lang)

    def num(v, d=0):
        return na if v is None else format_number(v, lang, d)

    L = {
        "en": ["Token", "Address (Solana)", "Price", "FDV", "Market cap", "Scored liquidity (token-side)", "Returned pool TVL (both sides)",
               "24h volume", "Price change 1h / 6h / 24h", "24h trades (buys / sells)",
               "24h traders (buyers / sellers)", "Pools found", "Largest pool",
               "Daily candles returned", "Token program", "Decimals", "Supply",
               "Mint authority", "Freeze authority", "Token-2022 extensions",
               "Transfer fee", "Permanent delegate", "Holder count"],
        "id": ["Token", "Alamat (Solana)", "Harga", "FDV", "Market cap", "Likuiditas yang dinilai (sisi token)", "TVL pool yang dikembalikan (dua sisi)",
               "Volume 24 jam", "Perubahan harga 1 jam / 6 jam / 24 jam", "Transaksi 24 jam (beli / jual)",
               "Trader 24 jam (pembeli / penjual)", "Pool yang ditemukan", "Pool terbesar",
               "Candle harian yang kembali", "Program token", "Desimal", "Supply",
               "Mint authority", "Freeze authority", "Ekstensi Token-2022",
               "Transfer fee", "Permanent delegate", "Jumlah holder"],
    }[lang]

    def authority(kind):
        if not onchain.get(f"{kind}_authority_verified"):
            return "not verified" if lang == "en" else "belum terverifikasi"
        value = onchain.get(f"{kind}_authority")
        if value is None:
            return "revoked (verified)" if lang == "en" else "sudah dicabut (terverifikasi)"
        return ("LIVE: " if lang == "en" else "AKTIF: ") + str(value)

    def pct_or_na(v):
        return na if v is None else format_pct(v, lang)

    name = " / ".join(x for x in (snap.get("name"), snap.get("symbol")) if x) or na
    top = max((p for p in pools if isinstance(p, dict) and p.get("reserve_usd") is not None),
              key=lambda p: p["reserve_usd"], default=None)
    if top:
        bits = [b for b in (top.get("dex"), top.get("name")) if b]
        top_text = (", ".join(bits) + " — " if bits else "") + format_usd(top["reserve_usd"], lang)
        if top.get("created_at"):
            top_text += (" (created " if lang == "en" else " (dibuat ") + str(top["created_at"])[:10] + ")"
    else:
        top_text = na
    extensions = onchain.get("extensions") or []
    if onchain.get("program") == "spl-token":
        ext_text = "none (classic SPL Token)" if lang == "en" else "tidak ada (SPL Token klasik)"
    elif extensions:
        ext_text = ", ".join(str(e) for e in extensions)
    elif onchain.get("program"):
        ext_text = "none found" if lang == "en" else "tidak ditemukan"
    else:
        ext_text = na
    fee = onchain.get("transfer_fee_bps")
    _aggregate, tvl = liquidity_figures(snap)
    liq_text = usd(liq)
    if derived and liq is not None:
        liq_text += (" (derived: half of returned pool TVL; token aggregate missing)"
                     if lang == "en" else
                     " (turunan: separuh TVL pool yang dikembalikan; agregat token tidak ada)")
    elif liq is not None:
        liq_text += (" (total_reserve_in_usd: this token only, all pools)"
                     if lang == "en" else
                     " (total_reserve_in_usd: token ini saja, semua pool)")
    tvl_text = na if tvl is None else format_usd(tvl, lang) + (
        " (sum of returned pools, first page; not scored -- see methodology)"
        if lang == "en" else
        " (jumlah pool yang dikembalikan, halaman pertama; tidak dinilai -- lihat metodologi)")

    values = [
        (name, m), (f"`{snap.get('address') or na}`", "input" if lang == "en" else "input pengguna"),
        (usd(snap.get("price_usd")), m), (usd(snap.get("fdv_usd")), m),
        (usd(snap.get("market_cap_usd")), m), (liq_text, m), (tvl_text, m), (usd(snap.get("volume_24h_usd")), m),
        (" / ".join(pct_or_na(changes.get(k)) for k in ("h1", "h6", "h24")), m),
        (f"{num(tx.get('buys'))} / {num(tx.get('sells'))}", m),
        (f"{num(tx.get('buyers'))} / {num(tx.get('sellers'))}", m),
        (format_number(len(pools), lang) if pools else na, m), (top_text, m),
        (format_number(len(snap.get("ohlcv_daily") or []), lang), m),
        (onchain.get("program") or na, o), (num(onchain.get("decimals")), o),
        (num(onchain.get("supply"), 2) if onchain.get("supply") is not None else na, o),
        (authority("mint"), o), (authority("freeze"), o), (ext_text, o),
        (na if fee is None else f"{fee} bps ({format_pct(fee / 100, lang, 2)})", o),
        (onchain.get("permanent_delegate") or
         (("none found" if lang == "en" else "tidak ditemukan") if onchain.get("program") else na), o),
        (num(onchain.get("holder_count")),
         m if snap.get("holder_count_source") == "market" else o),
    ]
    return [(label, value, source) for label, (value, source) in zip(L, values)]


def _levels(snap: dict, lang: str) -> list[str]:
    price, (liq, _) = snap.get("price_usd"), total_liquidity(snap)
    lines = []
    if price:
        for drop in (25, 50):
            level = price * (1 - drop / 100)
            lines.append(
                f"- {drop}% below the snapshot price = {format_usd(level, lang)} "
                f"({format_usd(price, lang)} x {1 - drop / 100:.2f})." if lang == "en" else
                f"- {drop}% di bawah harga snapshot = {format_usd(level, lang)} "
                f"({format_usd(price, lang)} x {str(round(1 - drop / 100, 2)).replace('.', ',')}).")
    else:
        lines.append("- Price unavailable, so no price level can be computed." if lang == "en"
                     else "- Harga tidak tersedia, jadi tidak ada level harga yang bisa dihitung.")
    if liq:
        half = liq / 2
        lines.append(
            f"- Liquidity floor worth re-checking at: {format_usd(half, lang)} (half of the "
            f"{format_usd(liq, lang)} seen now). Liquidity leaving faster than price falls is the "
            f"classic rug signature." if lang == "en" else
            f"- Batas bawah likuiditas yang layak diperiksa ulang: {format_usd(half, lang)} (separuh "
            f"dari {format_usd(liq, lang)} yang terlihat sekarang). Likuiditas yang pergi lebih cepat "
            f"daripada jatuhnya harga adalah tanda klasik rug.")
        # Rough constant-product intuition, labelled as the approximation it is.
        lines.append(
            f"- Exit-size reality check: on a simple constant-product pool, selling about "
            f"{format_usd(liq * 0.05, lang)} worth (5% of total liquidity, and usually more of the "
            f"single pool you would actually use) already moves the spot price by roughly 9% before fees. "
            f"Concentrated-liquidity pools differ." if lang == "en" else
            f"- Cek realita ukuran keluar: di pool constant-product sederhana, menjual sekitar "
            f"{format_usd(liq * 0.05, lang)} (5% dari cadangan sisi token di semua pool, dan biasanya porsi yang lebih "
            f"besar dari satu pool yang benar-benar kamu pakai) saja sudah menggeser harga spot kira-kira 9% "
            f"sebelum fee. Pool likuiditas terkonsentrasi bisa berbeda.")
    else:
        lines.append("- Liquidity unavailable, so no liquidity floor can be computed." if lang == "en"
                     else "- Likuiditas tidak tersedia, jadi batas bawah likuiditas tidak bisa dihitung.")
    return lines


def render_memo(snapshot: dict, score: dict, lang: str = "en") -> str:
    """Render the Markdown risk memo. ``lang`` is "en" or "id"."""
    if lang not in ("en", "id"):
        raise ValueError('lang must be "en" or "id"')
    snap, t = snapshot or {}, T[lang]
    idx = 0 if lang == "en" else 1
    band = score.get("band") or "INSUFFICIENT_DATA"
    checks = score.get("checks") or []
    heading = snap.get("symbol") or snap.get("name") or snap.get("address") or "?"
    out: list[str] = [f"# {t['title']}: {heading}", ""]

    # --- verdict first -----------------------------------------------------
    out.append(f"## {t['verdict']}: {BAND_LABEL.get(band, (band, band))[idx]}")
    out.append("")
    if score.get("score") is None:
        out.append(f"**{t['score']}: —** ({BAND_LABEL['INSUFFICIENT_DATA'][idx]}) · "
                   f"**{t['confidence']}: {format_pct((score.get('confidence') or 0) * 100, lang, 0)}** "
                   f"({t['confidence_note']})")
    else:
        out.append(f"**{t['score']}: {score['score']} {t['of']}** · "
                   f"**{t['confidence']}: {format_pct((score.get('confidence') or 0) * 100, lang, 0)}** "
                   f"({t['confidence_note']})")
    out += ["", BAND_MEANING.get(band, BAND_MEANING["INSUFFICIENT_DATA"])[idx], ""]

    flags = [f for f in score.get("hard_flags") or [] if f in HARD_FLAGS]
    other_flags = [f for f in score.get("hard_flags") or [] if f not in HARD_FLAGS]
    if flags or other_flags:
        out += [f"### {t['hard_flags']}", ""]
        for f in sorted(flags, key=lambda f: HARD_FLAGS[f][0]):
            cap, en, idn = HARD_FLAGS[f]
            out.append(f"- **{(en, idn)[idx]}** ({t['cap']} {cap}/100).")
        out += [f"- `{f}`" for f in other_flags]
        out.append("")

    # --- strongest for / against ------------------------------------------
    def ratio(c):
        return c["points"] / c["max_points"] if c.get("max_points") else 0.0

    label = lambda c: c.get(f"label_{lang}") or c.get("id")  # noqa: E731
    evidence = lambda c: c.get(f"evidence_{lang}") or ""     # noqa: E731
    good = sorted((c for c in checks if c["status"] == "pass"),
                  key=lambda c: (ratio(c), c["max_points"]), reverse=True)[:4]
    bad = sorted((c for c in checks if c["status"] in ("fail", "warn")),
                 key=lambda c: (c["status"] != "fail", ratio(c), -c["max_points"]))[:5]
    unknown = [c for c in checks if c["status"] == "unknown"]

    out += [f"## {t['for']}", ""]
    out += [f"- **{label(c)}** ({format_number(c['points'], lang, 1)}/"
            f"{format_number(c['max_points'], lang, 1)}): {evidence(c)}" for c in good] \
        or [f"- {t['none_for']}"]
    out += ["", f"## {t['against']}", ""]
    out += [f"- **{label(c)}** [{STATUS[lang][c['status']]}] "
            f"({format_number(c['points'], lang, 1)}/{format_number(c['max_points'], lang, 1)}): "
            f"{evidence(c)}" for c in bad] or [f"- {t['none_against']}"]
    if unknown:
        out += ["", f"### {t['unknown_checks']}", ""]
        out += [f"- **{label(c)}**: {evidence(c)}" for c in unknown]
    out.append("")

    # --- evidence ----------------------------------------------------------
    out += [f"## {t['evidence']}", "", f"| {t['figure']} | {t['value']} | {t['source']} |",
            "|---|---|---|"]
    out += [f"| {_esc(a)} | {_esc(b)} | {_esc(c)} |" for a, b, c in evidence_rows(snap, lang)]
    out += ["", f"### {t['checks']}", "",
            f"| {t['check']} | {t['status']} | {t['points']} | {t['why']} | {t['source']} |",
            "|---|---|---|---|---|"]
    for c in checks:
        pts = ("—" if c["status"] == "unknown"
               else f"{format_number(c['points'], lang, 1)}/{format_number(c['max_points'], lang, 1)}")
        out.append(f"| {_esc(label(c))} | {STATUS[lang].get(c['status'], c['status'])} | {pts} | "
                   f"{_esc(evidence(c))} | {_esc(c.get('source') or '')} |")
    out.append("")

    # --- levels, blind spots, footer --------------------------------------
    out += [f"## {t['levels']}", "", t["levels_intro"], ""] + _levels(snap, lang) + [""]
    out += [f"## {t['unverified']}", ""]
    for item in score.get("unverified") or []:
        text = UNVERIFIED_TEXT.get(item)
        out.append(f"- {text[idx] if text else item}")
    warnings = [w for w in snap.get("warnings") or [] if w]
    if warnings:
        out += ["", f"### {t['warnings']}", ""] + [f"- {w}" for w in warnings]

    fetched = snapshot_time(snap)
    stamp = fetched.strftime("%Y-%m-%d %H:%M UTC")
    out += ["", "---", "", f"{t['fetched']}: {stamp}. {_attribution(snap, lang)}",
            "", t["method"], "", f"_{t['disclaimer']}_", ""]
    return "\n".join(out)
