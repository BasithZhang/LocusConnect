// Live Operations (organizer control room, Phases 3-4) and the Exhibitor Portal.
// Data: GET /api/companion/data?run=… (scripts/venue_live.py), /api/companion/reports, /api/venue/insights.
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const NS = 'http://www.w3.org/2000/svg';
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const num = (v, d = 0) => v === null || v === undefined || !Number.isFinite(+v) ? '—' : (+v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d });
  const pct = v => v === null || v === undefined || !Number.isFinite(v) ? '—' : Math.round(v * 100) + ' %';
  const mmss = s => !Number.isFinite(s) ? '—' : Math.floor(s / 60) + ':' + String(Math.round(s % 60)).padStart(2, '0');
  const dur = s => !Number.isFinite(s) ? '—' : s < 90 ? Math.round(s) + ' s' : (s / 60).toFixed(1) + ' min';
  const svgEl = (tag, attrs, parent, text) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (text !== undefined) e.textContent = text; if (parent) parent.append(e); return e; };
  const h = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html !== undefined) e.innerHTML = html; return e; };
  const SERIES = ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4'];
  // states (status colours, always with an icon and a label)
  const RISK = [{ k: 'ok', label: 'OK', icon: '●', color: '#0E9488' }, { k: 'watch', label: 'Watch', icon: '◆', color: '#D97706' }, { k: 'act', label: 'Act', icon: '▲', color: '#DC5A40' }, { k: 'critical', label: 'Critical', icon: '■', color: '#9F1D1D' }];

  // ================================================================== Live Operations
  const root = $('ops-root');
  let runs = [], D = null, runId = null, fi = 0, timer = null, playing = false, reports = { reports: [], ratings: {} }, selZone = null;
  const zc = col => D.zone_cols.indexOf(col);

  function risk(zf) {
    // reasons and level: crowd, crowd pressure, heat, sound (+1 when a crowded zone is also hot)
    const why = [];
    let crowd = 0, heat = 0, lvl = 0;
    const cr = zf[zc('crowded_cells')], dn = zf[zc('density')], pr = zf[zc('pressure')], w = zf[zc('wbgt')], db = zf[zc('db')];
    if (cr >= 3 || dn >= 1.5) { crowd = 2; why.push(cr + ' crowded cells'); } else if (cr >= 1 || dn >= 0.8) { crowd = 1; why.push(cr ? cr + ' crowded cell' + (cr > 1 ? 's' : '') : 'dense'); }
    if (w >= 31) { heat = 2; why.push('heat danger'); } else if (w >= 28) { heat = 1; why.push('heat warning'); }
    lvl = Math.max(crowd, heat);
    if (crowd && heat) lvl = Math.min(3, lvl + 1);
    if (db >= 100) { lvl = Math.max(lvl, 1); why.push(Math.round(db) + ' dB'); }
    if (pr >= D.assumptions.pressure_turbulence) { lvl = 3; why.push('crowd pressure ' + pr.toFixed(3)); }
    return { lvl, why };
  }
  const zoneFrame = (j, f = fi) => D.zone_frames[f][j];

  function lineSeries(vals, step = D.frame_s) { return vals.map((v, i) => [i * step, v]).filter(p => p[1] !== null && p[1] !== undefined); }

  function render() {
    if (!D) return;
    const y = window.scrollY;
    root.replaceChildren();
    const t = D.times[fi], g = D.global_frames[fi], F = D.forecast;
    // controls
    const groups = {};
    runs.forEach(r => (groups[r.location] = groups[r.location] || []).push(r));
    const bar = h('div', 'ops-controls');
    bar.innerHTML = '<label><span>Venue run</span><select id="ops-run">' + Object.entries(groups).map(([loc, rs]) => '<optgroup label="' + esc(loc) + '">' + rs.map(r => '<option value="' + esc(r.id) + '"' + (r.id === runId ? ' selected' : '') + '>' + esc(r.behaviour) + ' · ' + num(r.people) + '</option>').join('') + '</optgroup>').join('') + '</select></label>' +
      '<label class="ops-time"><span>Event time <b>' + mmss(t) + '</b> of ' + mmss(D.times.at(-1)) + '</span><input type="range" id="ops-t" min="0" max="' + (D.times.length - 1) + '" value="' + fi + '"></label>' +
      '<button type="button" class="button primary" id="ops-play">' + (playing ? 'Pause' : 'Play 10×') + '</button>' +
      '<div class="ops-moments">' + D.moments.map((m, i) => '<button type="button" data-m="' + i + '">' + mmss(m.t) + ' ' + esc(({ show: 'Show', evacuation: 'Evacuation', peak: 'Most crowded', crowding: 'Crowding starts' })[m.kind] || m.kind) + '</button>').join('') + '</div>';
    bar.append(LocusNoise.create({ id: 'ops-noise', on: false, enabled: false, reason: "This replay's live view was computed from exact positions only (scripts/venue_live.py), so there is no UWB track to switch to." }).el);
    root.append(bar);
    bar.querySelector('#ops-run').addEventListener('change', e => load(e.target.value));
    bar.querySelector('#ops-t').addEventListener('input', e => { play(false); fi = +e.target.value; render(); });
    bar.querySelector('#ops-play').addEventListener('click', () => play(!playing));
    bar.querySelectorAll('[data-m]').forEach(b => b.addEventListener('click', () => { play(false); fi = Math.round(D.moments[+b.dataset.m].t / D.frame_s); render(); }));

    // tiles
    const levels = D.zones.map((z, j) => risk(zoneFrame(j)));
    const worst = Math.max(0, ...levels.map(r => r.lvl));
    const hot = D.zones.map((z, j) => ({ z, w: zoneFrame(j)[zc('wbgt')], db: zoneFrame(j)[zc('db')] }));
    const hottest = hot.sort((a, b) => b.w - a.w)[0], loudest = [...hot].sort((a, b) => b.db - a.db)[0];
    const fc = F && F.crowded_cells[fi];
    const helps = reports.reports.filter(r => r.kind === 'help').length;
    const tiles = h('div', 'ins-tiles');
    tiles.innerHTML = [
      ['Overall', '<span class="ops-state" style="--c:' + RISK[worst].color + '">' + RISK[worst].icon + ' ' + RISK[worst].label + '</span>', levels.filter(r => r.lvl >= 2).length + ' zones at Act or above'],
      ['On site', num(g[0]), num(g[1]) + ' crowded 1 m cells now'],
      ['Forecast in ' + Math.round((F ? F.horizon_s : 0) / 60) + ' min', fc === null || fc === undefined ? '—' : num(fc), F ? 'crowded cells · ' + ({ plan: 'from the pre-event plan', trend: 'from the recent trend', persistence: 'assumes no change' })[F.method] : 'no forecast'],
      ['Crowd pressure, max', num(g[2], 3) + ' <small>/s²</small>', 'turbulence risk above ' + D.assumptions.pressure_turbulence],
      ['Hottest zone', hottest ? num(hottest.w, 1) + ' °C' : '—', hottest ? esc(hottest.z.name) + ' · WBGT ' + esc(bandOf(hottest.w)) : ''],
      ['Loudest zone', loudest ? Math.round(loudest.db) + ' dB' : '—', loudest ? esc(loudest.z.name) + ' · WHO limit 100 dB (15 min)' : ''],
      ['From the app', num(reports.reports.filter(r => ['help', 'issue', 'rating'].includes(r.kind)).length), helps + ' help call' + (helps === 1 ? '' : 's') + ' · ' + reports.reports.filter(r => r.kind === 'order').length + ' orders ahead'],
    ].map(x => '<div class="ins-tile"><span>' + x[0] + '</span><strong>' + x[1] + '</strong><small>' + x[2] + '</small></div>').join('');
    root.append(tiles);

    // risk map + zone detail
    const mp = panel('Risk map', 'Each zone by its combined state: crowd density, crowd pressure, heat and sound. Red squares: 1 m cells with 4+ people. Pins: environmental sensors.');
    const split = h('div', 'ins-split');
    mp.append(split);
    const left = h('div'), right = h('div');
    split.append(left, right);
    drawRiskMap(left, levels);
    zoneDetail(right, levels);

    // zone table
    const zt = panel('Zones now', 'Model values; the sensor column is what the organizer actually sees (an inverse-distance mix of the nearest sensors).');
    const order = D.zones.map((z, j) => j).sort((a, b) => levels[b].lvl - levels[a].lvl || zoneFrame(b)[0] - zoneFrame(a)[0]);
    const est = D.zone_estimate_frames[fi];
    const tw = h('div', 'table-scroll');
    tw.innerHTML = '<table class="ins-table"><thead><tr><th>Zone</th><th>State</th><th>Why</th><th>People</th><th>Forecast in ' + Math.round((F ? F.horizon_s : 0) / 60) + ' min</th><th>Crowded cells</th><th>Pressure (/s²)</th><th>WBGT (sensor)</th><th>Sound dB (sensor)</th><th>CO₂ ppm</th><th>PM2.5 µg/m³</th></tr></thead><tbody>' +
      order.map(j => {
        const z = D.zones[j], f = zoneFrame(j), r = levels[j], e = est[j] || [], fz = F && F.zone_people[j] ? F.zone_people[j][fi] : null;
        return '<tr data-z="' + j + '"' + (selZone === j ? ' class="is-sel"' : '') + '><td>' + esc(z.name) + '</td><td><span class="ops-state" style="--c:' + RISK[r.lvl].color + '">' + RISK[r.lvl].icon + ' ' + RISK[r.lvl].label + '</span></td><td>' + esc(r.why.join(', ') || '—') + '</td><td>' + num(f[0]) + '</td><td>' + (fz === null || fz === undefined ? '—' : num(fz)) + '</td><td>' + num(f[2]) + '</td><td>' + num(f[3], 3) + '</td><td>' + num(f[4], 1) + ' <small>(' + num(e[0], 1) + ')</small></td><td>' + num(f[5]) + ' <small>(' + num(e[1]) + ')</small></td><td>' + num(f[6]) + '</td><td>' + num(f[7], 1) + '</td></tr>';
      }).join('') + '</tbody></table>';
    tw.querySelectorAll('tr[data-z]').forEach(tr => tr.addEventListener('click', () => { selZone = +tr.dataset.z; render(); }));
    zt.append(tw);

    // charts: forecast and pressure
    const ch = panel('Forecast and crowd pressure', 'Forecast: what the fog node expected ' + Math.round((F ? F.horizon_s : 0) / 60) + ' min earlier, drawn at the time it was for. Crowd pressure = density × variance over 10 s of the local walking velocity.');
    const two = h('div', 'ins-two');
    ch.append(two);
    const marks = [{ x: t, label: 'now' }].concat(D.moments.map(m => ({ x: m.t, label: ({ show: 'show', evacuation: 'evacuation', peak: 'most crowded', crowding: 'crowding' })[m.kind] || m.kind })));
    if (window.LCCharts) {
      const actual = lineSeries(D.global_frames.map(r => r[1]));
      const shift = F ? F.horizon_s : 0;
      const fcs = F ? F.crowded_cells.map((v, i) => [i * D.frame_s + shift, v]).filter(p => p[1] !== null && p[0] <= D.times.at(-1)) : [];
      LCCharts.lineChart(two, { title: 'Crowded 1 m cells: actual and forecast', sub: F ? 'forecast method: ' + F.method + (F.plan ? ' (plan = ' + F.plan.people + '-person simulation)' : '') : '', yLabel: 'cells', series: [{ name: 'Actual', color: SERIES[0], pts: actual }, { name: 'Forecast', color: SERIES[1], pts: fcs }], markers: marks });
      LCCharts.lineChart(two, { title: 'Highest crowd pressure', sub: 'any 2 m cell with 12+ people (3 /m²)', yLabel: '/s²', series: [{ name: 'Max pressure', color: SERIES[0], pts: lineSeries(D.global_frames.map(r => r[2])) }], markers: marks.concat([]), yFmt: v => v.toFixed(3) });
    }
    if (F) {
      const c = F.check, rows = Object.keys(c.crowded_cells_mae);
      ch.append(h('div', 'table-scroll', '<table class="ins-table"><thead><tr><th>Forecast method (' + Math.round(F.horizon_s / 60) + ' min ahead)</th><th>Error: crowded cells</th><th>Error: people per zone</th></tr></thead><tbody>' +
        rows.map(m => '<tr' + (m === F.method ? ' class="is-sel"' : '') + '><td>' + esc(({ persistence: 'Persistence: no change', trend: 'Recent trend (last 2 min)', plan: 'Pre-event plan × live level' })[m]) + (m === F.method ? ' · used' : '') + '</td><td>' + num(c.crowded_cells_mae[m], 1) + '</td><td>' + num(c.zone_people_mae[m], 1) + '</td></tr>').join('') + '</tbody></table>'));
      ch.append(h('p', 'ins-note', 'Mean absolute error over the run. ' + (F.plan ? 'The plan is the same layout and behaviour simulated with ' + num(F.plan.people) + ' people before the event; the live level rescales it.' : 'No pre-event simulation of this layout at another crowd size exists, so only persistence and trend are available. Simulating the plan first (Venue page, custom crowd size) enables the plan forecast.')));
    }

    // sensors
    const sp = panel('Environmental sensors', D.sensors.length + ' units, one per stage, stall row and gate zone, reporting every ' + D.frame_s + ' s through the fog node. Each zone is estimated from the nearest units.');
    const sf = D.sensor_frames[fi];
    const sc = D.sensor_check;
    sp.append(h('div', 'table-scroll', '<table class="ins-table"><thead><tr><th>Sensor</th><th>Placed at</th><th>WBGT °C</th><th>Sound dB</th><th>CO₂ ppm</th><th>PM2.5 µg/m³</th></tr></thead><tbody>' +
      D.sensors.map((s, i) => '<tr><td>' + s.id + '</td><td>' + esc((D.zones.find(z => z.id === s.zone) || {}).name || s.zone) + '</td><td>' + num(sf[i][0], 1) + '</td><td>' + num(sf[i][1]) + '</td><td>' + num(sf[i][2]) + '</td><td>' + num(sf[i][3], 1) + '</td></tr>').join('') + '</tbody></table>'));
    sp.append(h('h3', 'ins-h3', 'Do the sensors read correctly through the fog node? (roadmap gate 3)'));
    sp.append(h('div', 'table-scroll', '<table class="ins-table"><thead><tr><th>Quantity</th><th>Error at the sensor</th><th>Error of the zone estimate</th><th>Alert level</th></tr></thead><tbody>' +
      [['wbgt', 'WBGT', '°C', '28 / 31 °C'], ['db', 'Sound', 'dB', '100 dB'], ['co2', 'CO₂', 'ppm', '1000 ppm'], ['pm25', 'PM2.5', 'µg/m³', '35 µg/m³']].map(([k, l, u, lim]) => '<tr><td>' + l + '</td><td>' + num(sc.at_sensor_mae[k], 2) + ' ' + u + '</td><td>' + num(sc.zone_estimate_mae[k], 2) + ' ' + u + '</td><td>' + lim + '</td></tr>').join('') + '</tbody></table>'));
    sp.append(h('p', 'ins-note', 'At the sensor the error is only the instrument noise. Zones without their own sensor take it from units up to 100 m away, which misses local differences: sound near the stage and heat in dense spots. Put a unit wherever an alert level matters (stage front, food court, tents).'));
    sp.append(h('p', 'ins-note', 'Model assumptions: air ' + D.assumptions.air_c + ' °C, humidity ' + Math.round(D.assumptions.rh * 100) + ' % (WBGT in sun ' + D.assumptions.wbgt_sun + ' °C, Bureau of Meteorology approximation), shade −' + D.assumptions.shade_c + ' °C near buildings, up to +' + D.assumptions.crowd_heat_c + ' °C in dense crowds; stage ' + D.assumptions.show_db_at_10m + ' dB at 10 m during the show; outdoor CO₂ ' + D.assumptions.co2_outdoor + ' ppm; PM2.5 background ' + D.assumptions.pm_background + ' µg/m³ plus food stalls. Simulated values, not measurements.'));

    // reports
    const rp = panel('Reports from the Crowd Companion app', 'Located help calls, issues and ratings, newest first. Send some from the Crowd Companion page.');
    const shown = reports.reports.filter(x => x.kind === 'help' || x.kind === 'issue' || x.kind === 'rating');
    rp.append(h('ul', 'cc-feed ops-feed', shown.length ? shown.slice(0, 40).map(x => {
      const z = zoneAt(x.x, x.y), b = D.booths.find(bb => bb.id === x.booth);
      const what = x.kind === 'help' ? '<b class="k-help">Help requested</b>' : x.kind === 'rating' ? '<b class="k-rate">' + x.stars + '★</b> ' + esc(b ? b.name : x.booth) : '<b class="k-issue">' + esc(x.topic) + '</b>' + (x.text ? ': ' + esc(x.text) : '');
      return '<li><time>' + mmss(x.t) + '</time><div>' + what + '<small>' + esc(x.visitor) + ' · ' + esc(z ? z.name : '') + '</small></div></li>';
    }).join('') : '<li class="cc-note">No reports yet.</li>'));

    // exhibitor portal links
    if (D.booths.length) {
      const ep = panel('Exhibitor portal', 'Each exhibitor gets a link to their own booth report (their numbers and the venue average only).');
      const sel = h('div', 'ops-portal', '<select id="ops-booth">' + D.booths.map(b => '<option value="' + esc(b.id) + '">' + esc(b.name) + '</option>').join('') + '</select><a class="button primary" id="ops-portal-go" href="#">Open portal</a>');
      ep.append(sel);
      const go = () => { sel.querySelector('#ops-portal-go').href = '#portal?run=' + encodeURIComponent(runId) + '&booth=' + encodeURIComponent(sel.querySelector('#ops-booth').value); };
      sel.querySelector('#ops-booth').addEventListener('change', go); go();
    }
    window.scrollTo({ top: y, behavior: 'instant' });
  }
  const bandOf = w => (D.assumptions.wbgt_bands.find(b => w < b[0]) || [0, 'danger'])[1];
  function inRing(x, y, r) { let c = false; for (let i = 0, j = r.length - 1; i < r.length; j = i++) { const [xi, yi] = r[i], [xj, yj] = r[j]; if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) c = !c; } return c; }
  function zoneAt(x, y) { return [...D.zones].sort((a, b) => a.area_m2 - b.area_m2).find(z => z.rings.some(r => inRing(x, y, r.outer) && !(r.holes || []).some(hh => inRing(x, y, hh)))); }
  function panel(title, sub) {
    const p = h('section', 'panel ins-panel');
    p.innerHTML = '<div class="panel-header"><div><h2>' + esc(title) + '</h2><p>' + esc(sub) + '</p></div></div>';
    const b = h('div', 'ins-body'); p.append(b); root.append(p); return b;
  }
  function ringD(r) { return 'M' + r.map(q => q[0].toFixed(1) + ' ' + (-q[1]).toFixed(1)).join('L') + 'Z'; }
  function drawRiskMap(host, levels) {
    const pts = D.geometry.layout.flatMap(e => e.rings.flatMap(r => r.outer)).concat(D.zones.flatMap(z => z.rings.flatMap(r => r.outer)));
    const b = D.geometry.bounds, x0 = Math.max(b[0], Math.min(...pts.map(p => p[0])) - 6), x1 = Math.min(b[2], Math.max(...pts.map(p => p[0])) + 6), y0 = Math.max(b[1], Math.min(...pts.map(p => p[1])) - 6), y1 = Math.min(b[3], Math.max(...pts.map(p => p[1])) + 6);
    const wrap = h('div', 'ins-map-wrap');
    const svg = svgEl('svg', { viewBox: [x0, -y1, x1 - x0, y1 - y0].map(v => v.toFixed(1)).join(' '), class: 'ins-map', role: 'img', 'aria-label': 'Risk map' });
    wrap.append(svg);
    for (const bd of D.geometry.buildings || []) svgEl('path', { d: ringD(bd.outer), class: 'm-building' }, svg);
    svgEl('path', { d: D.geometry.walkable.map(r => ringD(r.outer) + (r.holes || []).map(ringD).join('')).join(''), class: 'm-walk', 'fill-rule': 'evenodd' }, svg);
    const fs = Math.max(1.6, (x1 - x0) / 85);
    D.zones.forEach((z, j) => {
      const r = levels[j];
      const p = svgEl('path', { d: z.rings.map(rr => ringD(rr.outer) + (rr.holes || []).map(ringD).join('')).join(''), fill: RISK[r.lvl].color, 'fill-opacity': [0.06, 0.2, 0.3, 0.45][r.lvl], stroke: RISK[r.lvl].color, 'stroke-width': selZone === j ? 0.8 : 0.25, 'fill-rule': 'evenodd', class: 'ops-zone', tabindex: 0, role: 'button', 'aria-label': z.name + ': ' + RISK[r.lvl].label });
      svgEl('title', {}, p, z.name + ': ' + RISK[r.lvl].label + (r.why.length ? ' (' + r.why.join(', ') + ')' : ''));
      p.addEventListener('click', () => { selZone = j; render(); });
      if (r.lvl >= 1) svgEl('text', { x: z.c[0], y: -z.c[1], 'text-anchor': 'middle', class: 'm-label', 'font-size': (fs * 1.1).toFixed(2) }, svg, RISK[r.lvl].icon + ' ' + RISK[r.lvl].label);
    });
    for (const e of D.geometry.layout) if (e.type !== 'booth' || true) svgEl('path', { d: e.rings.map(rr => ringD(rr.outer)).join(''), class: e.type === 'booth' ? 'ops-booth' : 'm-' + e.type + (e.part === 'audience' ? '-aud' : '') }, svg);
    const cells = D.cell_frames[fi] || [];
    for (let i = 0; i < cells.length; i += 3) if (cells[i + 2] >= 4) svgEl('rect', { x: cells[i], y: -(cells[i + 1] + 1), width: 1, height: 1, fill: '#9F1D1D', 'fill-opacity': Math.min(0.9, 0.3 + cells[i + 2] / 12) }, svg);
    D.sensors.forEach((s, i) => { svgEl('circle', { cx: s.x, cy: -s.y, r: fs * 0.55, class: 'ops-sensor' }, svg); svgEl('text', { x: s.x + fs * 0.8, y: -s.y + fs * 0.35, class: 'm-label', 'font-size': (fs * 0.8).toFixed(2) }, svg, s.id); });
    host.append(wrap);
    host.append(h('div', 'ins-ramp', RISK.map(r => '<span class="ops-state" style="--c:' + r.color + '">' + r.icon + ' ' + r.label + '</span>').join('') + '<span>■ 1 m cell with 4+ people</span><span>● sensor</span>'));
  }
  function zoneDetail(host, levels) {
    if (selZone === null) selZone = levels.map((r, j) => [r.lvl, D.zone_frames[fi][j][0], j]).sort((a, b) => b[0] - a[0] || b[1] - a[1])[0][2];
    const j = selZone, z = D.zones[j], f = zoneFrame(j), r = levels[j], F = D.forecast;
    const advice = [];
    if (f[zc('pressure')] >= D.assumptions.pressure_turbulence) advice.push('Crowd pressure above the turbulence level: stop inflow to this zone now and open space around it.');
    if (f[zc('crowded_cells')] >= 3) advice.push('Send stewards; hold arrivals at the nearest gate; push "calm route" tips to app users heading here.');
    else if (f[zc('crowded_cells')] >= 1) advice.push('Watch: steward in view, tips to app users heading here.');
    if (f[zc('wbgt')] >= 31) advice.push('Heat danger: open water points and shade, announce breaks, medics on standby.');
    else if (f[zc('wbgt')] >= 28) advice.push('Heat warning: water and shade signage.');
    if (f[zc('db')] >= 100) advice.push('Sound above 100 dB: ask front-of-house to lower the level; offer ear plugs.');
    if (!advice.length) advice.push('No action needed.');
    host.append(h('div', 'ins-detail', '<h3>' + esc(z.name) + ' <span class="ops-state" style="--c:' + RISK[r.lvl].color + '">' + RISK[r.lvl].icon + ' ' + RISK[r.lvl].label + '</span></h3>' +
      '<dl class="ins-dl"><div><dt>People</dt><dd>' + num(f[0]) + ' (' + num(f[1], 2) + ' /m² over ' + num(z.area_m2) + ' m²)</dd></div><div><dt>Crowded 1 m cells</dt><dd>' + num(f[2]) + '</dd></div>' +
      '<div><dt>Forecast in ' + Math.round((F ? F.horizon_s : 0) / 60) + ' min</dt><dd>' + (F && F.zone_people[j] && F.zone_people[j][fi] !== null ? num(F.zone_people[j][fi]) + ' people' : '—') + '</dd></div>' +
      '<div><dt>Crowd pressure</dt><dd>' + num(f[3], 3) + ' /s²</dd></div><div><dt>Heat (WBGT)</dt><dd>' + num(f[4], 1) + ' °C · ' + esc(bandOf(f[4])) + '</dd></div><div><dt>Sound</dt><dd>' + num(f[5]) + ' dB</dd></div><div><dt>CO₂ · PM2.5</dt><dd>' + num(f[6]) + ' ppm · ' + num(f[7], 1) + ' µg/m³</dd></div></dl>' +
      '<h4 class="ins-h3">Suggested action</h4><ul class="ops-advice">' + advice.map(a => '<li>' + esc(a) + '</li>').join('') + '</ul>'));
    if (window.LCCharts) LCCharts.lineChart(host.lastChild, { title: 'People in ' + z.name, sub: 'every ' + D.frame_s + ' s', yLabel: 'people', series: [{ name: 'People', color: SERIES[0], pts: D.zone_frames.map((zf, i) => [i * D.frame_s, zf[j][0]]) }], markers: [{ x: D.times[fi], label: 'now' }] });
  }
  function play(on) {
    playing = on; clearInterval(timer);
    if (on) timer = setInterval(() => { if (fi >= D.times.length - 1) { play(false); render(); return; } fi++; render(); }, D.frame_s * 100);
    const b = $('ops-play'); if (b) b.textContent = on ? 'Pause' : 'Play 10×';
  }
  async function loadReports() { try { reports = await (await fetch('/api/companion/reports?run=' + encodeURIComponent(runId))).json(); } catch (_) { /* keep */ } }
  async function load(id) {
    play(false); runId = id; selZone = null;
    try { localStorage.setItem('ops.run', id); } catch (_) { /* private */ }
    const res = await fetch('/api/companion/data?run=' + encodeURIComponent(id));
    if (!res.ok) { root.innerHTML = '<p class="ins-empty">No live data for this run. Reload the page to pick another run, or compute it with scripts/venue_live.py.</p>'; return; }
    D = await res.json();
    await loadReports();
    const peak = D.moments.find(m => m.kind === 'peak');
    fi = peak ? Math.round(peak.t / D.frame_s) : Math.round(D.times.length / 2);
    render();
  }
  let started = false;
  async function startOps() {
    if (location.hash.split('?')[0] !== '#operations' || started || !root) return;
    started = true;
    LocusParts.needData(document.getElementById('page-operations'), 'live_runs', 'live data');
    try { const r = await fetch('/api/companion/runs'); runs = r.ok ? await r.json() : null; } catch (_) { runs = null; }
    if (runs === null) { (typeof root !== 'undefined' && root ? root : page.querySelector('#cc-root')).innerHTML = '<p class="ins-empty">The dashboard server is older than this page. Close it and run start_windows.bat again.</p>'; started = false; return; }
    if (!runs.length) { root.innerHTML = '<p class="ins-empty">No live data yet. Run scripts/venue_live.py.</p>'; started = false; return; }
    let saved = null; try { saved = localStorage.getItem('ops.run'); } catch (_) { /* private */ }
    load((runs.find(r => r.id === saved) || runs.find(r => r.id === 'nycu_full_event') || runs[0]).id);
    setInterval(async () => { if (location.hash.startsWith('#operations') && !playing) { const n = reports.reports.length; await loadReports(); if (reports.reports.length !== n) render(); } }, 5000);
  }

  // ================================================================== Exhibitor portal
  const proot = $('portal-root');
  let portalPref = 'truth';                 // kept here when localStorage is blocked; the key is shared with Crowd Insights
  const portalSrc = () => { try { return localStorage.getItem('ins.src') || portalPref; } catch (_) { return portalPref; } };
  const setPortalSrc = v => { portalPref = v; try { localStorage.setItem('ins.src', v); } catch (_) { /* session only */ } };
  async function startPortal() {
    if (location.hash.split('?')[0] !== '#portal' || !proot) return;
    LocusParts.needData(document.getElementById('page-portal'), 'insight_runs', 'insights');
    const q = new URLSearchParams(location.hash.split('?')[1] || ''), run = q.get('run'), booth = q.get('booth');
    if (!run || !booth) { proot.innerHTML = '<p class="ins-empty">Open the portal from Crowd Insights or Live Operations (a link per booth).</p>'; return; }
    proot.innerHTML = '<p class="ins-empty">Loading…</p>';
    try {
      const [ins, rep, live] = await Promise.all([
        fetch('/api/venue/insights?run=' + encodeURIComponent(run)).then(r => r.ok ? r.json() : Promise.reject(new Error('No insights for this run.'))),
        fetch('/api/companion/reports?run=' + encodeURIComponent(run)).then(r => r.json()).catch(() => ({ ratings: {} })),
        fetch('/api/companion/data?run=' + encodeURIComponent(run)).then(r => r.ok ? r.json() : null).catch(() => null)]);
      let S = ins.sources[portalSrc()] || ins.sources.truth, b = S.booths.find(x => x.id === booth);
      if (!b && S !== ins.sources.truth) { S = ins.sources.truth; b = S.booths.find(x => x.id === booth); }
      if (!b) throw new Error('Unknown booth. Open the portal from a booth link in Crowd Insights or Live Operations.');
      const uwb = S === ins.sources.uwb;
      const cat = live ? live.booths.find(x => x.id === booth) : null;
      const med = k => { const a = S.booths.map(x => x[k]).filter(Number.isFinite).sort((x, y) => x - y); return a.length ? a[Math.floor(a.length / 2)] : null; };
      const rt = rep.ratings && rep.ratings[booth];
      const cmp = (v, m, fmt = x => num(x)) => fmt(v) + ' <small>venue median ' + fmt(m) + '</small>';
      proot.replaceChildren();
      const hd = h('div', 'portal-head', '<div><span class="eyebrow">' + esc(ins.location || '') + ' · ' + esc(ins.behaviour || '') + '</span><h2>' + esc(cat ? cat.name : b.name) + '</h2><p>' + esc(cat ? cat.description : '') + '</p></div><span class="ins-tier ins-tier-' + b.tier + '">' + esc(b.tier) + ' spot</span>');
      hd.append(LocusNoise.create({ id: 'portal-noise', on: uwb, enabled: !!ins.sources.uwb, reason: "This run's insights were computed from exact positions only.",
        onChange: on => { setPortalSrc(on ? 'uwb' : 'truth'); startPortal(); return true; } }).el);
      proot.append(hd);
      const tiles = h('div', 'ins-tiles');
      tiles.innerHTML = [
        ['Passers-by', cmp(b.passers, med('passers')), 'came within 3 m'],
        ['Visitors', cmp(b.visitors, med('visitors')), 'stayed 10 s or more'],
        ['Engaged', cmp(b.engaged, med('engaged')), 'stayed 60 s or more'],
        ['Engagement rate', cmp(b.engagement_rate, med('engagement_rate'), pct), 'engaged ÷ passers-by'],
        ['Median visit', cmp(b.dwell_median, med('dwell_median'), dur), ''],
        ['Rank', b.rank + ' of ' + S.booths.length, 'by visitors'],
        ['App rating', rt ? rt.mean.toFixed(1) + ' ★' : '—', rt ? rt.n + ' rating' + (rt.n > 1 ? 's' : '') : 'no ratings yet'],
      ].map(x => '<div class="ins-tile"><span>' + x[0] + '</span><strong>' + x[1] + '</strong><small>' + x[2] + '</small></div>').join('');
      proot.append(tiles);
      const A = (rep.actions && rep.actions[booth]) || { view: 0, save: 0, queue: 0, order: 0, redeem: 0 };
      const all = Object.values(rep.actions || {}), avgA = k => all.length ? all.reduce((a, x) => a + x[k], 0) / Math.max(1, S.booths.length) : 0;
      const app = h('section', 'panel ins-panel', '<div class="panel-header"><div><h2>From the Crowd Companion app</h2><p>What visitors did with your booth in the app (pop-up cards as they walk past, saves, virtual queue, orders, offers).</p></div></div>');
      const ab = h('div', 'ins-body'); app.append(ab); proot.append(app);
      const at = h('div', 'ins-tiles');
      at.innerHTML = [['Card opened', 'view'], ['Saved (booth or offer)', 'save'], ['Joined the virtual queue', 'queue'], ['Orders ahead', 'order'], ['Offers redeemed', 'redeem']].map(([l, k]) => '<div class="ins-tile"><span>' + l + '</span><strong>' + num(A[k]) + ' <small>venue average ' + num(avgA(k), 1) + '</small></strong><small></small></div>').join('');
      ab.append(at);
      ab.append(h('p', 'ins-note', A.view ? 'Offer redemption rate: ' + pct(A.redeem / Math.max(1, A.save)) + ' of saves. These are the actions sent from the app in this session; a real event would have one per visitor who uses it.' : 'No app activity for this booth yet. Walk past it in the Crowd Companion and open its card.'));
      const body = h('section', 'panel ins-panel', '<div class="panel-header"><div><h2>Through the event</h2><p>People within 3 m of your booth, per minute.</p></div></div>');
      const bb = h('div', 'ins-body'); body.append(bb); proot.append(body);
      const avg = S.booths[0].occ_min.map((_, i) => S.booths.reduce((s, x) => s + x.occ_min[i], 0) / S.booths.length);
      if (window.LCCharts) LCCharts.lineChart(bb, { title: 'Your booth and the venue average', sub: 'average people within 3 m', yLabel: 'people', series: [{ name: 'Your booth', color: SERIES[0], pts: b.occ_min.map((v, i) => [i * 60 + 30, v]) }, { name: 'Venue average', color: SERIES[1], pts: avg.map((v, i) => [i * 60 + 30, v]) }], markers: ins.moments.filter(m => m.kind === 'show' || m.kind === 'evacuation').map(m => ({ x: m.t, label: m.kind })) });
      const J = S.journeys || {}, nx = (J.next || {})[b.name] || [], pv = (J.prev || {})[b.name] || [];
      const real = n => { const id = 'booth_' + String(n).split(' ').pop(), c = live && live.booths.find(x => x.id === id); return c ? c.name : n; };
      const tips = [];
      if (b.engagement_rate !== null && med('engagement_rate') !== null && b.engagement_rate < med('engagement_rate')) tips.push('Many people pass but few stay: a visible offer or demo at the front can turn passers-by into visitors.');
      if (b.tier === 'low') tips.push('Your spot gets little passing traffic; app listings ("Near me", "For you") and stage-time announcements bring people over.');
      const sh = b.show && b.show[0];
      if (sh && sh.change !== null && sh.change < -0.3) tips.push('Your booth empties while the show runs (' + Math.round(sh.change * 100) + ' %): time promotions before and after the show.');
      if (sh && sh.change !== null && sh.change > 0.3) tips.push('Your booth fills up during the show (+' + Math.round(sh.change * 100) + ' %): staff up then.');
      if (!tips.length) tips.push('Your booth performs around the venue average.');
      bb.append(h('div', 'ins-two', '<div><h3 class="ins-h3">Visitors came from</h3><ol>' + (pv.map(x => '<li>' + esc(real(x.booth)) + ' (' + x.n + ' people)</li>').join('') || '<li>—</li>') + '</ol><h3 class="ins-h3">and went next to</h3><ol>' + (nx.map(x => '<li>' + esc(real(x.booth)) + ' (' + x.n + ' people)</li>').join('') || '<li>—</li>') + '</ol></div><div><h3 class="ins-h3">Suggestions</h3><ul class="ops-advice">' + tips.map(t => '<li>' + esc(t) + '</li>').join('') + '</ul></div>'));
      bb.append(h('p', 'ins-note', (uwb ? 'Counts from simulated UWB fixes (with positioning error). ' : 'Counts from exact simulated positions. ') + 'Other booths\' figures are shown only as the venue median. Visitor identities are never shared.'));
    } catch (err) { proot.innerHTML = '<p class="ins-empty">' + esc(err.message) + '</p>'; }
  }

  const route = () => { startOps(); startPortal(); };
  window.addEventListener('hashchange', route);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', route); else route();
})();
