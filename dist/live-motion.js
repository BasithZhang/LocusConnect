// Drawing live positions honestly on the Live demo map (window.LocusMotion). Display only: the fog node's density,
// alerts, presence and stats use the positions it received; nothing here is sent back.
//  - Smooth display On: a dot glides from one real sample to the next over the time between them, but only when
//    they are at most GAP_S apart (a dropout is not bridged: the dot holds at the last sample, then jumps) and closer
//    than SNAP_M (a drag, someone re-entering). It never runs ahead of the newest sample. With UWB noise On the dot
//    is the mean of the last few samples (at most LIGHT_N within LIGHT_S): light smoothing, not a model.
//  - Smooth display Off: each dot sits exactly on the newest sample it has.
//  - Trails: a polyline through the recorded points; it breaks where two points are more than TRAIL_GAP_S or SNAP_M
//    apart. Smooth display On averages each point with its neighbours (3 points); Off draws the points as recorded.
(() => {
  'use strict';
  const GAP_S = 0.3;
  const SNAP_M = 1.5;
  const GLIDE_MIN_S = 0.05;
  const LIGHT_N = 3, LIGHT_S = 0.5;
  const TRAIL_GAP_S = 1.6;
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  function create() {
    const tracks = new Map();

    function at(tr, now) {
      const el = now - tr.t0;
      if (tr.dur <= 0 || el >= tr.dur) return [tr.tx, tr.ty];      // hold on the newest sample: no extrapolation
      const k = Math.max(0, el / tr.dur);
      return [tr.fx + (tr.tx - tr.fx) * k, tr.fy + (tr.ty - tr.fy) * k];
    }
    function jumpTo(tr, x, y, now) {
      tr.fx = tr.tx = x; tr.fy = tr.ty = y; tr.t0 = now; tr.dur = 0;
      tr.jumps = (tr.jumps || 0) + 1;
    }

    // tags: [{tag, x, y, age}] of one snapshot (x null: no fix). opts: {smooth, noise} (booleans; a bare boolean is
    // read as noise with smooth on). now: seconds.
    function update(tags, opts, now) {
      const o = typeof opts === 'object' && opts !== null ? opts : { noise: !!opts, smooth: true };
      const smooth = o.smooth !== false, noise = !!o.noise;
      const seen = new Set();
      for (const t of tags || []) {
        if (!t || !fin(t.x) || !fin(t.y)) continue;
        seen.add(t.tag);
        const fixT = now - (fin(t.age) ? t.age : 0);
        let tr = tracks.get(t.tag);
        if (!tr) {
          tr = { rawX: t.x, rawY: t.y, rawT: fixT, hist: [[t.x, t.y, fixT]], jumps: -1 };
          jumpTo(tr, t.x, t.y, now);
          tracks.set(t.tag, tr);
          continue;
        }
        if (t.x === tr.rawX && t.y === tr.rawY) continue;   // the same sample again: frames come faster than samples
        const gap = fixT - tr.rawT;
        tr.rawX = t.x; tr.rawY = t.y; tr.rawT = fixT;
        const dropout = gap > GAP_S;
        tr.hist = dropout ? [[t.x, t.y, fixT]] : tr.hist.concat([[t.x, t.y, fixT]]);   // never average across a dropout
        while (tr.hist.length > LIGHT_N || (tr.hist.length > 1 && fixT - tr.hist[0][2] > LIGHT_S)) tr.hist.shift();
        let x = t.x, y = t.y;
        if (smooth && noise && tr.hist.length > 1) {
          x = tr.hist.reduce((a, p) => a + p[0], 0) / tr.hist.length;
          y = tr.hist.reduce((a, p) => a + p[1], 0) / tr.hist.length;
        }
        const cur = at(tr, now);
        if (!smooth || !(gap > 0) || dropout || Math.hypot(x - cur[0], y - cur[1]) > SNAP_M) jumpTo(tr, x, y, now);
        else { tr.fx = cur[0]; tr.fy = cur[1]; tr.tx = x; tr.ty = y; tr.t0 = now; tr.dur = clamp(gap, GLIDE_MIN_S, GAP_S); }
      }
      for (const k of [...tracks.keys()]) if (!seen.has(k)) tracks.delete(k);
    }

    return {
      update,
      // where to draw that tag now ([x, y] in metres), or null for a tag with no fix
      pos(tag, now) { const tr = tracks.get(tag); return tr ? at(tr, now) : null; },
      // the presenter holds the tag (a drag): draw it there
      hold(tag, x, y, now) { const tr = tracks.get(tag); if (tr) { jumpTo(tr, x, y, now); tr.hist = [[x, y, now]]; } },
      // how many times that tag's dot jumped instead of gliding since it appeared (tests)
      jumps(tag) { const tr = tracks.get(tag); return tr ? tr.jumps : 0; },
      clear() { tracks.clear(); },
      size() { return tracks.size; },
    };
  }

  // [[x, y, t], ...] -> pieces [[[x, y, t], ...], ...]: split where two points are far apart in time or space.
  function trailPieces(points) {
    const pts = (points || []).filter(p => p && fin(p[0]) && fin(p[1]));
    const pieces = [];
    let piece = [];
    for (const p of pts) {
      const prev = piece[piece.length - 1];
      if (prev && (Math.hypot(p[0] - prev[0], p[1] - prev[1]) > SNAP_M ||
          (fin(p[2]) && fin(prev[2]) && p[2] - prev[2] > TRAIL_GAP_S))) { pieces.push(piece); piece = []; }
      piece.push(p);
    }
    if (piece.length) pieces.push(piece);
    return pieces;
  }

  // Light smoothing of one piece: each inner point is the mean of itself and its two neighbours; the ends stay.
  function light(piece) {
    if (piece.length < 3) return piece.map(p => [p[0], p[1]]);
    return piece.map((p, i) => (i === 0 || i === piece.length - 1) ? [p[0], p[1]]
      : [(piece[i - 1][0] + p[0] + piece[i + 1][0]) / 3, (piece[i - 1][1] + p[1] + piece[i + 1][1]) / 3]);
  }

  // SVG path data of the trail: straight segments (M ... L ...) through the recorded points, a new M after a break.
  // opts: {smooth, toUnits}. Returns {d, end: the last drawn point [x, y] in metres, or null}.
  function trailPath(points, opts) {
    const o = opts || {};
    const f = o.toUnits || (v => v);
    const n = v => Math.round(f(v) * 10) / 10;
    let d = '', end = null;
    for (const piece of trailPieces(points)) {
      const pts = o.smooth ? light(piece) : piece.map(p => [p[0], p[1]]);
      pts.forEach((p, i) => { d += (i ? 'L' : 'M') + n(p[0]) + ' ' + n(p[1]); });
      end = pts[pts.length - 1];
    }
    return { d, end };
  }

  window.LocusMotion = { create, trailPath, trailPieces, GAP_S, SNAP_M, TRAIL_GAP_S };
})();
