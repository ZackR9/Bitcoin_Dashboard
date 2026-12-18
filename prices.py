"""Cached live market data: quotes, FX, metal spot, crypto prices/stats,
names, search and market screens. Every fetcher fails soft (warning + None/{}),
and multi-symbol fetches run in parallel threads so a cold cache loads fast.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import requests
import streamlit as st
import yfinance as yf

from config import REFRESH_INTERVAL

COINGECKO = "https://api.coingecko.com/api/v3"
COINGECKO_PRICE_API = COINGECKO + "/simple/price"
COINGECKO_COIN_API = COINGECKO + "/coins/{id}"
GOLD_API = "https://api.gold-api.com/price/{symbol}"
# frankfurter.app 301s to a Cloudflare page; only the .dev domain serves JSON.
FRANKFURTER_API = "https://api.frankfurter.dev/v1/latest?base=USD&symbols=CAD"

CORE_COINS = ("bitcoin", "ethereum", "staked-ether")
# Futures contracts used only for day-change reference points (open/prev close)
# and history; gold-api.com stays the spot-price source.
METAL_FUTURES = {"XAU": "GC=F", "XAG": "SI=F"}
# Market overview tiles on the Watchlist page: (Yahoo symbol, label, unit).
MARKET_TILES = [
    ("^GSPTSE", "S&P/TSX", "pts"),
    ("^GSPC", "S&P 500", "pts"),
    ("^IXIC", "Nasdaq", "pts"),
    ("BTC-CAD", "Bitcoin", "CAD"),
    ("GC=F", "Gold", "USD/oz"),
    ("CAD=X", "USD → CAD", "rate"),
]
SCREENS = {
    "day_gainers": "Top gainers",
    "day_losers": "Top losers",
    "most_actives": "Most active",
}


def _fast_info_value(info, key):
    try:
        value = info[key]
        return None if value is None else float(value)
    except Exception:
        return None


def parallel(fn, items, workers=8):
    """[(item, result, error)] for fn over items, run in threads. Workers
    must not call st.* (no script context); callers report errors after."""
    items = list(items)
    if not items:
        return []

    def run(item):
        try:
            return item, fn(item), None
        except Exception as e:  # noqa: BLE001 - reported by the caller
            return item, None, e

    with ThreadPoolExecutor(max_workers=min(workers, len(items))) as pool:
        return list(pool.map(run, items))


RETRY_STATUSES = {429, 500, 502, 503, 504}


def short_error(e):
    """Compact fetch-error description for the UI (no URLs or addresses)."""
    if isinstance(e, requests.HTTPError) and e.response is not None:
        code = e.response.status_code
        return "rate-limited, HTTP 429" if code == 429 else f"HTTP {code}"
    if isinstance(e, requests.Timeout):
        return "timed out"
    if isinstance(e, requests.ConnectionError):
        return "connection failed"
    return str(e)[:120]


def _retry_wait(resp, attempt):
    """Seconds to wait before retrying resp, or None if the limit won't lift
    soon (then retrying only burns quota and stalls the page)."""
    retry_after = resp.headers.get("Retry-After")
    if retry_after:
        try:
            wait = float(retry_after)
            return wait if wait <= 8 else None
        except ValueError:
            pass
    if resp.headers.get("x-ratelimit-remaining") == "0":
        try:
            # Units vary by API (ms, s, epoch s); past 10,000 it's minutes away in any.
            if float(resp.headers.get("x-ratelimit-reset", 0)) > 10_000:
                return None
        except ValueError:
            pass
    return 2 ** attempt


def get_json(url, params=None, payload=None, timeout=10, attempts=4):
    """GET url (or POST payload as JSON) and return the JSON response, retrying
    rate limits (429) and transient 5xx/connection errors with backoff (1s, 2s,
    4s; honours a short Retry-After). Fails fast when the limit resets minutes
    from now."""
    for attempt in range(attempts):
        last = attempt == attempts - 1
        try:
            if payload is None:
                resp = requests.get(url, params=params, timeout=timeout)
            else:
                resp = requests.post(url, params=params, json=payload, timeout=timeout)
        except (requests.ConnectionError, requests.Timeout):
            if last:
                raise
            time.sleep(2 ** attempt)
            continue
        if resp.status_code in RETRY_STATUSES and not last:
            wait = _retry_wait(resp, attempt)
            if wait is not None:
                time.sleep(wait)
                continue
        resp.raise_for_status()
        return resp.json()


@st.cache_data(ttl=REFRESH_INTERVAL, show_spinner=False)
def market_data_time():
    """When the current batch of cached market data was fetched (expires
    together with the price caches, so it tracks their age)."""
    return datetime.now()


# --- Crypto (CoinGecko) ---
@st.cache_data(ttl=REFRESH_INTERVAL, show_spinner=False)
def get_crypto_prices(ids=CORE_COINS):
    """{coin_id: {'cad': .., 'usd': .., 'cad_24h_change': ..}} or None.

    ids must be a tuple (hashable for the cache)."""
    try:
        resp = requests.get(
            COINGECKO_PRICE_API,
            params={
                "ids": ",".join(ids),
                "vs_currencies": "cad,usd",
                "include_24hr_change": "true",
            },
            timeout=10,
        )
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        st.warning(f"Could not fetch crypto prices: {short_error(e)}")
        return None


@st.cache_data(ttl=REFRESH_INTERVAL, show_spinner=False)
def get_crypto_markets(ids):
    """{coin_id: {symbol, name, price_cad, chg_24h, chg_7d, chg_30d, chg_1y,
    ath_cad, from_ath_pct, market_cap_cad, rank}} for a tuple of CoinGecko ids
    (one request); {} on failure."""
    if not ids:
        return {}
    try:
        resp = requests.get(
            COINGECKO + "/coins/markets",
            params={
                "vs_currency": "cad", "ids": ",".join(ids),
                "price_change_percentage": "24h,7d,30d,1y", "sparkline": "false",
            },
            timeout=10,
        )
        resp.raise_for_status()
        return {
            c["id"]: {
                "symbol": (c.get("symbol") or "").upper(),
                "name": c.get("name"),
                "price_cad": c.get("current_price"),
                "chg_24h": c.get("price_change_percentage_24h_in_currency"),
                "chg_7d": c.get("price_change_percentage_7d_in_currency"),
                "chg_30d": c.get("price_change_percentage_30d_in_currency"),
                "chg_1y": c.get("price_change_percentage_1y_in_currency"),
                "ath_cad": c.get("ath"),
                "from_ath_pct": c.get("ath_change_percentage"),
                "market_cap_cad": c.get("market_cap"),
                "rank": c.get("market_cap_rank"),
            }
            for c in resp.json()
        }
    except Exception as e:
        st.warning(f"Could not fetch crypto market stats: {short_error(e)}")
        return {}


@st.cache_data(ttl=1800, show_spinner=False)
def get_trending_coins():
    """CoinGecko's trending search list: [{id, symbol, name, rank, chg_24h}]."""
    try:
        resp = requests.get(COINGECKO + "/search/trending", timeout=10)
        resp.raise_for_status()
        out = []
        for c in resp.json().get("coins", []):
            item = c.get("item") or {}
            change = ((item.get("data") or {}).get("price_change_percentage_24h") or {}).get("cad")
            out.append({
                "id": item.get("id"), "symbol": (item.get("symbol") or "").upper(),
                "name": item.get("name"), "rank": item.get("market_cap_rank"), "chg_24h": change,
            })
        return out
    except Exception as e:
        st.warning(f"Could not fetch trending coins: {short_error(e)}")
        return []


@st.cache_data(ttl=REFRESH_INTERVAL, show_spinner=False)
def get_coin_info(coin_id):
    """Subset of CoinGecko coin metadata for the investment detail view; {} on failure."""
    try:
        resp = requests.get(
            COINGECKO_COIN_API.format(id=coin_id),
            params={
                "localization": "false", "tickers": "false",
                "community_data": "false", "developer_data": "false",
                "sparkline": "false",
            },
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        md = data.get("market_data") or {}
        return {
            "name": data.get("name"),
            "symbol": (data.get("symbol") or "").upper(),
            "rank": data.get("market_cap_rank"),
            "description": (data.get("description") or {}).get("en", ""),
            "market_cap_cad": (md.get("market_cap") or {}).get("cad"),
            "ath_cad": (md.get("ath") or {}).get("cad"),
            "change_7d_pct": md.get("price_change_percentage_7d"),
            "change_30d_pct": md.get("price_change_percentage_30d"),
            "change_1y_pct": md.get("price_change_percentage_1y"),
        }
    except Exception as e:
        st.warning(f"Could not fetch coin info for {coin_id}: {short_error(e)}")
        return {}


# --- FX (Frankfurter, ECB rates) ---
@st.cache_data(ttl=REFRESH_INTERVAL, show_spinner=False)
def get_usd_cad():
    try:
        resp = requests.get(FRANKFURTER_API, timeout=10)
        resp.raise_for_status()
        return resp.json()["rates"]["CAD"]
    except Exception as e:
        st.warning(f"Could not fetch USD/CAD rate: {short_error(e)}")
        return None


# --- Metals spot (gold-api.com, USD/oz) ---
@st.cache_data(ttl=REFRESH_INTERVAL, show_spinner=False)
def get_metal_spot_usd(symbol):
    """symbol: 'XAU' (gold) or 'XAG' (silver). USD per troy ounce, or None."""
    try:
        resp = requests.get(GOLD_API.format(symbol=symbol), timeout=10)
        resp.raise_for_status()
        return resp.json()["price"]
    except Exception as e:
        st.warning(f"Could not fetch {symbol} spot price: {short_error(e)}")
        return None


@st.cache_data(ttl=REFRESH_INTERVAL, show_spinner=False)
def get_metal_futures_refs(symbol):
    """last/open/previous_close (USD) of the metal's futures contract, used only
    to compute day/overnight percent changes; {} on failure."""
    future = METAL_FUTURES.get(symbol)
    if not future:
        return {}
    quote = get_stock_quotes((future,)).get(future) or {}
    return {
        "last": quote.get("price"),
        "open": quote.get("open"),
        "previous_close": quote.get("previous_close"),
    }


# --- Stocks/ETFs (Yahoo Finance) ---
def _quote(symbol):
    info = yf.Ticker(symbol).fast_info
    return {
        "price": float(info["last_price"]),
        "currency": info["currency"],
        "open": _fast_info_value(info, "open"),
        "previous_close": _fast_info_value(info, "previous_close"),
    }


@st.cache_data(ttl=REFRESH_INTERVAL, show_spinner=False)
def get_stock_quotes(symbols):
    """symbols: tuple of Yahoo symbols. Returns
    {symbol: {'price', 'currency', 'open', 'previous_close'}} in the listing
    currency; symbols that fail to resolve are omitted (warned individually)."""
    quotes = {}
    for symbol, quote, error in parallel(_quote, symbols):
        if error is not None:
            st.warning(f"Could not fetch quote for {symbol}: {error}")
        else:
            quotes[symbol] = quote
    return quotes


_INFO_KEYS = [
    "longName", "shortName", "quoteType", "sector", "industry", "currency",
    "marketCap", "trailingPE", "dividendYield", "fiftyTwoWeekLow",
    "fiftyTwoWeekHigh", "category", "fundFamily", "longBusinessSummary",
    "exchange", "website",
    # Funds have no market cap; Yahoo reports their size and fee instead.
    "totalAssets", "netExpenseRatio",
]


@st.cache_data(ttl=REFRESH_INTERVAL, show_spinner=False)
def get_stock_info(symbol):
    """Subset of Yahoo's .info for the investment detail view; {} on failure."""
    try:
        info = yf.Ticker(symbol).info or {}
    except Exception as e:
        st.warning(f"Could not fetch info for {symbol}: {short_error(e)}")
        return {}
    return {k: info.get(k) for k in _INFO_KEYS if info.get(k) is not None}


@st.cache_data(ttl=43200, show_spinner=False)
def get_stock_profiles(symbols):
    """{symbol: {'name', 'type', 'sector'}} for display (fetched in parallel,
    cached 12h). Names are cosmetic, so failures are silent."""
    def fetch(symbol):
        info = yf.Ticker(symbol).info or {}
        return {
            # longName is properly cased ("Vanguard Balanced ETF Portfolio");
            # shortName is often truncated capitals.
            "name": info.get("longName") or info.get("shortName"),
            "type": info.get("quoteType"),
            "sector": info.get("sector") or info.get("category"),
        }
    return {s: p for s, p, err in parallel(fetch, symbols) if err is None and p}


# --- Search & screens ---
@st.cache_data(ttl=3600, show_spinner=False)
def search(query):
    """{'securities': [{symbol, name, type, exchange}], 'crypto': [{id, symbol,
    name, rank}]} for a free-text query (Yahoo + CoinGecko)."""
    out = {"securities": [], "crypto": []}
    query = (query or "").strip()
    if not query:
        return out
    try:
        found = yf.Search(query, max_results=10, news_count=0, lists_count=0, recommended=0)
        for q in found.quotes:
            if not q.get("symbol") or q.get("quoteType") not in ("EQUITY", "ETF", "MUTUALFUND", "INDEX", "FUTURE", "CURRENCY"):
                continue
            out["securities"].append({
                "symbol": q["symbol"],
                "name": q.get("longname") or q.get("shortname") or q["symbol"],
                "type": q.get("quoteType", "").title().replace("Mutualfund", "Fund").replace("Etf", "ETF"),
                "exchange": q.get("exchDisp") or q.get("exchange"),
            })
    except Exception as e:
        st.warning(f"Stock search failed: {short_error(e)}")
    try:
        resp = requests.get(COINGECKO + "/search", params={"query": query}, timeout=10)
        resp.raise_for_status()
        coins = resp.json().get("coins", [])
        # Ranked coins first (by rank): pushes unranked tokens and wrapped
        # stock tokens below the real thing. sorted() is stable within groups.
        coins = sorted(coins, key=lambda c: (c.get("market_cap_rank") is None, c.get("market_cap_rank") or 0))
        for c in coins[:6]:
            out["crypto"].append({
                "id": c["id"], "symbol": (c.get("symbol") or "").upper(),
                "name": c.get("name"), "rank": c.get("market_cap_rank"),
            })
    except Exception as e:
        st.warning(f"Crypto search failed: {short_error(e)}")
    return out


@st.cache_data(ttl=900, show_spinner=False)
def get_screen(name, count=15):
    """Yahoo predefined screen (US market): [{symbol, name, price, currency,
    change_pct, market_cap, volume}]; [] on failure."""
    try:
        result = yf.screen(name, count=count) or {}
    except Exception as e:
        st.warning(f"Could not load the '{SCREENS.get(name, name)}' screen: {short_error(e)}")
        return []
    return [
        {
            "symbol": q.get("symbol"),
            "name": q.get("shortName") or q.get("longName") or q.get("symbol"),
            "price": q.get("regularMarketPrice"),
            "currency": q.get("currency"),
            "change_pct": q.get("regularMarketChangePercent"),
            "market_cap": q.get("marketCap"),
            "volume": q.get("regularMarketVolume"),
        }
        for q in result.get("quotes", [])
        if q.get("symbol")
    ]
