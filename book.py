"""Cuenta simulada de perpetuos: efectivo (colateral + PnL realizado) y posiciones."""


class Book:
    def __init__(self, cash, pos=None, fees=0.0, trades=0, funding=0.0):
        self.cash = float(cash)
        self.pos = {c: list(v) for c, v in (pos or {}).items()}  # coin -> [tamaño, precio_entrada]
        self.fees = fees
        self.trades = trades
        self.funding = funding  # acumulado: positivo = pagado, negativo = cobrado

    def to_dict(self):
        return {"cash": self.cash, "pos": self.pos, "fees": self.fees, "trades": self.trades, "funding": self.funding}

    @classmethod
    def from_dict(cls, d):
        return cls(d["cash"], d["pos"], d.get("fees", 0.0), d.get("trades", 0), d.get("funding", 0.0))

    def size(self, coin):
        return self.pos.get(coin, [0.0, 0.0])[0]

    def equity(self, mids):
        eq = self.cash
        for coin, (sz, entry) in self.pos.items():
            eq += sz * (mids.get(coin, entry) - entry)
        return eq

    def gross(self, mids):
        return sum(abs(sz) * mids.get(c, e) for c, (sz, e) in self.pos.items())

    def apply_funding(self, rates, prices, hours):
        """Funding de perpetuos. `rates` es la tasa por hora de cada moneda: si es positiva,
        los largos pagan y los cortos cobran. Devuelve lo pagado (negativo = cobrado)."""
        paid = 0.0
        for coin, (sz, entry) in self.pos.items():
            rate = rates.get(coin)
            if rate:
                paid += sz * prices.get(coin, entry) * rate * hours
        self.cash -= paid
        self.funding += paid
        return paid

    def trade(self, coin, dsz, px, fee_rate):
        """Ejecuta dsz (con signo) al precio px. Devuelve el PnL realizado."""
        if dsz == 0:
            return 0.0
        sz, entry = self.pos.get(coin, [0.0, 0.0])
        fee = abs(dsz) * px * fee_rate
        self.cash -= fee
        self.fees += fee
        self.trades += 1
        realized = 0.0
        new = sz + dsz
        if sz == 0 or sz * dsz > 0:  # abrir o aumentar
            entry = (sz * entry + dsz * px) / new
        else:  # reducir, cerrar o dar la vuelta
            closed = min(abs(dsz), abs(sz)) * (1 if sz > 0 else -1)
            realized = closed * (px - entry)
            self.cash += realized
            if abs(dsz) > abs(sz):
                entry = px
        if abs(new) < 1e-12:
            self.pos.pop(coin, None)
        else:
            self.pos[coin] = [new, entry]
        return realized
