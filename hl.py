"""Cliente mínimo (solo lectura) de la API pública de Hyperliquid. Sin claves."""
import json
import time
import urllib.request

INFO_URL = "https://api.hyperliquid.xyz/info"
LEADERBOARD_URL = "https://stats-data.hyperliquid.xyz/Mainnet/leaderboard"
HEADERS = {"Content-Type": "application/json", "User-Agent": "copy-trading-paper-bot"}


def _request(url, payload=None, timeout=30, retries=5):
    data = json.dumps(payload).encode() if payload is not None else None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except Exception as e:
            if attempt == retries - 1:
                raise
            # 429 = demasiadas peticiones: esperar bastante más antes de reintentar
            wait = 10 * (attempt + 1) if getattr(e, "code", None) == 429 else 2 ** attempt
            time.sleep(wait)


def info(payload):
    return _request(INFO_URL, payload)


def mids():
    """Precio medio actual de cada perpetuo: {"BTC": 97000.0, ...}"""
    return {k: float(v) for k, v in info({"type": "allMids"}).items() if not k.startswith("@")}


def positions(user):
    """(valor_cuenta, {coin: tamaño_con_signo}) de un trader."""
    d = info({"type": "clearinghouseState", "user": user})
    value = float(d["marginSummary"]["accountValue"])
    pos = {}
    for p in d.get("assetPositions", []):
        sz = float(p["position"]["szi"])
        if sz:
            pos[p["position"]["coin"]] = sz
    return value, pos


def fills(user):
    """Hasta 2000 operaciones recientes del trader."""
    return info({"type": "userFills", "user": user})


def funding_rates():
    """Tasa de funding por hora de cada perpetuo y su precio oráculo."""
    meta, ctxs = info({"type": "metaAndAssetCtxs"})
    rates, prices = {}, {}
    for asset, ctx in zip(meta["universe"], ctxs):
        try:
            rates[asset["name"]] = float(ctx["funding"])
            prices[asset["name"]] = float(ctx["oraclePx"])
        except (KeyError, TypeError, ValueError):
            continue
    return rates, prices


def hourly_closes(coin, days):
    """Precios de cierre por hora de los últimos `days` días."""
    now = int(time.time() * 1000)
    c = info({"type": "candleSnapshot",
              "req": {"coin": coin, "interval": "1h", "startTime": now - days * 86400000, "endTime": now}})
    return [float(x["c"]) for x in c]


def leaderboard():
    return _request(LEADERBOARD_URL, timeout=120)["leaderboardRows"]
