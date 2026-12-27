"""Self-contained, interactive HTML report (no external dependencies)."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from .engine import ReconResult

CAUSE_COLORS = {
    "Not counted": "#f59e0b",
    "Not in system": "#a78bfa",
    "Blank system qty": "#fb923c",
    "Timing / cut-off": "#38bdf8",
    "Possible wrong location": "#818cf8",
    "Duplicate posting": "#f472b6",
    "Unit-of-measure mismatch": "#22d3ee",
    "Transposition error": "#facc15",
    "Shrink / loss": "#f87171",
    "Overage / unposted receipt": "#34d399",
    "Unexplained": "#94a3b8",
}


def _records(df, cols):
    out = df[cols].copy()
    for c in out.columns:
        if out[c].dtype == object:
            out[c] = out[c].fillna("")
    return json.loads(out.to_json(orient="records"))


def render_html(result: ReconResult, path: str | Path, sources: dict | None = None) -> Path:
    cfg = result.config
    d = result.detail
    payload = {
        "title": cfg.title,
        "company": cfg.company,
        "generated": datetime.now().strftime("%b %d, %Y · %I:%M %p"),
        "sources": sources or {},
        "tolerance": {"qty_pct": cfg.qty_tolerance_pct, "value": cfg.value_tolerance},
        "summary": result.summary,
        "unit": cfg.unit_label,
        "warnings": result.warnings,
        "causes": _records(result.by_cause, ["root_cause", "skus", "net_units", "net_value", "gross_value", "uncounted_value"]),
        "locations": _records(result.by_location, ["location", "skus", "accurate_skus", "accuracy", "net_value", "gross_value", "uncounted_value"]),
        "rows": _records(
            d[~d["within_tolerance"]],
            ["sku", "description", "location", "system_qty", "count_qty", "variance_qty",
             "variance_pct", "unit_cost", "variance_value", "uncounted_value", "root_cause", "evidence"],
        ),
        "colors": CAUSE_COLORS,
    }
    html = TEMPLATE.replace("__DATA__", json.dumps(payload, default=float)).replace("__TITLE__", cfg.title)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root{
  --bg:#070b17; --panel:rgba(255,255,255,.035); --panel-2:rgba(255,255,255,.06);
  --line:rgba(255,255,255,.08); --text:#e7ecf6; --muted:#8a96b2; --faint:#5b6684;
  --a1:#5eead4; --a2:#38bdf8; --a3:#6366f1; --good:#34d399; --bad:#f87171; --warn:#fbbf24;
  --r:18px;
}
*{box-sizing:border-box;margin:0;padding:0}
html{background:var(--bg)}
body{font:14px/1.5 ui-sans-serif,-apple-system,"Segoe UI",Inter,Roboto,sans-serif;color:var(--text);
  min-height:100vh;
  background:
    radial-gradient(1200px 600px at 85% -10%,rgba(99,102,241,.22),transparent 60%),
    radial-gradient(900px 500px at -10% 10%,rgba(56,189,248,.14),transparent 60%),
    radial-gradient(700px 400px at 50% 110%,rgba(94,234,212,.08),transparent 60%),
    var(--bg);}
.wrap{max-width:1280px;margin:0 auto;padding:36px 28px 60px}
.num{font-variant-numeric:tabular-nums}

/* header */
header{display:flex;align-items:flex-end;justify-content:space-between;gap:24px;flex-wrap:wrap;margin-bottom:28px}
.brand{display:flex;align-items:center;gap:14px}
.logo{width:46px;height:46px;border-radius:14px;display:grid;place-items:center;
  background:linear-gradient(135deg,rgba(94,234,212,.18),rgba(99,102,241,.25));border:1px solid var(--line);
  box-shadow:0 0 0 1px rgba(255,255,255,.02) inset,0 10px 30px -10px rgba(56,189,248,.5)}
.eyebrow{font-size:11px;letter-spacing:.16em;text-transform:uppercase;color:var(--a2);font-weight:600}
h1{font-size:28px;font-weight:700;letter-spacing:-.02em;
  background:linear-gradient(90deg,#fff,#b9c6e4);-webkit-background-clip:text;background-clip:text;color:transparent}
.meta{display:flex;gap:8px;flex-wrap:wrap}
.chip{font-size:12px;color:var(--muted);padding:6px 11px;border-radius:999px;background:var(--panel);border:1px solid var(--line)}
.chip b{color:var(--text);font-weight:600}

/* warnings */
.warnings{border-color:rgba(251,191,36,.35);margin-bottom:16px}
.card.warnings h2{color:var(--warn)} .warnings li{margin:0 0 6px 18px;font-size:13px;overflow-wrap:anywhere}

/* cards */
.card{background:var(--panel);border:1px solid var(--line);border-radius:var(--r);padding:20px;
  backdrop-filter:blur(12px);position:relative;overflow:hidden}
.card h2{font-size:13px;font-weight:600;color:var(--muted);letter-spacing:.02em;margin-bottom:14px;display:flex;justify-content:space-between;align-items:center}
.grid{display:grid;gap:16px}
.kpis{grid-template-columns:repeat(4,1fr);margin-bottom:16px}
.kpi{padding:18px}
.kpi .label{font-size:11.5px;color:var(--muted);text-transform:uppercase;letter-spacing:.08em}
.kpi .value{font-size:26px;font-weight:700;letter-spacing:-.02em;margin-top:6px}
.kpi .sub{font-size:12px;color:var(--faint);margin-top:2px}
.kpi::after{content:"";position:absolute;inset:auto -40% -60% auto;width:140px;height:140px;border-radius:50%;
  background:radial-gradient(circle,var(--glow,rgba(56,189,248,.18)),transparent 70%)}
.good{color:var(--good)} .bad{color:var(--bad)} .warn{color:var(--warn)}
.row2{grid-template-columns:320px 1.25fr 1fr;margin-bottom:16px}

/* ring */
.ring{display:grid;place-items:center;padding:6px 0 2px}
.ring-legend{display:flex;justify-content:space-around;margin-top:12px;text-align:center}
.ring-legend div{font-size:12px;color:var(--muted)} .ring-legend b{display:block;font-size:18px;color:var(--text)}

/* bars */
.bar-row{display:grid;grid-template-columns:205px 1fr 112px;align-items:center;gap:12px;padding:7px 0}
.bar-row .name{font-size:13px;display:flex;align-items:center;gap:8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.dot{width:8px;height:8px;border-radius:50%;flex:none}
.track{height:10px;border-radius:99px;background:rgba(255,255,255,.05);overflow:hidden}
.fill{height:100%;border-radius:99px;width:0;transition:width 1.1s cubic-bezier(.2,.8,.2,1)}
.bar-row .amt{text-align:right;font-size:13px;font-weight:600}
.bar-row .amt small{display:block;font-weight:400;color:var(--faint);font-size:11px}

/* table */
.toolbar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:14px}
.search{flex:1;min-width:220px;background:rgba(0,0,0,.25);border:1px solid var(--line);border-radius:12px;
  padding:10px 14px;color:var(--text);font:inherit;outline:none}
.search:focus{border-color:rgba(56,189,248,.6);box-shadow:0 0 0 4px rgba(56,189,248,.12)}
.filter{cursor:pointer;user-select:none;font-size:12px;padding:6px 11px;border-radius:999px;border:1px solid var(--line);
  background:var(--panel);color:var(--muted);display:flex;align-items:center;gap:6px;transition:.15s}
.filter:hover{color:var(--text)} .filter.on{color:var(--text);background:var(--panel-2);border-color:rgba(255,255,255,.2)}
.tbl-wrap{overflow:auto;max-height:620px;border-radius:12px;border:1px solid var(--line)}
table{width:100%;border-collapse:collapse;font-size:13px}
thead th{position:sticky;top:0;background:#0d1326;text-align:left;font-weight:600;color:var(--muted);font-size:11.5px;
  text-transform:uppercase;letter-spacing:.06em;padding:11px 12px;border-bottom:1px solid var(--line);cursor:pointer;white-space:nowrap}
thead th.r,td.r{text-align:right}
thead th:hover{color:var(--text)} thead th.sorted{color:var(--a2)}
tbody td{padding:11px 12px;border-bottom:1px solid rgba(255,255,255,.045);vertical-align:top}
tbody tr{transition:background .12s} tbody tr:hover{background:rgba(255,255,255,.035)}
.sku{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px;color:#c7d2fe}
.desc{color:var(--muted);font-size:12px}
.tag{display:inline-flex;align-items:center;gap:6px;font-size:11.5px;padding:3px 9px;border-radius:999px;white-space:nowrap;
  border:1px solid}
.evidence{color:var(--muted);font-size:12px;max-width:340px}
.count{font-size:12px;color:var(--faint)}
.loc-acc{display:flex;align-items:center;gap:10px;justify-content:flex-end}
.mini{width:70px;height:6px;border-radius:9px;background:rgba(255,255,255,.06);overflow:hidden}
.mini i{display:block;height:100%;border-radius:9px}
footer{margin-top:28px;display:flex;justify-content:space-between;color:var(--faint);font-size:12px;flex-wrap:wrap;gap:8px}
.fade{opacity:0;transform:translateY(8px);animation:in .6s ease forwards}
@keyframes in{to{opacity:1;transform:none}}
@media (max-width:1100px){.kpis{grid-template-columns:repeat(2,1fr)}.row2{grid-template-columns:1fr}}
@media (max-width:640px){.bar-row{grid-template-columns:120px 1fr 80px}}
@media print{body{background:#fff;color:#111}.card{border-color:#ddd;background:#fff}.tbl-wrap{max-height:none}}
</style>
</head>
<body>
<div class="wrap">
  <header class="fade">
    <div class="brand">
      <div class="logo">
        <svg width="26" height="26" viewBox="0 0 26 26" fill="none">
          <defs><linearGradient id="lg" x1="0" y1="0" x2="26" y2="26"><stop stop-color="#5eead4"/><stop offset="1" stop-color="#6366f1"/></linearGradient></defs>
          <path d="M2 21 L9.5 8.5 L13.5 14 L16.5 9.5 L24 21 Z" fill="url(#lg)" opacity=".95"/>
          <path d="M9.5 8.5 L11.4 11.6 L10 11 L8.4 10.4 Z" fill="#fff" opacity=".9"/>
          <path d="M16.5 9.5 L18.1 12 L16.6 11.4 L15.4 11.7 Z" fill="#fff" opacity=".8"/>
        </svg>
      </div>
      <div>
        <div class="eyebrow" id="company"></div>
        <h1 id="title"></h1>
      </div>
    </div>
    <div class="meta" id="meta"></div>
  </header>

  <section class="card warnings" id="warnings" hidden><h2>Warnings</h2><ul id="warningList"></ul></section>

  <section class="grid kpis" id="kpis"></section>

  <section class="grid row2">
    <div class="card fade" style="animation-delay:.15s">
      <h2>Count accuracy, incl. uncounted <span class="count" id="tol"></span></h2>
      <div class="ring" id="ring"></div>
      <div class="ring-legend" id="ringLegend"></div>
    </div>
    <div class="card fade" style="animation-delay:.22s">
      <h2>Root causes by $ impact <span class="count" id="explained"></span></h2>
      <div id="causes"></div>
    </div>
    <div class="card fade" style="animation-delay:.29s">
      <h2>Zones <span class="count">accuracy incl. uncounted</span></h2>
      <div class="tbl-wrap" style="max-height:300px;border:none">
        <table><thead><tr><th>Zone</th><th class="r" id="zoneUnit"></th><th class="r">Accuracy</th><th class="r">Net $</th></tr></thead>
        <tbody id="locs"></tbody></table>
      </div>
    </div>
  </section>

  <section class="card fade" style="animation-delay:.36s">
    <h2>Exceptions <span class="count" id="rowcount"></span></h2>
    <div class="toolbar">
      <input class="search" id="q" placeholder="Search SKU, description, location or evidence…">
      <div id="filters" style="display:flex;gap:6px;flex-wrap:wrap"></div>
    </div>
    <div class="tbl-wrap">
      <table>
        <thead><tr id="head"></tr></thead>
        <tbody id="rows"></tbody>
      </table>
    </div>
  </section>

  <footer><span>Generated by <b>recon-engine</b> · Blue Peak Intelligence</span><span id="gen"></span></footer>
</div>

<script>
const D = __DATA__;
const S = D.summary, C = D.colors;
const $ = id => document.getElementById(id);
const money = (v, sign) => { if(v==null) return '—'; const s = Math.abs(v).toLocaleString(undefined,{style:'currency',currency:'USD',maximumFractionDigits:0});
  return (v<0?'−':(sign&&v>0?'+':'')) + s; };
const num = (v, sign) => v==null ? '—' : (v<0?'−':(sign&&v>0?'+':'')) + Math.abs(v).toLocaleString(undefined,{maximumFractionDigits:2});
const pct = (v, d=1) => v==null ? '—' : (v*100).toFixed(d) + '%';
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const hex2rgba = (h,a) => { const n=parseInt(h.slice(1),16); return `rgba(${n>>16},${n>>8&255},${n&255},${a})`; };

const tone = v => v==null?'':v<0?'bad':'good';

$('company').textContent = D.company;
$('title').textContent = D.title;
$('gen').textContent = D.generated;
$('meta').innerHTML = [
  ['Run', D.generated], ...Object.entries(D.sources).map(([k,v]) => [k, v])
].map(([k,v]) => `<span class="chip">${esc(k)} <b>${esc(v)}</b></span>`).join('');
$('tol').textContent = `±${pct(D.tolerance.qty_pct,0)} / $${D.tolerance.value}`;
$('explained').textContent = `${pct(S.explained_pct,0)} of exception variance $ explained`;

$('zoneUnit').textContent = D.unit + 's';
$('warnings').hidden = !D.warnings.length;
$('warningList').innerHTML = D.warnings.map(w => `<li>${esc(w)}</li>`).join('');

const kpis = [
  [D.unit+' accuracy', pct(S.accuracy_pct), `${S.skus_accurate.toLocaleString()} of ${S.skus_reviewed.toLocaleString()} ${D.unit}s · includes uncounted`, S.accuracy_pct>=.95?'good':S.accuracy_pct>=.9?'warn':'bad', 'rgba(52,211,153,.18)'],
  ['Dollar accuracy', pct(S.dollar_accuracy_pct), `of ${money(S.counted_book_value)} book · counted items only`, S.dollar_accuracy_pct==null?'':S.dollar_accuracy_pct>=.98?'good':'warn', 'rgba(56,189,248,.18)'],
  ['Net variance', money(S.net_variance_value,true), `${num(S.net_variance_units,true)} units · counted items only`, S.net_variance_value<0?'bad':'good', 'rgba(248,113,113,.16)'],
  ['Gross variance', money(S.gross_variance_value), 'absolute $ · counted items only', '', 'rgba(99,102,241,.2)'],
  ['Uncounted book value', money(S.uncounted_book_value), `${S.uncounted_skus.toLocaleString()} ${D.unit}${S.uncounted_skus===1?'':'s'} · not in variance`, S.uncounted_skus?'warn':'good', 'rgba(245,158,11,.18)'],
  ['Blank system qty', S.blank_system_skus.toLocaleString(), `${D.unit}${S.blank_system_skus===1?'':'s'} · not in variance`, S.blank_system_skus?'warn':'good', 'rgba(251,146,60,.16)'],
  ['Exceptions', S.exceptions.toLocaleString(), D.unit+'s · includes uncounted', S.exceptions?'warn':'good', 'rgba(251,191,36,.16)'],
  ['Explained', pct(S.explained_pct,0), 'of exception variance $ by rule', '', 'rgba(94,234,212,.18)'],
];
$('kpis').innerHTML = kpis.map(([l,v,s,cls,g],i) =>
  `<div class="card kpi fade" style="--glow:${g};animation-delay:${i*.05}s"><div class="label">${l}</div>
   <div class="value num ${cls}">${v}</div><div class="sub">${s}</div></div>`).join('');

// ring
(function(){
  const r=78, c=2*Math.PI*r, a=S.accuracy_pct;
  $('ring').innerHTML = `<svg width="200" height="200" viewBox="0 0 200 200">
    <defs><linearGradient id="rg" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#5eead4"/><stop offset="1" stop-color="#6366f1"/></linearGradient>
    <filter id="gl"><feGaussianBlur stdDeviation="4"/></filter></defs>
    <circle cx="100" cy="100" r="${r}" stroke="rgba(255,255,255,.06)" stroke-width="14" fill="none"/>
    <circle id="arcGlow" cx="100" cy="100" r="${r}" stroke="url(#rg)" stroke-width="14" fill="none" stroke-linecap="round"
      stroke-dasharray="${c}" stroke-dashoffset="${c}" transform="rotate(-90 100 100)" filter="url(#gl)" opacity=".55"
      style="transition:stroke-dashoffset 1.4s cubic-bezier(.2,.8,.2,1)"/>
    <circle id="arc" cx="100" cy="100" r="${r}" stroke="url(#rg)" stroke-width="14" fill="none" stroke-linecap="round"
      stroke-dasharray="${c}" stroke-dashoffset="${c}" transform="rotate(-90 100 100)"
      style="transition:stroke-dashoffset 1.4s cubic-bezier(.2,.8,.2,1)"/>
    <text x="100" y="98" text-anchor="middle" fill="#fff" font-size="34" font-weight="700" class="num">${pct(a)}</text>
    <text x="100" y="122" text-anchor="middle" fill="#8a96b2" font-size="12" letter-spacing="1.5">${D.unit.toUpperCase()} ACCURACY</text></svg>`;
  requestAnimationFrame(()=>setTimeout(()=>{ ['arc','arcGlow'].forEach(id=>$(id).style.strokeDashoffset = c*(1-a)); },120));
  $('ringLegend').innerHTML = `<div><b class="num">${S.skus_reviewed.toLocaleString()}</b>reviewed</div>
    <div><b class="num">${S.uncounted_skus}</b>not counted</div><div><b class="num">${S.not_in_system}</b>not in system</div>`;
})();

// causes
(function(){
  // Uncounted stock has no variance, so its bar shows uncounted book value instead.
  const amount = c => c.root_cause==='Not counted' ? c.uncounted_value : c.gross_value;
  const max = Math.max(...D.causes.map(c=>Math.abs(amount(c))), 1);
  $('causes').innerHTML = D.causes.map(c => `<div class="bar-row">
    <div class="name"><span class="dot" style="background:${C[c.root_cause]};box-shadow:0 0 10px ${C[c.root_cause]}"></span>${esc(c.root_cause)}</div>
    <div class="track"><div class="fill" data-w="${Math.abs(amount(c))/max*100}" style="background:linear-gradient(90deg,${hex2rgba(C[c.root_cause],.55)},${C[c.root_cause]})"></div></div>
    <div class="amt num">${money(amount(c))}<small>${c.skus} ${D.unit}${c.skus>1?'s':''}${c.root_cause==='Not counted'?', uncounted':''}</small></div></div>`).join('')
    || '<div class="count">No exceptions. Clean count.</div>';
  setTimeout(()=>document.querySelectorAll('.fill').forEach(f=>f.style.width=f.dataset.w+'%'),200);
})();

// locations
$('locs').innerHTML = D.locations.map(l => {
  const col = l.accuracy>=.95?'var(--good)':l.accuracy>=.9?'var(--warn)':'var(--bad)';
  return `<tr><td>${esc(l.location)}</td><td class="r num">${l.skus}</td>
  <td class="r"><div class="loc-acc"><span class="num">${pct(l.accuracy,0)}</span><span class="mini"><i style="width:${l.accuracy*100}%;background:${col}"></i></span></div></td>
  <td class="r num ${l.net_value<0?'bad':l.net_value>0?'good':''}">${money(l.net_value,true)}${l.uncounted_value?`<div class="desc" style="white-space:nowrap">${money(l.uncounted_value)} uncounted</div>`:''}</td></tr>`;}).join('');

// exceptions table
const cols = [
  ['sku','SKU'],['location','Loc'],['system_qty','Book','r'],['count_qty','Count','r'],['variance_qty','Var units','r'],
  ['variance_pct','Var %','r'],['variance_value','Var $','r'],['uncounted_value','Uncounted $','r'],['root_cause','Root cause'],['evidence','Evidence']];
let sortKey='variance_value', sortAbs=true, sortDir=1, active=new Set(), q='';
$('head').innerHTML = cols.map(([k,l,cls]) => `<th data-k="${k}" class="${cls||''}">${l}</th>`).join('');
$('head').onclick = e => { const k=e.target.dataset.k; if(!k) return;
  if(k===sortKey) sortDir*=-1; else { sortKey=k; sortDir=1; sortAbs=['variance_value','variance_qty','variance_pct','uncounted_value'].includes(k); } draw(); };
const causesPresent = [...new Set(D.rows.map(r=>r.root_cause))];
$('filters').innerHTML = causesPresent.map(c => `<span class="filter" data-c="${esc(c)}"><span class="dot" style="background:${C[c]}"></span>${esc(c)}</span>`).join('');
$('filters').onclick = e => { const f=e.target.closest('.filter'); if(!f) return; const c=f.dataset.c;
  active.has(c)?active.delete(c):active.add(c); f.classList.toggle('on'); draw(); };
$('q').oninput = e => { q=e.target.value.toLowerCase(); draw(); };

function draw(){
  let rows = D.rows.filter(r => (!active.size || active.has(r.root_cause)) &&
    (!q || [r.sku,r.description,r.location,r.evidence,r.root_cause].join(' ').toLowerCase().includes(q)));
  rows.sort((a,b) => { let x=a[sortKey], y=b[sortKey];
    if(x==null||y==null) return (x==null)-(y==null); // unknown values last
    if(sortAbs){x=Math.abs(x);y=Math.abs(y); return (y-x)*sortDir;}
    return (typeof x==='number' ? x-y : String(x).localeCompare(String(y)))*sortDir; });
  document.querySelectorAll('#head th').forEach(th=>th.classList.toggle('sorted', th.dataset.k===sortKey));
  $('rowcount').textContent = `${rows.length} of ${D.rows.length} shown`;
  $('rows').innerHTML = rows.map(r => { const col=C[r.root_cause]||'#94a3b8';
    return `<tr>
    <td><div class="sku">${esc(r.sku)}</div><div class="desc">${esc(r.description)}</div></td>
    <td>${esc(r.location)}</td>
    <td class="r num">${num(r.system_qty)}</td><td class="r num">${num(r.count_qty)}</td>
    <td class="r num ${tone(r.variance_qty)}">${num(r.variance_qty,true)}</td>
    <td class="r num">${pct(r.variance_pct,0)}</td>
    <td class="r num ${tone(r.variance_value)}" style="font-weight:600">${money(r.variance_value,true)}</td>
    <td class="r num">${money(r.uncounted_value)}</td>
    <td><span class="tag" style="color:${col};border-color:${hex2rgba(col,.35)};background:${hex2rgba(col,.08)}"><span class="dot" style="background:${col}"></span>${esc(r.root_cause)}</span></td>
    <td class="evidence">${esc(r.evidence)}</td></tr>`; }).join('')
    || '<tr><td colspan="10" style="text-align:center;color:var(--faint);padding:30px">No matching exceptions</td></tr>';
}
draw();
</script>
</body>
</html>
"""
