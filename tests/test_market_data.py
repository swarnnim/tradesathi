import unittest

import pandas as pd

from market_data import normalize_history_frame, normalize_symbol


class MarketDataTests(unittest.TestCase):
    def test_symbol_normalization(self):
        self.assertEqual(normalize_symbol(" reliance.ns "), "RELIANCE")
        with self.assertRaises(ValueError):
            normalize_symbol("RELIANCE?period=max")

    def test_frame_to_sorted_bars(self):
        frame = pd.DataFrame(
            {
                "Open": [102.0, 100.0],
                "High": [104.0, 103.0],
                "Low": [101.0, 99.0],
                "Close": [103.0, 102.0],
                "Volume": [200.0, 100.0],
            },
            index=pd.DatetimeIndex(
                ["2026-12-01 09:20:00", "2026-12-01 09:15:00"],
                tz="Asia/Kolkata",
            ),
        )
        bars = normalize_history_frame(frame, "TEST", "5m")
        self.assertEqual(len(bars), 2)
        self.assertLess(bars[0]["time"], bars[1]["time"])
        self.assertEqual(bars[0]["open"], 100.0)
        self.assertEqual(bars[0]["volume"], 100)


if __name__ == "__main__":
    unittest.main()
