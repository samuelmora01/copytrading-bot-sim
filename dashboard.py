"""Panel HTML de los bots: genera panel.html (se abre en el navegador, se recarga solo).

  python3 bot/dashboard.py          # generar ahora
  open bot/panel.html               # abrirlo

Los bots lo regeneran solos cada 5 minutos.
"""
import html
import json
import os
import sqlite3
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get("COPYTRADING_OUT", os.path.join(HERE, "panel.html"))
DATA_ROOT = os.environ.get("COPYTRADING_DATA", os.path.join(HERE, "data"))  # demo: datos simulados
PROFILES = os.path.join(HERE, "profiles")
PAUSE_GAP = 600  # un hueco de más de 10 min entre ciclos = bot apagado (corte de luz, reinicio…)


def active_days(ts):
    """Días con el bot encendido: suma el tiempo entre ciclos seguidos, sin contar las pausas."""
    return sum(b - a for a, b in zip(ts, ts[1:]) if b - a <= PAUSE_GAP) / 86400


def _dd(values):
    peak, dd = (values[0] if values else 0), 0.0
    for v in values:
        peak = max(peak, v)
        dd = max(dd, (peak - v) / peak if peak else 0)
    return dd


def _downsample(rows, n=360):
    if len(rows) <= n:
        return rows
    step = len(rows) / n
    return [rows[int(i * step)] for i in range(n)] + [rows[-1]]


def profile_data(name):
    data_dir = os.path.join(DATA_ROOT, name)
    cfg = json.load(open(os.path.join(PROFILES, f"{name}.json")))
    state_path = os.path.join(data_dir, "state.json")
    if not os.path.exists(state_path):
        return None
    st = json.load(open(state_path))
    con = sqlite3.connect(f"file:{os.path.join(data_dir, 'journal.db')}?mode=ro", uri=True)
    q = lambda sql, *a: con.execute(sql, a).fetchall()  # noqa: E731

    main = q("SELECT ts, equity FROM equity WHERE book='main' ORDER BY ts")
    btc = dict(q("SELECT ts, equity FROM equity WHERE book='BTC' ORDER BY ts"))
    start = cfg["start_capital"]
    btc0 = next(iter(btc.values()), 0)
    serie = [(ts, eq / start - 1, (btc.get(ts, btc0) / btc0 - 1) if btc0 else 0) for ts, eq in _downsample(main)]
    eqs = [e for _, e in main]
    # Tiempo activo: huecos de más de 10 min entre ciclos cuentan como pausa.
    pausas = [(a[0], b[0] - a[0]) for a, b in zip(main, main[1:]) if b[0] - a[0] > PAUSE_GAP]
    total = (main[-1][0] - main[0][0]) if len(main) > 1 else 0
    activo = 1 - sum(d for _, d in pausas) / total if total else 1
    now = time.time()
    days = active_days([ts for ts, _ in main])  # solo tiempo encendido: es lo que cuenta para "listo"
    cal_days = (now - st["started"]) / 86400
    ret = eqs[-1] / start - 1 if eqs else 0
    btc_ret = serie[-1][2] if serie else 0
    dd = _dd(eqs)

    traders = []
    for addr in st["watch"]:
        e = [r[0] for r in q("SELECT equity FROM equity WHERE book=? ORDER BY ts", addr)]
        traders.append({
            "addr": addr, "peso": st["weights"].get(addr, 0),
            "ret": (e[-1] / e[0] - 1) if len(e) > 1 else 0, "dd": _dd(e),
            "pos": len((st["shadows"].get(addr) or {}).get("pos", {})),
        })
    traders.sort(key=lambda t: -t["ret"])

    observa_hasta = st["started"] + cfg["learning"]["min_history_days"] * 86400
    copiando = sum(1 for w in st["weights"].values() if w > 0)
    if st.get("halted_day") == time.strftime("%Y-%m-%d", time.gmtime()):
        estado = ("Detenido hoy por pérdida diaria", "alta")
    elif copiando:
        estado = (f"Copiando a {copiando} traders", "ok")
    elif now < observa_hasta:
        estado = (f"Observando hasta el {time.strftime('%d/%m %H:%M', time.localtime(observa_hasta))}", "info")
    else:
        estado = ("Ningún trader con resultado positivo: en efectivo", "media")

    cur = cfg.get("currency") or {"code": "USD", "per_usd": 1}
    return {
        "name": name, "desc": cfg.get("description", ""), "cur": cur, "start": start,
        "equity": eqs[-1] if eqs else start, "ret": ret, "btc_ret": btc_ret, "dd": dd, "days": days, "cal_days": cal_days,
        "fees": st["main"].get("fees", 0), "funding": st["main"].get("funding", 0), "trades": st["main"].get("trades", 0),
        "pos": st["main"]["pos"], "estado": estado, "traders": traders, "serie": serie,
        "blocked": {c: b for c, b in st.get("blocked", {}).items() if b["until"] > now},
        "btc_24h": st.get("btc_24h", 0),
        "last_trades": q("SELECT ts, coin, size, price, realized, reason FROM trades WHERE book='main' ORDER BY ts DESC LIMIT 12"),
        "events": q("SELECT ts, kind, detail FROM events ORDER BY ts DESC LIMIT 8"),
        "checks": [
            (days >= 28, f"≥ 28 días activos en simulación ({days:.1f})"),
            (ret > btc_ret, "gana a comprar BTC y esperar"),
            (ret > 0, "rentabilidad positiva"),
            (dd < cfg["ready_max_drawdown"], f"caída máxima < {cfg['ready_max_drawdown']:.0%}"),
        ],
        "last_ts": main[-1][0] if main else 0,
        "activo": activo, "pausas": pausas,
    }


def money(p, usd):
    c = p["cur"]
    if c["code"] == "USD":
        return f"${usd:,.2f}"
    return f"{usd * c['per_usd']:,.0f} {c['code']}".replace(",", ".")


def pct(x):
    return f"{x:+.2%}".replace(".", ",")


COLORS = {"conservador": "#0fa596", "arriesgado": "#d97a0b"}


def render(perfiles):
    e = html.escape
    now = time.strftime("%d/%m/%Y %H:%M")
    chart = {p["name"]: [[round(ts), round(r, 5), round(b, 5)] for ts, r, b in p["serie"]] for p in perfiles}

    cards = []
    for p in perfiles:
        stale = time.time() - p["last_ts"] > 600
        tone = {"ok": "ok", "info": "info", "media": "media", "alta": "alta"}[p["estado"][1]]
        cards.append(f"""
      <section class="card">
        <header class="card-h">
          <h2><span class="dot" style="background:{COLORS.get(p['name'], '#888')}"></span>{e(p['name'].capitalize())}</h2>
          <span class="badge {tone}">{e(p['estado'][0])}</span>
        </header>
        <p class="muted small">{e(p['desc'])}</p>
        {'<p class="warn">⚠ Sin datos nuevos hace más de 10 minutos: revisa que el servicio esté corriendo.</p>' if stale else ''}
        <p class="small muted">Activo el <b style="color:var(--ink)">{p['activo']:.0%}</b> del tiempo{f" · {len(p['pausas'])} pausa(s), la más larga de {max(d for _, d in p['pausas']) / 3600:.1f} h (desde {time.strftime('%d/%m %H:%M', time.localtime(max(p['pausas'], key=lambda x: x[1])[0]))})" if p['pausas'] else ""}</p>
        <div class="kpis">
          <div><p class="muted small">Capital</p><p class="big">{money(p, p['equity'])}</p><p class="muted small">inicio {money(p, p['start'])}</p></div>
          <div><p class="muted small">Rentabilidad</p><p class="big {'pos' if p['ret'] > 0 else 'neg' if p['ret'] < 0 else ''}">{pct(p['ret'])}</p><p class="muted small">BTC {pct(p['btc_ret'])}</p></div>
          <div><p class="muted small">Caída máxima</p><p class="big">{p['dd']:.1%}</p><p class="muted small">{p['days']:.1f} días activos de {p['cal_days']:.1f}</p></div>
          <div><p class="muted small">Costos</p><p class="big">{money(p, p['fees'] + p['funding'])}</p><p class="muted small">{p['trades']} operaciones · funding {money(p, p['funding'])}</p></div>
        </div>
        <h3>Posiciones abiertas</h3>
        <p class="small">{', '.join(f"{e(c)} {'largo' if v[0] > 0 else 'corto'} {abs(v[0]):.4g}" for c, v in p['pos'].items()) or '<span class="muted">Ninguna</span>'}</p>
        {('<h3>Monedas bloqueadas</h3><p class="small">' + ', '.join(f"{e(c)} ({e(b['why'])})" for c, b in p['blocked'].items()) + '</p>') if p['blocked'] else ''}
        <h3>Traders vigilados</h3>
        <table><thead><tr><th>Trader</th><th class="r">Peso</th><th class="r">Rent. sombra</th><th class="r">Caída</th><th class="r">Posic.</th></tr></thead><tbody>
        {''.join(f"<tr><td><a href='https://app.hyperliquid.xyz/explorer/address/{t['addr']}' target='_blank' rel='noopener' class='mono'>{t['addr'][:10]}…</a></td><td class='r'>{'<b>' + format(t['peso'], '.0%') + '</b>' if t['peso'] else '<span class=muted>—</span>'}</td><td class='r {'pos' if t['ret'] > 0 else 'neg' if t['ret'] < 0 else ''}'>{pct(t['ret'])}</td><td class='r'>{t['dd']:.1%}</td><td class='r'>{t['pos']}</td></tr>" for t in p['traders'])}
        </tbody></table>
        <h3>Últimas operaciones</h3>
        {('<table><thead><tr><th>Hora</th><th>Moneda</th><th class="r">Tamaño</th><th class="r">Precio</th><th class="r">PnL</th><th>Motivo</th></tr></thead><tbody>' + ''.join(f"<tr><td>{time.strftime('%d/%m %H:%M', time.localtime(ts))}</td><td>{e(c)}</td><td class='r {'pos' if s > 0 else 'neg'}'>{s:+.4g}</td><td class='r'>{px:,.4g}</td><td class='r'>{money(p, r) if r else '—'}</td><td class='muted'>{e(why)}</td></tr>" for ts, c, s, px, r, why in p['last_trades']) + '</tbody></table>') if p['last_trades'] else '<p class="muted small">Todavía no ha operado.</p>'}
        <h3>¿Listo para dinero real?</h3>
        <ul class="checks">{''.join(f"<li class='{'ok' if ok else ''}'>{'✓' if ok else '○'} {e(t)}</li>" for ok, t in p['checks'])}</ul>
        <h3>Eventos</h3>
        <ul class="events">{''.join(f"<li><span class='muted mono'>{time.strftime('%d/%m %H:%M', time.localtime(ts))}</span> <b>{e(k)}</b> {e(d[:140])}</li>" for ts, k, d in p['events'])}</ul>
      </section>""")

    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="60"><meta name="color-scheme" content="dark">
<title>Bots de copy-trading · panel</title>
<style>
:root{{--bg:#0b0e12;--s:#11151a;--s2:#181d24;--l:#262d37;--ink:#e7e9ec;--mu:#959ca7;--ok:#34d399;--alta:#f87171;--media:#facc15;--info:#60a5fa}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 -apple-system,system-ui,Segoe UI,sans-serif}}
main{{max-width:1300px;margin:auto;padding:24px 16px 48px}}h1{{font-size:22px;margin:0}}h2{{font-size:17px;margin:0;display:flex;align-items:center;gap:8px}}
h3{{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--mu);margin:22px 0 8px;font-weight:600}}
.muted{{color:var(--mu)}}.small{{font-size:12px}}.mono{{font-family:ui-monospace,Menlo,monospace}}.r{{text-align:right}}
.pos{{color:var(--ok)}}.neg{{color:var(--alta)}}.top{{display:flex;justify-content:space-between;align-items:end;gap:12px;flex-wrap:wrap;margin-bottom:20px}}
.grid{{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(min(100%,560px),1fr))}}
.card{{background:var(--s);border:1px solid var(--l);border-radius:16px;padding:20px;min-width:0}}.card-h{{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap}}
.dot{{width:10px;height:10px;border-radius:3px;display:inline-block}}.badge{{font-size:12px;border:1px solid;border-radius:99px;padding:2px 10px}}
.badge.ok{{color:var(--ok)}}.badge.info{{color:var(--info)}}.badge.media{{color:var(--media)}}.badge.alta{{color:var(--alta)}}
.warn{{color:var(--media);font-size:13px}}.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin-top:12px}}
.kpis>div{{background:var(--s2);border-radius:12px;padding:10px 12px}}.kpis p{{margin:0}}.big{{font:600 19px ui-monospace,Menlo,monospace;margin:2px 0!important}}
table{{width:100%;border-collapse:collapse;font-size:13px}}th{{color:var(--mu);font-weight:500;text-align:left;border-bottom:1px solid var(--l);padding:6px}}
td{{border-bottom:1px solid #1d232b;padding:6px;font-variant-numeric:tabular-nums}}a{{color:var(--ink)}}
.checks,.events{{list-style:none;padding:0;margin:0;font-size:13px}}.checks li{{color:var(--mu)}}.checks li.ok{{color:var(--ok)}}.events li{{padding:3px 0}}
.chart{{position:relative;background:var(--s);border:1px solid var(--l);border-radius:16px;padding:16px 16px 8px;margin-bottom:16px}}
.legend{{display:flex;gap:16px;font-size:12px;color:var(--mu);flex-wrap:wrap}}.legend span{{display:inline-flex;align-items:center;gap:6px}}
.sw{{width:14px;height:2px;display:inline-block}}#tip{{position:absolute;pointer-events:none;background:var(--s2);border:1px solid var(--l);border-radius:8px;padding:6px 10px;font-size:12px;display:none;white-space:nowrap}}
</style></head><body><main>
<div class="top"><div><h1>Bots de copy-trading</h1><p class="muted small" style="margin:4px 0 0">Simulación con dinero ficticio · actualizado {now} · se recarga cada minuto</p></div>
<p class="muted small" style="margin:0">BTC últimas 24 h: <b class="{'pos' if perfiles and perfiles[0]['btc_24h'] > 0 else 'neg'}">{pct(perfiles[0]['btc_24h']) if perfiles else '—'}</b></p></div>
<div class="chart"><div class="legend"><b style="color:var(--ink)">Rentabilidad acumulada</b>{''.join(f"<span><i class='sw' style='background:{COLORS.get(p['name'], '#888')}'></i>{e(p['name'].capitalize())}</span>" for p in perfiles)}<span><i class="sw" style="background:repeating-linear-gradient(90deg,#959ca7 0 4px,transparent 4px 7px)"></i>Comprar BTC y esperar</span></div>
<svg id="c" width="100%" height="220" role="img" aria-label="Rentabilidad acumulada de cada bot frente a BTC"></svg><div id="tip"></div></div>
<div class="grid">{''.join(cards)}</div>
<p class="muted small" style="margin-top:24px">Simulación: incluye comisiones, deslizamiento y funding de perpetuos. No es asesoría financiera.</p>
</main>
<script>
const D={json.dumps(chart)},C={json.dumps(COLORS)};
const svg=document.getElementById('c'),tip=document.getElementById('tip');
function draw(){{
  const W=svg.clientWidth,H=220,m={{t:10,r:10,b:22,l:52}},iw=W-m.l-m.r,ih=H-m.t-m.b;
  const all=Object.values(D).flat();if(!all.length){{svg.innerHTML='<text x="20" y="40" fill="#959ca7">Sin datos todavía</text>';return}}
  const t0=Math.min(...all.map(p=>p[0])),t1=Math.max(...all.map(p=>p[0]))||t0+1;
  const vs=all.flatMap(p=>[p[1],p[2]]);let lo=Math.min(0,...vs),hi=Math.max(0,...vs);const pad=(hi-lo)*.1||.01;lo-=pad;hi+=pad;
  const x=t=>m.l+(t-t0)/(t1-t0||1)*iw,y=v=>m.t+ih-(v-lo)/(hi-lo)*ih;
  let s='';for(let i=0;i<=4;i++){{const v=lo+(hi-lo)*i/4;s+=`<line x1="${{m.l}}" x2="${{W-m.r}}" y1="${{y(v)}}" y2="${{y(v)}}" stroke="#262d37" stroke-dasharray="2 4"/><text x="${{m.l-6}}" y="${{y(v)}}" dy=".32em" text-anchor="end" fill="#959ca7" font-size="10">${{(v*100).toFixed(1)}}%</text>`}}
  s+=`<line x1="${{m.l}}" x2="${{W-m.r}}" y1="${{y(0)}}" y2="${{y(0)}}" stroke="#3a434f"/>`;
  const first=Object.values(D).find(a=>a.length);if(first)s+=`<path d="${{first.map((p,i)=>(i?'L':'M')+x(p[0])+','+y(p[2])).join('')}}" fill="none" stroke="#959ca7" stroke-width="1.5" stroke-dasharray="4 3"/>`;
  for(const[k,a]of Object.entries(D))if(a.length)s+=`<path d="${{a.map((p,i)=>(i?'L':'M')+x(p[0])+','+y(p[1])).join('')}}" fill="none" stroke="${{C[k]||'#888'}}" stroke-width="2" stroke-linejoin="round"/>`;
  const f=t=>new Date(t*1000).toLocaleString('es-CO',{{day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'}});
  s+=`<text x="${{m.l}}" y="${{H-6}}" fill="#959ca7" font-size="10">${{f(t0)}}</text><text x="${{W-m.r}}" y="${{H-6}}" text-anchor="end" fill="#959ca7" font-size="10">${{f(t1)}}</text><line id="xh" y1="${{m.t}}" y2="${{m.t+ih}}" stroke="#959ca7" stroke-dasharray="3 3" visibility="hidden"/>`;
  svg.innerHTML=s;
  svg.onmousemove=e=>{{const r=svg.getBoundingClientRect(),t=t0+(e.clientX-r.left-m.l)/iw*(t1-t0);let rows=[],bt=null,xs=null;
    for(const[k,a]of Object.entries(D)){{if(!a.length)continue;let b=a[0];for(const p of a)if(Math.abs(p[0]-t)<Math.abs(b[0]-t))b=p;rows.push(`<div><i class="sw" style="background:${{C[k]}}"></i> ${{k}} <b>${{(b[1]*100).toFixed(2)}}%</b></div>`);bt=b;xs=x(b[0])}}
    if(!bt)return;rows.push(`<div class="muted">BTC ${{(bt[2]*100).toFixed(2)}}%</div>`);const xh=svg.querySelector('#xh');xh.setAttribute('x1',xs);xh.setAttribute('x2',xs);xh.setAttribute('visibility','visible');
    tip.innerHTML=`<div class="muted">${{f(bt[0])}}</div>`+rows.join('');tip.style.display='block';tip.style.left=Math.min(xs+12,W-180)+'px';tip.style.top='40px'}};
  svg.onmouseleave=()=>{{tip.style.display='none';const xh=svg.querySelector('#xh');if(xh)xh.setAttribute('visibility','hidden')}};
}}
draw();addEventListener('resize',draw);
</script></body></html>"""


def generate():
    names = sorted(f[:-5] for f in os.listdir(PROFILES) if f.endswith(".json"))
    perfiles = [p for p in (profile_data(n) for n in names) if p]
    tmp = OUT + ".tmp"
    with open(tmp, "w") as f:
        f.write(render(perfiles))
    os.replace(tmp, OUT)
    return OUT


if __name__ == "__main__":
    print(generate())
