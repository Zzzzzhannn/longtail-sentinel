"""Web UI: ``python3 -m longtail_agent.server`` then open the printed URL.

Standard library ``http.server`` only -- no framework, no CDN, no web
fonts, no analytics, nothing to install and nothing phoning home. The page
is one inline HTML/CSS/JS document; every number on it comes from
``/api/analyze``, which is the same :func:`longtail_agent.agent.analyze`
the CLI and watch mode run, so the three interfaces cannot disagree.

    GET /                          the page
    GET /api/analyze?address=...   snapshot + score + bilingual text (JSON)
    GET /api/health                {"ok": true, ...}

Analyses are serialised behind one lock: the fetchers already cache,
throttle per host and hard-stop on 429, and a demo with five tabs open
should queue politely rather than spend a public rate limit five times.
Binds to 127.0.0.1 by default; read-only; no wallet, no accounts.
"""

from __future__ import annotations

import argparse
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import __version__
from .agent import InvalidAddress, analysis_payload, analyze
from .env import load_dotenv

_ANALYZE_LOCK = threading.Lock()

# Real, public mints, chosen to show three different answers. BABYBTC is a
# dead token from validation/dataset.json ($1,071 liquidity, $13 of 24h
# volume when collected on 2026-12-11); the page always shows what the
# APIs return now, not those recorded figures.
EXAMPLES = [
    {"symbol": "BONK", "address": "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
     "en": "deep, old, liquid", "id": "dalam, lama, likuid"},
    {"symbol": "CASH", "address": "CASHx9KJUStyftLFWGvEVf59SGeG9sh5FfcnZMVPCASH",
     "en": "Token-2022, issuer-controlled", "id": "Token-2022, dikontrol penerbit"},
    {"symbol": "BABYBTC", "address": "FuAXQAW9DEX7Jjez96NAfkcKCwfWYALgABBVSi9Npump",
     "en": "dead long-tail (validation set)", "id": "long-tail mati (set validasi)"},
]


class Handler(BaseHTTPRequestHandler):
    server_version = f"LongTailSentinel/{__version__}"

    def log_message(self, fmt, *args):  # one quiet line, no addresses in bulk
        print(f"[server] {self.command} {urlparse(self.path).path} "
              f"{args[1] if len(args) > 1 else ''}")

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def do_GET(self):  # noqa: N802 - http.server naming
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            page = PAGE.replace("__EXAMPLES__", json.dumps(EXAMPLES, ensure_ascii=False))
            self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
        elif parsed.path == "/api/health":
            self._json(200, {"ok": True, "version": __version__,
                             "coingecko_key_configured": bool(os.environ.get("COINGECKO_API_KEY")),
                             "examples": EXAMPLES})
        elif parsed.path == "/api/analyze":
            address = (parse_qs(parsed.query).get("address") or [""])[0]
            try:
                with _ANALYZE_LOCK:
                    result = analyze(address)
            except InvalidAddress as exc:
                self._json(400, {"error": str(exc), "kind": "invalid_address"})
                return
            except Exception as exc:  # noqa: BLE001 - a 500 with a reason beats a hang
                self._json(500, {"error": f"Analysis failed ({type(exc).__name__}: {exc})",
                                 "kind": "internal"})
                return
            self._json(200, analysis_payload(result, include_memo=True))
        else:
            self._json(404, {"error": "not found", "kind": "not_found"})


def make_server(host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), Handler)


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        prog="python3 -m longtail_agent.server",
        description="LongTail Sentinel web UI (standard library only).")
    parser.add_argument("--host", default=os.environ.get("LONGTAIL_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int,
                        default=int(os.environ.get("LONGTAIL_PORT", "8765")))
    args = parser.parse_args(argv)
    server = make_server(args.host, args.port)
    tier = ("CoinGecko API key configured" if os.environ.get("COINGECKO_API_KEY")
            else "no CoinGecko key: GeckoTerminal public tier (CoinGecko onchain data)")
    print(f"LongTail Sentinel  http://{args.host}:{server.server_address[1]}/")
    print(f"  {tier} · read-only · Ctrl-C to stop")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[server] stopped.")
    return 0


PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LongTail Sentinel — Solana token due diligence</title>
<style>
:root{--bg:#070b12;--panel:#0d1420;--panel2:#111a2a;--line:#1d2a40;--text:#e7eef8;
--muted:#8fa3bd;--faint:#5f738e;--accent:#2dd4bf;--accent2:#38bdf8;--green:#34d399;
--amber:#fbbf24;--orange:#fb923c;--red:#f87171;--grey:#64748b;--radius:16px}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;background:
 radial-gradient(900px 480px at 15% -10%,rgba(45,212,191,.13),transparent 60%),
 radial-gradient(800px 460px at 95% 0%,rgba(56,189,248,.10),transparent 60%),var(--bg);
 color:var(--text);font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,
 "Helvetica Neue",Arial,sans-serif;min-height:100vh}
a{color:var(--accent2)} .wrap{max-width:1080px;margin:0 auto;padding:28px 20px 64px}
header{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:12px}
.logo{width:40px;height:40px;border-radius:11px;display:grid;place-items:center;
 background:linear-gradient(135deg,var(--accent),var(--accent2));color:#04202b;flex:none}
.brand b{font-size:17px;letter-spacing:.2px}.brand small{display:block;color:var(--faint);
 font-size:11.5px;letter-spacing:.14em;text-transform:uppercase}
.lang{display:flex;background:var(--panel);border:1px solid var(--line);border-radius:999px;padding:3px}
.lang button{border:0;background:transparent;color:var(--muted);padding:6px 14px;border-radius:999px;
 cursor:pointer;font-weight:600;font-size:13px}
.lang button.on{background:linear-gradient(135deg,var(--accent),var(--accent2));color:#04202b}
h1{font-size:clamp(28px,4.6vw,44px);line-height:1.12;margin:44px 0 10px;letter-spacing:-.02em;max-width:760px}
h1 em{font-style:normal;background:linear-gradient(90deg,var(--accent),var(--accent2));
 -webkit-background-clip:text;background-clip:text;color:transparent}
.sub{color:var(--muted);max-width:700px;margin:0 0 26px;font-size:16px}
.search{display:flex;gap:10px;flex-wrap:wrap}
.search input{flex:1 1 380px;background:var(--panel);border:1px solid var(--line);color:var(--text);
 border-radius:13px;padding:15px 17px;font:14px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;outline:none}
.search input:focus{border-color:var(--accent);box-shadow:0 0 0 3px rgba(45,212,191,.16)}
.search button{background:linear-gradient(135deg,var(--accent),var(--accent2));border:0;color:#04202b;
 font-weight:750;font-size:15px;padding:15px 26px;border-radius:13px;cursor:pointer}
.search button:disabled{opacity:.55;cursor:wait}
.examples{display:flex;gap:9px;flex-wrap:wrap;margin-top:14px;align-items:center}
.examples span{color:var(--faint);font-size:12.5px;letter-spacing:.08em;text-transform:uppercase}
.chip{background:var(--panel);border:1px solid var(--line);color:var(--text);border-radius:999px;
 padding:8px 14px;cursor:pointer;font-size:13px}
.chip:hover{border-color:var(--accent)} .chip small{color:var(--faint);margin-left:6px}
.note{color:var(--faint);font-size:12.5px;margin-top:14px}
.card{background:linear-gradient(180deg,var(--panel2),var(--panel));border:1px solid var(--line);
 border-radius:var(--radius);padding:22px;margin-top:18px}
.card h2{margin:0 0 4px;font-size:13px;letter-spacing:.15em;text-transform:uppercase;color:var(--muted)}
.card h2.red{color:var(--red)}
.hero{display:grid;grid-template-columns:250px 1fr;gap:28px;align-items:center}
@media(max-width:760px){.hero{grid-template-columns:1fr;justify-items:center;text-align:center}}
.gauge{text-align:center}.gauge .num{font-size:56px;font-weight:800;letter-spacing:-.03em;line-height:1;margin-top:-58px}
.gauge .of{color:var(--faint);font-size:12px}.band{display:inline-block;margin-top:10px;padding:5px 14px;
 border-radius:999px;font-weight:750;font-size:13px;letter-spacing:.06em}
.token h2{font-size:26px;letter-spacing:-.01em;text-transform:none;color:var(--text);margin:0}
.addr{font:12.5px ui-monospace,Menlo,Consolas,monospace;color:var(--faint);word-break:break-all;margin:4px 0 12px}
.meaning{color:var(--muted);margin:0 0 16px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(128px,1fr));gap:10px}
.stat{background:rgba(255,255,255,.025);border:1px solid var(--line);border-radius:12px;padding:11px 13px;text-align:left}
.stat small{display:block;color:var(--faint);font-size:10.5px;letter-spacing:.11em;text-transform:uppercase}
.stat b{font-size:16.5px;letter-spacing:-.01em}.stat i{display:block;font-style:normal;color:var(--amber);font-size:11px;margin-top:2px}
.flag{display:flex;gap:12px;background:rgba(248,113,113,.07);border:1px solid rgba(248,113,113,.28);
 border-radius:12px;padding:13px 15px;margin-top:10px}
.flag .cap{flex:none;font:700 12px ui-monospace,Menlo,monospace;color:var(--red);
 border:1px solid rgba(248,113,113,.4);border-radius:8px;padding:3px 8px;height:fit-content;white-space:nowrap}
.check{padding:15px 0;border-bottom:1px solid rgba(29,42,64,.7)} .check:last-child{border:0;padding-bottom:2px}
.check .top{display:flex;justify-content:space-between;gap:14px;align-items:baseline}
.check .name{font-weight:650}.check .pts{font:600 12.5px ui-monospace,Menlo,monospace;color:var(--muted);white-space:nowrap}
.bar{height:7px;background:#162136;border-radius:99px;margin:9px 0 8px;overflow:hidden}
.bar i{display:block;height:100%;border-radius:99px;transition:width .7s cubic-bezier(.2,.8,.2,1)}
.ev{color:var(--muted);font-size:13.5px;margin:0}.src{color:var(--faint);font-size:11.5px;margin-top:5px}
.pill{font-size:10.5px;font-weight:750;letter-spacing:.09em;text-transform:uppercase;padding:2px 8px;
 border-radius:99px;margin-left:9px;vertical-align:2px}
table{width:100%;border-collapse:collapse;font-size:13.5px;margin-top:12px}
th{text-align:left;color:var(--faint);font-size:11px;letter-spacing:.11em;text-transform:uppercase;
 padding:8px 10px;border-bottom:1px solid var(--line)}
td{padding:9px 10px;border-bottom:1px solid rgba(29,42,64,.6);vertical-align:top}
td:first-child{color:var(--muted);width:27%}td:last-child{color:var(--faint);font-size:12px;width:27%}
td code{font:12px ui-monospace,Menlo,monospace;word-break:break-all}
.scroll{overflow-x:auto}
ul.plain{margin:10px 0 0;padding-left:19px;color:var(--muted)}ul.plain li{margin:7px 0}
.warn{border-color:rgba(251,191,36,.35)} .warn h2{color:var(--amber)}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:18px}@media(max-width:820px){.grid2{grid-template-columns:1fr}}
.grid2 .card{margin-top:18px}
pre{background:#08101c;border:1px solid var(--line);border-radius:12px;padding:15px;overflow:auto;
 font:12.5px/1.6 ui-monospace,Menlo,Consolas,monospace;color:#b9cbe2;max-height:430px;white-space:pre-wrap}
.btn{background:var(--panel);border:1px solid var(--line);color:var(--text);border-radius:10px;
 padding:9px 15px;cursor:pointer;font-weight:600;font-size:13px}.btn:hover{border-color:var(--accent)}
.spin{width:34px;height:34px;border-radius:50%;border:3px solid var(--line);
 border-top-color:var(--accent);animation:r .8s linear infinite;margin:0 auto 14px}
@keyframes r{to{transform:rotate(360deg)}}
.state{text-align:center;padding:44px 22px;color:var(--muted)}
.error{border-color:rgba(248,113,113,.45);color:#fecaca}
footer{margin-top:34px;color:var(--faint);font-size:12.5px;border-top:1px solid var(--line);padding-top:18px}
footer b{color:var(--muted)} .spark{width:100%;height:74px;margin-top:10px}
.hidden{display:none}
</style>
</head>
<body><div class="wrap">
<header>
  <div class="brand"><div class="logo"><svg width="22" height="22" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M12 3l7 3v5c0 4.6-3 8.4-7 10-4-1.6-7-5.4-7-10V6z"/>
    <path d="M9 12l2 2 4-4"/></svg></div>
    <div><b>LongTail Sentinel</b><small>CoinGecko × Solana</small></div></div>
  <div class="lang"><button id="lang-en">EN</button><button id="lang-id">ID</button></div>
</header>

<h1 id="headline"></h1>
<p class="sub" id="sub"></p>
<div class="search">
  <input id="address" spellcheck="false" autocomplete="off" placeholder="">
  <button id="go"></button>
</div>
<div class="examples" id="examples"></div>
<p class="note" id="topnote"></p>
<main id="out"></main>

<footer id="footer"></footer>
</div>
<script>
"use strict";
const EXAMPLES = __EXAMPLES__;
const T = {
en:{headline:'Paste a Solana token. Get the <em>evidence</em>, not a vibe.',
 sub:'An agent that reads CoinGecko onchain DEX data and the mint itself on Solana — liquidity, pools, wash signals, holder concentration, live authorities, Token-2022 extensions — then scores it with hard caps a good average cannot hide. Every number names its source. What it could not verify, it says.',
 placeholder:'Solana token (mint) address…', go:'Check token', try:'Try',
 topnote:'Read-only · no wallet, no sign-up, no keys needed · public data tiers are cached and rate limits are respected, so a fresh check can take a few seconds.',
 loading:'Reading CoinGecko onchain data and Solana RPC…',
 loading2:'Pools, OHLCV, mint authorities, extensions, largest accounts. If a provider rate-limits us we stop and say so — the memo will show what is unverified instead of guessing.',
 of:'/ 100 · 100 = safest', confidence:'Confidence', price:'Price', liquidity:'Liquidity (token-side, scored)', pooltvl:'pool TVL both sides',
 volume:'24h volume', fdv:'FDV', pools:'Pools', derived:'derived: half of pool TVL — see evidence',
 flags:'Hard flags — these cap the score', cap:'cap', noflags:'No hard flag triggered. That is not a safety guarantee: read what could not be verified below.',
 checks:'Check-by-check breakdown', evidence:'Evidence — every figure, every source',
 figure:'Figure', value:'Value', source:'Source', unverified:'What we could NOT verify',
 warnings:'Data warnings from this fetch', chart:'Daily closes, deepest pool', candles:'candles',
 memo:'Full risk memo (Markdown)', download:'Download memo', watch:'Make the agent watch it',
 watchtext:'One check is a photograph; rugs happen between visits. Watch mode re-checks on a schedule and writes an alert memo only on material change — band change, a new hard flag, liquidity down 30%, or an authority changing on-chain.',
 fetched:'Fetched', unknown:'unknown', error:'Could not run that check',
 status:{pass:'pass',warn:'warn',fail:'fail',unknown:'unknown'},
 footer:'<b>Market data provided by CoinGecko</b> — CoinGecko onchain DEX data, via the CoinGecko API when a key is configured or GeckoTerminal (CoinGecko onchain data, public tier) when it is not; the exact tier and fetch time are named on every result. <b>On-chain data:</b> public Solana JSON-RPC. Method, weights and known limits: <code>docs/METHODOLOGY.md</code>. Automated due diligence on public data at one moment — not financial advice, not a recommendation to buy or sell anything. Long-tail tokens can lose most or all of their value quickly, including ones that score well here.'},
id:{headline:'Tempel token Solana. Dapat <em>buktinya</em>, bukan sekadar feeling.',
 sub:'Agen yang membaca data DEX onchain CoinGecko dan mint-nya langsung di Solana — likuiditas, pool, indikasi wash trading, konsentrasi holder, authority yang masih aktif, ekstensi Token-2022 — lalu menilainya dengan batas keras yang tidak bisa disembunyikan rata-rata bagus. Setiap angka menyebut sumbernya. Yang belum bisa diverifikasi, dikatakan apa adanya.',
 placeholder:'Alamat token (mint) Solana…', go:'Periksa token', try:'Coba',
 topnote:'Hanya membaca · tanpa wallet, tanpa daftar, tanpa kunci · data publik di-cache dan rate limit dihormati, jadi pemeriksaan baru bisa butuh beberapa detik.',
 loading:'Membaca data onchain CoinGecko dan RPC Solana…',
 loading2:'Pool, OHLCV, authority mint, ekstensi, akun terbesar. Kalau penyedia data membatasi kami, kami berhenti dan mengatakannya — memonya akan menunjukkan yang belum terverifikasi, bukan mengarang.',
 of:'/ 100 · 100 = paling aman', confidence:'Keyakinan data', price:'Harga', liquidity:'Likuiditas (sisi token, dinilai)', pooltvl:'TVL pool dua sisi',
 volume:'Volume 24 jam', fdv:'FDV', pools:'Pool', derived:'turunan: separuh TVL pool — lihat bukti',
 flags:'Tanda bahaya keras — ini membatasi skor', cap:'maks', noflags:'Tidak ada tanda bahaya keras yang terpicu. Ini bukan jaminan aman: baca bagian yang belum bisa diverifikasi di bawah.',
 checks:'Rincian tiap pemeriksaan', evidence:'Bukti — setiap angka, setiap sumber',
 figure:'Data', value:'Nilai', source:'Sumber', unverified:'Yang BELUM bisa kami verifikasi',
 warnings:'Catatan masalah data saat pengambilan', chart:'Penutupan harian, pool terdalam', candles:'candle',
 memo:'Memo risiko lengkap (Markdown)', download:'Unduh memo', watch:'Suruh agen memantaunya',
 watchtext:'Satu pemeriksaan itu cuma foto; rug terjadi di antara kunjungan. Mode watch memeriksa ulang secara terjadwal dan hanya menulis memo peringatan kalau ada perubahan material — band berubah, tanda bahaya keras baru, likuiditas turun 30%, atau authority berubah on-chain.',
 fetched:'Diambil', unknown:'belum diketahui', error:'Pemeriksaan itu tidak bisa dijalankan',
 status:{pass:'lolos',warn:'hati-hati',fail:'gagal',unknown:'belum diketahui'},
 footer:'<b>Data pasar disediakan CoinGecko</b> — data DEX onchain CoinGecko, lewat API CoinGecko kalau kuncinya dipasang atau GeckoTerminal (data onchain CoinGecko, tier publik) kalau tidak; tier persisnya dan waktu pengambilannya disebut di setiap hasil. <b>Data on-chain:</b> JSON-RPC Solana publik. Metode, bobot, dan batasannya: <code>docs/METHODOLOGY.md</code>. Uji tuntas otomatis dari data publik pada satu momen — bukan saran keuangan, bukan rekomendasi membeli atau menjual apa pun. Token long-tail bisa kehilangan sebagian besar atau seluruh nilainya dengan cepat, termasuk yang skornya bagus di sini.'}
};
const BAND={LOW:'#34d399',MODERATE:'#fbbf24',HIGH:'#fb923c',EXTREME:'#f87171',INSUFFICIENT_DATA:'#64748b'};
const STATUS={pass:'#34d399',warn:'#fbbf24',fail:'#f87171',unknown:'#475569'};
let lang = localStorage.getItem('longtail-lang') || 'en', last = null, lastError = null;
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function usd(v){
  if(v === null || v === undefined) return '—';
  const loc = lang === 'id' ? 'id-ID' : 'en-US', a = Math.abs(v);
  const opts = a >= 1000 ? {maximumFractionDigits:0} : a >= 1 ? {minimumFractionDigits:2,maximumFractionDigits:2}
             : a === 0 ? {} : {minimumSignificantDigits:3,maximumSignificantDigits:4};
  return '$' + new Intl.NumberFormat(loc, opts).format(v);
}
function chrome(){
  const t = T[lang]; document.documentElement.lang = lang;
  $('headline').innerHTML = t.headline; $('sub').textContent = t.sub;
  $('address').placeholder = t.placeholder; $('go').textContent = t.go;
  $('topnote').textContent = t.topnote; $('footer').innerHTML = t.footer;
  $('lang-en').classList.toggle('on', lang === 'en');
  $('lang-id').classList.toggle('on', lang === 'id');
  $('examples').innerHTML = '<span>' + esc(t.try) + '</span>' + EXAMPLES.map((e,i) =>
    `<button class="chip" data-i="${i}"><b>${esc(e.symbol)}</b><small>${esc(e[lang])}</small></button>`).join('');
  document.querySelectorAll('.chip').forEach(b => b.onclick = () => {
    $('address').value = EXAMPLES[+b.dataset.i].address; run(); });
}
function gauge(score, band){
  const colour = BAND[band] || BAND.INSUFFICIENT_DATA, len = Math.PI * 80;
  const filled = score === null ? 0 : len * score / 100;
  return `<svg viewBox="0 0 200 112" width="230" role="img" aria-label="${score ?? '—'} / 100">
   <path d="M20 102 A80 80 0 0 1 180 102" fill="none" stroke="#162136" stroke-width="15" stroke-linecap="round"/>
   <path d="M20 102 A80 80 0 0 1 180 102" fill="none" stroke="${colour}" stroke-width="15"
     stroke-linecap="round" stroke-dasharray="${filled} ${len}"/></svg>
   <div class="num" style="color:${colour}">${score ?? '—'}</div>`;
}
function spark(rows, t){
  const closes = (rows || []).map(r => r[4]).filter(v => v > 0);
  if(closes.length < 3) return '';
  const min = Math.min(...closes), max = Math.max(...closes), span = (max - min) || 1;
  const pts = closes.map((v,i) => `${(i/(closes.length-1)*100).toFixed(2)},${(66-(v-min)/span*58).toFixed(2)}`).join(' ');
  const up = closes[closes.length-1] >= closes[0];
  return `<div class="card"><h2>${esc(t.chart)} · ${closes.length} ${esc(t.candles)}</h2>
   <svg class="spark" viewBox="0 0 100 74" preserveAspectRatio="none">
   <polygon points="0,74 ${pts} 100,74" fill="${up ? 'rgba(52,211,153,.12)' : 'rgba(248,113,113,.12)'}"/>
   <polyline points="${pts}" fill="none" stroke="${up ? '#34d399' : '#f87171'}" stroke-width="1.4"
     vector-effect="non-scaling-stroke"/></svg>
   <p class="src">${esc(usd(min))} – ${esc(usd(max))} · CoinGecko onchain OHLCV</p></div>`;
}
function render(){
  const t = T[lang], out = $('out');
  if(lastError){ out.innerHTML = `<div class="card state error"><h2 class="red">${esc(t.error)}</h2>
    <p>${esc(lastError)}</p></div>`; return; }
  if(!last){ out.innerHTML = ''; return; }
  const s = last.snapshot, sc = last.score, colour = BAND[sc.band] || BAND.INSUFFICIENT_DATA;
  const liq = last.liquidity, sources = s.sources || {};
  const stat = (label, value, extra='') => `<div class="stat"><small>${esc(label)}</small><b>${esc(value)}</b>${extra}</div>`;
  let h = `<section class="card hero"><div class="gauge">${gauge(sc.score, sc.band)}
    <div class="of">${esc(t.of)}</div>
    <span class="band" style="color:${colour};background:${colour}1f;border:1px solid ${colour}55">${esc(last.band_label[lang])}</span></div>
   <div class="token"><h2>${esc([...new Set([s.symbol, s.name].filter(Boolean))].join(' · ') || '?')}</h2>
    <div class="addr">${esc(s.address)}</div>
    <p class="meaning">${esc(last.band_meaning[lang])}</p>
    <div class="stats">
     ${stat(t.confidence, Math.round((sc.confidence||0)*100) + '%')}
     ${stat(t.price, usd(s.price_usd))}
     ${stat(t.liquidity, usd(liq.usd), (liq.derived_from_pools ? `<i>${esc(t.derived)}</i>` : '') + (liq.pool_sum_usd ? `<i>${esc(t.pooltvl)} ${esc(usd(liq.pool_sum_usd))}</i>` : ''))}
     ${stat(t.volume, usd(s.volume_24h_usd))}${stat(t.fdv, usd(s.fdv_usd))}
     ${stat(t.pools, (s.pools||[]).length || '—')}
    </div>
    <p class="src">${['market','onchain'].map(g => sources[g] && sources[g].label
      ? esc(sources[g].label) + (sources[g].fetched_at ? ' · ' + esc(t.fetched) + ' ' + esc(sources[g].fetched_at) : '')
      : '').filter(Boolean).join('<br>')}</p>
   </div></section>`;
  h += `<section class="card"><h2 class="${last.hard_flag_details.length ? 'red' : ''}">${esc(t.flags)}</h2>` +
    (last.hard_flag_details.length
      ? last.hard_flag_details.map(f => `<div class="flag"><span class="cap">${esc(t.cap)} ${f.cap}/100</span>
          <div>${esc(lang === 'en' ? f.en : f.id_text)}</div></div>`).join('')
      : `<p class="meaning" style="margin:10px 0 0">${esc(t.noflags)}</p>`) + '</section>';
  h += spark(s.ohlcv_daily, t);
  h += `<section class="card"><h2>${esc(t.checks)}</h2>` + sc.checks.map(c => {
    const col = STATUS[c.status], pct = c.status === 'unknown' ? 0 : Math.round(c.points / c.max_points * 100);
    return `<div class="check"><div class="top"><span class="name">${esc(c['label_'+lang])}
      <span class="pill" style="color:${col};background:${col}1c">${esc(t.status[c.status])}</span></span>
      <span class="pts">${c.status === 'unknown' ? '—' : c.points.toFixed(1) + ' / ' + c.max_points.toFixed(1)}</span></div>
      <div class="bar"><i style="width:${pct}%;background:${col}"></i></div>
      <p class="ev">${esc(c['evidence_'+lang])}</p><p class="src">${esc(c.source)}</p></div>`;
  }).join('') + '</section>';
  h += `<section class="card"><h2>${esc(t.evidence)}</h2><div class="scroll"><table>
    <tr><th>${esc(t.figure)}</th><th>${esc(t.value)}</th><th>${esc(t.source)}</th></tr>` +
    last.evidence_rows[lang].map(r => `<tr><td>${esc(r.figure)}</td>
      <td>${esc(r.value.replace(/`/g,''))}</td><td>${esc(r.source)}</td></tr>`).join('') +
    '</table></div></section>';
  h += '<div class="grid2">';
  h += `<section class="card"><h2>${esc(t.unverified)}</h2><ul class="plain">` +
    last.unverified_details.map(u => `<li>${esc(lang === 'en' ? u.en : u.id_text)}</li>`).join('') + '</ul></section>';
  h += `<section class="card"><h2>${esc(t.watch)}</h2><p class="meaning">${esc(t.watchtext)}</p>
    <pre>python3 -m longtail_agent watch \\
  ${esc(s.address)} --interval 3600</pre></section></div>`;
  if((s.warnings||[]).length)
    h += `<section class="card warn"><h2>${esc(t.warnings)}</h2><ul class="plain">` +
      s.warnings.map(w => `<li>${esc(w)}</li>`).join('') + '</ul></section>';
  h += `<section class="card"><h2>${esc(t.memo)}</h2>
    <p><button class="btn" id="dl">${esc(t.download)} (.md)</button></p>
    <pre>${esc(last.memo[lang])}</pre></section>`;
  out.innerHTML = h;
  $('dl').onclick = () => {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([last.memo[lang]], {type:'text/markdown'}));
    a.download = `longtail-${(s.symbol || s.address.slice(0,8)).replace(/[^\w.-]+/g,'_')}-${lang}.md`;
    a.click(); URL.revokeObjectURL(a.href); };
}
async function run(scroll = true){
  const address = $('address').value.trim(), t = T[lang];
  if(!address) return;
  $('go').disabled = true; last = null; lastError = null;
  $('out').innerHTML = `<div class="card state"><div class="spin"></div>
    <b>${esc(t.loading)}</b><p>${esc(t.loading2)}</p></div>`;
  try{
    const r = await fetch('/api/analyze?address=' + encodeURIComponent(address));
    const data = await r.json();
    if(!r.ok) throw new Error(data.error || ('HTTP ' + r.status));
    last = data;
    history.replaceState(null, '', '?address=' + encodeURIComponent(address));
  }catch(e){ lastError = e.message; }
  $('go').disabled = false; render();
  if(scroll) $('out').scrollIntoView({behavior:'smooth', block:'start'});
}
$('go').onclick = () => run();
$('address').addEventListener('keydown', e => { if(e.key === 'Enter') run(); });
for(const l of ['en','id']) $('lang-'+l).onclick = () => {
  lang = l; localStorage.setItem('longtail-lang', l); chrome(); render(); };
chrome();
const params = new URLSearchParams(location.search);
if(['en','id'].includes(params.get('lang'))){ lang = params.get('lang'); chrome(); }
const initial = params.get('address');
if(initial){ $('address').value = initial; run(false); }
</script>
</body>
</html>
"""


if __name__ == "__main__":
    raise SystemExit(main())
