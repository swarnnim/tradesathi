import unittest

from indicators import atr, bollinger_bands, ema, macd, rsi, session_vwap, sma


class IndicatorTests(unittest.TestCase):
    def test_sma_warmup_and_values(self):
        self.assertEqual(sma([1, 2, 3, 4], 3), [None, None, 2.0, 3.0])

    def test_ema_seed_and_smoothing(self):
        result = ema([1, 2, 3, 4], 3)
        self.assertEqual(result[:2], [None, None])
        self.assertEqual(result[2], 2.0)
        self.assertAlmostEqual(result[3], 3.0)

    def test_rsi_all_gains(self):
        result = rsi([1, 2, 3, 4, 5], 3)
        self.assertEqual(result[:3], [None, None, None])
        self.assertAlmostEqual(result[3], 100.0)

    def test_macd_alignment(self):
        result = macd(list(range(1, 50)))
        self.assertEqual(len(result["macd"]), 49)
        self.assertEqual(len(result["signal"]), 49)
        self.assertIsNone(result["macd"][24])
        self.assertIsNotNone(result["signal"][-1])

    def test_bollinger_bands(self):
        result = bollinger_bands([10, 10, 10, 10], period=3)
        self.assertEqual(result["middle"][:2], [None, None])
        self.assertEqual(result["upper"][2], 10.0)
        self.assertEqual(result["lower"][3], 10.0)

    def test_atr(self):
        result = atr([11, 12, 13], [9, 10, 11], [10, 11, 12], period=2)
        self.assertIsNone(result[0])
        self.assertAlmostEqual(result[1], 2.0)
        self.assertAlmostEqual(result[2], 2.0)

    def test_session_vwap(self):
        result = session_vwap([3, 4], [1, 2], [2, 3], [10, 10])
        self.assertAlmostEqual(result[0], 2.0)
        self.assertAlmostEqual(result[1], 2.5)

    def test_invalid_series_length(self):
        with self.assertRaises(ValueError):
            atr([1, 2], [0], [0, 1], 2)


if __name__ == "__main__":
    unittest.main()
