"""
Streamlit dashboard: open trades, recent history, daily metrics.

Run from repo root:
  streamlit run forex_bot/dashboard_streamlit.py
"""

from __future__ import annotations

from datetime import date, datetime, timezone

import pandas as pd
import streamlit as st

from forex_bot import config
from forex_bot.analytics.performance import PerformanceAnalytics
from forex_bot.database.db import Database

st.set_page_config(page_title="Forex Bot Monitor", layout="wide")
st.title("Telegram → MT5 bot (paper / live)")

db = Database()
analytics = PerformanceAnalytics(db)

open_rows = db.open_trades()
recent = db.recent_trades(50)

col1, col2 = st.columns(2)
with col1:
    st.subheader("Open / pending")
    st.dataframe(pd.DataFrame(open_rows), use_container_width=True)
with col2:
    st.subheader("Recent trades")
    st.dataframe(pd.DataFrame(recent), use_container_width=True)

today = datetime.now(timezone.utc).date()
metrics = analytics.compute_metrics(db.closed_trades_since(f"{today.isoformat()}T00:00:00+00:00"))

st.subheader("Today (UTC closed trades)")
mcols = st.columns(5)
mcols[0].metric("Total", metrics["total_trades"])
mcols[1].metric("Win rate", f"{metrics['win_rate']:.1f}%")
mcols[2].metric("Net PnL", f"{metrics['net_pnl']:.2f}")
mcols[3].metric("Max DD", f"{metrics['max_drawdown']:.2f}")
mcols[4].metric("Avg RR", f"{metrics['avg_rr']:.2f}")

st.caption(f"DB: {config.DB_PATH}")
