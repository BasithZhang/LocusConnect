// Crowd Insights page: booth, sponsor, gate and zone analytics for a venue run (GET /api/venue/insights?run=…,
// made by scripts/venue_insights.py). Phase 1 of the analytics plan: everything comes from the simulated runs.
(() => {
  'use strict';
  const root = document.getElementById('insights-root');
  if (!root) return;
  const NS = 'http://www.w3.org/2000/svg';
  const SERIES = ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4'];
  const BLUES = ['#cde2fb', '#b7d3f6', '#9ec5f4', '#86b6ef', '#6da7ec', '#5598e7', '#3987e5', '#2a78d6', '#256abf', '#1c5cab', '#184f95', '#104281', '#0d366b'];
  const DIV_NEG = '#eb6834', DIV_POS = '#2a78d6', DIV_MID = '#e4e4e1';
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const num = (v, d = 0) => v === null || v === undefined || !Number.isFinite(+v) ? '—' : (+v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d });
  const pct = (v, d = 0) => v === null || v === undefined || !Number.isFinite(v) ? '—' : (v * 100).toFixed(d) + ' %';
  const mmss = s => !Number.isFinite(s) ? '—' : Math.floor(s / 60) + ':' + String(Math.round(s % 60)).padStart(2, '0');
  const dur = s => !Number.isFinite(s) ? '—' : s < 90 ? Math.round(s) + ' s' : (s / 60).toFixed(1) + ' min';
  const svgEl = (tag, attrs, parent, text) => {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (text !== undefined) e.textContent = text;
    if (parent) parent.append(e);
    return e;
  };
  const h = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html !== undefined) e.innerHTML = html; return e; };

  let runs = [], data = null, runId = null, src = 'truth', metric = 'visitors', selected = null;
  let sortKey = 'rank', sortDir = 1, showAll = false;
  const pref = (k, v) => { try { if (v === undefined) return localStorage.getItem('ins.' + k); localStorage.setItem('ins.' + k, v); } catch (_) { return null; } };

  const METRICS = {
    visitors: { label: 'Visitors (stayed ≥ 10 s)', get: b => b.visitors, fmt: v => num(v) },
    passers: { label: 'Passers-by (came within 3 m)', get: b => b.passers, fmt: v => num(v) },
    engaged: { label: 'Engaged (stayed ≥ 60 s)', get: b => b.engaged, fmt: v => num(v) },
    engagement_rate: { label: 'Engagement rate (engaged ÷ passers-by)', get: b => b.engagement_rate, fmt: v => pct(v) },
    dwell_median: { label: 'Median visit length', get: b => b.dwell_median, fmt: v => dur(v) },
    tier: { label: 'Spot tier (traffic past the spot)', get: b => ({ low: 0, standard: 1, prime: 2 })[b.tier], fmt: v => ['Low traffic', 'Standard', 'Prime'][v] || '—' },
    show: { label: 'Show effect (change while the show runs)', get: b => b.show && b.show[0] ? b.show[0].change : null, fmt: v => v === null || v === undefined ? '—' : (v > 0 ? '+' : '') + Math.round(v * 100) + ' %' },
  };

  // ------------------------------------------------------------ charts
  function tipFor(fig) { const t = h('div', 'ins-tip'); t.hidden = true; fig.append(t); return t; }
  function placeTip(tip, svg, xFrac) {
    const r = svg.getBoundingClientRect();
    tip.hidden = false;
    tip.style.left = Math.min(r.width - 200, Math.max(0, xFrac * r.width + 12)) + 'px';
  }
  function lineChart(host, opt) {
    // opt: {title, sub, yLabel, series:[{name, color, pts:[[x, y]]}], markers:[{x, label}], yFmt}
    const W = 640, H = 250, L = 50, R = 110, T = 14, B = 34;
    const fig = h('figure', 'ins-fig', '<figcaption><strong>' + esc(opt.title) + '</strong><span>' + esc(opt.sub || '') + '</span></figcaption>');
    const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': opt.title });
    fig.append(svg);
    const all = opt.series.flatMap(s => s.pts);
    if (!all.length) { fig.append(h('p', 'ins-note', 'No data for this run. Pick another venue run above.')); host.append(fig); return; }
    const x1 = Math.max(...all.map(p => p[0])) || 1, yMax = (Math.max(...all.map(p => p[1])) || 1) * 1.08;
    const X = x => L + x / x1 * (W - L - R), Y = y => T + (1 - y / yMax) * (H - T - B);
    const yf = opt.yFmt || (v => num(v, yMax < 8 ? 1 : 0));
    for (let i = 0; i <= 4; i++) {
      const v = yMax * i / 4;
      svgEl('line', { x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: i ? 'g-grid' : 'g-base' }, svg);
      svgEl('text', { x: L - 6, y: Y(v) + 4, 'text-anchor': 'end', class: 'g-tick' }, svg, yf(v));
    }
    const step = x1 > 900 ? 120 : 60;
    for (let x = 0; x <= x1 + 1e-6; x += step) svgEl('text', { x: X(x), y: H - B + 15, 'text-anchor': 'middle', class: 'g-tick' }, svg, mmss(x));
    svgEl('text', { x: (L + W - R) / 2, y: H - 4, 'text-anchor': 'middle', class: 'g-axis' }, svg, 'time since the run started (min:s)');
    svgEl('text', { x: 11, y: (T + H - B) / 2, 'text-anchor': 'middle', class: 'g-axis', transform: `rotate(-90 11 ${(T + H - B) / 2})` }, svg, opt.yLabel || '');
    (opt.markers || []).forEach((m, i) => {
      if (!(m.x >= 0 && m.x <= x1)) return;
      svgEl('line', { x1: X(m.x), x2: X(m.x), y1: T, y2: H - B, class: 'g-marker' }, svg);
      svgEl('text', { x: X(m.x) + 4, y: T + 10 + (i % 2) * 12, class: 'g-marker-label' }, svg, m.label);
    });
    const ends = [];
    opt.series.forEach(s => {
      if (!s.pts.length) return;
      svgEl('path', { d: s.pts.map((p, i) => (i ? 'L' : 'M') + X(p[0]).toFixed(1) + ' ' + Y(p[1]).toFixed(1)).join(''), class: 'g-line', stroke: s.color }, svg);
      const last = s.pts[s.pts.length - 1];
      ends.push({ y: Y(last[1]), name: s.name, color: s.color });
    });
    ends.sort((a, b) => a.y - b.y);
    for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 13) ends[i].y = ends[i - 1].y + 13;
    ends.forEach(e => { svgEl('circle', { cx: W - R + 10, cy: e.y - 4, r: 4, fill: e.color }, svg); svgEl('text', { x: W - R + 18, y: e.y, class: 'g-end' }, svg, e.name); });
    if (opt.series.length > 1) fig.append(h('div', 'ins-legend', opt.series.map(s => '<span><i style="background:' + s.color + '"></i>' + esc(s.name) + '</span>').join('')));
    const hair = svgEl('line', { x1: 0, x2: 0, y1: T, y2: H - B, class: 'g-hair', visibility: 'hidden' }, svg);
    const tip = tipFor(fig);
    const hit = svgEl('rect', { x: L, y: T, width: W - L - R, height: H - T - B, fill: 'transparent' }, svg);
    hit.addEventListener('mousemove', ev => {
      const r = svg.getBoundingClientRect(), x = Math.max(0, Math.min(x1, ((ev.clientX - r.left) / r.width * W - L) / (W - L - R) * x1));
      hair.setAttribute('x1', X(x)); hair.setAttribute('x2', X(x)); hair.setAttribute('visibility', 'visible');
      tip.innerHTML = '<strong>' + mmss(x) + '</strong>' + opt.series.map(s => {
        const p = s.pts.reduce((b, q) => Math.abs(q[0] - x) < Math.abs(b[0] - x) ? q : b, s.pts[0]);
        return '<span><i style="background:' + s.color + '"></i>' + esc(s.name) + ': ' + (p ? yf(p[1]) : '—') + '</span>';
      }).join('');
      placeTip(tip, svg, X(x) / W);
    });
    hit.addEventListener('mouseleave', () => { tip.hidden = true; hair.setAttribute('visibility', 'hidden'); });
    host.append(fig);
  }
  function barChart(host, opt) {
    // opt: {title, sub, cats, vals, yLabel, xLabel, tip(i)}
    const W = 640, H = 230, L = 50, R = 16, T = 14, B = 40;
    const fig = h('figure', 'ins-fig', '<figcaption><strong>' + esc(opt.title) + '</strong><span>' + esc(opt.sub || '') + '</span></figcaption>');
    const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': opt.title });
    fig.append(svg);
    const n = opt.vals.length, yMax = (Math.max(...opt.vals) || 1) * 1.1;
    const bw = (W - L - R) / n, Y = y => T + (1 - y / yMax) * (H - T - B);
    for (let i = 0; i <= 4; i++) {
      const v = yMax * i / 4;
      svgEl('line', { x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: i ? 'g-grid' : 'g-base' }, svg);
      svgEl('text', { x: L - 6, y: Y(v) + 4, 'text-anchor': 'end', class: 'g-tick' }, svg, num(v));
    }
    const tip = tipFor(fig);
    opt.vals.forEach((v, i) => {
      const x = L + i * bw + 1, w = Math.max(2, bw - 2), y = Y(v), hgt = Y(0) - y;
      const g = svgEl('g', { class: 'g-bar' }, svg);
      svgEl('rect', { x: L + i * bw, y: T, width: bw, height: H - T - B, fill: 'transparent' }, g);
      if (hgt > 0) svgEl('path', { d: `M${x} ${Y(0)}V${y + Math.min(4, hgt)}q0 -4 4 -4h${w - 8}q4 0 4 4V${Y(0)}Z`, fill: SERIES[0] }, g);
      svgEl('text', { x: L + i * bw + bw / 2, y: H - B + 15, 'text-anchor': 'middle', class: 'g-tick' }, svg, opt.cats[i]);
      g.addEventListener('mousemove', () => { tip.innerHTML = opt.tip ? opt.tip(i) : '<strong>' + esc(opt.cats[i]) + '</strong><span>' + num(v) + '</span>'; placeTip(tip, svg, (L + i * bw + bw) / W); });
      g.addEventListener('mouseleave', () => { tip.hidden = true; });
    });
    svgEl('text', { x: (L + W - R) / 2, y: H - 4, 'text-anchor': 'middle', class: 'g-axis' }, svg, opt.xLabel || '');
    svgEl('text', { x: 11, y: (T + H - B) / 2, 'text-anchor': 'middle', class: 'g-axis', transform: `rotate(-90 11 ${(T + H - B) / 2})` }, svg, opt.yLabel || '');
    host.append(fig);
  }

  window.LCCharts = { lineChart, barChart };

  // ------------------------------------------------------------ map
  function ringD(ring, x0, y1) { return 'M' + ring.map(p => (p[0] - x0).toFixed(2) + ' ' + (y1 - p[1]).toFixed(2)).join('L') + 'Z'; }
  function colorFor(b, booths) {
    const m = METRICS[metric], v = m.get(b);
    if (v === null || v === undefined || !Number.isFinite(v)) return '#f0f0ee';
    if (metric === 'show') {
      const c = Math.max(-1, Math.min(1, v));
      return c >= 0 ? mix(DIV_MID, DIV_POS, c) : mix(DIV_MID, DIV_NEG, -c);
    }
    if (metric === 'tier') return [BLUES[1], BLUES[5], BLUES[10]][v];
    // scale to the 90th percentile, so one outlier booth does not wash out the rest (it gets the darkest step)
    const vals = booths.map(b => m.get(b)).filter(Number.isFinite).sort((a, b) => a - b);
    const max = vals[Math.floor(vals.length * 0.9)] || vals[vals.length - 1] || 1;
    return BLUES[Math.min(BLUES.length - 1, Math.round(v / max * (BLUES.length - 1)))];
  }
  function mix(a, b, t) {
    const p = c => [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16));
    const A = p(a), B = p(b);
    return '#' + A.map((v, i) => Math.round(v + (B[i] - v) * t).toString(16).padStart(2, '0')).join('');
  }
  function drawMap(host, booths) {
    const g = data.geometry, [x0, y0, x1, y1] = g.bounds;
    // zoom to the event: booths, stage, gates (+ 8 m), inside the run's bounds
    const pts = g.layout.flatMap(e => e.rings.flatMap(r => r.outer));
    const PAD = 8, ex0 = Math.max(x0, Math.min(...pts.map(p => p[0])) - PAD), ex1 = Math.min(x1, Math.max(...pts.map(p => p[0])) + PAD);
    const ey0 = Math.max(y0, Math.min(...pts.map(p => p[1])) - PAD), ey1 = Math.min(y1, Math.max(...pts.map(p => p[1])) + PAD);
    const W = ex1 - ex0;
    const wrap = h('div', 'ins-map-wrap');
    const svg = svgEl('svg', { viewBox: `${(ex0 - x0).toFixed(1)} ${(y1 - ey1).toFixed(1)} ${W.toFixed(1)} ${(ey1 - ey0).toFixed(1)}`, class: 'ins-map', role: 'img', 'aria-label': 'Booth map coloured by ' + METRICS[metric].label });
    wrap.append(svg);
    for (const b of g.buildings || []) svgEl('path', { d: (b.outer ? [b] : b.rings || []).map(r => ringD(r.outer, x0, y1)).join(''), class: 'm-building' }, svg);
    svgEl('path', { d: (g.walkable || []).map(r => ringD(r.outer, x0, y1) + (r.holes || []).map(hh => ringD(hh, x0, y1)).join('')).join(''), class: 'm-walk', 'fill-rule': 'evenodd' }, svg);
    const fs = Math.max(1.4, W / 95);
    for (const e of g.layout) {
      if (e.type === 'booth') continue;
      const d = e.rings.map(r => ringD(r.outer, x0, y1) + (r.holes || []).map(hh => ringD(hh, x0, y1)).join('')).join('');
      svgEl('path', { d, class: 'm-' + e.type + (e.part === 'audience' ? '-aud' : ''), 'fill-rule': 'evenodd' }, svg);
      if (e.part !== 'audience') {
        const pts = e.rings[0].outer, cx = pts.reduce((s, p) => s + p[0], 0) / pts.length - x0, cy = y1 - pts.reduce((s, p) => s + p[1], 0) / pts.length;
        const label = e.type === 'stage' ? 'Stage' : (e.type === 'entrance' ? 'In ' : 'Out ') + e.id.split('_').pop();
        svgEl('text', { x: cx, y: cy + fs * 0.35, 'text-anchor': 'middle', class: 'm-label', 'font-size': fs.toFixed(2) }, svg, label);
      }
    }
    const tip = h('div', 'ins-tip'); tip.hidden = true; wrap.append(tip);
    const byName = Object.fromEntries(booths.map(b => [b.id, b]));
    for (const geo of g.booths) {
      const b = byName[geo.id];
      if (!b) continue;
      const p = svgEl('path', { d: ringD(geo.ring, x0, y1), class: 'm-booth' + (selected === b.id ? ' is-sel' : ''), fill: colorFor(b, booths), tabindex: 0, role: 'button', 'aria-label': b.name + ': ' + METRICS[metric].fmt(METRICS[metric].get(b)) }, svg);
      const cx = geo.ring.slice(0, -1).reduce((s, q) => s + q[0], 0) / (geo.ring.length - 1) - x0, cy = y1 - geo.ring.slice(0, -1).reduce((s, q) => s + q[1], 0) / (geo.ring.length - 1);
      svgEl('text', { x: cx, y: cy + fs * 0.3, 'text-anchor': 'middle', class: 'm-num', 'font-size': (fs * 0.8).toFixed(2) }, svg, b.id.split('_').pop());
      const show = ev => {
        const r = wrap.getBoundingClientRect();
        tip.innerHTML = '<strong>' + esc(b.name) + '</strong><span>' + esc(METRICS[metric].label) + ': ' + METRICS[metric].fmt(METRICS[metric].get(b)) + '</span><span>Visitors ' + num(b.visitors) + ' · passers-by ' + num(b.passers) + '</span><span>Tier: ' + esc(b.tier) + ' · rank ' + b.rank + '</span>';
        tip.hidden = false;
        tip.style.left = Math.min(r.width - 210, Math.max(0, ev.clientX - r.left + 12)) + 'px';
        tip.style.top = Math.max(0, ev.clientY - r.top + 12) + 'px';
      };
      p.addEventListener('mousemove', show);
      p.addEventListener('mouseleave', () => { tip.hidden = true; });
      const pick = () => { selected = b.id; render(); };
      p.addEventListener('click', pick);
      p.addEventListener('keydown', ev => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); pick(); } });
    }
    host.append(wrap);
    // legend
    const leg = h('div', 'ins-ramp');
    if (metric === 'show') leg.innerHTML = '<span>fewer people</span><i style="background:' + DIV_NEG + '"></i><i style="background:' + mix(DIV_MID, DIV_NEG, .5) + '"></i><i style="background:' + DIV_MID + '"></i><i style="background:' + mix(DIV_MID, DIV_POS, .5) + '"></i><i style="background:' + DIV_POS + '"></i><span>more people while the show runs</span>';
    else if (metric === 'tier') leg.innerHTML = ['Low traffic', 'Standard', 'Prime'].map((t, i) => '<i style="background:' + [BLUES[1], BLUES[5], BLUES[10]][i] + '"></i><span>' + t + '</span>').join('');
    else leg.innerHTML = '<span>low</span>' + BLUES.map(c => '<i style="background:' + c + '"></i>').join('') + '<span>high</span>';
    host.append(leg);
  }

  // ------------------------------------------------------------ sections
  function panel(title, sub, id) {
    const p = h('section', 'panel ins-panel');
    if (id) p.id = id;
    p.innerHTML = '<div class="panel-header"><div><h2>' + esc(title) + '</h2><p>' + esc(sub) + '</p></div></div>';
    const body = h('div', 'ins-body');
    p.append(body);
    root.append(p);
    return body;
  }
  function tiles(host, items) {
    const g = h('div', 'ins-tiles');
    g.innerHTML = items.map(t => '<div class="ins-tile"><span>' + esc(t[0]) + '</span><strong>' + t[1] + '</strong><small>' + esc(t[2] || '') + '</small></div>').join('');
    host.append(g);
  }

  function boothDetail(host, b, S) {
    const card = h('div', 'ins-detail');
    if (!b) { card.innerHTML = '<p class="ins-note">Select a booth on the map or in the table to see its numbers, where its visitors came from and where they went next.</p>'; host.append(card); return; }
    const J = S.journeys || {}, nx = (J.next || {})[b.name] || [], pv = (J.prev || {})[b.name] || [];
    const sh = b.show && b.show[0];
    card.innerHTML = '<h3>' + esc(b.name) + ' <span class="ins-tier ins-tier-' + b.tier + '">' + esc(b.tier) + '</span></h3>' +
      '<dl class="ins-dl">' +
      '<div><dt>Rank by visitors</dt><dd>' + b.rank + ' of ' + S.booths.length + '</dd></div>' +
      '<div><dt>Passers-by</dt><dd>' + num(b.passers) + '</dd></div>' +
      '<div><dt>Visitors (≥ 10 s)</dt><dd>' + num(b.visitors) + ' <small>' + pct(b.visit_rate) + '</small></dd></div>' +
      '<div><dt>Engaged (≥ 60 s)</dt><dd>' + num(b.engaged) + ' <small>' + pct(b.engagement_rate) + '</small></dd></div>' +
      '<div><dt>Visit length</dt><dd>median ' + dur(b.dwell_median) + ' · 90 % under ' + dur(b.dwell_p90) + '</dd></div>' +
      '<div><dt>Attraction index</dt><dd>' + num(b.attraction) + ' <small>100 = typical booth</small></dd></div>' +
      '<div><dt>Most at once</dt><dd>' + num(b.peak_occ) + ' people at ' + mmss(b.peak_t) + '</dd></div>' +
      (sh ? '<div><dt>During the show</dt><dd>' + num(sh.before, 1) + ' → ' + num(sh.during, 1) + ' people on average' + (sh.change !== null ? ' (' + (sh.change > 0 ? '+' : '') + Math.round(sh.change * 100) + ' %)' : '') + '</dd></div>' : '') +
      '</dl>' +
      '<p><a class="button" href="#portal?run=' + encodeURIComponent(runId) + '&booth=' + encodeURIComponent(b.id) + '">Open the exhibitor portal for this booth</a></p>' +
      '<div class="ins-flow"><div><h4>Came from</h4>' + (pv.length ? '<ol>' + pv.map(x => '<li>' + esc(x.booth) + ' <small>' + x.n + '</small></li>').join('') + '</ol>' : '<p class="ins-note">No earlier booth visits.</p>') + '</div>' +
      '<div><h4>Went next to</h4>' + (nx.length ? '<ol>' + nx.map(x => '<li>' + esc(x.booth) + ' <small>' + x.n + '</small></li>').join('') + '</ol>' : '<p class="ins-note">No later booth visits.</p>') + '</div></div>';
    host.append(card);
    lineChart(card, { title: 'People at ' + b.name, sub: 'average per minute, within 3 m', yLabel: 'people', series: [{ name: b.name, color: SERIES[0], pts: b.occ_min.map((v, i) => [i * 60 + 30, v]) }], markers: data.moments.filter(m => m.kind === 'show' || m.kind === 'evacuation').map(m => ({ x: m.t, label: m.kind === 'show' ? 'show' : 'evacuation' })), yFmt: v => num(v, 0) });
  }

  function boothTable(host, S) {
    const cols = [
      ['rank', 'Rank', b => b.rank], ['name', 'Booth', b => esc(b.name)], ['tier', 'Spot tier', b => '<span class="ins-tier ins-tier-' + b.tier + '">' + esc(b.tier) + '</span>'],
      ['passers', 'Passers-by', b => num(b.passers)], ['visitors', 'Visitors', b => num(b.visitors)], ['engaged', 'Engaged', b => num(b.engaged)],
      ['engagement_rate', 'Engagement rate', b => pct(b.engagement_rate)], ['dwell_median', 'Median visit', b => dur(b.dwell_median)],
      ['dwell_p90', '90 % of visits under', b => dur(b.dwell_p90)], ['attraction', 'Attraction index', b => num(b.attraction)],
      ['peak_occ', 'Most at once', b => num(b.peak_occ)], ['showc', 'Show effect', b => METRICS.show.fmt(METRICS.show.get(b))],
    ];
    const val = (b, k) => k === 'showc' ? METRICS.show.get(b) : k === 'tier' ? METRICS.tier.get(b) : b[k];
    const rows = [...S.booths].sort((a, b) => {
      const x = val(a, sortKey), y = val(b, sortKey);
      if (x === y) return a.rank - b.rank;
      if (x === null || x === undefined) return 1;
      if (y === null || y === undefined) return -1;
      return (x < y ? -1 : 1) * sortDir * (sortKey === 'rank' || sortKey === 'name' ? 1 : -1);
    });
    const shown = showAll ? rows : rows.slice(0, 15);
    const wrap = h('div', 'table-scroll');
    wrap.innerHTML = '<table class="ins-table"><thead><tr>' + cols.map(c => '<th scope="col"><button type="button" data-k="' + c[0] + '"' + (sortKey === c[0] ? ' class="is-sorted"' : '') + '>' + c[1] + (sortKey === c[0] ? (sortDir > 0 ? ' ↓' : ' ↑') : '') + '</button></th>').join('') + '</tr></thead><tbody>' +
      shown.map(b => '<tr data-id="' + esc(b.id) + '"' + (b.id === selected ? ' class="is-sel"' : '') + '>' + cols.map(c => '<td>' + c[2](b) + '</td>').join('') + '</tr>').join('') + '</tbody></table>';
    wrap.querySelectorAll('th button').forEach(btn => btn.addEventListener('click', () => {
      const k = btn.dataset.k;
      if (sortKey === k) sortDir = -sortDir; else { sortKey = k; sortDir = 1; }
      render();
    }));
    wrap.querySelectorAll('tbody tr').forEach(tr => tr.addEventListener('click', () => { selected = tr.dataset.id; render(); document.getElementById('ins-map-panel')?.scrollIntoView({ behavior: 'smooth', block: 'start' }); }));
    host.append(wrap);
    if (rows.length > 15) {
      const more = h('button', 'button ins-more', showAll ? 'Show top 15' : 'Show all ' + rows.length + ' booths');
      more.type = 'button';
      more.addEventListener('click', () => { showAll = !showAll; render(); });
      host.append(more);
    }
  }

  // ------------------------------------------------------------ page
  function render() {
    const scrollY = window.scrollY;
    root.replaceChildren();
    if (!data) return;
    const S = data.sources[src] || data.sources.truth, Z = data.zones, G = data.gates, R = data.rules;
    const booths = S.booths || [];
    if (selected && !booths.some(b => b.id === selected)) selected = null;
    if (!selected && booths.length) selected = booths.find(b => b.rank === 1).id;

    // controls
    const bar = h('div', 'ins-controls');
    const groups = {};
    runs.forEach(r => (groups[r.location] = groups[r.location] || []).push(r));
    bar.innerHTML = '<label><span>Venue run</span><select id="ins-run">' + Object.entries(groups).map(([loc, rs]) => '<optgroup label="' + esc(loc) + '">' + rs.map(r => '<option value="' + esc(r.id) + '"' + (r.id === runId ? ' selected' : '') + '>' + esc(r.behaviour) + ' · ' + num(r.people) + ' people</option>').join('') + '</optgroup>').join('') + '</select></label>' +
      '<p class="ins-rules">Near a booth = within ' + R.ring_m + ' m (the nearest booth wins). Visitor ≥ ' + R.visit_s + ' s, engaged ≥ ' + R.engaged_s + ' s. Crowded = a 1 m cell with ' + R.cell_people + '+ people.</p>';
    const sw = LocusNoise.create({ id: 'insights-noise', on: src === 'uwb', enabled: !!data.sources.uwb, reason: "This run's insights were computed from exact positions only.",
      onChange: on => { src = on ? 'uwb' : 'truth'; pref('src', src); render(); return true; } });
    bar.querySelector('.ins-rules').before(sw.el);
    root.append(bar);
    bar.querySelector('#ins-run').addEventListener('change', e => load(e.target.value));

    // headline tiles
    const med = arr => { const a = arr.filter(Number.isFinite).sort((x, y) => x - y); return a.length ? a[Math.floor(a.length / 2)] : null; };
    const ev = Z.evacuation;
    tiles(root, [
      ['People on site at peak', num(Z.peak_on_site), 'at ' + mmss(Z.peak_on_site_t) + ' · ' + num(Z.people) + ' in total'],
      ['Booths', num(booths.length), booths.length ? num(booths.reduce((s, b) => s + b.visitors, 0)) + ' booth visits' : 'no booths in this layout'],
      ['Median engagement rate', pct(med(booths.map(b => b.engagement_rate))), 'engaged ÷ passers-by, typical booth'],
      ['Booths visited per person', S.journeys ? num(S.journeys.mean_booths, 1) : '—', 'visits of 10 s or more'],
      ['Time with a crowded cell', dur(Z.crowded_s), 'up to ' + num(Z.max_crowded_cells) + ' cells at ' + mmss(Z.max_crowded_t)],
      ev ? ['Evacuation: 95 % out', ev.t95 !== null ? dur(ev.t95) : 'not reached', num(ev.people) + ' people at ' + mmss(ev.start) + (ev.remaining_at_end ? ' · ' + num(ev.remaining_at_end) + ' still inside at the end' : '')]
        : ['Average time on site', dur(Z.mean_stay_s), 'per person, within this run'],
    ]);
    if (src === 'uwb' && booths.length) root.append(h('div', 'preview-notice ins-notice', '<span class="notice-mark" aria-hidden="true">i</span><span>Booth numbers below come from the <strong>UWB fixes</strong>. Gate flow and the zone report always use exact positions.</span>'));

    if (booths.length) {
      // map + detail
      const mp = panel('Booth map', 'Each booth coloured by the chosen measure. Click a booth for details.', 'ins-map-panel');
      const mbar = h('div', 'ins-map-bar', '<label><span>Colour booths by</span><select id="ins-metric">' + Object.entries(METRICS).filter(([k]) => k !== 'show' || data.moments.some(m => m.kind === 'show')).map(([k, m]) => '<option value="' + k + '"' + (k === metric ? ' selected' : '') + '>' + esc(m.label) + '</option>').join('') + '</select></label>');
      mp.append(mbar);
      mbar.querySelector('select').addEventListener('change', e => { metric = e.target.value; pref('metric', metric); render(); });
      const split = h('div', 'ins-split');
      mp.append(split);
      const left = h('div'), right = h('div');
      split.append(left, right);
      drawMap(left, booths);
      boothDetail(right, booths.find(b => b.id === selected), S);

      // ranking
      const tb = panel('Booth ranking', 'Click a column to sort, a row to show the booth on the map. Spot tier ranks the traffic past the spot (location); visitors and engagement rank the booth itself.');
      boothTable(tb, S);
      const jam = booths.filter(b => (b.dwell_p90 || 0) > 300);
      if (jam.length) tb.append(h('p', 'ins-note', 'At ' + jam.length + ' booth' + (jam.length > 1 ? 's' : '') + ' (' + jam.slice(0, 6).map(b => esc(b.name)).join(', ') + (jam.length > 6 ? ', …' : '') + ') many visits last over 5 minutes. In this simulation that mostly means people stuck in a jam nearby, not real interest. Read visit length there with care.'));

      // dwell + journeys
      const dj = panel('Visit length and visitor journeys', 'How long visits last, how many booths each person visits, and the most common booth-to-booth moves.');
      const two = h('div', 'ins-two');
      dj.append(two);
      const bins = R.dwell_bins, cats = bins.map((b, i) => i < bins.length - 1 ? b + '–' + bins[i + 1] : bins[i] + '+');
      barChart(two, { title: 'Visit length, all booths', sub: 'visits of 10 s or more', cats, vals: S.dwell_hist, xLabel: 'seconds at the booth', yLabel: 'visits', tip: i => '<strong>' + cats[i] + ' s</strong><span>' + num(S.dwell_hist[i]) + ' visits</span>' });
      const bpp = S.journeys.booths_per_person;
      barChart(two, { title: 'Booths visited per person', sub: 'people who came near at least one booth', cats: bpp.map((_, i) => String(i)), vals: bpp, xLabel: 'booths visited (10 s or more)', yLabel: 'people', tip: i => '<strong>' + i + ' booth' + (i === 1 ? '' : 's') + '</strong><span>' + num(bpp[i]) + ' people</span>' });
      const pairs = S.journeys.pairs;
      const jt = h('div', 'table-scroll');
      jt.innerHTML = '<table class="ins-table"><thead><tr><th>From</th><th>To</th><th>People who made this move</th></tr></thead><tbody>' + pairs.map(p => '<tr><td>' + esc(p.from) + '</td><td>' + esc(p.to) + '</td><td>' + num(p.n) + '</td></tr>').join('') + '</tbody></table>';
      dj.append(h('h3', 'ins-h3', 'Most common moves between booths'), jt);
    }

    // over time
    const ot = panel('Crowd over time', 'People on site, people at booths and crowded cells through the run, with the key moments.');
    const markers = data.moments.map(m => ({ x: m.t, label: ({ show: 'show starts', evacuation: 'evacuation', peak: 'most crowded', crowding: 'crowding starts' })[m.kind] || m.kind }));
    const s10 = (arr, i) => [i * 10, arr[i]];
    const stage = Z.zones.filter(z => z.kind === 'stage');
    const series = [{ name: 'On site', color: SERIES[0], pts: G.on_site.map((v, i) => s10(G.on_site, i)) }];
    if (S.at_booths_per_10s) series.push({ name: 'At booths', color: SERIES[1], pts: S.at_booths_per_10s.map((v, i) => s10(S.at_booths_per_10s, i)) });
    if (stage.length) series.push({ name: 'Stage area', color: SERIES[2], pts: stage[0].per_min.map((v, i) => [i * 60 + 30, stage.reduce((s, z) => s + (z.per_min[i] || 0), 0)]) });
    const two2 = h('div', 'ins-two');
    ot.append(two2);
    lineChart(two2, { title: 'People on site' + (series.length === 3 ? ', at booths and at the stage' : series.length === 2 ? (stage.length ? ' and at the stage' : ' and at booths') : ''), sub: stage.length ? 'stage area: average per minute' : 'every 10 s', yLabel: 'people', series, markers });
    lineChart(two2, { title: 'Crowded 1 m cells', sub: 'cells with ' + R.cell_people + ' or more people, exact positions', yLabel: 'cells', series: [{ name: 'Crowded cells', color: SERIES[0], pts: Z.crowded_per_10s.map((v, i) => [i * 10, v]) }], markers });
    if (booths.length && data.moments.some(m => m.kind === 'show')) {
      const ch = booths.filter(b => b.show[0] && b.show[0].change !== null);
      const up = [...ch].sort((a, b) => b.show[0].change - a.show[0].change).slice(0, 5), down = [...ch].sort((a, b) => a.show[0].change - b.show[0].change).slice(0, 5);
      const row = b => '<tr><td>' + esc(b.name) + '</td><td>' + num(b.show[0].before, 1) + '</td><td>' + num(b.show[0].during, 1) + '</td><td>' + METRICS.show.fmt(b.show[0].change) + '</td></tr>';
      const st = h('div', 'ins-two');
      st.innerHTML = '<div><h3 class="ins-h3">Busier while the show runs</h3><div class="table-scroll"><table class="ins-table"><thead><tr><th>Booth</th><th>2 min before</th><th>First 2 min of show</th><th>Change</th></tr></thead><tbody>' + up.map(row).join('') + '</tbody></table></div></div>' +
        '<div><h3 class="ins-h3">Quieter while the show runs</h3><div class="table-scroll"><table class="ins-table"><thead><tr><th>Booth</th><th>2 min before</th><th>First 2 min of show</th><th>Change</th></tr></thead><tbody>' + down.map(row).join('') + '</tbody></table></div></div>';
      ot.append(st);
      ot.append(h('p', 'ins-note', 'Average people within 3 m of the booth. Booths that empty during the show are the ones to time promotions around; booths that fill up sit on the way to the stage.'));
    }

    // gates
    const flows = G.in.reduce((s, g) => s + g.total, 0) + G.out.reduce((s, g) => s + g.total, 0);
    const gp = panel('Gate flow', 'Arrivals by nearest entrance and departures by nearest exit, people per minute (exact positions).');
    if (!flows) gp.append(h('p', 'ins-note', (G.in.length || G.out.length ? 'No one passes the drawn entrances or exits in this run.' : 'This layout has no entrances or exits drawn, so arrivals cannot be tied to a gate.') + ' ' + num(G.in_other) + ' people arrived during the run and ' + num(G.out_other) + ' left; ' + num(G.already_inside) + ' were on site from the start.'));
    else {
    const g2 = h('div', 'ins-two');
    gp.append(g2);
    const gs = (rows) => rows.slice(0, 5).map((g, i) => ({ name: g.name, color: SERIES[i], pts: g.per_min.map((v, k) => [k * 60 + 30, v]) }));
    if (G.in.length) lineChart(g2, { title: 'Arrivals per minute', sub: num(G.already_inside) + ' people were already inside at the start', yLabel: 'people / min', series: gs(G.in), markers });
    if (G.out.length) lineChart(g2, { title: 'Departures per minute', sub: num(G.still_inside) + ' people still inside at the end', yLabel: 'people / min', series: gs(G.out), markers });
    const gt = h('div', 'table-scroll');
    const grow = (g, kind) => '<tr><td>' + esc(g.name) + '</td><td>' + kind + '</td><td>' + num(g.width_m, 1) + ' m</td><td>' + num(g.total) + '</td><td>' + num(g.peak) + '</td><td>' + mmss(g.peak_min * 60) + '–' + mmss(g.peak_min * 60 + 60) + '</td><td>' + (g.width_m ? num(g.peak / g.width_m, 1) : '—') + '</td></tr>';
    gt.innerHTML = '<table class="ins-table"><thead><tr><th>Gate</th><th>Direction</th><th>Width</th><th>People</th><th>Busiest minute</th><th>When</th><th>Per metre of width per minute</th></tr></thead><tbody>' + G.in.map(g => grow(g, 'in')).join('') + G.out.map(g => grow(g, 'out')).join('') + '</tbody></table>';
    gp.append(gt);
    if (G.in.length > 5 || G.out.length > 5) gp.append(h('p', 'ins-note', 'The charts show the first 5 gates of each kind; the table lists all.'));
    }

    // zone report
    const zp = panel('Post-event report by zone', 'Per organizer zone: the most people at once, the densest moment and how long any 1 m cell inside was crowded (exact positions).');
    const zt = h('div', 'table-scroll');
    const zs = [...Z.zones].sort((a, b) => b.crowded_s - a.crowded_s || b.peak - a.peak);
    zt.innerHTML = '<table class="ins-table"><thead><tr><th>Zone</th><th>Kind</th><th>Area</th><th>Most people</th><th>When</th><th>Zone density then</th><th>Time with a crowded cell</th><th>Most crowded cells</th><th>Busiest minute</th></tr></thead><tbody>' +
      zs.map(z => '<tr><td>' + esc(z.name) + '</td><td>' + esc(z.kind) + '</td><td>' + num(z.area_m2) + ' m²</td><td>' + num(z.peak) + '</td><td>' + mmss(z.peak_t) + '</td><td>' + num(z.peak_density, 2) + ' /m²</td><td>' + (z.crowded_s ? dur(z.crowded_s) : '—') + '</td><td>' + num(z.max_crowded_cells) + '</td><td>' + mmss(z.busiest_min * 60) + '</td></tr>').join('') + '</tbody></table>';
    zp.append(zt);
    zp.append(h('p', 'ins-note', 'Zone density averages over the whole zone, so it stays low even when a few cells inside are crowded; the crowded-cell columns show those local hot spots.'));

    // UWB agreement (gate 1 of the roadmap)
    if (data.agreement) {
      const A = data.agreement;
      const ap = panel('Can UWB be trusted for booth numbers?', 'The same booth numbers computed from exact positions and from UWB fixes. Rank agreement 1.0 = the booths come out in the same order.');
      tiles(ap, [
        ['Passers-by: rank agreement', num(A.passers.spearman, 2), 'UWB total ' + num(A.passers.total_uwb) + ' vs exact ' + num(A.passers.total_truth)],
        ['Visitors: rank agreement', num(A.visitors.spearman, 2), 'typical booth off by ' + pct(A.visitors.median_abs_pct_error)],
        ['Engaged: rank agreement', num(A.engaged.spearman, 2), 'typical booth off by ' + pct(A.engaged.median_abs_pct_error)],
        ['Spot tier unchanged', pct(A.tier_match), 'share of booths with the same tier'],
        ['Top 10 booths kept', num(A.top10_overlap) + ' of 10', 'by visitors'],
        ['Median visit length: rank agreement', num(A.dwell_median.spearman, 2), 'typical booth off by ' + pct(A.dwell_median.median_abs_pct_error)],
      ]);
      const vis = A.visitors.total_uwb / A.visitors.total_truth - 1, eng = A.engaged.total_uwb / A.engaged.total_truth - 1;
      ap.append(h('p', 'ins-finding', 'Passers-by and spot tiers hold up under UWB error. Longer stays are under-counted: UWB finds ' + Math.round(Math.abs(vis) * 100) + ' % ' + (vis < 0 ? 'fewer' : 'more') + ' visitors and ' + Math.round(Math.abs(eng) * 100) + ' % ' + (eng < 0 ? 'fewer' : 'more') + ' engaged people, because a noisy fix can jump to the next booth and split one visit in two. Rankings stay usable; absolute engaged counts need smoothing before they go into an exhibitor report.'));
    }
    window.scrollTo({ top: scrollY, behavior: 'instant' });
  }

  async function load(id) {
    runId = id; pref('run', id);
    root.querySelectorAll('select').forEach(s => { s.disabled = true; });
    try {
      const res = await fetch('/api/venue/insights?run=' + encodeURIComponent(id));
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || 'Could not load insights.');
      data = await res.json();
      selected = null; showAll = false;
      if (!data.sources[src]) src = 'truth';
      if (metric === 'show' && !data.moments.some(m => m.kind === 'show')) metric = 'visitors';
      render();
    } catch (err) {
      root.innerHTML = '<p class="ins-empty">' + esc(err.message) + '</p>';
    }
  }

  let started = false;
  async function start() {
    if (started || location.hash !== '#insights') return;
    started = true;
    LocusParts.needData(document.getElementById('page-insights'), 'insight_runs', 'insights');
    try {
      runs = await (await fetch('/api/venue/insights/runs')).json();
    } catch (_) { runs = []; }
    if (!runs.length) { root.innerHTML = '<p class="ins-empty">No insights yet. Run <code>scripts/venue_insights.py</code> with the venue-sim Python to compute them from the exported venue runs.</p>'; started = false; return; }
    src = pref('src') || 'truth';
    metric = METRICS[pref('metric')] ? pref('metric') : 'visitors';
    const saved = pref('run'), pick = runs.find(r => r.id === saved) || runs.find(r => r.id === 'nycu_studio_midterm_nycu') || runs[0];
    load(pick.id);
  }
  // The portal can change the shared preference while this page is hidden: read it again when the page is shown.
  function refreshSrc() {
    if (!started || !data || location.hash !== '#insights') return;
    const saved = pref('src');
    if (saved && saved !== src && data.sources[saved]) { src = saved; render(); }
  }
  window.addEventListener('hashchange', () => { start(); refreshSrc(); });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
