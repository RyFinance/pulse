import unittest
from collections import Counter, defaultdict
from market import BAR, DAY, Candle
from backtest import (
    BASE,
    ENTRIES,
    FEE,
    HOLDS,
    SLIP,
    History,
    entry_index,
    summarize,
    trade_costs,
)


def bar(i, price):
    return Candle(i * BAR, price, price + 1, price - 1, price, 5e6, 3e6)


class BacktestTests(unittest.TestCase):
    def test_confirmation_and_pullback_require_following_open(self):
        bars = [bar(i, v) for i, v in enumerate((100, 102, 98, 99, 105))]
        self.assertEqual(entry_index(bars, 0, "Long", "Next open"), 1)
        self.assertEqual(entry_index(bars, 0, "Long", "Continuation"), 2)
        self.assertEqual(entry_index(bars, 0, "Long", "Pullback"), 3)
        self.assertIsNone(entry_index(bars, 0, "Short", "Continuation"))
        self.assertEqual(entry_index(bars, 0, "Short", "Pullback"), 2)
        self.assertIsNone(entry_index(bars[:2] + bars[3:], 0, "Long", "Pullback"))

    def test_costs_charge_both_notionals_and_funding_direction(self):
        for sign in (-1, 1):
            gross, net, fund = trade_costs(sign, 100, 120, 0.2)
            self.assertAlmostEqual(gross, sign * 20)
            a, b = 100 * (1 + sign * SLIP), 120 * (1 - sign * SLIP)
            self.assertAlmostEqual(
                net, 100 * (sign * (b - a - 0.2) - FEE * (a + b)) / a
            )
            self.assertAlmostEqual(fund, -sign * 0.2 / a * 100)

    def test_funding_bounds_gaps_and_exit_price(self):
        bars = [bar(i, 100 if i < 6 else 110) for i in range(8)]
        rates = [(i * BAR, 0.001, 100) for i in (0, 2, 4, 6)]
        hist = History(bars, rates)
        stop, gross, net, fund, proxy, early = hist.settle(0, 1, "Long")
        self.assertEqual(stop, DAY)
        self.assertAlmostEqual(gross, 10)
        self.assertAlmostEqual(fund, -0.3 / (100 * (1 + SLIP)) * 100)
        self.assertFalse(early)
        self.assertIsNone(
            History(bars, [rates[0], rates[1], rates[-1]]).settle(0, 1, "Long")
        )
        self.assertIsNone(History(bars[:4] + bars[5:], rates).settle(0, 1, "Long"))
        self.assertIsNone(History(bars, rates).settle(0, 7, "Long"))
        self.assertTrue(History(bars, rates, True).settle(0, 7, "Long")[-1])

    def test_test_returns_cannot_change_selected_rule(self):
        counts = defaultdict(list)
        for cap in (50, 100):
            for side in ("Long", "Short"):
                for mode in (*ENTRIES, BASE):
                    for days in HOLDS:
                        for period, n in (
                            ("Training", 100),
                            ("Validation", 30),
                            ("Test", 3),
                        ):
                            mean = (
                                days
                                if period == "Training"
                                else (2 if mode == "Pullback" else 1)
                            )
                            counts[cap, period, side, mode, days] = [mean] * n
        _, picked = summarize(counts, Counter())
        self.assertTrue(
            all(r["entry"] == "Pullback" and r["days"] == 14 for r in picked)
        )
        counts[50, "Test", "Long", "Continuation", 1] = [10000] * 20
        _, other = summarize(counts, Counter())
        self.assertEqual(
            [(r["entry"], r["days"]) for r in picked],
            [(r["entry"], r["days"]) for r in other],
        )


class ForwardTests(unittest.TestCase):
    def test_pending_restarts_duplicates_and_expiry(self):
        from entries import advance

        row = dict(
            stage="Fresh", rank=61, side="Short", symbol="XUSDT", close=100, score=71
        )
        plans = [dict(pool=100, side="Short", entry="Continuation", days=14)]

        def scan(t, close):
            return dict(as_of=t, observed=t + 1000, rows=[dict(row, close=close)])

        book = {}
        advance(book, scan(10 * BAR, 100), plans, {"XUSDT": [100, 61]})
        self.assertEqual(len(book["pending"]), 1)
        advance(book, scan(11 * BAR, 98), plans, {"XUSDT": [98, 61]})
        advance(book, scan(11 * BAR, 98), plans, {"XUSDT": [98, 61]})
        self.assertEqual(len(book["alerts"]), 1)
        self.assertEqual(book["alerts"][0]["exit_due"], 11 * BAR + 14 * DAY)
        self.assertEqual(book["pending"], [])
        second = {}
        advance(second, scan(10 * BAR, 100), plans, {"XUSDT": [100, 61]})
        advance(second, scan(12 * BAR, 98), plans, {"XUSDT": [98, 61]})
        self.assertEqual(second["alerts"], [])
