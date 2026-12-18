import streamlit as st

from config import BALANCE_TTL
from prices import get_json, short_error
from sources import chain_cache

# Blockscout's keyless tier allows 10 requests per hour, so every address's ETH
# and stETH balances come from ONE batched JSON-RPC request per refresh.
BLOCKSCOUT_RPC = "https://eth.blockscout.com/api/eth-rpc"
# Lido stETH is a rebasing ERC-20: balanceOf grows with staking rewards, so the
# token balance alone reflects accrued rewards. 18 decimals, like ETH.
STETH_CONTRACT = "0xae7ab96520DE3A18E5e111B5EaAb095312D7fE84"
BALANCE_OF = "0x70a08231"  # ERC-20 balanceOf(address) selector
BATCH_ADDRESSES = 25       # addresses per request (2 calls each)


def _batch(addresses):
    """({(kind, address): balance}, {(kind, address): error}) from one JSON-RPC
    batch: eth_getBalance plus stETH balanceOf for each address."""
    calls, keys = [], []
    for a in addresses:
        keys.append(("eth", a))
        calls.append({"method": "eth_getBalance", "params": [a, "latest"]})
        keys.append(("steth", a))
        calls.append({"method": "eth_call", "params": [
            {"to": STETH_CONTRACT, "data": BALANCE_OF + a.lower().removeprefix("0x").rjust(64, "0")}, "latest",
        ]})
    payload = [{"jsonrpc": "2.0", "id": i, **c} for i, c in enumerate(calls)]
    replies = get_json(BLOCKSCOUT_RPC, payload=payload, timeout=20)
    if not isinstance(replies, list):
        raise ValueError((replies or {}).get("message") or "unexpected Blockscout reply")
    by_id = {r.get("id"): r for r in replies}
    values, errors = {}, {}
    for i, key in enumerate(keys):
        reply = by_id.get(i) or {}
        try:
            values[key] = int(reply["result"], 16) / 1e18
        except (KeyError, TypeError, ValueError):
            errors[key] = ValueError((reply.get("error") or {}).get("message") or "no result")
    return values, errors


@st.cache_data(ttl=BALANCE_TTL, show_spinner=False)
def get_total_balances(addresses):
    """(eth, steth, complete, stale_since) summed over a tuple of addresses.
    A failed lookup falls back to the last good balance (stale_since = oldest
    such timestamp); complete is False if one has neither. Each total is None
    when nothing is known for it."""
    if not addresses:
        return None, None, True, None
    values, errors = {}, {}
    for start in range(0, len(addresses), BATCH_ADDRESSES):
        chunk = addresses[start:start + BATCH_ADDRESSES]
        try:
            v, e = _batch(chunk)
            values.update(v)
            errors.update(e)
        except Exception as e:  # noqa: BLE001 - whole request failed
            errors.update({(kind, a): e for a in chunk for kind in ("eth", "steth")})

    totals, stale, missing, first_error = {}, [], set(), None
    for kind in ("eth", "steth"):
        fresh = {a: v for (k, a), v in values.items() if k == kind}
        failed = {a: e for (k, a), e in errors.items() if k == kind}
        merged, since = chain_cache.merge(kind, fresh, list(failed))
        for address, error in failed.items():
            if address not in merged:
                missing.add(address)
                first_error = first_error or error
        if since:
            stale.append(since)
        totals[kind] = sum(merged.values()) if merged else None
    if missing:
        st.warning(
            f"Couldn't get the Ethereum balance of {len(missing)} of {len(addresses)} addresses "
            f"from Blockscout ({short_error(first_error)}). Ethereum is left out of gains until "
            "it works; try Refresh now later (the free API allows 10 lookups an hour).",
            icon=":material/cloud_off:",
        )
    return totals["eth"], totals["steth"], not missing, (min(stale) if stale else None)
