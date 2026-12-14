import unittest
from unittest.mock import patch

from market import BAR, Candle, candles
from replay import outcome, replay_symbol, totals
from signals import HORIZON, LOOKBACK, evaluate, tail_history


def sample(n, close=100):
    return [Candle(i * BAR, close, close + 1, close - 1, close, 2e6, 1e6) for i in range(n)]


class SwingTests(unittest.TestCase):
    def test_both_directions_and_extension(self):
        btc = {b.t: 500 for b in sample(LOOKBACK)}
        for close, side, stage in [(109, "Long", "Fresh"), (91, "Short", "Fresh"),
                                   (131, "Long", "Extended"), (69, "Short", "Extended")]:
            bars = sample(LOOKBACK)
            t = bars[-1].t
            bars[-1] = Candle(t, 100, max(close, 101), min(close, 99),
                              close, 8e6, 6e6 if close > 100 else 2e6)
            result = evaluate(bars, btc)
            self.assertEqual((result["side"], result["stage"]), (side, stage))
            self.assertEqual(result["score"], sum(result["parts"].values()))
            self.assertIsNone(evaluate(bars, {}))
            self.assertIsNone(evaluate(bars[:4] + bars[5:], btc))

    def test_low_turnover_is_ineligible(self):
        bars = [Candle(i * BAR, 100, 101, 99, 100, 500, 250) for i in range(LOOKBACK)]
        self.assertIsNone(evaluate(bars, {b.t: 50 for b in bars}))

    def test_next_open_and_incomplete_horizons(self):
        bars = sample(HORIZON)
        bars[0] = Candle(0, 200, 300, 80, 100, 2e6, 1e6)
        self.assertEqual(outcome("Long", bars, 0)["best"], 50)
        self.assertEqual(outcome("Short", bars, 0)["best"], 60)
        partial = outcome("Long", bars[:1] + bars[2:], 0)
        self.assertEqual(partial["bars"], 1)
        self.assertEqual(totals([partial])["hit50"], 0)
        self.assertEqual(outcome("Short", bars[1:], 0)["bars"], 0)

    def test_history_lens_excludes_signal_and_incomplete_weeks(self):
        bars = sample(HORIZON + 1)
        bars[-1] = Candle(bars[-1].t, 100, 201, 19, 101, 2e6, 1e6)
        self.assertEqual(tail_history(bars, "Long")["hit50"], 0)
        bars[2] = Candle(bars[2].t, 100, 180, 40, 100, 2e6, 1e6)
        self.assertEqual(tail_history(bars, "Long")["hit80"], 1)
        self.assertEqual(tail_history(bars, "Short")["hit50"], 1)
        self.assertEqual(tail_history(bars[1:], "Long")["weeks"], 0)

    def test_future_price_does_not_change_alert_and_cooldown(self):
        bars = sample(LOOKBACK + HORIZON)
        decision = LOOKBACK * BAR
        bars[LOOKBACK-1] = Candle(decision - BAR, 100, 109, 99, 109, 8e6, 6e6)
        btc = {b.t: 100 for b in bars}
        def first(data):
            return replay_symbol("TESTUSDT", data, btc, decision, decision + BAR)[1][0]
        original = first(bars)
        bars[-1] = Candle(bars[-1].t, 100, 222, 99, 100, 3e6, 1e6)
        changed = first(bars)
        self.assertEqual((original["time"], original["score"]), (changed["time"], changed["score"]))
        self.assertGreater(changed["best"], original["best"])
        with patch("replay.evaluate", return_value=dict(stage="Fresh", side="Long", score=80, day=2)):
            _, events, _ = replay_symbol("TESTUSDT", bars, btc, decision, decision + 43 * BAR)
            self.assertEqual([e["time"] for e in events], [decision, decision + HORIZON * BAR])

    def test_ingestion_excludes_open_and_malformed_bars(self):
        def row(t, high):
            return [t, 100, high, 99, 100, 20, t+BAR-1, 2000, 4, 10, 1000]
        with patch("market.get", return_value=[row(0, 101), row(BAR, 80), row(2*BAR, 101)]):
            self.assertEqual([b.t for b in candles("TEST", 0, 2 * BAR)], [0])


if __name__ == "__main__":
    unittest.main()
