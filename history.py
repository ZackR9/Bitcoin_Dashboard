"""Cached price history.

- get_stock_history / get_crypto_history: one asset's chart series (ts, price).
  Stocks/futures come from yfinance in the listing currency; crypto from
  CoinGecko in CAD, or Yahoo's <SYM>-CAD pair beyond the 365 days CoinGecko's
  free API serves.
- get_daily_closes: one batched download of daily closes for many symbols,
  used to value the portfolio over time and for per-asset trend stats.
"""

from datetime import date

import pandas as pd
import requests
import streamlit as st
import yfinance as yf

from config import REFRESH_INTERVAL
from prices import short_error

COINGECKO_CHART_API = "https://api.coingecko.com/api/v3/coins/{id}/market_chart"
# CoinGecko's free (keyless) API rejects ranges past 365 days.
COINGECKO_MAX_DAYS = 365
# Daily closes only change once a day; an hour keeps the latest close fresh enough.
DAILY_TTL = max(REFRESH_INTERVAL, 3600)

# period key -> yfinance (period, interval) and CoinGecko days ("ytd" computed).
PERIODS = {
    "1D": {"yf": ("1d", "5m"), "days": "1"},
    "1W": {"yf": ("5d", "30m"), "days": "7"},
    "1M": {"yf": ("1mo", "1d"), "days": "30"},
    "3M": {"yf": ("3mo", "1d"), "days": "90"},
    "YTD": {"yf": ("ytd", "1d"), "days": "ytd"},
    "1Y": {"yf": ("1y", "1d"), "days": "365"},
    "5Y": {"yf": ("5y", "1wk"), "days": None},
    "Max": {"yf": ("max", "1wk"), "days": None},
}


@st.cache_data(ttl=REFRESH_INTERVAL, show_spinner=False)
def get_stock_history(symbol, period_key):
    try:
        period, interval = PERIODS[period_key]["yf"]
        df = yf.Ticker(symbol).history(period=period, interval=interval, auto_adjust=False)
        if df is None or df.empty:
            return None
        df = df.reset_index()
        ts = pd.to_datetime(df[df.columns[0]])
        if getattr(ts.dt, "tz", None) is not None:
            ts = ts.dt.tz_localize(None)
        return pd.DataFrame({"ts": ts, "price": df["Close"]}).dropna()
    except Exception as e:
        st.warning(f"Could not fetch history for {symbol}: {short_error(e)}")
        return None


@st.cache_data(ttl=REFRESH_INTERVAL, show_spinner=False)
def get_crypto_history(coin_id, period_key, yahoo_symbol=None):
    """CAD price series. Periods past CoinGecko's free 365-day window use the
    Yahoo pair (e.g. BTC-CAD) when known, else fall back to the last 365 days."""
    days = PERIODS[period_key]["days"]
    if days is None:
        if yahoo_symbol:
            hist = get_stock_history(yahoo_symbol, period_key)
            if hist is not None and not hist.empty:
                return hist
        days = str(COINGECKO_MAX_DAYS)
    elif days == "ytd":
        days = str(max((date.today() - date(date.today().year, 1, 1)).days, 1))
    try:
        resp = requests.get(
            COINGECKO_CHART_API.format(id=coin_id),
            params={"vs_currency": "cad", "days": days},
            timeout=15,
        )
        resp.raise_for_status()
        points = resp.json().get("prices", [])
        if not points:
            return None
        return pd.DataFrame({
            "ts": pd.to_datetime([p[0] for p in points], unit="ms"),
            "price": [p[1] for p in points],
        })
    except Exception as e:
        st.warning(f"Could not fetch history for {coin_id}: {short_error(e)}")
        return None


def _unsplit(close, splits):
    """Undo Yahoo's split adjustment so each day's close is the price that
    actually traded then (matching the share count held that day). splits
    holds the ratio on split days and 0 elsewhere."""
    ratios = splits.reindex(index=close.index, columns=close.columns).fillna(0.0)
    ratios = ratios.where(ratios > 0, 1.0)
    # Product of every split strictly after each day.
    after = ratios.iloc[::-1].cumprod().iloc[::-1].shift(-1).fillna(1.0)
    return close * after


@st.cache_data(ttl=DAILY_TTL, show_spinner=False)
def get_daily_closes(symbols, start):
    """Daily closes in each symbol's listing currency, one column per symbol
    (symbols with no data are dropped), indexed by calendar date from start
    (ISO string). Dividend-unadjusted and split-unadjusted. One batched
    download; empty DataFrame on failure."""
    if not symbols:
        return pd.DataFrame()
    try:
        raw = yf.download(
            list(symbols), start=start, interval="1d", auto_adjust=False,
            actions=True, progress=False, threads=True, group_by="column",
        )
    except Exception as e:
        st.warning(f"Could not fetch price history: {short_error(e)}")
        return pd.DataFrame()
    if raw is None or raw.empty:
        return pd.DataFrame()
    fields = raw.columns.get_level_values(0) if isinstance(raw.columns, pd.MultiIndex) else raw.columns

    def field(name):
        f = raw[name]
        return f.to_frame(symbols[0]) if isinstance(f, pd.Series) else f

    close = field("Close")
    if "Stock Splits" in fields:
        close = _unsplit(close, field("Stock Splits"))
    close.index = pd.to_datetime(close.index)
    if close.index.tz is not None:
        close.index = close.index.tz_localize(None)
    close.index = close.index.normalize()
    close = close[~close.index.duplicated(keep="last")]
    return close.dropna(axis=1, how="all").sort_index()
