"""Target allocation, contribution planning and rules-based "ideas".

Deliberately simple and transparent - every suggestion states the rule that
produced it. These are prompts for your own judgement, not advice: an asset
that dipped can keep falling, and one that ran up can keep rising.
"""

import pandas as pd

import assets
from ui import cad, md_escape, sign_pct, tinted

CLASSES = [assets.CLASS_STOCKS, assets.CLASS_CRYPTO, assets.CLASS_CASH, assets.CLASS_METALS]

# Rule thresholds (percent / percentage points).
DIP_1M = -5.0          # down this much over ~30 days
DIP_FROM_HIGH = -10.0  # or this far below the 52-week high
RUN_UP_3M = 15.0       # up this much over ~3 months
DRIFT_PTS = 2.0        # a class this far from target counts as off-target
MAX_IDEAS = 8

# One coloured tag per signal behind an idea, so a card's gist reads at a
# glance. Colours follow ui's tones: red = down, green = up, blue = under
# target, orange = over target, violet = watchlist.
TAGS = {
    "dip": ":red-badge[:material/trending_down: Dip]",
    "run_up": ":green-badge[:material/trending_up: Run-up]",
    "under": ":blue-badge[:material/balance: Under target]",
    "over": ":orange-badge[:material/balance: Over target]",
    "watch": ":violet-badge[:material/visibility: Watchlist]",
}


def drift_tone(drift_pts):
    """Tone for a class's distance from target: green within DRIFT_PTS, blue
    under target (room to add), orange over; None when there's no target."""
    if drift_pts is None or pd.isna(drift_pts):
        return None
    if abs(drift_pts) < DRIFT_PTS:
        return "green"
    return "orange" if drift_pts > 0 else "blue"


def high_tone(from_high_pct):
    """Red once an asset is far enough below its 52-week high to count as a dip."""
    if from_high_pct is None or pd.isna(from_high_pct):
        return None
    return "red" if from_high_pct <= DIP_FROM_HIGH else None


def class_values(alist):
    """{class: CAD value} of held assets (every class present, zero if none)."""
    values = {c: 0.0 for c in CLASSES}
    for a in assets.held(alist):
        values[a["asset_class"]] = values.get(a["asset_class"], 0.0) + (a["value_cad"] or 0.0)
    return values


def targets_set(targets):
    return bool(targets) and abs(sum(targets.values()) - 100) < 0.01


def drift_table(alist, targets):
    """One row per class: value, current %, target %, drift (pts, + = over
    target) and gap (CAD to reach target; + = add, - = over by)."""
    values = class_values(alist)
    total = sum(values.values())
    rows = []
    for cls in CLASSES:
        current = values[cls] / total * 100 if total else 0.0
        target = targets.get(cls) if targets else None
        rows.append({
            "asset_class": cls,
            "value_cad": values[cls],
            "current_pct": current,
            "target_pct": target,
            "drift_pts": current - target if target is not None else None,
            "gap_cad": target / 100 * total - values[cls] if target is not None else None,
        })
    return pd.DataFrame(rows)


def split_contribution(alist, targets, amount):
    """How to split new money across classes to move toward targets without
    selling: each class gets a share proportional to how far it sits below
    its target after the contribution. {class: CAD}."""
    values = class_values(alist)
    after = sum(values.values()) + amount
    gaps = {c: max(targets.get(c, 0) / 100 * after - values[c], 0.0) for c in CLASSES}
    total_gap = sum(gaps.values())
    if total_gap <= 0:
        return {c: amount * targets.get(c, 0) / 100 for c in CLASSES}
    return {c: amount * g / total_gap for c, g in gaps.items()}


def _dip_text(t):
    """'down 6.1% over the past month and 12.0% below its 52-week high', with
    the figures in red (markdown)."""
    parts = []
    month, high = t.get("chg_1m"), t.get("from_high_pct")
    if month is not None and month <= DIP_1M:
        parts.append(tinted("down %.1f%%" % abs(month), "red", True) + " over the past month")
    if high is not None and high <= DIP_FROM_HIGH:
        parts.append(tinted("%.1f%% below" % abs(high), "red", True) + " its 52-week high")
    return " and ".join(parts)


def _pts(pts, side):
    """'5.2 pts under' / '3.1 pts over', tinted like the matching tag."""
    return tinted(f"{abs(pts):.1f} pts {side}", "blue" if side == "under" else "orange", True)


def _money(x):
    return md_escape(cad(x, 0))


def _is_dip(t):
    return bool(t) and (
        (t.get("chg_1m") is not None and t["chg_1m"] <= DIP_1M)
        or (t.get("from_high_pct") is not None and t["from_high_pct"] <= DIP_FROM_HIGH)
    )


def _dip_size(t):
    return max(-(t.get("chg_1m") or 0), -(t.get("from_high_pct") or 0) / 2)


def display_name(a):
    """'NVDA (NVIDIA Corporation)', 'Bitcoin (BTC)', 'Silver'."""
    if a["kind"] in ("metal", "cash"):
        return a["name"]
    if a["kind"] == "crypto":
        return f"{(a['name'] or a['symbol']).split(' (')[0]} ({a['symbol']})"
    return f"{a['symbol']} ({a['name']})" if a["name"] and a["name"] != a["symbol"] else a["symbol"]


def ideas(alist, trend_by_id, targets):
    """Ranked list of {kind, tags, badges, title, detail, asset_id, score}.
    tags are TAGS keys and badges their markdown; detail is markdown with
    the key figures tinted (dollar signs escaped)."""
    out = []
    drift = drift_table(alist, targets).set_index("asset_class") if targets_set(targets) else None

    def class_drift(cls):
        if drift is None or cls not in drift.index or pd.isna(drift.loc[cls, "drift_pts"]):
            return None
        return float(drift.loc[cls, "drift_pts"]), float(drift.loc[cls, "gap_cad"])

    held = [a for a in assets.held(alist) if a["kind"] != "cash" and a["value_cad"]]
    dipped_classes = set()
    for a in held:
        t = trend_by_id.get(a["id"])
        if not t:
            continue
        cd = class_drift(a["asset_class"])
        name = display_name(a)
        if _is_dip(t):
            dipped_classes.add(a["asset_class"])
            if cd and cd[0] <= -DRIFT_PTS:
                out.append({
                    "kind": "top_up", "tags": ["dip", "under"],
                    "title": f"Consider topping up {name}",
                    "detail": f"It's {_dip_text(t)}, and {a['asset_class']} sits "
                              f"{_pts(cd[0], 'under')} your target (about {_money(cd[1])} to close the gap).",
                    "asset_id": a["id"], "score": 100 + _dip_size(t) + abs(cd[0]),
                })
            elif cd and cd[0] >= DRIFT_PTS:
                out.append({
                    "kind": "dip_overweight", "tags": ["dip", "over"],
                    "title": f"{name} dipped, but its class is already over target",
                    "detail": f"It's {_dip_text(t)}. {a['asset_class']} is {_pts(cd[0], 'over')} your "
                              "target, so adding here would increase the overweight.",
                    "asset_id": a["id"], "score": 20 + _dip_size(t),
                })
            else:
                out.append({
                    "kind": "dip", "tags": ["dip"],
                    "title": f"{name} is well below recent prices",
                    "detail": f"It's {_dip_text(t)}.",
                    "asset_id": a["id"], "score": 50 + _dip_size(t),
                })
        elif t.get("chg_3m") is not None and t["chg_3m"] >= RUN_UP_3M and cd and cd[0] >= DRIFT_PTS:
            out.append({
                "kind": "pause", "tags": ["run_up", "over"],
                "title": f"{name} ran up; {a['asset_class']} is over target",
                "detail": f"{tinted('Up %.1f%%' % t['chg_3m'], 'green', True)} over 3 months, and "
                          f"{a['asset_class']} is {_pts(cd[0], 'over')} your target. Consider sending "
                          "new money elsewhere. Trimming inside a TFSA/FHSA is tax-free; elsewhere it "
                          "realizes a capital gain.",
                "asset_id": a["id"], "score": 40 + t["chg_3m"] / 2,
            })

    if drift is not None:
        for cls in CLASSES:
            cd = class_drift(cls)
            if not cd:
                continue
            pts, gap = cd
            if cls == assets.CLASS_CASH and pts >= DRIFT_PTS:
                out.append({
                    "kind": "cash", "tags": ["over"],
                    "title": "Idle cash above your target",
                    "detail": f"Cash is {_pts(pts, 'over')} target: about {_money(-gap)} could be "
                              "invested per your targets (see the contribution planner).",
                    "asset_id": None, "score": 60 + pts,
                })
            elif cls != assets.CLASS_CASH and pts <= -DRIFT_PTS and cls not in dipped_classes:
                candidates = [
                    (a, trend_by_id.get(a["id"])) for a in held
                    if a["asset_class"] == cls and trend_by_id.get(a["id"])
                ]
                hint = ""
                if candidates:
                    a, t = min(candidates, key=lambda at: at[1].get("from_high_pct") or 0)
                    if t.get("from_high_pct") is not None:
                        figure = tinted(sign_pct(t["from_high_pct"], 1), high_tone(t["from_high_pct"]))
                        hint = f" Furthest below its 52-week high: {a['symbol']} ({figure})."
                out.append({
                    "kind": "gap", "tags": ["under"],
                    "title": f"{cls} is under target",
                    "detail": f"{cls} sits {_pts(pts, 'under')} your target: about "
                              f"{_money(gap)} would close the gap.{hint}",
                    "asset_id": None, "score": 70 + abs(pts),
                })

    for a in alist:
        if not a["watch_only"]:
            continue
        t = trend_by_id.get(a["id"])
        if _is_dip(t):
            out.append({
                "kind": "watch", "tags": ["watch", "dip"],
                "title": f"Watchlist: {a['symbol']} pulled back",
                "detail": f"{md_escape(a['name'] or a['symbol'])} is {_dip_text(t)}.",
                "asset_id": a["id"], "score": 30 + _dip_size(t),
            })

    out.sort(key=lambda i: -i["score"])
    for idea in out:
        idea["badges"] = " ".join(TAGS[t] for t in idea["tags"])
    return out[:MAX_IDEAS]
