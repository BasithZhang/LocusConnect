// Suggested layouts (design 2026-12-18, Part 2), in the Stop & analyse view (ffwd-analysis.js). After Stop & analyse
// the fog node builds candidate layouts from the findings (a separate exit, a moved or wider door, the busiest booth
// away from the door, a cordon, a closed dead end, ...), tests them in short headless simulations, one at a time,
// and keeps up to 3 that beat the layout as it is (backend/layout_suggest.py, backend/layout_suggest_run.py).
// Each one: a mini map (arrows for moves, "new" for added elements), its moves in plain words and the predicted
// change. "Preview on map" draws it faintly over the Live demo map; "Use this layout" saves it as
// suggested-<date>-<n> and runs the live crowd on it. Organizer only, like the layouts API.
(() => {
  'use strict';
  const demo = window.LocusDemo;
  if (!demo) return;
  const $ = id => document.getElementById(id);
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const dur = s => {
    if (!fin(s)) return '—';
    s = Math.round(s);
    if (s < 60) return s + ' s';
    const m = Math.floor(s / 60), r = s % 60;
    return m + ' min' + (r ? ' ' + r + ' s' : '');
  };
  const POLL_MS = 1000;
  // [key, label, tip, better: 'low' | 'high', format]
  const ROWS = [
    ['held', 'People in the room', 'Average number of people inside after the fill-up (of the target). Higher: fewer people kept waiting outside.', 'high', v => v.toFixed(1)],
    ['door_queue_avg', 'Door queue', 'People queuing at the doors, on average.', 'low', v => v.toFixed(1)],
    ['door_jam_s', 'Doors jammed', 'How long 4 or more people queued at a door (all doors).', 'low', v => dur(v)],
    ['bottleneck_s', 'Aisle bottleneck', 'Busy time of the worst aisle bottleneck.', 'low', v => dur(v)],
    ['stuck', 'Stuck in an aisle', 'Times someone stood still 20 s or more in an aisle.', 'low', v => String(Math.round(v))],
    ['above2_s', 'Crowded time', 'Time some spot held 2 or more people per m².', 'low', v => dur(v)],
    ['max_density', 'Peak density', 'The highest density reached (people per m²).', 'low', v => v.toFixed(1) + ' /m²'],
  ];
  let st = null, timer = 0, host = null, data = null, preview = 0;

  async function api(method, path, body) {
    const r = await fetch(demo.withToken(path), {
      method, headers: body ? { 'Content-Type': 'application/json' } : undefined, body: body ? JSON.stringify(body) : undefined,
    });
    const out = await r.json().catch(() => null);
    if (!r.ok) {
      const e = new Error((out && typeof out.detail === 'string') ? out.detail : 'Request failed (' + r.status + ')');
      e.status = r.status;
      throw e;
    }
    return out;
  }
  const busy = () => st && (st.state === 'starting' || st.state === 'running');
  const mine = () => st && data && st.event_id === data.event_id;

  // ------------------------------------------------------------ in the analysis view
  function mount(el, d, fresh) {
    host = el;
    data = d;
    host.innerHTML = '<h3>Suggested layouts</h3><div id="sg-body"><p class="demo-muted">Loading…</p></div>';
    host.onclick = onClick;
    if (fresh) start(); else refresh();
  }

  async function start() {
    try {                     // another run's job still going: show it (a POST would only be refused with 409)
      const now = await api('GET', '/api/layouts/suggestions/status');
      if (now && (now.state === 'starting' || now.state === 'running')) { st = now; draw(); poll(); return; }
    } catch (e) { /* the POST below reports it */ }
    try {
      st = await api('POST', '/api/layouts/suggestions', { event: data && data.event_id, mode: data && data.mode });
    } catch (e) {
      if (e.status !== 409) { st = { state: 'error', error: e.message, event_id: data && data.event_id }; draw(); return; }
      return refresh();
    }
    draw();
    poll();
  }
  async function refresh() {
    try { st = await api('GET', '/api/layouts/suggestions/status'); } catch (e) { st = { state: 'error', error: e.message }; }
    draw();
    poll();
  }
  function poll() {
    clearTimeout(timer);
    if (busy()) timer = setTimeout(refresh, POLL_MS);
  }

  function onClick(e) {
    const b = e.target.closest('[data-sg]');
    if (!b) return;
    const n = Number(b.dataset.n);
    const act = b.dataset.sg;
    if (act === 'start') start();
    else if (act === 'cancel') api('POST', '/api/layouts/suggestions/cancel').then(s => { st = s; draw(); }).catch(err => demo.say(err.message, true));
    else if (act === 'preview') showPreview(n);
    else if (act === 'use') use(n);
  }

  function draw() {
    const body = host && host.isConnected ? host.querySelector('#sg-body') : null;
    if (!body) return;
    let h = compare();
    if (!st || st.state === 'idle' || (!mine() && !busy())) {
      h += '<p class="demo-muted">Try changed layouts in short simulations of this crowd (a separate exit, a moved or wider door, ' +
        'the busiest booth away from the door, a cordon, a closed dead end…) and see which ones do better. It takes a few minutes; ' +
        'the live demo keeps running.</p><button type="button" class="button demo-small primary" data-sg="start" id="sg-start" title="Build changed layouts from this analysis and test each in short simulations, one at a time.">Suggest better layouts</button>';
    } else if (busy()) {
      const pct = Math.round(100 * (st.progress || 0));
      h += (mine() ? '' : '<p class="demo-muted">Working out suggestions for an earlier run.</p>') +
        '<div class="sg-progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + pct + '" aria-label="Suggested layouts: progress">' +
        '<span style="width:' + pct + '%"></span></div>' +
        '<p class="sg-status" id="sg-status">' + esc(st.current || 'Starting…') + ' · ' + pct + ' %' +
        (fin(st.eta_s) ? ' · about ' + dur(Math.max(5, st.eta_s)) + ' left' : '') + '</p>' +
        '<p class="demo-muted">Each layout runs a short headless simulation of ' + esc(st.people) + ' people, one after the other, ' +
        'so the live demo keeps its pace.</p><button type="button" class="button demo-small" data-sg="cancel" id="sg-cancel" title="Stop testing the candidate layouts.">Cancel</button>';
    } else if (st.state === 'error' || st.state === 'cancelled') {
      h += '<p class="' + (st.state === 'error' ? 'sg-error' : 'demo-muted') + '">' + esc(st.state === 'error' ? st.error : 'Cancelled.') + '</p>' +
        '<button type="button" class="button demo-small" data-sg="start" id="sg-start" title="Work out the suggested layouts again for this run.">Try again</button>';
    } else {
      const list = st.suggestions || [];
      if (!list.length) {
        h += '<p>' + esc(st.current) + '</p>' + (st.tried && st.tried.length ? '<p class="demo-muted">Tried: ' + st.tried.map(t => esc(t.title)).join(' · ') + '.</p>' : '');
      } else {
        h += '<div class="sg-cards">' + list.map(card).join('') + '</div>';
      }
      const t = st.trial || {};
      h += '<p class="demo-muted sg-note">Predicted from short simulations: ' + esc(st.people) + ' people (' +
        esc(st.level ? st.level.charAt(0).toUpperCase() + st.level.slice(1) + ' at Max people ' + st.max_people : 'this run\'s count') + '), ' +
        (t.seeds && t.seeds.length > 1 ? t.seeds.length + ' runs of ' + dur(t.seconds) + ' each per layout' : 'one run of ' + dur(t.seconds) + ' per layout, the same random crowd for each') +
        ' (the first ' + dur(t.warmup_s) + ' fill the room). ' +
        '“Now” is the layout as it is, simulated the same way.</p>';
    }
    body.innerHTML = h;
  }

  function change(row, b, a) {
    const [, , , better, fmt] = row;
    if (!fin(b) || !fin(a)) return '<td>—</td>';
    const d = a - b, scale = Math.max(Math.abs(b), 1e-9);
    const rel = Math.abs(d) / scale;
    let cls = 'sg-same', word = 'same';
    if (rel >= 0.03 && Math.abs(d) > 1e-6) {
      const good = better === 'high' ? d > 0 : d < 0;
      cls = good ? 'sg-better' : 'sg-worse';
      word = (d > 0 ? '+' : '−') + (b !== 0 ? Math.round(rel * 100) + ' %' : fmt(Math.abs(d)));
    }
    return '<td class="' + cls + '">' + word + '</td>';
  }
  function val(r, key) { return key === 'held' ? r.held : (r.metrics || {})[key]; }

  function card(s) {
    const rows = ROWS.map(row => {
      const [key, label, tip, , fmt] = row;
      const b = val(s.before, key), a = val(s.after, key);
      return '<tr><th scope="row" title="' + esc(tip) + '">' + esc(label) + '</th><td>' + (fin(b) ? fmt(b) : '—') +
        (key === 'held' && s.before.target ? ' <span class="demo-muted">of ' + s.before.target + '</span>' : '') + '</td><td>' +
        (fin(a) ? fmt(a) : '—') + '</td>' + change(row, b, a) + '</tr>';
    }).join('');
    return '<article class="sg-card" data-n="' + s.n + '" id="sg-card-' + s.n + '">' +
      '<header class="sg-head"><span class="sg-num">' + s.n + '</span><strong>' + esc(s.title) + '</strong>' +
      '<span class="sg-score" title="Weighted change of the numbers below against the layout as it is (people kept out, door jams, aisle bottleneck, stuck, door queue, crowded time).">' +
      Math.round((1 - s.score) * 100) + ' % better</span></header>' +
      miniMap(s) +
      '<ul class="an-list sg-moves">' + s.moves.map(m => '<li>' + esc(m) + '</li>').join('') + '</ul>' +
      '<table class="demo-table an-table sg-table"><thead><tr><th>Predicted</th><th>Now</th><th>Suggested</th><th>Change</th></tr></thead><tbody>' + rows + '</tbody></table>' +
      '<div class="sg-actions"><button type="button" class="button demo-small" data-sg="preview" data-n="' + s.n + '" title="Close the analysis and draw this layout faintly over the live map.">Preview on map</button>' +
      '<button type="button" class="button demo-small primary" data-sg="use" data-n="' + s.n + '" title="Save it as a new layout (editable in Edit layout) and run the live crowd on it. The running event ends.">Use this layout</button></div>' +
      '</article>';
  }

  // ------------------------------------------------------------ drawing a suggestion
  const asVenue = l => ({ doors: l.doors, barriers: l.barriers, closed: l.closed, blocks: l.obstacles });
  const NORMAL = { top: [0, 1], bottom: [0, -1], left: [1, 0], right: [-1, 0] };
  const doorMid = (d, W, D) => {
    const m = (d.span[0] + d.span[1]) / 2;
    return d.wall === 'top' ? [m, 0] : d.wall === 'bottom' ? [m, D] : d.wall === 'left' ? [0, m] : [W, m];
  };
  function badge(x, y, text, u) {
    const w = text.length * 6.4 + 10;
    return '<g class="sg-badge"><rect x="' + (u(x) - w / 2) + '" y="' + (u(y) - 9) + '" width="' + w + '" height="18" rx="9"/>' +
      '<text x="' + u(x) + '" y="' + (u(y) + 4) + '">' + esc(text) + '</text></g>';
  }
  function arrowLine(from, to, u, cls, head) {
    return '<line x1="' + u(from[0]) + '" y1="' + u(from[1]) + '" x2="' + u(to[0]) + '" y2="' + u(to[1]) + '" class="' + cls + '" marker-end="url(#' + head + ')"/>';
  }
  // the suggestion's moves: arrows for moved booths and doors, "new" for added doors, barriers, closed areas
  function moveMarks(s, W, D, u, head) {
    const l = s.layout, m = s.marks || {};
    let h = '';
    (m.moved || []).forEach(x => { h += arrowLine(x.from, x.to, u, 'sg-move', head); });
    (m.moved_doors || []).forEach(x => { if (Math.hypot(x.to[0] - x.from[0], x.to[1] - x.from[1]) > 0.3) h += arrowLine(x.from, x.to, u, 'sg-move', head); });
    // a door's badge sits 0.7 m inside the room, clear of its arrows
    const spot = d => { const p = doorMid(d, W, D), n = NORMAL[d.wall]; return [p[0] + n[0] * 0.7, Math.min(D - 0.3, Math.max(0.3, p[1] + n[1] * 0.7))]; };
    const clampX = x => Math.min(W - 0.6, Math.max(0.6, x));
    (m.new_doors || []).forEach(i => { const p = spot(l.doors[i]); h += badge(clampX(p[0]), p[1], 'new ' + l.doors[i].role, u); });
    (m.role_changed || []).forEach(i => { const p = spot(l.doors[i]); h += badge(clampX(p[0]), p[1], 'now ' + l.doors[i].role, u); });
    (m.moved_doors || []).forEach(x => { const d = l.doors[x.door]; const p = spot(d); h += badge(clampX(p[0]), p[1], (d.span[1] - d.span[0]).toFixed(1) + ' m ' + (d.role === 'both' ? 'door' : d.role), u); });
    (m.new_barriers || []).forEach(i => { const q = l.barriers[i].points; h += badge((q[0][0] + q[q.length - 1][0]) / 2, (q[0][1] + q[q.length - 1][1]) / 2 - 0.25, 'new cordon', u); });
    (m.new_closed || []).forEach(i => { const r = l.closed[i]; h += badge((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, 'closed', u); });
    return h;
  }
  const defs = id => '<defs><marker id="' + id + '" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0 0L10 5L0 10Z" class="sg-arrowhead"/></marker></defs>';

  function miniMap(s) {
    const v = demo.venue;
    if (!v) return '';
    const W = v.room.width, D = v.room.depth, S = 40, u = m => Math.round(m * S * 10) / 10;
    const l = s.layout;
    let h = '<svg class="sg-map" viewBox="-14 -14 ' + (u(W) + 28) + ' ' + (u(D) + 28) + '" role="img" aria-label="Map of suggestion ' + s.n + '">' + defs('sg-head-' + s.n) +
      '<rect x="0" y="0" width="' + u(W) + '" height="' + u(D) + '" class="an-floor"/>';
    const moved = new Set((s.marks.moved || []).map(x => x.id));
    l.booths.forEach(b => {
      const a = b.area, t = b.table;
      h += '<rect x="' + u(a[0]) + '" y="' + u(a[1]) + '" width="' + u(a[2] - a[0]) + '" height="' + u(a[3] - a[1]) + '" class="an-area"/>' +
        '<rect x="' + u(t[0]) + '" y="' + u(t[1]) + '" width="' + u(t[2] - t[0]) + '" height="' + u(t[3] - t[1]) + '" class="sg-tbl' + (moved.has(b.id) ? ' sg-moved' : '') + '"><title>' + esc(b.name) + '</title></rect>' +
        '<text x="' + u((a[0] + a[2]) / 2) + '" y="' + (u((a[1] + a[3]) / 2) + 3) + '" class="an-label sg-label">' + esc(b.name) + '</text>';
    });
    if (l.stage) h += '<rect x="' + u(l.stage[0]) + '" y="' + u(l.stage[1]) + '" width="' + u(l.stage[2] - l.stage[0]) + '" height="' + u(l.stage[3] - l.stage[1]) + '" class="an-solid"><title>Stage</title></rect>';
    if (window.LocusLayoutDraw) h += LocusLayoutDraw.marks(asVenue(l), W, D, u, { prefix: 'sg', labels: false });
    h += moveMarks(s, W, D, u, 'sg-head-' + s.n) + '</svg>';
    return h;
  }

  // ------------------------------------------------------------ preview on the live map
  function overlay() {
    const map = $('demo-map');
    if (!map) return null;
    let g = $('demo-l-suggest');
    if (!g) {
      g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
      g.id = 'demo-l-suggest';
      g.setAttribute('class', 'sg-overlay');
      map.append(g);
    }
    return g;
  }
  function banner(text, n) {
    let b = $('sg-banner');
    const wrap = document.querySelector('#page-demo .demo-map-wrap');
    if (!b && wrap) {
      b = document.createElement('div');
      b.id = 'sg-banner';
      b.className = 'sg-banner';
      b.setAttribute('role', 'status');
      wrap.append(b);
      b.addEventListener('click', e => {
        const t = e.target.closest('[data-sgb]');
        if (!t) return;
        if (t.dataset.sgb === 'use') use(preview);
        else if (t.dataset.sgb === 'back') { clearPreview(); if (window.LocusAnalysis) window.LocusAnalysis.reopen(); }
        else clearPreview();
      });
    }
    if (!b) return;
    b.hidden = false;
    b.innerHTML = '<span><strong>Preview · suggestion ' + n + '</strong> ' + esc(text) + '</span>' +
      '<button type="button" class="button demo-small primary" data-sgb="use" id="sg-banner-use" title="Save this suggestion as a new layout and run the live crowd on it.">Use this layout</button>' +
      '<button type="button" class="button demo-small" data-sgb="back" title="Close the preview and open the analysis again.">Back to analysis</button>' +
      '<button type="button" class="button demo-small" data-sgb="close" id="sg-banner-close" title="Remove the suggestion from the map.">Close preview</button>';
  }
  function find(n) { return ((st && st.suggestions) || []).find(s => s.n === n); }

  function showPreview(n) {
    const s = find(n), v = demo.venue, g = overlay();
    if (!s || !v || !g) return;
    const W = v.room.width, D = v.room.depth, u = m => Math.round(m * 100 * 10) / 10;   // as demo.js: 100 units per metre
    const l = s.layout;
    let h = defs('sg-head-live');
    l.booths.forEach(b => {
      const a = b.area, t = b.table;
      h += '<rect x="' + u(a[0]) + '" y="' + u(a[1]) + '" width="' + u(a[2] - a[0]) + '" height="' + u(a[3] - a[1]) + '" rx="6" class="sg-p-area"/>' +
        '<rect x="' + u(t[0]) + '" y="' + u(t[1]) + '" width="' + u(t[2] - t[0]) + '" height="' + u(t[3] - t[1]) + '" rx="5" class="sg-p-table"><title>' + esc(b.name) + ' (suggested place)</title></rect>';
    });
    if (window.LocusLayoutDraw) h += '<g class="sg-p-marks">' + LocusLayoutDraw.marks(asVenue(l), W, D, u, { prefix: 'sgp', labels: false }) + '</g>';
    h += moveMarks(s, W, D, u, 'sg-head-live');
    g.innerHTML = h;
    preview = n;
    banner(s.title + ' — drawn in violet over the live map.', n);
    if (window.LocusAnalysis) window.LocusAnalysis.close();
  }
  function clearPreview() {
    const g = $('demo-l-suggest');
    if (g) g.innerHTML = '';
    const b = $('sg-banner');
    if (b) b.hidden = true;
    preview = 0;
  }

  async function use(n) {
    const s = find(n);
    if (!s) return;
    if (!window.confirm('Use suggestion ' + n + ' (' + s.title + ')? It is saved as a new layout you can edit in Edit layout, and the live crowd restarts on it at the entrances. The running event ends and its reports are kept.')) return;
    try {
      const r = await api('POST', '/api/layouts/suggestions/use', { n });
      clearPreview();
      if (window.LocusAnalysis) window.LocusAnalysis.close();
      await demo.reloadVenue();
      demo.say('Saved as ' + r.name + '. The live crowd now uses it and restarts at the entrances. Run it, then Stop & analyse to compare with this run.', false);
      st = await api('GET', '/api/layouts/suggestions/status');
    } catch (e) { demo.say(e.message, true); }
  }

  // ------------------------------------------------------------ after a suggestion was used: this run against the one before
  // runs differ in length: times are shown as a share of each run, counts per 10 minutes
  const TIMES = new Set(['door_jam_s', 'bottleneck_s', 'above2_s']);
  function compare() {
    const ap = st && st.applied;
    if (!ap || !data || !data.metrics || !ap.previous || !data.meta || data.event_id === ap.from_event || data.meta.venue !== ap.title) return '';
    const prev = ap.previous, now = data.metrics;
    const d0 = prev.duration_s, d1 = data.analysis && data.analysis.duration_s;
    const norm = (m, key, d) => {
      const v = m[key];
      if (!fin(v) || !fin(d) || d <= 0) return v;
      return TIMES.has(key) ? v / d : key === 'stuck' ? v * 600 / d : v;
    };
    const show = (key, v, fmt) => !fin(v) ? '—' : TIMES.has(key) ? Math.round(v * 100) + ' % of the run' : key === 'stuck' ? v.toFixed(0) + ' per 10 min' : fmt(v);
    const rows = ROWS.filter(r => r[0] !== 'held').map(row => {
      const [key, label, tip, , fmt] = row;
      const a = norm(prev, key, d0), b = norm(now, key, d1);
      return '<tr><th scope="row" title="' + esc(tip) + '">' + esc(label) + '</th><td>' + show(key, a, fmt) + '</td><td>' +
        show(key, b, fmt) + '</td>' + change(row, a, b) + '</tr>';
    }).join('');
    return '<div class="sg-compare" id="sg-compare"><p><strong>This run used suggestion ' + esc(ap.n) + '</strong> (' + esc(ap.name) + '). Against the run before the change (' +
      dur(d0) + ' then, ' + dur(d1) + ' now; times as a share of each run):</p>' +
      '<table class="demo-table an-table sg-table"><thead><tr><th>Measured</th><th>Before</th><th>This run</th><th>Change</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
  }

  window.LocusSuggest = { mount, refresh, preview: showPreview, clearPreview, status: () => st };
})();
