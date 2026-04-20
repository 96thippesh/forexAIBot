import unittest

from forex_bot.parser.signal_parser import ParsedSignal, SignalParser
from forex_bot.trading.paper_engine import check_risk_reward


class TestSignalParser(unittest.TestCase):
    def setUp(self) -> None:
        self.p = SignalParser()

    def test_basic_buy(self) -> None:
        s = self.p.parse("BUY EURUSD 1.0850 SL 1.0800 TP 1.0950")
        self.assertIsInstance(s, ParsedSignal)
        assert s is not None
        self.assertEqual(s.symbol, "EURUSD")
        self.assertEqual(s.side, "BUY")
        self.assertAlmostEqual(s.entry, 1.0850)
        self.assertAlmostEqual(s.sl, 1.0800)
        self.assertAlmostEqual(s.tp, 1.0950)

    def test_range_entry_midpoint(self) -> None:
        s = self.p.parse("SELL XAUUSD 2650-2640 SL 2660 TP 2600")
        self.assertIsNotNone(s)
        assert s is not None
        self.assertEqual(s.side, "SELL")
        self.assertAlmostEqual(s.entry, 2645.0)

    def test_rejects_garbage(self) -> None:
        self.assertIsNone(self.p.parse("buy eurusd now"))
        self.assertIsNone(self.p.parse(""))


class TestRiskReward(unittest.TestCase):
    def test_rr_gate(self) -> None:
        s = ParsedSignal("EURUSD", "BUY", 1.0, 0.9, 1.2)  # risk 0.1 reward 0.2 => rr 2
        self.assertTrue(check_risk_reward(s, 1.5).ok)
        self.assertFalse(check_risk_reward(s, 3.0).ok)


if __name__ == "__main__":
    unittest.main()
