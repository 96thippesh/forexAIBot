"""
Run the Telegram listener with paper simulation and optional MT5 execution.

Prerequisites:
  - MetaTrader 5 terminal running and logged in
  - Python environment with Telethon + MetaTrader5 installed
  - `.env` configured (see `.env.example`)

Usage:
  python -m forex_bot.main
"""

from __future__ import annotations

import asyncio
import logging
import sys
from datetime import datetime, timedelta, timezone

from forex_bot import config
from forex_bot.analytics.performance import PerformanceAnalytics
from forex_bot.database.db import Database
from forex_bot.parser.signal_parser import SignalParser
from forex_bot.telegram.listener import TelegramSignalListener
from forex_bot.trading.mt5_executor import MT5Executor
from forex_bot.trading.paper_engine import PaperTradingEngine


def setup_logging() -> None:
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = config.LOG_DIR / "forex_bot.log"
    fmt = "%(asctime)s %(levelname)s [%(name)s] %(message)s"
    handlers: list[logging.Handler] = [
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(log_path, encoding="utf-8"),
    ]
    logging.basicConfig(level=logging.INFO, format=fmt, handlers=handlers)


def _fmt_signal(s) -> str:
    return f"{s.side} {s.symbol} entry={s.entry} SL={s.sl} TP={s.tp}"


async def handle_message(
    raw: str,
    *,
    parser: SignalParser,
    db: Database,
    engine: PaperTradingEngine,
    mt5: MT5Executor,
    analytics: PerformanceAnalytics,
    console_lock: asyncio.Lock,
) -> None:
    async def println(msg: str) -> None:
        async with console_lock:
            print(msg, flush=True)

    parsed = parser.parse(raw)
    if parsed is None:
        await println(f"SKIP (unparseable): {raw[:120]!r}")
        return

    await println(f"SIGNAL parsed: {_fmt_signal(parsed)}")

    sid = db.insert_signal(
        raw,
        parsed.symbol,
        parsed.side,
        parsed.entry,
        parsed.sl,
        parsed.tp,
        False,
        None,
    )

    if not mt5.symbol_select(parsed.symbol):
        db.update_signal_decision(sid, False, "symbol not available in MT5")
        await println(f"REJECTED (symbol): signal_id={sid}")
        return

    tick = mt5.tick(parsed.symbol)
    spread_pts = tick.spread_points if tick else None
    v = engine.validate_signal(parsed, spread_pts)
    if not v.ok:
        db.update_signal_decision(sid, False, v.reason)
        await println(f"REJECTED ({v.reason}): signal_id={sid}")
        return

    balance = mt5.account_balance()
    if balance is not None and config.RISK_PERCENT > 0:
        loss = mt5.estimate_loss_at_sl(
            parsed.symbol, parsed.side, parsed.entry, parsed.sl, config.LOT_SIZE
        )
        if loss is not None:
            max_loss = balance * (config.RISK_PERCENT / 100.0)
            if loss > max_loss:
                reason = f"risk too high: est_loss={loss:.2f} > max={max_loss:.2f}"
                db.update_signal_decision(sid, False, reason)
                await println(f"REJECTED (risk cap): signal_id={sid}")
                return

    db.update_signal_decision(sid, True, None)
    await println(f"ACCEPTED signal_id={sid}")

    async def on_paper_update(msg: str) -> None:
        await println(msg)

    asyncio.create_task(engine.simulate_trade(sid, parsed, on_update=on_paper_update))

    if config.ENABLE_REAL_TRADING:
        ticket = mt5.place_market_order(
            parsed.symbol,
            parsed.side,
            config.LOT_SIZE,
            parsed.sl,
            parsed.tp,
            comment=f"sig{sid}",
        )
        if ticket is None:
            await println("LIVE order failed (see logs)")
        else:
            tid = db.insert_trade(
                sid,
                "live",
                "open",
                parsed.symbol,
                parsed.side,
                parsed.entry,
                parsed.sl,
                parsed.tp,
                config.LOT_SIZE,
                mt5_ticket=ticket,
            )
            fill = mt5.tick(parsed.symbol)
            mid = (fill.bid + fill.ask) / 2 if fill else parsed.entry
            db.update_trade_open(tid, mid)
            await println(f"LIVE order opened trade_id={tid} ticket={ticket}")


async def daily_summary_loop(analytics: PerformanceAnalytics, console_lock: asyncio.Lock) -> None:
    while True:
        now = datetime.now(timezone.utc)
        next_midnight = (now.date() + timedelta(days=1))
        target = datetime(
            next_midnight.year,
            next_midnight.month,
            next_midnight.day,
            tzinfo=timezone.utc,
        )
        await asyncio.sleep(max((target - now).total_seconds(), 1.0))
        metrics = analytics.persist_daily()
        async with console_lock:
            print(
                "\n=== DAILY performance summary (UTC) ===\n"
                f"trades={metrics['total_trades']} win_rate={metrics['win_rate']:.1f}% "
                f"net_pnl={metrics['net_pnl']:.2f} max_dd={metrics['max_drawdown']:.2f} "
                f"avg_rr={metrics['avg_rr']:.2f}\n",
                flush=True,
            )


async def async_main() -> None:
    setup_logging()
    log = logging.getLogger("forex_bot.main")

    errs = config.validate_config()
    if errs:
        for e in errs:
            log.error("Config error: %s", e)
        raise SystemExit(1)

    db = Database()
    mt5 = MT5Executor()
    if not mt5.initialize():
        raise SystemExit("MT5 failed to initialize. Is the terminal running?")

    parser = SignalParser()
    engine = PaperTradingEngine(db, mt5)
    analytics = PerformanceAnalytics(db)
    console_lock = asyncio.Lock()

    # Startup summary
    metrics = analytics.persist_daily()
    async with console_lock:
        print(
            f"Startup daily metrics (UTC): trades={metrics['total_trades']} "
            f"win_rate={metrics['win_rate']:.1f}% net_pnl={metrics['net_pnl']:.2f}\n"
            f"ENABLE_REAL_TRADING={config.ENABLE_REAL_TRADING} LOT={config.LOT_SIZE} "
            f"RISK_PERCENT={config.RISK_PERCENT}\n",
            flush=True,
        )

    asyncio.create_task(daily_summary_loop(analytics, console_lock))

    async def on_raw(text: str) -> None:
        try:
            await handle_message(
                text,
                parser=parser,
                db=db,
                engine=engine,
                mt5=mt5,
                analytics=analytics,
                console_lock=console_lock,
            )
        except Exception:
            log.exception("handler error")

    listener = TelegramSignalListener(on_raw)
    await listener.run_forever()


def main() -> None:
    asyncio.run(async_main())


if __name__ == "__main__":
    main()
