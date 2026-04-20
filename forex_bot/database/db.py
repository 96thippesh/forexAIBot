"""SQLite persistence for signals, trades, and performance snapshots."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Generator, Optional

from forex_bot import config


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or config.DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Generator[sqlite3.Connection, None, None]:
        with self._lock:
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS signals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    raw_message TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    entry REAL NOT NULL,
                    sl REAL NOT NULL,
                    tp REAL NOT NULL,
                    parsed_at TEXT NOT NULL,
                    accepted INTEGER NOT NULL,
                    reject_reason TEXT
                );

                CREATE TABLE IF NOT EXISTS trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    signal_id INTEGER NOT NULL,
                    mode TEXT NOT NULL,
                    status TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    entry_target REAL NOT NULL,
                    sl REAL NOT NULL,
                    tp REAL NOT NULL,
                    volume REAL NOT NULL,
                    entry_fill_price REAL,
                    exit_price REAL,
                    result TEXT,
                    pnl REAL,
                    pnl_points REAL,
                    opened_at TEXT,
                    closed_at TEXT,
                    mt5_ticket INTEGER,
                    FOREIGN KEY(signal_id) REFERENCES signals(id)
                );

                CREATE TABLE IF NOT EXISTS performance_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    log_date TEXT NOT NULL,
                    total_trades INTEGER NOT NULL,
                    wins INTEGER NOT NULL,
                    losses INTEGER NOT NULL,
                    win_rate REAL NOT NULL,
                    net_pnl REAL NOT NULL,
                    max_drawdown REAL NOT NULL,
                    avg_rr REAL NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(log_date)
                );

                CREATE INDEX IF NOT EXISTS idx_trades_status ON trades(status);
                CREATE INDEX IF NOT EXISTS idx_signals_parsed ON signals(parsed_at);
                """
            )

    def insert_signal(
        self,
        raw_message: str,
        symbol: str,
        side: str,
        entry: float,
        sl: float,
        tp: float,
        accepted: bool,
        reject_reason: Optional[str] = None,
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO signals (
                    raw_message, symbol, side, entry, sl, tp, parsed_at, accepted, reject_reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    raw_message,
                    symbol,
                    side,
                    entry,
                    sl,
                    tp,
                    _utc_now(),
                    int(accepted),
                    reject_reason,
                ),
            )
            return int(cur.lastrowid)

    def update_signal_decision(
        self, signal_id: int, accepted: bool, reject_reason: Optional[str]
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE signals
                SET accepted = ?, reject_reason = ?
                WHERE id = ?
                """,
                (int(accepted), reject_reason, signal_id),
            )

    def insert_trade(
        self,
        signal_id: int,
        mode: str,
        status: str,
        symbol: str,
        side: str,
        entry_target: float,
        sl: float,
        tp: float,
        volume: float,
        mt5_ticket: Optional[int] = None,
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO trades (
                    signal_id, mode, status, symbol, side,
                    entry_target, sl, tp, volume, mt5_ticket
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    signal_id,
                    mode,
                    status,
                    symbol,
                    side,
                    entry_target,
                    sl,
                    tp,
                    volume,
                    mt5_ticket,
                ),
            )
            return int(cur.lastrowid)

    def update_trade_open(
        self,
        trade_id: int,
        entry_fill_price: float,
        opened_at: Optional[str] = None,
    ) -> None:
        opened_at = opened_at or _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE trades
                SET status = 'open', entry_fill_price = ?, opened_at = ?
                WHERE id = ?
                """,
                (entry_fill_price, opened_at, trade_id),
            )

    def update_trade_closed(
        self,
        trade_id: int,
        exit_price: float,
        result: str,
        pnl: float,
        pnl_points: float,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE trades
                SET status = 'closed', exit_price = ?, result = ?, pnl = ?,
                    pnl_points = ?, closed_at = ?
                WHERE id = ?
                """,
                (exit_price, result, pnl, pnl_points, _utc_now(), trade_id),
            )

    def update_trade_status(self, trade_id: int, status: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE trades SET status = ? WHERE id = ?",
                (status, trade_id),
            )

    def open_trades(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM trades WHERE status IN ('pending_entry', 'open')"
            ).fetchall()
            return [dict(r) for r in rows]

    def upsert_performance_log(self, metrics: dict[str, Any]) -> None:
        log_date = metrics["log_date"]
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO performance_logs (
                    log_date, total_trades, wins, losses, win_rate, net_pnl,
                    max_drawdown, avg_rr, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(log_date) DO UPDATE SET
                    total_trades = excluded.total_trades,
                    wins = excluded.wins,
                    losses = excluded.losses,
                    win_rate = excluded.win_rate,
                    net_pnl = excluded.net_pnl,
                    max_drawdown = excluded.max_drawdown,
                    avg_rr = excluded.avg_rr,
                    created_at = excluded.created_at
                """,
                (
                    log_date,
                    metrics["total_trades"],
                    metrics["wins"],
                    metrics["losses"],
                    metrics["win_rate"],
                    metrics["net_pnl"],
                    metrics["max_drawdown"],
                    metrics["avg_rr"],
                    _utc_now(),
                ),
            )

    def recent_trades(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM trades ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_trade(self, trade_id: int) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM trades WHERE id = ?", (trade_id,)).fetchone()
            return dict(row) if row else None

    def closed_trades_since(self, start_iso: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM trades
                WHERE status = 'closed' AND closed_at >= ?
                ORDER BY closed_at ASC
                """,
                (start_iso,),
            ).fetchall()
            return [dict(r) for r in rows]
