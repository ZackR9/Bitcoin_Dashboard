"""Identify an export file by its header row. Standard library only (shared by
the app's uploader and the CLI importer)."""

import csv
import io

WEALTHSIMPLE = "wealthsimple"
SHAKEPAY_CRYPTO = "shakepay_crypto"
SHAKEPAY_CASH = "shakepay_cash"


def kind_of_header(header):
    cols = {c.strip().lower().replace(" ", "_") for c in header}
    if {"net_cash_amount", "activity_sub_type"} <= cols:
        return WEALTHSIMPLE
    if {"asset_credited", "amount_credited", "book_cost", "type"} <= cols:
        return SHAKEPAY_CRYPTO
    if {"debit", "credit", "balance", "type"} <= cols:
        return SHAKEPAY_CASH
    return None


def kind_of_bytes(data):
    first_line = data[:8192].decode("utf-8-sig", errors="replace").splitlines()[:1]
    header = next(csv.reader(io.StringIO(first_line[0])), []) if first_line else []
    return kind_of_header(header)


def kind_of_file(path):
    with open(path, "rb") as f:
        return kind_of_bytes(f.read(8192))
