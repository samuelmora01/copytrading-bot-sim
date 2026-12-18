"""Genera una simulación SINTÉTICA (semilla fija, direcciones falsas) y renderiza el panel estático.

  python3 demo/generate_demo.py        # escribe demo/data/ y docs/demo/index.html

No usa red, ni cuentas reales, ni datos de ningún exchange: son números inventados para enseñar el panel.
"""
import json
import math
import os
import random
import sqlite3
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(HERE, "data")
OUT = os.path.join(ROOT, "docs", "demo", "index.html")
os.environ["COPYTRADING_DATA"], os.environ["COPYTRADING_OUT"] = DATA, OUT
import sys  # noqa: E402
sys.path.insert(0, ROOT)
import dashboard  # noqa: E402

SCHEMA = """
CREATE TABLE equity (ts REAL, book TEXT, equity REAL, gross REAL);
CREATE TABLE trades (ts REAL, book TEXT, coin TEXT, size REAL, price REAL, notional REAL, realized REAL, reason TEXT);
CREATE TABLE events (ts REAL, kind TEXT, detail TEXT);
"""
COINS = {"BTC": 97000, "ETH": 3400, "SOL": 190, "HYPE": 28, "DOGE": 0.32}


def build(name, seed, days, drift, vol, n_traders, coins):
    rnd = random.Random(seed)
    cfg = json.load(open(os.path.join(ROOT, "profiles", f"{name}.json")))
    start = cfg["start_capital"]
    d = os.path.join(DATA, name)
    os.makedirs(d, exist_ok=True)
    dbp = os.path.join(d, "journal.db")
    if os.path.exists(dbp):
        os.remove(dbp)
    con = sqlite3.connect(dbp)
    con.executescript(SCHEMA)
    now = time.time()
    t0 = now - days * 86400
    step = 300
    SPM = 30 * 86400 / step  # pasos por mes
    n = int(days * 86400 / step)
    addrs = ["0xDEMO%036x" % rnd.getrandbits(144) for _ in range(n_traders)]
    mu = [rnd.uniform(-0.6, 1.6) * drift for _ in addrs]
    eq = {a: 10000.0 for a in addrs}
    main, btc, fees, trades = start, 97000.0, 0.0, 0
    learn_at = t0 + cfg["learning"]["min_history_days"] * 86400
    rows, tr = [], []
    for i in range(n):
        ts = t0 + i * step
        btc *= math.exp(rnd.gauss(0.000005, 0.0016))
        for a, m in zip(addrs, mu):
            eq[a] *= math.exp(rnd.gauss(m / SPM, vol * 1.3))
            rows.append((ts, a, eq[a], eq[a] * 0.4))
        if ts > learn_at:
            good = [m for m in mu if m > 0]
            main *= math.exp(rnd.gauss(drift / SPM * (1 if good else 0), vol * 0.7))
            fees += 0.0004 * main * 0.02
            if rnd.random() < 0.05:
                coin = rnd.choice(coins)
                sz = round(rnd.uniform(0.2, 1.2) * start / COINS[coin] * rnd.choice([1, -1]), 4)
                pnl = rnd.gauss(0.002, 0.012) * start
                reason = rnd.choices(["copia", "rebalanceo", "stop-loss", "cierre trader"], [6, 3, 1, 3])[0]
                tr.append((ts, "main", coin, sz, COINS[coin] * math.exp(rnd.gauss(0, .02)), abs(sz) * COINS[coin], pnl, reason))
                trades += 1
        else:
            main *= 1.0
        rows.append((ts, "main", main, main * 0.5 if ts > learn_at else 0))
        rows.append((ts, "BTC", btc, 0))
    con.executemany("INSERT INTO equity VALUES (?,?,?,?)", rows)
    con.executemany("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?)", tr)
    ev = [(learn_at, "watchlist", addrs),
          (learn_at + 3600, "aprendizaje", {"pesos": {a[:10]: round(max(m, 0) / (sum(x for x in mu if x > 0) or 1), 2) for a, m in zip(addrs, mu)}}),
          (now - 5 * 86400, "lecciones", {"bloqueadas": {coins[-1]: "3 pérdidas, PnL -3.1%"}}),
          (now - 86400, "aprendizaje", {"retirados": 1, "nuevos": 1})]
    con.executemany("INSERT INTO events VALUES (?,?,?)", [(t, k, json.dumps(v, ensure_ascii=False)) for t, k, v in ev])
    con.commit()
    w = {a: (round(max(m, 0) / max(sum(x for x in mu if x > 0), 1e-9) * 0.5, 3)) for a, m in zip(addrs, mu)}
    pos = {c: [round(start * 0.15 / COINS[c], 4) * (1 if i % 2 == 0 else -1), COINS[c]] for i, c in enumerate(coins[:3])}
    state = {"started": t0, "btc_start": 97000, "main": {"cash": main - 0.0, "pos": pos, "fees": fees, "trades": trades, "funding": fees * 0.2},
             "shadows": {a: {"cash": eq[a], "pos": {"BTC": [0.01, 97000]} if m > 0 else {}} for a, m in zip(addrs, mu)},
             "watch": addrs, "weights": w, "retired": [], "fracs": {}, "last_learn": now, "day": None,
             "day_start_equity": main, "halted_day": None,
             "blocked": {coins[-1]: {"until": now + 2 * 86400, "why": "3 pérdidas, PnL -3.1%"}}, "vol": {}, "btc_24h": -0.012}
    json.dump(state, open(os.path.join(d, "state.json"), "w"), indent=1)


if __name__ == "__main__":
    build("conservador", 12, 21, 0.03, 0.0015, 6, ["BTC", "ETH", "SOL"])
    build("arriesgado", 12, 21, 0.07, 0.004, 8, ["SOL", "HYPE", "DOGE", "ETH"])
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        f.write(dashboard.render([p for p in (dashboard.profile_data(n) for n in ("arriesgado", "conservador")) if p]).replace('se recarga cada minuto', 'datos de ejemplo').replace('<meta http-equiv="refresh" content="60">', '').replace('<body>', '<body><div style="background:#3b2f0b;color:#ffd77a;padding:10px 16px;font:13px system-ui">Demo con datos <b>sintéticos</b> · Proyecto educativo en simulación; no es asesoría financiera ni opera dinero real.</div>', 1))
    print("Panel de demostración:", OUT)
