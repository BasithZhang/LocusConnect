// Layout elements on a room map (shared by the Live demo map, the phone's mini-map, Edit layout and the analysis):
// doors with their role (green arrow in = entrance, red arrow out = exit, both arrows = in and out), barriers as a
// dashed line, closed areas hatched, obstacles as solid blocks. Pure strings: each caller passes its own scale.
(() => {
  'use strict';
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const NORMAL = { top: [0, 1], bottom: [0, -1], left: [1, 0], right: [-1, 0] };
  const ROLE = { both: 'in and out', entrance: 'entrance', exit: 'exit' };

  // the doors of a venue / layout dict: "doors", else the legacy "door" [x0, x1] on the top wall
  function doorsOf(v, W, D) {
    const raw = Array.isArray(v.doors) && v.doors.length ? v.doors
      : (Array.isArray(v.door) && v.door.length === 2 ? [{ wall: 'top', span: v.door, role: 'both' }] : []);
    return raw.map(d => {
      const wall = d.wall || 'top', [a, b] = d.span, role = d.role || 'both';
      const pt = (s, dep) => wall === 'top' ? [s, dep] : wall === 'bottom' ? [s, D - dep] : wall === 'left' ? [dep, s] : [W - dep, s];
      return { wall, a, b, role, normal: NORMAL[wall], pt, p0: pt(a, 0), p1: pt(b, 0), mid: pt((a + b) / 2, 0) };
    });
  }
  const doorName = (doors, i) => doors.length === 1 ? 'Door' : 'Door ' + (i + 1);

  // arrow just inside the room at door point m (metres), pointing in (inward) or out; u() maps metres to units
  function arrow(m, n, inward, u, cls) {
    const near = [m[0] + n[0] * 0.12, m[1] + n[1] * 0.12], far = [m[0] + n[0] * 0.62, m[1] + n[1] * 0.62];
    const [f, t] = inward ? [near, far] : [far, near];
    const dx = Math.sign(t[0] - f[0]), dy = Math.sign(t[1] - f[1]);
    const h = 0.17, w = 0.12;
    const hx = t[0] - dx * h, hy = t[1] - dy * h;
    return '<path class="' + cls + '" d="M' + u(f[0]) + ' ' + u(f[1]) + 'L' + u(t[0]) + ' ' + u(t[1]) +
      'M' + u(hx - dy * w) + ' ' + u(hy + dx * w) + 'L' + u(t[0]) + ' ' + u(t[1]) + 'L' + u(hx + dy * w) + ' ' + u(hy - dx * w) + '"/>';
  }

  // opts: {prefix: CSS class prefix ('dm' | 'pm' | 'an'), labels: true, phone: false}
  function marks(v, W, D, u, opts) {
    const o = Object.assign({ prefix: 'dm', labels: true }, opts || {});
    const p = o.prefix;
    let h = '';
    const hatch = 'lx-hatch-' + p, gap = Math.max(4, u(0.12));
    if ((v.closed || []).length) {
      h += '<defs><pattern id="' + hatch + '" width="' + gap + '" height="' + gap + '" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">' +
        '<line x1="0" y1="0" x2="0" y2="' + gap + '" class="lx-hatch-line"/></pattern></defs>';
    }
    for (const r of v.closed || []) {
      h += '<g class="' + p + '-closed-g lx-closed-g"><title>Closed area: nobody goes in</title><rect x="' + u(r[0]) + '" y="' + u(r[1]) +
        '" width="' + u(r[2] - r[0]) + '" height="' + u(r[3] - r[1]) + '" fill="url(#' + hatch + ')" class="lx-closed"/></g>';
    }
    for (const r of v.blocks || v.obstacles_el || []) {
      h += '<g class="' + p + '-block-g"><title>Obstacle</title><rect x="' + u(r[0]) + '" y="' + u(r[1]) +
        '" width="' + u(r[2] - r[0]) + '" height="' + u(r[3] - r[1]) + '" rx="2" class="lx-block"/></g>';
    }
    for (const b of v.barriers || []) {
      const pts = (b.points || b).map(q => u(q[0]) + ',' + u(q[1])).join(' ');
      h += '<polyline points="' + pts + '" class="lx-barrier"><title>Barrier: nobody crosses it</title></polyline>';
    }
    const doors = doorsOf(v, W, D);
    doors.forEach((d, i) => {
      const name = doorName(doors, i);
      h += '<g class="lx-door-g lx-' + d.role + '"><title>' + esc(name) + ' (' + ROLE[d.role] + ')</title>' +
        '<line x1="' + u(d.p0[0]) + '" y1="' + u(d.p0[1]) + '" x2="' + u(d.p1[0]) + '" y2="' + u(d.p1[1]) + '" class="' + p + '-door lx-door"/>';
      const along = d.wall === 'top' || d.wall === 'bottom' ? [1, 0] : [0, 1];
      const off = d.role === 'both' ? 0.18 : 0;
      if (d.role !== 'exit') h += arrow([d.mid[0] - along[0] * off, d.mid[1] - along[1] * off], d.normal, true, u, 'lx-arrow lx-in');
      if (d.role !== 'entrance') h += arrow([d.mid[0] + along[0] * off, d.mid[1] + along[1] * off], d.normal, false, u, 'lx-arrow lx-out');
      if (o.labels) {
        const word = d.role === 'both' ? (o.phone ? 'Entrance · exit' : name) : (d.role === 'entrance' ? 'Entrance' : 'Exit');
        const text = doors.length > 1 && !o.phone && d.role !== 'both' ? name + ' · ' + word : word;
        // outside the wall: above the top wall, below the bottom one, turned along a side wall
        const pos = d.wall === 'top' ? 'translate(' + u(d.mid[0]) + ' ' + u(-0.14) + ')'
          : d.wall === 'bottom' ? 'translate(' + u(d.mid[0]) + ' ' + u(D + 0.3) + ')'
          : d.wall === 'left' ? 'translate(' + u(-0.1) + ' ' + u(d.mid[1]) + ') rotate(-90)'
          : 'translate(' + u(W + 0.1) + ' ' + u(d.mid[1]) + ') rotate(90)';
        h += '<text transform="' + pos + '" text-anchor="middle" class="' + p + '-axis lx-door-label">' + esc(text) + '</text>';
      }
      h += '</g>';
    });
    return h;
  }

  window.LocusLayoutDraw = { marks, doorsOf, doorName, ROLE };
})();
