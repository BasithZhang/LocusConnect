// Research lab: Density methods (GET /api/density-methods, made by scripts/density_compare.py).
// Read-only: every method's scores on the same simulated runs, UWB noise On and Off side by side.
(() => {
  'use strict';
  const page = document.getElementById('page-density');
  const root = document.getElementById('density-root');
  if (!page || !root) return;

  const NS = 'http://www.w3.org/2000/svg';
  const ON = '#2a78d6', OFF = '#eb6834';          // categorical slots 1 and 2 of the reference palette (noise-extras.js)
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const num = v => typeof v === 'number' && Number.isFinite(v);
  const DASH_TITLE = 'Not defined on these runs (no alerts or no reference crowding).';
  const ORDER = ['combined', 'grid', 'dbscan', 'kde', 'voronoi', 'knn', 'lab_grid', 'grid_1m'];
  const SCORES = [
    ['time_f1', 'Time-F1 (main score)', 2], ['time_precision', 'Time precision', 2], ['time_recall', 'Time recall', 2],
    ['f1', 'Per-alert F1', 2], ['false_alerts_per_h', 'False alerts/h', 0], ['missed_per_h', 'Missed crowding/h', 0],
    ['delay_median_s', 'Alert delay median (s)', 1], ['delay_p90_s', 'Alert delay p90 (s)', 1],
    ['clear_delay_median_s', 'Clear delay median (s)', 1], ['location_error_m', 'Location error (m)', 2],
    ['area_ratio', 'Area ratio (alert ÷ reference)', 2], ['density_mae', 'Density MAE (/m²)', 2],
    ['density_bias', 'Density bias (/m²)', 2], ['flaps_per_h', 'Alert on/off changes/h', 0],
    ['cost_median_ms', 'ms/frame median', 1], ['cost_p95_ms', 'ms/frame p95', 1]
  ];
  const SIT_ORDER = ['talk', 'booth', 'queue', 'aisle', 'edge'];
  const DEFINITIONS = [
    ['Time-F1', 'The main score, from 0 to 1. Time precision is the share of alert time spent within 1.5 m of real crowding; time recall is the share of crowded time that has an alert within 1.5 m. Time-F1 combines the two.'],
    ['Per-alert F1', 'A second score: an alert counts as right if it comes within 1.5 m of real crowding even once, so a few long, wandering alerts score well here.'],
    ['False alarms', 'Alerts per minute that never came near reference crowding.'],
    ['Delay', 'Seconds from the start of reference crowding to the first matching alert (median and 95th percentile).'],
    ['Density error', 'MAE of the method\'s density at each person\'s true position against the reference, in people per m².'],
    ['Robustness', 'Time-F1 with UWB noise On divided by time-F1 with it Off; 1 means the noise costs nothing, above 1 means the noise adds alerts.'],
    ['Missed crowding', 'Reference crowding episodes (2 s or longer) per hour that no alert came near.'],
    ['Location error', 'Median distance from an alert\'s centre to the reference hotspot it matches (metres).'],
    ['Area ratio', 'Median area of a matching alert outline over the reference hotspot\'s area (its people\'s hull grown by half a body); far above 1 means sprawling alerts.'],
    ['Density bias', 'Mean signed error of the method\'s density at each person\'s true position against the reference; negative means it reads too low.'],
    ['Flaps', 'Alert on and off changes per hour.'],
    ['Cost', 'Milliseconds the fog node spends per frame on the method (median and 95th percentile).']
  ];

  // "On this page" row: the sections render() made, in page order (buttons, because the hash picks the page)
  const JUMPS = [
    ['dm-table-title', 'Scores', 'Jump to every score of every method at this crowd size.'],
    ['dm-chart-title', 'Time-F1 chart', 'Jump to the chart of the main score per method.'],
    ['dm-rec-title', 'Recommendation', 'Jump to the method recommended for each need.'],
    ['dm-sit-title', 'By situation', 'Jump to where each method is good and bad.'],
    ['dm-cost-title', 'Calculation time', 'Jump to how long each method takes per analysis.'],
    ['dm-tune-title', 'Tuning', 'Jump to how each method\'s parameters were chosen.'],
    ['dm-lay-title', 'Larger layouts', 'Jump to the results on the bigger NYCU layouts.'],
    ['dm-dur-title', 'Over time', 'Jump to how long alerts last and how often they are real.'],
    ['dm-verdict-title', 'Verdicts', 'Jump to the one-line verdict per method.'],
    ['dm-notes-title', 'Notes', 'Jump to what to keep in mind when reading the numbers.'],
    ['dm-def-title', 'Definitions', 'Jump to the methods and the definition of each score.']
  ];
  const jumpRow = html => '<nav class="lab-jump" aria-label="On this page"><span class="lab-jump-label">On this page</span>' +
    JUMPS.filter(([id]) => html.includes('id="' + id + '"'))
      .map(([id, name, title]) => '<button type="button" data-jump="' + id + '" title="' + esc(title) + '">' + esc(name) + '</button>').join('') + '</nav>';

  let data = null, loading = false, size = null, level = '5';
  const cache = {};
  const ownRef = m => { const r = data.results[m] && data.results[m][size]; return r && r.own_reference; };
  const pct = d => (d && num(d.mean)) ? Math.round(100 * d.mean) + ' %' : '—';

  const ms = (d, nd) => (d && num(d.mean)) ? d.mean.toFixed(nd) + (num(d.sd) ? ' ± ' + d.sd.toFixed(nd) : '') : null;
  const cell = (d, nd, attrs) => {
    const v = ms(d, nd);
    return '<td class="num"' + (attrs || '') + (v === null ? ' title="' + DASH_TITLE + '">—' : '>' + esc(v)) + '</td>';
  };
  const label = m => (data.methods && data.methods[m] && data.methods[m].label) || m;
  const params = p => Object.entries(p || {}).map(([k, v]) => k.replace(/_m$/, ' (m)').replace(/_/g, ' ') + ' ' + v).join(', ');

  function empty(text) {
    root.innerHTML = '<div class="panel density-empty" role="status"><p>' + text + '</p></div>';
  }

  async function load() {
    if (data || loading) return;
    loading = true;
    try {
      let r = await fetch('/api/density-methods?level=' + level);
      if (r.status === 404 && level === '5') { level = '2'; r = await fetch('/api/density-methods?level=2'); }   // only the first comparison
      if (r.status === 404) {
        empty('No comparison yet. Run <code>.venv/Scripts/python.exe scripts/density_compare.py</code> (about 30 to 60 minutes; add <code>--quick --out evaluation/density_methods.json</code> for a 2-minute check), then reload this page.');
        return;
      }
      if (!r.ok) throw new Error('HTTP ' + r.status);
      data = cache[level] = await r.json();
      const sizes = ((data.config && data.config.sizes) || []).map(String);
      if (!sizes.includes(size)) size = sizes.length ? sizes[sizes.length - 1] : null;
      render();
    } catch (e) {
      empty('Could not load the comparison (' + esc(e.message) + '). Check that the server is running, then reload this page.');
    } finally {
      loading = false;
    }
  }

  const LEVELS = [['5', '5 people/m²', 'The Live demo\'s level: 5 or more people in 1 m².'], ['2', '2 people/m²', 'The first comparison, at a lower level and without DBSCAN + Grid.']];
  const levelRow = () => '<div class="dm-levels" role="group" aria-label="Alert level"><span class="lab-jump-label">Alert level</span>' +
    LEVELS.map(([v, name, title]) => '<button type="button" data-level="' + v + '" aria-pressed="' + (v === level) + '" title="' + esc(title) + '">' + esc(name) + '</button>').join('') + '</div>';
  async function setLevel(v) {
    if (v === level || loading) return;
    level = v;
    data = cache[v] || null;
    if (data) render(); else await load();
    const b = root.querySelector('[data-level="' + level + '"]');
    if (b) b.focus();
  }

  function summary(cfg) {
    const bits = [
      'Crowd sizes ' + (cfg.sizes || []).join(', '),
      (cfg.seeds ?? '—') + ' seed' + (cfg.seeds === 1 ? '' : 's') + ' each',
      (num(cfg.minutes) ? cfg.minutes : '—') + ' min of event time each',
      'alerts at ' + (num(cfg.threshold) ? cfg.threshold : '—') + ' people/m²',
      'reference: ' + (cfg.reference || '—'),
      'crowd model ' + (cfg.crowd_model || '—')
    ];
    const share = (data.reference_crowded_share || {})[size];
    return bits.join(' · ') + '. UWB noise On and Off share each crowd run.' +
      (share ? ' The reference finds crowding ' + pct(share) + ' of the time at ' + size + ' people.' : '') +
      (cfg.quick ? ' Quick run: one seed, 2 minutes.' : '');
  }

  const thr = () => (data.config && num(data.config.threshold)) ? data.config.threshold : 2;

  function table(methods) {
    let head1 = '<tr><th scope="col" rowspan="2">Method</th><th scope="col" rowspan="2">Defaults</th>';
    let head2 = '<tr>';
    for (const [, name] of SCORES) {
      head1 += '<th scope="colgroup" colspan="2" class="dm-group">' + esc(name) + '</th>';
      head2 += '<th scope="col" class="dm-on">On</th><th scope="col" class="dm-off">Off</th>';
    }
    head1 += '<th scope="col" rowspan="2">Robustness (time-F1 On ÷ Off)</th></tr>';
    head2 += '</tr>';
    let body = '';
    for (const m of methods) {
      const r = data.results[m][size];
      const meta = data.methods[m] || {};
      const own = ownRef(m);
      const nc = own ? ' <span class="dm-kind dm-nc" title="Its rule is a fixed ' + esc(own.threshold) + ' people/m², whatever the Alert at level, so its scores against the ' + esc(thr()) + ' people/m² reference are not comparable. Against its own ' + esc(own.threshold) + ' people/m² reference its time-F1 is ' + esc(ms(own.on && own.on.time_f1, 2) || '—') + ' On, ' + esc(ms(own.off && own.off.time_f1, 2) || '—') + ' Off.">not comparable at threshold ' + esc(thr()) + '</span>' : '';
      body += '<tr data-method="' + esc(m) + '"><td><span class="dm-name">' + esc(label(m)) + '</span> <span class="dm-kind">' + (meta.demo ? 'Live demo' : 'Baseline') + '</span>' + nc + '</td>' +
        '<td class="dm-params">' + esc(params(meta.params)) + '</td>';
      for (const [k, , nd] of SCORES) {
        body += cell(r.on && r.on[k], nd, ' data-score="' + k + '" data-cond="on"') + cell(r.off && r.off[k], nd, ' data-score="' + k + '" data-cond="off"');
      }
      body += cell(r.robustness, 2, ' data-score="robustness"') + '</tr>';
    }
    return '<div class="table-scroll"><table class="test-table dm-table" id="dm-table"><thead>' + head1 + head2 + '</thead><tbody>' + body + '</tbody></table></div>';
  }

  function el(tag, attrs, parent, text) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (text !== undefined) e.textContent = text;
    if (parent) parent.append(e);
    return e;
  }

  // grouped bars: F1 per method, UWB noise On and Off, sd whiskers; one axis from 0 to 1. Drawn at the figure's
  // own width (1 unit = 1 px, so the text stays readable): columns when there is room, one row per method on a phone.
  function chart(host, methods) {
    const width = () => {
      const cs = getComputedStyle(host);
      const w = host.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      return Math.round(Math.max(280, Math.min(900, w > 0 ? w : 760)));   // hidden page: a default, redrawn when shown
    };
    const draw = w => {
      host.textContent = '';
      (w >= 560 ? columns : rows)(host, methods, w);
      return w;
    };
    let drawn = draw(width());
    if (!window.ResizeObserver) return;
    const watch = new ResizeObserver(() => {
      if (!host.isConnected) { watch.disconnect(); return; }      // render() replaced the panel
      const w = width();
      if (Math.abs(w - drawn) >= 8) drawn = draw(w);
    });
    watch.observe(host);
  }

  function chartSvg(host, W, H) {
    const svg = el('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': 'Time-F1 per density method at ' + size + ' people, UWB noise On and Off' });
    host.append(svg);
    return svg;
  }

  function chartLegend(svg, x0, step) {
    const legend = el('g', { class: 'dm-legend' }, svg);
    [['UWB noise On', ON], ['UWB noise Off', OFF]].forEach(([name, color], i) => {
      el('rect', { x: x0 + i * step, y: 8, width: 12, height: 12, rx: 3, fill: color }, legend);
      el('text', { x: x0 + i * step + 18, y: 18, class: 'nz-tick dm-legend-text' }, legend, name);
    });
  }

  // one bar: its hover title, a rounded data end, the ± 1 sd whisker; d is null when the score is not defined
  function chartBar(svg, m, cond, color, d, draw) {
    const g = el('g', { class: 'dm-bar' }, svg);
    const name = label(m) + ', UWB noise ' + (cond === 'on' ? 'On' : 'Off') + ': time-F1 ';
    if (!d || !num(d.mean)) {
      el('title', {}, g, name + '— (' + DASH_TITLE + ')');
      draw(g, null);
      return;
    }
    el('title', {}, g, name + d.mean.toFixed(2) + (num(d.sd) ? ' ± ' + d.sd.toFixed(2) : '') + ' (' + (d.n ?? 0) + ' seeds)');
    draw(g, d);
  }

  function columns(host, methods, W) {
    const H = 280, L = 44, R = 12, T = 34, B = 46;
    const svg = chartSvg(host, W, H);
    const Y = v => T + (1 - v) * (H - T - B);
    for (let i = 0; i <= 4; i++) {
      const v = i / 4;
      el('line', { x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: 'nz-grid' }, svg);
      el('text', { x: L - 6, y: Y(v) + 4, 'text-anchor': 'end', class: 'nz-tick' }, svg, v.toFixed(2));
    }
    el('text', { x: 12, y: (T + H - B) / 2, 'text-anchor': 'middle', class: 'nz-axis', transform: `rotate(-90 12 ${(T + H - B) / 2})` }, svg, 'Time-F1');
    chartLegend(svg, L, 150);
    const slot = (W - L - R) / Math.max(1, methods.length);
    const bw = Math.min(26, slot / 3);
    methods.forEach((m, i) => {
      const r = data.results[m][size];
      const cx = L + slot * (i + 0.5);
      [['on', ON, -1], ['off', OFF, 1]].forEach(([cond, color, side]) => {
        const x = cx + side * (bw / 2 + 1) - bw / 2;
        chartBar(svg, m, cond, color, r[cond] && r[cond].time_f1, (g, d) => {
          if (!d) { el('text', { x: x + bw / 2, y: Y(0) - 4, 'text-anchor': 'middle', class: 'nz-tick' }, g, '—'); return; }
          const top = Y(Math.max(0, Math.min(1, d.mean)));
          const h = Math.max(0, Y(0) - top);
          el('path', { d: h > 4 ? `M${x} ${Y(0)}V${top + 4}Q${x} ${top} ${x + 4} ${top}H${x + bw - 4}Q${x + bw} ${top} ${x + bw} ${top + 4}V${Y(0)}Z` : `M${x} ${Y(0)}V${top}H${x + bw}V${Y(0)}Z`, fill: color }, g);
          if (num(d.sd) && d.sd > 0) {
            const y0 = Y(Math.max(0, d.mean - d.sd)), y1 = Y(Math.min(1, d.mean + d.sd)), xm = x + bw / 2;
            el('path', { d: `M${xm} ${y0}V${y1}M${xm - 4} ${y0}H${xm + 4}M${xm - 4} ${y1}H${xm + 4}`, class: 'dm-whisker' }, g);
          }
          el('rect', { x: x - 2, y: T, width: bw + 4, height: H - T - B, fill: 'transparent' }, g);   // a bigger hover target
        });
      });
      el('text', { x: cx, y: H - B + 18, 'text-anchor': 'middle', class: 'nz-tick' }, svg, label(m));
    });
  }

  // a phone: one row per method (On above Off), the axis on top, the method names on the left
  function rows(host, methods, W) {
    const LW = 74, R = 14, T = 48, RH = 36, bh = 12;
    const H = T + methods.length * RH + 30;
    const svg = chartSvg(host, W, H);
    const X = v => LW + v * (W - LW - R);
    for (let i = 0; i <= 4; i++) {
      const v = i / 4;
      el('line', { x1: X(v), x2: X(v), y1: T - 4, y2: T + methods.length * RH, class: 'nz-grid' }, svg);
      el('text', { x: X(v), y: T - 10, 'text-anchor': 'middle', class: 'nz-tick' }, svg, v.toFixed(2));
    }
    el('text', { x: X(0.5), y: H - 8, 'text-anchor': 'middle', class: 'nz-axis' }, svg, 'Time-F1');
    chartLegend(svg, 0, 124);
    methods.forEach((m, i) => {
      const r = data.results[m][size], top = T + i * RH;
      el('text', { x: LW - 10, y: top + RH / 2, 'text-anchor': 'end', 'dominant-baseline': 'central', class: 'nz-tick' }, svg, label(m));
      [['on', ON, 0], ['off', OFF, 1]].forEach(([cond, color, k]) => {
        const y = top + 5 + k * (bh + 2), x0 = X(0);
        chartBar(svg, m, cond, color, r[cond] && r[cond].time_f1, (g, d) => {
          if (!d) { el('text', { x: x0 + 4, y: y + bh / 2, 'dominant-baseline': 'central', class: 'nz-tick' }, g, '—'); return; }
          const xe = X(Math.max(0, Math.min(1, d.mean))), len = xe - x0;
          el('path', { d: len > 4 ? `M${x0} ${y}H${xe - 4}Q${xe} ${y} ${xe} ${y + 4}V${y + bh - 4}Q${xe} ${y + bh} ${xe - 4} ${y + bh}H${x0}Z` : `M${x0} ${y}H${xe}V${y + bh}H${x0}Z`, fill: color }, g);
          if (num(d.sd) && d.sd > 0) {
            const xa = X(Math.max(0, d.mean - d.sd)), xb = X(Math.min(1, d.mean + d.sd)), ym = y + bh / 2;
            el('path', { d: `M${xa} ${ym}H${xb}M${xa} ${ym - 4}V${ym + 4}M${xb} ${ym - 4}V${ym + 4}`, class: 'dm-whisker' }, g);
          }
          el('rect', { x: x0, y: y - 1, width: W - R - x0, height: bh + 2, fill: 'transparent' }, g);   // a bigger hover target
        });
      });
    });
  }

  const pc = v => num(v) ? Math.round(100 * v) + ' %' : '—';
  function situations(methods) {
    const st = data.situations && data.situations[size];
    if (!st) return '';
    const names = data.situation_labels || {};
    let html = '';
    for (const cond of ['on', 'off']) {
      const rows = st[cond] || {};
      html += '<h3 class="dm-sub">UWB noise ' + (cond === 'on' ? 'On' : 'Off') + '</h3><div class="table-scroll"><table class="test-table dm-table dm-sit" data-cond="' + cond + '"><thead><tr><th scope="col">Method</th>' +
        SIT_ORDER.map(k => '<th scope="col" title="Recall: share of the reference\'s crowded time in this situation with an alert within 1.5 m. Precision: share of the alert time near this situation that was right.">' + esc(names[k] || k) + '<br><span class="dm-kind">recall · precision</span></th>').join('') + '</tr></thead><tbody>';
      for (const m of methods) {
        const r = rows[m] || {};
        const fr = (r.frames || {});
        html += '<tr data-method="' + esc(m) + '"><td>' + esc(label(m)) + '</td>' + SIT_ORDER.map(k => {
          const rec = (r.recall || {})[k], pre = (r.precision || {})[k];
          const n = ((fr.recall || {})[k] || 0);
          return '<td class="num" title="' + esc(n) + ' reference-crowded frames">' + pc(rec) + ' · ' + pc(pre) + '</td>';
        }).join('') + '</tr>';
      }
      html += '</tbody></table></div>';
    }
    return '<section class="panel dm-panel" aria-labelledby="dm-sit-title"><div class="panel-header"><div><h2 id="dm-sit-title">Where each method is good and bad at ' + esc(size) + ' people</h2><p>The reference\'s crowded spots split by what the people in them are doing (from the simulator), and the alerts split by who stands near them.</p></div></div>' + html + '</section>';
  }
  function compute() {
    const c = data.compute;
    if (!c) return '';
    const sizes = Object.keys(c[Object.keys(c)[0]] || {});
    const ms2 = v => num(v) ? v.toFixed(1) : '—';
    return '<section class="panel dm-panel" aria-labelledby="dm-cost-title"><div class="panel-header"><div><h2 id="dm-cost-title">Calculation time</h2><p>Milliseconds per analysis on the machine that ran the comparison, single-threaded (median / p95), and the share of one CPU core at the fog node\'s 5 density updates a second.</p></div></div>' +
      '<div class="table-scroll"><table class="test-table dm-table" id="dm-cost"><thead><tr><th scope="col">Method</th>' + sizes.map(n => '<th scope="col">' + esc(n) + ' people</th>').join('') + '</tr></thead><tbody>' +
      Object.keys(c).map(m => '<tr><td>' + esc(label(m)) + '</td>' + sizes.map(n => { const v = c[m][n] || {}; return '<td class="num">' + ms2(v.median_ms) + ' / ' + ms2(v.p95_ms) + ' ms · ' + ms2(v.core_pct_at_5hz) + ' %</td>'; }).join('') + '</tr>').join('') +
      '</tbody></table></div></section>';
  }
  function tuning() {
    const t = data.tuning;
    if (!t || !t.methods) return '';
    return '<section class="panel dm-panel" aria-labelledby="dm-tune-title"><div class="panel-header"><div><h2 id="dm-tune-title">Tuning</h2><p>' + esc(t.summary || '') + '</p></div></div>' +
      '<div class="table-scroll"><table class="test-table dm-table" id="dm-tune"><thead><tr><th scope="col">Method</th><th scope="col">Chosen</th><th scope="col">Before</th><th scope="col">Time-F1 chosen</th><th scope="col">Time-F1 before</th><th scope="col">Best tried</th><th scope="col">Worst tried</th></tr></thead><tbody>' +
      Object.entries(t.methods).map(([m, r]) => '<tr><td>' + esc(label(m)) + '</td><td class="dm-params">' + esc(params(r.chosen)) + '</td><td class="dm-params">' + esc(params(r.before)) + '</td><td class="num">' + (num(r.best) ? r.best.toFixed(2) : '—') + '</td><td class="num">' + (num(r.default) ? r.default.toFixed(2) : '—') + '</td><td class="num">' + (num(r.top) ? r.top.toFixed(2) : '—') + '</td><td class="num">' + (num(r.worst) ? r.worst.toFixed(2) : '—') + '</td></tr>').join('') +
      '</tbody></table></div></section>';
  }
  function layouts() {
    const L = data.layouts;
    if (!L || !L.rows) return '';
    const ms4 = Object.keys(L.rows[0].methods);
    return '<section class="panel dm-panel" aria-labelledby="dm-lay-title"><div class="panel-header"><div><h2 id="dm-lay-title">Larger layouts</h2><p>' + esc(L.summary) + '</p></div></div>' +
      '<div class="table-scroll"><table class="test-table dm-table" id="dm-layouts"><thead><tr><th scope="col">Layout and people</th><th scope="col">Crowded time</th>' +
      ms4.map(m => '<th scope="col">' + esc(label(m)) + '<br><span class="dm-kind">caught · false</span></th>').join('') + '<th scope="col" title="Share of crowding events with a DBSCAN + Grid alert within 2 s of their start.">' + esc(label(ms4[0])) + '<br><span class="dm-kind">alert within 2 s</span></th></tr></thead><tbody>' +
      L.rows.map(r => '<tr><td>' + esc(r.layout) + ', ' + esc(r.people) + '</td><td class="num">' + pc(r.crowded) + '</td>' +
        ms4.map(m => '<td class="num" title="time-F1 ' + r.methods[m].time_f1.toFixed(2) + '">' + pc(r.methods[m].caught) + ' · ' + pc(r.methods[m].false) + '</td>').join('') +
        '<td class="num">' + pc(r.methods[ms4[0]].within_2s) + '</td></tr>').join('') + '</tbody></table></div></section>';
  }
  function durations() {
    const D = data.durations;
    if (!D || !D.alerts) return '';
    const tbl = (id, head, rows) => '<div class="table-scroll"><table class="test-table dm-table" id="' + id + '"><thead><tr>' + head.map(h => '<th scope="col">' + esc(h) + '</th>').join('') + '</tr></thead><tbody>' +
      rows.map(r => '<tr>' + r.map((v, i) => '<td' + (i ? ' class="num"' : '') + '>' + esc(i ? pc(v) : v) + '</td>').join('') + '</tr>').join('') + '</tbody></table></div>';
    return '<section class="panel dm-panel" aria-labelledby="dm-dur-title"><div class="panel-header"><div><h2 id="dm-dur-title">Crowding over time</h2><p>' + esc(D.summary) + '</p></div></div>' +
      '<h3 class="dm-sub">How much of an alert was truly crowded, by how long it lasted</h3>' + tbl('dm-dur-alerts', ['Alert lasted'].concat(D.groups), D.alerts) +
      '<h3 class="dm-sub">How much of real crowding had an alert, by how long it lasted</h3>' + tbl('dm-dur-crowding', ['Crowding lasted'].concat(D.groups), D.crowding) + '</section>';
  }
  function recommend() {
    const r = data.recommendation;
    if (!r || !r.length) return '';
    return '<section class="panel dm-panel" aria-labelledby="dm-rec-title"><div class="panel-header"><div><h2 id="dm-rec-title">Recommendation</h2></div></div><ul class="dm-verdicts" id="dm-rec">' +
      r.map(x => '<li><strong>' + esc(x.need) + ':</strong> ' + esc(x.method ? label(x.method) : '—') + ' — ' + esc(x.why) + '</li>').join('') + '</ul></section>';
  }

  function render() {
    if (!data) return;
    const cfg = data.config || {};
    const sizes = (cfg.sizes || []).map(String);
    const methods = ORDER.concat(Object.keys(data.results || {}).filter(m => !ORDER.includes(m)))
      .filter(m => data.results && data.results[m] && data.results[m][size]);
    const best = data.best || {};
    const verdicts = Object.entries(data.verdicts || {});
    const allMethods = ORDER.concat(Object.keys(data.methods || {}).filter(m => !ORDER.includes(m))).filter(m => data.methods && data.methods[m]);
    const chartPanel = '<section class="panel dm-panel" aria-labelledby="dm-chart-title"><div class="panel-header"><div><h2 id="dm-chart-title">Time-F1 per method</h2><p>Bars show the mean over seeds; whiskers show ± 1 sd. A dash means the score is not defined on these runs.' + (methods.some(m => ownRef(m)) ? ' Baselines with a fixed rule (Lab grid) are left out: they are not comparable at this alert level.' : '') + '</p></div></div>' +
        '<figure class="dm-chart" id="dm-chart"></figure></section>';
    const rec = recommend();
    const html =
      '<section class="panel dm-panel" aria-labelledby="dm-table-title"><div class="panel-header"><div><h2 id="dm-table-title">Scores at <span id="dm-size-label">' + esc(size) + '</span> people</h2>' +
        '<p class="dm-summary">' + esc(summary(cfg)) + ' Values are mean ± sd over seeds.</p></div>' +
        '<label class="dm-size" for="dm-size">Crowd size <select id="dm-size" title="Show the scores for this many simulated people.">' +
        sizes.map(s => '<option value="' + esc(s) + '"' + (s === size ? ' selected' : '') + '>' + esc(s) + '</option>').join('') + '</select></label></div>' +
        (methods.length ? '<p class="dm-scroll-hint">' + SCORES.length + ' scores, each with UWB noise On and Off; the bold column is the main score. The method column stays in place when you scroll the table sideways.</p>' + table(methods)
          : '<p class="density-note">No results for this crowd size. Pick another size above.</p>') + '</section>' +
      (rec ? '<div class="dm-duo">' + chartPanel + rec + '</div>' : chartPanel) +
      situations(methods) + layouts() + durations() + compute() + tuning() +
      '<section class="panel dm-panel" aria-labelledby="dm-verdict-title"><div class="panel-header"><div><h2 id="dm-verdict-title">Verdicts</h2><p>At the largest crowd size, worded for these simulated runs only.</p></div></div>' +
        '<ul class="dm-verdicts" id="dm-verdicts">' + verdicts.map(([, v]) => '<li>' + esc(v) + '</li>').join('') +
        '<li class="dm-best"><strong>Highest time-F1 at the largest crowd size</strong> (the overall pick is under Recommendation): ' + esc(best.method ? label(best.method) : 'none') + (best.reason ? ' (' + esc(best.reason) + ')' : '') + '</li></ul></section>' +
      ((data.notes || []).length ? '<section class="panel dm-panel" aria-labelledby="dm-notes-title"><div class="panel-header"><div><h2 id="dm-notes-title">Notes</h2><p>What to keep in mind when reading the numbers.</p></div></div>' +
        '<ul class="dm-verdicts" id="dm-notes">' + data.notes.map(n => '<li>' + esc(n) + '</li>').join('') + '</ul></section>' : '') +
      '<section class="panel dm-panel" aria-labelledby="dm-def-title"><div class="panel-header"><div><h2 id="dm-def-title">Methods and scores</h2></div></div>' +
        '<div class="config-copy dm-defs"><p>' + allMethods.map(m => '<strong>' + esc(label(m)) + '</strong> (' + esc(params(data.methods[m].params)) + ')').join(' · ') + '</p>' +
        '<dl class="dm-deflist">' + DEFINITIONS.map(([k, v]) => '<dt>' + esc(k) + '</dt><dd>' + esc(v) + '</dd>').join('') + '</dl></div></section>';
    root.innerHTML = levelRow() + jumpRow(html) + html;
    root.querySelectorAll('[data-level]').forEach(b => b.addEventListener('click', () => setLevel(b.dataset.level)));
    chart(document.getElementById('dm-chart'), methods.filter(m => !ownRef(m)));
    document.getElementById('dm-size').addEventListener('change', e => { size = e.target.value; render(); });
  }

  function check() {
    if (window.LocusParts && window.LocusParts.resolve(location.hash).page === 'density') load();
  }
  window.addEventListener('hashchange', check);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', check); else check();
})();
