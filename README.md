# Portfolio Dashboard

Multi-page Streamlit app aggregating all investments, CAD-first: cash
(Wealthsimple chequing), stocks/ETFs (Wealthsimple TFSA/FHSA), BTC and ETH
(bought on Shakepay, held on Ledger), ETH staked via Lido (stETH), and physical
gold/silver.

Pages, in three sidebar sections:

**Portfolio**

- **Overview** — portfolio value, all-time earnings, net deposits and
  unrealized gain; a performance chart with a **Balance / Earnings** toggle
  (1M to All: value vs. net deposits, rebuilt day by day from your exports);
  allocation as a donut by asset class, or ranked bars by holding or account;
  today's biggest movers by dollar impact; and the top ideas.
- **Holdings** — every position grouped by asset class: quantity, price,
  today's change, value, weight, gain, distance from the 52-week high and a
  3-month trend. Click a row for its details.
- **History** — every buy and sell across all asset classes, newest first,
  from the Wealthsimple exports, the Shakepay export (plus rewards and
  transfers to your wallet, off by default), the metals log and recorded
  buys. Filter by period, type, class or text; totals bought/sold; a monthly
  bought-vs-sold chart by class; same-day trades combined (toggle); CSV
  download. Click a row for that asset.
- **Plan & rebalance** — set a target split between asset classes, see the
  drift, split a contribution so it closes the gaps, and get rules-based
  ideas (dips, run-ups, off-target classes). Ideas are prompts, not advice.
- **Tax** — capital-property summary (crypto + metals), per-asset ACB/gain, and
  the buy ledger. TFSA/FHSA holdings are tax-sheltered and excluded.
- **Asset details** (opened from any table) — price chart (1D to Max) with
  your average cost, trend stats, about info, your position, tax notes, and
  **Record a buy**: time-stamps date/price/quantity into the transactions
  ledger (your tax record) *and* updates holdings.

**Markets**

- **Watchlist** — market tiles (TSX, S&P 500, Nasdaq, Bitcoin, gold, USD/CAD)
  and the tickers you watch (optionally with your holdings): today, 1W, 1M,
  YTD, 1Y, distance from the 52-week high and a 3-month trend.
- **Explore** — search any stock, ETF, fund or coin, browse top gainers,
  losers, most active and trending crypto, preview one, add it to the
  watchlist.

**Data**

- **Manage data** — everything editable from any device: one uploader for all
  exports, cash, holdings, crypto adjustments, metal purchases, buy ledger,
  settings.

Light/dark theme follows the device (colours in `.streamlit/config.toml`).

Text colour always means the same thing, and a sign, word or icon says it too:

| Colour | Meaning |
|---|---|
| Green | a gain or rise; a class within 2 pts of target; an export under 2 weeks old; a crypto reward in History |
| Red | a loss or fall; a holding 10%+ below its 52-week high (a dip); an export over 30 days old |
| Blue | a class under its target, i.e. where new money goes; a buy in History |
| Orange | a class over its target; an export 2–4 weeks old; a data warning; a sale in History |
| Violet | the watchlist |

Moves that round to zero (±0.05) stay uncoloured. Asset classes keep their own
chart colours everywhere (blue stocks, orange crypto, teal cash, gold metals).

## Running

### Docker (recommended — always on)

```bash
mkdir -p data          # then put config.json + CSVs in data/ (see below)
docker compose up -d --build
```

Open <http://localhost:8501>. `restart: unless-stopped` plus Docker Desktop's
**Settings → General → "Start Docker Desktop when you sign in"** makes the
dashboard come back automatically after every reboot.

All user data lives in `./data` (mounted at `/data` in the container), so the
image itself contains no personal information and edits persist across
rebuilds. The container runs on `America/Toronto` time (`TZ` in
`docker-compose.yml`) so "today" (buy dates, tax year, history) is your day.

### Local (development)

```bash
pip install -r requirements.txt
streamlit run app.py
```

Without a `DATA_DIR` env var, data files are looked up in the repo root.

## Updating your data

1. Download fresh exports:
   - **Wealthsimple** → Activity → Export (any date range; a year-to-date
     export is fine, older ones stay archived).
   - **Shakepay** → crypto transactions export (always full history).
2. Import them, either way:
   - **App:** Manage Data → *Import exports* (works from the phone), or
   - **PC:** `py import_exports.py %USERPROFILE%\Downloads\*.csv`
     (standard library only; unrelated CSVs are skipped).
3. Delete the downloads. Everything the app needs is now under `data/`.

Holdings and cash are rebuilt from **all** archived Wealthsimple exports:
overlapping exports are matched row by row (older exports date trades by
settlement day, newer ones by trade day), so never delete
`data/exports/wealthsimple/`. Bitcoin/Ethereum addresses, coins still on
Shakepay and crypto cost basis all come from the Shakepay export. Only
metals and "other cash" are entered by hand.

**Why exports instead of a live connection?** Neither service offers a
personal API. Wealthsimple's only route is its private app API: unofficial,
needs your password and 2FA, grants trading access, and breaks without
notice. Shakepay has none. An export takes a minute and keeps credentials
out of the app; everything else (prices, FX, on-chain balances, history,
names, market data) is fetched live.

## Phone access (Tailscale)

1. Install [Tailscale](https://tailscale.com/download) on the PC and on your
   phone, sign both into the same tailnet.
2. On the phone, open `http://<pc-tailscale-name>:8501` (find the machine name
   or 100.x.y.z IP in the Tailscale app).

Traffic stays inside your private tailnet — nothing is exposed to the public
internet. The port is also reachable on your home LAN at `http://<pc-ip>:8501`.
The Manage Data page works from the phone, so you can update balances and
record buys anywhere.

## Data files (all in `data/`, gitignored, never committed)

### config.json — addresses & settings

```json
{
  "api_settings": { "refresh_interval": 300 },
  "crypto": {
    "btc_addresses": ["bc1... (extra addresses not in the Shakepay export)"],
    "eth_address": "0x..."
  },
  "stocks": { "symbol_overrides": { "ABC": "ABC.V" } }
}
```

Optional: addresses are read from the Shakepay export automatically, so
`btc_addresses` only needs wallets Shakepay never sent to. `symbol_overrides`
fixes the rare ticker the US/TSX detection gets wrong. File paths
(`crypto.shakepay_csv_path`, `stocks.holdings_csv_path`,
`stocks.cash_csv_path`, `stocks.exports_dir`, `metals.purchases_csv_path`)
can be overridden but default to the files below inside `data/`. The legacy
`data_sources` shape (single `ledger_address`) and `cash.chequing_cad` still
load.

### Files

- **`exports/wealthsimple/*.csv`** — every raw Wealthsimple activity export
  you've imported (the source of truth for stocks and cash; keep them).
- **`shakepay.csv`** — latest Shakepay crypto export: cost basis (`Buy`
  rows), coins still on Shakepay, and withdrawal addresses (`Send` rows).
- **`ws_holdings.csv`** — derived stock holdings
  (`account,symbol,shares,book_cost_cad`, Yahoo symbols like `VFV.TO`).
  Editable in-app, replaced on the next import.
- **`ws_cash.csv`** — derived cash per Wealthsimple account. Accounts
  missing from the newest export are kept but flagged stale and excluded.
- **`metals_purchases.csv`** — hand-kept metal log, one row per purchase:
  `date,metal,ounces,total_cost_cad,source,item`. `ounces` is fine metal
  content (an 80% silver 1967 dollar is 0.6 oz); a gift's cost is its market
  value on the day received.
- **`state.json`** — other cash, watchlist, crypto adjustments, untracked
  cash accounts, target allocation.
- **`transactions.csv`** — the buy ledger written by "Record a buy":
  `date,asset_class,symbol,quantity,price_cad,total_cad,account,note`.
- **`chain_cache.json`** — last good on-chain balance per address, used when
  an explorer is rate-limited or down (the page says so). Safe to delete.

Every save backs the previous file up as `.bak` (except the cache).

## Where each number comes from

| Asset | Balance | Price / changes | Cost basis |
|---|---|---|---|
| BTC | Blockstream (Shakepay send addresses + `btc_addresses`) + still on Shakepay + manual adjustment | CoinGecko (24h change) | Shakepay CSV + adjustments |
| ETH + stETH | Blockscout JSON-RPC, one batched request for every address (ETH balance + Lido stETH `balanceOf`) + still on Shakepay + manual adjustment | CoinGecko (24h change) | Shakepay CSV + adjustments |
| Stocks/ETFs | rebuilt from Wealthsimple exports | Yahoo Finance (today = vs previous close) | rebuilt from exports (average cost) |
| Gold/Silver | purchases CSV | gold-api.com spot × Frankfurter USD/CAD; day change from GC=F/SI=F futures | purchases CSV |
| Cash | Wealthsimple exports + manual "other cash" | — | — |

**History** (Overview chart) replays the exports, the Shakepay export and the
metals log day by day against Yahoo daily closes (stocks, BTC-CAD/ETH-CAD,
GC=F/SI=F, USD/CAD); today's point is the live value. **Earnings** = value −
net deposits. **Explore** uses Yahoo search and screeners plus CoinGecko
search and trending.

All external APIs are free and keyless. Prices refresh every
`refresh_interval` (default 5 min); on-chain balances every 15 min, since
Blockscout's keyless tier allows only 10 requests an hour. **Refresh now** in
the sidebar forces both.

⚠️ On-chain balances and Shakepay cost basis are independent sources: numbers
line up only if all coins were bought on Shakepay and withdrawn to the
configured addresses. Use crypto adjustments for anything else.

TODO — full xpub/zpub derivation would cover addresses no Shakepay send
points to (change, coins received elsewhere); until then list those in
`btc_addresses`.
