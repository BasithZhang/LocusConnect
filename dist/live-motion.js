// Smooth drawing of live positions on the Live demo map (window.LocusMotion). Display only: the fog node's density,
// alerts, presence and stats keep using the positions it received; nothing here is sent back.
//  - Glide: each dot moves from where it is drawn to its newest position over one update interval (about 0.2 s, the
//    5 Hz UWB rate), keeps going for at most EXTRAP_S after that (back to the last fix if none follows), and jumps at once when the move is over SNAP_M
//    (a drag, someone re-entering).
//  - Noise On: the dot shows a constant-velocity (alpha-beta) estimate per tag instead of each noisy fix.
//  - Trails: drawn as Catmull-Rom curves, the noisy ones through the same filter.
(() => {
  'use strict';
  const SNAP_M = 1.5;
  const EXTRAP_S = 0.1;
  const GLIDE_MIN_S = 0.06, GLIDE_MAX_S = 0.4, GLIDE_DEFAULT_S = 0.2;
  const ALPHA = 0.35, BETA = 0.06;          // alpha-beta gains for 5 Hz fixes with about 0.15 m of noise
  const TRAIL_ALPHA = 0.5, TRAIL_BETA = 0.1; // the trail is thinned to 2 points a second: follow it a little closer
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  function create() {
    const tracks = new Map();

    function at(tr, now) {
      const el = now - tr.t0;
      if (el <= tr.dur) {
        const k = tr.dur > 0 ? el / tr.dur : 1;
        return [tr.fx + (tr.tx - tr.fx) * k, tr.fy + (tr.ty - tr.fy) * k];
      }
      // no newer fix yet: carry on along the last move for at most EXTRAP_S, hold, then ease back to the last fix
      const o = el - tr.dur, E = EXTRAP_S;
      const over = o <= E ? o : o <= 2 * E ? E : Math.max(0, 3 * E - o);
      return [tr.tx + (tr.tx - tr.fx) / tr.dur * over, tr.ty + (tr.ty - tr.fy) / tr.dur * over];
    }

    function jumpTo(tr, x, y, now) {
      tr.fx = tr.tx = tr.ex = x; tr.fy = tr.ty = tr.ey = y;
      tr.vx = tr.vy = 0; tr.t0 = now;
    }

    // tags: [{tag, x, y, age}] of one snapshot (x null: no fix); noise: the snapshot's UWB noise switch; now: seconds.
    function update(tags, noise, now) {
      const seen = new Set();
      for (const t of tags || []) {
        if (!t || !fin(t.x) || !fin(t.y)) continue;
        seen.add(t.tag);
        const fixT = now - (fin(t.age) ? t.age : 0);
        let tr = tracks.get(t.tag);
        if (!tr) {
          tr = { rawX: t.x, rawY: t.y, rawT: fixT, dur: GLIDE_DEFAULT_S };
          jumpTo(tr, t.x, t.y, now);
          tracks.set(t.tag, tr);
          continue;
        }
        if (t.x === tr.rawX && t.y === tr.rawY) continue;   // the same fix again: frames come faster than fixes
        const gap = fixT - tr.rawT;
        const dt = clamp(gap, 0.02, 1.0);
        if (gap > 0 && gap < 2 * GLIDE_MAX_S) tr.dur = clamp(0.6 * tr.dur + 0.4 * gap, GLIDE_MIN_S, GLIDE_MAX_S);
        tr.rawX = t.x; tr.rawY = t.y; tr.rawT = fixT;
        let ex = t.x, ey = t.y;
        if (noise) {
          const px = tr.ex + tr.vx * dt, py = tr.ey + tr.vy * dt;
          const rx = t.x - px, ry = t.y - py;
          if (Math.hypot(rx, ry) <= SNAP_M) {
            ex = px + ALPHA * rx; ey = py + ALPHA * ry;
            tr.vx += BETA * rx / dt; tr.vy += BETA * ry / dt;
          } else { tr.vx = tr.vy = 0; }
        } else { tr.vx = tr.vy = 0; }
        tr.ex = ex; tr.ey = ey;
        const cur = at(tr, now);
        if (Math.hypot(ex - cur[0], ey - cur[1]) > SNAP_M) jumpTo(tr, ex, ey, now);
        else { tr.fx = cur[0]; tr.fy = cur[1]; tr.tx = ex; tr.ty = ey; tr.t0 = now; }
      }
      for (const k of [...tracks.keys()]) if (!seen.has(k)) tracks.delete(k);
    }

    return {
      update,
      // where to draw that tag now ([x, y] in metres), or null for a tag with no fix
      pos(tag, now) { const tr = tracks.get(tag); return tr ? at(tr, now) : null; },
      // the presenter holds the tag (a drag): draw it there, and glide on from there afterwards
      hold(tag, x, y, now) { const tr = tracks.get(tag); if (tr) jumpTo(tr, x, y, now); },
      clear() { tracks.clear(); },
      size() { return tracks.size; },
    };
  }

  // [[x, y, t], ...] -> [[x, y], ...]: with noise, the same constant-velocity filter, run forwards along the trail.
  function smoothTrail(points, noise) {
    const pts = (points || []).filter(p => p && fin(p[0]) && fin(p[1]));
    if (!noise) return pts.map(p => [p[0], p[1]]);
    const out = [];
    let ex = 0, ey = 0, vx = 0, vy = 0, last = null;
    for (const p of pts) {
      if (last === null) { ex = p[0]; ey = p[1]; }
      else {
        const dt = clamp(fin(p[2]) && fin(last[2]) ? p[2] - last[2] : 0.5, 0.05, 2.0);
        const px = ex + vx * dt, py = ey + vy * dt, rx = p[0] - px, ry = p[1] - py;
        if (Math.hypot(rx, ry) > SNAP_M) { ex = p[0]; ey = p[1]; vx = vy = 0; }
        else { ex = px + TRAIL_ALPHA * rx; ey = py + TRAIL_ALPHA * ry; vx += TRAIL_BETA * rx / dt; vy += TRAIL_BETA * ry / dt; }
      }
      out.push([ex, ey]);
      last = p;
    }
    return out;
  }

  // SVG path data of a Catmull-Rom curve through [[x, y], ...] (scaled by toUnits); a gap over SNAP_M starts a new piece.
  function curvePath(pts, toUnits) {
    const f = toUnits || (v => v);
    const n = v => Math.round(f(v) * 10) / 10;
    let d = '';
    let piece = [];
    const flush = () => {
      if (piece.length) d += 'M' + n(piece[0][0]) + ' ' + n(piece[0][1]);
      for (let i = 0; i < piece.length - 1; i++) {
        const p0 = piece[Math.max(0, i - 1)], p1 = piece[i], p2 = piece[i + 1], p3 = piece[Math.min(piece.length - 1, i + 2)];
        d += 'C' + n(p1[0] + (p2[0] - p0[0]) / 6) + ' ' + n(p1[1] + (p2[1] - p0[1]) / 6) + ' ' +
          n(p2[0] - (p3[0] - p1[0]) / 6) + ' ' + n(p2[1] - (p3[1] - p1[1]) / 6) + ' ' + n(p2[0]) + ' ' + n(p2[1]);
      }
      piece = [];
    };
    for (const p of pts || []) {
      const prev = piece[piece.length - 1];
      if (prev && Math.hypot(p[0] - prev[0], p[1] - prev[1]) > SNAP_M) flush();
      piece.push(p);
    }
    flush();
    return d;
  }

  window.LocusMotion = { create, smoothTrail, curvePath, SNAP_M, EXTRAP_S };
})();
