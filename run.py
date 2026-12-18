"""Bot de copy-trading en PAPER (dinero ficticio) sobre Hyperliquid.

Cada ciclo:
  1. Lee las posiciones reales de los traders vigilados.
  2. Cada trader tiene una cuenta "sombra" que le copia él solo -> mide si copiarle funciona
     de verdad (con retraso, comisiones y deslizamiento).
  3. La cuenta principal copia a todos a la vez, repartiendo capital según los pesos aprendidos,
     y aplica sus protecciones:
       - stop-loss propio por posición (y enfriamiento antes de volver a entrar en esa moneda)
       - tamaño reducido cuando una moneda está mucho más volátil de lo normal
       - menos compras cuando BTC se desploma (todo el mercado suele caer con él)
       - monedas bloqueadas por errores repetidos
  4. Cada `learn_every_hours`: recalcula pesos, revisa sus propios errores (monedas donde
     pierde una y otra vez -> bloqueo temporal), retira traders malos y busca nuevos.

Uso:
  python3 bot/run.py conservador          # bucle continuo con bot/profiles/conservador.json
  python3 bot/run.py arriesgado --once    # un solo ciclo (prueba)
"""
import json
import math
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import hl  # noqa: E402
from book import Book  # noqa: E402

PROFILES_DIR = os.path.join(HERE, "profiles")
DATA = STATE_PATH = DB_PATH = None  # se fijan en use_profile()


def profiles():
    return sorted(f[:-5] for f in os.listdir(PROFILES_DIR) if f.endswith(".json"))


def use_profile(name):
    global DATA, STATE_PATH, DB_PATH
    if name not in profiles():
        sys.exit(f"Perfil desconocido '{name}'. Disponibles: {', '.join(profiles())}")
    DATA = os.path.join(HERE, "data", name)
    STATE_PATH = os.path.join(DATA, "state.json")
    DB_PATH = os.path.join(DATA, "journal.db")


def log(msg):
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


def load_config(name):
    with open(os.path.join(PROFILES_DIR, f"{name}.json")) as f:
        cfg = json.load(f)
    if cfg.get("mode") != "paper":
        sys.exit("Este bot solo funciona en modo paper. No hay ejecución real implementada.")
    return cfg


# ---------- persistencia ----------

def db():
    os.makedirs(DATA, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.executescript("""
        CREATE TABLE IF NOT EXISTS equity (ts REAL, book TEXT, equity REAL, gross REAL);
        CREATE INDEX IF NOT EXISTS equity_book_ts ON equity(book, ts);
        CREATE TABLE IF NOT EXISTS trades (ts REAL, book TEXT, coin TEXT, size REAL, price REAL,
                                           notional REAL, realized REAL, reason TEXT);
        CREATE INDEX IF NOT EXISTS trades_book_ts ON trades(book, ts);
        CREATE TABLE IF NOT EXISTS events (ts REAL, kind TEXT, detail TEXT);
    """)
    return con


def event(con, kind, detail):
    con.execute("INSERT INTO events VALUES (?,?,?)", (time.time(), kind, json.dumps(detail, ensure_ascii=False)))
    log(f"{kind}: {detail}")


def save_state(state):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, STATE_PATH)


def load_state(cfg, con, mids):
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH) as f:
            state = json.load(f)
    else:
        from discover import candidates
        log("Primera ejecución: buscando traders a seguir (tarda 1-2 min)...")
        watch = [c["address"] for c in candidates(cfg, log=log)]
        state = {
            "started": time.time(), "btc_start": mids.get("BTC"),
            "main": Book(cfg["start_capital"]).to_dict(),
            "shadows": {}, "watch": watch, "weights": {a: 0.0 for a in watch},
            "retired": [], "fracs": {}, "last_learn": time.time(),
            "day": None, "day_start_equity": cfg["start_capital"], "halted_day": None,
        }
        event(con, "watchlist", watch)
    # campos añadidos en versiones posteriores
    state.setdefault("blocked", {})   # coin -> {"until": ts, "why": texto}
    state.setdefault("vol", {})       # coin -> {"ts", "ratio", "scale"}
    state.setdefault("btc_24h", 0.0)
    state.setdefault("last_funding", time.time())
    return state


# ---------- mercado: volatilidad y régimen ----------

def _stdev(xs):
    if len(xs) < 2:
        return 0.0
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def refresh_volatility(cfg, state, coins, max_fetch=8):
    """Para cada moneda: volatilidad de las últimas 24 h frente a la normal de los últimos días.
    Si está, p. ej., 2x más movida de lo normal, el tamaño se divide entre 2 (con un mínimo)."""
    P = cfg["protection"]
    now = time.time()
    todo = [c for c in set(coins) | {"BTC"} if now - state["vol"].get(c, {}).get("ts", 0) > 1800]
    todo.sort(key=lambda c: state["vol"].get(c, {}).get("ts", 0))
    for coin in todo[:max_fetch]:
        try:
            closes = hl.hourly_closes(coin, P["vol_lookback_days"])
        except Exception as e:
            log(f"aviso: sin velas de {coin} ({e})")
            continue
        time.sleep(0.3)
        rets = [math.log(b / a) for a, b in zip(closes, closes[1:]) if a > 0 and b > 0]
        if len(rets) < 48:
            state["vol"][coin] = {"ts": now, "ratio": 1.0, "scale": P["vol_min_scale"]}  # moneda nueva: prudencia
            continue
        normal, recent = _stdev(rets), _stdev(rets[-24:])
        ratio = recent / normal if normal else 1.0
        scale = max(P["vol_min_scale"], min(1.0, 1.0 / ratio)) if ratio > 1 else 1.0
        state["vol"][coin] = {"ts": now, "ratio": round(ratio, 2), "scale": round(scale, 2)}
        if coin == "BTC" and len(closes) > 24:
            state["btc_24h"] = closes[-1] / closes[-25] - 1


# ---------- lógica de copia ----------

def trader_fracs(addr, mids, max_lev, allowed=None):
    """Exposición del trader por moneda como fracción de su capital, con apalancamiento limitado.
    Si hay lista de monedas permitidas, las demás se ignoran (no se copian)."""
    value, pos = hl.positions(addr)
    if value <= 0:
        return {}
    f = {c: sz * mids[c] / value for c, sz in pos.items()
         if c in mids and (allowed is None or c in allowed)}
    gross = sum(abs(v) for v in f.values())
    if gross > max_lev:
        f = {c: v * max_lev / gross for c, v in f.items()}
    return f


def rebalance(con, book, name, target_usd, mids, risk, reason, reasons=None):
    """Lleva `book` hacia las posiciones objetivo (en USD con signo)."""
    reasons = reasons or {}
    for coin in set(target_usd) | set(book.pos):
        px = mids.get(coin)
        if not px:
            continue
        tgt_sz = target_usd.get(coin, 0.0) / px
        cur_sz = book.size(coin)
        diff_usd = (tgt_sz - cur_sz) * px
        closing = abs(tgt_sz * px) < risk["min_trade_usd"] and cur_sz != 0
        if closing:
            tgt_sz = 0.0
            diff_usd = -cur_sz * px
        elif abs(diff_usd) < risk["min_trade_usd"]:
            continue
        elif abs(diff_usd) < risk["rebalance_band"] * max(abs(tgt_sz), abs(cur_sz)) * px:
            continue
        dsz = tgt_sz - cur_sz
        fill = px * (1 + risk["slippage_pct"]) if dsz > 0 else px * (1 - risk["slippage_pct"])
        why = reasons.get(coin, reason)
        realized = book.trade(coin, dsz, fill, risk["fee_rate"])
        con.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?)",
                    (time.time(), name, coin, dsz, fill, dsz * fill, realized, why))
        if name == "main":
            log(f"PAPER {'COMPRA' if dsz > 0 else 'VENDE'} {coin} {abs(dsz):.5g} @ {fill:,.4g} "
                f"(${abs(dsz * fill):,.2f}) PnL realizado {realized:+,.4f} [{why}]")


def check_stops(con, state, main, mids, P, now):
    """Stop-loss propio: si el precio va contra nosotros más de stop_loss_pct desde la entrada,
    se cierra y la moneda queda en enfriamiento (aunque el trader siga dentro)."""
    hit = {}
    for coin, (sz, entry) in main.pos.items():
        px = mids.get(coin)
        if not px or not entry:
            continue
        adverse = (entry - px) / entry if sz > 0 else (px - entry) / entry
        if adverse >= P["stop_loss_pct"]:
            until = now + P["stop_cooldown_hours"] * 3600
            state["blocked"][coin] = {"until": until, "why": f"stop-loss {adverse:.1%}"}
            hit[coin] = "stop_loss"
            event(con, "stop_loss", {"coin": coin, "caida": round(adverse, 4),
                                     "bloqueada_hasta": datetime.fromtimestamp(until).strftime("%m-%d %H:%M")})
    return hit


def main_targets(cfg, state, eq, now):
    """Posiciones objetivo de la cuenta principal, con todas las protecciones aplicadas."""
    risk, P = cfg["risk"], cfg["protection"]
    target = {}
    for addr, w in state["weights"].items():
        for c, f in state["fracs"].get(addr, {}).items():
            target[c] = target.get(c, 0.0) + w * f * eq

    for c in list(target):
        if state["blocked"].get(c, {}).get("until", 0) > now:
            target[c] = 0.0  # moneda bloqueada
            continue
        target[c] *= state["vol"].get(c, {}).get("scale", 1.0)  # más volátil de lo normal -> más pequeño
        if target[c] > 0 and state["btc_24h"] <= -P["crash_btc_24h"]:
            target[c] *= P["crash_long_scale"]  # desplome de BTC -> menos compras

    cap = risk["max_coin_pct"] * eq
    target = {c: max(-cap, min(cap, v)) for c, v in target.items()}
    gross = sum(abs(v) for v in target.values())
    if gross > risk["max_leverage"] * eq:
        target = {c: v * risk["max_leverage"] * eq / gross for c, v in target.items()}
    return target


def tick(cfg, con, state):
    risk, P = cfg["risk"], cfg["protection"]
    mids = hl.mids()
    now = time.time()
    allowed = set(cfg["allowed_coins"]) if cfg.get("allowed_coins") else None

    # 1. posiciones actuales de cada trader (si falla, se mantiene la última conocida)
    for addr in state["watch"]:
        try:
            state["fracs"][addr] = trader_fracs(addr, mids, risk["max_leverage"], allowed)
        except Exception as e:
            log(f"aviso: no se pudo leer {addr[:10]}… ({e}); uso su última posición conocida")
        time.sleep(0.2)

    # 2. cuentas sombra: una por trader (sin protecciones: miden al trader tal cual)
    for addr in state["watch"]:
        sh = Book.from_dict(state["shadows"].get(addr) or Book(cfg["shadow_capital"]).to_dict())
        eq = sh.equity(mids)
        target = {c: f * eq for c, f in state["fracs"].get(addr, {}).items()}
        rebalance(con, sh, addr, target, mids, risk, "shadow")
        state["shadows"][addr] = sh.to_dict()
        con.execute("INSERT INTO equity VALUES (?,?,?,?)", (now, addr, sh.equity(mids), sh.gross(mids)))

    # 3. funding cada hora (si el bot estuvo apagado, se cobra lo transcurrido hasta 24 h)
    hours = (now - state["last_funding"]) / 3600
    if hours >= 1:
        try:
            rates, oracle = hl.funding_rates()
            hours = min(hours, 24)
            for addr, d in state["shadows"].items():
                sh = Book.from_dict(d)
                sh.apply_funding(rates, oracle, hours)
                state["shadows"][addr] = sh.to_dict()
            m = Book.from_dict(state["main"])
            paid = m.apply_funding(rates, oracle, hours)
            state["main"] = m.to_dict()
            state["last_funding"] = now
            if paid:
                log(f"funding {hours:.1f} h: {'pagado' if paid > 0 else 'cobrado'} ${abs(paid):,.4f}")
        except Exception as e:
            log(f"aviso: no se pudo aplicar el funding ({e})")

    # 4. cuenta principal
    main = Book.from_dict(state["main"])
    copied = {c for a, w in state["weights"].items() if w > 0 for c in state["fracs"].get(a, {})}
    refresh_volatility(cfg, state, copied | set(main.pos))
    state["blocked"] = {c: b for c, b in state["blocked"].items() if b["until"] > now}

    eq = main.equity(mids)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if state["day"] != today:
        state["day"], state["day_start_equity"] = today, eq
    if eq < state["day_start_equity"] * (1 - risk["max_daily_loss_pct"]) and state["halted_day"] != today:
        state["halted_day"] = today
        event(con, "kill_switch", {"equity": round(eq, 2), "day_start": round(state["day_start_equity"], 2)})

    if state["halted_day"] == today:
        rebalance(con, main, "main", {}, mids, risk, "kill_switch")
    else:
        stops = check_stops(con, state, main, mids, P, now)
        target = main_targets(cfg, state, eq, now)
        reasons = dict(stops)
        for c, b in state["blocked"].items():
            reasons.setdefault(c, "bloqueada")
        rebalance(con, main, "main", target, mids, risk, "copy", reasons)
    state["main"] = main.to_dict()
    con.execute("INSERT INTO equity VALUES (?,?,?,?)", (now, "main", main.equity(mids), main.gross(mids)))
    con.execute("INSERT INTO equity VALUES (?,?,?,?)", (now, "BTC", mids.get("BTC", 0), 0))

    # 5. aprendizaje
    if now - state["last_learn"] >= cfg["learning"]["learn_every_hours"] * 3600:
        learn(cfg, con, state, main.equity(mids))
    con.commit()
    save_state(state)
    refresh_dashboard()
    return main.equity(mids)


def refresh_dashboard(every=300):
    """Regenera panel.html si tiene más de `every` segundos (lo comparten todos los perfiles)."""
    try:
        import dashboard
        if time.time() - (os.path.getmtime(dashboard.OUT) if os.path.exists(dashboard.OUT) else 0) >= every:
            dashboard.generate()
    except Exception as e:
        log(f"aviso: no se pudo generar el panel ({e})")


# ---------- aprendizaje ----------

def max_drawdown(values):
    peak, dd = values[0], 0.0
    for v in values:
        peak = max(peak, v)
        dd = max(dd, (peak - v) / peak if peak else 0)
    return dd


def review_mistakes(cfg, con, state, equity):
    """Revisa las operaciones cerradas de la cuenta principal: monedas donde pierde una y otra
    vez quedan bloqueadas unos días. Devuelve un resumen de lecciones."""
    P, L = cfg["protection"], cfg["learning"]
    now = time.time()
    since = now - L["lookback_days"] * 86400
    rows = con.execute("""SELECT coin, SUM(realized), SUM(realized < 0), SUM(realized > 0)
                          FROM trades WHERE book='main' AND ts>=? AND realized != 0
                          GROUP BY coin""", (since,)).fetchall()
    lessons = {"monedas": {}, "bloqueadas": [], "stops": 0}
    for coin, pnl, losses, wins in rows:
        lessons["monedas"][coin] = {"pnl": round(pnl, 4), "perdidas": losses, "ganadas": wins}
        if losses >= P["coin_block_min_losses"] and pnl <= -P["coin_block_loss_pct"] * equity:
            until = now + P["coin_block_days"] * 86400
            state["blocked"][coin] = {"until": until, "why": f"{losses} pérdidas, PnL {pnl:+.2f}"}
            lessons["bloqueadas"].append(coin)
    lessons["stops"] = con.execute("SELECT COUNT(*) FROM events WHERE kind='stop_loss' AND ts>=?",
                                   (state["last_learn"],)).fetchone()[0]
    return lessons


def learn(cfg, con, state, equity):
    L = cfg["learning"]
    now = time.time()
    scores = {}
    for addr in list(state["watch"]):
        rows = con.execute("SELECT ts, equity FROM equity WHERE book=? ORDER BY ts", (addr,)).fetchall()
        if not rows:
            continue
        all_eq = [r[1] for r in rows]
        if max_drawdown(all_eq) > L["retire_drawdown"]:
            state["watch"].remove(addr)
            state["retired"].append(addr)
            state["weights"].pop(addr, None)
            state["fracs"].pop(addr, None)
            event(con, "retirado", {"trader": addr, "drawdown": round(max_drawdown(all_eq), 3)})
            continue
        if (now - rows[0][0]) / 86400 < L["min_history_days"]:
            continue  # todavía observando
        win = [r[1] for r in rows if r[0] >= now - L["lookback_days"] * 86400]
        ret = win[-1] / win[0] - 1
        scores[addr] = ret - L["dd_penalty"] * max_drawdown(win)

    positive = {a: s for a, s in scores.items() if s > 0}
    total = sum(positive.values())
    weights = {a: 0.0 for a in state["watch"]}
    for a, s in positive.items():
        weights[a] = min(L["max_weight"], s / total)
    state["weights"] = weights
    state["last_learn"] = now
    event(con, "pesos", {a[:10]: round(w, 3) for a, w in weights.items() if w > 0} or "ninguno positivo: en efectivo")

    lessons = review_mistakes(cfg, con, state, equity)
    if lessons["monedas"] or lessons["stops"]:
        event(con, "lecciones", lessons)

    # reponer traders retirados con candidatos nuevos
    missing = cfg["discovery"]["watch_size"] - len(state["watch"])
    if missing > 0:
        try:
            from discover import candidates
            new = candidates(cfg, exclude=state["watch"] + state["retired"], limit=missing, log=log)
            for c in new:
                state["watch"].append(c["address"])
                state["weights"][c["address"]] = 0.0
            if new:
                event(con, "nuevos_traders", [c["address"] for c in new])
        except Exception as e:
            log(f"aviso: discovery falló ({e})")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit(f"Indica el perfil: python3 bot/run.py <{'|'.join(profiles())}>")
    use_profile(args[0])
    cfg = load_config(args[0])
    con = db()
    state = load_state(cfg, con, hl.mids())
    save_state(state)
    # ¿Estuvo apagado? (corte de luz, reinicio…) Se registra para no confundir la pausa con resultados.
    last = con.execute("SELECT MAX(ts) FROM equity WHERE book='main'").fetchone()[0]
    if last and time.time() - last > 600:
        horas = (time.time() - last) / 3600
        event(con, "pausa", {"desde": datetime.fromtimestamp(last).strftime("%Y-%m-%d %H:%M"), "horas": round(horas, 1)})
        con.commit()
    once = "--once" in sys.argv
    log(f"Bot PAPER '{args[0]}' iniciado. Siguiendo {len(state['watch'])} traders. Ctrl+C para parar.")
    while True:
        try:
            eq = tick(cfg, con, state)
            log(f"equity ${eq:,.2f}")
        except Exception as e:
            log(f"error en el ciclo: {e}")
        if once:
            break
        time.sleep(cfg["poll_seconds"])


if __name__ == "__main__":
    main()
