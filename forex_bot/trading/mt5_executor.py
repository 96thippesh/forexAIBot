"""MetaTrader 5 connectivity: quotes, spread, optional order placement."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Optional

logger = logging.getLogger(__name__)


@dataclass
class TickView:
    bid: float
    ask: float
    spread_points: float


def _select_type_filling(mt5: Any, symbol: str) -> int:
    """Pick a supported order filling mode for the symbol."""
    info = mt5.symbol_info(symbol)
    if info is None:
        return mt5.ORDER_FILLING_IOC
    mode = int(info.filling_mode)
    for candidate in (
        getattr(mt5, "ORDER_FILLING_FOK", 0),
        getattr(mt5, "ORDER_FILLING_IOC", 0),
        getattr(mt5, "ORDER_FILLING_RETURN", 0),
    ):
        if candidate and (mode & candidate) == candidate:
            return candidate
    return mt5.ORDER_FILLING_RETURN


class MT5Executor:
    """Thin wrapper around MetaTrader5 package with safe defaults."""

    def __init__(self) -> None:
        self._mt5: Any = None

    def _ensure(self) -> Any:
        if self._mt5 is None:
            try:
                import MetaTrader5 as mt5  # type: ignore
            except ImportError as e:
                raise RuntimeError(
                    "MetaTrader5 package is not installed. Official wheels target Windows "
                    "with a local MT5 terminal."
                ) from e
            self._mt5 = mt5
        return self._mt5

    def initialize(self) -> bool:
        mt5 = self._ensure()
        ok = mt5.initialize()
        if not ok:
            logger.error("MT5 initialize failed: %s", mt5.last_error())
        else:
            tinfo = mt5.terminal_info()
            logger.info("MT5 initialized (connected=%s)", getattr(tinfo, "connected", "?"))
        return bool(ok)

    def shutdown(self) -> None:
        if self._mt5 is None:
            return
        self._mt5.shutdown()
        logger.info("MT5 shutdown complete")

    def account_balance(self) -> Optional[float]:
        mt5 = self._ensure()
        info = mt5.account_info()
        if info is None:
            return None
        return float(info.balance)

    def estimate_loss_at_sl(
        self, symbol: str, side: str, entry: float, sl: float, volume: float
    ) -> Optional[float]:
        """Positive number: estimated loss in account currency if SL is hit from entry."""
        mt5 = self._ensure()
        info = mt5.symbol_info(symbol)
        if info is None:
            return None
        tick_size = float(info.trade_tick_size) or float(info.point) or 1e-10
        tick_value = float(info.trade_tick_value)
        direction = 1.0 if side.upper() == "BUY" else -1.0
        loss_ticks = abs(direction * (sl - entry)) / tick_size
        return float(loss_ticks * tick_value * float(volume))

    def symbol_select(self, symbol: str) -> bool:
        mt5 = self._ensure()
        if mt5.symbol_info(symbol) is None:
            logger.warning("Unknown symbol: %s", symbol)
            return False
        if not mt5.symbol_select(symbol, True):
            logger.error("symbol_select failed for %s: %s", symbol, mt5.last_error())
            return False
        return True

    def tick(self, symbol: str) -> Optional[TickView]:
        mt5 = self._ensure()
        t = mt5.symbol_info_tick(symbol)
        if t is None:
            logger.debug("No tick for %s", symbol)
            return None
        info = mt5.symbol_info(symbol)
        point = float(info.point) if info else 0.0
        spread_points = (t.ask - t.bid) / point if point > 0 else 0.0
        return TickView(bid=float(t.bid), ask=float(t.ask), spread_points=spread_points)

    def spread_points(self, symbol: str) -> Optional[float]:
        tick = self.tick(symbol)
        return tick.spread_points if tick else None

    def estimate_pnl_money(
        self, symbol: str, side: str, entry: float, exit_price: float, volume: float
    ) -> tuple[float, float]:
        """
        Approximate closed-trade PnL in account currency using tick metadata.

        Returns (pnl_money, pnl_points) where points use symbol point size.
        """
        mt5 = self._ensure()
        info = mt5.symbol_info(symbol)
        if info is None:
            return 0.0, 0.0
        point = float(info.point) or 1e-10
        tick_size = float(info.trade_tick_size) or point
        tick_value = float(info.trade_tick_value)
        direction = 1.0 if side.upper() == "BUY" else -1.0
        price_delta = direction * (exit_price - entry)
        ticks = price_delta / tick_size
        pnl_money = ticks * tick_value * float(volume)
        pnl_points = price_delta / point
        return float(pnl_money), float(pnl_points)

    def place_market_order(
        self,
        symbol: str,
        side: str,
        volume: float,
        sl: float,
        tp: float,
        comment: str = "forex_bot",
    ) -> Optional[int]:
        """
        Send a market order. Returns ticket or None.

        Caller must set ENABLE_REAL_TRADING and validate risk externally.
        """
        mt5 = self._ensure()
        if not self.symbol_select(symbol):
            return None
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            logger.error("No tick to price order for %s", symbol)
            return None
        info = mt5.symbol_info(symbol)
        if info is None:
            return None

        order_type = mt5.ORDER_TYPE_BUY if side.upper() == "BUY" else mt5.ORDER_TYPE_SELL
        price = float(tick.ask) if side.upper() == "BUY" else float(tick.bid)

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": float(volume),
            "type": order_type,
            "price": price,
            "sl": float(sl),
            "tp": float(tp),
            "deviation": 30,
            "magic": 900001,
            "comment": comment,
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": _select_type_filling(mt5, symbol),
        }
        result = mt5.order_send(request)
        if result is None:
            logger.error("order_send returned None: %s", mt5.last_error())
            return None
        if result.retcode != mt5.TRADE_RETCODE_DONE:
            logger.error(
                "order_send failed retcode=%s comment=%s",
                result.retcode,
                getattr(result, "comment", ""),
            )
            return None
        logger.info("Live order placed ticket=%s", result.order)
        return int(result.order)
