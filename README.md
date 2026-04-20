# forexAIBot

Local **Telegram → MetaTrader 5** listener that parses structured forex signals, **paper-trades** them against live ticks, optionally sends **real market orders**, and stores results in **SQLite** for analytics.

## Layout

```text
forex_bot/
  main.py                 # asyncio entrypoint
  config.py               # env-driven settings
  __main__.py             # python -m forex_bot
  requirements.txt      # Linux/macOS / CI (no MT5 wheel)
  requirements-windows.txt
  telegram/listener.py
  parser/signal_parser.py
  trading/paper_engine.py
  trading/mt5_executor.py
  database/db.py
  analytics/performance.py
  dashboard_streamlit.py
  logs/                   # runtime logs
  data/                   # SQLite default location
```

## Prerequisites

1. **MetaTrader 5** terminal installed, running, and logged into a broker account (Windows is the supported platform for the official `MetaTrader5` Python wheel).
2. **Telegram API** credentials from [my.telegram.org](https://my.telegram.org).
3. **Python 3.10+**

## Setup

```bash
cd /path/to/repo
python -m venv .venv
# Windows (includes MetaTrader5):
.venv\Scripts\pip install -r forex_bot/requirements-windows.txt
# Linux/macOS (paper-only / dev without MT5 wheel):
.venv/bin/pip install -r forex_bot/requirements.txt
```

Copy `.env.example` to `.env` in the **repository root** and fill in values:

- `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `CHANNEL_USERNAME` (channel username like `mysignals` or `@mysignals`)
- `ENABLE_REAL_TRADING` (`true` / `false`)
- `LOT_SIZE`, `RISK_PERCENT`, `MIN_RISK_REWARD`, `MAX_SPREAD_POINTS`

On first Telethon login you will be prompted for your phone number and login code; a `.session` file is created next to the working directory.

## Run the bot

From the repository root (so `forex_bot` is importable):

```bash
python -m forex_bot.main
```

Expected console flow per message:

- Parsed signal line or `SKIP` if the text does not match the strict template
- `ACCEPTED` / `REJECTED` with reason (spread, risk-reward, risk cap, symbol missing)
- Paper engine updates: pending entry → fill → SL/TP outcome

Logs also go to `forex_bot/logs/forex_bot.log`.

## Signal format (strict)

Only messages matching this pattern are parsed:

```text
BUY EURUSD 1.0850 SL 1.0800 TP 1.0950
SELL XAUUSD 2650.50 SL 2660.00 TP 2620.00
```

Optional entry range (midpoint used):

```text
BUY EURUSD 1.0848-1.0852 SL 1.0800 TP 1.0950
```

Everything else is ignored.

## Paper engine behavior

- Waits until **mid-price** is within a small band of the signal entry (spread-relative, plus optional `ENTRY_TOUCH_TOLERANCE`).
- Fills at **mid** when triggered, then monitors **bid** (buy) / **ask** (sell) against SL/TP.
- Widens SL by `spread * SPREAD_BUFFER_MULTIPLIER` to approximate spread cost on stop hits.
- Stores closed trades with estimated **PnL in account currency** using MT5 symbol tick value metadata.

## Optional live trading

Set `ENABLE_REAL_TRADING=true` in `.env`. The bot still runs the paper simulation, and additionally sends a **market** order via `order_send()` with your configured SL/TP.

**Warning:** Live trading can lose money. Verify symbol names, lot sizing, and broker constraints before enabling.

## Streamlit dashboard (bonus)

```bash
streamlit run forex_bot/dashboard_streamlit.py
```

Shows open/pending trades, recent history, and same-day closed-trade metrics.

## Database

SQLite schema (`signals`, `trades`, `performance_logs`) is created automatically. Default path: `forex_bot/data/trading.db` (override with `DB_PATH`).

## Notes

- The official `MetaTrader5` package is distributed for **Windows**; on Linux you can edit code against stubs but live ticks/orders require Windows + MT5.
- This project is for **local** use; it does not assume cloud hosting.
