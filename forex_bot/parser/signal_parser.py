"""Parse structured forex signals from Telegram plain text."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ParsedSignal:
    symbol: str
    side: str  # BUY or SELL
    entry: float
    sl: float
    tp: float


# Clean format: BUY EURUSD 1.0850 SL 1.0800 TP 1.0950
# Optional range: BUY EURUSD 1.0848-1.0852 SL 1.0800 TP 1.0950 (uses midpoint)
_SIGNAL_RE = re.compile(
    r"""
    ^\s*
    (?P<side>BUY|SELL)\s+
    (?P<symbol>[A-Za-z]{6}|[A-Za-z]{4,10})\s+
    (?P<entry>
        \d+(?:\.\d+)?(?:\s*-\s*\d+(?:\.\d+)?)?
    )\s+
    SL\s+(?P<sl>\d+(?:\.\d+)?)\s+
    TP\s+(?P<tp>\d+(?:\.\d+)?)
    \s*$
    """,
    re.IGNORECASE | re.VERBOSE,
)


def _parse_price_range(entry_str: str) -> Optional[float]:
    entry_str = entry_str.strip()
    if "-" in entry_str:
        parts = [p.strip() for p in entry_str.split("-", 1)]
        if len(parts) != 2:
            return None
        try:
            a = float(parts[0])
            b = float(parts[1])
        except ValueError:
            return None
        return (a + b) / 2.0
    try:
        return float(entry_str)
    except ValueError:
        return None


def _normalize_symbol(raw: str) -> str:
    s = raw.upper().replace("/", "").replace(".", "")
    if len(s) == 6 and s.isalpha():
        return s
    # Common metals / indices style e.g. XAUUSD
    if s.isalnum() and 4 <= len(s) <= 10:
        return s
    return s


class SignalParser:
    """Strict parser: only clearly structured messages become signals."""

    def parse(self, message: str) -> Optional[ParsedSignal]:
        if not message or not message.strip():
            return None
        m = _SIGNAL_RE.match(message.strip())
        if not m:
            return None
        side = m.group("side").upper()
        symbol = _normalize_symbol(m.group("symbol"))
        entry = _parse_price_range(m.group("entry"))
        try:
            sl = float(m.group("sl"))
            tp = float(m.group("tp"))
        except ValueError:
            return None
        if entry is None:
            return None
        if entry <= 0 or sl <= 0 or tp <= 0:
            return None
        return ParsedSignal(symbol=symbol, side=side, entry=entry, sl=sl, tp=tp)
