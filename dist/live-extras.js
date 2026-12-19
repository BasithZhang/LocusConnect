// Live Monitor extras: UWB anchors on the floor plan, true positions next to the UWB positions, partition walls, and
// a chart of the fullest 1 m2 cell over time. Reads the snapshots app.js accepts (window 'locus:state' events); never changes backend state.
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const NS = 'http://www.w3.org/2000/svg';
  const px = x => 60 + x * 70, py = y => 64 + y * 70;                 // same mapping as the tag markers

  const WINDOW_S = 60;
  let history = [], session = null, last = null, anchorsKey = '', wallsKey = '';

  const el = (tag, attrs, parent) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); parent.append(e); return e; };

  function drawAnchors(s) {
    const key = JSON.stringify(s.anchors || []);
    if (key === anchorsKey) return;
    anchorsKey = key;
    const g = $('anchor-markers'); g.replaceChildren();
    for (const a of s.anchors || []) {
      const x = px(a.x), y = py(a.y);
      const tri = el('path', { d: `M${x} ${y - 9}L${x + 8} ${y + 5}L${x - 8} ${y + 5}Z`, class: 'anchor-mark' }, g);
      el('title', {}, tri).textContent = 'UWB anchor ' + a.id + ' · ' + a.h + ' m high · ' + a.range + ' m range (assumed)';
    }
    $('truth-note').textContent = (s.anchors || []).length
      ? (s.fog_input === 'truth' ? 'Exact positions: the fog node uses the simulated positions directly (no UWB noise), so true and used positions coincide.'
        : 'JuPedSim scenario: the fog node uses UWB readings from the ' + s.anchors.length + ' anchors (▲); rings mark the exact simulated position.')
      : 'Scripted preset: positions are exact (no UWB model), so true and used positions coincide.';
  }

  // partitioned rooms (corridor + intersection): walls on the floor plan
  function drawWalls(s) {
    const key = JSON.stringify(s.walls || []);
    if (key === wallsKey) return;
    wallsKey = key;
    let g = $('wall-markers');
    if (!g) {
      const anchors = $('anchor-markers');
      g = document.createElementNS(NS, 'g'); g.id = 'wall-markers';
      anchors.parentNode.insertBefore(g, anchors);
    }
    g.replaceChildren();
    for (const w of s.walls || []) {
      const r = el('rect', { x: px(w.x0), y: py(w.y0), width: (w.x1 - w.x0) * 70, height: (w.y1 - w.y0) * 70, class: 'wall-block' }, g);
      el('title', {}, r).textContent = 'Partition wall (not walkable; blocks UWB links)';
    }
  }

  // rooms with doors (the mixed JuPedSim run): an opening in the wall, green = entrance, red = exit
  let doorsKey = null;
  function drawDoors(s) {
    const key = JSON.stringify(s.doors || []);
    if (key === doorsKey) return;
    doorsKey = key;
    let g = $('door-markers');
    if (!g) { g = document.createElementNS(NS, 'g'); g.id = 'door-markers'; $('anchor-markers').parentNode.insertBefore(g, $('anchor-markers')); }
    g.replaceChildren();
    for (const d of s.doors || []) {
      el('line', { x1: px(d.x0), y1: py(d.y), x2: px(d.x1), y2: py(d.y), class: 'door door-' + d.kind }, g);
      const t = el('text', { x: px((d.x0 + d.x1) / 2), y: py(d.y) + (d.y === 0 ? -8 : 20), 'text-anchor': 'middle', class: 'door-label door-' + d.kind }, g);
      t.textContent = d.kind === 'entrance' ? 'Entrance ↓' : 'Exit ↓';
    }
  }

  function drawTruth(s) {
    const g = $('truth-markers'); g.replaceChildren();
    if (!$('show-truth').checked) return;
    const used = Object.fromEntries((s.tags || []).map(t => [t.id, t]));
    for (const t of s.ground_truth || []) {
      if (!Number.isFinite(t.x) || !Number.isFinite(t.y)) continue;
      const u = used[t.id];
      if (u && Number.isFinite(u.x) && Number.isFinite(u.y)) el('line', { x1: px(t.x), y1: py(t.y), x2: px(u.x), y2: py(u.y), class: 'truth-link' }, g);
      el('circle', { cx: px(t.x), cy: py(t.y), r: 15, class: 'truth-ring' }, g);
    }
  }

  function drawChart(s) {
    if (s.session_id !== session) { session = s.session_id; history = []; }
    if (!history.length || history[history.length - 1].t !== s.elapsed) {
      history.push({ t: s.elapsed, n: s.peak || 0 });
      if (history.length > 400) history.shift();
    }
    const svg = $('density-chart'); svg.replaceChildren();
    // drawn at its own width (1 unit = 1 px), so the text keeps its size in the side panel and at full width on a tablet
    const W = Math.round(svg.getBoundingClientRect().width) || 260, H = 120, L = 26, R = 6, T = 8, B = 18;
    svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
    const t1 = Math.max(WINDOW_S, s.elapsed), t0 = t1 - WINDOW_S;
    const shown = history.filter(h => h.t >= t0);
    const need = s.cell_need || s.threshold;
    const ymax = Math.max(need + 1, ...shown.map(h => h.n));
    const X = t => L + (t - t0) / (t1 - t0) * (W - L - R), Y = d => T + (1 - d / ymax) * (H - T - B);
    el('line', { x1: L, y1: H - B, x2: W - R, y2: H - B, class: 'axis' }, svg);
    el('line', { x1: L, y1: T, x2: L, y2: H - B, class: 'axis' }, svg);
    for (const v of [0, Math.round(ymax / 2), ymax]) { const tx = el('text', { x: L - 4, y: Y(v) + 3, 'text-anchor': 'end' }, svg); tx.textContent = v; }
    // the first and last time labels hug the plot's edges, so "60 s" is never cut off at the right
    [[t0, 'start'], [(t0 + t1) / 2, 'middle'], [t1, 'end']].forEach(([v, anchor]) => {
      const tx = el('text', { x: X(v), y: H - 5, 'text-anchor': anchor }, svg); tx.textContent = Math.round(v) + ' s';
    });
    el('line', { x1: L, y1: Y(need), x2: W - R, y2: Y(need), class: 'thr' }, svg);
    if (shown.length >= 2) {
      // step line: counts are whole people
      let d = '';
      shown.forEach((h, i) => { d += (i ? 'H' + X(h.t).toFixed(1) + 'V' : 'M' + X(h.t).toFixed(1) + ' ') + Y(h.n).toFixed(1); });
      el('path', { d, fill: 'none', stroke: '#2563A8', 'stroke-width': 1.8 }, svg);
    }
    $('density-chart-legend').innerHTML = '<span><i style="background:#2563A8"></i>people in the fullest ' + (Math.round((s.cell_m || 1) ** 2 * 100) / 100) + ' m² cell</span>' +
      '<span><i style="background:#DC5A40"></i>threshold (' + need + ' people)</span>';
  }

  // Scenario = Room x Positions x Movement. The Movement menu is the original #scenario-select: its option values
  // are the backend scenario ids for the chosen room and position source, so app.js keeps driving the backend.
  const MOVES = [['dispersed', 'Dispersed'], ['convergence', 'Convergence'], ['narrow', 'Narrow passage'],
    ['mixed', 'Mixed: enter, stand, pass through']];                 // mixed is JuPedSim only
  // Positions: scripted (exact paths) | jps (JuPedSim; the UWB noise switch then picks UWB fixes or exact positions)
  const idOf = (room, src, move) => (src !== 'scripted' ? 'jps_' : '') + (room === 'corridor' ? 'corridor_' : '') + move;
  const parse = id => {
    const m = /^(jps_)?(corridor_)?(.*)$/.exec(id || 'dispersed');
    return { room: m[2] ? 'corridor' : 'open', src: m[1] ? 'jps' : 'scripted', move: m[3] };
  };
  function fillMoves(room, src, selectedId) {
    const sel = $('scenario-select');
    const html = MOVES.filter(([k]) => k !== 'mixed' || src !== 'scripted')
      .map(([k, label]) => '<option value="' + idOf(room, src, k) + '">' + label + '</option>').join('');
    if (sel.innerHTML !== html) sel.innerHTML = html;
    if (selectedId) sel.value = selectedId;
  }
  const NO_TRACK = 'Scripted runs move people on exact paths, so there is no UWB track to switch. Choose Positions: JuPedSim + UWB.';
  const noiseNote = document.createElement('span');
  noiseNote.className = 'noise-switch-note'; noiseNote.id = 'live-noise-note'; noiseNote.setAttribute('role', 'status');
  const noise = LocusNoise.create({ id: 'live-noise', on: true, enabled: false, reason: NO_TRACK, onChange: async on => {
    noiseNote.textContent = ''; noiseNote.classList.remove('is-error');
    try {
      const r = await fetch('/api/control', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'fog_input', fog_input: on ? 'uwb' : 'truth' }) });
      if (!r.ok) {
        const body = await r.json().catch(() => ({}));
        noiseNote.textContent = typeof body.detail === 'string' ? body.detail : 'The server refused the change.';
        noiseNote.classList.add('is-error');
        return false;
      }
      return true;
    } catch (_) { noiseNote.textContent = 'Could not reach the server.'; noiseNote.classList.add('is-error'); return false; }
  } });
  $('source-select').closest('label').after(noise.el, noiseNote);
  function syncPickers(s) {
    const p = parse(s.scenario);
    $('room-select').value = p.room;
    $('source-select').value = p.src;
    noise.set(s.fog_input !== 'truth');
    noise.setEnabled(p.src === 'jps', NO_TRACK);
    fillMoves(p.room, $('source-select').value, s.scenario);
    if (document.activeElement !== $('people-select')) $('people-select').value = String(s.people_choice || s.people || 5);
    $('people-select').title = 'Number of participants (1–99). JuPedSim runs of a new size are simulated on request (a few seconds).';
    const gen = s.generation || {};
    const note = $('people-status');
    if (note) {
      note.textContent = gen.status === 'running' ? 'Simulating ' + s.people_choice + ' people with JuPedSim… (' + s.people + ' playing meanwhile)'
        : gen.status === 'failed' ? 'Could not simulate ' + s.people_choice + ' people: ' + (gen.error || 'error') : '';
      note.classList.toggle('is-error', gen.status === 'failed');
    }
    $('room-select').disabled = $('source-select').disabled = $('lab-speed').disabled = $('scenario-select').disabled;
    $('people-select').disabled = $('scenario-select').disabled;
    if (s.speed && document.activeElement !== $('lab-speed')) $('lab-speed').value = String(s.speed);
  }
  function choose() {
    const room = $('room-select').value, src = $('source-select').value;
    let move = parse($('scenario-select').value).move;
    if (move === 'mixed' && src === 'scripted') move = 'dispersed';    // the mixed room exists only as a JuPedSim run
    fillMoves(room, src, idOf(room, src, move));
    $('scenario-select').dispatchEvent(new Event('change'));   // app.js sends the scenario; the noise switch keeps its setting
  }
  // playback speed (1x = real time, 2 frames per second); every frame is still processed by the fog node
  $('people-select').addEventListener('change', async e => {
    const n = Number(e.target.value), note = $('people-status');
    if (!Number.isInteger(n) || n < 1 || n > 99) { if (note) { note.textContent = 'People must be a whole number from 1 to 99.'; note.classList.add('is-error'); } return; }
    try {
      const r = await fetch('/api/control', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'people', people: n }) });
      if (!r.ok && note) { note.textContent = ((await r.json()).detail || 'Rejected') + ''; note.classList.add('is-error'); }
    } catch (_) { /* the stream shows the backend's value */ }
  });
  $('lab-speed').addEventListener('change', async e => {
    try {
      await fetch('/api/control', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'speed', speed: Number(e.target.value) }) });
    } catch (_) { /* the stream shows the backend's speed */ }
  });
  $('room-select').addEventListener('change', choose);
  $('source-select').addEventListener('change', choose);
  new MutationObserver(() => { $('room-select').disabled = $('source-select').disabled = $('lab-speed').disabled = $('scenario-select').disabled; })
    .observe($('scenario-select'), { attributes: true, attributeFilter: ['disabled'] });

  // JuPedSim replays live in data/jupedsim (not in git): without them the JuPedSim positions cannot be chosen.
  LocusParts.dataStatus().then(st => {
    if (!st || st.jupedsim_replays > 0) return;
    for (const o of $('source-select').options) {
      if (o.value === 'scripted') continue;
      o.disabled = true;
      o.title = 'Needs data/jupedsim, which was not found. See README, Data.';
    }
  });

  window.addEventListener('locus:state', e => {
    try { syncPickers(e.detail); } catch (_) { /* never break the monitor */ }

    last = e.detail;
    try { drawWalls(last); drawDoors(last); drawAnchors(last); drawTruth(last); drawChart(last); } catch (_) { /* extras must never break the monitor */ }
  });
  $('show-truth').addEventListener('change', () => { if (last) drawTruth(last); });
  // redraw the chart when its width changes (window resized, page shown again)
  if (window.ResizeObserver) new ResizeObserver(() => { if (last) try { drawChart(last); } catch (_) { /* never break the monitor */ } }).observe($('density-chart'));

})();
