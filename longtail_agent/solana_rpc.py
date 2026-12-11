"""Onchain truth from public Solana JSON-RPC (read-only, no keys, no wallet).

Two calls in the normal case: ``getAccountInfo`` (jsonParsed) for the mint and
``getTokenLargestAccounts``.  A third (``getEpochInfo``) happens only when a
Token-2022 transfer-fee config has an older/newer fee pair and we must know
which one is in force -- guessing a fee would be worse than one more call.

Coverage, honestly:
* jsonParsed is the primary path and is what mainnet-beta returns for both
  SPL Token and Token-2022 mints today, including every extension the RPC
  knows how to name, with full state kept in ``extension_details``.
* If a node returns raw base64 instead, we parse the mint layout and the
  Token-2022 TLV ourselves: extension *names* for types 0-23 (newer types
  are reported as ``unknown_<n>``, never guessed), plus decoded
  permanent-delegate, transfer-fee and transfer-hook state.  Other raw
  extension bodies are listed by name only.
* ``mint_authority``/``freeze_authority`` of None means "revoked" ONLY when
  the matching ``*_verified`` flag is True.  Unverified stays unverified.
* Holder count is not available from these RPC methods, so it stays None
  here (the market layer fills it only if CoinGecko's tier returns it).
* Largest accounts are token accounts, not people: pool vaults, CEX and
  bridge accounts sit in that list.  Scoring must say so.

Rate limits: HTTP 429 is a hard stop for Solana RPC in this run -- we do not
hop to another endpoint to route around it.  A timeout/connection failure on
the primary does fall back once to SOLANA_RPC_FALLBACK_URL.
"""
from __future__ import annotations

import base64
import os
import struct
from datetime import datetime, timezone

from .cache import DiskCache
from .http_client import HttpError, RateLimited, TransportError, request_json

SPL_TOKEN = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
DEFAULT_RPC = "https://api.mainnet-beta.solana.com"
DEFAULT_FALLBACK = "https://solana-rpc.publicnode.com"
ONCHAIN_TTL = 900

# spl-token-2022 ExtensionType (repr u16), checked against docs.rs 2026-12-11.
# Names use the RPC's camelCase spelling so both paths agree.
_EXTENSION_TYPES = {
    0: "uninitialized", 1: "transferFeeConfig", 2: "transferFeeAmount",
    3: "mintCloseAuthority", 4: "confidentialTransferMint",
    5: "confidentialTransferAccount", 6: "defaultAccountState",
    7: "immutableOwner", 8: "memoTransfer", 9: "nonTransferable",
    10: "interestBearingConfig", 11: "cpiGuard", 12: "permanentDelegate",
    13: "nonTransferableAccount", 14: "transferHook", 15: "transferHookAccount",
    16: "confidentialTransferFeeConfig", 17: "confidentialTransferFeeAmount",
    18: "metadataPointer", 19: "tokenMetadata", 20: "groupPointer",
    21: "tokenGroup", 22: "groupMemberPointer", 23: "tokenGroupMember",
}
_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def b58encode(raw: bytes) -> str:
    n = int.from_bytes(raw, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    return "1" * (len(raw) - len(raw.lstrip(b"\x00"))) + out


def _iso(epoch):
    return (datetime.fromtimestamp(epoch, tz=timezone.utc)
            .isoformat().replace("+00:00", "Z")) if epoch else None


def _empty() -> dict:
    return {"program": None, "decimals": None, "supply": None,
            "mint_authority": None, "freeze_authority": None,
            "mint_authority_verified": False, "freeze_authority_verified": False,
            "extensions": [], "extension_details": {}, "transfer_fee_bps": None,
            "permanent_delegate": None, "transfer_hook_program": None,
            "largest_accounts": [], "holder_count": None}


class _Rpc:
    def __init__(self, cache, warnings):
        self.url = os.environ.get("SOLANA_RPC_URL", DEFAULT_RPC)
        self.fallback = os.environ.get("SOLANA_RPC_FALLBACK_URL", DEFAULT_FALLBACK)
        self.cache, self.warnings, self.fetched = cache, warnings, None
        self.used = self.url

    def call(self, method, params):
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        try:
            payload, when = request_json(self.url, body=body, cache=self.cache,
                                         ttl=ONCHAIN_TTL, timeout=25.0)
        except TransportError as exc:
            if not self.fallback or self.fallback == self.url:
                raise
            self.warnings.append(f"Solana RPC {self.url} unreachable ({exc}); "
                                 f"fell back once to {self.fallback}.")
            self.url = self.fallback  # timeouts only; 429 never lands here
            payload, when = request_json(self.url, body=body, cache=self.cache,
                                         ttl=ONCHAIN_TTL, timeout=25.0)
        # Source label names the endpoint that last ANSWERED, never one a
        # failed call merely attempted.
        self.used = self.url
        self.fetched = when if self.fetched is None else max(self.fetched, when)
        if isinstance(payload, dict) and payload.get("error"):
            err = payload["error"]
            raise TransportError(f"RPC {method} error {err.get('code')}: {err.get('message')}")
        return (payload or {}).get("result")


def _fee_bps(state: dict, epoch: int | None, warnings: list):
    older, newer = state.get("olderTransferFee") or {}, state.get("newerTransferFee") or {}
    if not newer:
        return older.get("transferFeeBasisPoints")
    if not older or older.get("transferFeeBasisPoints") == newer.get("transferFeeBasisPoints"):
        return newer.get("transferFeeBasisPoints")
    if epoch is None:
        warnings.append("Transfer fee has differing older/newer rates and the current "
                        "epoch could not be read, so transfer_fee_bps is left null.")
        return None
    return (newer if epoch >= (newer.get("epoch") or 0) else older).get("transferFeeBasisPoints")


def apply_extensions(onchain: dict, extensions: list, epoch=None, warnings=None):
    warnings = warnings if warnings is not None else []
    for ext in extensions or []:
        name, state = ext.get("extension"), ext.get("state") or {}
        if not name or name == "uninitialized":
            continue
        onchain["extensions"].append(name)
        onchain["extension_details"][name] = state
        if name == "permanentDelegate":
            onchain["permanent_delegate"] = state.get("delegate")
        elif name == "transferHook":
            # Present-but-null programId (e.g. CASH) is NOT an active hook.
            onchain["transfer_hook_program"] = state.get("programId")
        elif name == "transferFeeConfig":
            onchain["transfer_fee_bps"] = _fee_bps(state, epoch, warnings)


def parse_parsed_mint(info: dict, onchain: dict) -> list:
    onchain["decimals"] = info.get("decimals")
    raw, dec = info.get("supply"), info.get("decimals")
    if raw is not None and dec is not None:
        try:
            onchain["supply"] = int(raw) / (10 ** dec)
        except (TypeError, ValueError):
            pass
    onchain["mint_authority"] = info.get("mintAuthority")
    onchain["freeze_authority"] = info.get("freezeAuthority")
    onchain["mint_authority_verified"] = "mintAuthority" in info
    onchain["freeze_authority_verified"] = "freezeAuthority" in info
    return info.get("extensions") or []


def parse_raw_mint(data: bytes, program: str | None, onchain: dict) -> list:
    """Mint layout + Token-2022 TLV. Returns extension dicts like jsonParsed."""
    if len(data) < 82:
        return []
    def coption(off):
        tag = struct.unpack_from("<I", data, off)[0]
        return b58encode(data[off + 4:off + 36]) if tag == 1 else None
    onchain["mint_authority"], onchain["mint_authority_verified"] = coption(0), True
    onchain["decimals"] = data[44]
    onchain["supply"] = struct.unpack_from("<Q", data, 36)[0] / (10 ** data[44])
    onchain["freeze_authority"], onchain["freeze_authority_verified"] = coption(46), True
    if program != "token-2022" or len(data) <= 166:
        return []
    extensions, off = [], 166  # 82 mint + padding to 165 + 1 account-type byte
    while off + 4 <= len(data):
        kind, length = struct.unpack_from("<HH", data, off)
        body = data[off + 4:off + 4 + length]
        if kind == 0 and length == 0:
            break
        name = _EXTENSION_TYPES.get(kind, f"unknown_{kind}")
        state: dict = {}
        def pubkey(buf, o=0):
            chunk = buf[o:o + 32]
            return b58encode(chunk) if len(chunk) == 32 and any(chunk) else None
        if name == "permanentDelegate":
            state = {"delegate": pubkey(body)}
        elif name == "transferHook":
            state = {"authority": pubkey(body), "programId": pubkey(body, 32)}
        elif name == "transferFeeConfig" and len(body) >= 108:
            def fee(o):
                epoch, maximum = struct.unpack_from("<QQ", body, o)
                return {"epoch": epoch, "maximumFee": str(maximum),
                        "transferFeeBasisPoints": struct.unpack_from("<H", body, o + 16)[0]}
            state = {"transferFeeConfigAuthority": pubkey(body),
                     "withdrawWithheldAuthority": pubkey(body, 32),
                     "olderTransferFee": fee(72), "newerTransferFee": fee(90)}
        extensions.append({"extension": name, "state": state})
        off += 4 + length
    return extensions


def parse_largest(result: dict, supply: float | None) -> list:
    out = []
    for row in (result or {}).get("value") or []:
        amount = row.get("uiAmount")
        if amount is None and row.get("amount") is not None and row.get("decimals") is not None:
            amount = int(row["amount"]) / (10 ** row["decimals"])
        if row.get("address") and amount is not None:
            out.append({"address": row["address"], "amount": amount,
                        "pct_supply": (amount / supply * 100.0) if supply else None})
    return out


def fetch_largest_accounts(address: str, supply: float | None, *,
                           cache: DiskCache | None = None) -> tuple[list, list]:
    """(largest_accounts, warnings) from ``getTokenLargestAccounts`` alone.

    Split out for batch callers: on the public endpoint this method
    rate-limits far sooner than ``getAccountInfo`` (observed 2026-12-11),
    so a batch run can fetch every mint first and attempt concentration
    last, instead of losing mint coverage to a concentration 429.
    Unlike ``fetch_onchain`` this RAISES :class:`RateLimited` so the
    caller can stop the whole provider phase cleanly; other API faults
    come back as a warning with an empty list.
    """
    warnings: list[str] = []
    rpc = _Rpc(cache, warnings)
    try:
        largest = rpc.call("getTokenLargestAccounts",
                           [address, {"commitment": "confirmed"}]) or {}
    except RateLimited:
        raise
    except (HttpError, TransportError) as exc:
        warnings.append(f"getTokenLargestAccounts failed ({exc}); concentration unverified.")
        return [], warnings
    accounts = parse_largest(largest, supply)
    if not accounts:
        warnings.append("getTokenLargestAccounts returned no accounts.")
    return accounts, warnings


def fetch_onchain(address: str, *, cache: DiskCache | None = None,
                  include_largest: bool = True) -> dict:
    """{'onchain': {...schema...}, 'sources': {...}, 'warnings': [...]}

    ``include_largest=False`` fetches the mint only, no
    ``getTokenLargestAccounts`` request (see ``fetch_largest_accounts``);
    the omission is recorded in ``warnings``.
    """
    warnings: list[str] = []
    onchain = _empty()
    rpc = _Rpc(cache, warnings)

    def done():
        return {"onchain": onchain, "warnings": warnings,
                "sources": {"onchain": {"label": f"Solana JSON-RPC ({rpc.used})",
                                        "fetched_at": _iso(rpc.fetched)}}}
    try:
        result = rpc.call("getAccountInfo",
                          [address, {"encoding": "jsonParsed", "commitment": "confirmed"}])
    except RateLimited:
        warnings.append("Solana RPC: HTTP 429 rate limit - hard stop, no endpoint "
                        "hopping. Onchain checks are unverified this run.")
        return done()
    except (HttpError, TransportError) as exc:
        warnings.append(f"Solana RPC getAccountInfo failed ({exc}); onchain unverified.")
        return done()

    value = (result or {}).get("value")
    if not value:
        warnings.append("Solana RPC: account does not exist on mainnet-beta.")
        return done()
    owner = value.get("owner")
    onchain["program"] = {SPL_TOKEN: "spl-token", TOKEN_2022: "token-2022"}.get(owner)
    if onchain["program"] is None:
        warnings.append(f"Account owner {owner} is neither SPL Token nor Token-2022; "
                        "this may not be a mint address.")
        return done()

    data = value.get("data") or {}
    extensions: list = []
    if isinstance(data, dict) and (data.get("parsed") or {}).get("type") == "mint":
        extensions = parse_parsed_mint(data["parsed"].get("info") or {}, onchain)
    elif isinstance(data, (list, tuple)) and data:
        try:
            extensions = parse_raw_mint(base64.b64decode(data[0]), onchain["program"], onchain)
            warnings.append("RPC returned raw mint bytes; parsed locally (extension "
                            "bodies decoded only for delegate/fee/hook).")
        except (ValueError, struct.error) as exc:
            warnings.append(f"Raw mint parse failed ({exc}); authorities unverified.")
    else:
        warnings.append("RPC account data was not a parsed mint; authorities unverified.")

    epoch = None
    fee = next((e.get("state") or {} for e in extensions
                if e.get("extension") == "transferFeeConfig"), None)
    if fee and ((fee.get("olderTransferFee") or {}).get("transferFeeBasisPoints")
                != (fee.get("newerTransferFee") or {}).get("transferFeeBasisPoints")):
        try:
            epoch = (rpc.call("getEpochInfo", []) or {}).get("epoch")
        except RateLimited:
            warnings.append("Solana RPC 429 on getEpochInfo - stopped; fee rate unverified.")
            apply_extensions(onchain, extensions, None, warnings)
            return done()
        except (HttpError, TransportError):
            epoch = None
    apply_extensions(onchain, extensions, epoch, warnings)

    if not include_largest:
        warnings.append("getTokenLargestAccounts not requested this run; "
                        "holder concentration is unverified.")
        return done()
    try:
        largest = rpc.call("getTokenLargestAccounts",
                           [address, {"commitment": "confirmed"}]) or {}
        onchain["largest_accounts"] = parse_largest(largest, onchain["supply"])
        if not onchain["largest_accounts"]:
            warnings.append("getTokenLargestAccounts returned no accounts.")
    except RateLimited:
        warnings.append("Solana RPC: HTTP 429 on getTokenLargestAccounts - hard stop; "
                        "concentration unverified this run.")
    except (HttpError, TransportError) as exc:
        warnings.append(f"getTokenLargestAccounts failed ({exc}); concentration unverified.")
    return done()
