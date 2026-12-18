"""Informe de los bots paper.

  python3 bot/report.py                 # comparación de todos los perfiles
  python3 bot/report.py conservador     # detalle de un perfil
"""
import json
import os
import sqlite3
import sys
import time

import run
from dashboard import active_days
from run import load_config, max_drawdown, profiles, use_profile


def summary(name):
    use_profile(name)
    cfg = load_config(name)
    if not os.path.exists(run.STATE_PATH):
        return None
    state = json.load(open(run.STATE_PATH))
    con = sqlite3.connect(run.DB_PATH)

    def series(book):
        return [r[0] for r in con.execute("SELECT equity FROM equity WHERE book=? ORDER BY ts", (book,))]

    main_eq, btc = series("main"), series("BTC")
    main_ts = [r[0] for r in con.execute("SELECT ts FROM equity WHERE book='main' ORDER BY ts")]
    start = cfg["start_capital"]
    s = {
        "name": name, "cfg": cfg, "state": state, "con": con, "series": series,
        "days": active_days(main_ts),  # solo tiempo encendido: las pausas no cuentan
        "cal_days": (time.time() - state["started"]) / 86400,
        "equity": main_eq[-1] if main_eq else start,
        "ret": (main_eq[-1] / start - 1) if main_eq else 0,
        "btc_ret": (btc[-1] / btc[0] - 1) if len(btc) > 1 else 0,
        "dd": max_drawdown(main_eq) if main_eq else 0,
        "copying": sum(1 for w in state["weights"].values() if w > 0),
    }
    cur = cfg.get("currency") or {"code": "USD", "per_usd": 1}
    s["local"] = lambda usd: f"{usd * cur['per_usd']:,.0f} {cur['code']}" if cur["code"] != "USD" else f"${usd:,.2f}"
    s["checks"] = [
        (s["days"] >= 28, f"≥ 28 días activos en paper ({s['days']:.1f})"),
        (s["ret"] > s["btc_ret"], "gana a comprar BTC y esperar"),
        (s["ret"] > 0, "rentabilidad positiva"),
        (s["dd"] < cfg["ready_max_drawdown"], f"caída máxima < {cfg['ready_max_drawdown']:.0%}"),
    ]
    return s


def compare():
    rows = [s for s in (summary(p) for p in profiles()) if s]
    if not rows:
        return print("Aún no hay datos. Arranca los bots con: bash bot/start.sh")
    print(f"\n{'perfil':<13}{'días act.':>10}{'capital':>16}{'rent.':>9}{'BTC':>8}{'caída':>8}{'copiando':>10}  ¿listo?")
    for s in rows:
        ok = sum(c[0] for c in s["checks"])
        print(f"{s['name']:<13}{s['days']:>10.1f}{s['local'](s['equity']):>16}{s['ret']:>+9.2%}{s['btc_ret']:>+8.2%}"
              f"{s['dd']:>8.1%}{s['copying']:>6}/{len(s['state']['watch']):<3}  {ok}/4")
    print("\nDetalle: python3 bot/report.py <perfil>")


def detail(name):
    s = summary(name)
    if not s:
        return print(f"El perfil '{name}' aún no tiene datos.")
    st, con, series = s["state"], s["con"], s["series"]
    print(f"\n=== {name.upper()} — {s['cfg'].get('description', '')} ===")
    print(f"Días activos:   {s['days']:.1f}  (de {s['cal_days']:.1f} desde el inicio; las pausas no cuentan)")
    print(f"Capital:        {s['local'](s['equity'])}  (${s['equity']:,.2f} USD; inicio {s['local'](s['cfg']['start_capital'])})")
    print(f"Rentabilidad:   {s['ret']:+.2%}   vs. comprar BTC y esperar: {s['btc_ret']:+.2%}")
    print(f"Máx. caída:     {s['dd']:.2%}")
    print(f"Operaciones:    {st['main']['trades']}   comisiones pagadas: {s['local'](st['main']['fees'])}")
    print("Posiciones:     " + (", ".join(f"{c} {v[0]:+.4g}" for c, v in st['main']['pos'].items()) or "ninguna"))

    print(f"\n{'trader':<14}{'peso':>7}{'rent.':>9}{'caída':>8}  estado")
    rows = []
    for addr in st["watch"]:
        eq = series(addr)
        r = eq[-1] / eq[0] - 1 if len(eq) > 1 else 0
        rows.append((r, addr, st["weights"].get(addr, 0), max_drawdown(eq) if eq else 0))
    for r, addr, w, d in sorted(rows, reverse=True):
        print(f"{addr[:12]}… {w:>6.0%}{r:>+9.2%}{d:>8.1%}  {'copiando' if w > 0 else 'observando'}")
    if st["retired"]:
        print(f"Retirados: {len(st['retired'])}")

    print("\nProtecciones y aprendizaje")
    btc24 = st.get("btc_24h", 0)
    P = s["cfg"]["protection"]
    print(f" BTC últimas 24 h: {btc24:+.2%}" + ("  ⚠️ desplome: compras reducidas" if btc24 <= -P["crash_btc_24h"] else ""))
    hot = sorted(((v["ratio"], c, v["scale"]) for c, v in st.get("vol", {}).items() if v.get("scale", 1) < 1), reverse=True)
    print(" Monedas más volátiles de lo normal: " +
          (", ".join(f"{c} ({r:.1f}x → tamaño {sc:.0%})" for r, c, sc in hot[:6]) or "ninguna"))
    blocked = {c: b for c, b in st.get("blocked", {}).items() if b["until"] > time.time()}
    print(" Monedas bloqueadas: " + (", ".join(
        f"{c} hasta {time.strftime('%m-%d %H:%M', time.localtime(b['until']))} ({b['why']})"
        for c, b in blocked.items()) or "ninguna"))
    n_stops = con.execute("SELECT COUNT(*) FROM events WHERE kind='stop_loss'").fetchone()[0]
    losers = con.execute("""SELECT coin, SUM(realized), SUM(realized<0), SUM(realized>0) FROM trades
                            WHERE book='main' AND realized != 0 GROUP BY coin ORDER BY 2 LIMIT 3""").fetchall()
    print(f" Stop-loss ejecutados: {n_stops}")
    bad = [f"{c} {s['local'](p)} ({l} perdidas / {w} ganadas)" for c, p, l, w in losers if p < 0]
    print(" Monedas con peor resultado: " + (", ".join(bad) or "ninguna en pérdidas"))

    print("\n¿Listo para dinero real?")
    for ok, text in s["checks"]:
        print(f" [{'x' if ok else ' '}] {text}")
    print(" Todavía NO." if not all(c[0] for c in s["checks"]) else
          " Cumple los mínimos. Empieza con una parte pequeña (10-20 %) del capital previsto.")
    ev = con.execute("SELECT ts, kind, detail FROM events ORDER BY ts DESC LIMIT 5").fetchall()
    if ev:
        print("\nÚltimos eventos:")
        for ts, kind, d in ev:
            print(f" {time.strftime('%m-%d %H:%M', time.localtime(ts))} {kind}: {d[:100]}")


if __name__ == "__main__":
    detail(sys.argv[1]) if len(sys.argv) > 1 else compare()
