"""Import raw exports into the data directory, then rebuild derived files.
Standard library only - no pip install needed (the in-app Manage Data page
does the same thing from a browser/phone).

    py import_exports.py [FILE ...]        # e.g. py import_exports.py %USERPROFILE%\\Downloads\\*.csv
    py import_exports.py                   # just rebuild from what's archived

Each file is identified by its header, so order and names don't matter:
  Wealthsimple activity export -> archived in data/exports/wealthsimple/
                                  (identical files skipped). Holdings and
                                  cash are rebuilt from ALL archived exports,
                                  so keep the old ones: a year-to-date export
                                  alone can't reconstruct positions bought
                                  in earlier years.
  Shakepay crypto export       -> data/shakepay.csv (it is always full
                                  history, so the newest one replaces it).
                                  BTC/ETH addresses are read from it at
                                  runtime; config.json needs no edits.
  Shakepay cash export, other  -> skipped (not needed).

Once imported, the original downloads can be deleted: everything the app
needs lives under data/ (gitignored, mounted into Docker).
"""

import glob
import os
import shutil
import sys

os.environ.setdefault("DATA_DIR", "data")

import config  # noqa: E402  (reads DATA_DIR at import)
from sources import detect, ws_export  # noqa: E402


def _expand(args):
    paths = []
    for arg in args:
        matches = glob.glob(os.path.expanduser(os.path.expandvars(arg)))
        paths.extend(matches or [arg])
    return list(dict.fromkeys(paths))


def _read_holdings(path):
    import csv
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main():
    cfg = config.load()
    os.makedirs(config.DATA_DIR, exist_ok=True)

    for path in _expand(sys.argv[1:]):
        name = os.path.basename(path)
        if not os.path.isfile(path):
            print(f"skip  {name}: not found")
            continue
        kind = detect.kind_of_file(path)
        if kind == detect.WEALTHSIMPLE:
            dest = ws_export.store_export(path, cfg["ws_exports_dir"])
            print(f"ws    {name}: " + (f"archived as {os.path.basename(dest)}" if dest else "already archived"))
        elif kind == detect.SHAKEPAY_CRYPTO:
            sp = cfg["shakepay_csv_path"]
            if os.path.exists(sp):
                shutil.copy2(sp, sp + ".bak")
            shutil.copyfile(path, sp)
            print(f"sp    {name}: copied to {sp}")
        elif kind == detect.SHAKEPAY_CASH:
            print(f"skip  {name}: Shakepay cash export (not needed - the crypto export has every buy)")
        else:
            print(f"skip  {name}: unrecognised format")

    exports, errors = ws_export.read_dir(cfg["ws_exports_dir"])
    for e in errors:
        print(f"! {e}")
    if not exports:
        print("\nNo Wealthsimple exports archived - holdings unchanged.")
        return

    result = ws_export.rebuild(exports, cfg["symbol_overrides"])
    before = _read_holdings(cfg["stocks_holdings_csv_path"])
    ws_export.write_csv(cfg["stocks_holdings_csv_path"], result["holdings"], ws_export.HOLDINGS_COLUMNS)
    ws_export.write_csv(cfg["ws_cash_csv_path"], result["cash"], ws_export.CASH_COLUMNS)

    print(f"\nRebuilt from {len(exports)} Wealthsimple export(s), data as of {result['as_of']}:")
    for rep in result["report"]:
        note = f", {rep['replaced']} rows overlapped older exports" if rep["replaced"] else ""
        print(f"  {rep['export']} ({rep['rows']} rows{note})")
        for r in rep["unmatched_older_rows_in_window"]:
            print(f"    ? kept older row with no match: {r['date']} {r['account_type']} "
                  f"{r['sub_type']} {r['symbol']} {r['quantity']} {r['amount']}")
    changes = ws_export.diff_holdings(before, result["holdings"])
    print(f"\nHoldings: {len(result['holdings'])} positions" + (" - changes:" if changes else " - no changes"))
    for line in changes:
        print(f"  {line}")
    print("\nCash:")
    for c in result["cash"]:
        flag = "" if c["current"] else "  (stale: not in the newest export, excluded)"
        print(f"  {c['account']:<16}{c['balance_cad']:>12,.2f}  as of {c['as_of']}{flag}")
    for w in result["warnings"]:
        print(f"! {w}")


if __name__ == "__main__":
    main()
