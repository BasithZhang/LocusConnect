// Crowd Companion: the attendee app (Phase 2), driven by a simulated venue run (GET /api/companion/data?run=…,
// made by scripts/venue_live.py). The visitor's position comes from one simulated person's track (or a point clicked on
// the map); everything the app shows is computed from what the fog node knows at that moment.
(() => {
  'use strict';
  const page = document.getElementById('page-companion');
  if (!page) return;
  const NS = 'http://www.w3.org/2000/svg';
  const $ = id => document.getElementById(id);
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const num = (v, d = 0) => v === null || v === undefined || !Number.isFinite(+v) ? '—' : (+v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d });
  const mmss = s => !Number.isFinite(s) ? '—' : Math.floor(s / 60) + ':' + String(Math.round(s % 60)).padStart(2, '0');
  const svgEl = (tag, attrs, parent, text) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (text !== undefined) e.textContent = text; if (parent) parent.append(e); return e; };
  const WALK_MS = 1.2;
  const CAT_ICON = { food: '🍜', drinks: '🧋', games: '🎯', tech: '🤖', crafts: '🧵', sponsor: '★' };
  const LEVEL = [{ k: 'quiet', label: 'Quiet', color: '#0E9488' }, { k: 'moderate', label: 'Moderate', color: '#D97706' }, { k: 'busy', label: 'Busy', color: '#DC5A40' }];

  let runs = [], D = null, runId = null, fi = 0, playing = false, timer = null, speed = 10;
  let me = 0, custom = null, friends = [], meeting = null, interests = new Set(['food', 'drinks']), access = false;
  let tab = 'map', dest = null, routes = null, sheet = null, zoomWide = false, pickMode = null, sent = [];
  let walk = null, G = null;
  // position-triggered features: proximity cards, zone welcome, stamp rally, wallet (offers, queue, orders, saved)
  const PROX_M = 8, STAMP_M = 5.5, STAMP_FRAMES = 2, STAMP_GOAL = 5, TOAST_FRAMES = 3;
  let notified = new Set(), inbox = [], unread = 0, toast = null, lastZone = null, nearRun = new Map(), stamps = new Map();
  let coupons = new Map(), saved = new Set(), queues = new Map(), orders = [], prox = true, proxMine = false, viewed = new Set(), ordering = null;
  function resetEngage() { notified = new Set(); inbox = []; unread = 0; toast = null; lastZone = null; nearRun = new Map(); stamps = new Map(); coupons = new Map(); saved = new Set(); queues = new Map(); orders = []; viewed = new Set(); ordering = null; }
  const boothById = id => D.booths.find(b => b.id === id);
  function push(n) { n.id = inbox.length + 1; n.t = nowT(); n.until = fi + TOAST_FRAMES; inbox.unshift(n); unread++; toast = n; }
  function engageAt(f) {
    // everything the app reacts to at frame f, from the visitor's position
    const p = position(f), t = D.times[f];
    if (!p) return;
    const z = zoneAt(p[0], p[1]);
    if (z && z.id !== lastZone) {
      if (lastZone !== null && (z.kind === 'stalls' || z.kind === 'stage')) {
        const here = D.booths.filter(b => inZone(b.c[0], b.c[1], z) || dist(b.c, z.c) < 25);
        const mine = here.filter(b => interests.has(b.category));
        const lv = LEVEL[level(D.zone_frames[f][D.zones.indexOf(z)])].label.toLowerCase();
        push({ kind: 'zone', icon: '⌂', title: 'Welcome to ' + z.name, text: (z.kind === 'stage' ? 'Stage area' : here.length + ' booths here') + (mine.length ? ', ' + mine.length + ' match your interests' : '') + '. It is ' + lv + ' right now.' });
      }
      lastZone = z.id;
    }
    if (prox) {
      const near = D.booths.filter(b => !notified.has(b.id) && dist(b.c, p) < PROX_M && (!proxMine || interests.has(b.category))).sort((a, b) => dist(a.c, p) - dist(b.c, p));
      if (near.length) {
        const b = near[0], bf = D.booth_frames[f][D.booths.indexOf(b)] || [0, 0, 0];
        notified.add(b.id);
        push({ kind: 'booth', booth: b.id, icon: CAT_ICON[b.category] || '•', title: b.name, text: (b.offer ? b.offer + ' · ' : '') + (bf[1] ? 'wait about ' + Math.max(1, Math.round(bf[2])) + ' min' : 'no queue') });
      }
    }
    if (!custom) {
      for (const b of D.booths) {
        const run = dist(b.c, p) < STAMP_M ? (nearRun.get(b.id) || 0) + 1 : 0;
        nearRun.set(b.id, run);
        if (run >= STAMP_FRAMES && !stamps.has(b.id)) {
          stamps.set(b.id, t);
          push({ kind: 'stamp', booth: b.id, icon: '✓', title: 'Stamp collected: ' + b.name, text: stamps.size + ' of ' + STAMP_GOAL + ' for the rally reward.' });
          if (stamps.size === STAMP_GOAL) push({ kind: 'reward', icon: '★', title: 'Stamp rally complete!', text: 'Show this at the info desk or Sponsor Lounge for a free drink.' });
        }
      }
    }
    for (const [id, q] of queues) if (!q.called && t >= q.ready) { q.called = true; const b = boothById(id); push({ kind: 'turn', booth: id, icon: '⏱', title: 'Your turn at ' + b.name, text: 'Walk over now (' + Math.round(dist(b.c, p)) + ' m). Your place is held for 3 minutes.' }); }
    for (const o of orders) if (!o.called && t >= o.ready) { o.called = true; const b = boothById(o.booth); push({ kind: 'order', booth: o.booth, icon: '🛍', title: 'Order ready at ' + b.name, text: 'Pick-up code ' + o.code + ' · ' + Math.round(dist(b.c, p)) + ' m away.' }); }
  }
  function silentSync() {
    // after a jump in time: mark what is around as already seen, rebuild stamps from the track, no pop-ups
    const p = position();
    toast = null;
    if (!p) return;
    const z = zoneAt(p[0], p[1]); lastZone = z ? z.id : null;
    D.booths.forEach(b => { if (dist(b.c, p) < PROX_M) notified.add(b.id); });
    if (!custom) { stamps = new Map(); [...visited().keys()].forEach(id => stamps.set(id, nowT())); nearRun = new Map(); }
  }
  function code() { return Math.random().toString(36).slice(2, 7).toUpperCase(); }
  function act(kind, b, extra = {}) { send({ kind, booth: b.id, ...extra }, null); }

  // ------------------------------------------------------------------ geometry helpers
  const zc = col => D.zone_cols.indexOf(col);
  function inRing(x, y, r) { let c = false; for (let i = 0, j = r.length - 1; i < r.length; j = i++) { const [xi, yi] = r[i], [xj, yj] = r[j]; if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) c = !c; } return c; }
  function inZone(x, y, z) { return z.rings.some(r => inRing(x, y, r.outer) && !(r.holes || []).some(h => inRing(x, y, h))); }
  function zoneAt(x, y) { const order = [...D.zones].sort((a, b) => a.area_m2 - b.area_m2); return order.find(z => inZone(x, y, z)) || null; }
  const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
  function position(f = fi) { if (custom) return custom; const tr = D.tracks[me]; if (!tr) return null; for (let k = f; k >= 0; k--) if (tr.xy[k]) return k === f ? tr.xy[k] : null; return null; }
  function trackAt(v, f = fi) { const tr = D.tracks[v]; return tr ? tr.xy[f] : null; }
  function cellCounts(f = fi) { const m = new Map(), a = D.cell_frames[f] || []; for (let i = 0; i < a.length; i += 3) m.set(a[i] + ',' + a[i + 1], a[i + 2]); return m; }
  function level(zf) { const dens = zf[zc('density')], cr = zf[zc('crowded_cells')]; return cr >= 3 || dens >= 1.0 ? 2 : cr >= 1 || dens >= 0.4 ? 1 : 0; }
  function boothFrame(b) { const k = D.booths.indexOf(b); return D.booth_frames[fi] && D.booth_frames[fi][k] ? D.booth_frames[fi][k] : [0, 0, 0]; }

  // ------------------------------------------------------------------ routing (A* on the 1 m walkable grid)
  function buildGrid() {
    const g = D.grid, bytes = atob(g.walk), n = g.w * g.h;
    walk = new Uint8Array(n);
    for (let i = 0; i < n; i++) walk[i] = (bytes.charCodeAt(i >> 3) >> (7 - (i & 7))) & 1;
    G = g;
  }
  const idx = (cx, cy) => (cy - G.y0) * G.w + (cx - G.x0);
  function snap(p) {
    let cx = Math.floor(p[0]), cy = Math.floor(p[1]);
    for (let r = 0; r < 30; r++) for (let dx = -r; dx <= r; dx++) for (let dy = -r; dy <= r; dy++) {
      if (Math.max(Math.abs(dx), Math.abs(dy)) !== r) continue;
      const x = cx + dx, y = cy + dy;
      if (x >= G.x0 && y >= G.y0 && x < G.x0 + G.w && y < G.y0 + G.h && walk[idx(x, y)]) return [x, y];
    }
    return null;
  }
  function astar(from, to, cost) {
    const s = snap(from), t = snap(to);
    if (!s || !t) return null;
    const N = G.w * G.h, gS = new Float64Array(N).fill(Infinity), prev = new Int32Array(N).fill(-1), done = new Uint8Array(N);
    const heap = [];
    const push = (i, f) => { heap.push([f, i]); let k = heap.length - 1; while (k) { const p = (k - 1) >> 1; if (heap[p][0] <= heap[k][0]) break; [heap[p], heap[k]] = [heap[k], heap[p]]; k = p; } };
    const pop = () => { const top = heap[0], last = heap.pop(); if (heap.length) { heap[0] = last; let k = 0; for (;;) { const l = 2 * k + 1, r = l + 1; let m = k; if (l < heap.length && heap[l][0] < heap[m][0]) m = l; if (r < heap.length && heap[r][0] < heap[m][0]) m = r; if (m === k) break; [heap[m], heap[k]] = [heap[k], heap[m]]; k = m; } } return top; };
    const si = idx(s[0], s[1]), ti = idx(t[0], t[1]), tx = t[0], ty = t[1];
    gS[si] = 0; push(si, 0);
    const D8 = [[1, 0, 1], [-1, 0, 1], [0, 1, 1], [0, -1, 1], [1, 1, 1.414], [1, -1, 1.414], [-1, 1, 1.414], [-1, -1, 1.414]];
    while (heap.length) {
      const [, i] = pop();
      if (done[i]) continue;
      done[i] = 1;
      if (i === ti) break;
      const cx = i % G.w + G.x0, cy = Math.floor(i / G.w) + G.y0;
      for (const [dx, dy, L] of D8) {
        const x = cx + dx, y = cy + dy;
        if (x < G.x0 || y < G.y0 || x >= G.x0 + G.w || y >= G.y0 + G.h) continue;
        const j = idx(x, y);
        if (!walk[j] || done[j]) continue;
        if (dx && dy && (!walk[idx(cx + dx, cy)] || !walk[idx(cx, cy + dy)])) continue;
        const c = cost(x, y);
        if (!Number.isFinite(c)) continue;
        const ng = gS[i] + L * c;
        if (ng < gS[j]) { gS[j] = ng; prev[j] = i; push(j, ng + Math.hypot(x - tx, y - ty)); }
      }
    }
    if (prev[ti] < 0 && ti !== si) return null;
    const path = [];
    for (let k = ti; k >= 0; k = prev[k]) { path.push([k % G.w + G.x0 + 0.5, Math.floor(k / G.w) + G.y0 + 0.5]); if (k === si) break; }
    return path.reverse();
  }
  function routeStats(path, cells) {
    if (!path) return null;
    let len = 0, crowded = 0, people = 0;
    for (let i = 1; i < path.length; i++) len += dist(path[i - 1], path[i]);
    const seen = new Set();
    for (const p of path) {
      for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) {
        const k = (Math.floor(p[0]) + dx) + ',' + (Math.floor(p[1]) + dy);
        if (seen.has(k)) continue; seen.add(k);
        const n = cells.get(k) || 0; people += n; if (n >= 4) crowded++;
      }
    }
    return { path, len, min: len / WALK_MS / 60, crowded, people };
  }
  function planRoutes(target) {
    const p = position();
    if (!p || !target) return null;
    const cells = cellCounts();
    const near = (x, y) => { let n = 0; for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) n += cells.get((x + dx) + ',' + (y + dy)) || 0; return n; };
    const shortest = routeStats(astar(p, target, () => 1), cells);
    const calm = routeStats(astar(p, target, (x, y) => { const n = cells.get(x + ',' + y) || 0, a = near(x, y); if (access && n >= 3) return Infinity; return 1 + (access ? 2 : 1) * (0.6 * a + 2 * Math.max(0, n - 1)); }), cells);
    return { shortest, calm };
  }

  // ------------------------------------------------------------------ advice
  function nowT() { return D.times[fi]; }
  function zf(z) { return D.zone_frames[fi][D.zones.indexOf(z)]; }
  function alerts() {
    const out = [], p = position(), t = nowT();
    if (!p) return out;
    const evac = D.moments.find(m => m.kind === 'evacuation');
    if (evac && t >= evac.t) {
      const ex = exits().sort((a, b) => dist(a.c, p) - dist(b.c, p))[0];
      out.push({ lvl: 3, icon: '⚠', title: 'Evacuation: please leave now', text: ex ? 'Walk calmly to ' + ex.name + ' (' + Math.round(dist(ex.c, p)) + ' m). Follow the staff. The calm route is on the map.' : 'Follow the staff to the nearest exit.', act: ex ? { route: ex.c, label: ex.name } : null });
    }
    const cells = cellCounts();
    let hot = 0;
    const cx = Math.floor(p[0]), cy = Math.floor(p[1]);
    for (let dx = -4; dx <= 4; dx++) for (let dy = -4; dy <= 4; dy++) if ((cells.get((cx + dx) + ',' + (cy + dy)) || 0) >= 5) hot++;
    const z = zoneAt(p[0], p[1]);
    if (hot >= 2) {
      const calmZ = quietestZone(p, zz => zz !== z);
      out.push({ lvl: 2, icon: '▲', title: 'Very crowded around you', text: hot + ' spots within 4 m hold 5 or more people per m². Keep moving and give others space' + (calmZ ? '; it is quieter at ' + calmZ.name + ' (' + Math.round(dist(calmZ.c, p)) + ' m).' : '.'), act: calmZ ? { route: calmZ.c, label: calmZ.name } : null });
    }
    if (z) {
      const f = zf(z), w = f[zc('wbgt')], db = f[zc('db')];
      if (w >= 28) {
        const cool = coolestZone(p);
        out.push({ lvl: w >= 31 ? 2 : 1, icon: '☀', title: 'Heat: ' + bandOf(w) + ' (WBGT ' + w.toFixed(1) + ' °C)', text: 'Drink water and rest in the shade' + (cool && cool !== z && zf(cool)[zc('wbgt')] <= w - 1 ? '. Coolest nearby: ' + cool.name + ' (WBGT ' + zf(cool)[zc('wbgt')].toFixed(1) + ' °C, ' + Math.round(dist(cool.c, p)) + ' m).' : '.'), act: cool && cool !== z && zf(cool)[zc('wbgt')] <= w - 1 ? { route: cool.c, label: cool.name } : null });
      }
      if (db >= 95) {
        const q = quietZoneSound(p);
        out.push({ lvl: db >= 100 ? 2 : 1, icon: '♪', title: 'Loud here: about ' + Math.round(db) + ' dB', text: 'Above 100 dB for long is harmful (WHO). Ear plugs are at the info desk' + (q ? '; quiet zone: ' + q.name + ' (' + Math.round(zf(q)[zc('db')]) + ' dB, ' + Math.round(dist(q.c, p)) + ' m).' : '.'), act: q ? { route: q.c, label: q.name } : null });
      }
    }
    for (const m of D.moments.filter(m => m.kind === 'show')) {
      const dtm = m.t - t;
      if (dtm > 0 && dtm <= 600) {
        const spot = bestStageSpot();
        out.push({ lvl: 0, icon: '♫', title: 'Show starts in ' + Math.ceil(dtm / 60) + ' min', text: 'Main stage at ' + mmss(m.t) + '.' + (spot ? ' Most space now: the ' + spot.side + ' side of the audience area.' : ''), act: spot ? { route: spot.c, label: 'stage, ' + spot.side + ' side' } : null });
      } else if (dtm <= 0 && dtm > -120 && !(evac && t >= evac.t)) {
        const spot = bestStageSpot();
        out.push({ lvl: 0, icon: '♫', title: 'The show has started', text: spot ? 'Most space: the ' + spot.side + ' side of the audience area.' : 'Main stage.', act: spot ? { route: spot.c, label: 'stage, ' + spot.side + ' side' } : null });
      }
    }
    return out.sort((a, b) => b.lvl - a.lvl);
  }
  const bandOf = w => (D.assumptions.wbgt_bands.find(b => w < b[0]) || [0, 'danger'])[1];
  const exits = () => D.geometry.layout.filter(e => e.type === 'exit' && e.part !== 'audience').map(e => ({ name: 'Exit ' + e.id.split('_').pop(), c: ringC(e.rings[0].outer) }));
  function ringC(r) { const n = r.length - (r[0][0] === r.at(-1)[0] && r[0][1] === r.at(-1)[1] ? 1 : 0); let x = 0, y = 0; for (let i = 0; i < n; i++) { x += r[i][0]; y += r[i][1]; } return [x / n, y / n]; }
  function quietestZone(p, ok = () => true) { return D.zones.filter(z => z.kind !== 'exit' && z.kind !== 'entrance' && ok(z)).map(z => ({ z, s: level(zf(z)) * 100 + dist(z.c, p) / 10 })).sort((a, b) => a.s - b.s).map(o => o.z)[0]; }
  function coolestZone(p) { return D.zones.map(z => ({ z, s: zf(z)[zc('wbgt')] + dist(z.c, p) / 60 + level(zf(z)) })).sort((a, b) => a.s - b.s)[0]?.z; }
  function quietZoneSound(p) { return D.zones.filter(z => zf(z)[zc('db')] < 75).sort((a, b) => dist(a.c, p) - dist(b.c, p))[0]; }
  function bestStageSpot() {
    const st = D.geometry.layout.find(e => e.type === 'stage' && e.part === 'footprint'), aud = D.zones.find(z => z.kind === 'stage');
    if (!st || !aud) return null;
    const sc = ringC(st.rings[0].outer), cells = cellCounts();
    const pts = aud.rings.flatMap(r => r.outer), xs = pts.map(q => q[0]), x0 = Math.min(...xs), x1 = Math.max(...xs), ys = pts.map(q => q[1]), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const thirds = [0, 1, 2].map(i => ({ side: ['left', 'centre', 'right'][i], n: 0, cells: 0, sx: 0, sy: 0 }));
    for (let x = Math.floor(x0); x < x1; x++) for (let y = Math.floor(y0); y < y1; y++) {
      if (!inZone(x + .5, y + .5, aud)) continue;
      const i = Math.min(2, Math.floor((x + .5 - x0) / (x1 - x0) * 3));
      thirds[i].n += cells.get(x + ',' + y) || 0; thirds[i].cells++; thirds[i].sx += x + .5; thirds[i].sy += y + .5;
    }
    const best = thirds.filter(o => o.cells).sort((a, b) => a.n / a.cells - b.n / b.cells)[0];
    return best ? { side: best.side, c: [best.sx / best.cells, best.sy / best.cells], sc } : null;
  }
  function visited() {
    const out = new Map();
    D.booths.forEach(b => { let run = 0, hit = false; for (let k = 0; k <= fi; k++) { const p = custom ? null : trackAt(me, k); if (p && dist(p, b.c) < 5.5) { run++; if (run >= 2) hit = true; } else run = 0; } if (hit) out.set(b.id, true); });
    return out;
  }
  function tour() {
    const p = position();
    if (!p) return [];
    const seen = visited();
    let cand = D.booths.filter(b => interests.has(b.category) && !seen.has(b.id)).map(b => ({ b, f: boothFrame(b) }));
    cand = cand.sort((a, b) => (a.f[2] + dist(a.b.c, p) / WALK_MS / 60) - (b.f[2] + dist(b.b.c, p) / WALK_MS / 60)).slice(0, 6);
    const out = [];
    let here = p;
    while (out.length < 3 && cand.length) {
      cand.sort((a, b) => (dist(a.b.c, here) / WALK_MS / 60 + a.f[2]) - (dist(b.b.c, here) / WALK_MS / 60 + b.f[2]));
      const n = cand.shift(); out.push({ ...n, walk: dist(n.b.c, here) / WALK_MS / 60 }); here = n.b.c;
    }
    return out;
  }

  // ------------------------------------------------------------------ map
  function ringD(r) { return 'M' + r.map(q => q[0].toFixed(1) + ' ' + (-q[1]).toFixed(1)).join('L') + 'Z'; }
  function drawMap(host) {
    const p = position(), b = D.geometry.bounds;
    let vb;
    if (zoomWide || !p) vb = [b[0], -b[3], b[2] - b[0], b[3] - b[1]];
    else vb = [p[0] - 30, -p[1] - 42, 60, 84];
    const svg = svgEl('svg', { viewBox: vb.map(v => v.toFixed(1)).join(' '), class: 'cc-map', role: 'img', 'aria-label': 'Venue map around you' });
    host.append(svg);
    for (const bd of D.geometry.buildings || []) svgEl('path', { d: ringD(bd.outer), class: 'cc-bld' }, svg);
    svgEl('path', { d: D.geometry.walkable.map(r => ringD(r.outer) + (r.holes || []).map(ringD).join('')).join(''), class: 'cc-walk', 'fill-rule': 'evenodd' }, svg);
    for (const z of D.zones) {
      if (z.kind === 'entrance' || z.kind === 'exit') continue;
      const lv = level(zf(z));
      svgEl('path', { d: z.rings.map(r => ringD(r.outer) + (r.holes || []).map(ringD).join('')).join(''), fill: LEVEL[lv].color, 'fill-opacity': [0.06, 0.13, 0.2][lv], stroke: 'none', 'fill-rule': 'evenodd' }, svg);
    }
    const cells = D.cell_frames[fi] || [];
    for (let i = 0; i < cells.length; i += 3) if (cells[i + 2] >= 4) svgEl('rect', { x: cells[i], y: -(cells[i + 1] + 1), width: 1, height: 1, class: 'cc-hot' }, svg);
    for (const e of D.geometry.layout) {
      if (e.type === 'booth') continue;
      svgEl('path', { d: e.rings.map(r => ringD(r.outer)).join(''), class: 'cc-' + e.type + (e.part === 'audience' ? '-aud' : '') }, svg);
      if (e.part !== 'audience' && e.type !== 'stage') { const c = ringC(e.rings[0].outer); svgEl('text', { x: c[0], y: -c[1] + 3.2, class: 'cc-gate', 'text-anchor': 'middle' }, svg, (e.type === 'entrance' ? 'In ' : 'Exit ') + e.id.split('_').pop()); }
    }
    for (const bo of D.booths) {
      const g = svgEl('g', { class: 'cc-booth' + (dest && dest.id === bo.id ? ' is-dest' : '') + (interests.has(bo.category) ? ' is-match' : ''), tabindex: 0, role: 'button', 'aria-label': bo.name }, svg);
      svgEl('path', { d: ringD(bo.ring) }, g);
      svgEl('text', { x: bo.c[0], y: -bo.c[1] + 1.1, 'text-anchor': 'middle' }, g, CAT_ICON[bo.category] || '•');
      const open = () => { openSheet(bo); render(); };
      g.addEventListener('click', ev => { ev.stopPropagation(); if (!pickMode) open(); });
      g.addEventListener('keydown', ev => { if (ev.key === 'Enter') open(); });
    }
    if (routes) {
      if (routes.shortest) svgEl('path', { d: 'M' + routes.shortest.path.map(q => q[0] + ' ' + -q[1]).join('L'), class: 'cc-route-short' }, svg);
      if (routes.calm) svgEl('path', { d: 'M' + routes.calm.path.map(q => q[0] + ' ' + -q[1]).join('L'), class: 'cc-route-calm' }, svg);
    }
    if (meeting) { svgEl('path', { d: `M${meeting[0]} ${-meeting[1]}v-4l3 1.2l-3 1.2`, class: 'cc-flag' }, svg); }
    friends.forEach((v, i) => { const q = trackAt(v); if (q) { svgEl('circle', { cx: q[0], cy: -q[1], r: 1.3, class: 'cc-friend', fill: ['#e87ba4', '#1baf7a', '#eda100'][i % 3] }, svg); svgEl('text', { x: q[0] + 1.8, y: -q[1] + .6, class: 'cc-flabel' }, svg, D.tracks[v].id); } });
    if (p) { svgEl('circle', { cx: p[0], cy: -p[1], r: 4, class: 'cc-me-halo' }, svg); svgEl('circle', { cx: p[0], cy: -p[1], r: 1.4, class: 'cc-me' }, svg); }
    svg.addEventListener('click', ev => {
      if (!pickMode) return;
      const pt = svg.createSVGPoint(); pt.x = ev.clientX; pt.y = ev.clientY;
      const q = pt.matrixTransform(svg.getScreenCTM().inverse()), xy = [+q.x.toFixed(1), +(-q.y).toFixed(1)];
      if (pickMode === 'me') { custom = xy; $('cc-you').value = 'custom'; }
      if (pickMode === 'meet') meeting = xy;
      pickMode = null; routes = dest ? planRoutes(dest.c) : null; render(); renderSide();
    });
  }

  // ------------------------------------------------------------------ app screens
  function card(bo, extra = '') {
    const f = boothFrame(bo), p = position(), d = p ? dist(bo.c, p) : null;
    const lv = f[0] >= 12 ? 2 : f[0] >= 5 ? 1 : 0;
    return '<article class="cc-card" data-booth="' + esc(bo.id) + '"><header><span class="cc-ico">' + (CAT_ICON[bo.category] || '•') + '</span><div><strong>' + esc(bo.name) + '</strong><small>' + esc(bo.category_label || '') + (d !== null ? ' · ' + Math.round(d) + ' m · ' + Math.max(1, Math.round(d / WALK_MS / 60)) + ' min walk' : '') + '</small></div></header>' +
      '<p>' + esc(bo.description || '') + '</p>' +
      '<div class="cc-meta"><span class="cc-lvl" style="--c:' + LEVEL[lv].color + '"><i></i>' + LEVEL[lv].label + ' · ' + f[0] + ' near</span><span>Wait ≈ ' + (f[1] ? Math.max(1, Math.round(f[2])) + ' min' : 'none') + '</span>' + (ratings[bo.id] ? '<span>★ ' + ratings[bo.id].mean.toFixed(1) + ' (' + ratings[bo.id].n + ')</span>' : '') + '</div>' +
      (bo.offer ? '<div class="cc-offer">' + esc(bo.offer) + '</div>' : '') + extra + '</article>';
  }
  function menu(bo) { return bo.menu && bo.menu.length ? '<ul class="cc-menu">' + bo.menu.map(m => '<li><span>' + esc(m.item) + '</span><b>' + (m.price_twd ? 'NT$' + m.price_twd : 'free') + '</b></li>').join('') + '</ul>' : ''; }
  let ratings = {};

  function render() {
    const app = $('cc-app');
    if (!D || !app) return;
    const p = position(), t = nowT(), al = alerts();
    const z = p ? zoneAt(p[0], p[1]) : null;
    app.innerHTML = '';
    const head = document.createElement('div');
    head.className = 'cc-head';
    head.innerHTML = '<div><strong>Crowd Companion</strong><small>' + esc(D.location || '') + '</small></div><div class="cc-clock">' + mmss(t) + '</div>';
    app.append(head);
    if (al.length && al[0].lvl >= 2) {
      const b = document.createElement('button'); b.type = 'button';
      b.className = 'cc-banner lvl' + al[0].lvl; b.innerHTML = '<span>' + al[0].icon + '</span><div><strong>' + esc(al[0].title) + '</strong><small>' + esc(al[0].text) + '</small></div>';
      b.addEventListener('click', () => { if (al[0].act) goTo(al[0].act.route, al[0].act.label); });
      app.append(b);
    }
    const body = document.createElement('div');
    body.className = 'cc-body';
    app.append(body);
    if (toast && p) {
      const tb = toast.booth ? boothById(toast.booth) : null;
      const tt = document.createElement('div');
      tt.className = 'cc-toast k-' + toast.kind;
      tt.setAttribute('role', 'status');
      const btns = [];
      if (toast.kind === 'booth') { btns.push('<button type="button" class="cc-btn" data-t="view">View</button>'); if (tb && tb.offer) btns.push('<button type="button" class="cc-btn ghost" data-t="coupon">' + (coupons.has(tb.id) ? 'Offer saved' : 'Save offer') + '</button>'); }
      if (toast.kind === 'turn' || toast.kind === 'order') btns.push('<button type="button" class="cc-btn" data-t="route">Route</button>');
      if (toast.kind === 'stamp' || toast.kind === 'reward') btns.push('<button type="button" class="cc-btn ghost" data-t="wallet">Wallet</button>');
      btns.push('<button type="button" class="cc-x" data-t="close" aria-label="Dismiss">×</button>');
      tt.innerHTML = '<span class="cc-ico">' + toast.icon + '</span><div><strong>' + esc(toast.title) + '</strong><small>' + esc(toast.text) + '</small><div class="cc-actions">' + btns.join('') + '</div></div>';
      tt.querySelectorAll('[data-t]').forEach(b => b.addEventListener('click', () => {
        const k = b.dataset.t;
        if (k === 'view' && tb) { openSheet(tb); tab = 'map'; }
        if (k === 'coupon' && tb && !coupons.has(tb.id)) { coupons.set(tb.id, { offer: tb.offer, code: code(), redeemed: false }); act('save', tb, { topic: 'offer' }); }
        if (k === 'route' && tb) goTo(tb.c, tb.name, tb.id);
        if (k === 'wallet') tab = 'wallet';
        if (k !== 'coupon') toast = null;
        unread = 0; render();
      }));
      body.append(tt);
    }
    if (!p) body.innerHTML = '<p class="cc-empty">This visitor is not at the venue at ' + mmss(t) + '. Move the time slider or pick another visitor.</p>';
    else if (tab === 'map') {
      const where = document.createElement('div');
      where.className = 'cc-where';
      const lv = z ? level(zf(z)) : 0;
      where.innerHTML = '<span class="cc-lvl" style="--c:' + LEVEL[lv].color + '"><i></i>' + LEVEL[lv].label + '</span> You are at <strong>' + esc(z ? z.name : 'the venue') + '</strong>' +
        '<div class="cc-mapbtns"><button type="button" data-z="1">' + (zoomWide ? 'Around me' : 'Whole venue') + '</button></div>';
      where.querySelector('[data-z]').addEventListener('click', () => { zoomWide = !zoomWide; render(); });
      body.append(where);
      const mw = document.createElement('div'); mw.className = 'cc-mapwrap' + (pickMode ? ' is-picking' : ''); body.append(mw);
      drawMap(mw);
      if (pickMode) body.append(Object.assign(document.createElement('p'), { className: 'cc-hint', textContent: pickMode === 'me' ? 'Tap the map where you are standing.' : 'Tap the map to set the meeting point.' }));
      if (routes && dest) {
        const r = document.createElement('div');
        r.className = 'cc-routes';
        const s = routes.shortest, c = routes.calm;
        const same = s && c && Math.abs(s.len - c.len) < 3 && c.crowded === s.crowded;
        r.innerHTML = '<strong>To ' + esc(dest.label) + '</strong>' +
          (c ? '<div class="cc-r calm"><i></i><span>Calm route</span><b>' + Math.max(1, Math.round(c.min)) + ' min</b><small>' + (c.crowded ? c.crowded + ' crowded spots' : 'no crowded spots') + '</small></div>' : '<p class="cc-note">No calm route: every way passes a packed spot. Wait a moment or ask staff.</p>') +
          (s && !same ? '<div class="cc-r short"><i></i><span>Shortest</span><b>' + Math.max(1, Math.round(s.min)) + ' min</b><small>' + (s.crowded ? s.crowded + ' crowded spots' : 'no crowded spots') + '</small></div>' : '') +
          (s && c && !same ? '<p class="cc-note">' + (c.min - s.min >= 0.5 ? Math.round((c.min - s.min) * 60) + ' s longer, ' : 'about as long, ') + (s.people ? Math.round(100 - 100 * c.people / s.people) + ' % fewer people along the way.' : '') + '</p>' : '') +
          '<button type="button" class="cc-link">Clear route</button>';
        r.querySelector('.cc-link').addEventListener('click', () => { dest = null; routes = null; render(); });
        body.append(r);
      }
      if (sheet) {
        const s = document.createElement('div');
        s.className = 'cc-sheet';
        const bq = queues.get(sheet.id), food = sheet.category === 'food' || sheet.category === 'drinks';
        s.innerHTML = card(sheet, menu(sheet) + (ordering === sheet.id ? orderForm(sheet) : '') + '<div class="cc-actions wrap"><button type="button" data-a="route" class="cc-btn">Route here</button>' +
          '<button type="button" data-a="queue" class="cc-btn ghost">' + (bq ? 'In queue · ' + Math.max(0, Math.ceil((bq.ready - nowT()) / 60)) + ' min' : 'Join queue') + '</button>' +
          (food && ordering !== sheet.id ? '<button type="button" data-a="order" class="cc-btn ghost">Order ahead</button>' : '') +
          (sheet.offer ? '<button type="button" data-a="coupon" class="cc-btn ghost">' + (coupons.has(sheet.id) ? 'Offer saved' : 'Save offer') + '</button>' : '') +
          '<button type="button" data-a="save" class="cc-btn ghost">' + (saved.has(sheet.id) ? '♥ Saved' : '♡ Save') + '</button><button type="button" data-a="rate" class="cc-btn ghost">Rate</button><button type="button" data-a="close" class="cc-btn ghost">Close</button></div>');
        s.querySelector('[data-a=route]').addEventListener('click', () => { goTo(sheet.c, sheet.name, sheet.id); sheet = null; render(); });
        s.querySelector('[data-a=queue]').addEventListener('click', () => { const b = sheet; if (queues.has(b.id)) queues.delete(b.id); else { const w = Math.max(2, Math.round(boothFrame(b)[2]) + 1); queues.set(b.id, { joined: nowT(), ready: nowT() + w * 60, called: false }); act('queue', b, { text: w + ' min' }); } render(); });
        const so = s.querySelector('[data-a=order]'); if (so) so.addEventListener('click', () => { ordering = sheet.id; render(); });
        const sc = s.querySelector('[data-a=coupon]'); if (sc) sc.addEventListener('click', () => { const b = sheet; if (!coupons.has(b.id)) { coupons.set(b.id, { offer: b.offer, code: code(), redeemed: false }); act('save', b, { topic: 'offer' }); } render(); });
        s.querySelector('[data-a=save]').addEventListener('click', () => { const b = sheet; if (saved.has(b.id)) saved.delete(b.id); else { saved.add(b.id); act('save', b, { topic: 'booth' }); } render(); });
        const of = s.querySelector('.cc-order');
        if (of) {
          of.querySelector('[data-o=cancel]').addEventListener('click', () => { ordering = null; render(); });
          of.querySelector('[data-o=place]').addEventListener('click', () => {
            const b = sheet, items = [...of.querySelectorAll('input:checked')].map(i => b.menu[+i.value]);
            if (!items.length) return;
            const w = Math.max(3, Math.round(boothFrame(b)[2]) + 3), total = items.reduce((a, m) => a + (m.price_twd || 0), 0);
            orders.push({ booth: b.id, items: items.map(m => m.item), total, code: code(), placed: nowT(), ready: nowT() + w * 60, called: false });
            act('order', b, { text: items.map(m => m.item).join(', ') + ' (NT$' + total + ')' });
            ordering = null; render();
          });
        }
        s.querySelector('[data-a=rate]').addEventListener('click', () => { const b = sheet; sheet = null; tab = 'me'; rateTarget = b; render(); });
        s.querySelector('[data-a=close]').addEventListener('click', () => { sheet = null; ordering = null; render(); });
        body.append(s);
      }
    } else if (tab === 'near') {
      const list = D.booths.map(b => ({ b, d: dist(b.c, p) })).filter(o => o.d < 45).sort((a, b) => a.d - b.d);
      body.innerHTML = '<h3 class="cc-h">Near you</h3>' + (list.length ? list.map(o => card(o.b, '<details><summary>Menu and prices</summary>' + menu(o.b) + '</details><div class="cc-actions"><button type="button" class="cc-btn" data-route="' + esc(o.b.id) + '">Route</button><button type="button" class="cc-btn ghost" data-open="' + esc(o.b.id) + '">Queue, order, save</button></div>')).join('') : '<p class="cc-empty">No booths within 45 m.</p>');
    } else if (tab === 'you') {
      const cats = [['food', 'Food'], ['drinks', 'Drinks'], ['games', 'Games'], ['tech', 'Tech and clubs'], ['crafts', 'Crafts'], ['sponsor', 'Sponsors']];
      const tr = tour();
      body.innerHTML = '<h3 class="cc-h">What do you like?</h3><div class="cc-chips">' + cats.map(([k, l]) => '<button type="button" data-cat="' + k + '" class="' + (interests.has(k) ? 'on' : '') + '">' + (CAT_ICON[k] || '') + ' ' + l + '</button>').join('') + '</div>' +
        '<h3 class="cc-h">Your next 3 stops</h3><p class="cc-note">Booths you have not visited, ordered to keep walking and waiting short.</p>' +
        (tr.length ? '<ol class="cc-tour">' + tr.map(o => '<li>' + card(o.b, '<div class="cc-meta"><span>' + Math.max(1, Math.round(o.walk)) + ' min walk from the stop before</span></div>') + '</li>').join('') + '</ol><button type="button" class="cc-btn" id="cc-tour-go">Route to the first stop</button>' : '<p class="cc-empty">Pick at least one interest.</p>');
      body.querySelectorAll('[data-cat]').forEach(b => b.addEventListener('click', () => { const k = b.dataset.cat; interests.has(k) ? interests.delete(k) : interests.add(k); render(); }));
      const go = body.querySelector('#cc-tour-go'); if (go) go.addEventListener('click', () => { goTo(tr[0].b.c, tr[0].b.name, tr[0].b.id); });
    } else if (tab === 'wallet') {
      body.innerHTML = walletScreen(p);
      wireWallet(body);
    } else if (tab === 'alerts') {
      unread = 0;
      const cf = comfort(p);
      body.innerHTML = '<h3 class="cc-h">Alerts</h3>' + (al.length ? al.map((a, i) => '<div class="cc-alert lvl' + a.lvl + '"><span>' + a.icon + '</span><div><strong>' + esc(a.title) + '</strong><p>' + esc(a.text) + '</p>' + (a.act ? '<button type="button" class="cc-link" data-al="' + i + '">Show the way</button>' : '') + '</div></div>').join('') : '<p class="cc-empty">Nothing to report around you right now.</p>') +
        '<h3 class="cc-h">Messages</h3>' + (inbox.length ? '<ul class="cc-inbox">' + inbox.slice(0, 25).map(n => '<li><span class="cc-ico">' + n.icon + '</span><div><strong>' + esc(n.title) + '</strong><small>' + mmss(n.t) + ' · ' + esc(n.text) + '</small></div>' + (n.booth ? '<button type="button" class="cc-link" data-open="' + esc(n.booth) + '">Open</button>' : '') + '</li>').join('') + '</ul>' : '<p class="cc-note">Press Play: booths you walk past, areas you enter, stamps and queue calls appear here.</p>') +
        '<h3 class="cc-h">Comfort finder</h3><div class="cc-comfort">' + cf.map((c, i) => '<button type="button" data-cf="' + i + '"><span>' + c.icon + '</span><div><strong>' + esc(c.title) + '</strong><small>' + esc(c.text) + '</small></div></button>').join('') + '</div>';
      body.querySelectorAll('[data-al]').forEach(b => b.addEventListener('click', () => { const a = al[+b.dataset.al]; goTo(a.act.route, a.act.label); }));
      body.querySelectorAll('[data-cf]').forEach(b => b.addEventListener('click', () => { const c = cf[+b.dataset.cf]; goTo(c.c, c.title); }));
    } else if (tab === 'me') {
      body.innerHTML = meScreen(p);
      wireMe(body, p);
    }
    body.querySelectorAll('[data-open]').forEach(b => b.addEventListener('click', () => { openSheet(boothById(b.dataset.open)); tab = 'map'; render(); }));
    body.querySelectorAll('[data-route]').forEach(b => b.addEventListener('click', () => { const bo = D.booths.find(x => x.id === b.dataset.route); goTo(bo.c, bo.name, bo.id); }));
    const nav = document.createElement('nav');
    nav.className = 'cc-tabs';
    nav.innerHTML = [['map', '◎', 'Map'], ['near', '⌖', 'Near me'], ['you', '♥', 'For you'], ['alerts', '!', 'Inbox'], ['wallet', '▤', 'Wallet'], ['me', '☺', 'Me']].map(([k, i, l]) => { const n = k === 'alerts' ? al.length + unread : k === 'wallet' ? [...queues.values()].filter(q => q.called).length + orders.filter(o => o.called && !o.picked).length : 0; return '<button type="button" data-tab="' + k + '" class="' + (tab === k ? 'on' : '') + '"><span>' + i + (n ? '<em>' + n + '</em>' : '') + '</span>' + l + '</button>'; }).join('');
    nav.querySelectorAll('button').forEach(b => b.addEventListener('click', () => { tab = b.dataset.tab; render(); }));
    app.append(nav);
  }
  function comfort(p) {
    const out = [], cool = coolestZone(p), q = quietZoneSound(p), calm = quietestZone(p);
    if (cool) out.push({ icon: '☂', title: 'Coolest spot: ' + cool.name, text: 'WBGT ' + zf(cool)[zc('wbgt')].toFixed(1) + ' °C · ' + Math.round(dist(cool.c, p)) + ' m' + (cool.shade > 0.3 ? ' · shaded' : ''), c: cool.c });
    if (q) out.push({ icon: '♪', title: 'Quiet zone: ' + q.name, text: Math.round(zf(q)[zc('db')]) + ' dB · ' + Math.round(dist(q.c, p)) + ' m', c: q.c });
    if (calm) out.push({ icon: '◌', title: 'Least crowded: ' + calm.name, text: LEVEL[level(zf(calm))].label + ' · ' + Math.round(dist(calm.c, p)) + ' m', c: calm.c });
    const ex = exits().sort((a, b) => dist(a.c, p) - dist(b.c, p))[0];
    if (ex) out.push({ icon: '⇥', title: 'Nearest exit: ' + ex.name, text: Math.round(dist(ex.c, p)) + ' m', c: ex.c });
    return out;
  }
  function walletScreen(p) {
    const st = [...stamps.keys()].map(boothById).filter(Boolean);
    const q = [...queues.entries()], c = [...coupons.entries()];
    const left = r => Math.max(0, Math.ceil((r - nowT()) / 60));
    return '<h3 class="cc-h">Stamp rally</h3><div class="cc-rally"><div class="cc-bar"><i style="width:' + Math.min(100, st.length / STAMP_GOAL * 100) + '%"></i></div><small>' + Math.min(st.length, STAMP_GOAL) + ' of ' + STAMP_GOAL + ' stamps' + (st.length >= STAMP_GOAL ? ' · reward unlocked: free drink at the info desk' : ' · stop 10 s at a booth to collect') + '</small>' +
      (st.length ? '<div class="cc-stamps">' + st.map(b => '<span title="' + esc(b.name) + '">' + (CAT_ICON[b.category] || '•') + '</span>').join('') + '</div>' : '') + '</div>' +
      '<h3 class="cc-h">Virtual queues</h3>' + (q.length ? q.map(([id, x]) => { const b = boothById(id); return '<div class="cc-row"><span>' + esc(b.name) + '</span><small>' + (x.called ? '<b class="cc-go">Your turn now</b>' : 'about ' + left(x.ready) + ' min') + '</small><button type="button" class="cc-link" data-wq-route="' + esc(id) + '">Route</button><button type="button" class="cc-link" data-wq-leave="' + esc(id) + '">Leave</button></div>'; }).join('') : '<p class="cc-note">Join a booth\'s queue from its card and keep exploring; the app calls you.</p>') +
      '<h3 class="cc-h">Orders</h3>' + (orders.length ? orders.map((o, i) => { const b = boothById(o.booth); return '<div class="cc-row col"><div><span>' + esc(b.name) + '</span><small>' + esc(o.items.join(', ')) + ' · NT$' + o.total + '</small></div><small>' + (o.picked ? 'Picked up' : o.called ? '<b class="cc-go">Ready · code ' + o.code + '</b>' : 'Ready in about ' + left(o.ready) + ' min · code ' + o.code) + '</small>' + (o.called && !o.picked ? '<button type="button" class="cc-link" data-wo="' + i + '">Picked up</button>' : '') + '</div>'; }).join('') : '<p class="cc-note">Food and drink booths take orders ahead: no waiting in line.</p>') +
      '<h3 class="cc-h">Saved offers</h3>' + (c.length ? c.map(([id, x]) => { const b = boothById(id); return '<div class="cc-coupon' + (x.redeemed ? ' used' : '') + '"><div><strong>' + esc(x.offer) + '</strong><small>' + esc(b.name) + '</small></div>' + (x.redeemed ? '<span>Used</span>' : '<button type="button" class="cc-btn" data-wc="' + esc(id) + '">Redeem</button>') + (x.show ? '<code>' + x.code + '</code>' : '') + '</div>'; }).join('') : '<p class="cc-note">Offers pop up as you walk past booths; save them here.</p>') +
      '<h3 class="cc-h">Saved booths</h3>' + (saved.size ? [...saved].map(id => { const b = boothById(id); return '<div class="cc-row"><span>' + (CAT_ICON[b.category] || '') + ' ' + esc(b.name) + '</span><small>' + Math.round(dist(b.c, p)) + ' m</small><button type="button" class="cc-link" data-route="' + esc(id) + '">Route</button></div>'; }).join('') : '<p class="cc-note">Tap ♡ Save on a booth card.</p>') +
      '<h3 class="cc-h">Pop-up settings</h3><label class="cc-switch"><input type="checkbox" id="cc-prox"' + (prox ? ' checked' : '') + '> Show booths as I walk past</label><label class="cc-switch"><input type="checkbox" id="cc-prox-mine"' + (proxMine ? ' checked' : '') + '> Only booths that match my interests</label>';
  }
  function wireWallet(body) {
    body.querySelectorAll('[data-wq-route]').forEach(b => b.addEventListener('click', () => { const x = boothById(b.dataset.wqRoute); goTo(x.c, x.name, x.id); }));
    body.querySelectorAll('[data-wq-leave]').forEach(b => b.addEventListener('click', () => { queues.delete(b.dataset.wqLeave); render(); }));
    body.querySelectorAll('[data-wo]').forEach(b => b.addEventListener('click', () => { orders[+b.dataset.wo].picked = true; render(); }));
    body.querySelectorAll('[data-wc]').forEach(b => b.addEventListener('click', () => { const id = b.dataset.wc, x = coupons.get(id); if (!x.show) { x.show = true; } else { x.redeemed = true; act('redeem', boothById(id), { text: x.offer }); } render(); }));
    body.querySelector('#cc-prox').addEventListener('change', e => { prox = e.target.checked; });
    body.querySelector('#cc-prox-mine').addEventListener('change', e => { proxMine = e.target.checked; });
  }
  let rateTarget = null;
  function meScreen(p) {
    const seen = visited();
    const fr = friends.map(v => ({ v, q: trackAt(v) }));
    return '<h3 class="cc-h">Friends</h3>' + (fr.length ? fr.map(o => '<div class="cc-row"><span class="cc-dot" style="background:' + ['#e87ba4', '#1baf7a', '#eda100'][friends.indexOf(o.v) % 3] + '"></span><span>' + esc(D.tracks[o.v].id) + '</span><small>' + (o.q ? Math.round(dist(o.q, p)) + ' m away' : 'not at the venue now') + '</small>' + (o.q ? '<button type="button" class="cc-link" data-friend="' + o.v + '">Route</button>' : '') + '</div>').join('') : '<p class="cc-note">Add friends with the controls beside the phone (they share their location for this event only).</p>') +
      '<div class="cc-row"><span>Meeting point</span><small>' + (meeting ? Math.round(dist(meeting, p)) + ' m away' : 'not set') + '</small><button type="button" class="cc-link" id="cc-meet">' + (meeting ? 'Move' : 'Set on map') + '</button>' + (meeting ? '<button type="button" class="cc-link" id="cc-meet-go">Route</button>' : '') + '</div>' +
      '<h3 class="cc-h">Need help?</h3><button type="button" class="cc-help" id="cc-help">Call staff to my location</button>' +
      '<h3 class="cc-h">Rate a booth</h3><div class="cc-form"><select id="cc-rate-booth">' + D.booths.map(b => ({ b, d: dist(b.c, p) })).sort((a, b) => a.d - b.d).slice(0, 12).map(o => '<option value="' + esc(o.b.id) + '"' + (rateTarget && rateTarget.id === o.b.id ? ' selected' : '') + '>' + esc(o.b.name) + ' (' + Math.round(o.d) + ' m)</option>').join('') + '</select><div class="cc-stars">' + [1, 2, 3, 4, 5].map(s => '<button type="button" data-star="' + s + '" aria-label="' + s + ' stars">★</button>').join('') + '</div></div>' +
      '<h3 class="cc-h">Report a problem here</h3><div class="cc-form"><select id="cc-topic"><option>Overcrowding</option><option>Spill or slippery floor</option><option>Broken light or equipment</option><option>Lost item or person</option><option>Too loud</option><option>Other</option></select><input id="cc-text" maxlength="200" placeholder="Details (optional)"><button type="button" class="cc-btn" id="cc-issue">Send with my location</button></div>' +
      (sent.length ? '<p class="cc-note">Sent: ' + sent.map(esc).join(' · ') + '</p>' : '') +
      '<h3 class="cc-h">Accessibility</h3><label class="cc-switch"><input type="checkbox" id="cc-access"' + (access ? ' checked' : '') + '> Step-free, uncrowded routes and larger text</label>' +
      (custom ? '' : '<h3 class="cc-h">My visit so far</h3><p class="cc-note">' + (seen.size ? 'Booths you stopped at: ' + [...seen.keys()].map(id => esc(D.booths.find(b => b.id === id).name)).join(', ') + '.' : 'No booth stops yet.') + '</p>');
  }
  function wireMe(body, p) {
    body.querySelectorAll('[data-friend]').forEach(b => b.addEventListener('click', () => { const v = +b.dataset.friend; goTo(trackAt(v), D.tracks[v].id); }));
    const meet = body.querySelector('#cc-meet'); if (meet) meet.addEventListener('click', () => { pickMode = 'meet'; tab = 'map'; render(); });
    const mg = body.querySelector('#cc-meet-go'); if (mg) mg.addEventListener('click', () => goTo(meeting, 'meeting point'));
    body.querySelector('#cc-help').addEventListener('click', () => send({ kind: 'help', topic: 'Help request' }, 'help request'));
    body.querySelectorAll('[data-star]').forEach(b => b.addEventListener('click', () => { const bo = body.querySelector('#cc-rate-booth').value; send({ kind: 'rating', booth: bo, stars: +b.dataset.star }, b.dataset.star + '★ for ' + D.booths.find(x => x.id === bo).name); }));
    body.querySelector('#cc-issue').addEventListener('click', () => send({ kind: 'issue', topic: body.querySelector('#cc-topic').value, text: body.querySelector('#cc-text').value }, body.querySelector('#cc-topic').value));
    body.querySelector('#cc-access').addEventListener('change', e => { access = e.target.checked; $('cc-phone').classList.toggle('is-large', access); if (dest) routes = planRoutes(dest.c); render(); });
  }
  async function send(extra, label) {
    const p = position();
    try {
      const res = await fetch('/api/companion/report', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ run: runId, t: nowT(), x: p[0], y: p[1], visitor: custom ? 'custom' : D.tracks[me].id, booth: '', topic: '', text: '', ...extra }) });
      if (!res.ok) throw new Error((await res.json()).detail || 'not sent');
      if (label) { sent.push(label); sent = sent.slice(-3); }
      loadReports();
    } catch (err) { sent.push('failed: ' + err.message); }
    render();
  }
  function openSheet(b) { sheet = b; ordering = null; if (!viewed.has(b.id)) { viewed.add(b.id); act('view', b); } }
  function orderForm(b) {
    return '<div class="cc-order"><strong>Order ahead</strong>' + b.menu.map((m, i) => '<label><input type="checkbox" value="' + i + '"> ' + esc(m.item) + ' <b>' + (m.price_twd ? 'NT$' + m.price_twd : 'free') + '</b></label>').join('') +
      '<div class="cc-actions"><button type="button" class="cc-btn" data-o="place">Place order</button><button type="button" class="cc-btn ghost" data-o="cancel">Cancel</button></div><small>Pay at pick-up. You get a code and a message when it is ready.</small></div>';
  }
  function goTo(c, label, id) { dest = { c, label, id }; routes = planRoutes(c); tab = 'map'; zoomWide = false; render(); }

  // ------------------------------------------------------------------ side panels
  function renderSide() {
    const s = $('cc-status');
    if (!s || !D) return;
    const g = D.global_frames[fi];
    s.innerHTML = '<span>' + num(g[0]) + ' on site</span><span>' + num(g[1]) + ' crowded cells</span>' + (D.moments.filter(m => m.t <= nowT()).slice(-1).map(m => '<span>Last: ' + esc(m.label.split(':')[0].split('(')[0]) + '</span>')[0] || '');
    $('cc-time').value = fi;
    $('cc-time-label').textContent = mmss(nowT()) + ' / ' + mmss(D.times.at(-1));
  }
  async function loadReports() {
    if (!runId) return;
    try {
      const r = await (await fetch('/api/companion/reports?run=' + encodeURIComponent(runId))).json();
      ratings = r.ratings || {};
      const feed = $('cc-feed');
      if (!feed) return;
      const acts = Object.values(r.actions || {}).reduce((a, x) => { for (const k in x) a[k] = (a[k] || 0) + x[k]; return a; }, {});
      const sum = $('cc-actsum');
      if (sum) sum.textContent = ['view', 'save', 'queue', 'order', 'redeem'].some(k => acts[k]) ? 'App activity: ' + (acts.view || 0) + ' booth cards opened, ' + (acts.save || 0) + ' saves, ' + (acts.queue || 0) + ' queue joins, ' + (acts.order || 0) + ' orders, ' + (acts.redeem || 0) + ' offers redeemed.' : '';
      r.reports = r.reports.filter(x => x.kind === 'help' || x.kind === 'issue' || x.kind === 'rating');
      feed.innerHTML = r.reports.length ? r.reports.slice(0, 30).map(x => {
        const z = D ? zoneAt(x.x, x.y) : null;
        const what = x.kind === 'help' ? '<b class="k-help">Help</b> requested' : x.kind === 'rating' ? '<b class="k-rate">' + x.stars + '★</b> ' + esc((D.booths.find(b => b.id === x.booth) || {}).name || x.booth) : '<b class="k-issue">' + esc(x.topic) + '</b>' + (x.text ? ': ' + esc(x.text) : '');
        return '<li><time>' + mmss(x.t) + '</time><div>' + what + '<small>' + esc(x.visitor) + ' · ' + esc(z ? z.name : '') + ' (' + x.x.toFixed(0) + ', ' + x.y.toFixed(0) + ')</small></div></li>';
      }).join('') : '<li class="cc-note">No reports yet. Send one from the phone (Me tab).</li>';
    } catch (_) { /* offline */ }
  }

  function setFrame(k) {
    const prev = fi;
    fi = Math.max(0, Math.min(D.times.length - 1, k));
    if (fi > prev && fi - prev <= 3) for (let f = prev + 1; f <= fi; f++) engageAt(f);
    else if (fi !== prev) silentSync();
    if (toast && fi > toast.until) toast = null;
    if (dest) routes = planRoutes(dest.id ? D.booths.find(b => b.id === dest.id)?.c || dest.c : dest.c);
    render(); renderSide();
  }
  function play(on) {
    playing = on;
    $('cc-play').textContent = on ? 'Pause' : 'Play';
    clearInterval(timer);
    if (on) timer = setInterval(() => { if (fi >= D.times.length - 1) return play(false); setFrame(fi + 1); }, D.frame_s * 1000 / speed);
  }

  function shell() {
    page.querySelector('#cc-root').innerHTML =
      '<div class="cc-layout"><aside class="panel cc-controls"><div class="panel-header"><div><h2>Simulation</h2><p>Drives the app: the event clock and who is holding the phone.</p></div></div><div class="cc-ctl">' +
      '<label><span>Venue run</span><select id="cc-run"></select></label><div id="cc-noise-host"></div>' +
      '<label><span>Event time <output id="cc-time-label"></output></span><input type="range" id="cc-time" min="0" value="0"></label>' +
      '<div class="cc-play"><button type="button" class="button primary" id="cc-play">Play</button><select id="cc-speed" aria-label="Speed"><option value="5">5×</option><option value="10" selected>10×</option><option value="30">30×</option></select></div>' +
      '<div class="cc-moments" id="cc-moments"></div>' +
      '<label><span>You are</span><select id="cc-you"></select></label><button type="button" class="button" id="cc-place">Stand somewhere else (tap the map)</button>' +
      '<label><span>Friends sharing their location</span><select id="cc-friends" multiple size="4"></select></label>' +
      '<div class="cc-status" id="cc-status"></div>' +
      '<p class="cc-small">Phone position = the simulated person\'s exact track (a real phone would use its UWB tag, about 0.5 m error). Crowd, queue, heat and sound values are what the fog node publishes every 5 s.</p></div></aside>' +
      '<div class="cc-phone-wrap"><div class="cc-phone" id="cc-phone"><div class="cc-notch"></div><div class="cc-app" id="cc-app"></div></div></div>' +
      '<aside class="panel cc-org"><div class="panel-header"><div><h2>Organizer receives</h2><p>Help calls, located issue reports and booth ratings from the app.</p></div><button type="button" class="button" id="cc-clear">Clear</button></div><p class="cc-actsum" id="cc-actsum"></p><ul class="cc-feed" id="cc-feed"></ul></aside></div>';
    const sel = $('cc-run'), groups = {};
    $('cc-noise-host').append(LocusNoise.create({ id: 'cc-noise', on: false, enabled: false, reason: "This replay's live view was computed from exact positions only (scripts/venue_live.py), so there is no UWB track to switch to." }).el);
    runs.forEach(r => (groups[r.location] = groups[r.location] || []).push(r));
    sel.innerHTML = Object.entries(groups).map(([loc, rs]) => '<optgroup label="' + esc(loc) + '">' + rs.map(r => '<option value="' + esc(r.id) + '">' + esc(r.behaviour) + ' · ' + num(r.people) + '</option>').join('') + '</optgroup>').join('');
    sel.addEventListener('change', () => load(sel.value));
    $('cc-time').addEventListener('input', e => { play(false); setFrame(+e.target.value); });
    $('cc-play').addEventListener('click', () => play(!playing));
    $('cc-speed').addEventListener('change', e => { speed = +e.target.value; if (playing) play(true); });
    $('cc-you').addEventListener('change', e => { if (e.target.value === 'custom') { pickMode = 'me'; tab = 'map'; } else { me = +e.target.value; custom = null; } dest = null; routes = null; resetEngage(); silentSync(); render(); renderSide(); });
    $('cc-place').addEventListener('click', () => { pickMode = 'me'; tab = 'map'; zoomWide = true; render(); });
    $('cc-friends').addEventListener('change', e => { friends = [...e.target.selectedOptions].map(o => +o.value).slice(0, 3); render(); });
    $('cc-clear').addEventListener('click', async () => { await fetch('/api/companion/reports?run=' + encodeURIComponent(runId), { method: 'DELETE' }); sent = []; loadReports(); });
  }

  async function load(id) {
    play(false);
    runId = id;
    try { localStorage.setItem('cc.run', id); } catch (_) { /* private mode */ }
    $('cc-run').value = id;
    const res = await fetch('/api/companion/data?run=' + encodeURIComponent(id));
    if (!res.ok) { $('cc-app').innerHTML = '<p class="cc-empty">No live data for this run. Pick another run under Venue run, or compute it with scripts/venue_live.py.</p>'; return; }
    D = await res.json();
    buildGrid();
    custom = null; dest = null; routes = null; sheet = null; meeting = null; sent = []; tab = 'map'; resetEngage(); fi = 0;
    // first sample visitor who is on site early
    me = Math.max(0, D.tracks.findIndex(tr => tr.xy.slice(0, 6).some(Boolean)));
    friends = D.tracks.length > 2 ? [(me + 1) % D.tracks.length] : [];
    $('cc-you').innerHTML = D.tracks.map((tr, i) => { const k = tr.xy.findIndex(Boolean); return '<option value="' + i + '"' + (i === me ? ' selected' : '') + '>Visitor ' + tr.id + ' (arrives ' + mmss(D.times[k]) + ')</option>'; }).join('') + '<option value="custom">A point I tap on the map</option>';
    $('cc-friends').innerHTML = D.tracks.map((tr, i) => '<option value="' + i + '"' + (friends.includes(i) ? ' selected' : '') + '>Visitor ' + tr.id + '</option>').join('');
    $('cc-time').max = D.times.length - 1;
    const mo = $('cc-moments');
    mo.innerHTML = D.moments.map((m, i) => '<button type="button" data-m="' + i + '">' + mmss(m.t) + ' ' + esc(({ show: 'Show', evacuation: 'Evacuation', peak: 'Most crowded', crowding: 'Crowding starts' })[m.kind] || m.kind) + '</button>').join('');
    mo.querySelectorAll('button').forEach(b => b.addEventListener('click', () => { const m = D.moments[+b.dataset.m]; play(false); setFrame(Math.round((m.kind === 'show' ? Math.max(0, m.t - 60) : m.t) / D.frame_s)); }));
    const first = D.tracks[me] ? D.tracks[me].xy.findIndex(Boolean) : 0;
    setFrame(Math.max(first, Math.round(60 / D.frame_s)));
    loadReports();
  }

  // ------------------------------------------------------------------ does the app help? (roadmap gate 2)
  async function study() {
    const host = document.createElement('section');
    host.className = 'panel ins-panel cc-study';
    host.innerHTML = '<div class="panel-header"><div><h2>Do app tips lower crowding? (roadmap gate 2)</h2><p>The same festival simulated with and without app users who follow crowd-aware tips.</p></div></div><div class="ins-body" id="cc-study-body"><p class="ins-note">Loading…</p></div>';
    page.append(host);
    const body = host.querySelector('#cc-study-body');
    let S;
    try { const r = await fetch('/api/app-tips-study'); if (!r.ok) throw new Error((await r.json()).detail); S = await r.json(); } catch (err) { body.innerHTML = '<p class="ins-note">' + esc(err.message) + '</p>'; return; }
    const R = S.runs, base = R.find(r => r.share === 0);
    const ch = v => v === null || v === undefined ? '' : ' <small>(' + (v > 0 ? '+' : '') + Math.round(v * 100) + ' %)</small>';
    const cols = [['crowded_cells_mean', 'Crowded cells, average'], ['crowded_cells_mean_show', 'during the show'], ['crowded_cells_peak', 'at the peak'], ['people_in_crowded_cells_mean', 'People in crowded cells'], ['booth_visits_cv', 'Stall visits: unevenness'], ['busiest_booth_peak', 'Busiest stall, most at once'], ['booth_busy_seconds', 'Stall time with 15+ visiting (s)'], ['booth_visits', 'Stall visits']];
    body.innerHTML = '<p class="ins-note">' + esc(S.rule) + ' ' + esc(S.venue) + ', 2,500 people, show at ' + mmss(S.show_s) + ', same random seed in every run.</p>' +
      '<div class="table-scroll"><table class="ins-table"><thead><tr><th>Run</th>' + cols.map(c => '<th>' + c[1] + '</th>').join('') + '</tr></thead><tbody>' +
      R.map(r => '<tr><td>' + esc(r.label) + '</td>' + cols.map(c => '<td>' + num(r[c[0]], c[0] === 'booth_visits_cv' ? 2 : 0) + (r.vs_none && r !== base ? ch(r.vs_none[c[0]]) : '') + '</td>').join('') + '</tr>').join('') + '</tbody></table></div>';
    const two = document.createElement('div'); two.className = 'ins-two'; body.append(two);
    if (window.LCCharts) LCCharts.lineChart(two, { title: 'Crowded 1 m cells through the festival', sub: '5+ people in a 1 m cell, exact positions', yLabel: 'cells', series: R.slice(0, 5).map((r, i) => ({ name: r.label, color: ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4'][i], pts: r.series.t.map((t, k) => [t, r.series.crowded_cells[k]]) })), markers: [{ x: S.show_s, label: 'show starts' }] });
    const w = (base && base.crowded_by_activity) || {};
    const share = k => Math.round((w[k] || 0) * 100);
    two.append(Object.assign(document.createElement('div'), { className: 'ins-detail', innerHTML: '<h3>Where the crowding is (no app)</h3><dl class="ins-dl">' + [['walking', 'People walking (aisles, paths)'], ['watching', 'Audience at the stage'], ['wandering', 'Strolling'], ['visiting', 'Visitors at stalls']].map(([k, l]) => '<div><dt>' + l + '</dt><dd>' + share(k) + ' % of crowded cells</dd></div>').join('') + '</dl>' }));
    const best = R.filter(r => r !== base).sort((a, b) => a.crowded_cells_mean - b.crowded_cells_mean)[0];
    const lines = [];
    if (base && best) {
      const d = best.vs_none.crowded_cells_mean;
      lines.push(Math.abs(d) < 0.05 ? 'No tip design changed overall crowding by more than 5 %: the best (' + best.label + ') changed it by ' + Math.round(d * 100) + ' %.' : 'The best design (' + best.label + ') changed average crowding by ' + Math.round(d * 100) + ' %.');
      const cv = R.filter(r => r !== base).map(r => r.vs_none.booth_visits_cv);
      if (cv.some(v => v < -0.1)) lines.push('Stall tips do spread visits more evenly (unevenness ' + Math.round(Math.min(...cv) * 100) + ' %), which helps exhibitors and queues.');
      lines.push('Stalls are not where the crowd packs: ' + share('visiting') + ' % of crowded cells are at stalls, ' + share('walking') + ' % are people walking and ' + share('watching') + ' % the stage audience. Tips have to target walking routes and the stage to lower crowding.');
    }
    body.append(Object.assign(document.createElement('p'), { className: 'ins-finding', textContent: lines.join(' ') }));
  }

  let started = false;
  async function start() {
    if (location.hash.split('?')[0] !== '#companion') return;
    if (started) return;
    started = true;
    LocusParts.needData(document.getElementById('page-companion'), 'live_runs', 'live data');
    try { const r = await fetch('/api/companion/runs'); runs = r.ok ? await r.json() : null; } catch (_) { runs = null; }
    if (runs === null) { (typeof root !== 'undefined' && root ? root : page.querySelector('#cc-root')).innerHTML = '<p class="ins-empty">The dashboard server is older than this page. Close it and run start_windows.bat again.</p>'; started = false; return; }
    if (!runs.length) { page.querySelector('#cc-root').innerHTML = '<p class="ins-empty">No live data yet. Run scripts/venue_live.py.</p>'; started = false; return; }
    shell();
    study();
    let saved = null; try { saved = localStorage.getItem('cc.run'); } catch (_) { /* private mode */ }
    const pick = runs.find(r => r.id === saved) || runs.find(r => r.id === 'nycu_full_event') || runs[0];
    load(pick.id);
    setInterval(() => { if (location.hash.startsWith('#companion')) loadReports(); }, 4000);
  }
  window.addEventListener('hashchange', start);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
