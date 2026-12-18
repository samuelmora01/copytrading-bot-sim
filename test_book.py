import unittest

from book import Book
from run import max_drawdown


class BookTest(unittest.TestCase):
    def test_long_profit(self):
        b = Book(1000)
        b.trade("BTC", 0.01, 100000, 0)
        self.assertAlmostEqual(b.equity({"BTC": 110000}), 1100)
        self.assertAlmostEqual(b.trade("BTC", -0.01, 110000, 0), 100)
        self.assertEqual(b.pos, {})
        self.assertAlmostEqual(b.cash, 1100)

    def test_short_and_flip(self):
        b = Book(1000)
        b.trade("ETH", -1, 2000, 0)
        b.trade("ETH", 2, 1900, 0)  # cierra el corto con +100 y abre largo 1 @1900
        self.assertAlmostEqual(b.cash, 1100)
        self.assertEqual(b.pos["ETH"], [1, 1900])

    def test_average_entry_and_fees(self):
        b = Book(1000)
        b.trade("SOL", 1, 100, 0.001)
        b.trade("SOL", 1, 200, 0.001)
        self.assertAlmostEqual(b.pos["SOL"][1], 150)
        self.assertAlmostEqual(b.fees, 0.3)
        b.trade("SOL", -1, 150, 0)  # reducir no cambia el precio de entrada
        self.assertAlmostEqual(b.pos["SOL"][1], 150)

    def test_funding_long_pays_short_collects(self):
        b = Book(1000, {"BTC": [0.1, 100000], "ETH": [-1, 2000]})
        paid = b.apply_funding({"BTC": 0.0001, "ETH": 0.0001}, {"BTC": 100000, "ETH": 2000}, hours=2)
        # largo BTC paga 0.1*100000*0.0001*2 = 2 ; corto ETH cobra 1*2000*0.0001*2 = 0.4
        self.assertAlmostEqual(paid, 1.6)
        self.assertAlmostEqual(b.cash, 998.4)
        self.assertAlmostEqual(Book.from_dict(b.to_dict()).funding, 1.6)

    def test_negative_funding_pays_longs(self):
        b = Book(100, {"SOL": [1, 100]})
        b.apply_funding({"SOL": -0.001}, {"SOL": 100}, hours=1)
        self.assertAlmostEqual(b.cash, 100.1)

    def test_drawdown(self):
        self.assertAlmostEqual(max_drawdown([100, 120, 90, 130]), 0.25)


if __name__ == "__main__":
    unittest.main()
