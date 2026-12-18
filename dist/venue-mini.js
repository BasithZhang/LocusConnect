// The small venue map shared by the attendee phone (phone.js) and the exhibitor page (exhibitor.js): the floor (a
// polygon ground's real outline, else the room's rectangle), the stage, doors / barriers / closed areas through
// layout-draw.js, exit badges and booths. A room (the classroom) is drawn at 100 units per metre exactly as the phone
// always did; a big venue (the festival ground) at 30 units per metre, looked at through a window of WIN_M metres
// around the visitor (or the booth), so booths stay readable on a phone. Pure strings and numbers.
(() => {
  'use strict';
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const BIG_M = 30;          // a venue longer than this (m) is "big"
  const BIG_S = 30;          // units per metre on a big venue
  const WIN_M = 40;          // the window's width on a big venue (m)
  const BASE_W = 950;        // a 9 m classroom's map width in units: the dot is drawn at this map's on-screen size

  function metrics(v) {
    const W = v.room.width, D = v.room.depth;
    const big = Math.max(W, D) > BIG_M;
    const S = big ? BIG_S : 100;
    const u = m => Math.round(m * S * 10) / 10;
    return { W, D, big, S, u, poly: !!(v.walkable && v.walkable.outer && v.walkable.outer.length > 2) };
  }

  // the whole map's view box (the classroom: as it always was)
  const wholeBox = m => [-25, -45, m.u(m.W) + 50, m.u(m.D) + 70];
  // a window of WIN_M metres centred on a point (metres), kept on the map
  function windowBox(m, cx, cy, win) {
    const w = m.u(win || WIN_M), h = Math.round(w * 0.85);
    const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
    const x = clamp(m.u(cx) - w / 2, -25, m.u(m.W) + 25 - w), y = clamp(m.u(cy) - h / 2, -45, m.u(m.D) + 25 - h);
    return [Math.round(x), Math.round(y), w, h];
  }
  // how much to draw the visitor's dot bigger so it keeps one on-screen size whatever the view box (1 in a room)
  const dotScale = (m, box) => m.big ? Math.max(1, box[2] / BASE_W) : 1;

  // floor, stage, layout marks and exit badges
  function floor(v, m) {
    const { W, D, u } = m;
    let g;
    if (m.poly) {     // a polygon ground: the box around it is not walkable
      const ring = pts => 'M' + pts.map(p => u(p[0]) + ' ' + u(p[1])).join('L') + 'Z';
      g = '<rect x="0" y="0" width="' + u(W) + '" height="' + u(D) + '" class="pm-outside"/>' +
        '<path d="' + ring(v.walkable.outer) + (v.walkable.holes || []).map(ring).join('') + '" fill-rule="evenodd" class="pm-floor pm-ground"/>';
    } else g = '<rect x="0" y="0" width="' + u(W) + '" height="' + u(D) + '" rx="8" class="pm-floor"/>';
    const tables = new Set(v.booths.map(b => b.table.join(',')));
    const elements = new Set((v.closed || []).concat(v.blocks || [], v.outside || []).map(r => r.join(',')));
    for (const o of v.obstacles || []) {
      if (tables.has(o.join(',')) || elements.has(o.join(','))) continue;
      g += '<rect x="' + u(o[0]) + '" y="' + u(o[1]) + '" width="' + u(o[2] - o[0]) + '" height="' + u(o[3] - o[1]) + '" rx="5" class="pm-stage"/>' +
        '<text x="' + u((o[0] + o[2]) / 2) + '" y="' + (u((o[1] + o[3]) / 2) + 8) + '" text-anchor="middle" class="pm-stage-label">STAGE</text>';
    }
    if (window.LocusLayoutDraw) {   // doors (by role), barriers, closed areas and obstacles; an exit badge on each exit
      g += LocusLayoutDraw.marks(v, W, D, u, { prefix: 'pm', phone: true, k: 100 / m.S });
      for (const d of LocusLayoutDraw.doorsOf(v, W, D)) {
        if (d.role === 'entrance') continue;
        const rot = { top: 0, bottom: 180, left: -90, right: 90 }[d.wall];
        g += '<g class="pm-exit" transform="translate(' + u(d.mid[0]) + ' ' + u(d.mid[1]) + ') rotate(' + rot + ')"><title>Exit</title><circle r="13"/><path d="M0 9V-6M-6 0l6-6 6 6"/></g>';
      }
    }
    return g;
  }

  // booth groups. opts.interactive: a button (the phone); opts.here: the booth id drawn as "here" (the exhibitor's own)
  function booths(v, m, opts) {
    const o = opts || {}, u = m.u;
    let g = '';
    for (const b of v.booths) {
      const [a0, a1, a2, a3] = b.area, [t0, t1, t2, t3] = b.table;
      const cx = u((t0 + t2) / 2), cy = u((t1 + t3) / 2), tall = (t3 - t1) > (t2 - t0);
      const label = String(b.name).split(/\s+/)[0];
      const room = u(Math.max(t2 - t0, t3 - t1)) - 14;
      const size = Math.max(18, Math.min(34, room / (0.6 * Math.max(4, label.length))));
      g += '<g class="pm-booth' + (o.here === b.id ? ' is-here' : '') + '" data-booth="' + esc(b.id) + '"' +
        (o.interactive ? ' role="button" tabindex="0"' : '') + ' aria-label="' + esc(b.name) + '">' +
        '<rect x="' + u(a0) + '" y="' + u(a1) + '" width="' + u(a2 - a0) + '" height="' + u(a3 - a1) + '" rx="10" class="pm-area"/>' +
        '<rect x="' + u(t0) + '" y="' + u(t1) + '" width="' + u(t2 - t0) + '" height="' + u(t3 - t1) + '" rx="7" class="pm-table"/>' +
        '<text transform="translate(' + cx + ' ' + cy + ')' + (tall ? ' rotate(-90)' : '') + '" y="' + Math.round(size * 0.35) + '" text-anchor="middle" class="pm-label" style="font-size:' + size.toFixed(1) + 'px">' + esc(label) + '</text>' +
        '<g class="pm-check" transform="translate(' + (u(t2) - 4) + ' ' + (u(t1) + 4) + ')"><circle r="17"/><path d="M-8 0l5 5 10-10"/></g>' +
        '</g>';
    }
    return g;
  }

  window.LocusMiniMap = { metrics, wholeBox, windowBox, dotScale, floor, booths, WIN_M };
})();
