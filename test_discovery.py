import unittest

from discovery import discover


class DiscoveryTests(unittest.TestCase):
    def test_peers(self):
        stocks = {
            "results": [
                {"ticker": t, "score": s}
                for t, s in zip("ABCD", [1, 1, 4, float("nan")])
            ]
        }
        rows = discover(stocks, {"leads": [{"coin": "A", "score": 90}]}, {})
        self.assertEqual([r.get("percentile") for r in rows], [25, 25, 100, None, None])
        self.assertIsNone(rows[0]["stamp"])
        self.assertEqual(rows[-1]["market"], "Crypto")

    def test_combined_evidence(self):
        scan = {
            "rows": [
                {"symbol": "ETHUSDT", "score": 60, "stage": "Fresh", "side": "Long"}
            ]
        }
        for bias, tag in [("Bullish", "Aligned"), ("Bearish", "Conflict")]:
            leads = [{"coin": "ETH", "score": n, "bias": bias} for n in (1, 90)]
            (row,) = discover({}, {"leads": leads}, scan)
            self.assertIn(tag, row["tags"])
            self.assertEqual(row["score"], 60)
            self.assertEqual(len(row["reasons"]), 1)
            self.assertIn("90 pts", row["reasons"][0])

    def test_empty(self):
        self.assertEqual(discover({}, {}, {}), [])
