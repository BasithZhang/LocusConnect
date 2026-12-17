// Venue Simulation page: a venue-sim run (planned layout + simulated crowd) processed by the fog node.
// The browser only draws what /ws/venue sends; zone counts, densities and alerts come from backend/venue.py.
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const NS = 'http://www.w3.org/2000/svg';
  const LEVELS = [0.05, 0.25, 0.5, 1, 2, 4];
  const FILLS = ['#FFFFFF', '#FFF3C4', '#FED976', '#FD8D3C', '#E31A1C', '#A50F15', '#5C0010'];
  const COV = ['good', 'fair', 'poor', 'none'];
  let map = null, mapRun = null, state = null, socket = null, retry = 1000, dragging = false, received = 0;
  let X0 = 0, Y1 = 0, zoneEls = [], dotsUwb, dotsTruth, covPaths = [];
  const listeners = [];                        // venue-analysis.js: every accepted state
  let mode = 'run', plan = null, gX = null, selected = null, cellPaths = [], orgEls = {}, orgById = {};
  const zname = id => { const z = map && map.zones.find(q => q.id === id); return z ? (z.name || id) : id; };
  const zesc = t => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);

  const fmt = (v, d = 2) => (v === null || v === undefined || !Number.isFinite(v)) ? '—' : v.toFixed(d);
  const clock = t => { const s = Math.max(0, Math.round(t)); return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0'); };
  const fill = d => { let i = 0; while (i < LEVELS.length && d >= LEVELS[i]) i++; return FILLS[i]; };
  const el = (tag, attrs, parent) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (parent) parent.append(e); return e; };
  const P = (x, y) => (x - X0).toFixed(2) + ' ' + (Y1 - y).toFixed(2);            // local metres -> SVG (y down)
  const ringPath = polys => polys.map(p => [p.outer, ...p.holes].map(r => 'M' + r.map(([x, y]) => P(x, y)).join('L') + 'Z').join('')).join('');
  const visible = () => !$('page-venue').hidden;
  // Live demo recordings (run id "rec-<name>") are organizer only: the organizer token (dist/demo.js) goes with the
  // requests that can reach one. The organizer's own computer needs none.
  const tok = u => (window.LocusDemo && window.LocusDemo.withToken ? window.LocusDemo.withToken(u) : u);
  const isRec = id => typeof id === 'string' && id.startsWith('rec-');
  function mapSub() {
    if (!map) return '';
    const rec = map.meta.recording;
    if (rec) return 'Live demo recording · ' + (rec.mode === 'realtime' ? 'Real-time · measured positions only' : 'Simulation · ' + map.meta.people + ' people') +
      ' · ' + map.zones.length + ' areas · local metres';
    return map.meta.people.toLocaleString() + ' simulated people · ' + map.zones.length + ' named areas · ' + map.anchors.length + ' UWB anchors · local metres';
  }

  const noise = LocusNoise.create({ id: 'venue-noise', on: true, enabled: false, reason: 'Load a venue run first.', onChange: on => setNoise(on) });
  $('venue-noise-host').append(noise.el);
  async function control(action, extra = {}) {
    try {
      const res = await fetch(tok('/api/venue/control'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action, ...extra }) });
      const body = await res.json();
      if (!res.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'Request rejected.');
      accept(body); return true;
    } catch (err) { $('venue-threshold-feedback').textContent = err.message; return false; }
  }

  async function loadMap() {
    const res = await fetch(tok('/api/venue/map'));
    if (!res.ok) throw new Error('No venue run exported.');
    map = await res.json(); mapRun = map.run;
    const [x0, y0, x1, y1] = map.bounds; X0 = x0; Y1 = y1;
    const svg = $('venue-map'); svg.replaceChildren();
    svg.setAttribute('viewBox', '0 0 ' + (x1 - x0).toFixed(1) + ' ' + (y1 - y0).toFixed(1));
    const g = name => el('g', { class: 'layer-' + name }, svg);
    const gM = g('basemap'), gB = g('buildings'), gW = g('walkable'), gZ = g('zones'), gCl = g('cells'), gC = g('coverage'); gX = g('example');
    cellPaths = ['c1', 'c2', 'c3', 'c4', 'miss'].map(c => el('path', { class: 'cell-' + c, d: '' }, gCl)); const gL = g('layout'), gA = g('anchors'), gU = g('uwb'), gT = g('truth'), gN = g('labels');
    for (const b of map.buildings) el('path', { d: ringPath([b]), class: 'building' }, gB);
    el('path', { d: ringPath(map.walkable), class: 'walkable', 'fill-rule': 'evenodd' }, gW);
    // grid mode: the real cell grid (lines every cell_m metres, aligned to the cells the fog node counts), walkable area only
    const defs = el('defs', {}, svg);
    const pat = el('pattern', { id: 'venue-cell-grid', patternUnits: 'userSpaceOnUse', width: 1, height: 1 }, defs);
    el('path', { d: 'M1 0H0V1', class: 'cell-grid-line' }, pat);
    el('path', { d: ringPath(map.walkable), class: 'cell-grid', fill: 'url(#venue-cell-grid)', 'fill-rule': 'evenodd' }, gW);
    zoneEls = map.zones.map(z => {
      const p = el('path', { d: ringPath(z.rings), class: 'zone', fill: '#FFFFFF', 'fill-rule': 'evenodd' }, gZ);
      const t = el('title', {}, p); t.textContent = (z.name || z.id) + (z.local ? ' (' + z.local + ')' : '') + ' · ' + z.area_m2 + ' m² · code ' + z.id;
      p.dataset.zone = z.id; p.addEventListener('click', () => selectZone(z.id));
      return p;
    });
    covPaths = COV.map(c => el('path', { class: 'cov-' + c, d: '' }, gC));
    svg.insertBefore(gCl, gN);                      // cells above the dots, so a red cell is never hidden by its crowd
    // organizer zones (stage, stalls, gates, numbered blocks): outlined and named, above the cells
    const gO = el('g', { class: 'layer-org' }, svg); svg.insertBefore(gO, gN);
    orgEls = {}; orgById = {};
    for (const z of map.org_zones || []) {
      orgById[z.id] = z;
      const p = el('path', { d: ringPath(z.rings), class: 'org-zone org-' + z.kind, 'fill-rule': 'evenodd' }, gO);
      el('title', {}, p).textContent = z.name + ' · ' + z.area_m2 + ' m²';
      // label at the middle of the largest ring's vertices (good enough for blocks, rows and gates)
      const ring = z.rings.reduce((a, r) => (r.outer.length > a.outer.length ? r : a), z.rings[0]).outer;
      const cx = ring.reduce((s, q) => s + q[0], 0) / ring.length, cy = ring.reduce((s, q) => s + q[1], 0) / ring.length;
      const [sx, sy] = P(cx, cy).split(' ').map(Number);
      const t = el('text', { x: sx, y: sy, class: 'org-label', 'text-anchor': 'middle' }, gO);
      t.textContent = z.name;
      orgEls[z.id] = { p, t, name: z.name };
    }
    for (const f of map.layout) {
      const cls = f.part === 'audience' ? 'audience' : ['stage', 'booth', 'entrance', 'exit'].includes(f.type) ? f.type : 'other';
      const p = el('path', { d: ringPath(f.rings), class: cls, 'fill-rule': 'evenodd' }, gL);
      el('title', {}, p).textContent = (f.name || f.id) + ' (' + f.type + ')';
    }
    // a room-sized venue (a Live demo recording, 9 m x 7 m) gets marks in proportion: bodies, not city blocks
    const small = x1 - x0 < 40, span = x1 - x0;
    const a = small ? span / 45 : Math.max(0.8, (x1 - x0) / 140);
    for (const an of map.anchors) {
      const [sx, sy] = P(an.x, an.y).split(' ').map(Number);
      const tri = el('path', { d: `M${sx} ${sy - a}L${sx + a * 0.87} ${sy + a / 2}L${sx - a * 0.87} ${sy + a / 2}Z`, class: 'anchor' }, gA);
      el('title', {}, tri).textContent = an.id + ' · ' + an.h + ' m high · ' + an.range + ' m range';
    }
    const w = small ? 0.3 : Math.max(0.45, (x1 - x0) / 260);
    dotsTruth = el('path', { class: 'dots-truth', 'stroke-width': (w * 0.6).toFixed(2), d: '' }, gT);
    dotsUwb = el('path', { class: 'dots-uwb', 'stroke-width': w.toFixed(2), d: '' }, gU);
    gN.dataset.size = (x1 - x0) / 45;
    // English labels for the event layout (stage, gates; stalls when there are few)
    const gLL = g('layout-labels');
    const fs = small ? span / 32 : Math.max(1.6, (x1 - x0) / 75);
    const named = map.layout.filter(f => f.part !== 'audience' && (f.type === 'stage' || f.type === 'entrance' || f.type === 'exit' || (small && f.type === 'booth')));
    for (const f of named) {
      const pts = f.rings[0] ? f.rings[0].outer : [];
      if (!pts.length) continue;
      const cx = pts.reduce((a, p) => a + p[0], 0) / pts.length, cy = pts.reduce((a, p) => a + p[1], 0) / pts.length;
      const [sx, sy] = P(cx, cy).split(' ').map(Number);
      const label = f.type === 'stage' ? (f.name || 'Stage') : f.type === 'booth' ? (f.name || f.id) : f.type === 'entrance' ? 'Entrance' : 'Exit';
      const edge = !small ? 'middle' : cx - x0 < span * 0.2 ? 'start' : x1 - cx < span * 0.2 ? 'end' : 'middle';   // wall booths: keep the name inside the room
      const tx = edge === 'start' ? 0.1 : edge === 'end' ? span - 0.1 : sx;
      const t = el('text', { x: tx, y: sy - fs * (f.type === 'stage' || f.type === 'booth' ? 0 : 0.9), 'text-anchor': edge, class: 'layout-label ' + f.type, 'font-size': (f.type === 'booth' ? fs * 0.7 : fs).toFixed(2) }, gLL);
      t.textContent = label;
    }
    // landmarks (English names; temple, markets, parks)
    const gLM = g('landmarks');
    for (const lm of map.landmarks || []) {
      const [lx, ly] = P(lm.x, lm.y).split(' ').map(Number);
      const t = el('text', { x: lx, y: ly, 'text-anchor': 'middle', class: 'landmark-label', 'font-size': (fs * 1.05).toFixed(2) }, gLM);
      t.textContent = '◆ ' + lm.name;
      el('title', {}, t).textContent = lm.name + (lm.local ? ' (' + lm.local + ')' : '');
    }
    // street map (OpenStreetMap, exported with the run and served locally)
    const designs = map.basemaps || (map.basemap ? [{ ...map.basemap, id: 'street', label: 'Street (OpenStreetMap)' }] : []);
    gM.replaceChildren();
    if (designs.length) {
      const [bx0, by0, bx1, by1] = designs[0].bounds;
      el('image', { x: (bx0 - X0).toFixed(2), y: (Y1 - by1).toFixed(2), width: (bx1 - bx0).toFixed(2), height: (by1 - by0).toFixed(2),
        preserveAspectRatio: 'none', class: 'basemap-image' }, gM);
    }
    let wanted = 'street';
    try { wanted = localStorage.getItem('venue-map-design') || 'street'; } catch (_) { /* storage blocked */ }
    $('vl-basemap').innerHTML = designs.map(d => '<option value="' + d.id + '">' + d.label + '</option>').join('') + '<option value="none">None (plain)</option>';
    $('vl-basemap').value = designs.some(d => d.id === wanted) || wanted === 'none' ? wanted : (designs[0] ? designs[0].id : 'none');
    applyBasemap();

    $('venue-map-title').textContent = map.meta.venue || 'Venue map';
    $('venue-map-sub').textContent = mapSub();
    $('venue-description').textContent = map.meta.description || '';
    $('venue-anchors-info').textContent = 'Anchors: ' + map.anchors.length + ' (' + (map.anchors[0] ? map.anchors[0].h + ' m high, ' + map.anchors[0].range + ' m range assumed' : '—') + ')';
    $('venue-time').max = map.meta.duration_s;
    legend();
    applyClientLayers();
    loadPlan();
  }

  // ---------------------------------------------------------------- Plan tab (what the Studio planned)
  async function loadPlan() {
    plan = null;
    try {
      const res = await fetch('/api/venue/plan');
      if (!res.ok) throw new Error();
      plan = await res.json();
    } catch (_) { $('venue-plan-tables').innerHTML = '<p class="names">No plan exported for this run.</p>'; return; }
    const sel = $('vp-rho');
    sel.innerHTML = plan.coverage.levels.map((l, i) => '<option value="' + i + '">' + (l.rho ? l.rho + ' person' + (l.rho === 1 ? '' : 's') + '/m²' : 'nobody (empty venue)') + '</option>').join('');
    sel.value = String(Math.min(2, plan.coverage.levels.length - 1));
    gX.replaceChildren();
    const ex = plan.example_anchor;
    const [cx, cy] = P(ex.x, ex.y).split(' ').map(Number);
    el('path', { d: ringPath(ex.reach), class: 'example-reach', 'fill-rule': 'evenodd' }, gX);
    el('circle', { cx, cy, r: ex.open_air_radius_m, class: 'example-range' }, gX);
    const a = Math.max(1.2, (map.bounds[2] - map.bounds[0]) / 90);
    el('path', { d: `M${cx} ${cy - a}L${cx + a * 0.87} ${cy + a / 2}L${cx - a * 0.87} ${cy + a / 2}Z`, class: 'example-anchor' }, gX);
    const st = plan.studio;
    $('venue-studio-link').href = 'http://127.0.0.1:8765/#venue=' + encodeURIComponent(st.venue) + '&layout=' + encodeURIComponent(st.layout);
    planTables();
    if (mode === 'plan') renderPlan(); else gX.setAttribute('display', 'none');
  }

  function planTables() {
    const v = plan.venue, L = plan.layout, A = plan.anchors;
    const row = (k, val) => '<tr><td>' + k + '</td><td>' + val + '</td></tr>';
    const inv = Object.entries(L.inventory).map(([k, n]) => row(k.charAt(0).toUpperCase() + k.slice(1) + (n === 1 ? '' : 's'), n)).join('');
    const names = L.named.filter(n => n.type !== 'exit' && n.type !== 'entrance').map(n => n.name);
    const cov = plan.coverage.levels.map(l => '<tr><td>' + l.rho + '</td><td>' + l.fix_pct.toFixed(0) + ' %</td><td>' + l.good_pct.toFixed(0) +
      ' %</td><td>' + (l.median_error_m === null ? '—' : Math.round(l.median_error_m * 100) + ' cm') + '</td><td>' + l.usable_anchors.toFixed(1) + '</td></tr>').join('');
    $('venue-plan-tables').innerHTML =
      '<h3>Venue</h3><table>' + row('Site', v.title) + row('Type', v.mode === 'streets' ? 'street network (alleys)' : v.mode === 'open' ? 'open ground' : v.mode) +
      row('Walkable area', Math.round(v.walkable_m2).toLocaleString() + ' m²') + row('Monitoring zones', v.zones) +
      row('Capacity at 1 / 2 / 4 p/m²', [1, 2, 4].map(d => v.capacity[d].toLocaleString()).join(' / ')) + '</table>' +
      '<h3>Layout</h3><table>' + inv + '</table>' + (names.length ? '<p class="names">' + names.slice(0, 30).join(' · ') + (names.length > 30 ? ' …' : '') + '</p>' : '') +
      '<h3>UWB deployment</h3><table>' + row('Anchors', A.count) + row('Mounting height', A.height_m + ' m') + row('Range (line of sight)', A.range_m + ' m (assumed)') +
      row('Environment', A.environment) + row('Tag height', A.tag_height_m + ' m') + row('Body loss', A.body_loss_db + ' dB') + '</table>' +
      '<h3>Expected coverage</h3><table><tr><th>Crowd p/m²</th><th>Fix</th><th>Good</th><th>Median err.</th><th>Anchors</th></tr>' + cov + '</table>' +
      '<p class="names">Crowd: assumed uniform density; bodies below head height block links. Good = expected error under 0.3 m.</p>';
  }

  function renderPlan() {
    if (!map) return;
    zoneEls.forEach(p => { p.setAttribute('fill', '#FFFFFF'); p.classList.remove('exceeded', 'missed'); });
    dotsUwb.setAttribute('d', ''); dotsTruth.setAttribute('d', '');
    $('venue-map').querySelector('.layer-labels').replaceChildren();
    gX.setAttribute('display', $('vl-example').checked ? 'inline' : 'none');
    document.querySelectorAll('#venue-legend .cov-key ~ span, #venue-legend .cov-key').forEach(e => { e.style.display = ''; });
    if (!plan) return;
    const lv = plan.coverage.levels[Number($('vp-rho').value) || 0];
    const c = plan.coverage.cell_m, h = c / 2, parts = ['', '', '', ''], xs = plan.coverage.xs, ys = plan.coverage.ys;
    for (let i = 0; i < xs.length; i++) parts[lv.cls[i]] += 'M' + P(xs[i] - h, ys[i] + h) + 'h' + c + 'v' + c + 'h-' + c + 'Z';
    covPaths.forEach((p, k) => p.setAttribute('d', parts[k]));
    const v = plan.venue, L = plan.layout.inventory;
    $('vp-area').innerHTML = Math.round(v.walkable_m2).toLocaleString() + '<small>m²</small>';
    $('vp-area-foot').textContent = v.zones + ' monitoring zones · ' + (v.mode === 'streets' ? 'street network' : 'open ground');
    const items = Object.entries(L).filter(([k]) => k !== 'anchor');
    $('vp-layout').innerHTML = items.reduce((a, [, n]) => a + n, 0) + '<small>elements</small>';
    $('vp-layout-foot').textContent = items.map(([k, n]) => n + ' ' + k + (n === 1 ? '' : 's')).join(' · ') || 'no event elements';
    $('vp-anchors').innerHTML = plan.anchors.count + '<small>anchors</small>';
    $('vp-anchors-foot').textContent = plan.anchors.height_m + ' m high · ' + plan.anchors.range_m + ' m range (assumed)';
    $('vp-fix').innerHTML = lv.fix_pct.toFixed(0) + '<small>% of the area</small>';
    $('vp-fix-foot').textContent = 'with ' + lv.rho + ' p/m² · good (< 0.3 m) on ' + lv.good_pct.toFixed(0) + ' %';
    $('venue-map-sub').textContent = 'Planned layout · ' + plan.anchors.count + ' UWB anchors · expected coverage with ' + lv.rho + ' persons/m² · local metres';
  }

  function setMode(m) {
    mode = m;
    $('page-venue').classList.toggle('is-plan', m === 'plan');
    $('vt-plan').setAttribute('aria-selected', String(m === 'plan'));
    $('vt-run').setAttribute('aria-selected', String(m === 'run'));
    if (gX) gX.setAttribute('display', m === 'plan' && $('vl-example').checked ? 'inline' : 'none');
    if (m === 'plan') { renderPlan(); render(); }
    else {
      if (map) $('venue-map-sub').textContent = mapSub();
      applyClientLayers(); render();
    }
  }


  function legend() {
    const sw = (c, t) => '<span><i class="sw" style="background:' + c + '"></i>' + t + '</span>';
    const lv = ['< 0.05', '0.05–0.25', '0.25–0.5', '0.5–1', '1–2', '2–4', '≥ 4'];
    const rk = h => h.replace(/<span>/g, '<span class="run-key">');
    $('venue-legend').innerHTML = '<strong class="run-key">Density (p/m²)</strong>' + rk(FILLS.map((c, i) => sw(c, lv[i])).join('')) +
      rk('<span><i class="dot" style="background:#2563EB"></i>UWB fix</span><span><i class="dot" style="background:#172B45;opacity:.55"></i>true position</span>') +
      '<span>▲ anchor</span>' + rk('<span><i class="sw" style="background:#fff;border:2px solid #DC5A40"></i>over threshold</span><span><i class="sw" style="background:#fff;border:2px dashed #DC5A40"></i>missed by UWB</span>') +
      '<span class="cov-key"><strong>Coverage</strong></span>' + sw('rgba(14,148,136,.4)', '< 0.3 m') + sw('#E6B54A', '0.3–1 m') + sw('#E8833A', '> 1 m') + sw('#B4232F', 'no fix');
  }

  function applyBasemap() {
    const id = $('vl-basemap').value;
    const designs = map ? (map.basemaps || []) : [];
    const d = designs.find(x => x.id === id);
    const img = $('venue-map').querySelector('.basemap-image');
    const on = !!(d && img);
    if (on) img.setAttribute('href', '/api/venue/basemap?run=' + encodeURIComponent(map.run) + '&style=' + encodeURIComponent(id));
    $('venue-map').classList.toggle('has-basemap', on);
    $('venue-map').classList.toggle('is-dark', on && (id === 'dark' || id === 'satellite'));
    $('venue-map').querySelector('.layer-basemap')?.setAttribute('display', on ? 'inline' : 'none');
    $('venue-attribution').textContent = on ? 'Map: ' + d.attribution : '';
    try { localStorage.setItem('venue-map-design', id); } catch (_) { /* storage blocked */ }
  }

  function applyClientLayers() {
    const svg = $('venue-map');
    svg.querySelector('.layer-anchors')?.setAttribute('display', $('vl-anchors').checked ? 'inline' : 'none');
    svg.querySelector('.layer-layout')?.setAttribute('display', $('vl-layout').checked ? 'inline' : 'none');
    document.querySelectorAll('#venue-legend .cov-key ~ span, #venue-legend .cov-key').forEach(e => { e.style.display = $('vl-coverage').checked ? '' : 'none'; });
  }

  function dotPath(flat) {
    let d = '';
    for (let i = 0; i < flat.length; i += 2) d += 'M' + (flat[i] - X0).toFixed(1) + ' ' + (Y1 - flat[i + 1]).toFixed(1) + 'h0';
    return d;
  }

  function accept(s) {
    if (!s || s.type !== 'venue_state') return;
    if (state && s.instance_id === state.instance_id && s.revision < state.revision) return;
    state = s; received = performance.now();
    listeners.forEach(fn => { try { fn(s); } catch (_) { /* a listener never stops the page */ } });
    if (s.run && s.run !== mapRun) { loadMap().then(render).catch(() => {}); return; }
    render();
  }

  let viewRun = null;
  function render() {
    if (map && viewRun !== mapRun) { viewRun = mapRun; setFull(+(map.bounds[2] - map.bounds[0]).toFixed(1), +(map.bounds[3] - map.bounds[1]).toFixed(1)); }
    const s = state;
    if (!s) return;
    const ready = !!s.run && !!map;
    noise.setEnabled(ready && !s.locked, ready ? 'Locked while a controlled run is in progress.' : 'Load a venue run first.');
    for (const id of ['venue-start', 'venue-pause', 'venue-reset', 'venue-speed', 'venue-time']) $(id).disabled = !ready || s.locked;
    for (const id of ['venue-location', 'venue-behaviour', 'venue-run']) $(id).disabled = !runs.length || s.locked;   // a recording can be picked with no run loaded
    $('venue-start').disabled = !ready || s.locked || s.running;
    $('venue-pause').disabled = !ready || s.locked || !s.running;
    recTools(ready ? s.run : null);
    if (!ready) {
      $('venue-notice').innerHTML = s.run === null ? (runs.length ? '<strong>No run loaded.</strong> Pick a location and a run above.'
        : '<strong>No venue run exported.</strong> Run venue-sim/export_venue.py to add one, or record one in the Live demo.') : '<strong>Loading venue…</strong>';
      return;
    }
    if (mode === 'plan') {
      $('venue-notice').innerHTML = '<strong>Event plan.</strong> Layout, UWB anchors and the coverage they are expected to give, before any crowd arrives. Switch to Live run to replay the simulated crowd through the fog node.';
      return;
    }
    $('venue-notice').innerHTML = s.locked ? '<strong>Paused for the lab evaluation.</strong> The venue replay waits while the controlled evaluation measures alert latency.'
      : '<strong>Fog node connected.</strong> ' + 'Dots are UWB fixes the fog node received (newest reading ≤ 1 s old). Zone counts, densities and alerts are computed from those fixes; true positions are shown only for comparison. Simulated data, experimental threshold.';
    $('venue-playback').textContent = s.locked ? 'Locked' : s.playback === 'running' ? 'Running · ' + s.speed + '×' : s.playback === 'paused' ? 'Paused' : 'Ready';
    $('venue-speed').value = String(s.speed);
    $('venue-loop').value = s.loop === true ? 'repeat' : (s.loop || 'off');
    if (selected) zoneDetail();
    syncPickers(s.run);
    if (!dragging) $('venue-time').value = s.t;
    $('venue-clock').textContent = clock(s.t) + ' / ' + clock(s.duration);
    if (document.activeElement !== $('venue-threshold')) $('venue-threshold').value = s.threshold;
    $('vl-truth').checked = s.layers.truth && s.has_truth !== false; $('vl-coverage').checked = s.layers.coverage;
    $('vl-truth').disabled = s.has_truth === false;
    $('vl-truth').parentElement.title = s.has_truth === false ? 'A Real-time recording has measured positions only.' : '';
    // KPIs
    $('vk-people').innerHTML = s.people.toLocaleString() + '<small>/ ' + s.tags.toLocaleString() + ' tagged</small>';
    $('vk-fixes').innerHTML = s.fixes.toLocaleString() + '<small>' + (s.people ? Math.round(100 * s.fixes / s.people) + ' %' : '') + '</small>';
    $('vk-fixes-foot').textContent = (s.people - s.fixes).toLocaleString() + ' without a fix right now (blocked or late)';
    $('vk-peak').innerHTML = fmt(s.peak) + '<small>persons/m²</small>';
    $('vk-peak-foot').textContent = (s.peak_zone ? zname(s.peak_zone) : '—') + ' · true peak ' + fmt(s.peak_truth) + ' persons/m²';
    $('vk-exceeded').innerHTML = s.exceeded + '<small>zones</small>';
    $('vk-exceeded-foot').textContent = 'D > ' + fmt(s.threshold, 1) + ' · truth over: ' + s.truth_exceeded + ' · missed: ' + s.missed;
    $('vk-alert-card').classList.toggle('has-alert', s.exceeded > 0);
    // zones
    s.zones.forEach((z, k) => {
      const p = zoneEls[k]; if (!p) return;
      const f = fill(z.density);
      if (p.getAttribute('fill') !== f) p.setAttribute('fill', f);
      p.classList.toggle('exceeded', z.exceeded);
      p.classList.toggle('missed', z.truth_exceeded && !z.exceeded);
    });
    // crowd and coverage
    dotsUwb.setAttribute('d', dotPath(s.dots));
    dotsTruth.setAttribute('d', s.truth_dots ? dotPath(s.truth_dots) : '');
    if (s.coverage && map.coverage.xs.length) {
      const c = map.coverage.cell_m, h = c / 2, parts = ['', '', '', ''];
      const xs = map.coverage.xs, ys = map.coverage.ys;
      for (let i = 0; i < xs.length; i++) parts[s.coverage[i]] += 'M' + P(xs[i] - h, ys[i] + h) + 'h' + c + 'v' + c + 'h-' + c + 'Z';
      covPaths.forEach((p, k) => p.setAttribute('d', parts[k]));
      const sh = s.coverage_share;
      $('venue-coverage-info').textContent = 'Coverage now: fix on ' + fmt(100 - sh.none, 0) + ' % of the area (good ' + fmt(sh.good, 0) + ' %)';
    } else {
      covPaths.forEach(p => p.setAttribute('d', ''));
      $('venue-coverage-info').textContent = 'Coverage: layer off';
    }
    // labels for the top zones
    const gN = $('venue-map').querySelector('.layer-labels');
    gN.replaceChildren();
    const byId = Object.fromEntries(s.zones.map((z, k) => [z.id, k]));
    for (const id of s.top.slice(0, 3)) {
      const z = map.zones[byId[id]], pts = z.rings[0].outer;
      const cx = pts.reduce((a, p) => a + p[0], 0) / pts.length, cy = pts.reduce((a, p) => a + p[1], 0) / pts.length;
      const [sx, sy] = P(cx, cy).split(' ').map(Number);
      const t = el('text', { x: sx, y: sy, 'text-anchor': 'middle', class: 'zone-label', 'font-size': ((map.bounds[2] - map.bounds[0]) / 70).toFixed(2) }, gN); t.textContent = zname(id);
    }
    zoomSizes();
    // table
    $('venue-top').innerHTML = s.top.map(id => {
      const z = s.zones[byId[id]];
      const cls = z.exceeded ? 'exceeded' : z.truth_exceeded ? 'missed' : '';
      const zz = map.zones[byId[id]] || {};
      return '<tr class="' + cls + (id === selected ? ' is-selected' : '') + '" data-zone="' + zesc(id) + '" tabindex="0"><td><span class="zn">' + zesc(zname(id)) + '</span>' +
        '<span class="zc">' + (zz.local ? zesc(zz.local) + ' · ' : '') + zesc(id) + '</span></td><td>' + z.count + '</td><td>' + fmt(z.density) + '</td><td>' + fmt(z.truth_density) + '</td></tr>';
    }).join('');
    // events
    const ev = s.events || [];
    $('venue-event-counter').textContent = ev.length + (ev.length === 1 ? ' event' : ' events');
    const active = s.zones.filter(z => z.exceeded).map(z => z.id);
    $('venue-active-alert').classList.toggle('has-alert', active.length > 0);
    $('venue-active-alert').innerHTML = '<span class="alert-symbol" aria-hidden="true">' + (active.length ? '△' : '○') + '</span><div><strong>' +
      (active.length ? 'Threshold exceeded · ' + active.map(zname).join(', ') : 'No zone exceeds the threshold') +
      '</strong><p>UWB estimate · D ' + (active.length ? '&gt;' : '≤') + ' ' + fmt(s.threshold, 1) + ' persons/m²' + (s.missed ? ' · ' + s.missed + ' missed by UWB' : '') + '</p></div>';
    $('venue-event-log').innerHTML = ev.length ? ev.slice(-8).reverse().map(e => e.kind === 'LOOP' || e.kind === 'NEXT'
      ? '<div class="event-row cleared"><time>' + clock(0) + '</time><strong>' + (e.kind === 'NEXT' ? 'Next run: ' + zesc(runLabel(e.run)) : 'Run restarted (repeat)') + '</strong><span></span></div>'
      : '<div class="event-row ' + (e.kind === 'EXCEEDED' ? 'exceeded' : 'cleared') + '" data-zone="' + zesc(e.zone) + '"><time>' + clock(e.t) +
      '</time><strong>' + zesc(zname(e.zone)) + ' · ' + (e.kind === 'EXCEEDED' ? 'Threshold exceeded' : 'Threshold cleared') + '</strong><span>' + fmt(e.density) + '/m²</span></div>').join('')
      : '<div class="empty-events"><strong>No transitions yet</strong><p>Start the run; alerts appear when a zone\'s UWB density passes the threshold.</p></div>';
    syncAlertMode(s);
    try { renderMoments(s); } catch (_) { /* never break the page */ }
    if (s.alert_mode === 'grid') renderGrid(s); else cellPaths.forEach(p => p.setAttribute('d', ''));
    $('venue-received').textContent = s.received_at || '—';
    $('venue-source').textContent = (s.title || s.run) + (s.recording ? ' · Live demo recording' : ' · venue-sim (JuPedSim + UWB model)');
  }

  function connect() {
    if (socket || !visible()) return;
    const ws = new WebSocket((location.protocol === 'https:' ? 'wss:' : 'ws:') + '//' + location.host + '/ws/venue');
    socket = ws;
    ws.onopen = () => { retry = 1000; $('venue-fog').textContent = 'Connected'; };
    ws.onmessage = e => { try { accept(JSON.parse(e.data)); } catch (_) { /* ignore malformed */ } };
    ws.onclose = () => {
      socket = null; $('venue-fog').textContent = 'Disconnected';
      if (visible()) { setTimeout(connect, retry); retry = Math.min(10000, retry * 2); }
    };
  }
  function onPage() {
    if (visible()) { connect(); loadRuns(); }       // a recording made in the Live demo since shows up
    else if (socket) { const s = socket; socket = null; s.onclose = null; s.close(); $('venue-fog').textContent = 'Idle (page hidden)'; }
  }

  let runs = [];
  const esc = t => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
  // three menus: Location -> Crowd behaviour -> Crowd size (the size menu's value is the run id)
  function fillBehaviours(location, runId) {
    const list = runs.filter(r => r.location === location);
    const names = [...new Set(list.map(r => r.behaviour))];
    $('venue-behaviour').innerHTML = names.map(b => {
      const n = list.filter(r => r.behaviour === b).length;
      return '<option value="' + esc(b) + '">' + esc(b) + (n > 1 ? ' (' + n + ' sizes)' : '') + '</option>';
    }).join('');
    const cur = runs.find(r => r.id === runId && r.location === location);
    $('venue-behaviour').value = cur ? cur.behaviour : (names[0] || '');
    fillSizes(location, $('venue-behaviour').value, runId);
  }
  function fillSizes(location, behaviour, runId) {
    const list = runs.filter(r => r.location === location && r.behaviour === behaviour);
    $('venue-run').innerHTML = list.map(r => '<option value="' + esc(r.id) + '">' + esc(r.crowd_size || 'Normal') + ' · ' +
      (r.people || 0).toLocaleString() + ' people</option>').join('');
    const normal = list.find(r => (r.crowd_size || 'Normal') === 'Normal');
    $('venue-run').value = list.some(r => r.id === runId) ? runId : (normal || list[0] || {}).id || '';
  }
  function syncPickers(runId) {
    const r = runs.find(x => x.id === runId);
    if (!r || $('venue-run').value === runId) return;
    $('venue-location').value = r.location;
    fillBehaviours(r.location, runId);
  }
  const runLabel = id => { const r = runs.find(x => x.id === id); return r ? r.behaviour + ' · ' + (r.crowd_size || 'Normal') + ' · ' + (r.people || 0).toLocaleString() + ' people' : id; };
  async function loadRuns() {
    LocusParts.needData($('page-venue'), 'venue_runs', 'venue recordings');
    try {
      runs = await (await fetch(tok('/api/venue/runs'))).json();
      const locations = [...new Set(runs.map(r => r.location))];
      const cur = state && state.run ? runs.find(r => r.id === state.run) : null;
      $('venue-location').innerHTML = locations.map(l => '<option value="' + esc(l) + '">' + esc(l) + ' (' + runs.filter(r => r.location === l).length + ')</option>').join('');
      if (cur) { $('venue-location').value = cur.location; fillBehaviours(cur.location, cur.id); }
      else if (locations.length) fillBehaviours(locations[0]);
      if (state) render();
      if (!runs.length) $('venue-notice').innerHTML = '<strong>No venue run exported.</strong> Run venue-sim/export_venue.py to add one.';
    } catch (_) { /* backend unavailable: the stream will report it */ }
  }

  // custom crowd size: venue-sim simulates the chosen behaviour with that many people (minutes), then it is loaded
  let sizeTimer = null;
  const mmss = s => Math.floor(s / 60) + ':' + String(Math.round(s % 60)).padStart(2, '0');
  async function pollSize(loadWhenDone) {
    clearTimeout(sizeTimer);
    let job;
    try { job = await (await fetch('/api/venue/size-job')).json(); } catch (_) { sizeTimer = setTimeout(() => pollSize(loadWhenDone), 5000); return; }
    const out = $('venue-custom-status');
    if (job.status === 'running') {
      out.textContent = 'Simulating ' + job.people.toLocaleString() + ' people (' + (job.behaviour || '') + ') with JuPedSim + UWB… ' +
        mmss(job.elapsed_s) + ' of about ' + mmss(job.estimate_s) + '. It is added to Crowd size when done.';
      out.classList.remove('is-error');
      sizeTimer = setTimeout(() => pollSize(true), 3000);
    } else if (job.status === 'done' && loadWhenDone) {
      out.textContent = 'Done: ' + job.people.toLocaleString() + ' people. Loading it…';
      await loadRuns();
      await control('load', { run: job.run });
      out.textContent = 'Loaded the ' + job.people.toLocaleString() + '-person run.';
    } else if (job.status === 'failed') {
      out.textContent = 'The simulation failed: ' + (job.error || 'unknown error'); out.classList.add('is-error');
    }
  }
  $('venue-custom-go').addEventListener('click', async () => {
    const n = Number($('venue-custom-n').value), out = $('venue-custom-status');
    if (!Number.isInteger(n) || n < 100 || n > 5000) { out.textContent = 'Type a whole number of people from 100 to 5,000.'; out.classList.add('is-error'); return; }
    try {
      const res = await fetch('/api/venue/size-job', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ run: $('venue-run').value, people: n }) });
      const body = await res.json();
      if (!res.ok) { out.textContent = typeof body.detail === 'string' ? body.detail : 'Rejected.'; out.classList.add('is-error'); return; }
      pollSize(true);
    } catch (_) { out.textContent = 'Backend unavailable.'; out.classList.add('is-error'); }
  });
  pollSize(false);                                   // a simulation started earlier (or from another browser) shows up

  // key moments of the run: buttons that jump the replay to them (scripted events + measured crowding)
  let momentsKey = '';
  function renderMoments(s) {
    const list = s.moments || [], key = (s.run || '') + JSON.stringify(list);
    if (key === momentsKey) return;
    momentsKey = key;
    $('venue-moments').innerHTML = list.length ? '<span class="vm-head">Key moments</span>' + list.map(m =>
      '<button type="button" class="vm vm-' + zesc(m.kind) + '" data-t="' + m.t + '" title="Jump to ' + clock(m.t) + '">' +
      '<b>' + clock(m.t) + '</b> ' + zesc(m.label) + '</button>').join('') : '';
  }
  $('venue-moments').addEventListener('click', e => { const b = e.target.closest('[data-t]'); if (b) control('seek', { t: Number(b.dataset.t) }); });

  $('venue-start').addEventListener('click', () => control('start'));
  $('venue-pause').addEventListener('click', () => control('pause'));
  $('venue-reset').addEventListener('click', () => control('reset'));
  $('venue-speed').addEventListener('change', e => control('speed', { speed: Number(e.target.value) }));
  $('venue-run').addEventListener('change', e => control('load', { run: e.target.value }));
  $('venue-location').addEventListener('change', e => {
    fillBehaviours(e.target.value);
    if ($('venue-run').value) control('load', { run: $('venue-run').value });
  });
  $('venue-behaviour').addEventListener('change', e => {
    fillSizes($('venue-location').value, e.target.value);
    if ($('venue-run').value) control('load', { run: $('venue-run').value });
  });
  $('venue-time').addEventListener('input', () => { dragging = true; $('venue-clock').textContent = clock(Number($('venue-time').value)) + ' / ' + clock(state ? state.duration : 0); });
  $('venue-time').addEventListener('change', async () => { await control('seek', { t: Number($('venue-time').value) }); dragging = false; });
  $('vl-truth').addEventListener('change', e => control('layers', { layers: { truth: e.target.checked } }));
  $('vl-coverage').addEventListener('change', e => { applyClientLayers(); control('layers', { layers: { coverage: e.target.checked } }); });
  $('vl-anchors').addEventListener('change', applyClientLayers);
  $('venue-loop').addEventListener('change', e => control('loop', { loop: e.target.value }));
  const pickRow = e => { const tr = e.target.closest('[data-zone]'); if (tr && tr.dataset.zone && tr.dataset.zone !== 'null') selectZone(tr.dataset.zone); };
  $('venue-top').addEventListener('click', e => { pickRow(e); const tr = e.target.closest('[data-zone]'); if (tr) zoomToZone(tr.dataset.zone); });
  $('venue-top').addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pickRow(e); } });
  $('venue-event-log').addEventListener('click', pickRow);

  // --- zoom and pan: mouse wheel or pinch, the + / - buttons; drag to move; double-click or "Fit" to reset.
  // Labels, anchors and dots keep about the same size on screen, so zooming in shows detail instead of bigger blobs.
  let full = null, view = null, drag = null, moved = false;
  const pointers = new Map();
  const MAX_ZOOM = 8;                       // the street maps are 0.25 m per pixel: beyond ~8x they blur
  function setFull(w, h) {
    const same = full && Math.abs(full[2] - w) < 0.5 && Math.abs(full[3] - h) < 0.5;   // same venue: keep the view
    full = [0, 0, w, h];
    if (!same || !view) view = full.slice();
    applyView();
  }
  const zoomLevel = () => (full && view ? full[2] / view[2] : 1);
  function clampView() {
    view[2] = Math.min(full[2], Math.max(full[2] / MAX_ZOOM, view[2]));
    view[3] = view[2] * full[3] / full[2];
    view[0] = Math.min(full[2] - view[2], Math.max(0, view[0]));
    view[1] = Math.min(full[3] - view[3], Math.max(0, view[1]));
  }
  function applyView() {
    if (!full) return;
    clampView();
    const svg = $('venue-map');
    svg.setAttribute('viewBox', view.map(v => v.toFixed(2)).join(' '));
    svg.classList.toggle('is-zoomed', zoomLevel() > 1.01);
    const lv = document.getElementById('venue-zoom-level');
    if (lv) lv.textContent = zoomLevel().toFixed(1) + '×';
    zoomSizes();
  }
  function zoomSizes() {
    const z = zoomLevel(), svg = $('venue-map');
    const scaleAt = (e, k) => {
      if (!e.dataset.c) { const b = e.getBBox(); e.dataset.c = (b.x + b.width / 2) + ' ' + (b.y + b.height / 2); }
      const [cx, cy] = e.dataset.c.split(' ').map(Number);
      if (k === 1) e.removeAttribute('transform');
      else e.setAttribute('transform', `translate(${cx} ${cy}) scale(${k.toFixed(4)}) translate(${-cx} ${-cy})`);
    };
    const kText = 1 / Math.pow(z, 0.85), kMark = 1 / Math.pow(z, 0.7);
    svg.querySelectorAll('text').forEach(t => scaleAt(t, kText));
    svg.querySelectorAll('.anchor').forEach(a => scaleAt(a, kMark));
    for (const d of [dotsUwb, dotsTruth]) {
      if (!d) continue;
      if (!d.dataset.sw) d.dataset.sw = d.getAttribute('stroke-width');
      d.setAttribute('stroke-width', (d.dataset.sw / Math.pow(z, 0.6)).toFixed(3));
    }
  }
  function toMap(clientX, clientY) {
    const svg = $('venue-map'), pt = svg.createSVGPoint();
    pt.x = clientX; pt.y = clientY;
    const p = pt.matrixTransform(svg.getScreenCTM().inverse());
    return [p.x, p.y];
  }
  function zoomAt(factor, mx, my) {
    if (!full) return;
    if (mx === undefined) { mx = view[0] + view[2] / 2; my = view[1] + view[3] / 2; }
    const w = Math.min(full[2], Math.max(full[2] / MAX_ZOOM, view[2] / factor)), k = w / view[2];
    view = [mx - (mx - view[0]) * k, my - (my - view[1]) * k, w, w * full[3] / full[2]];
    applyView();
  }
  function zoomToZone(id) {
    const z = map && map.zones.find(q => q.id === id);
    if (!z || !full) return;
    const pts = z.rings[0].outer.map(p => P(p[0], p[1]).split(' ').map(Number));
    const cx = pts.reduce((a, p) => a + p[0], 0) / pts.length, cy = pts.reduce((a, p) => a + p[1], 0) / pts.length;
    const w = Math.min(view[2], full[2] / 4);
    view = [cx - w / 2, cy - w * full[3] / full[2] / 2, w, w * full[3] / full[2]];
    applyView();
  }
  (function zoomUi() {
    const svg = $('venue-map'), wrap = svg.parentElement;
    const bar = document.createElement('div');
    bar.className = 'venue-zoom';
    bar.innerHTML = '<button type="button" data-z="in" aria-label="Zoom in">+</button><button type="button" data-z="out" aria-label="Zoom out">−</button>' +
      '<button type="button" data-z="fit" aria-label="Fit the whole venue">Fit</button><span id="venue-zoom-level">1.0×</span>';
    wrap.append(bar);
    const hint = document.createElement('p');
    hint.className = 'venue-zoom-hint';
    hint.textContent = 'Zoom: mouse wheel, pinch or + / −. Drag to move. Double-click to fit. Clicking a zone in the table zooms to it.';
    wrap.append(hint);
    bar.addEventListener('click', e => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.z === 'in') zoomAt(1.6); else if (b.dataset.z === 'out') zoomAt(1 / 1.6); else { view = full.slice(); applyView(); }
    });
    svg.addEventListener('wheel', e => {
      if (!full) return;
      e.preventDefault();
      const [mx, my] = toMap(e.clientX, e.clientY);
      zoomAt(Math.exp(-e.deltaY * (e.deltaMode === 1 ? 0.04 : 0.0012)), mx, my);
    }, { passive: false });
    svg.addEventListener('dblclick', e => { e.preventDefault(); if (full) { view = full.slice(); applyView(); } });
    svg.addEventListener('pointerdown', e => {
      pointers.set(e.pointerId, [e.clientX, e.clientY]);
      moved = false;
      drag = { x: e.clientX, y: e.clientY, view: view && view.slice(), dist: null };
      if (pointers.size === 2) { const [a, b] = [...pointers.values()]; drag.dist = Math.hypot(a[0] - b[0], a[1] - b[1]); }
    });
    svg.addEventListener('pointermove', e => {
      if (!drag || !pointers.has(e.pointerId) || !full) return;
      pointers.set(e.pointerId, [e.clientX, e.clientY]);
      if (pointers.size === 2 && drag.dist) {                    // pinch
        const [a, b] = [...pointers.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
        const [mx, my] = toMap((a[0] + b[0]) / 2, (a[1] + b[1]) / 2);
        zoomAt(d / drag.dist, mx, my); drag.dist = d; moved = true;
        return;
      }
      if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 4 && !moved) return;
      if (!moved) { moved = true; try { svg.setPointerCapture(e.pointerId); } catch (_) { /* pointer gone */ } }
      const r = svg.getBoundingClientRect(), s = Math.max(view[2] / r.width, view[3] / r.height);
      view = [drag.view[0] - (e.clientX - drag.x) * s, drag.view[1] - (e.clientY - drag.y) * s, view[2], view[3]];
      applyView();
    });
    const end = e => { pointers.delete(e.pointerId); if (!pointers.size) drag = null; };
    svg.addEventListener('pointerup', end);
    svg.addEventListener('pointercancel', end);
    svg.addEventListener('click', e => { if (moved) { e.stopPropagation(); e.preventDefault(); moved = false; } }, true);   // a drag is not a click
  })();
  // --- 1 m x 1 m grid alerts: a cell alerts when the UWB fixes in it reach cell_n people (cell_n p/m²)
  let vcm = 1;                                   // cell side (m) of the current grid
  const fm = v => String(Math.round(v * 100) / 100);
  const cellArea = () => fm(vcm * vcm) + ' m²';
  const cellText = c => vcm === 1 ? 'Cell (' + c[0] + ', ' + c[1] + ' m)'
    : 'Cell (' + fm(c[0] * vcm) + '–' + fm((c[0] + 1) * vcm) + ', ' + fm(c[1] * vcm) + '–' + fm((c[1] + 1) * vcm) + ' m)';
  const orgName = id => (orgById[id] && orgById[id].name) || null;
  const cellLabel = (c, zoneId, org) => (orgName(org) ? orgName(org) + ' · ' : '') + cellText(c) + (!orgName(org) && zoneId ? ' · ' + zname(zoneId) : '');
  function syncAlertMode(s) {
    const grid = s.alert_mode === 'grid';
    vcm = s.cell_m || 1;
    noise.set((s.fog_input || 'uwb') === 'uwb');
    $('venue-map').classList.toggle('grid-mode', grid);
    const pat = document.getElementById('venue-cell-grid');
    if (pat && pat.dataset.m !== String(vcm) + '@' + X0 + ',' + Y1) {   // new size or new venue
      const m = vcm, mod = (v, n) => ((v % n) + n) % n;
      pat.dataset.m = String(vcm) + '@' + X0 + ',' + Y1;
      pat.setAttribute('width', m); pat.setAttribute('height', m);
      pat.setAttribute('x', mod(-X0, m).toFixed(3)); pat.setAttribute('y', mod(Y1, m).toFixed(3));   // lines at whole cells
      pat.firstChild.setAttribute('d', 'M' + m + ' 0H0V' + m);
      pat.firstChild.setAttribute('stroke-width', (0.04 * m).toFixed(3));
    }
    if (document.activeElement !== $('venue-cell-size')) $('venue-cell-size').value = String(vcm);
    if (document.activeElement !== $('venue-alert-mode')) $('venue-alert-mode').value = s.alert_mode || 'zones';
    $('venue-threshold-form').hidden = grid;
    $('venue-cell-form').hidden = !grid;
    $('venue-threshold-help').textContent = grid
      ? 'Density threshold (persons/m²): a ' + fm(vcm) + ' m × ' + fm(vcm) + ' m cell alerts when the UWB fixes in it reach ' + (s.cell_need || s.cell_n) + ' people. The people needed scale with the cell area.'
      : 'Experimental threshold (persons/m²); zones under the minimum area never alert.';
    if (document.activeElement !== $('venue-cell-n')) $('venue-cell-n').value = s.cell_n || 5;
    $('venue-top-title').textContent = grid ? 'Most crowded ' + cellArea() + ' cells' : 'Most crowded zones';
  }
  function renderGrid(s) {
    const n = s.cell_need || s.cell_n, c = s.cells || [], parts = ['', '', '', '', ''];
    for (let i = 0; i < c.length; i += 4) {
      const u = c[i + 2], t = c[i + 3];
      const sq = 'M' + P(c[i] * vcm, (c[i + 1] + 1) * vcm) + 'h' + vcm + 'v' + vcm + 'h-' + vcm + 'Z';
      if (u >= n) parts[3] += sq; else if (u >= Math.ceil(n * 0.6)) parts[2] += sq; else if (u >= 2) parts[1] += sq; else if (u >= 1) parts[0] += sq;
      if (t >= n && u < n) parts[4] += sq;                          // truly >= n people, UWB shows fewer: missed
    }
    cellPaths.forEach((p, k) => p.setAttribute('d', parts[k]));
    // organizer zones holding red cells are outlined in red and show how many
    const org = s.org_zones || [];
    for (const z of org) {
      const e = orgEls[z.id];
      if (!e) continue;
      e.p.classList.toggle('hot', z.hot > 0);
      e.t.classList.toggle('hot', z.hot > 0);
      const label = z.hot ? e.name + ' · ' + z.hot + ' red' : e.name;
      if (e.t.textContent !== label) e.t.textContent = label;
    }
    const hotZones = org.filter(z => z.hot > 0).sort((a, b) => b.hot - a.hot || b.count - a.count);
    const list = $('venue-org-list');
    if (list) list.innerHTML = org.length ? '<div class="org-head"><strong>Zones</strong><span>' + (hotZones.length ? hotZones.length + ' with red cells' : 'no red cells') + '</span></div>' +
      '<p class="org-note">A zone turns red when it holds at least one crowded cell; its average density can stay low.</p>' +
      [...hotZones, ...org.filter(z => !z.hot).sort((a, b) => b.count - a.count)].slice(0, 8).map(z =>
        '<button type="button" class="org-row' + (z.hot ? ' hot' : '') + '" data-org="' + zesc(z.id) + '"><span class="org-name">' + zesc(z.name) + '</span>' +
        '<span class="org-num" title="people in the zone ÷ zone area">' + z.count + ' people · avg ' + (z.density === null ? '—' : z.density.toFixed(2)) + '/m²</span>' +
        '<span class="org-hot">' + (z.hot ? z.hot + ' cell' + (z.hot > 1 ? 's' : '') + ' at ≥ ' + n + ' people (' + fm(s.cell_n || 5) + '/m²)' : '') +
        (z.missed ? (z.hot ? ' · ' : '') + z.missed + ' more truly crowded, missed by UWB' : '') + '</span></button>').join('')
      : '';
    // zones are not coloured in grid mode (the cells are)
    zoneEls.forEach(p => { if (p.getAttribute('fill') !== '#FFFFFF') p.setAttribute('fill', '#FFFFFF'); p.classList.remove('exceeded', 'missed'); });
    $('venue-map').querySelector('.layer-labels').replaceChildren();
    // KPIs
    $('vk-peak').innerHTML = (s.peak_cell || 0) + '<small>people in ' + cellArea() + '</small>';
    $('vk-peak-foot').textContent = 'Fullest ' + cellArea() + ' cell (UWB) · true fullest ' + (s.peak_cell_truth || 0) + ' people';
    $('vk-exceeded').innerHTML = (s.cells_exceeded || 0) + '<small>cells</small>';
    $('vk-exceeded-foot').textContent = '≥ ' + n + ' people per ' + cellArea() + ' cell · truth: ' + (s.cells_truth_exceeded || 0) + ' · missed: ' + (s.cells_missed || 0);
    $('vk-alert-card').classList.toggle('has-alert', s.cells_exceeded > 0);
    // table: fullest cells
    $('venue-top').innerHTML = (s.cell_top || []).map(r => {
      const cls = r.exceeded ? 'exceeded' : r.truth_exceeded ? 'missed' : '';
      return '<tr class="' + cls + '" data-cell="' + r.cell.join(',') + '" tabindex="0"><td><span class="zn">' + (orgName(r.org) ? zesc(orgName(r.org)) + ' · ' : '') + cellText(r.cell) + '</span>' +
        '<span class="zc">' + (r.zone ? zesc(zname(r.zone)) : 'outside the named zones') + '</span></td><td>' + r.count + '</td><td>' + (r.count / (vcm * vcm)).toFixed(1) +
        '</td><td>' + (r.truth / (vcm * vcm)).toFixed(1) + '</td></tr>';
    }).join('');
    // active alert + events
    const on = (s.cell_top || []).filter(r => r.exceeded);
    $('venue-active-alert').classList.toggle('has-alert', s.cells_exceeded > 0);
    $('venue-active-alert').innerHTML = '<span class="alert-symbol" aria-hidden="true">' + (s.cells_exceeded ? '△' : '○') + '</span><div><strong>' +
      (s.cells_exceeded ? s.cells_exceeded + ' cell' + (s.cells_exceeded > 1 ? 's' : '') + ' with ≥ ' + n + ' people · ' +
        (hotZones.length ? hotZones.slice(0, 3).map(z => z.name + ': ' + z.hot).join(' · ') : on.slice(0, 2).map(r => cellLabel(r.cell, r.zone, r.org)).join('; '))
        : 'No ' + cellArea() + ' cell holds ' + n + ' or more people') +
      '</strong><p>UWB estimate · ' + n + ' people in ' + cellArea() + ' = ' + fm(n / (vcm * vcm)) + ' persons/m²' + (s.cells_missed ? ' · ' + s.cells_missed + ' missed by UWB' : '') + '</p></div>';
    const ev = s.events || [];
    $('venue-event-log').innerHTML = ev.length ? ev.slice(-8).reverse().map(e => e.kind === 'LOOP' || e.kind === 'NEXT'
      ? '<div class="event-row cleared"><time>' + clock(0) + '</time><strong>' + (e.kind === 'NEXT' ? 'Next run: ' + zesc(runLabel(e.run)) : 'Run restarted (repeat)') + '</strong><span></span></div>'
      : '<div class="event-row ' + (e.kind === 'EXCEEDED' ? 'exceeded' : 'cleared') + '"' + (e.cell ? ' data-cell="' + e.cell.join(',') + '"' : '') + '><time>' + clock(e.t) +
        '</time><strong>' + zesc(e.cell ? cellLabel(e.cell, e.in_zone, e.org) : zname(e.zone)) + ' · ' + (e.kind === 'EXCEEDED' ? 'Threshold exceeded' : 'Threshold cleared') +
        '</strong><span>' + e.count + ' people</span></div>').join('')
      : '<div class="empty-events"><strong>No transitions yet</strong><p>Start the run; alerts appear when a ' + cellArea() + ' cell reaches ' + n + ' people.</p></div>';
  }
  function zoomToCell(ix, iy) {
    if (!full) return;
    const [cx, cy] = P((ix + 0.5) * vcm, (iy + 0.5) * vcm).split(' ').map(Number);
    const w = Math.min(view[2], full[2] / 6);
    view = [cx - w / 2, cy - w * full[3] / full[2] / 2, w, w * full[3] / full[2]];
    applyView();
  }
  const pickCell = e => { const el_ = e.target.closest('[data-cell]'); if (el_) { const [x, y] = el_.dataset.cell.split(',').map(Number); zoomToCell(x, y); } };
  $('venue-top').addEventListener('click', pickCell);
  function zoomToOrg(id) {
    const z = orgById[id];
    if (!z || !full) return;
    const pts = z.rings.flatMap(r => r.outer).map(p => P(p[0], p[1]).split(' ').map(Number));
    const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const w = Math.min(full[2], Math.max(x1 - x0, (y1 - y0) * full[2] / full[3]) * 1.3, Math.max(8, x1 - x0) * 1.3 + 4);
    view = [(x0 + x1) / 2 - w / 2, (y0 + y1) / 2 - w * full[3] / full[2] / 2, w, w * full[3] / full[2]];
    applyView();
    const e = orgEls[id];
    if (e) { e.p.classList.remove('flash'); void e.p.getBBox(); e.p.classList.add('flash'); }
  }
  document.getElementById('venue-org-list')?.addEventListener('click', e => { const b = e.target.closest('[data-org]'); if (b) zoomToOrg(b.dataset.org); });
  $('venue-event-log').addEventListener('click', pickCell);
  $('venue-alert-mode').addEventListener('change', e => control('alert_mode', { alert_mode: e.target.value }));
  $('venue-cell-form').addEventListener('submit', async e => {
    e.preventDefault();
    const v = Number($('venue-cell-n').value);
    if (!Number.isInteger(v) || v < 2 || v > 20) { $('venue-threshold-feedback').textContent = 'Enter a whole number 2–20.'; return; }
    if (await control('cell_n', { cell_n: v })) $('venue-threshold-feedback').textContent = 'Applied: ' + v + ' persons/m². Event log restarted.';
  });
  async function setNoise(on) {
    const ok = await control('fog_input', { fog_input: on ? 'uwb' : 'truth' });
    if (ok) $('venue-threshold-feedback').textContent = on ? 'The fog node counts the UWB fixes again (realistic). Event log restarted.'
      : 'No UWB noise: the fog node counts the exact simulated positions. Event log restarted.';
    return ok;
  }
  $('venue-cell-size').addEventListener('change', async e => {
    const m = Number(e.target.value);
    if (!Number.isFinite(m) || m < 0.25 || m > 20) { $('venue-threshold-feedback').textContent = 'Cell size must be 0.25–20 m.'; e.target.value = String(vcm); return; }
    if (await control('cell_size', { cell_size: m })) $('venue-threshold-feedback').textContent = 'Grid changed to ' + fm(m) + ' m cells; the same density now needs more or fewer people per cell. Event log restarted.';
  });

  function selectZone(id) {
    selected = id;
    zoneEls.forEach(p => p.classList.toggle('is-selected', p.dataset.zone === id));
    const p = zoneEls.find(q => q.dataset.zone === id);
    if (p) { p.parentNode.append(p); p.classList.remove('flash'); void p.getBBox(); p.classList.add('flash'); }
    document.querySelectorAll('#venue-top tr').forEach(tr => tr.classList.toggle('is-selected', tr.dataset.zone === id));
    zoneDetail();
  }
  function zoneDetail() {
    const z = map && map.zones.find(q => q.id === selected);
    if (!z) return;
    const live = state && state.zones ? state.zones.find(q => q.id === selected) : null;
    $('venue-zone-detail').innerHTML = '<strong>' + zesc(z.name || z.id) + '</strong>' + (z.local ? ' <span class="zl">' + zesc(z.local) + '</span>' : '') +
      ' · ' + z.area_m2 + ' m² · code ' + zesc(z.id) + (live && mode === 'run' ? ' · UWB ' + live.count + ' people (' + fmt(live.density) + ' p/m²) · truth ' + live.truth_count + ' (' + fmt(live.truth_density) + ' p/m²)' +
      (live.alerting ? '' : ' · too small to alert') : '');
  }
  $('vl-basemap').addEventListener('change', applyBasemap);
  $('venue-studio-link').addEventListener('click', async e => {
    e.preventDefault();
    const win = window.open('about:blank', '_blank');           // opened now so the browser does not block it
    const link = $('venue-studio-link'), note = $('venue-studio-note');
    link.classList.add('is-busy'); note.textContent = 'Starting the Studio…';
    try {
      const res = await fetch('/api/studio/open', { method: 'POST' });
      const body = await res.json();
      if (!res.ok) throw new Error(body.detail || 'The Studio could not be started.');
      const st = plan ? plan.studio : null;
      const url = body.url + (st ? '#venue=' + encodeURIComponent(st.venue) + '&layout=' + encodeURIComponent(st.layout) : '');
      if (win) win.location = url; else window.open(url, '_blank');
      note.textContent = (body.started ? 'Studio started. ' : 'Studio already running. ') + 'After editing: simulate, then export_to_dashboard.bat in venue-sim.';
    } catch (err) { if (win) win.close(); note.textContent = err.message; }
    finally { link.classList.remove('is-busy'); }
  });
  $('vt-plan').addEventListener('click', () => setMode('plan'));
  $('vt-run').addEventListener('click', () => setMode('run'));
  $('vp-rho').addEventListener('change', renderPlan);
  $('vl-example').addEventListener('change', renderPlan);
  $('vl-layout').addEventListener('change', applyClientLayers);
  $('venue-threshold-form').addEventListener('submit', async e => {
    e.preventDefault();
    const v = Number($('venue-threshold').value);
    if (!Number.isFinite(v) || v < 0.1 || v > 10) { $('venue-threshold-feedback').textContent = 'Enter 0.1–10 persons/m².'; return; }
    if (await control('threshold', { threshold: v })) $('venue-threshold-feedback').textContent = 'Applied ' + v.toFixed(1) + ' persons/m². Event log restarted.';
  });
  setInterval(() => { if (socket && performance.now() - received > 2500) $('venue-fog').textContent = 'Connected · stale'; }, 500);
  // Live demo recordings: Download and Delete (organizer only) beside the run pickers, while a recording is loaded
  let recBox = null;
  function recTools(runId) {
    if (!recBox) {
      const pickers = document.querySelector('#page-venue .venue-pickers');
      if (!pickers) return;
      recBox = document.createElement('div');
      recBox.className = 'venue-rec-tools';
      recBox.id = 'venue-rec-tools';
      recBox.innerHTML = '<span>Live demo recording</span><div><a class="button" id="venue-rec-download" download title="Download this recording as a .zip (it stays on this computer otherwise).">Download</a>' +
        '<button type="button" class="button demo-danger" id="venue-rec-delete" title="Delete this recording from this computer (asks first).">Delete</button></div>';
      pickers.append(recBox);
      $('venue-rec-delete').addEventListener('click', deleteRecording);
    }
    const on = isRec(runId);
    recBox.hidden = !on;
    const custom = document.querySelector('#page-venue .venue-custom-size');
    if (custom) custom.hidden = on;
    if (on) $('venue-rec-download').href = tok('/api/recordings/' + encodeURIComponent(runId.slice(4)) + '/download');
  }
  async function deleteRecording() {
    const id = state && state.run;
    if (!isRec(id)) return;
    const name = id.slice(4);
    if (!window.confirm('Delete the recording "' + name + '"? It cannot be undone.')) return;
    try {
      const res = await fetch(tok('/api/recordings/' + encodeURIComponent(name)), { method: 'DELETE' });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'Delete failed.');
      $('venue-threshold-feedback').textContent = 'Deleted the recording "' + name + '".';
      await loadRuns();
    } catch (err) { $('venue-threshold-feedback').textContent = err.message; }
  }

  window.addEventListener('hashchange', onPage);
  window.LocusVenue = { onState: fn => listeners.push(fn), map: () => map, state: () => state };
  loadRuns();
  onPage();
})();
