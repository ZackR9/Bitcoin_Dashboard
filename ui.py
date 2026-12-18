"""Shared presentation: number formatting, the asset-class palette, chart
builders and small layout helpers used by every view.

Chart rules (kept consistent everywhere): an asset class always wears the same
colour (the palette below, validated for colour-blind separation in light and
dark mode); lines are 2px, area fills are a ~10% wash, bars are thin with
rounded ends; text is never coloured by series; every chart sits next to a
table or labels carrying its figures; line charts get a crosshair tooltip.

Text colour carries meaning only (see Tones): gains green, losses red, and a
few statuses, always alongside a sign, word or icon that says the same thing.
"""

from datetime import date, datetime

import altair as alt
import pandas as pd
import streamlit as st

# --- Formatting ---
def cad(x, decimals=2):
    """$1,234.56 / -$1,234.56; em dash when unknown."""
    if x is None or pd.isna(x):
        return "—"
    return f"{'-' if x < 0 else ''}${abs(x):,.{decimals}f}"


def cad_signed(x, decimals=2):
    """+$1,234.56 / -$1,234.56 (ASCII minus: st.metric colours deltas by it)."""
    if x is None or pd.isna(x):
        return "—"
    return f"{'+' if x >= 0 else '-'}${abs(x):,.{decimals}f}"


def cad_compact(x):
    """$950 / $47.3K / $1.25M."""
    if x is None or pd.isna(x):
        return "—"
    sign, v = ("-" if x < 0 else ""), abs(x)
    if v >= 1e6:
        return f"{sign}${v / 1e6:,.2f}M"
    if v >= 1e4:
        return f"{sign}${v / 1e3:,.1f}K"
    return f"{sign}${v:,.0f}"


def sign_pct(x, decimals=2):
    """'+1.23%' / '-0.45%', em dash when unknown."""
    if x is None or pd.isna(x):
        return "—"
    return f"{'+' if x >= 0 else '-'}{abs(x):.{decimals}f}%"


def money_delta(amount, percent=None):
    """'+$123.45 (+0.26%)' for st.metric deltas; None when unknown."""
    if amount is None or pd.isna(amount):
        return None
    text = cad_signed(amount)
    if percent is not None and not pd.isna(percent):
        text += f" ({sign_pct(percent)})"
    return text


def pct(x, decimals=1):
    if x is None or pd.isna(x):
        return "—"
    return f"{x:.{decimals}f}%"


def qty(x, max_decimals=8):
    """Quantity without trailing zeros: 0.0375, 221.4883, 12."""
    if x is None or pd.isna(x):
        return "—"
    return f"{x:,.{max_decimals}f}".rstrip("0").rstrip(".")


def friendly_date(d):
    """'Dec 7, 2026' from a date/datetime/ISO string."""
    if d is None or (isinstance(d, float) and pd.isna(d)):
        return "—"
    if isinstance(d, str):
        d = date.fromisoformat(d[:10])
    return f"{d:%b} {d.day}, {d.year}"


def days_ago(d):
    if isinstance(d, str):
        d = date.fromisoformat(d[:10])
    if isinstance(d, datetime):
        d = d.date()
    n = (date.today() - d).days
    return "today" if n <= 0 else ("yesterday" if n == 1 else f"{n} days ago")


def friendly_time(ts):
    """'today 20:40' / 'Dec 7, 20:40' from an ISO timestamp."""
    t = datetime.fromisoformat(ts) if isinstance(ts, str) else ts
    day = "today" if t.date() == date.today() else f"{t:%b} {t.day}"
    return f"{day} {t:%H:%M}" if day == "today" else f"{day}, {t:%H:%M}"


# --- Palette ---
# Fixed class -> slot order (colour follows the class, never its rank).
CLASS_ORDER = ["Stocks/ETFs", "Crypto", "Cash", "Metals"]
_CLASS_COLORS = {
    "light": ["#257de0", "#f47230", "#00b894", "#f2a600"],
    "dark": ["#338ced", "#e76624", "#00a888", "#d28e05"],
}
_CHROME = {
    "light": {"surface": "#ffffff", "ink": "#191919", "ink2": "#666666",
              "grid": "#e7e7e7", "axis": "#c2c2c2", "accent": "#257de0", "muted": "#9a9a9a"},
    "dark": {"surface": "#0e1117", "ink": "#efefef", "ink2": "#9c9c9c",
             "grid": "#303030", "axis": "#474747", "accent": "#338ced", "muted": "#6f6f6f"},
}


def mode():
    try:
        return "dark" if st.context.theme.type == "dark" else "light"
    except Exception:
        return "light"


def chrome(key):
    return _CHROME[mode()][key]


def class_color(asset_class):
    colors = _CLASS_COLORS[mode()]
    if asset_class in CLASS_ORDER:
        return colors[CLASS_ORDER.index(asset_class)]
    return chrome("muted")


def class_scale(classes=None):
    """Altair colour scale pinning each class to its slot colour (anything
    else, e.g. an 'Other' bucket, in neutral grey)."""
    if classes is None:
        domain = list(CLASS_ORDER)
    else:
        present = list(dict.fromkeys(classes))
        domain = [c for c in CLASS_ORDER if c in present] + [c for c in present if c not in CLASS_ORDER]
    return alt.Scale(domain=domain, range=[class_color(c) for c in domain])


def class_sort_key(asset_class):
    return CLASS_ORDER.index(asset_class) if asset_class in CLASS_ORDER else len(CLASS_ORDER)


def swatch(color, size=10):
    return (
        f"<span style='display:inline-block;width:{size}px;height:{size}px;"
        f"border-radius:3px;background:{color};margin-right:8px;vertical-align:baseline'></span>"
    )


# --- Tones ---
# Meaningful text colour: green = gain / up / fine, red = loss / down / stale,
# blue = below target (room to add), orange = over target / needs attention,
# violet = watchlist. The hex values are the theme's palette text colours
# (set in .streamlit/config.toml), so table cells styled here match
# :green[...] markdown, badges and st.metric deltas in both themes.
_TONE_HEX = {  # "text" = the theme's body text colour (Streamlit default)
    "light": {"green": "#0b7d3e", "red": "#c62f3c", "blue": "#1f62d6",
              "orange": "#b85200", "violet": "#8240cc", "gray": "#686255", "text": "#2f2d2b"},
    "dark": {"green": "#7ed5b0", "red": "#f2919a", "blue": "#85b8f8",
             "orange": "#f2a56d", "violet": "#bf8ef7", "gray": "#b8b3a8", "text": "#edebe8"},
}


def tone_hex(tone):
    return _TONE_HEX[mode()][tone]


def sign_tone(x, flat=0.05):
    """'green' above zero, 'red' below; None when unknown or within ±flat,
    so a figure that displays as +0.0% or -$0.01 isn't dressed up as a move."""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    if x != x or abs(x) < flat:
        return None
    return "green" if x > 0 else "red"


def md_escape(text):
    """Escape $ in text bound for markdown: two dollar signs in one string
    ('$5 and $10') would otherwise render the text between them as LaTeX."""
    return str(text).replace("$", "\\$")


def tinted(text, tone, bold=False):
    """Markdown for text in a tone colour (plain when tone is None)."""
    body = md_escape(text)
    if bold:
        body = f"**{body}**"
    return f":{tone}[{body}]" if tone else body


def gain_text(text, x, bold=False):
    """Markdown for a signed figure: green when x > 0, red when x < 0."""
    return tinted(text, sign_tone(x), bold)


def _tone_css(tone):
    return f"color: {tone_hex(tone)}" if tone else ""


def style_table(df, signed=(), money=(), tones=None, strong=()):
    """pandas Styler for st.dataframe that colours figures by meaning.
    signed: columns coloured green/red by sign. money: columns shown as signed
    CAD (+$1,234.56); leave their column_config without a format, because a
    column_config format overrides the Styler's. tones: {column: [tone or None
    for each row]} for status colours. strong: row-label columns (tickers) in
    bold body text, also where a pinned column would otherwise be greyed."""
    styler = df.style
    cols = [c for c in strong if c in df.columns]
    if cols:
        styler = styler.map(lambda _: f"font-weight: 600; {_tone_css('text')}", subset=cols)
    cols = [c for c in signed if c in df.columns]
    if cols:
        styler = styler.map(lambda v: _tone_css(sign_tone(v)), subset=cols)
    for col, per_row in (tones or {}).items():
        css = [_tone_css(t) for t in per_row]
        styler = styler.apply(lambda _, css=css: css, subset=[col])
    cols = [c for c in money if c in df.columns]
    if cols:
        styler = styler.format(cad_signed, subset=cols)
    return styler


# Export freshness: green up to FRESH_DAYS old, orange up to STALE_DAYS, red
# beyond (the sidebar then nudges a re-import).
EXPORT_FRESH_DAYS = 14
EXPORT_STALE_DAYS = 30
_FRESH_ICON = {"green": ":material/check_circle:", "orange": ":material/schedule:",
               "red": ":material/error:"}


def freshness_tone(as_of):
    age = (date.today() - date.fromisoformat(str(as_of)[:10])).days
    return "green" if age <= EXPORT_FRESH_DAYS else ("orange" if age <= EXPORT_STALE_DAYS else "red")


# --- Charts ---
def _money_axis(max_value, title=None):
    """Clean money ticks: in full under 10,000, compact (10K) above."""
    if max_value is not None and abs(max_value) >= 10_000:
        expr = "(datum.value < 0 ? '-' : '') + '$' + format(abs(datum.value) / 1000, ',.0f') + 'K'"
        return alt.Axis(title=title, labelExpr=expr, tickCount=5, grid=True)
    return alt.Axis(title=title, format="$,.0f", tickCount=5, grid=True)


def donut(df, center_value, center_label, height=270):
    """Part-to-whole ring. df: label, value, color (resolved hex), share (0-1).
    Segments keep df order; 2px surface-coloured gaps separate them."""
    surface = chrome("surface")
    base = alt.Chart(df).encode(
        theta=alt.Theta("value:Q", stack=True),
        order=alt.Order("order:Q"),
        color=alt.Color(
            "label:N", legend=None,
            scale=alt.Scale(domain=list(df["label"]), range=list(df["color"])),
        ),
        tooltip=[
            alt.Tooltip("label:N", title="Part"),
            alt.Tooltip("value:Q", title="Value (CAD)", format="$,.2f"),
            alt.Tooltip("share:Q", title="Share", format=".1%"),
        ],
    )
    arcs = base.mark_arc(innerRadius=82, outerRadius=122, stroke=surface, strokeWidth=2)
    text = pd.DataFrame({"value": [center_value], "label": [center_label]})
    big = alt.Chart(text).mark_text(
        fontSize=22, fontWeight=600, dy=-8, color=chrome("ink")
    ).encode(text="value:N")
    small = alt.Chart(text).mark_text(
        fontSize=12, dy=14, color=chrome("ink2")
    ).encode(text="label:N")
    return (arcs + big + small).properties(height=height)


def history_chart(df, view, height=320):
    """Portfolio over time. df: date, value, deposits, earnings.
    view 'Balance': value (accent line + wash) vs net deposits (grey line).
    view 'Earnings': value minus net deposits, against a zero rule."""
    nearest = alt.selection_point(
        nearest=True, on="pointerover", fields=["date"], empty=False, clear="pointerout"
    )
    tooltip = [
        alt.Tooltip("date:T", title="Date", format="%b %d, %Y"),
        alt.Tooltip("value:Q", title="Value", format="$,.2f"),
        alt.Tooltip("deposits:Q", title="Net deposits", format="$,.2f"),
        alt.Tooltip("earnings:Q", title="Earnings", format="$,.2f"),
    ]
    x_axis, _ = _time_axis(df["date"]) if len(df) else (alt.Axis(grid=False), None)
    base = alt.Chart(df).encode(x=alt.X("date:T", title=None, axis=x_axis))
    accent, grey = chrome("accent"), chrome("muted")

    if view == "Earnings":
        y_max = max(abs(df["earnings"].min()), abs(df["earnings"].max())) if len(df) else 0
        y = alt.Y("earnings:Q", axis=_money_axis(y_max))
        layers = [
            base.mark_area(color=accent, opacity=0.10).encode(y=y),
            alt.Chart(pd.DataFrame({"zero": [0]})).mark_rule(color=chrome("axis"), strokeWidth=1).encode(y="zero:Q"),
            base.mark_line(color=accent, strokeWidth=2, strokeJoin="round", strokeCap="round").encode(y=y),
            base.mark_point(filled=True, size=70, color=accent, stroke=chrome("surface"), strokeWidth=2).encode(
                y="earnings:Q",
                opacity=alt.when(nearest).then(alt.value(1)).otherwise(alt.value(0)),
            ),
        ]
    else:
        y_max = df["value"].max() if len(df) else 0
        long = df.melt(id_vars=["date"], value_vars=["value", "deposits"], var_name="series", value_name="amount")
        long["series"] = long["series"].map({"value": "Portfolio value", "deposits": "Net deposits"})
        color = alt.Color(
            "series:N", title=None,
            scale=alt.Scale(domain=["Portfolio value", "Net deposits"], range=[accent, grey]),
            legend=alt.Legend(orient="top", direction="horizontal", symbolType="stroke", symbolStrokeWidth=2, labelFontSize=12),
        )
        lines = alt.Chart(long).encode(
            x=alt.X("date:T", title=None, axis=x_axis),
            y=alt.Y("amount:Q", axis=_money_axis(y_max)),
            color=color,
        )
        layers = [
            base.mark_area(color=accent, opacity=0.10).encode(y=alt.Y("value:Q")),
            lines.mark_line(strokeWidth=2, strokeJoin="round", strokeCap="round"),
            lines.mark_point(filled=True, size=70, stroke=chrome("surface"), strokeWidth=2).encode(
                opacity=alt.when(nearest).then(alt.value(1)).otherwise(alt.value(0)),
            ),
        ]
    rule = base.mark_rule(color=chrome("ink2"), strokeWidth=1).encode(
        opacity=alt.when(nearest).then(alt.value(0.5)).otherwise(alt.value(0)),
        tooltip=tooltip,
    ).add_params(nearest)
    return alt.layer(*layers, rule).properties(height=height)


def _price_axis(hi):
    """Price ticks sized to the instrument: $140K, $2,400, $39.5, $0.0021."""
    if hi >= 10_000:
        expr = "'$' + format(datum.value / 1000, ',.1~f') + 'K'"
        return alt.Axis(labelExpr=expr, tickCount=5)
    if hi >= 1_000:
        return alt.Axis(format="$,.0f", tickCount=5)
    if hi >= 1:
        return alt.Axis(format="$,.2~f", tickCount=5)
    return alt.Axis(format="$.2~r", tickCount=5)


def _time_axis(ts):
    """(alt.Axis, tooltip format) for a series spanning ts: a label format
    sized to the span, with ticks on calendar boundaries so labels never
    repeat (e.g. two 'May 2026' ticks on a wide 1-year chart)."""
    span_days = (ts.max() - ts.min()).total_seconds() / 86400 if len(ts) > 1 else 0
    if span_days <= 2:
        fmt, ticks = "%H:%M", None
    elif span_days <= 10:
        fmt, ticks = "%b %d", {"interval": "day", "step": 1}
    elif span_days <= 120:
        fmt, ticks = "%b %d", None  # Vega's weekly ticks
    elif span_days <= 3 * 365:
        fmt, ticks = "%b %Y", {"interval": "month", "step": 1 if span_days <= 400 else 3}
    else:
        fmt, ticks = "%Y", {"interval": "year", "step": 1}
    axis = alt.Axis(grid=False, labelOverlap=True, format=fmt,
                    **({"tickCount": ticks} if ticks else {}))
    return axis, ("%b %d, %Y %H:%M" if span_days <= 10 else "%b %d, %Y")


def price_chart(hist, ref_price=None, ref_label=None, height=300):
    """Price area chart (hist: ts, price) with a crosshair; optional dashed
    reference line (e.g. your average cost) in the chart's currency."""
    nearest = alt.selection_point(
        nearest=True, on="pointerover", fields=["ts"], empty=False, clear="pointerout"
    )
    accent, surface = chrome("accent"), chrome("surface")
    lo, hi = hist["price"].min(), hist["price"].max()
    if ref_price is not None:
        lo, hi = min(lo, ref_price), max(hi, ref_price)
    pad = (hi - lo) * 0.08 or hi * 0.02 or 1
    y_scale = alt.Scale(domain=[max(lo - pad, 0), hi + pad], nice=False)
    x_axis, tip_fmt = _time_axis(hist["ts"])
    x = alt.X("ts:T", title=None, axis=x_axis)
    base = alt.Chart(hist).encode(
        x=x, y=alt.Y("price:Q", title=None, scale=y_scale, axis=_price_axis(hi)),
    )
    layers = [
        base.mark_area(color=accent, opacity=0.10, clip=True),
        base.mark_line(color=accent, strokeWidth=2, strokeJoin="round"),
        base.mark_point(filled=True, size=70, color=accent, stroke=surface, strokeWidth=2).encode(
            opacity=alt.when(nearest).then(alt.value(1)).otherwise(alt.value(0)),
        ),
    ]
    if ref_price is not None:
        ref = pd.DataFrame({"y": [ref_price], "label": [ref_label or ""]})
        layers.append(alt.Chart(ref).mark_rule(color=chrome("ink2"), strokeWidth=1, strokeDash=[4, 3]).encode(y="y:Q"))
        label = alt.Chart(ref).encode(y="y:Q", x=alt.value(6), text="label:N")
        # Surface-coloured halo first so the label stays legible over the price line.
        layers.append(label.mark_text(align="left", dy=-8, fontSize=11, color=surface,
                                      stroke=surface, strokeWidth=4, strokeJoin="round"))
        layers.append(label.mark_text(align="left", dy=-8, fontSize=11, color=chrome("ink2")))
    # Crosshair: an x-only rule spans the plot height without growing the chart.
    price_fmt = ",.2f" if hi >= 1 else ",.6~f"
    layers.append(
        alt.Chart(hist).mark_rule(color=chrome("ink2"), strokeWidth=1).encode(
            x="ts:T",
            opacity=alt.when(nearest).then(alt.value(0.5)).otherwise(alt.value(0)),
            tooltip=[
                alt.Tooltip("ts:T", title="Time", format=tip_fmt),
                alt.Tooltip("price:Q", title="Price", format=price_fmt),
            ],
        ).add_params(nearest)
    )
    return alt.layer(*layers).properties(height=height)


def target_bars(df, height=None):
    """Current vs target share per class. df: asset_class, current_pct,
    target_pct (may be NaN). Thin class-coloured bars, a dark tick at target."""
    classes = list(df["asset_class"])
    height = height or 46 * len(df) + 20
    y = alt.Y("asset_class:N", title=None, sort=classes, axis=alt.Axis(labelFontSize=12, ticks=False, domain=False))
    x_max = max(df["current_pct"].max(), df["target_pct"].fillna(0).max()) * 1.15 or 100
    x = alt.X("current_pct:Q", title=None, scale=alt.Scale(domain=[0, x_max]),
              axis=alt.Axis(format=".0f", labelExpr="datum.value + '%'", tickCount=5))
    tooltip = [
        alt.Tooltip("asset_class:N", title="Class"),
        alt.Tooltip("current_pct:Q", title="Current %", format=".1f"),
        alt.Tooltip("target_pct:Q", title="Target %", format=".1f"),
    ]
    bars = alt.Chart(df).mark_bar(size=18, cornerRadiusEnd=4).encode(
        y=y, x=x, color=alt.Color("asset_class:N", scale=class_scale(classes), legend=None), tooltip=tooltip,
    )
    # Label past whichever ends further right, the bar or the target tick, so
    # the two never overlap on small classes.
    label_df = df.assign(
        label_x=df[["current_pct", "target_pct"]].max(axis=1, skipna=True),
        label=df["current_pct"].map(lambda v: f"{v:.1f}%"),
    )
    labels = alt.Chart(label_df).mark_text(align="left", dx=8, fontSize=12, color=chrome("ink")).encode(
        y=y, x="label_x:Q", text="label:N",
    )
    ticks = alt.Chart(df.dropna(subset=["target_pct"])).mark_tick(
        thickness=3, size=30, color=chrome("ink")
    ).encode(y=y, x="target_pct:Q", tooltip=tooltip)
    return (bars + ticks + labels).properties(height=height)


def ranked_bars(df, by_class=True, height=None):
    """Parts ranked by value, largest first. df: label, value, share, and
    asset_class when by_class (bars wear their class colour, with a legend);
    otherwise one hue for every bar."""
    height = height or 30 * len(df) + (50 if by_class else 20)
    order = list(df["label"])
    y = alt.Y("label:N", title=None, sort=order, axis=alt.Axis(labelFontSize=12, ticks=False, domain=False, labelLimit=200))
    x = alt.X("value:Q", title=None, axis=_money_axis(df["value"].max()))
    tooltip = [
        alt.Tooltip("label:N", title="Name"),
        alt.Tooltip("value:Q", title="Value (CAD)", format="$,.2f"),
        alt.Tooltip("share:Q", title="Share", format=".1%"),
    ]
    if by_class:
        tooltip.insert(1, alt.Tooltip("asset_class:N", title="Class"))
        color = alt.Color("asset_class:N", scale=class_scale(list(df["asset_class"])), title=None,
                          legend=alt.Legend(orient="top", direction="horizontal", symbolType="square"))
    else:
        color = alt.value(chrome("accent"))
    bars = alt.Chart(df).mark_bar(size=16, cornerRadiusEnd=4).encode(
        y=y, x=x, color=color, tooltip=tooltip,
    )
    labels = alt.Chart(df).mark_text(align="left", dx=5, fontSize=11, color=chrome("ink2")).encode(
        y=y, x="value:Q", text=alt.Text("share:Q", format=".1%"),
    )
    return (bars + labels).properties(height=height)


def flow_bars(df, height=260):
    """Money in and out per month. df: month (first of month), asset_class,
    amount (bought positive, sold negative). Class-stacked bars, purchases
    above the zero rule and sales below, with 2px surface gaps."""
    classes = list(df["asset_class"])
    y_max = df.groupby("month")["amount"].apply(lambda s: s.clip(lower=0).sum()).max() if len(df) else 0
    data = df.assign(
        class_order=df["asset_class"].map(class_sort_key),
        flow=df["amount"].map(lambda v: "Bought" if v >= 0 else "Sold"),
    )
    bars = alt.Chart(data).mark_bar(stroke=chrome("surface"), strokeWidth=2).encode(
        x=alt.X("yearmonth(month):T", title=None,
                axis=alt.Axis(grid=False, format="%b %Y", labelOverlap=True, labelAngle=0)),
        y=alt.Y("sum(amount):Q", title=None, axis=_money_axis(y_max)),
        color=alt.Color("asset_class:N", scale=class_scale(classes), title=None,
                        legend=alt.Legend(orient="top", direction="horizontal", symbolType="square")),
        order=alt.Order("class_order:Q"),
        tooltip=[
            alt.Tooltip("yearmonth(month):T", title="Month", format="%B %Y"),
            alt.Tooltip("asset_class:N", title="Class"),
            alt.Tooltip("flow:N", title="Side"),
            alt.Tooltip("sum(amount):Q", title="Amount (CAD)", format="$,.2f"),
        ],
    )
    zero = alt.Chart(pd.DataFrame({"zero": [0]})).mark_rule(color=chrome("axis"), strokeWidth=1).encode(y="zero:Q")
    return alt.layer(bars, zero).properties(height=height)


# --- Layout helpers ---
def page_header(title, subtitle=None):
    st.title(title)
    if subtitle:
        st.caption(subtitle)


ROW_PX = 35  # st.dataframe row height (header row is the same)


def table_height(n_rows, max_rows=None):
    """st.dataframe height that shows every row (or max_rows of them) with no
    inner scrollbar."""
    shown = min(n_rows, max_rows) if max_rows else n_rows
    return ROW_PX * (shown + 1) + 3


def legend_table(rows, show_target=False, value_label="Value"):
    """Legend + figures for a part-to-whole chart, as a compact HTML table.
    rows: dicts with color, label, value, share (0-1) and optional target (%),
    drift (pts) and drift_tone. Labels stay in the theme's ink (the swatch
    carries the class colour); only the drift figure wears a status tone."""
    head = f"<th></th><th>{value_label}</th><th>Share</th>"
    if show_target:
        head += "<th>Target</th><th>Drift</th>"
    body = []
    for r in rows:
        cells = (
            f"<td>{swatch(r['color'])}{r['label']}</td>"
            f"<td class='n'>{cad(r['value'], 0)}</td>"
            f"<td class='n'><b>{r['share'] * 100:.1f}%</b></td>"
        )
        if show_target:
            target = r.get("target")
            drift = r.get("drift")
            style = f" style='{_tone_css(r.get('drift_tone'))};font-weight:600'" if r.get("drift_tone") else ""
            cells += f"<td class='n'>{'—' if target is None else f'{target:.0f}%'}</td>"
            cells += f"<td class='n'{style}>{'—' if drift is None else f'{drift:+.1f} pts'}</td>"
        body.append(f"<tr>{cells}</tr>")
    st.html(
        "<style>"
        ".lt{width:100%;border-collapse:collapse;font-size:0.92rem}"
        ".lt th{font-weight:400;opacity:.65;text-align:right;padding:4px 6px;font-size:.8rem}"
        ".lt th:first-child{text-align:left}"
        ".lt td{padding:7px 6px;border-top:1px solid rgba(128,128,128,.18)}"
        ".lt td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}"
        "</style>"
        f"<table class='lt'><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>"
    )


def sidebar_status(cfg):
    """Sidebar footer: how fresh the market data and the imported exports are,
    plus a refresh button (clears every cache, refetches everything)."""
    import prices
    from sources import shakepay, wealthsimple

    with st.sidebar:
        fetched = prices.market_data_time()
        st.caption(
            f"Market data as of {fetched:%H:%M} · refreshes every "
            f"{max(cfg['refresh_interval'] // 60, 1)} min"
        )
        if st.button("Refresh now", icon=":material/refresh:", width="stretch"):
            st.cache_data.clear()
            st.rerun()
        lines = []
        cash = wealthsimple.load_cash(cfg["ws_cash_csv_path"])
        if cash is not None and not cash.empty:
            lines.append(("Wealthsimple", max(cash["as_of"].astype(str))))
        sp = shakepay.export_as_of(cfg["shakepay_csv_path"])
        if sp:
            lines.append(("Shakepay", sp.isoformat()))
        if lines:
            st.caption("Exports")
            tones = []
            for name, as_of in lines:
                tone = freshness_tone(as_of)
                tones.append(tone)
                st.badge(
                    f"{name} · {days_ago(as_of)}", icon=_FRESH_ICON[tone], color=tone,
                    help=f"Data as of {friendly_date(as_of)}.",
                )
            if "red" in tones:
                st.caption(
                    f"An export is over {EXPORT_STALE_DAYS} days old. Import a fresh one "
                    "on Manage data."
                )


def open_asset(asset_id):
    """Jump to the asset detail page for asset_id."""
    st.session_state["selected_asset"] = asset_id
    st.switch_page("views/investment.py")
