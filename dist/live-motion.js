// Drawing live positions on the Live demo map (window.LocusMotion). Display only: the fog node's density, alerts,
// presence and stats use the positions it received; nothing here is sent back.
//  - Smooth display On, a tag with a fog-node estimate (ex, ey, evx, evy: UWB noise On, or a real kit): the fog node
//    gates outliers and runs a constant-velocity Kalman tracker that bridges a dropout for up to 0.6 s
//    (backend/uwb_tracker.py). Between two frames the dot carries on along the estimate's velocity (at most
//    EXTRAP_S), and a new frame's correction is blended in over BLEND_S, never faster than CATCH_MPS, so the dot never
//    jumps unless it is more than SNAP_M off (a drag, someone re-entering).
//  - Smooth display On, exact positions (UWB noise Off): the dot glides from one sample to the next over the time
//    between them when they are at most GAP_S apart and closer than SNAP_M; it never runs ahead of the newest sample.
//  - Smooth display Off: each dot sits exactly on the newest raw sample it has.
//  - Trails: a polyline through the recorded points; it breaks where two points are more than TRAIL_GAP_S or SNAP_M
//    apart. Smooth display On draws a light 3-point mean of the fog node's estimate trail when there is one (else of
//    the recorded points); Off draws the recorded points as they are.
(() => {
  'use strict';
  const GAP_S = 0.6;
  const SNAP_M = 1.5;
  const GLIDE_MIN_S = 0.03;
  const EXTRAP_S = 0.25;
  const BLEND_S = 0.15;
  const CATCH_MPS = 2.0;
  const TRAIL_GAP_S = 1.6;
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  function create() {
    const tracks = new Map();

    function at(tr, now) {
      if (tr.est) {
        const h = clamp(now - tr.t0, 0, EXTRAP_S);
        const bx = tr.ex + tr.vx * h, by = tr.ey + tr.vy * h;
        const o = Math.hypot(tr.ox, tr.oy);
        if (o === 0) return [bx, by];
        const el = Math.max(0, now - tr.t0);
        const left = Math.max(o * Math.exp(-el / BLEND_S), o - CATCH_MPS * el);
        const k = left >= o ? 1 : left / o;
        return [bx + tr.ox * k, by + tr.oy * k];
      }
      const el = now - tr.t0;
      if (tr.dur <= 0 || el >= tr.dur) return [tr.tx, tr.ty];      // hold on the newest sample: no extrapolation
      const k = Math.max(0, el / tr.dur);
      return [tr.fx + (tr.tx - tr.fx) * k, tr.fy + (tr.ty - tr.fy) * k];
    }
    function jumpTo(tr, x, y, now) {
      tr.est = false;
      tr.fx = tr.tx = x; tr.fy = tr.ty = y; tr.t0 = now; tr.dur = 0;
      tr.jumps = (tr.jumps || 0) + 1;
    }

    // tags: [{tag, x, y, age, ex?, ey?, evx?, evy?}] of one snapshot (x null: no fix). opts: {smooth, noise}
    // (booleans; a bare boolean is read as noise with smooth on). now: seconds.
    function update(tags, opts, now) {
      const o = typeof opts === 'object' && opts !== null ? opts : { noise: !!opts, smooth: true };
      const smooth = o.smooth !== false;
      const seen = new Set();
      for (const t of tags || []) {
        if (!t || !fin(t.x) || !fin(t.y)) continue;
        seen.add(t.tag);
        const fixT = now - (fin(t.age) ? t.age : 0);
        let tr = tracks.get(t.tag);
        const useEst = smooth && fin(t.ex) && fin(t.ey);
        if (!tr) {
          tr = { rawX: t.x, rawY: t.y, rawT: fixT, jumps: -1 };
          jumpTo(tr, useEst ? t.ex : t.x, useEst ? t.ey : t.y, now);
          tracks.set(t.tag, tr);
          if (!useEst) continue;
        }
        if (useEst) {
          const cur = at(tr, now);
          let ox = cur[0] - t.ex, oy = cur[1] - t.ey;
          if (Math.hypot(ox, oy) > SNAP_M) { ox = 0; oy = 0; tr.jumps = (tr.jumps || 0) + 1; }
          tr.est = true; tr.ex = t.ex; tr.ey = t.ey; tr.ox = ox; tr.oy = oy; tr.t0 = now;
          tr.vx = fin(t.evx) ? t.evx : 0; tr.vy = fin(t.evy) ? t.evy : 0;
          tr.rawX = t.x; tr.rawY = t.y; tr.rawT = fixT;
          continue;
        }
        if (t.x === tr.rawX && t.y === tr.rawY && !tr.est) continue;   // the same sample again: frames outpace samples
        const gap = fixT - tr.rawT;
        tr.rawX = t.x; tr.rawY = t.y; tr.rawT = fixT;
        const cur = at(tr, now);
        if (!smooth || tr.est || !(gap > 0) || gap > GAP_S || Math.hypot(t.x - cur[0], t.y - cur[1]) > SNAP_M) jumpTo(tr, t.x, t.y, now);
        else { tr.fx = cur[0]; tr.fy = cur[1]; tr.tx = t.x; tr.ty = t.y; tr.t0 = now; tr.dur = clamp(gap, GLIDE_MIN_S, GAP_S); }
      }
      for (const k of [...tracks.keys()]) if (!seen.has(k)) tracks.delete(k);
    }

    return {
      update,
      // where to draw that tag now ([x, y] in metres), or null for a tag with no fix
      pos(tag, now) { const tr = tracks.get(tag); return tr ? at(tr, now) : null; },
      // the presenter holds the tag (a drag): draw it there
      hold(tag, x, y, now) { const tr = tracks.get(tag); if (tr) jumpTo(tr, x, y, now); },
      // how many times that tag's dot jumped instead of moving smoothly since it appeared (tests)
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

  // SVG path data of the trail: straight segments (M ... L ...) through the points, a new M after a break.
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

  window.LocusMotion = { create, trailPath, trailPieces, GAP_S, SNAP_M, TRAIL_GAP_S, BLEND_S, CATCH_MPS, EXTRAP_S };
})();
