"""Busca en el leaderboard de Hyperliquid traders que se puedan copiar.

Descarta: market makers / alta frecuencia (volumen enorme vs. capital), scalpers,
cuentas inactivas, cuentas pequeñas y rentabilidades absurdas (suerte).

Uso:  python3 bot/discover.py conservador    # muestra candidatos con los filtros de ese perfil
"""
import math
import sys
import time

import hl


def _perf(row):
    return {w: {k: float(v) for k, v in p.items()} for w, p in row["windowPerformances"]}


def candidates(cfg, exclude=(), limit=None, log=print):
    d = cfg["discovery"]
    limit = limit or d["watch_size"]
    exclude = {a.lower() for a in exclude}
    pre = []
    for row in hl.leaderboard():
        addr = row["ethAddress"].lower()
        if addr in exclude:
            continue
        av = float(row["accountValue"])
        if not (d["min_account_value"] <= av <= d["max_account_value"]):
            continue
        p = _perf(row)
        month, allt, week = p["month"], p["allTime"], p["week"]
        if not (d["min_month_roi"] <= month["roi"] <= d["max_month_roi"]):
            continue
        if allt["pnl"] < d["min_alltime_pnl"] or month["pnl"] <= 0 or week["pnl"] < 0:
            continue
        turnover = month["vlm"] / av if av else 1e9
        if turnover > d["max_month_turnover"] or turnover < 0.5:
            continue
        # Consistencia > un mes con suerte: rentabilidad moderada, historial largo y
        # beneficio total en dólares (difícil de conseguir solo por azar).
        score = (min(month["roi"], 0.6) + 0.3 * min(allt["roi"], 3.0)
                 + 0.25 * math.log10(allt["pnl"]))
        pre.append((score, addr, av, month["roi"], allt["roi"], turnover))
    pre.sort(reverse=True)
    log(f"{len(pre)} traders pasan el primer filtro; revisando sus operaciones...")

    out, now = [], time.time() * 1000
    for score, addr, av, mroi, aroi, turn in pre[: d["check_top"]]:
        try:
            f = hl.fills(addr)
        except Exception as e:
            log(f"  {addr}: error {e}")
            continue
        time.sleep(0.3)
        if not f:
            continue
        newest, oldest = max(x["time"] for x in f), min(x["time"] for x in f)
        if (now - newest) / 86400000 > d["max_inactive_days"]:
            continue  # inactivo
        if len(f) >= 2000 and (newest - oldest) / 86400000 < d["min_fill_span_days"]:
            continue  # scalper: demasiadas operaciones para copiar con retraso
        out.append({"address": addr, "account_value": round(av), "month_roi": round(mroi, 3),
                    "alltime_roi": round(aroi, 3), "turnover": round(turn, 1), "score": round(score, 3)})
        if len(out) >= limit:
            break
    return out


if __name__ == "__main__":
    sys.path.insert(0, ".")
    from run import load_config
    if len(sys.argv) < 2:
        sys.exit("Uso: python3 bot/discover.py <perfil>")
    for c in candidates(load_config(sys.argv[1])):
        print(f"{c['address']}  capital ${c['account_value']:>12,}  mes {c['month_roi']:+.1%}  "
              f"total {c['alltime_roi']:+.1%}  rotación {c['turnover']}x")
