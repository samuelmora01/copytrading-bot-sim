# Copy-trading bot que aprende · Learning copy-trading bot

> **Proyecto educativo en simulación; no es asesoría financiera ni opera dinero real.**
> *Educational paper-trading project; not financial advice and it never trades real money.*

[Español](#español) · [English](#english) · Demo estática / static demo: `docs/demo/index.html`

![Panel](docs/capturas/01-panel-resumen.png)

---

## Español

### Problema
Copiar a un trader "exitoso" suele fallar: el pasado brillante puede ser suerte, y un trader grande
puede ser inviable de copiar (retraso, comisiones, deslizamiento). ¿Cómo decidir **a quién** seguir y
**cuánto** asignarle sin arriesgar dinero?

### Qué hace
Dos bots en paralelo (perfil *conservador* y *arriesgado*) que, con **dinero ficticio**, copian a
traders públicos de Hyperliquid, **aprenden** cuáles merece la pena seguir y reparten el capital en
función de ello. Solo lectura de la API pública: sin cuentas, sin claves, solo Python 3 (stdlib).

### Arquitectura
```mermaid
flowchart LR
  API[(API pública\nHyperliquid)] --> D[discover.py\nfiltra traders]
  D --> W[Lista vigilada]
  API --> R[run.py\nciclo cada 60 s]
  W --> R
  R --> S[Cuentas sombra\n1 por trader]
  R --> M[Cuenta principal\nsimulada]
  S --> L[learn\npesos por trader]
  L --> M
  P[Protecciones\nstop, volatilidad,\ncrash BTC, errores] --> M
  M --> DB[(SQLite + state.json)]
  DB --> DASH[dashboard.py\npanel HTML]
  DB --> REP[report.py\ninforme]
```

### Cómo aprende los pesos
1. `discover.py` filtra el leaderboard (descarta market makers, scalpers, cuentas inactivas y rachas de suerte).
2. Cada trader tiene una **cuenta sombra** que lo copia solo a él, con 1 min de retraso, comisiones y
   deslizamiento: mide si copiarle *a él* funciona, no si él gana.
3. Tras un periodo de observación, `learn` reparte el capital: más a quien rinde con poca caída
   (rentabilidad penalizada por drawdown, tope por trader), cero a quien pierde; retira a quien cae
   demasiado y busca sustitutos. Se repite cada 12–24 h.

### Gestión de riesgo
Apalancamiento máximo y tope por moneda; corte por pérdida diaria (kill-switch); **stop-loss propio**
con enfriamiento; reducción de tamaño por **volatilidad** inusual; compras reducidas si **BTC se desploma** en 24 h;
bloqueo de monedas con **errores repetidos**; tamaño mínimo de orden realista. Detalle en `profiles/*.json`.

### Métricas que reporta
Rentabilidad vs. "comprar BTC y esperar", caída máxima, costos (comisiones + funding), nº de operaciones,
rentabilidad y caída de cada cuenta sombra, % de tiempo activo y un checklist "¿listo para real?"
(≥ 28 días, rentabilidad positiva, gana a BTC, caída máxima bajo el límite).

### Stack
Python 3 (stdlib: `urllib`, `sqlite3`, `json`), SQLite, HTML/SVG generado sin dependencias.

### Correrlo en simulación
```bash
cp .env.example .env            # opcional: no hay claves que configurar
python3 run.py conservador      # o: arriesgado  (modo paper por defecto; otro modo se rechaza)
python3 report.py               # informe en terminal
python3 dashboard.py            # genera panel.html
python3 -m pytest -q            # pruebas
```
### Demo sin red (datos sintéticos)
```bash
python3 demo/generate_demo.py   # genera docs/demo/index.html con datos inventados
```
`docs/demo/` es un sitio estático (`vercel.json` ya lo apunta): se puede desplegar gratis en Vercel. No se conecta a ningún exchange.

### Capturas
`docs/capturas/` (panel con datos sintéticos).

---

## English

### Problem
Copying a "successful" trader often fails: a great track record may be luck, and a big trader may be
impossible to copy (latency, fees, slippage). How do you decide **whom** to follow and **how much**
to allocate, without risking money?

### What it does
Two parallel bots (*conservative* and *aggressive* profiles) that, with **fake money**, copy public
Hyperliquid traders, **learn** which ones are worth following and allocate capital accordingly.
Read-only public API: no accounts, no keys, Python 3 stdlib only.

### Architecture
See the Mermaid diagram above: discovery → watchlist → 60 s loop → per-trader shadow accounts →
learned weights → simulated main account (with protections) → SQLite/JSON → HTML dashboard and report.

### How weights are learned
Each trader gets a *shadow account* that copies only them (1-min delay, fees, slippage), measuring
whether copying *them* works. After an observation period, capital goes to traders with good return and
low drawdown (drawdown-penalised score, per-trader cap); losers get zero, deep drawdowns are retired and replaced.

### Risk management
Max leverage and per-coin cap, daily-loss kill-switch, own stop-loss with cooldown, volatility-scaled sizing,
BTC-crash de-risking, repeated-mistake coin blocking, realistic minimum order size.

### Metrics
Return vs. buy-and-hold BTC, max drawdown, fees + funding, trade count, per-trader shadow return/drawdown,
uptime, and a "ready for real?" checklist.

### Stack
Python 3 stdlib, SQLite, dependency-free HTML/SVG.

### Run it (paper mode)
```bash
python3 run.py conservador && python3 report.py && python3 dashboard.py
python3 demo/generate_demo.py   # offline demo with synthetic data
```
Real execution is **intentionally not implemented**; any non-`paper` mode is rejected.

> **Disclaimer:** educational simulation only. Not financial advice. It does not trade real money.
