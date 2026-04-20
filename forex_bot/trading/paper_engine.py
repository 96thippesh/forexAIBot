"""Paper trade simulation: wait for entry, then monitor SL/TP with spread buffer."""

from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable, Optional

from forex_bot import config
from forex_bot.database.db import Database
from forex_bot.parser.signal_parser import ParsedSignal
from forex_bot.trading.mt5_executor import MT5Executor, TickView

logger = logging.getLogger(__name__)

TickFn = Callable[[str], Optional[TickView]]
UpdateFn = Callable[[str], Awaitable[None]]


class RiskCheck:
    __slots__ = ("ok", "reason")

    def __init__(self, ok: bool, reason: str = "") -> None:
        self.ok = ok
        self.reason = reason


def check_risk_reward(signal: ParsedSignal, min_rr: float) -> RiskCheck:
    reward = abs(signal.tp - signal.entry)
    risk = abs(signal.entry - signal.sl)
    if risk <= 0:
        return RiskCheck(False, "invalid risk (entry == SL)")
    rr = reward / risk
    if rr < min_rr:
        return RiskCheck(False, f"RR {rr:.2f} < min {min_rr:.2f}")
    return RiskCheck(True)


def _spread_ok(max_spread: int, spread_points: Optional[float]) -> RiskCheck:
    if spread_points is None:
        return RiskCheck(False, "no spread / tick data")
    if spread_points > max_spread:
        return RiskCheck(False, f"spread {spread_points:.1f} > max {max_spread}")
    return RiskCheck(True)


class PaperTradingEngine:
    def __init__(
        self,
        db: Database,
        mt5: MT5Executor,
        *,
        min_rr: float | None = None,
        max_spread_points: int | None = None,
        lot_size: float | None = None,
        poll_interval: float | None = None,
        spread_buffer_multiplier: float | None = None,
        entry_tolerance: float | None = None,
    ) -> None:
        self.db = db
        self.mt5 = mt5
        self.min_rr = min_rr if min_rr is not None else config.MIN_RISK_REWARD
        self.max_spread_points = (
            max_spread_points if max_spread_points is not None else config.MAX_SPREAD_POINTS
        )
        self.lot_size = lot_size if lot_size is not None else config.LOT_SIZE
        self.poll_interval = (
            poll_interval if poll_interval is not None else config.PRICE_POLL_INTERVAL_SEC
        )
        self.spread_buffer_multiplier = (
            spread_buffer_multiplier
            if spread_buffer_multiplier is not None
            else config.SPREAD_BUFFER_MULTIPLIER
        )
        self.entry_tolerance = (
            entry_tolerance if entry_tolerance is not None else config.ENTRY_TOUCH_TOLERANCE
        )

    def validate_signal(self, signal: ParsedSignal, spread_points: Optional[float]) -> RiskCheck:
        rr = check_risk_reward(signal, self.min_rr)
        if not rr.ok:
            return rr
        return _spread_ok(self.max_spread_points, spread_points)

    @staticmethod
    def _mid(t: TickView) -> float:
        return (t.bid + t.ask) / 2.0

    def _entry_triggered(self, signal: ParsedSignal, t: TickView) -> bool:
        mid = self._mid(t)
        spread = max(t.ask - t.bid, 1e-12)
        # Touch band: explicit tolerance or a small fraction of spread (handles XAU vs FX)
        band = max(float(self.entry_tolerance), spread * 0.15)
        return abs(mid - signal.entry) <= band

    async def simulate_trade(
        self,
        signal_id: int,
        signal: ParsedSignal,
        *,
        tick_fn: Optional[TickFn] = None,
        on_update: Optional[UpdateFn] = None,
    ) -> int:
        """
        Simulate trade lifecycle and persist results.

        Returns trade_id.
        """
        tick_fn = tick_fn or self.mt5.tick

        async def notify(msg: str) -> None:
            logger.info(msg)
            if on_update:
                await on_update(msg)

        t0 = tick_fn(signal.symbol)
        spread_pts = t0.spread_points if t0 else None
        validation = self.validate_signal(signal, spread_pts)
        if not validation.ok:
            trade_id = self.db.insert_trade(
                signal_id,
                "paper",
                "rejected",
                signal.symbol,
                signal.side,
                signal.entry,
                signal.sl,
                signal.tp,
                self.lot_size,
            )
            await notify(f"PAPER reject: {validation.reason} (trade_id={trade_id})")
            return trade_id

        trade_id = self.db.insert_trade(
            signal_id,
            "paper",
            "pending_entry",
            signal.symbol,
            signal.side,
            signal.entry,
            signal.sl,
            signal.tp,
            self.lot_size,
        )
        await notify(
            f"PAPER pending entry trade_id={trade_id} {signal.side} {signal.symbol} @ {signal.entry}"
        )

        entry_fill = signal.entry
        while True:
            t = tick_fn(signal.symbol)
            if t is None:
                await notify("No tick; waiting...")
                await asyncio.sleep(self.poll_interval)
                continue
            if self._entry_triggered(signal, t):
                entry_fill = self._mid(t)
                self.db.update_trade_open(trade_id, entry_fill)
                await notify(f"PAPER filled @ {entry_fill} (trade_id={trade_id})")
                break
            await asyncio.sleep(self.poll_interval)

        # Monitor exit with spread-buffered SL
        while True:
            t = tick_fn(signal.symbol)
            if t is None:
                await asyncio.sleep(self.poll_interval)
                continue
            spread_price = max(t.ask - t.bid, 0.0)
            buffer = spread_price * float(self.spread_buffer_multiplier)

            if signal.side == "BUY":
                eff_sl = signal.sl - buffer
                eff_tp = signal.tp
                if t.bid <= eff_sl:
                    exit_price = float(t.bid)
                    pnl_money, pnl_pts = self.mt5.estimate_pnl_money(
                        signal.symbol, "BUY", entry_fill, exit_price, self.lot_size
                    )
                    self.db.update_trade_closed(trade_id, exit_price, "loss", pnl_money, pnl_pts)
                    await notify(f"PAPER SL hit bid={t.bid} pnl={pnl_money:.2f}")
                    return trade_id
                if t.bid >= eff_tp:
                    exit_price = float(t.bid)
                    pnl_money, pnl_pts = self.mt5.estimate_pnl_money(
                        signal.symbol, "BUY", entry_fill, exit_price, self.lot_size
                    )
                    self.db.update_trade_closed(trade_id, exit_price, "win", pnl_money, pnl_pts)
                    await notify(f"PAPER TP hit bid={t.bid} pnl={pnl_money:.2f}")
                    return trade_id
            else:  # SELL
                eff_sl = signal.sl + buffer
                eff_tp = signal.tp
                if t.ask >= eff_sl:
                    exit_price = float(t.ask)
                    pnl_money, pnl_pts = self.mt5.estimate_pnl_money(
                        signal.symbol, "SELL", entry_fill, exit_price, self.lot_size
                    )
                    self.db.update_trade_closed(trade_id, exit_price, "loss", pnl_money, pnl_pts)
                    await notify(f"PAPER SL hit ask={t.ask} pnl={pnl_money:.2f}")
                    return trade_id
                if t.ask <= eff_tp:
                    exit_price = float(t.ask)
                    pnl_money, pnl_pts = self.mt5.estimate_pnl_money(
                        signal.symbol, "SELL", entry_fill, exit_price, self.lot_size
                    )
                    self.db.update_trade_closed(trade_id, exit_price, "win", pnl_money, pnl_pts)
                    await notify(f"PAPER TP hit ask={t.ask} pnl={pnl_money:.2f}")
                    return trade_id

            await asyncio.sleep(self.poll_interval)
