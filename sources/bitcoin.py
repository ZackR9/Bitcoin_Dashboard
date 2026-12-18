import streamlit as st

from config import BALANCE_TTL
from prices import get_json, parallel, short_error
from sources import chain_cache

BLOCKSTREAM_API = "https://blockstream.info/api/address/{address}"


def _address_sats(address):
    stats = get_json(BLOCKSTREAM_API.format(address=address)).get("chain_stats", {})
    return stats.get("funded_txo_sum", 0) - stats.get("spent_txo_sum", 0)


@st.cache_data(ttl=BALANCE_TTL, show_spinner=False)
def get_balance(addresses):
    """(btc, complete, stale_since): confirmed balance summed across a tuple of
    addresses, fetched in parallel. A failed lookup falls back to that
    address's last good balance (stale_since = oldest such timestamp).
    complete is False if an address has neither, so the caller keeps the coin
    out of P&L instead of showing a fake loss; btc is None if nothing is known."""
    if not addresses:
        return None, True, None
    fresh, errors = {}, {}
    # A handful of workers: Blockstream rate-limits bursts (get_json retries).
    for address, sats, error in parallel(_address_sats, addresses, workers=6):
        if error is None:
            fresh[address] = sats
        else:
            errors[address] = error
    sats, stale_since = chain_cache.merge("btc", fresh, list(errors))
    missing = [a for a in errors if a not in sats]
    if missing:
        st.warning(
            f"Couldn't get the balance of {len(missing)} of {len(addresses)} Bitcoin addresses "
            f"from Blockstream ({short_error(errors[missing[0]])}). Bitcoin is left out of gains "
            "until it works; try Refresh now in a minute.", icon=":material/cloud_off:",
        )
    total = sum(sats.values()) / 1e8 if sats else None
    return total, not missing, stale_since
