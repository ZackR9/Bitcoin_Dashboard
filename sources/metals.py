import os
import shutil

import pandas as pd
import streamlit as st

# ounces = fine metal content (troy oz), not gross coin weight. item is an
# optional free-text description (e.g. "1 oz 2024 Maple Leaf").
PURCHASE_COLUMNS = ["date", "metal", "ounces", "total_cost_cad", "source", "item"]


def load_purchases(csv_path):
    """Purchases DataFrame (date, metal, ounces, total_cost_cad, source) or None."""
    if not csv_path or not os.path.exists(csv_path):
        return None
    try:
        df = pd.read_csv(csv_path)
        missing = [c for c in PURCHASE_COLUMNS[:4] if c not in df.columns]
        if missing:
            st.error(f"Metals CSV is missing columns: {missing}")
            return None
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        df["metal"] = df["metal"].str.lower().str.strip()
        for col in ("ounces", "total_cost_cad"):
            df[col] = pd.to_numeric(df[col], errors="coerce")
        return df
    except Exception as e:
        st.error(f"Could not read metals CSV: {e}")
        return None


def save_purchases(df, csv_path):
    if os.path.exists(csv_path):
        shutil.copy2(csv_path, csv_path + ".bak")
    df.to_csv(csv_path, index=False)


def summarize(purchases):
    """{metal: {'ounces', 'cost_cad', 'avg_cost_per_oz', 'missing_cost_rows'}}
    per metal held. Rows without a cost add ounces but no cost, so they're
    counted to flag the understated ACB rather than silently treated as free."""
    summary = {}
    for metal, group in purchases.groupby("metal"):
        ounces = group["ounces"].sum()
        cost = group["total_cost_cad"].sum()
        summary[metal] = {
            "ounces": ounces,
            "cost_cad": cost,
            "avg_cost_per_oz": cost / ounces if ounces > 0 else 0,
            "missing_cost_rows": int(group["total_cost_cad"].isna().sum()),
        }
    return summary
