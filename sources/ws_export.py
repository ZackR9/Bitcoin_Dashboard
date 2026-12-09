"""Wealthsimple activity-export parsing: standard library only, so the app and
the CLI importer (import_exports.py) share it without needing pandas.

Exports drift between versions and each covers its own window:
- the column holding the date was `transaction_date` (settlement-dated trades)
  and is now `effective_date` (trade-dated), plus a new `account_name`;
- a year-to-date export starts Jan 1 while an older one may go back to account
  opening, and some exports leave accounts out entirely.

So rows are never deduplicated by date. merge() matches rows across exports by
content (account, activity, symbol, quantity, amount) within a few days, keeps
the newer copy, and keeps unmatched older rows (history the newer export
doesn't cover). rebuild() turns the merged ledger into holdings + cash.
"""

import csv
import glob
import os
import re
from datetime import date, timedelta

# --- Columns ---
DATE_COLUMNS = ("effective_date", "transaction_date", "date")
REQUIRED = ("account_type", "activity_sub_type", "symbol", "quantity", "net_cash_amount")
# Same event shows up a day or two apart between settlement- and trade-dated exports.
MATCH_WINDOW_DAYS = 7
# Exchange suffixes already in Yahoo form (WS sometimes exports ENB.TO, CAE.TO).
YAHOO_SUFFIXES = (".TO", ".V", ".NE", ".CN")
POSITION_SUB_TYPES = ("BUY", "SELL", "SUBDIVISION")


def _num(value):
    try:
        return float(str(value).strip())
    except (ValueError, AttributeError):
        return None


def _parse_date(value):
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        return None


# --- Reading ---
def read(path):
    """One export -> {'path', 'rows', 'as_of'}; raises ValueError if it isn't
    a WS activity export. Footer lines ('As of 2026-07-21 ...') set as_of."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        header = [h.strip().lower().replace(" ", "_") for h in next(reader, [])]
        raw = list(reader)
    date_col = next((c for c in DATE_COLUMNS if c in header), None)
    missing = [c for c in REQUIRED if c not in header]
    if date_col is None or missing:
        raise ValueError(
            f"{os.path.basename(path)}: not a Wealthsimple activity export "
            f"(missing {missing or ['a date column']}; columns: {header})"
        )

    rows, as_of = [], None
    for seq, values in enumerate(raw):
        rec = dict(zip(header, values))
        d = _parse_date(rec.get(date_col, ""))
        if d is None:
            m = re.search(r"As of (\d{4}-\d{2}-\d{2})", ",".join(values))
            if m:
                as_of = date.fromisoformat(m.group(1))
            continue
        rows.append({
            "date": d,
            "time": rec.get("effective_time", ""),
            "seq": seq,
            "account_id": rec.get("account_id") or rec.get("account_type", ""),
            "account_type": rec.get("account_type", ""),
            "account_name": rec.get("account_name", ""),
            "activity_type": rec.get("activity_type", ""),
            "sub_type": (rec.get("activity_sub_type") or "").strip().upper(),
            "symbol": (rec.get("symbol") or "").strip().upper(),
            "quantity": _num(rec.get("quantity")),
            "amount": _num(rec.get("net_cash_amount")),
            "description": rec.get("description", ""),
        })
    if as_of is None and rows:
        as_of = max(r["date"] for r in rows)
    return {"path": path, "rows": rows, "as_of": as_of}


def read_dir(directory):
    """All exports stored in a directory (oldest first), plus per-file errors."""
    exports, errors = [], []
    for path in sorted(glob.glob(os.path.join(directory, "*.csv"))):
        try:
            exports.append(read(path))
        except Exception as e:
            errors.append(str(e))
    return exports, errors


# --- Symbols ---
def _split_suffix(symbol):
    for suffix in YAHOO_SUFFIXES:
        if symbol.endswith(suffix):
            return symbol[: -len(suffix)], suffix
    return symbol, ""


def yahoo_symbols(rows, overrides=None):
    """{raw WS symbol: Yahoo symbol}. US-listed trades carry 'FX Rate' in their
    description (WS converts to CAD); everything else is Canadian -> .TO.
    Class shares use Yahoo's dash form (BRK.B -> BRK-B, CTC.A -> CTC-A.TO)."""
    overrides = {k.upper(): v for k, v in (overrides or {}).items()}
    us_bases = {
        _split_suffix(r["symbol"])[0]
        for r in rows
        if r["sub_type"] in ("BUY", "SELL") and "FX Rate" in r["description"]
    }
    mapping = {}
    for sym in {r["symbol"] for r in rows if r["symbol"]}:
        base, suffix = _split_suffix(sym)
        if sym in overrides or base in overrides:
            mapping[sym] = overrides.get(sym) or overrides[base]
        elif base in us_bases and not suffix:
            mapping[sym] = base.replace(".", "-")
        else:
            mapping[sym] = base.replace(".", "-") + (suffix or ".TO")
    return mapping


# --- Merging ---
def _match_key(row):
    base = _split_suffix(row["symbol"])[0]
    q = round(row["quantity"], 6) if row["quantity"] is not None else None
    a = round(row["amount"], 2) if row["amount"] is not None else None
    return (row["account_id"], row["sub_type"], base, q, a)


def merge(exports):
    """Union of all exports' rows, newest export winning on overlaps.

    Returns (rows, report) where report lists, per newer export, how many
    older rows inside its window found no counterpart (kept, but worth a look:
    usually trades that settled after the newer export's start date)."""
    exports = sorted(exports, key=lambda e: (e["as_of"] or date.min, e["path"]))
    merged, report = [], []
    for exp in exports:
        newer = exp["rows"]
        by_key = {}
        for i, r in enumerate(newer):
            by_key.setdefault(_match_key(r), []).append(i)
        used = set()
        window_start = {}
        for r in newer:
            acct = r["account_id"]
            window_start[acct] = min(window_start.get(acct, r["date"]), r["date"])

        kept, unmatched_in_window = [], []
        for old in merged:
            best = None
            for i in by_key.get(_match_key(old), []):
                if i in used:
                    continue
                gap = abs((newer[i]["date"] - old["date"]).days)
                if gap <= MATCH_WINDOW_DAYS and (best is None or gap < best[0]):
                    best = (gap, i)
            if best is not None:
                used.add(best[1])  # newer copy replaces it
                continue
            kept.append(old)
            start = window_start.get(old["account_id"])
            if start and start <= old["date"] <= (exp["as_of"] or old["date"]):
                unmatched_in_window.append(old)
        merged = kept + newer
        report.append({
            "export": os.path.basename(exp["path"]),
            "as_of": exp["as_of"],
            "rows": len(newer),
            "replaced": len(used),
            "unmatched_older_rows_in_window": unmatched_in_window,
        })
    merged.sort(key=lambda r: (r["date"], r["time"], r["seq"]))
    return merged, report


# --- Rebuild ---
def _account_labels(rows):
    """account_id -> display label: account_name when an export provides one
    (Savings), else account_type (TFSA, FHSA, Chequing). Duplicate labels get
    the id's last 4 characters so two Chequing accounts stay distinct."""
    labels = {}
    for r in rows:
        if r["account_name"] or r["account_id"] not in labels:
            labels[r["account_id"]] = r["account_name"] or r["account_type"]
    counts = {}
    for label in labels.values():
        counts[label] = counts.get(label, 0) + 1
    return {
        acct: f"{label} {acct[-7:-3]}" if counts[label] > 1 else label
        for acct, label in labels.items()
    }


def rebuild(exports, overrides=None):
    """Merged exports -> {'holdings', 'cash', 'warnings', 'report', 'as_of'}.

    holdings: [{account, symbol, shares, book_cost_cad}] (average-cost basis;
      a split adds shares at unchanged cost).
    cash: [{account, account_type, balance_cad, as_of, current}]. Each
      account's cash is the sum of every net_cash_amount ever, so it is only
      right when the stored exports reach back to account opening. Accounts
      missing from the newest export are marked current=False (stale)."""
    rows, report = merge(exports)
    symbols = yahoo_symbols(rows, overrides)
    labels = _account_labels(rows)
    warnings = []

    positions = {}
    for r in rows:
        if not r["symbol"] or r["sub_type"] not in POSITION_SUB_TYPES:
            if r["symbol"] and r["activity_type"] not in ("Dividend",) and r["sub_type"] not in ("-", "NRT"):
                warnings.append(
                    f"{r['date']} {labels[r['account_id']]} {r['symbol']}: unhandled "
                    f"activity {r['activity_type']}/{r['sub_type']} - check this position"
                )
            continue
        qty = r["quantity"]
        if qty is None:
            continue
        key = (labels[r["account_id"]], symbols[r["symbol"]])
        pos = positions.setdefault(key, {"shares": 0.0, "book_cost_cad": 0.0})
        if r["sub_type"] == "BUY":
            pos["shares"] += abs(qty)
            pos["book_cost_cad"] += abs(r["amount"] or 0.0)
        elif r["sub_type"] == "SELL":
            if pos["shares"] <= 0:
                warnings.append(f"{r['date']} {key[0]} {key[1]}: sell with no position on record")
                continue
            sold = min(abs(qty), pos["shares"])
            pos["book_cost_cad"] -= pos["book_cost_cad"] / pos["shares"] * sold
            pos["shares"] -= sold
        else:  # SUBDIVISION: split / share correction, cost unchanged
            pos["shares"] += qty

    holdings = [
        {"account": acct, "symbol": sym, "shares": round(p["shares"], 4),
         "book_cost_cad": round(p["book_cost_cad"], 2)}
        for (acct, sym), p in sorted(positions.items())
        if p["shares"] > 1e-6
    ]

    latest = max(exports, key=lambda e: e["as_of"] or date.min) if exports else None
    latest_accounts = {r["account_id"] for r in latest["rows"]} if latest else set()
    balances, last_seen, types = {}, {}, {}
    for r in rows:
        acct = r["account_id"]
        balances[acct] = balances.get(acct, 0.0) + (r["amount"] or 0.0)
        last_seen[acct] = max(last_seen.get(acct, r["date"]), r["date"])
        types[acct] = r["account_type"]
    as_of_by_acct = {}
    for exp in exports:
        for acct in {r["account_id"] for r in exp["rows"]}:
            as_of_by_acct[acct] = max(as_of_by_acct.get(acct, date.min), exp["as_of"])
    cash = [
        {"account": labels[acct], "account_id": acct, "account_type": types[acct],
         "balance_cad": round(bal, 2) + 0.0,  # + 0.0 turns -0.0 into 0.0
         "as_of": as_of_by_acct[acct].isoformat(),
         "current": acct in latest_accounts}
        for acct, bal in sorted(balances.items(), key=lambda kv: labels[kv[0]])
    ]
    for c in cash:
        if c["balance_cad"] < -0.01:
            warnings.append(
                f"{c['account']}: computed cash {c['balance_cad']:.2f} is negative - "
                "the stored exports probably don't reach back to account opening"
            )
    return {
        "holdings": holdings, "cash": cash, "warnings": warnings, "report": report,
        "as_of": latest["as_of"] if latest else None, "symbols": symbols,
    }


def diff_holdings(before, after):
    """Human-readable position changes between two lists of holdings rows
    (dicts with account/symbol/shares; shares may be strings from a CSV)."""
    def index(rows):
        return {(r["account"], r["symbol"]): float(r["shares"]) for r in rows}
    b, a = index(before), index(after)
    lines = []
    for key in sorted(set(b) | set(a)):
        old, new = b.get(key), a.get(key)
        if old is None:
            lines.append(f"+ {key[0]} {key[1]}: {new:g} shares (new)")
        elif new is None:
            lines.append(f"- {key[0]} {key[1]}: sold out (was {old:g})")
        elif abs(old - new) > 1e-6:
            lines.append(f"~ {key[0]} {key[1]}: {old:g} -> {new:g}")
    return lines


# --- Writing ---
HOLDINGS_COLUMNS = ["account", "symbol", "shares", "book_cost_cad"]
CASH_COLUMNS = ["account", "account_id", "account_type", "balance_cad", "as_of", "current"]


def write_csv(path, rows, columns):
    import shutil
    if os.path.exists(path):
        shutil.copy2(path, path + ".bak")
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


def store_export(src_path, exports_dir):
    """Copy a raw export into the archive (skipping exact duplicates).
    Returns the archived path, or None if an identical file is already there."""
    import hashlib
    import shutil
    os.makedirs(exports_dir, exist_ok=True)
    with open(src_path, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    for existing in glob.glob(os.path.join(exports_dir, "*.csv")):
        with open(existing, "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() == digest:
                return None
    exp = read(src_path)  # validates it's a WS export before archiving
    stem = f"ws-activity-{exp['as_of'].isoformat() if exp['as_of'] else 'undated'}"
    dest = os.path.join(exports_dir, stem + ".csv")
    n = 2
    while os.path.exists(dest):
        dest = os.path.join(exports_dir, f"{stem}-{n}.csv")
        n += 1
    shutil.copy2(src_path, dest)
    return dest
