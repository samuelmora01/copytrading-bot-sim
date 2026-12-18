import sqlite3
import time
import unittest

import run
from book import Book

CFG = {
    "risk": {"max_leverage": 2.0, "max_coin_pct": 1.0, "min_trade_usd": 10},
    "protection": {"stop_loss_pct": 0.05, "stop_cooldown_hours": 24, "crash_btc_24h": 0.05,
                   "crash_long_scale": 0.3, "coin_block_min_losses": 3, "coin_block_loss_pct": 0.03,
                   "coin_block_days": 7},
    "learning": {"lookback_days": 14},
}


def state(**kw):
    s = {"weights": {"t1": 1.0}, "fracs": {"t1": {"BTC": 0.5, "ETH": -0.5}},
         "blocked": {}, "vol": {}, "btc_24h": 0.0, "last_learn": 0}
    s.update(kw)
    return s


class TargetsTest(unittest.TestCase):
    def test_plain_copy(self):
        t = run.main_targets(CFG, state(), 100, time.time())
        self.assertAlmostEqual(t["BTC"], 50)
        self.assertAlmostEqual(t["ETH"], -50)

    def test_blocked_coin_is_zero(self):
        s = state(blocked={"BTC": {"until": time.time() + 100, "why": "x"}})
        self.assertEqual(run.main_targets(CFG, s, 100, time.time())["BTC"], 0)

    def test_volatility_shrinks_size(self):
        s = state(vol={"BTC": {"scale": 0.5}})
        self.assertAlmostEqual(run.main_targets(CFG, s, 100, time.time())["BTC"], 25)

    def test_crash_cuts_longs_not_shorts(self):
        t = run.main_targets(CFG, state(btc_24h=-0.07), 100, time.time())
        self.assertAlmostEqual(t["BTC"], 15)
        self.assertAlmostEqual(t["ETH"], -50)


class StopsAndLessonsTest(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.con.executescript("""
            CREATE TABLE trades (ts REAL, book TEXT, coin TEXT, size REAL, price REAL,
                                 notional REAL, realized REAL, reason TEXT);
            CREATE TABLE events (ts REAL, kind TEXT, detail TEXT);""")
        run.log = lambda *a: None

    def test_stop_loss_long_and_short(self):
        b = Book(100, {"BTC": [0.001, 100000], "ETH": [-0.01, 2000]})
        s = state()
        hit = run.check_stops(self.con, s, b, {"BTC": 94000, "ETH": 2050}, CFG["protection"], time.time())
        self.assertEqual(hit, {"BTC": "stop_loss"})  # ETH solo +2.5 % en contra: no salta
        self.assertIn("BTC", s["blocked"])

    def test_repeated_losses_block_coin(self):
        now = time.time()
        for _ in range(3):
            self.con.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?)", (now, "main", "DOGE", -1, 1, -1, -2.0, "copy"))
        self.con.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?)", (now, "main", "BTC", -1, 1, -1, -0.5, "copy"))
        s = state()
        lessons = run.review_mistakes(CFG, self.con, s, equity=100)
        self.assertEqual(lessons["bloqueadas"], ["DOGE"])
        self.assertIn("DOGE", s["blocked"])
        self.assertNotIn("BTC", s["blocked"])


if __name__ == "__main__":
    unittest.main()
