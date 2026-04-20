"""Performance metrics from closed trades (Pandas)."""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any, Optional

import pandas as pd

from forex_bot.database.db import Database

logger = logging.getLogger(__name__)


def _parse_dt(value: Optional[str]) -> Optional[pd.Timestamp]:
    if not value:
        return None
    return pd.to_datetime(value, utc=True)


class PerformanceAnalytics:
    def __init__(self, db: Database) -> None:
        self.db = db

    def closed_trades_dataframe(self, trades: list[dict[str, Any]]) -> pd.DataFrame:
        if not trades:
            return pd.DataFrame()
        df = pd.DataFrame(trades)
        if "closed_at" in df.columns:
            df["closed_at"] = pd.to_datetime(df["closed_at"], utc=True, errors="coerce")
        for col in ("pnl", "entry_target", "sl", "tp", "entry_fill_price", "exit_price"):
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")
        return df

    def compute_metrics(self, trades: list[dict[str, Any]]) -> dict[str, Any]:
        df = self.closed_trades_dataframe(trades)
        if df.empty:
            return {
                "total_trades": 0,
                "wins": 0,
                "losses": 0,
                "win_rate": 0.0,
                "net_pnl": 0.0,
                "max_drawdown": 0.0,
                "avg_rr": 0.0,
            }

        pnl = df["pnl"].fillna(0.0)
        wins = int((df["result"] == "win").sum())
        losses = int((df["result"] == "loss").sum())
        total = int(len(df))
        win_rate = (wins / total * 100.0) if total else 0.0
        net_pnl = float(pnl.sum())

        equity = pnl.cumsum()
        running_max = equity.cummax()
        drawdown = equity - running_max
        max_drawdown = float(drawdown.min()) if not drawdown.empty else 0.0

        rr_list: list[float] = []
        for _, row in df.iterrows():
            et = row.get("entry_target")
            sl = row.get("sl")
            tp = row.get("tp")
            side = str(row.get("side", "")).upper()
            if et is None or sl is None or tp is None:
                continue
            risk = abs(float(et) - float(sl))
            reward = abs(float(tp) - float(et))
            if risk <= 0:
                continue
            rr = reward / risk
            # For losses, realized RR is negative; keep magnitude for "planned RR" stats
            rr_list.append(rr)

        avg_rr = float(sum(rr_list) / len(rr_list)) if rr_list else 0.0

        return {
            "total_trades": total,
            "wins": wins,
            "losses": losses,
            "win_rate": win_rate,
            "net_pnl": net_pnl,
            "max_drawdown": max_drawdown,
            "avg_rr": avg_rr,
        }

    def daily_summary(self, day: Optional[date] = None) -> dict[str, Any]:
        day = day or datetime.now(timezone.utc).date()
        start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc).isoformat()
        trades = self.db.closed_trades_since(start)
        metrics = self.compute_metrics(trades)
        metrics["log_date"] = day.isoformat()
        logger.info(
            "Daily summary %s: trades=%s win_rate=%.1f%% net_pnl=%.2f max_dd=%.2f avg_rr=%.2f",
            day,
            metrics["total_trades"],
            metrics["win_rate"],
            metrics["net_pnl"],
            metrics["max_drawdown"],
            metrics["avg_rr"],
        )
        return metrics

    def persist_daily(self, day: Optional[date] = None) -> dict[str, Any]:
        metrics = self.daily_summary(day)
        self.db.upsert_performance_log(metrics)
        return metrics
