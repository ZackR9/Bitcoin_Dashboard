import pandas as pd
import streamlit as st

import assets
import config
import performance
import planner
import store
import ui
from ui import cad, sign_pct

cfg = config.load()
data = assets.build(cfg)
alist, state = data["assets"], data["state"]
values = planner.class_values(alist)
total = sum(values.values())

ui.page_header(
    "Plan & rebalance",
    "Set your ideal split between asset classes, see how far you've drifted, and "
    "plan where new money should go.",
)
if total <= 0:
    st.info("No holdings yet. Import your exports on Manage data.", icon=":material/upload:")
    st.stop()


def rounded_split(vals):
    """Whole-number percentages of vals that add up to exactly 100."""
    s = sum(vals.values()) or 1
    raw = {k: v / s * 100 for k, v in vals.items()}
    out = {k: int(r) for k, r in raw.items()}
    for k in sorted(raw, key=lambda k: raw[k] - out[k], reverse=True)[: 100 - sum(out.values())]:
        out[k] += 1
    return out


targets = state.get("targets") or {}
has_targets = planner.targets_set(targets)

# --- Targets ---
with st.container(border=True):
    st.subheader("Target allocation")
    st.caption(
        "Percent of the whole portfolio you want in each class. Fields start at your "
        "current mix until you save targets."
    )
    defaults = targets if has_targets else rounded_split(values)
    cols = st.columns(len(planner.CLASSES))
    new = {}
    for col, cls in zip(cols, planner.CLASSES):
        current = values[cls] / total * 100
        new[cls] = col.number_input(
            cls, min_value=0.0, max_value=100.0, step=1.0, format="%.0f",
            value=float(defaults.get(cls, 0)), key=f"target_{cls}",
            help=f"Currently {current:.1f}% ({cad(values[cls], 0)}).",
        )
    target_sum = sum(new.values())
    row = st.container(horizontal=True, vertical_alignment="center")
    if abs(target_sum - 100) < 0.01:
        row.badge(f"Total {target_sum:.0f}%", icon=":material/check:", color="green")
    else:
        row.badge(f"Total {target_sum:.0f}% (must be 100%)", icon=":material/error:", color="orange")
    if row.button("Save targets", type="primary", disabled=abs(target_sum - 100) >= 0.01):
        state["targets"] = {c: float(v) for c, v in new.items()}
        store.save_state(state)
        st.toast("Targets saved.", icon=":material/check:")
        st.rerun()
    if has_targets and row.button("Clear targets", type="tertiary"):
        state["targets"] = {}
        store.save_state(state)
        for cls in planner.CLASSES:
            st.session_state.pop(f"target_{cls}", None)
        st.rerun()

if not has_targets:
    st.info(
        "Save a target allocation to see drift, a contribution plan and target-aware ideas. "
        "Until then, ideas below only look at recent price moves.",
        icon=":material/balance:",
    )

# --- Current vs target ---
drift = planner.drift_table(alist, targets if has_targets else {})
if has_targets:
    with st.container(border=True):
        st.subheader("Current vs target")
        left, right = st.columns([1.1, 1], vertical_alignment="center")
        with left:
            st.altair_chart(ui.target_bars(drift), width="stretch")
            st.caption("Bars show your current share; the upright tick marks your target.")
        with right:
            def action(drift_pts, gap):
                if abs(gap) < 1:
                    return "On target"
                move = f"add {cad(gap, 0)}" if gap > 0 else f"over by {cad(-gap, 0)}"
                return f"Near target ({move})" if abs(drift_pts) < planner.DRIFT_PTS else move.capitalize()

            table = drift[["asset_class", "current_pct", "target_pct", "drift_pts", "gap_cad"]].copy()
            table["action"] = [action(d, g) for d, g in zip(table["drift_pts"], table["gap_cad"])]
            tones = [planner.drift_tone(d) for d in table["drift_pts"]]
            st.dataframe(
                ui.style_table(table.drop(columns="gap_cad"), tones={"drift_pts": tones, "action": tones}),
                hide_index=True, width="stretch",
                column_config={
                    "asset_class": "Class",
                    "current_pct": st.column_config.NumberColumn("Now", format="%.1f%%"),
                    "target_pct": st.column_config.NumberColumn("Target", format="%.0f%%"),
                    "drift_pts": st.column_config.NumberColumn(
                        "Drift", format="%+.1f pts",
                        help=f"Green within {planner.DRIFT_PTS:.0f} pts of target, blue under, orange over.",
                    ),
                    "action": st.column_config.TextColumn("To reach target"),
                },
            )
            worst = drift.loc[drift["drift_pts"].abs().idxmax()]
            if abs(worst["drift_pts"]) < planner.DRIFT_PTS:
                st.caption(
                    f":green[:material/check_circle:] Every class is within "
                    f"{planner.DRIFT_PTS:.0f} pts of target."
                )
            else:
                figure = ui.tinted(f"{worst['drift_pts']:+.1f} pts", planner.drift_tone(worst["drift_pts"]), True)
                st.caption(
                    f"Largest drift: {worst['asset_class']} at {figure}. "
                    "Rebalancing with new money (below) avoids selling and taxes."
                )

closes, _ = performance.daily_closes(cfg, alist)
trend_by_id = performance.asset_trends(closes, alist)

# --- Contribution planner ---
if has_targets:
    with st.container(border=True):
        st.subheader("Plan a contribution")
        amount = st.number_input(
            "Amount to invest (CAD)", min_value=0.0, step=100.0, value=500.0, format="%.0f",
            key="contribution_amount",
        )
        if amount > 0:
            split = planner.split_contribution(alist, targets, amount)
            after_total = total + amount
            plan = pd.DataFrame([
                {"asset_class": c, "add": split[c],
                 "now_pct": values[c] / total * 100,
                 "after_pct": (values[c] + split[c]) / after_total * 100,
                 "target_pct": targets.get(c, 0)}
                for c in planner.CLASSES
            ])
            st.dataframe(
                ui.style_table(plan, tones={
                    "add": ["blue" if a >= 1 else "gray" for a in plan["add"]],
                    "after_pct": [planner.drift_tone(a - t) for a, t in zip(plan["after_pct"], plan["target_pct"])],
                }),
                hide_index=True, width="stretch",
                column_config={
                    "asset_class": "Class",
                    "add": st.column_config.NumberColumn("Add", format="dollar"),
                    "now_pct": st.column_config.NumberColumn("Now", format="%.1f%%"),
                    "after_pct": st.column_config.NumberColumn(
                        "After", format="%.1f%%",
                        help=f"Green once within {planner.DRIFT_PTS:.0f} pts of target.",
                    ),
                    "target_pct": st.column_config.NumberColumn("Target", format="%.0f%%"),
                },
            )
            st.caption(
                "New money goes to the classes furthest below target, in proportion to how "
                "far below they are, so you move toward your targets without selling."
            )
            for cls in planner.CLASSES:
                if split[cls] < 1 or cls == assets.CLASS_CASH:
                    continue
                candidates = []
                for a in assets.held(alist):
                    t = trend_by_id.get(a["id"])
                    if a["asset_class"] == cls and t and t.get("from_high_pct") is not None:
                        candidates.append((t["from_high_pct"], a, t))
                if candidates:
                    candidates.sort(key=lambda x: x[0])
                    picks = ", ".join(
                        f"{a['symbol']} ("
                        f"{ui.tinted(sign_pct(t['from_high_pct'], 1), planner.high_tone(t['from_high_pct']))} "
                        f"vs 52w high, {ui.gain_text(sign_pct(t.get('chg_1m'), 1), t.get('chg_1m'))} 1M)"
                        for _, a, t in candidates[:3]
                    )
                    st.markdown(
                        f"**{cls}** {ui.tinted('+' + cad(split[cls], 0), 'blue', True)} · "
                        f"furthest below their highs: {picks}"
                    )

# --- Ideas ---
st.subheader("Ideas")
found = planner.ideas(alist, trend_by_id, targets)
if not found:
    st.caption("Nothing stands out right now.")
for start in range(0, len(found), 2):
    row = st.columns(2)
    for col, (i, idea) in zip(row, enumerate(found[start:start + 2], start)):
        with col.container(border=True, height="stretch"):
            st.markdown(f"{idea['badges']}  \n**{idea['title']}**  \n{idea['detail']}")
            if idea["asset_id"] and st.button(
                "View details", key=f"idea_{i}", icon=":material/arrow_forward:", type="tertiary",
            ):
                ui.open_asset(idea["asset_id"])
with st.expander("How ideas are chosen"):
    st.markdown(
        f"- {planner.TAGS['dip']} down {abs(planner.DIP_1M):.0f}% or more over ~30 days, or "
        f"{abs(planner.DIP_FROM_HIGH):.0f}%+ below its 52-week high (daily closes).\n"
        f"- {planner.TAGS['run_up']} up {planner.RUN_UP_3M:.0f}%+ over ~3 months.\n"
        f"- {planner.TAGS['under']} {planner.TAGS['over']} a class more than "
        f"{planner.DRIFT_PTS:.0f} percentage points from your target.\n"
        f"- {planner.TAGS['watch']} the same dip rule, for things you're watching.\n"
        "- Dips in under-target classes rank first; dips in over-target classes are "
        "flagged as such; run-ups only show when their class is over target."
    )
st.caption(
    ":material/info: Rules-based prompts from price moves and your own targets, not "
    "financial advice. A dip can keep dipping; check the reason before buying."
)
