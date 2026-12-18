# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A multi-page Streamlit dashboard aggregating one person's investments CAD-first: cash (Wealthsimple chequing), stocks/ETFs (Wealthsimple TFSA/FHSA), BTC/ETH (bought on Shakepay, held on Ledger), Lido-staked ETH (stETH), and physical gold/silver. Runs always-on in Docker; reached from the phone via Tailscale. There is no test suite, linter, or package config.

## Commands

```bash
pip install -r requirements.txt
streamlit run app.py            # local; data files in repo root
docker compose up -d --build    # production; data files in ./data (DATA_DIR=/data)
py import_exports.py FILES...   # stdlib-only importer into ./data (Python here is the `py` launcher, no pandas)
```

Smoke-test pages inside the container with `streamlit.testing.v1.AppTest` via `docker exec -i -w /app investing-dashboard python -` (prefix `MSYS_NO_PATHCONV=1` from Git Bash). Production copies the code at build time (rebuild to pick up changes); a dev container with the repo bind-mounted doesn't see file changes on Windows, so restart it after editing modules.

## Layout

- [app.py](app.py) — entry point only: page config, global CSS, `st.navigation` in three sections (Portfolio: Overview/Holdings/History/Plan & rebalance/Tax + hidden Asset details at `url_path="asset"`; Markets: Watchlist/Explore; Data: Manage data), `ui.sidebar_status`.
- `views/` — one script per page, all UI:
  - [dashboard.py](views/dashboard.py) — Overview: KPI cards with sparklines, performance chart (Balance/Earnings × period, from `performance.timeline`), allocation (donut by class / ranked bars by holding or account), today's movers, top ideas.
  - [holdings.py](views/holdings.py) — positions per asset class with trend columns; row select → `ui.open_asset(id)`.
  - [history.py](views/history.py) — every buy/sell from `activity.transactions`: period/type/class/search filters, bought/sold/net/rewards totals (type filter excluded), monthly `ui.flow_bars` (buys above zero, sales below, grouped by side so they never net out), same-day combine toggle, CSV download, row select → asset.
  - [plan.py](views/plan.py) — target allocation inputs (saved to `state["targets"]`), drift chart/table, contribution splitter, idea cards.
  - [tax.py](views/tax.py) — capital-property summary + per-asset ACB + buy ledger.
  - [investment.py](views/investment.py) — Asset details (hidden page; `?asset=` deep-links): price chart with average-cost line, trend stats, about info, position, tax notes, and the "Record a buy" form (appends to the transactions ledger AND updates the class's source of truth: stocks → holdings CSV, metals → purchases CSV, crypto → `crypto_adjustments`).
  - [watchlist.py](views/watchlist.py) — market tiles + watched tickers (optionally with holdings) + add/remove.
  - [explore.py](views/explore.py) — Yahoo/CoinGecko search, market-mover tabs (lazy: only the open tab fetches), preview in an `st.dialog` opened only on a *new* row selection (`explore_seen` in session state).
  - [data.py](views/data.py) — Manage data tabs: one multi-file "Import exports" uploader (type detected by header), cash breakdown + manual "other cash", editable holdings/metals/adjustments/ledger tables, settings.
- [assets.py](assets.py) — the core model: builds one record per investment across all classes (id, symbol, name, quantity, cost_cad, price_cad, value_cad, change_day_pct/cad, history_symbol, watch_only, extra). Every view consumes it; `held()`, `by_account()`, `to_classes()` (feeds `portfolio.summarize`).
- [performance.py](performance.py) — daily portfolio history replayed from the exports/Shakepay/metals log against `history.get_daily_closes` (one batched yfinance download); `timeline()`, `period_summary()` (Modified Dietz), per-asset `asset_trends()` (1W–1Y changes, 52-week high, sparkline).
- [activity.py](activity.py) — one transaction table across sources (WS Trade BUY/SELL + splits, Shakepay Buy/Sell/Reward/Send→Transfer, metals log, ledger rows no source already has: same symbol, qty ±1%, ±7 days). Cached on file mtimes; names/asset ids resolved from the asset list afterwards. `combine_same_day` keeps undated rows apart and leaves a combined amount blank if any part is unknown.
- [planner.py](planner.py) — target drift, contribution split, and the rules-based `ideas()` (thresholds at the top). Wording stays non-advisory.
- [store.py](store.py) — persistence for user-entered state under DATA_DIR: `state.json` (cash, watchlist, crypto_adjustments, closed_cash_accounts, targets) and `transactions.csv` (buy ledger). Atomic writes with `.bak` backups.
- [config.py](config.py) — loads `config.json` (addresses, refresh interval, path overrides) from `DATA_DIR` (env var, default `.`); all data file paths resolve relative to DATA_DIR with defaults, so the app runs with no config at all (on-chain balances disabled). Maps the legacy `data_sources` shape. Exposes `REFRESH_INTERVAL` (the `st.cache_data` ttl for prices) and `BALANCE_TTL` (≥15 min, on-chain balances).
- [prices.py](prices.py) — cached fetchers: CoinGecko (prices, `/coins/markets` stats, coin info, search, trending), yfinance quotes (`fast_info`, fetched in parallel), `.info` subsets and 12h-cached profiles (names), search and screeners, gold-api.com metal spot with GC=F/SI=F as day-change reference, Frankfurter USD→CAD (only `api.frankfurter.dev` works). Shared helpers: `parallel()` (threads; workers must not call `st.*`), `get_json()` (GET/POST with retry on 429/5xx, fails fast when the limit resets minutes away), `short_error()` (UI-safe error text, no URLs).
- [history.py](history.py) — cached history for charts: yfinance for stocks/futures (listing currency, split-unadjusted), CoinGecko market_chart for crypto ≤1Y and Yahoo `BTC-CAD`-style pairs beyond (CoinGecko's keyless API rejects >365 days). `PERIODS` = 1D…Max; `get_daily_closes()` for performance.
- [portfolio.py](portfolio.py) — totals/P&L/allocation; accepts per-asset entries (allocation groups by class name). Entries with unknown cost basis (`cost_cad=None`, e.g. a failed fetch) are valued but excluded from P&L; cash passes `cost_cad == value_cad`.
- [ui.py](ui.py) — formatting (`cad`, `cad_signed`, `sign_pct`, …), the fixed asset-class palette (validated for colour-blind separation, light + dark), meaning tones (`sign_tone`, `tinted`/`gain_text` for markdown, `style_table` for dataframes, `freshness_tone` for export age), Altair chart builders (`donut`, `history_chart`, `price_chart`, `target_bars`, `ranked_bars`, `flow_bars`), `legend_table`, `table_height`, `open_asset`, `sidebar_status`.
- [import_exports.py](import_exports.py) — CLI equivalent of the in-app importer; stdlib only.
- `sources/` — one module per data source: `bitcoin.py` (Blockstream, parallel per address), `ethereum.py` (ETH + stETH for all addresses in ONE Blockscout JSON-RPC batch; keyless tier = 10 requests/hour; stETH rebases so balance includes staking rewards), `chain_cache.py` (last good balance per address in `chain_cache.json`; failed lookups fall back to it and set `stale_since`; an address with neither sets `fetch_failed`), `shakepay.py` (cost basis from Buy rows, coins still on Shakepay = credited − debited, withdrawal addresses from Send rows; cached on file mtime), `wealthsimple.py` (holdings/cash CSV load/save + archive/rebuild wrappers), `metals.py` (purchase log load/save/aggregate, flags rows missing cost).
  - [ws_export.py](sources/ws_export.py) and [detect.py](sources/detect.py) are **stdlib-only** (shared with the CLI — never import pandas/streamlit there). `ws_export.merge()` unions all archived WS exports, matching rows by content (account, sub-type, symbol, qty, amount) within ±7 days because old exports date trades by settlement (`transaction_date`) and new ones by trade (`effective_date`). US vs TSX symbol = whether the trade description has "FX Rate" (→ `.TO` otherwise); `stocks.symbol_overrides` in config.json for exceptions. Cash per account = sum of all `net_cash_amount`; accounts absent from the newest export are stale.

## Data files (all under DATA_DIR, gitignored)

See [README.md](README.md) for full shapes: `config.json` (only warns if missing), `state.json` + `transactions.csv` (app-maintained via store.py), `exports/wealthsimple/*.csv` (raw WS exports — the source of truth for stocks + cash, never delete), derived `ws_holdings.csv` + `ws_cash.csv`, `shakepay.csv`, `metals_purchases.csv`, `chain_cache.json` (disposable). Every writer except the cache backs up the previous file as `.bak` first. The user wants `data/` self-contained so downloaded originals can always be deleted after import.

## Data-flow caveats

- On-chain balances (Blockstream/Blockscout) and Shakepay cost basis are independent sources joined by arithmetic only. Tracked addresses = config `btc_addresses`/`eth_address` ∪ Shakepay Send addresses (Ledger rotates receive addresses). Coins still on Shakepay are added automatically. `crypto_adjustments` in state.json layers manual quantity/cost deltas on top (bought elsewhere, or other coins entirely — keyed by CoinGecko id).
- Holdings/cash are rebuilt from the export archive on every import, overwriting hand edits to `ws_holdings.csv`. `state.cash_cad` now means "other cash not in the exports".
- "Record a buy" writes the ledger row AND the class source of truth; deleting a ledger row later does not undo the holdings update.
- ETH and stETH are one asset row (`crypto:ethereum`) because the Shakepay cost basis can't be split; the stETH breakdown lives in `extra`.

## Known limitation

BTC balance sums known addresses only; coins on an address no Shakepay send points to (change, wallet-to-wallet moves) are missed unless listed in `btc_addresses`. Full xpub/zpub derivation remains future work per README.

## Conventions

- Sections delimited by `# --- Name ---` comments.
- External calls fail soft: catch, `st.warning`/`st.error` (with `short_error(e)` for network errors), substitute zero/`None` so the page always renders.
- Every network fetcher is wrapped in `@st.cache_data(ttl=REFRESH_INTERVAL)` (balances: `BALANCE_TTL`); cache args must stay hashable (address/symbol/id lists are passed as tuples). Each AppTest run and container restart starts with a cold cache — mind Blockscout's 10 requests/hour when testing.
- All money displayed CAD-first (Canadian tax context); USD is informational. History charts for stocks/futures are in listing currency (labeled).
- Charts: an asset class always wears its `ui` palette colour; 2px lines, ~10% area wash, crosshair tooltips, a figures table/labels beside every chart; no dual axes. Tables use `height=ui.table_height(n)` (no inner scrollbars); metric cards use `border=True, height="stretch"`.
- Text colour carries meaning only, always alongside a sign/word/icon: green gain/up/fine, red loss/down/dip (≤ `planner.DIP_FROM_HIGH` below the 52w high)/stale, blue under target (and a History buy), orange over target/attention (and a History sale), violet watchlist; within ±0.05 stays uncoloured. Markdown and metric values use `ui.gain_text`/`ui.tinted`; tables use `ui.style_table` (a `money=` column must have no `column_config` format, which would override the Styler's); target drift uses `planner.drift_tone`, idea cards `planner.TAGS` badges. The light/dark `*TextColor` values in `.streamlit/config.toml` and `ui._TONE_HEX` must match. Never colour by series.
- Escape `$` (`ui.md_escape`, or `tinted`/`gain_text`) in any markdown string that can hold two amounts: Streamlit renders the text between two `$` as LaTeX.
- Ideas/recommendations are rules-based prompts with a "not financial advice" caption — never phrase them as advice.
- Tax page covers capital property only (crypto + metals); TFSA/FHSA gains are tax-sheltered and excluded.
- Views are `st.Page` scripts, not functions — they run top to bottom and import the root modules directly.
- `TZ=America/Toronto` in docker-compose so `date.today()` is the user's day.
