// Edit layout (Live demo, organizer only): a build sidebar on the left of the monitor's map (click or drag elements onto
// the room), save the plan as a named layout, and run the
// live crowd on it. Besides booths and the stage a layout has 1-4 doors (each on a wall, role in and out / entrance /
// exit), barriers (cordon lines nobody crosses), closed areas and obstacles. The fog node checks every change
// (backend/layout_planner.py): overlaps, a blocked door, no entrance or no exit and sealed-off booths are refused,
// narrow aisles (red bands) and booths visitors cannot reach are warned. Snap: 0.1 m.
(() => {
  'use strict';
  const D = () => window.LocusDemo;
  const $ = id => document.getElementById(id);
  const S = () => (D() && D().scale ? D().scale() : 100);   // SVG units per metre (demo.js: fewer on a big venue)
  const SNAP = 0.1;
  const u = m => Math.round(m * S() * 10) / 10;
  const snap = m => Math.round(m / SNAP) * SNAP;
  const r1 = m => Math.round(m * 1000) / 1000;
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const HINT = 'Drag a table to move its booth, drag a visitor area (dashed) to move only where visitors stand, and ' +
    'drag a corner square to resize. Drag a door along a wall or onto another wall (its end square sets the width) and ' +
    'pick its Role: in and out, entrance or exit. Add barriers (drag the line or its points; double-click the line for ' +
    'a corner), closed areas and obstacles. Arrow keys nudge the selection by 0.1 m, Delete removes it. Red bands mark ' +
    'aisles narrower than 0.9 m. Save under a new name, then press Use this layout.';
  const MAX_DOORS = 4, MAX_BARRIERS = 8, MAX_POINTS = 8, MAX_CLOSED = 6, MAX_OBSTACLES = 12;
  const DOOR_MIN = 0.9, DOOR_MAX = 3.0, DOOR_CLEAR = 1.0;
  const ROLE_TEXT = { both: 'in and out', entrance: 'entrance', exit: 'exit' };

  // {base, name, title, readonly, width, depth, doors: [{wall, span, role}], stage, booths: [{id, name, table, area}],
  //  barriers: [{points}], closed: [rect], obstacles: [rect]}
  let plan = null;
  let result = null;         // the fog node's latest check
  let layouts = [], active = '';
  // the selection: a booth id, or "door:i", "barrier:i", "closed:i", "obstacle:i" (booth ids never hold a colon)
  let selected = null, drag = null, checkTimer = null, checkSeq = 0, editing = false;

  const req = async (method, url, body) => {
    const r = await fetch(D().withToken(url), {
      method, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined,
    });
    let data = null;
    try { data = await r.json(); } catch (_) { /* empty */ }
    if (!r.ok) {
      const d = data && data.detail;
      throw new Error(typeof d === 'string' ? d : 'Request failed (' + r.status + ')');
    }
    return data;
  };
  const payload = () => ({
    base: plan.base, doors: plan.doors, stage: plan.stage,
    booths: plan.booths.map(b => ({ id: b.id, name: b.name, table: b.table, area: b.area })),
    barriers: plan.barriers, closed: plan.closed, obstacles: plan.obstacles,
  });
  const element = key => {        // [kind, index] of a selected element, or null for a booth / nothing
    const m = /^(door|barrier|closed|obstacle):(\d+)$/.exec(key || '');
    return m ? [m[1], +m[2]] : null;
  };
  const wallLen = wall => (wall === 'top' || wall === 'bottom') ? plan.width : plan.depth;
  function doorZone(d, depth) {   // the rectangle in front of a door, `depth` metres into the room
    const [a, b] = d.span, W = plan.width, Dp = plan.depth, k = depth == null ? DOOR_CLEAR : depth;
    if (d.at != null) {           // a gate on an inner edge of a festival ground
      const c = d.at;
      return { top: [a, c, b, c + k], bottom: [a, c - k, b, c], left: [c, a, c + k, b], right: [c - k, a, c, b] }[d.wall];
    }
    return { top: [a, 0, b, k], bottom: [a, Dp - k, b, Dp], left: [0, a, k, b], right: [W - k, a, W, b] }[d.wall];
  }

  // ------------------------------------------------------------ panel
  // A game-style build sidebar on the left of the map: a palette of elements (icon, name, how many of how many),
  // each clicked to add it in the first free spot or dragged straight onto the map; under it the selected element,
  // the fog node's check, and the layout / save controls.
  const svgIcon = (d, cls) => '<svg class="' + (cls || 'lp-ic') + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ' +
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + d + '</svg>';
  const ICON = {
    booth: '<path d="M4 9.5 5.5 4h13L20 9.5"/><path d="M4 9.5h16v1.2a2.7 2.7 0 0 1-5.3 0 2.7 2.7 0 0 1-5.4 0 2.7 2.7 0 0 1-5.3 0z"/><path d="M5.5 13.5V20h13v-6.5"/><path d="M10 20v-3.8h4V20"/>',
    door: '<path d="M6 21V4.2c0-.7.5-1.2 1.2-1.2h9.6c.7 0 1.2.5 1.2 1.2V21"/><path d="M3 21h18"/><circle cx="14.6" cy="12.4" r="1" fill="currentColor"/>',
    barrier: '<path d="M5 7v13M19 7v13"/><path d="M5 10.5h14" stroke-dasharray="2.6 2.4"/><path d="M3 20h4M17 20h4"/><circle cx="5" cy="5.3" r="1.5"/><circle cx="19" cy="5.3" r="1.5"/>',
    closed: '<rect x="3.5" y="3.5" width="17" height="17" rx="2.5"/><path d="M3.5 12 12 3.5M4.2 19.8 19.8 4.2M12 20.5l8.5-8.5"/>',
    obstacle: '<path d="M12 3 20 7.5v9L12 21l-8-4.5v-9z"/><path d="M4 7.5 12 12l8-4.5M12 12v9"/>',
    layout: '<path d="M9 4 3 6.5v13.5l6-2.5 6 2.5 6-2.5V4l-6 2.5z"/><path d="M9 4v13.5M15 6.5V20"/>',
    check: '<path d="M12 3 4.5 6v5.5c0 4.6 3.2 8.1 7.5 9.5 4.3-1.4 7.5-4.9 7.5-9.5V6z"/><path d="m8.8 12.2 2.3 2.3 4.2-4.5"/>',
    save: '<path d="M5 3.5h11.5L20.5 7.5V19a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 19V5A1.5 1.5 0 0 1 5 3.5z"/><path d="M7.5 3.5v5h8v-5M7.5 20.5v-6h9v6"/>',
    cursor: '<path d="m5 3 14 7.5-6.2 1.6L10 18.5z"/>',
    trash: '<path d="M4 7h16M9.5 7V4.5h5V7M6 7l1 13h10l1-13"/><path d="M10 11v5.5M14 11v5.5"/>',
  };
  const TOOLS = [
    { kind: 'booth', id: 'lp-add', name: 'Booth', sub: 'table + visitor area', max: 16,
      title: 'Booth: click to add one in the first free spot, or drag it onto the map. A booth is a table with a visitor area in front.' },
    { kind: 'door', id: 'lp-add-door', name: 'Door', sub: 'on a wall', max: MAX_DOORS,
      title: 'Door (up to 4): click to add one on a free stretch of wall, or drag it onto a wall. Then set its role: in and out, entrance or exit.' },
    { kind: 'barrier', id: 'lp-add-barrier', name: 'Barrier', sub: 'cordon line', max: MAX_BARRIERS,
      title: 'Barrier: a cordon line nobody crosses, e.g. a queue line or a one-way divider. Click or drag onto the map; double-click it there to add a corner.' },
    { kind: 'closed', id: 'lp-add-closed', name: 'Closed area', sub: 'nobody enters', max: MAX_CLOSED,
      title: 'Closed area: a cordoned-off rectangle nobody enters. Click or drag onto the map.' },
    { kind: 'obstacle', id: 'lp-add-obstacle', name: 'Obstacle', sub: 'pillar, equipment', max: MAX_OBSTACLES,
      title: 'Obstacle: a pillar, table or piece of equipment people walk round. Click or drag onto the map.' },
  ];
  const KIND_NAME = { booth: 'Booth', door: 'Door', barrier: 'Barrier', closed: 'Closed area', obstacle: 'Obstacle' };
  const countOf = kind => !plan ? 0 : kind === 'booth' ? plan.booths.length : kind === 'door' ? plan.doors.length
    : kind === 'barrier' ? plan.barriers.length : kind === 'closed' ? plan.closed.length : plan.obstacles.length;

  function buildPanel() {
    const panel = $('lp-panel');
    if (!panel || panel.dataset.built) return;
    panel.dataset.built = '1';
    // the sidebar sits on the left of the map, inside the map body
    const body = document.querySelector('.demo-map-body');
    if (body && panel.parentNode !== body) body.insertBefore(panel, body.firstChild);
    panel.classList.add('lp-side');
    panel.setAttribute('aria-label', 'Layout builder');
    const sec = (icon, title, inner, extra) => '<section class="lp-sec"' + (extra || '') + '><h3 class="lp-sec-h">' + svgIcon(ICON[icon]) +
      '<span>' + title + '</span></h3>' + inner + '</section>';
    panel.innerHTML =
      '<header class="lp-side-head"><div class="lp-side-title">' + svgIcon(ICON.layout, 'lp-ic lp-ic-lg') +
        '<div><strong>Layout builder</strong><span>Plan the room for the live crowd</span></div></div>' +
        '<details class="lp-help"><summary title="Show how the layout builder works.">How to use</summary><p>' + esc(HINT) +
        ' Big outdoor venues are planned in the Studio instead.</p></details></header>' +
      sec('layout', 'Layout',
        '<label class="lp-field lp-full" title="The saved layouts. The original classroom is read-only."><select id="lp-layout"></select></label>' +
        '<div class="lp-row2">' +
          '<button type="button" class="button demo-small" id="lp-open" title="Load the chosen layout into the editor (unsaved changes are lost).">Open</button>' +
          '<button type="button" class="button demo-small primary" id="lp-switch" title="Run the live crowd on the chosen layout. The running event is ended and its reports are kept.">Use this layout</button>' +
        '</div>') +
      sec('booth', 'Build', '<p class="lp-tip">Click to add · drag onto the map to place</p>' +
        '<div class="lp-tools" role="toolbar" aria-label="Elements to add">' +
        TOOLS.map(t => '<button type="button" class="lp-tool lp-k-' + t.kind + '" id="' + t.id + '" data-tool="' + t.kind + '" title="' + esc(t.title) + '">' +
          '<span class="lp-tool-ic">' + svgIcon(ICON[t.kind]) + '</span>' +
          '<span class="lp-tool-txt"><span class="lp-tool-name">' + t.name + '</span><span class="lp-tool-sub">' + t.sub + '</span></span>' +
          '<span class="lp-tool-count" id="lp-count-' + t.kind + '">0/' + t.max + '</span></button>').join('') +
        '</div>') +
      sec('cursor', 'Selected',
        '<div class="lp-sel" id="lp-sel"><span class="lp-sel-ic" id="lp-sel-ic">' + svgIcon(ICON.cursor) + '</span>' +
          '<div class="lp-sel-txt"><strong id="lp-sel-name">Nothing selected</strong><span id="lp-sel-sub">Click something on the map</span></div></div>' +
        '<label class="lp-field lp-full" id="lp-name-row" title="The selected booth\'s name, as visitors see it."><span class="demo-label">Booth name</span><input id="lp-name" maxlength="60" placeholder="Select a booth"></label>' +
        '<label class="lp-field lp-full" id="lp-role-row" title="The selected door\'s role: people come in and go out (in and out), only come in (entrance) or only go out (exit). A layout needs at least one way in and one way out."><span class="demo-label">Role</span>' +
          '<select id="lp-door-role"><option value="both">In and out</option><option value="entrance">Entrance</option><option value="exit">Exit</option></select></label>' +
        '<button type="button" class="button demo-small lp-remove" id="lp-remove" title="Remove the selected booth, door, barrier, closed area or obstacle (Delete).">' + svgIcon(ICON.trash) + 'Remove</button>') +
      sec('check', 'Check <span class="lp-badge" id="lp-badge">…</span>', '<ul class="lp-issues" id="lp-issues" aria-live="polite"></ul>') +
      sec('save', 'Save',
        '<label class="lp-field lp-full" title="Save under this name: a-z, 0-9, - and _ only. The original classroom cannot be overwritten."><span class="demo-label">Save as</span><input id="lp-save-name" maxlength="40" placeholder="my-layout" pattern="[a-z0-9_-]+"></label>' +
        '<div class="lp-row2">' +
          '<button type="button" class="button demo-small primary" id="lp-save" title="Save this layout under the name. Refused while a problem is listed in red.">Save</button>' +
          '<button type="button" class="button demo-small" id="lp-done" title="Leave the editor and show the live crowd again (unsaved changes are kept until you reload).">Done</button>' +
        '</div>', ' data-last="1"');
    $('lp-open').addEventListener('click', () => open($('lp-layout').value));
    $('lp-switch').addEventListener('click', switchTo);
    $('lp-remove').addEventListener('click', removeSelected);
    panel.querySelectorAll('.lp-tool').forEach(btn => {
      btn.addEventListener('click', () => {
        if (paletteDragged) { paletteDragged = false; return; }       // a drag onto the map already placed it
        addKind(btn.dataset.tool);
      });
      btn.addEventListener('pointerdown', e => paletteDown(e, btn));
    });
    $('lp-door-role').addEventListener('change', () => {
      const el = element(selected);
      if (!el || el[0] !== 'door') return;
      plan.doors[el[1]].role = $('lp-door-role').value;
      draw();
      check();
    });
    $('lp-save').addEventListener('click', save);
    $('lp-done').addEventListener('click', () => setEditing(false));
    $('lp-name').addEventListener('input', () => {
      const b = booth(selected);
      if (!b) return;
      b.name = $('lp-name').value.slice(0, 60);
      draw();
      scheduleCheck();
    });
  }

  function say(text, isError) { if (D()) D().say(text, isError); }

  async function loadList() {
    const data = await req('GET', '/api/layouts');
    layouts = data.layouts; active = data.active;
    const sel = $('lp-layout');
    const keep = sel.value;
    sel.innerHTML = layouts.map(l => '<option value="' + esc(l.name) + '">' + esc(l.title) + ' (' + esc(l.name) + ')' +
      (l.readonly ? ' · read-only' : '') + (l.name === active ? ' · in use' : '') + '</option>').join('');
    sel.value = layouts.some(l => l.name === keep) ? keep : active;
  }

  async function open(name) {
    try {
      const l = await req('GET', '/api/layouts/' + encodeURIComponent(name));
      const doors = Array.isArray(l.doors) && l.doors.length ? l.doors : [{ wall: 'top', span: l.door, role: 'both' }];
      plan = { base: l.name, name: l.name, title: l.title, readonly: l.readonly, width: l.width, depth: l.depth,
        doors: doors.map(d => Object.assign({ wall: d.wall || 'top', span: d.span.slice(), role: d.role || 'both' }, d.at != null ? { at: d.at } : {})),
        // a festival ground (edit "booths"): its outline and gates are fixed; only what stands on it moves
        edit: l.edit || 'full', walkable: l.walkable || null, outside: l.outside || [], buildings: l.buildings || [],
        maxBooths: l.edit === 'booths' ? Math.max(16, l.booths.length + 8) : 16,
        stage: (l.stage || l.desk) ? (l.stage || l.desk).slice() : null, anchors: l.anchors || [],
        booths: l.booths.map(b => ({ id: b.id, name: b.name, table: b.table.slice(), area: b.area.slice() })),
        barriers: (l.barriers || []).map(b => ({ points: b.points.map(q => q.slice()) })),
        closed: (l.closed || []).map(r => r.slice()), obstacles: (l.obstacles || []).map(r => r.slice()) };
      selected = null;
      $('lp-save-name').value = l.readonly ? l.name.replace(/_/g, '-') + '-plan' : l.name;
      $('lp-layout').value = l.name;
      syncSelection();
      draw();
      check();
    } catch (e) { say(e.message, true); }
  }

  async function setEditing(on) {
    buildPanel();
    editing = on;
    const btn = $('demo-edit-layout');
    if (btn) btn.setAttribute('aria-pressed', String(on));
    $('lp-panel').hidden = !on;
    const mp = document.querySelector('.demo-map-panel');
    if (mp) mp.classList.toggle('is-planning', on);
    if (!on) {
      $('demo-l-plan').innerHTML = '';
      const v = D().venue;
      if (v && D().frame) D().frame(v.room.width, v.room.depth);   // back to the layout in use
      return;
    }
    try {
      await loadList();
      if (!plan) await open(active); else { draw(); check(); }
    } catch (e) { say(e.message, true); }
  }

  // ------------------------------------------------------------ editing
  const booth = id => plan && plan.booths.find(b => b.id === id);
  function syncSelection() {
    const b = booth(selected), el = element(selected);
    $('lp-name').value = b ? b.name : '';
    $('lp-name').disabled = !b;
    $('lp-name-row').hidden = !b;
    $('lp-remove').disabled = !b && !el;
    $('lp-remove').hidden = !b && !el;
    const door = el && el[0] === 'door' ? plan.doors[el[1]] : null;
    $('lp-door-role').disabled = !door;
    $('lp-door-role').value = door ? door.role : 'both';
    $('lp-role-row').hidden = !door;
    // the selected card: icon, name and size
    const kind = b ? 'booth' : el ? el[0] : null;
    const dims = r => r ? ' · ' + r1(r[2] - r[0]) + ' × ' + r1(r[3] - r[1]) + ' m' : '';
    let name = 'Nothing selected', sub = 'Click something on the map';
    if (b) { name = b.name; sub = 'Booth' + dims(b.table); }
    else if (door) { name = plan.doors.length === 1 ? 'Door' : 'Door ' + (el[1] + 1); sub = ROLE_TEXT[door.role] + ' · ' + door.wall + ' wall · ' + r1(door.span[1] - door.span[0]) + ' m'; }
    else if (el) {
      name = KIND_NAME[el[0]] + ' ' + (el[1] + 1);
      sub = el[0] === 'barrier' ? plan.barriers[el[1]].points.length + ' points' : KIND_NAME[el[0]] + dims((el[0] === 'closed' ? plan.closed : plan.obstacles)[el[1]]);
    }
    $('lp-sel-name').textContent = name;
    $('lp-sel-sub').textContent = sub;
    $('lp-sel').className = 'lp-sel' + (kind ? ' lp-k-' + kind : ' is-empty');
    $('lp-sel-ic').innerHTML = svgIcon(ICON[kind || 'cursor']);
    for (const t of TOOLS) {
      const n = countOf(t.kind), big = !!plan && fixed();      // a big ground: many booths (the fog node checks), its own gates
      const full = big && t.kind === 'door' ? true : !(big && t.kind === 'booth') && n >= t.max;
      $('lp-count-' + t.kind).textContent = big && (t.kind === 'booth' || t.kind === 'door') ? String(n) : n + '/' + t.max;
      $(t.id).disabled = !plan || full;
      $(t.id).classList.toggle('is-full', !!plan && full);
    }
  }
  function addKind(kind, at) {
    if (kind === 'booth') addBooth(at);
    else if (kind === 'door') addDoor(at);
    else if (kind === 'barrier') addBarrier(at);
    else addRect(kind, at);
  }

  // ---- drag an element from the palette onto the map: a ghost follows the pointer and a dashed footprint shows
  // where it lands (snapped to 0.1 m); dropped off the room it is not added
  let paletteDrag = null, paletteDragged = false, preview = null;
  const clampTo = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  function footprint(kind, p) {     // where an element dropped at p (metres) goes: {rects, line, door}
    const W = plan.width, Dp = plan.depth;
    const box = (w, h) => {
      const x = r1(clampTo(snap(p[0] - w / 2), 0, W - w)), y = r1(clampTo(snap(p[1] - h / 2), 0, Dp - h));
      return [x, y, r1(x + w), r1(y + h)];
    };
    if (kind === 'booth') {
      const r = box(1.2, 1.4);
      return { table: [r[0], r[1], r[2], r1(r[1] + 0.6)], area: [r[0], r1(r[1] + 0.6), r[2], r[3]] };
    }
    if (kind === 'closed') return { rect: box(1.0, 1.0) };
    if (kind === 'obstacle') return { rect: box(0.4, 0.4) };
    if (kind === 'barrier') {
      const x = r1(clampTo(snap(p[0] - 0.75), 0, W - 1.5)), y = r1(clampTo(snap(p[1]), 0, Dp));
      return { points: [[x, y], [r1(x + 1.5), y]] };
    }
    const dist = { top: p[1], bottom: Dp - p[1], left: p[0], right: W - p[0] };
    const wall = Object.keys(dist).reduce((m, k) => dist[k] < dist[m] ? k : m, 'top');
    const L = wallLen(wall), s = wall === 'top' || wall === 'bottom' ? p[0] : p[1];
    const a = r1(clampTo(snap(s - 0.5), 0, L - 1.0));
    return { door: { wall, span: [a, r1(a + 1.0)], role: 'both' } };
  }
  const inRoom = p => p && p[0] >= -0.3 && p[1] >= -0.3 && p[0] <= plan.width + 0.3 && p[1] <= plan.depth + 0.3;
  function paletteDown(e, btn) {
    if (e.button > 0 || btn.disabled || !plan || !editing) return;
    paletteDrag = { kind: btn.dataset.tool, x: e.clientX, y: e.clientY, pointerId: e.pointerId, ghost: null, btn };
    paletteDragged = false;
  }
  window.addEventListener('pointermove', e => {
    const pd = paletteDrag;
    if (!pd || e.pointerId !== pd.pointerId) return;
    if (!pd.ghost) {
      if (Math.hypot(e.clientX - pd.x, e.clientY - pd.y) < 6) return;     // a click, not a drag (yet)
      pd.ghost = document.createElement('div');
      pd.ghost.className = 'lp-ghost lp-k-' + pd.kind;
      pd.ghost.innerHTML = svgIcon(ICON[pd.kind]) + '<span>' + KIND_NAME[pd.kind] + '</span>';
      document.body.appendChild(pd.ghost);
      document.documentElement.classList.add('lp-dragging');
      pd.btn.classList.add('is-dragging');
    }
    pd.ghost.style.transform = 'translate(' + (e.clientX + 14) + 'px,' + (e.clientY + 12) + 'px)';
    const p = metres(e);
    const over = inRoom(p);
    pd.ghost.classList.toggle('is-over', over);
    preview = over ? { kind: pd.kind, fp: footprint(pd.kind, p) } : null;
    draw();
  });
  const paletteUp = e => {
    const pd = paletteDrag;
    if (!pd || e.pointerId !== pd.pointerId) return;
    paletteDrag = null;
    if (!pd.ghost) return;                         // no drag: the click handler adds it
    paletteDragged = true;
    setTimeout(() => { paletteDragged = false; }, 0);
    pd.ghost.remove();
    pd.btn.classList.remove('is-dragging');
    document.documentElement.classList.remove('lp-dragging');
    preview = null;
    const p = e.type === 'pointerup' ? metres(e) : null;
    if (inRoom(p)) addKind(pd.kind, p);
    else { draw(); if (e.type === 'pointerup') say('Drop it inside the room to place it.'); }
  };
  window.addEventListener('pointerup', paletteUp);
  window.addEventListener('pointercancel', paletteUp);
  const overlaps = (a, b) => a[0] < b[2] - 1e-6 && b[0] < a[2] - 1e-6 && a[1] < b[3] - 1e-6 && b[1] < a[3] - 1e-6;
  function addBooth(at) {
    if (!plan) return;
    if (plan.booths.length >= plan.maxBooths) { say('A layout has at most ' + plan.maxBooths + ' booths.', true); return; }
    let n = plan.booths.length + 1;
    while (booth('booth-' + n)) n++;
    if (at) {                                       // dropped from the palette: right there
      const fp = footprint('booth', at);
      plan.booths.push({ id: 'booth-' + n, name: 'New booth ' + n, table: fp.table, area: fp.area });
      select('booth-' + n);
      return;
    }
    // a free spot: the visitor area clear of everything, the table 0.9 m (an aisle) from other tables and the stage
    const grow = (r, m) => [r[0] - m, r[1] - m, r[2] + m, r[3] + m];
    const solid = solids();
    const taken = plan.booths.flatMap(b => [b.table, b.area]).concat(plan.stage ? [plan.stage] : [],
      plan.closed, plan.obstacles, plan.doors.map(d => doorZone(d)));
    const fits = (t, a, gap) => !taken.some(r => overlaps(r, t) || overlaps(r, a)) && !solid.some(r => overlaps(grow(r, gap), t));
    let spot = null;
    for (const gap of [0.9, 0.45, 0]) {          // roomy first, then any free spot
      for (let y = 0; y + 1.4 <= plan.depth + 1e-9 && !spot; y += 0.1) {
        for (let x = 0; x + 1.2 <= plan.width + 1e-9 && !spot; x += 0.1) {
          const t = [x, y, x + 1.2, y + 0.6].map(r1), a = [x, y + 0.6, x + 1.2, y + 1.4].map(r1);
          if (fits(t, a, gap)) spot = [t, a];
        }
      }
      if (spot) break;
    }
    const [t, a] = spot || [[3.9, 3.2, 5.1, 3.8], [3.9, 3.8, 5.1, 4.6]];
    plan.booths.push({ id: 'booth-' + n, name: 'New booth ' + n, table: t.map(r1), area: a.map(r1) });
    selected = 'booth-' + n;
    syncSelection();
    draw();
    check();
    if (!spot) say('No free spot was found: drag the new booth to a free place.', true);
  }
  const fixed = () => !!plan && plan.edit === 'booths';
  const FIXED_TEXT = 'The gates of this festival ground are fixed: move the booths, the stage, barriers, closed areas and obstacles.';
  const solids = () => plan.booths.map(b => b.table).concat(plan.stage ? [plan.stage] : [], plan.closed, plan.obstacles);
  function removeSelected() {
    if (!plan) return;
    const el = element(selected);
    if (el) {
      const [kind, i] = el;
      if (kind === 'door') {
        if (fixed()) { say(FIXED_TEXT, true); return; }
        if (plan.doors.length <= 1) { say('A layout needs at least one door.', true); return; }
        plan.doors.splice(i, 1);
      } else if (kind === 'barrier') plan.barriers.splice(i, 1);
      else if (kind === 'closed') plan.closed.splice(i, 1);
      else plan.obstacles.splice(i, 1);
    } else {
      if (!booth(selected)) return;
      if (plan.booths.length <= 1) { say('A layout needs at least one booth.', true); return; }
      plan.booths = plan.booths.filter(b => b.id !== selected);
    }
    selected = null;
    syncSelection();
    draw();
    check();
  }
  function select(key) { selected = key; syncSelection(); draw(); check(); }

  function addDoor(at) {
    if (fixed()) { say(FIXED_TEXT, true); return; }
    if (!plan) return;
    if (plan.doors.length >= MAX_DOORS) { say('A layout has at most ' + MAX_DOORS + ' doors.', true); return; }
    if (at) {
      const d = footprint('door', at).door;
      plan.doors.push(d);
      select('door:' + (plan.doors.length - 1));
      say('Door ' + plan.doors.length + ' added on the ' + d.wall + ' wall. Set its Role: in and out, entrance or exit.');
      return;
    }
    const grow = (r, m) => [r[0] - m, r[1] - m, r[2] + m, r[3] + m];
    const solid = solids();
    for (const wall of ['bottom', 'left', 'right', 'top']) {
      const L = wallLen(wall);
      for (let a = 0.3; a + 1.0 <= L - 0.3 + 1e-9; a += 0.1) {
        const d = { wall, span: [r1(a), r1(a + 1.0)], role: 'both' };
        const zone = doorZone(d);
        const clash = plan.doors.some(o => o.wall === wall && o.span[0] < d.span[1] + 0.5 && d.span[0] < o.span[1] + 0.5);
        if (!clash && !solid.some(r => overlaps(grow(zone, 0.1), r)) && !barrierHits(zone)) {
          plan.doors.push(d);
          select('door:' + (plan.doors.length - 1));
          say('Door ' + plan.doors.length + ' added on the ' + wall + ' wall. Set its Role: in and out, entrance or exit.');
          return;
        }
      }
    }
    say('No free stretch of wall was found for a door: move a booth away from a wall first.', true);
  }
  // does any barrier segment pass through rect r (grown by pad)?
  function segHits(p, q, r, pad) {
    const x0 = r[0] - (pad || 0), y0 = r[1] - (pad || 0), x1 = r[2] + (pad || 0), y1 = r[3] + (pad || 0);
    let t0 = 0, t1 = 1;
    const dx = q[0] - p[0], dy = q[1] - p[1];
    for (const [pp, qq] of [[-dx, p[0] - x0], [dx, x1 - p[0]], [-dy, p[1] - y0], [dy, y1 - p[1]]]) {
      if (Math.abs(pp) < 1e-12) { if (qq < 0) return false; continue; }
      const t = qq / pp;
      if (pp < 0) t0 = Math.max(t0, t); else t1 = Math.min(t1, t);
      if (t0 > t1) return false;
    }
    return true;
  }
  const barrierHits = r => plan.barriers.some(b => b.points.some((q, j) => j > 0 && segHits(b.points[j - 1], q, r, 0)));
  function addBarrier(at) {
    if (!plan) return;
    if (plan.barriers.length >= MAX_BARRIERS) { say('A layout has at most ' + MAX_BARRIERS + ' barriers.', true); return; }
    if (at) {
      plan.barriers.push({ points: footprint('barrier', at).points });
      select('barrier:' + (plan.barriers.length - 1));
      return;
    }
    const avoid = plan.booths.flatMap(b => [b.table, b.area]).concat(plan.stage ? [plan.stage] : [], plan.closed, plan.obstacles,
      plan.doors.map(d => doorZone(d)));
    for (const len of [1.5, 1.0]) {
      for (let y = 1.2; y <= plan.depth - 1.2 + 1e-9; y += 0.1) {
        for (let x = 0.6; x + len <= plan.width - 0.6 + 1e-9; x += 0.1) {
          const p = [r1(x), r1(y)], q = [r1(x + len), r1(y)];
          if (!avoid.some(r => segHits(p, q, r, 0.3))) {
            plan.barriers.push({ points: [p, q] });
            select('barrier:' + (plan.barriers.length - 1));
            say('Barrier added: drag it into place, drag its ends, double-click it to add a corner.');
            return;
          }
        }
      }
    }
    plan.barriers.push({ points: [[r1(plan.width / 2 - 0.5), 1.5], [r1(plan.width / 2 + 0.5), 1.5]] });
    select('barrier:' + (plan.barriers.length - 1));
    say('No clear spot was found: drag the new barrier into an aisle.', true);
  }
  function addRect(kind, at) {
    if (!plan) return;
    const list = kind === 'closed' ? plan.closed : plan.obstacles, most = kind === 'closed' ? MAX_CLOSED : MAX_OBSTACLES;
    if (list.length >= most) { say('A layout has at most ' + most + (kind === 'closed' ? ' closed areas.' : ' obstacles.'), true); return; }
    if (at) {
      list.push(footprint(kind, at).rect);
      select(kind + ':' + (list.length - 1));
      return;
    }
    const [w, h] = kind === 'closed' ? [1.0, 1.0] : [0.4, 0.4];
    // a free spot: on no visitor area or door zone, and against a wall or an aisle (0.9 m) away from walls and
    // everything solid, so it never makes a narrow aisle; then any free spot
    const gapTo = (a, b) => Math.hypot(Math.max(a[0] - b[2], b[0] - a[2], 0), Math.max(a[1] - b[3], b[1] - a[3], 0));
    const areas = plan.booths.map(b => b.area).concat(plan.doors.map(d => doorZone(d)));
    const solid = solids();
    const wallOk = (r, gap) => [r[0], r[1], plan.width - r[2], plan.depth - r[3]].every(g => g < 1e-6 || g >= gap - 1e-6);
    let spot = null;
    for (const gap of [0.9, 0.45, 0]) {
      for (let y = 0; y + h <= plan.depth + 1e-9 && !spot; y += 0.1) {
        for (let x = 0; x + w <= plan.width + 1e-9 && !spot; x += 0.1) {
          const r = [x, y, x + w, y + h].map(r1);
          if (!areas.some(a => overlaps(a, r)) && solid.every(t => !overlaps(t, r) && gapTo(t, r) >= gap - 1e-6) &&
              wallOk(r, gap) && !barrierHits([r[0] - 0.2, r[1] - 0.2, r[2] + 0.2, r[3] + 0.2])) spot = r;
        }
      }
      if (spot) break;
    }
    list.push(spot || [r1(plan.width / 2 - w / 2), r1(plan.depth / 2 - h / 2), r1(plan.width / 2 + w / 2), r1(plan.depth / 2 + h / 2)]);
    select(kind + ':' + (list.length - 1));
    if (!spot) say('No free spot was found: drag the new ' + (kind === 'closed' ? 'closed area' : 'obstacle') + ' to a free place.', true);
  }

  function scheduleCheck() {
    clearTimeout(checkTimer);
    checkTimer = setTimeout(check, 200);
  }
  async function check() {
    if (!plan) return;
    const seq = ++checkSeq;
    try {
      const res = await req('POST', '/api/layouts/check', payload());
      if (seq !== checkSeq) return;
      result = res;
    } catch (e) {
      if (seq !== checkSeq) return;
      result = { ok: false, errors: [e.message], warnings: [], narrow: [], unreachable: [] };
    }
    renderIssues();
    draw();
  }
  function renderIssues() {
    const el = $('lp-issues');
    if (!el || !result) return;
    const rows = result.errors.map(t => '<li class="lp-error" title="This must be fixed before saving.">' + esc(t) + '</li>')
      .concat(result.warnings.map(t => '<li class="lp-warn" title="Allowed, but worth fixing.">' + esc(t) + '</li>'));
    el.innerHTML = rows.length ? rows.join('') : '<li class="lp-ok">No problems found: aisles are at least 0.9 m and every booth can be reached.</li>';
    $('lp-save').disabled = !result.ok;
    const badge = $('lp-badge'), ne = result.errors.length, nw = result.warnings.length;
    badge.textContent = ne ? ne + (ne === 1 ? ' problem' : ' problems') : nw ? nw + (nw === 1 ? ' warning' : ' warnings') : 'All good';
    badge.className = 'lp-badge ' + (ne ? 'is-bad' : nw ? 'is-warn' : 'is-ok');
  }

  async function save() {
    if (!plan) return;
    const name = $('lp-save-name').value.trim();
    if (!/^[a-z0-9_-]{1,40}$/.test(name)) { say('Use 1-40 characters of a-z, 0-9, - and _ for the layout name.', true); return; }
    try {
      await req('POST', '/api/layouts/save', Object.assign(payload(), { name, title: plan.readonly ? 'Plan ' + name : plan.title }));
      plan.base = name; plan.name = name; plan.readonly = false;
      await loadList();
      $('lp-layout').value = name;
      say('Saved as ' + name + '. Press Use this layout to run the crowd on it.');
    } catch (e) { say(e.message, true); }
  }

  async function switchTo() {
    const name = $('lp-layout').value;
    if (!name) return;
    try {
      await req('POST', '/api/layouts/switch', { name });
      await loadList();
      D().reloadVenue();
      say('The live crowd now uses ' + name + '. It restarts at the door.');
      plan = null;
      setEditing(false);
    } catch (e) { say(e.message, true); }
  }

  // ------------------------------------------------------------ drawing
  const rect = (r, cls, attrs) => '<rect x="' + u(r[0]) + '" y="' + u(r[1]) + '" width="' + u(r[2] - r[0]) + '" height="' +
    u(r[3] - r[1]) + '" class="' + cls + '"' + (attrs || '') + '/>';
  const handle = (r, part, id, k) => '<rect x="' + (u(r[2]) - 9) + '" y="' + (u(r[3]) - 9) + '" width="18" height="18" rx="3" class="lp-handle" data-part="' + part + '"' + (id ? ' data-id="' + esc(id) + '"' : '') + (k != null ? ' data-k="' + k + '"' : '') + '><title>Drag to resize</title></rect>';
  function label(r, text) {        // centred on the table, turned along a tall table (as on the live map)
    const cx = u((r[0] + r[2]) / 2), cy = u((r[1] + r[3]) / 2), tall = (r[3] - r[1]) > (r[2] - r[0]);
    const room = u(Math.max(r[2] - r[0], r[3] - r[1])) - 10;
    const size = Math.max(10, Math.min(18, room / Math.max(4, String(text).length) * 1.8));
    return '<text transform="translate(' + cx + ' ' + cy + ')' + (tall ? ' rotate(-90)' : '') + '" y="' + Math.round(size / 3) +
      '" text-anchor="middle" class="lp-label" style="font-size:' + size.toFixed(1) + 'px">' + esc(text) + '</text>';
  }
  function draw() {
    const g = $('demo-l-plan');
    if (!g) return;
    if (!editing || !plan) { g.innerHTML = ''; return; }
    const W = plan.width, Dp = plan.depth;
    if (D().frame) D().frame(W, Dp);     // this layout's size and scale (it may not be the one in use)
    const unreachable = new Set(result ? result.unreachable : []);
    let h = '<rect x="0" y="0" width="' + u(W) + '" height="' + u(Dp) + '" class="lp-floor" data-part="floor"/>';
    const step = S() < 100 ? 10 : 1;
    for (let x = step; x < W; x += step) h += '<line x1="' + u(x) + '" y1="0" x2="' + u(x) + '" y2="' + u(Dp) + '" class="dm-grid"/>';
    for (let y = step; y < Dp; y += step) h += '<line x1="0" y1="' + u(y) + '" x2="' + u(W) + '" y2="' + u(y) + '" class="dm-grid"/>';
    for (const r of plan.outside || []) h += rect(r, 'dm-outside', ' data-part="floor"');   // off the ground (grey)
    for (const b of plan.booths) {
      const sel = b.id === selected ? ' is-selected' : '';
      const bad = unreachable.has(b.id) ? ' is-unreachable' : '';
      h += '<g class="lp-booth' + sel + bad + '" data-booth-plan="' + esc(b.id) + '">' +
        rect(b.area, 'lp-area', ' data-part="area" data-id="' + esc(b.id) + '"') +
        rect(b.table, 'lp-table', ' data-part="table" data-id="' + esc(b.id) + '"') +
        label(b.table, b.name) +
        handle(b.area, 'area-size', b.id) + handle(b.table, 'table-size', b.id) +
        '<title>' + esc(b.name) + ': drag the table to move the booth, the dashed area to move where visitors stand</title></g>';
    }
    if (plan.stage) {
      h += '<g class="lp-stage-g">' + rect(plan.stage, 'lp-stage', ' data-part="stage"') +
        label(plan.stage, 'Stage') +
        handle(plan.stage, 'stage-size') + '<title>Stage: drag to move</title></g>';
    }
    for (const n of (result ? result.narrow : [])) {
      h += rect(n, 'lp-narrow').replace('/>', '><title>Aisle narrower than 0.9 m: at least 0.9 m is recommended</title></rect>');
    }
    if (plan.walkable && plan.walkable.outer) {
      const ring = pts => 'M' + pts.map(p => u(p[0]) + ' ' + u(p[1])).join('L') + 'Z';
      h += '<path d="' + ring(plan.walkable.outer) + (plan.walkable.holes || []).map(ring).join('') + '" class="dm-wall lp-wall"/>';
    } else h += '<rect x="0" y="0" width="' + u(W) + '" height="' + u(Dp) + '" class="dm-wall lp-wall"/>';
    // doors, barriers, closed areas and obstacles as on the live map, then a grab shape over each
    if (window.LocusLayoutDraw) h += '<g class="lp-marks">' + LocusLayoutDraw.marks(plan, W, Dp, u, { prefix: 'lp', k: 100 / S() }) + '</g>';
    const sel = element(selected);
    const isSel = (kind, i) => sel && sel[0] === kind && sel[1] === i ? ' is-selected' : '';
    plan.closed.forEach((r, i) => {
      h += '<g class="lp-el-g' + isSel('closed', i) + '">' + rect(r, 'lp-el-hit', ' data-part="closed" data-k="' + i + '"').replace('/>', '><title>Closed area ' + (i + 1) + ': drag to move, corner to resize</title></rect>') +
        handle(r, 'closed-size', null, i) + '</g>';
    });
    plan.obstacles.forEach((r, i) => {
      h += '<g class="lp-el-g' + isSel('obstacle', i) + '">' + rect(r, 'lp-el-hit', ' data-part="obstacle" data-k="' + i + '"').replace('/>', '><title>Obstacle ' + (i + 1) + ': drag to move, corner to resize</title></rect>') +
        handle(r, 'obstacle-size', null, i) + '</g>';
    });
    plan.barriers.forEach((b, i) => {
      const pts = b.points.map(q => u(q[0]) + ',' + u(q[1])).join(' ');
      h += '<g class="lp-bar-g' + isSel('barrier', i) + '"><polyline points="' + pts + '" class="lp-bar-hit" data-part="barrier" data-k="' + i + '">' +
        '<title>Barrier ' + (i + 1) + ': drag to move, drag a point to reshape, double-click to add a corner</title></polyline>' +
        b.points.map((q, j) => '<circle cx="' + u(q[0]) + '" cy="' + u(q[1]) + '" r="9" class="lp-pt" data-part="bar-pt" data-k="' + i + '" data-j="' + j + '"><title>Drag this point</title></circle>').join('') + '</g>';
    });
    if (!fixed()) plan.doors.forEach((d, i) => {
      const z = doorZone(d, 0.25), out = { top: [0, -0.25], bottom: [0, 0.25], left: [-0.25, 0], right: [0.25, 0] }[d.wall];
      const hit = [Math.min(z[0], z[0] + out[0]), Math.min(z[1], z[1] + out[1]), Math.max(z[2], z[2] + out[0]), Math.max(z[3], z[3] + out[1])];
      const name = plan.doors.length === 1 ? 'Door' : 'Door ' + (i + 1);
      const end = d.wall === 'top' || d.wall === 'bottom' ? [d.span[1], d.wall === 'top' ? 0 : Dp] : [d.wall === 'left' ? 0 : W, d.span[1]];
      h += '<g class="lp-door-g' + isSel('door', i) + '">' + rect(hit, 'lp-door-hit', ' data-part="door" data-k="' + i + '"').replace('/>',
        '><title>' + name + ' (' + ROLE_TEXT[d.role] + '): drag along a wall or onto another wall</title></rect>') +
        '<rect x="' + (u(end[0]) - 8) + '" y="' + (u(end[1]) - 8) + '" width="16" height="16" rx="3" class="lp-handle lp-door-size" data-part="door-size" data-k="' + i + '"><title>Drag to change the door\'s width (0.9 to 3 m)</title></rect></g>';
    });
    const taken = (wall, right) => plan.doors.some(d => d.wall === wall && (right ? d.span[1] > W / 2 : d.span[0] < W / 2));
    const corner = [['top', false], ['top', true], ['bottom', false], ['bottom', true]].find(([w, r]) => !taken(w, r)) || ['top', false];
    h += '<text x="' + (corner[1] ? u(W) : 0) + '" y="' + (corner[0] === 'top' ? -14 : u(Dp) + 30) + '" text-anchor="' + (corner[1] ? 'end' : 'start') +
      '" class="dm-axis">Editing · ' + esc(W) + ' m × ' + esc(Dp) + ' m · snap 0.1 m' + (fixed() ? ' · outline and gates fixed' : '') + '</text>';
    if (preview) {                                 // where the element dragged from the palette lands
      const f = preview.fp, cls = 'lp-preview lp-k-' + preview.kind;
      h += '<g class="' + cls + '">';
      if (f.table) h += rect(f.area, 'lp-pv-area') + rect(f.table, 'lp-pv-fill');
      if (f.rect) h += rect(f.rect, 'lp-pv-fill');
      if (f.points) h += '<polyline points="' + f.points.map(q => u(q[0]) + ',' + u(q[1])).join(' ') + '" class="lp-pv-line"/>';
      if (f.door) {
        const z = doorZone(f.door, 0.25);
        h += rect(z, 'lp-pv-fill');
      }
      h += '</g>';
    }
    g.innerHTML = h;
  }

  // ------------------------------------------------------------ pointer and keys
  function metres(e) {
    const svg = $('demo-map');
    const ctm = svg.getScreenCTM();
    if (!ctm) return null;
    const pt = svg.createSVGPoint();
    pt.x = e.clientX; pt.y = e.clientY;
    const m = pt.matrixTransform(ctm.inverse());
    return [m.x / S(), m.y / S()];
  }
  const clampMove = (r, dx, dy) => {
    const w = r[2] - r[0], h = r[3] - r[1];
    const x0 = Math.max(0, Math.min(plan.width - w, snap(r[0] + dx))), y0 = Math.max(0, Math.min(plan.depth - h, snap(r[1] + dy)));
    return [r1(x0), r1(y0), r1(x0 + w), r1(y0 + h)];
  };
  const resize = (r, x, y, least) => [r[0], r[1], r1(Math.min(plan.width, Math.max(r[0] + least, snap(x)))),
    r1(Math.min(plan.depth, Math.max(r[1] + least, snap(y))))];

  // a door follows the pointer along the nearest wall (so it can be moved onto another wall), keeping its width
  function moveDoor(dr, p) {
    const d = plan.doors[dr.k], W = plan.width, Dp = plan.depth, w = dr.door.span[1] - dr.door.span[0];
    const dist = { top: p[1], bottom: Dp - p[1], left: p[0], right: W - p[0] };
    const wall = Object.keys(dist).reduce((m, k) => dist[k] < dist[m] ? k : m, 'top');
    const L = wallLen(wall), s = wall === 'top' || wall === 'bottom' ? p[0] : p[1];
    const a = r1(Math.max(0, Math.min(L - w, snap(s - w / 2))));
    d.wall = wall;
    d.span = [a, r1(a + w)];
  }

  function wire() {
    const svg = $('demo-map');
    if (!svg || svg.dataset.planWired) return;
    svg.dataset.planWired = '1';
    svg.addEventListener('pointerdown', e => {
      if (!editing || !plan || e.button > 0) return;
      const el = e.target.closest('[data-part]');
      if (!el || !$('demo-l-plan').contains(el)) return;
      const part = el.dataset.part, id = el.dataset.id || null, k = el.dataset.k != null ? +el.dataset.k : null;
      if (part === 'floor') { selected = null; syncSelection(); draw(); return; }
      const p = metres(e);
      if (!p) return;
      if (id) { selected = id; syncSelection(); }
      const kind = { door: 'door', 'door-size': 'door', barrier: 'barrier', 'bar-pt': 'barrier', closed: 'closed',
        'closed-size': 'closed', obstacle: 'obstacle', 'obstacle-size': 'obstacle' }[part];
      if (kind) { selected = kind + ':' + k; syncSelection(); }
      const b = booth(id);
      drag = { part, id, k, j: el.dataset.j != null ? +el.dataset.j : null, start: p, pointerId: e.pointerId,
        table: b && b.table.slice(), area: b && b.area.slice(), stage: plan.stage && plan.stage.slice(),
        door: k != null && plan.doors[k] ? JSON.parse(JSON.stringify(plan.doors[k])) : null,
        points: k != null && plan.barriers[k] ? plan.barriers[k].points.map(q => q.slice()) : null,
        rect: kind === 'closed' ? plan.closed[k].slice() : kind === 'obstacle' ? plan.obstacles[k].slice() : null };
      try { svg.setPointerCapture(e.pointerId); } catch (_) { /* gone */ }
      e.preventDefault();
      e.stopPropagation();
      draw();
    });
    svg.addEventListener('pointermove', e => {
      if (!drag || e.pointerId !== drag.pointerId) return;
      const p = metres(e);
      if (!p) return;
      const dx = p[0] - drag.start[0], dy = p[1] - drag.start[1];
      const b = booth(drag.id);
      if (drag.part === 'table' && b) {
        const t = clampMove(drag.table, dx, dy);
        const ddx = t[0] - drag.table[0], ddy = t[1] - drag.table[1];
        b.table = t;
        b.area = clampMove(drag.area, ddx, ddy);
      } else if (drag.part === 'area' && b) b.area = clampMove(drag.area, dx, dy);
      else if (drag.part === 'table-size' && b) b.table = resize(drag.table, p[0], p[1], 0.3);
      else if (drag.part === 'area-size' && b) b.area = resize(drag.area, p[0], p[1], 0.4);
      else if (drag.part === 'stage' && plan.stage) plan.stage = clampMove(drag.stage, dx, dy);
      else if (drag.part === 'stage-size' && plan.stage) plan.stage = resize(drag.stage, p[0], p[1], 0.3);
      else if (drag.part === 'door') moveDoor(drag, p);
      else if (drag.part === 'door-size') {
        const d = plan.doors[drag.k], L = wallLen(d.wall), s = d.wall === 'top' || d.wall === 'bottom' ? p[0] : p[1];
        d.span = [d.span[0], r1(Math.min(L, d.span[0] + DOOR_MAX, Math.max(d.span[0] + DOOR_MIN, snap(s))))];
      } else if (drag.part === 'closed' || drag.part === 'obstacle') {
        (drag.part === 'closed' ? plan.closed : plan.obstacles)[drag.k] = clampMove(drag.rect, dx, dy);
      } else if (drag.part === 'closed-size') plan.closed[drag.k] = resize(drag.rect, p[0], p[1], 0.3);
      else if (drag.part === 'obstacle-size') plan.obstacles[drag.k] = resize(drag.rect, p[0], p[1], 0.2);
      else if (drag.part === 'barrier') {
        const xs = drag.points.map(q => q[0]), ys = drag.points.map(q => q[1]);
        const mx = Math.max(-Math.min(...xs), Math.min(plan.width - Math.max(...xs), snap(dx)));
        const my = Math.max(-Math.min(...ys), Math.min(plan.depth - Math.max(...ys), snap(dy)));
        plan.barriers[drag.k].points = drag.points.map(q => [r1(q[0] + mx), r1(q[1] + my)]);
      } else if (drag.part === 'bar-pt') {
        plan.barriers[drag.k].points[drag.j] = [r1(Math.max(0, Math.min(plan.width, snap(p[0])))), r1(Math.max(0, Math.min(plan.depth, snap(p[1]))))];
      }
      draw();
      scheduleCheck();
    });
    const up = e => {
      if (!drag || e.pointerId !== drag.pointerId) return;
      drag = null;
      try { svg.releasePointerCapture(e.pointerId); } catch (_) { /* not captured */ }
      syncSelection();
      check();
    };
    svg.addEventListener('pointerup', up);
    svg.addEventListener('pointercancel', up);
    svg.addEventListener('dblclick', e => {      // a corner in a barrier where it was double-clicked
      if (!editing || !plan) return;
      const el = e.target.closest('[data-part="barrier"]');
      if (!el) return;
      const b = plan.barriers[+el.dataset.k], p = metres(e);
      if (!b || !p || b.points.length >= MAX_POINTS) return;
      let best = 1, bd = Infinity;
      for (let j = 1; j < b.points.length; j++) {
        const a = b.points[j - 1], c = b.points[j], dx = c[0] - a[0], dy = c[1] - a[1], L2 = dx * dx + dy * dy;
        const t = L2 ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2)) : 0;
        const d = Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
        if (d < bd) { bd = d; best = j; }
      }
      b.points.splice(best, 0, [r1(snap(p[0])), r1(snap(p[1]))]);
      draw();
      check();
    });
    document.addEventListener('keydown', e => {
      if (!editing || !plan || !selected) return;
      if (e.target && /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) return;
      if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); removeSelected(); return; }
      const k = { ArrowLeft: [-SNAP, 0], ArrowRight: [SNAP, 0], ArrowUp: [0, -SNAP], ArrowDown: [0, SNAP] }[e.key];
      if (!k) return;
      const b = booth(selected), el = element(selected);
      if (!b && !el) return;
      e.preventDefault();
      if (b) {
        const t = clampMove(b.table, k[0], k[1]);
        b.area = clampMove(b.area, t[0] - b.table[0], t[1] - b.table[1]);
        b.table = t;
      } else if (el[0] === 'door') {
        if (fixed()) return;
        const d = plan.doors[el[1]], L = wallLen(d.wall), w = d.span[1] - d.span[0];
        const step = d.wall === 'top' || d.wall === 'bottom' ? k[0] : k[1];
        const a = r1(Math.max(0, Math.min(L - w, d.span[0] + step)));
        d.span = [a, r1(a + w)];
      } else if (el[0] === 'barrier') {
        const pts = plan.barriers[el[1]].points;
        if (pts.every(q => q[0] + k[0] >= -1e-9 && q[0] + k[0] <= plan.width + 1e-9 && q[1] + k[1] >= -1e-9 && q[1] + k[1] <= plan.depth + 1e-9)) {
          plan.barriers[el[1]].points = pts.map(q => [r1(q[0] + k[0]), r1(q[1] + k[1])]);
        }
      } else {
        const list = el[0] === 'closed' ? plan.closed : plan.obstacles;
        list[el[1]] = clampMove(list[el[1]], k[0], k[1]);
      }
      draw();
      scheduleCheck();
    });
  }

  function init() {
    const btn = $('demo-edit-layout');
    if (!btn) return false;
    if (btn.dataset.wired) return true;
    btn.dataset.wired = '1';
    btn.addEventListener('click', () => setEditing(!editing));
    wire();
    return true;
  }
  // demo.js builds the Live demo lazily (first visit to #demo): wire up once its toolbar exists.
  const mo = new MutationObserver(() => { if (init()) mo.disconnect(); });
  if (!init()) mo.observe(document.getElementById('demo-root') || document.body, { childList: true, subtree: true });
  window.LocusLayoutPlanner = { setEditing, get plan() { return plan; }, get result() { return result; } };
})();
