import streamlit as st

import config
import ui

st.set_page_config(
    page_title="Portfolio",
    page_icon=":material/donut_large:",
    layout="wide",
    initial_sidebar_state="auto",
)

overview = st.Page("views/dashboard.py", title="Overview", icon=":material/space_dashboard:", default=True)
pages = st.navigation({
    "Portfolio": [
        overview,
        st.Page("views/holdings.py", title="Holdings", icon=":material/account_balance_wallet:"),
        st.Page("views/history.py", title="History", icon=":material/swap_vert:"),
        st.Page("views/plan.py", title="Plan & rebalance", icon=":material/balance:"),
        st.Page("views/tax.py", title="Tax", icon=":material/receipt_long:"),
        # Reached by selecting an asset anywhere (or ?asset=<id>); not in the menu.
        st.Page("views/investment.py", title="Asset details", icon=":material/insights:",
                url_path="asset", visibility="hidden"),
    ],
    "Markets": [
        st.Page("views/watchlist.py", title="Watchlist", icon=":material/visibility:"),
        st.Page("views/explore.py", title="Explore", icon=":material/travel_explore:"),
    ],
    "Data": [
        st.Page("views/data.py", title="Manage data", icon=":material/database:"),
    ],
})
# Tighter top margin than Streamlit's default (it leaves room for a header bar
# this app keeps empty).
st.html(
    "<style>[data-testid='stMainBlockContainer']{padding-top:3.25rem;padding-bottom:3rem}</style>"
)
ui.sidebar_status(config.load())
pages.run()

# Run: streamlit run app.py  (or: docker compose up -d --build)
