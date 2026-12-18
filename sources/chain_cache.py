"""Last known good on-chain balances, in DATA_DIR/chain_cache.json.

Free explorers throttle (Blockscout's keyless tier allows ~10 requests per
window) or go down. A failed lookup then falls back to that address's last
successful balance instead of dropping the coins from the portfolio. Balances
only change when coins move, so a recent value is almost always right; the UI
says when one is used. Safe to delete: it refills on the next lookup.
"""

import json
import os
import threading
from datetime import datetime

from config import DATA_DIR

PATH = os.path.join(DATA_DIR, "chain_cache.json")
_lock = threading.Lock()


def _read():
    try:
        with open(PATH) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def merge(chain, fresh, failed):
    """Save this round's fresh lookups and fill failed ones from the cache.

    chain: a section name ('btc', 'eth', 'steth'). fresh: {address: value}
    that succeeded now. failed: addresses whose lookup failed.
    Returns (values, stale_since): values maps every address that has a fresh
    or cached value; stale_since is the oldest cached timestamp used (ISO),
    or None when no cached value was needed."""
    with _lock:
        data = _read()
        section = data.setdefault(chain, {})
        now = datetime.now().isoformat(timespec="seconds")
        for address, value in fresh.items():
            section[address] = {"value": value, "at": now}
        values, stale = dict(fresh), []
        for address in failed:
            hit = section.get(address)
            if hit:
                values[address] = hit["value"]
                stale.append(hit["at"])
        if fresh:
            try:
                tmp = PATH + ".tmp"
                with open(tmp, "w") as f:
                    json.dump(data, f, indent=2)
                os.replace(tmp, PATH)
            except OSError:
                pass  # only a cache: failing to save it must not break the page
    return values, (min(stale) if stale else None)
