// Experiments & Results: noise and cell-size study (GET /api/noise-study, made by scripts/noise_study.py).
// How Gaussian position noise (sigma) and the grid cell size change the density estimate, against the exact positions.
(() => {
  'use strict';
  const page = document.getElementById('page-experiments');
  if (!page) return;
  const NS = 'http://www.w3.org/2000/svg';
  const esc = t => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
  // reference palette (light): categorical slots 1-5 in fixed order, one per cell size
  const SERIES = ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4'];
  const BLUES = ['#cde2fb', '#b7d3f6', '#9ec5f4', '#86b6ef', '#6da7ec', '#5598e7', '#3987e5', '#2a78d6', '#256abf', '#1c5cab', '#184f95', '#104281', '#0d366b'];
  const fmt = (v, d = 2) => v === null || v === undefined || !Number.isFinite(v) ? '—' : v.toFixed(d);
  const pct = v => v === null || v === undefined || !Number.isFinite(v) ? '—' : (v * 100).toFixed(1) + ' %';
  const el = (tag, attrs, parent, text) => {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (text !== undefined) e.textContent = text;
    if (parent) parent.append(e);
    return e;
  };

  const box = document.createElement('section');
  box.className = 'panel scenario-results noise-study';
  box.setAttribute('aria-labelledby', 'noise-title');
  box.innerHTML = '<div class="panel-header"><div><h2 id="noise-title">Noise & cell-size study · density estimation</h2>' +
    '<p>How Gaussian position noise and the grid cell size change the fog node\'s density estimate, compared with the exact simulated positions. Alert rule: a cell is congested at 5 persons/m² (⌈5 × cell area⌉ people).</p></div>' +
    '<span class="badge neutral" id="noise-badge">Loading…</span></div>' +
    '<div class="noise-body" id="noise-body"><p class="scenario-results-note">Loading the study…</p></div>';
  page.append(box);

  // ---------------------------------------------------------------- charts
  // A line chart is drawn at its figure's own width (1 unit = 1 px, so the text stays readable) and redrawn when that
  // width changes. A narrow figure (a phone) names the series in a legend above the plot instead of at the line ends.
  function lineChart(host, opt) {
    // opt: {title, sub, yLabel, yMin, yMax, zero, series:[{name, color, pts:[{x, y, ci}]}], marker:{x, label}, yFmt}
    const fig = document.createElement('figure');
    fig.className = 'noise-fig';
    fig.innerHTML = '<figcaption><strong>' + esc(opt.title) + '</strong><span>' + esc(opt.sub || '') + '</span></figcaption>' +
      '<div class="nz-legend" hidden>' + opt.series.map(s => '<span><i style="background:' + s.color + '"></i>' + esc(s.name) + '</span>').join('') + '</div>';
    const legend = fig.querySelector('.nz-legend');
    const tip = document.createElement('div');
    tip.className = 'nz-tip'; tip.hidden = true;
    fig.append(tip);
    host.append(fig);
    const width = () => {
      const cs = getComputedStyle(fig);
      const w = fig.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      return Math.round(Math.max(280, Math.min(900, w > 0 ? w : 640)));   // hidden page: a default, redrawn when shown
    };
    let svg = null;
    const draw = W => {
      const next = lineSvg(opt, W, tip);
      if (svg) svg.replaceWith(next); else fig.insertBefore(next, tip);
      svg = next;
      legend.hidden = W >= NARROW;
      return W;
    };
    let drawn = draw(width());
    if (!window.ResizeObserver) return;
    const watch = new ResizeObserver(() => {
      if (!fig.isConnected) { watch.disconnect(); return; }       // render() replaced the charts
      const w = width();
      if (Math.abs(w - drawn) >= 8) drawn = draw(w);
    });
    watch.observe(fig);
  }

  // y axis: a given range in four steps; otherwise round tick values (1, 2, 2.5 or 5 x 10^k, 3 to 7 steps) that waste
  // the least of the plot, so the labels read 0, 1, 2, 3 rather than 1.06, 2.13, 3.19
  function yScale(opt, ys) {
    const lo0 = opt.yMin !== undefined ? opt.yMin : Math.min(0, ...ys);
    const hi0 = opt.yMax !== undefined ? opt.yMax : Math.max(lo0, ...ys);
    if (opt.yMin !== undefined && opt.yMax !== undefined) return { lo: lo0, hi: hi0, step: (hi0 - lo0) / 4, n: 4, dec: 2 };
    const span = hi0 - lo0 || 1;
    let best = null;
    for (let k = -3; k <= 5; k++) for (const f of [1, 2, 2.5, 5]) {
      const step = f * 10 ** k;
      const lo = opt.yMin !== undefined ? lo0 : Math.floor(lo0 / step + 1e-9) * step;
      const hi = Math.ceil(hi0 / step - 1e-9) * step;
      const n = Math.round((hi - lo) / step);
      if (n < 3 || n > 7 || Math.abs(lo + n * step - hi) > step * 1e-6) continue;
      const waste = (hi - lo) / span;
      if (!best || waste < best.waste - 1e-9 || (Math.abs(waste - best.waste) < 1e-9 && n < best.n)) best = { lo, hi, step, n, waste };
    }
    if (!best) return { lo: lo0, hi: lo0 + span, step: span / 4, n: 4, dec: 2 };
    best.dec = [0, 1, 2, 3].find(d => Math.abs(Math.round(best.step * 10 ** d) - best.step * 10 ** d) < 1e-6) ?? 3;
    return best;
  }

  const NARROW = 440;          // below this width the series names move from the line ends to the legend
  function lineSvg(opt, W, tip) {
    const narrow = W < NARROW;
    const H = 270, L = 52, R = narrow ? 16 : 92, T = 14, B = 40;
    const svg = el('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': opt.title });
    const xs = opt.series[0].pts.map(p => p.x), x0 = 0, x1 = Math.max(...xs);
    const ys = opt.series.flatMap(s => s.pts.map(p => p.y)).filter(Number.isFinite);
    const sc = yScale(opt, ys), yMin = sc.lo, yMax = sc.hi;
    const X = x => L + (x - x0) / (x1 - x0) * (W - L - R), Y = y => T + (1 - (y - yMin) / (yMax - yMin)) * (H - T - B);
    const yf = opt.yFmt || (v => fmt(v, 2));                        // values (tooltip)
    const tf = opt.yFmt || (v => fmt(v, sc.dec));                   // tick labels
    for (let i = 0; i <= sc.n; i++) {
      const v = yMin + sc.step * i;
      el('line', { x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: 'nz-grid' }, svg);
      el('text', { x: L - 6, y: Y(v) + 4, 'text-anchor': 'end', class: 'nz-tick' }, svg, tf(v));
    }
    if (opt.zero && yMin < 0 && yMax > 0) el('line', { x1: L, x2: W - R, y1: Y(0), y2: Y(0), class: 'nz-zero' }, svg);
    // x labels: skip one that would touch its neighbour (the last value always shows); every point is still drawn
    const half = x => String(x).length * 3.2 + 2;                  // half a label at 11 px, plus a gap
    const fits = (a, b) => X(a) + half(a) <= X(b) - half(b);
    const shown = [];
    xs.forEach((x, k) => {
      if (!shown.length || fits(shown[shown.length - 1], x)) shown.push(x);
      else if (k === xs.length - 1) { if (shown.length > 1) shown.pop(); shown.push(x); }
    });
    for (const x of shown) el('text', { x: X(x), y: H - B + 16, 'text-anchor': 'middle', class: 'nz-tick' }, svg, x);
    el('text', { x: narrow ? W / 2 : (L + W - R) / 2, y: H - 6, 'text-anchor': 'middle', class: 'nz-axis' }, svg, opt.xLabel || 'noise σ (m) per axis — 0 = exact positions');
    if (opt.hline && opt.hline.y >= yMin && opt.hline.y <= yMax) {
      el('line', { x1: L, x2: W - R, y1: Y(opt.hline.y), y2: Y(opt.hline.y), class: 'nz-marker' }, svg);
      el('text', { x: L + 4, y: Y(opt.hline.y) - 4, class: 'nz-marker-label' }, svg, opt.hline.label);
    }
    el('text', { x: 12, y: (T + H - B) / 2, 'text-anchor': 'middle', class: 'nz-axis', transform: `rotate(-90 12 ${(T + H - B) / 2})` }, svg, opt.yLabel);
    if (opt.marker && Number.isFinite(opt.marker.x) && opt.marker.x <= x1) {
      const mx = X(opt.marker.x), right = mx > (L + W - R) / 2 && narrow;      // on a phone, a label past the middle goes left
      el('line', { x1: mx, x2: mx, y1: T, y2: H - B, class: 'nz-marker' }, svg);
      el('text', { x: right ? mx - 4 : mx + 4, y: T + 10, 'text-anchor': right ? 'end' : 'start', class: 'nz-marker-label' }, svg, opt.marker.label);
    }
    // lines, markers, end labels (direct labels at the line ends; on a phone the legend above names them)
    const ends = [];
    opt.series.forEach(s => {
      const pts = s.pts.filter(p => Number.isFinite(p.y));
      if (!pts.length) return;
      el('path', { d: pts.map((p, i) => (i ? 'L' : 'M') + X(p.x).toFixed(1) + ' ' + Y(p.y).toFixed(1)).join(''), class: 'nz-line', stroke: s.color }, svg);
      pts.forEach(p => el('circle', { cx: X(p.x), cy: Y(p.y), r: 4, fill: s.color, class: 'nz-dot' }, svg));
      ends.push({ y: Y(pts[pts.length - 1].y), name: s.name, color: s.color });
    });
    if (!narrow) {
      ends.sort((a, b) => a.y - b.y);
      for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 13) ends[i].y = ends[i - 1].y + 13;   // no collisions
      ends.forEach(e => {
        el('circle', { cx: W - R + 10, cy: e.y - 4, r: 4, fill: e.color }, svg);
        el('text', { x: W - R + 18, y: e.y, class: 'nz-end' }, svg, e.name);
      });
    }
    // hover: crosshair + tooltip listing every series at the nearest x
    const hair = el('line', { x1: 0, x2: 0, y1: T, y2: H - B, class: 'nz-hair', visibility: 'hidden' }, svg);
    const hit = el('rect', { x: L, y: T, width: W - L - R, height: H - T - B, fill: 'transparent' }, svg);
    hit.addEventListener('mousemove', ev => {
      const r = svg.getBoundingClientRect(), sx = (ev.clientX - r.left) / r.width * W;
      const i = xs.reduce((b, x, k) => Math.abs(X(x) - sx) < Math.abs(X(xs[b]) - sx) ? k : b, 0);
      hair.setAttribute('x1', X(xs[i])); hair.setAttribute('x2', X(xs[i])); hair.setAttribute('visibility', 'visible');
      tip.innerHTML = '<strong>' + (opt.xName || 'σ') + ' = ' + xs[i] + ' ' + (opt.xUnit || 'm') + '</strong>' + opt.series.map(s => {
        const p = s.pts[i];
        return '<span><i style="background:' + s.color + '"></i>' + esc(s.name) + ': ' + (p && Number.isFinite(p.y) ? yf(p.y) + (p.ci ? ' ± ' + yf(p.ci) : '') : 'n/a') + '</span>';
      }).join('');
      tip.hidden = false;
      const left = X(xs[i]) / W * r.width;
      tip.style.left = Math.max(0, Math.min(r.width - 190, left + 12)) + 'px';
    });
    hit.addEventListener('mouseleave', () => { tip.hidden = true; hair.setAttribute('visibility', 'hidden'); });
    return svg;
  }

  function heatmap(host, opt) {
    // rows = sigma, cols = cell size, value 0..1 (sequential blue); missing = hatched "no congested cells"
    const fig = document.createElement('figure');
    fig.className = 'noise-fig';
    fig.innerHTML = '<figcaption><strong>' + esc(opt.title) + '</strong><span>' + esc(opt.sub || '') + '</span></figcaption>';
    const tbl = document.createElement('table');
    tbl.className = 'nz-heat';
    tbl.innerHTML = '<thead><tr><th>' + (opt.corner || 'σ (m) \\ cell') + '</th>' + opt.cols.map(c => '<th>' + (opt.colFmt ? opt.colFmt(c) : c + ' m') + '</th>').join('') + '</tr></thead><tbody>' +
      opt.rows.map(s => '<tr><th>' + s + '</th>' + opt.cols.map(c => {
        const v = opt.value(s, c);
        if (v === null || v === undefined || !Number.isFinite(v)) return '<td class="nz-na" title="no truly congested cells / onsets">n/a</td>';
        const k = Math.min(BLUES.length - 1, Math.max(0, Math.round(v * (BLUES.length - 1))));
        return '<td style="background:' + BLUES[k] + ';color:' + (k >= 7 ? '#fff' : '#0b0b0b') + '" title="' + (opt.tip ? opt.tip(s, c, v) : 'σ ' + s + ' m, ' + c + ' m cells: ' + fmt(v, 3)) + '">' + (opt.valFmt ? opt.valFmt(v) : fmt(v, 2)) + '</td>';
      }).join('') + '</tr>').join('') + '</tbody>';
    fig.append(tbl);
    const legend = document.createElement('div');
    legend.className = 'nz-ramp';
    legend.innerHTML = '<span>0</span>' + BLUES.map(c => '<i style="background:' + c + '"></i>').join('') + '<span>1</span><span class="nz-na-key">n/a = no truly congested cells</span>';
    fig.append(legend);
    host.append(fig);
  }

  // ---------------------------------------------------------------- page
  let study = null;
  function render(dsId) {
    const body = document.getElementById('noise-body');
    const ds = study.datasets.find(d => d.id === dsId) || study.datasets[0];
    const rows = study.rows.filter(r => r.dataset === ds.id);
    const ref = study.uwb_model[ds.id];
    const get = (s, c) => rows.find(r => r.sigma === s && r.cell === c);
    const series = key => study.cells.map((c, k) => ({ name: c + ' m cells', color: SERIES[k],
      pts: study.sigmas.map(s => { const r = get(s, c); return { x: s, y: r ? r[key] : null, ci: r ? r[key + '_ci'] : null }; }) }));
    const marker = ref && ref.equivalent_sigma ? { x: Math.round(ref.equivalent_sigma * 100) / 100, label: 'UWB model ≈ σ ' + fmt(ref.equivalent_sigma, 2) + ' m' } : null;
    // headline numbers
    const near = s0 => study.sigmas.reduce((b, s) => Math.abs(s - s0) < Math.abs(b - s0) ? s : b, study.sigmas[0]);
    const sRef = ref && ref.equivalent_sigma ? near(ref.equivalent_sigma) : 0.2;
    const at = (s, c) => (get(s, c) || {});
    const bestCell = study.cells.filter(c => at(sRef, c).f1 !== null && at(sRef, c).f1 !== undefined)
      .sort((a, b) => at(sRef, b).f1 - at(sRef, a).f1)[0];
    const noCrowd = study.cells.filter(c => (at(0, c).crowded_cell_frames || 0) === 0);
    body.innerHTML = '<div class="noise-controls"><label for="noise-ds"><span>Dataset</span><select id="noise-ds">' +
      study.datasets.map(d => '<option value="' + d.id + '"' + (d.id === ds.id ? ' selected' : '') + '>' + esc(d.label) + '</option>').join('') +
      '</select></label><span class="noise-meta">' + ds.runs + ' run' + (ds.runs > 1 ? 's' : '') + ' · ' + ds.frames.toLocaleString() + ' frames · up to ' + ds.people_max.toLocaleString() + ' people · ' + ds.reps + ' noise repetitions per point</span></div>' +
      '<div class="noise-tiles">' +
      '<div class="noise-tile"><span>Realistic UWB model: error at the fog node</span><strong>' + (ref ? fmt(ref.median_error_m, 2) + ' m' : '—') + '</strong><small>' + (ref ? 'median, incl. readings up to 1 s old · equivalent σ ≈ ' + fmt(ref.equivalent_sigma, 2) + ' m' +
        (Number.isFinite(ref.measurement_error_m) ? ' · pure measurement error ' + fmt(ref.measurement_error_m, 2) + ' m' : '') : 'exact paths only (no UWB model)') + '</small></div>' +
      '<div class="noise-tile"><span>F1 at σ = ' + sRef + ' m, 1 m cells</span><strong>' + fmt(at(sRef, 1).f1, 2) + '</strong><small>recall ' + pct(at(sRef, 1).recall) + ' · precision ' + pct(at(sRef, 1).precision) + '</small></div>' +
      '<div class="noise-tile"><span>Best cell size at σ = ' + sRef + ' m</span><strong>' + (bestCell ? bestCell + ' m' : '—') + '</strong><small>' + (bestCell ? 'F1 ' + fmt(at(sRef, bestCell).f1, 2) + ' (among sizes with congested cells)' : 'no congested cells') + '</small></div>' +
      '<div class="noise-tile"><span>Crowding bias at σ = 0.5 m, 1 m cells</span><strong>' + fmt(at(0.5, 1).bias_crowded, 2) + '</strong><small>persons/m² in truly congested cells (negative = noise thins the crowd)</small></div>' +
      '</div><div class="noise-grid" id="noise-grid"></div>' +
      '<p class="validation-findings" id="noise-findings"></p>' +
      '<details class="noise-table"><summary>All results for this dataset (mean ± 95 % CI over the repetitions)</summary><div class="scenario-results-scroll"><table class="scenario-results-table"><thead><tr>' +
      '<th>σ (m)</th><th>Cell</th><th>Alert at</th><th>Density MAE (p/m²)</th><th>Bias, crowded</th><th>Bias, sparse</th><th>Precision</th><th>Recall</th><th>F1</th><th>Frame accuracy</th><th>Peak error (p/m²)</th><th>Extra alerts / min</th><th>Stays in its cell</th><th>Congested cell-frames</th></tr></thead><tbody>' +
      rows.map(r => '<tr><td>' + r.sigma + '</td><td>' + r.cell + ' m</td><td>' + r.needed + ' people</td><td>' + fmt(r.density_mae, 3) + ' ± ' + fmt(r.density_mae_ci, 3) +
        '</td><td>' + fmt(r.bias_crowded, 2) + '</td><td>' + fmt(r.bias_sparse, 2) + '</td><td>' + pct(r.precision) + '</td><td>' + pct(r.recall) + '</td><td>' + fmt(r.f1, 3) + (r.f1_ci ? ' ± ' + fmt(r.f1_ci, 3) : '') +
        '</td><td>' + pct(r.frame_accuracy) + '</td><td>' + fmt(r.peak_error, 2) + '</td><td>' + fmt(r.extra_alerts_per_min, 1) + '</td><td>' + pct(r.stay_probability) + '</td><td>' + r.crowded_cell_frames.toLocaleString() + '</td></tr>').join('') +
      (ref ? ref.rows.map(r => '<tr class="noise-ref"><td>UWB model</td><td>' + r.cell + ' m</td><td>' + Math.max(1, Math.ceil(5 * r.cell * r.cell - 1e-9)) + ' people</td><td>' + fmt(r.density_mae, 3) + '</td><td>' + fmt(r.bias_crowded, 2) + '</td><td>' + fmt(r.bias_sparse, 2) +
        '</td><td>' + pct(r.precision) + '</td><td>' + pct(r.recall) + '</td><td>' + fmt(r.f1, 3) + '</td><td>' + pct(r.frame_accuracy) + '</td><td>' + fmt(r.peak_error, 2) + '</td><td>' + fmt(r.extra_alerts_per_min, 1) + '</td><td>—</td><td>' + r.crowded_cell_frames.toLocaleString() + '</td></tr>').join('') : '') +
      '</tbody></table></div></details>' +
      '<details class="noise-table"><summary>Method</summary><p class="scenario-results-note noise-method">' + esc(study.method).replace(/\n/g, '<br>') + '</p></details>';
    document.getElementById('noise-ds').addEventListener('change', e => render(e.target.value));
    const grid = document.getElementById('noise-grid');
    lineChart(grid, { title: 'Congested-cell detection (F1) vs noise', sub: 'Exact positions = 1.0. Lines stop where a cell size has no truly congested cells.', yLabel: 'F1', yMin: 0, yMax: 1, series: series('f1'), marker });
    lineChart(grid, { title: 'Density error vs noise', sub: 'Mean |estimated − true| per occupied cell, persons/m²', yLabel: 'MAE (persons/m²)', yMin: 0, series: series('density_mae'), marker });
    lineChart(grid, { title: 'Bias in truly congested cells', sub: 'Mean signed error: below 0 = noise spreads a crowd into neighbouring cells', yLabel: 'persons/m²', zero: true, series: series('bias_crowded'), marker });
    lineChart(grid, { title: 'Extra alert transitions per minute', sub: 'Estimated minus true EXCEEDED/CLEARED changes, summed over all cells of the dataset (white noise: an upper bound)', yLabel: 'per minute', zero: true, series: series('extra_alerts_per_min'), marker, yFmt: v => fmt(v, 0) });
    lineChart(grid, { title: 'Chance a person is still counted in their own cell', sub: 'Analytic: position uniform in the cell, 2D Gaussian noise', yLabel: 'probability', yMin: 0, yMax: 1, series: series('stay_probability'), marker, yFmt: v => (v * 100).toFixed(0) + '%' });
    heatmap(grid, { title: 'F1 by noise and cell size', sub: 'Darker = better detection of truly congested cells', rows: study.sigmas, cols: study.cells, value: (s, c) => (get(s, c) || {}).f1 });
    // findings, computed from the numbers
    const f1 = (s, c) => at(s, c).f1;
    const keep = study.cells.map(c => ({ c, s: study.sigmas.filter(s => f1(s, c) !== null && f1(s, c) !== undefined && f1(s, c) >= 0.9).pop() }))
      .filter(x => x.s !== undefined && (at(0, x.c).crowded_cell_frames || 0) > 0);
    const parts = [];
    parts.push('<strong>Findings (' + esc(ds.label) + ').</strong> With exact positions (σ = 0) every measure is perfect, so all differences come from the noise.');
    if (keep.length) parts.push('F1 stays at or above 0.90 up to ' + keep.map(x => x.s === 0 ? 'no noise at all for ' + x.c + ' m cells (already below at σ = ' + study.sigmas[1] + ' m)'
      : 'σ = ' + x.s + ' m for ' + x.c + ' m cells').join(', ') + '.');
    if (ref && ref.equivalent_sigma) parts.push('The realistic UWB model behaves like σ ≈ ' + fmt(ref.equivalent_sigma, 2) + ' m here (median error of the positions the fog node uses ' + fmt(ref.median_error_m, 2) + ' m' +
      (Number.isFinite(ref.measurement_error_m) ? ', of which the measurement itself is only ' + fmt(ref.measurement_error_m, 2) + ' m: most of the error is the age of each reading, up to 1 s while people keep walking' : '') + '); at that level 1 m cells reach F1 ' + fmt(at(sRef, 1).f1, 2) + (bestCell && bestCell !== 1 ? ', ' + bestCell + ' m cells ' + fmt(at(sRef, bestCell).f1, 2) : '') + '. The UWB model\'s own readings give F1 ' + fmt((ref.rows.find(r => r.cell === 1) || {}).f1, 2) + ' at 1 m: worse than independent Gaussian noise of the same size, because its error is correlated (stale readings make a whole group lag together), readings go missing behind bodies, and NLOS ranges are biased.');
    const b = at(0.5, 1).bias_crowded;
    if (Number.isFinite(b)) parts.push('Noise is not neutral: it moves people out of crowded cells into emptier neighbours, so congested cells are under-estimated (' + fmt(b, 2) + ' persons/m² at σ = 0.5 m, 1 m cells)' + (at(0.5, 1).bias_sparse < 0
      ? '; occupied cells below the threshold also lose people on average (' + fmt(at(0.5, 1).bias_sparse, 2) + '), because the displaced people land in cells that were empty.'
      : ' while occupied cells below the threshold are over-estimated (' + fmt(at(0.5, 1).bias_sparse, 2) + ').') + ' Small cells suffer most: at σ = 0.5 m only ' + pct(at(0.5, 0.5).stay_probability) + ' of people stay in their 0.5 m cell, ' + pct(at(0.5, 2).stay_probability) + ' in a 2 m cell.');
    if (noCrowd.length) parts.push('Cells of ' + noCrowd.join(', ') + ' m never hold 5 persons/m² in this dataset, so they cannot alert at all: a larger cell absorbs noise but needs a larger crowd to reach the same density.');
    parts.push('<strong>Limitations:</strong> Gaussian noise is independent per frame and per person (real UWB error is correlated in time and biased by walls and bodies); the venue datasets use one frame every 2 s.');
    document.getElementById('noise-findings').innerHTML = parts.join(' ');
    renderLatency(ds.id);
  }

  // ---------------------------------------------------------------- latency x noise
  let latCell = 1;
  function renderLatency(preferred) {
    const lat = study.latency;
    let host = document.getElementById('latency-block');
    if (!host) {
      host = document.createElement('div');
      host.id = 'latency-block';
      host.className = 'latency-block';
    }
    document.getElementById('noise-body').append(host);
    if (!lat) { host.innerHTML = ''; return; }
    const dsId = lat.datasets.some(d => d.id === preferred) ? preferred : (host.dataset.ds || lat.datasets[0].id);
    host.dataset.ds = dsId;
    const ds = lat.datasets.find(d => d.id === dsId);
    const rows = lat.rows.filter(r => r.dataset === dsId && r.cell === latCell);
    const get = (s, l) => rows.find(r => r.sigma === s && r.latency === l) || {};
    const SIG = [0, 0.1, 0.3, 0.5].filter(s => lat.sigmas.includes(s));
    const series = key => SIG.map((s, k) => ({ name: 'σ ' + s + ' m', color: SERIES[k],
      pts: lat.latencies.map(l => ({ x: l, y: get(s, l)[key], ci: get(s, l)[key + '_ci'] })) }));
    host.innerHTML = '<h3 class="cell-size-title">Latency × noise · alert timing</h3>' +
      '<p class="scenario-results-note">' + esc(lat.method) + '</p>' +
      '<div class="noise-controls"><label for="lat-ds"><span>Dataset</span><select id="lat-ds">' +
      lat.datasets.map(d => '<option value="' + d.id + '"' + (d.id === dsId ? ' selected' : '') + '>' + esc(d.label) + '</option>').join('') +
      '</select></label><label for="lat-cell" class="lat-cell"><span>Cell size</span><select id="lat-cell">' +
      lat.cells.map(c => '<option value="' + c + '"' + (c === latCell ? ' selected' : '') + '>' + c + ' m (alert at ' + Math.max(1, Math.ceil(5 * c * c - 1e-9)) + ' people)</option>').join('') +
      '</select></label><span class="noise-meta">' + (get(0, 0).onsets || 0).toLocaleString() + ' true alert onsets · ' + lat.reps + ' noise repetitions per point</span></div>' +
      '<div class="noise-grid" id="lat-grid"></div><p class="validation-findings" id="lat-findings"></p>' +
      '<details class="noise-table"><summary>All latency results (' + esc(ds.label) + ', ' + latCell + ' m cells)</summary><div class="scenario-results-scroll"><table class="scenario-results-table"><thead><tr>' +
      '<th>σ (m)</th><th>Latency (s)</th><th>Alerts within 2 s</th><th>Alerts found (any delay)</th><th>Median delay (s)</th><th>F1 (vs current truth)</th><th>Recall</th><th>Precision</th><th>Density MAE</th><th>True onsets</th></tr></thead><tbody>' +
      rows.map(r => '<tr><td>' + r.sigma + '</td><td>' + r.latency + '</td><td>' + pct(r.within_2s) + (r.within_2s_ci ? ' ± ' + pct(r.within_2s_ci) : '') + '</td><td>' + pct(r.matched_share) +
        '</td><td>' + fmt(r.median_delay, 1) + '</td><td>' + fmt(r.f1, 3) + '</td><td>' + pct(r.recall) + '</td><td>' + pct(r.precision) + '</td><td>' + fmt(r.density_mae, 3) + '</td><td>' + r.onsets.toLocaleString() + '</td></tr>').join('') +
      '</tbody></table></div></details>';
    document.getElementById('lat-ds').addEventListener('change', e => { host.dataset.ds = e.target.value; renderLatency(e.target.value); });
    document.getElementById('lat-cell').addEventListener('change', e => { latCell = Number(e.target.value); renderLatency(host.dataset.ds); });
    const grid = document.getElementById('lat-grid');
    const base = { corner: 'σ (m) \\ latency', colFmt: l => l + ' s', rows: lat.sigmas, cols: lat.latencies };
    heatmap(grid, Object.assign({}, base, { title: 'Alerts within 2 s (HW3 target ≥ 90 %)', sub: 'Share of true crowding onsets the fog node alerts for within 0–2 s',
      value: (s, l) => get(s, l).within_2s, valFmt: v => Math.round(v * 100) + '%', tip: (s, l, v) => 'σ ' + s + ' m, ' + l + ' s late: ' + pct(v) }));
    heatmap(grid, Object.assign({}, base, { title: 'Detection F1 against the current positions', sub: 'Stale positions miss crowds that just formed and keep flagging crowds that left',
      value: (s, l) => get(s, l).f1 }));
    lineChart(grid, { title: 'Median alert delay vs latency', sub: 'Matched onsets only. With noise, cells flicker on and off, so a flicker often lands near a true onset by chance: read the next chart instead', xLabel: 'latency (s) before the fog node gets a position',
      xName: 'latency', xUnit: 's', yLabel: 'delay (s)', zero: true, series: series('median_delay'), yFmt: v => fmt(v, 1) });
    lineChart(grid, { title: 'Alerts within 2 s vs latency', sub: 'Dashed: HW3 target 90 %', xLabel: 'latency (s) before the fog node gets a position',
      xName: 'latency', xUnit: 's', yLabel: 'share of onsets', yMin: 0, yMax: 1, series: series('within_2s'), hline: { y: 0.9, label: 'target 90 %' },
      yFmt: v => Math.round(v * 100) + '%' });
    const budget = s => lat.latencies.filter(l => (get(s, l).within_2s || 0) >= 0.9).pop();
    const f = ['<strong>Findings (' + esc(ds.label) + ', ' + latCell + ' m cells).</strong>'];
    const b0 = budget(0);
    f.push(b0 !== undefined ? 'With exact positions the 2 s alert target (≥ 90 %) holds up to ' + b0 + ' s of latency; latency adds to the alert delay one to one (median ' + fmt(get(0, 1).median_delay, 1) + ' s at 1 s latency, ' + fmt(get(0, 2).median_delay, 1) + ' s at 2 s).'
      : 'Even with exact positions the 2 s alert target is not met at any tested latency here.');
    if (SIG.includes(0.3)) f.push('With σ = 0.3 m of noise, ' + pct(get(0.3, 0).within_2s) + ' of onsets are alerted within 2 s at zero latency and ' + pct(get(0.3, 1).within_2s) + ' at 1 s: noise makes cells flicker around the threshold, so onsets come early, late or not at all, and it costs more than latency of this size.');
    f.push('With noise the median delay looks close to 0 s at every latency: noisy cells flip between congested and normal all the time, so some flip happens near most true onsets by chance; the share within 2 s is the meaningful measure. A short hold before raising or clearing an alert (debouncing) would remove most of these flips.');
    f.push('Latency also lowers detection against the current positions (F1 ' + fmt(get(0, 0).f1, 2) + ' → ' + fmt(get(0, 2).f1, 2) + ' at 2 s with exact positions): the fog node still sees crowds that have moved on. The realistic UWB model already carries up to 1 s of reading age (see the noise study above).');
    document.getElementById('lat-findings').innerHTML = f.join(' ');
  }

  (async () => {
    try {
      const res = await fetch('/api/noise-study');
      if (!res.ok) throw new Error();
      study = await res.json();
      document.getElementById('noise-badge').textContent = study.rows.length + ' conditions · measured';
      render(study.datasets[0].id);
    } catch (_) {
      document.getElementById('noise-badge').textContent = 'Not run yet';
      document.getElementById('noise-body').innerHTML = '<p class="scenario-results-note">Run <code>scripts/noise_study.py</code> (with numpy, e.g. the venue-sim environment) to produce evaluation/noise_study.json.</p>';
    }
  })();
})();
