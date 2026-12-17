// Edit layout (Live demo, organizer only): plan the room on the monitor's map, save it as a named layout, and run the
// live crowd on it. The fog node checks every change (backend/layout_planner.py): overlaps and a blocked door are
// refused, narrow aisles (red bands) and booths visitors cannot reach are warned. Snap: 0.1 m.
(() => {
  'use strict';
  const D = () => window.LocusDemo;
  const $ = id => document.getElementById(id);
  const S = 100;                                   // SVG units per metre (as demo.js)
  const SNAP = 0.1;
  const u = m => Math.round(m * S * 10) / 10;
  const snap = m => Math.round(m / SNAP) * SNAP;
  const r1 = m => Math.round(m * 1000) / 1000;
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const HINT_KEY = 'locus.hint.layout';
  const HINT = 'Drag a table to move its booth, drag a visitor area (dashed) to move only where visitors stand, and ' +
    'drag a corner square to resize. Drag the door along the wall and drag the stage. Arrow keys nudge the selected ' +
    'booth by 0.1 m. Red bands mark aisles narrower than 0.9 m. Save under a new name, then press Use this layout.';

  let plan = null;           // {base, name, title, readonly, width, depth, door, stage, booths: [{id, name, table, area}]}
  let result = null;         // the fog node's latest check
  let layouts = [], active = '';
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
    base: plan.base, door: plan.door, stage: plan.stage,
    booths: plan.booths.map(b => ({ id: b.id, name: b.name, table: b.table, area: b.area })),
  });

  // ------------------------------------------------------------ panel
  function buildPanel() {
    const panel = $('lp-panel');
    if (!panel || panel.dataset.built) return;
    panel.dataset.built = '1';
    let hintOff = false;
    try { hintOff = localStorage.getItem(HINT_KEY) === '1'; } catch (_) { /* no storage */ }
    panel.innerHTML =
      '<p class="lp-what"><strong>Edit layout</strong> · plan the room for the live crowd. ' +
        '<span class="demo-muted">Big outdoor venues are planned in the Studio instead.</span></p>' +
      (hintOff ? '' : '<aside class="howto lp-hint" id="lp-hint" aria-label="How to use Edit layout"><span class="howto-text"><strong>How to use</strong> ' + esc(HINT) + '</span>' +
        '<button type="button" class="howto-hide" id="lp-hint-hide" title="Hide this hint">Hide</button></aside>') +
      '<div class="lp-bar" role="toolbar" aria-label="Layout planner">' +
        '<label class="lp-field" title="The saved layouts. The original classroom is read-only."><span class="demo-label">Layout</span><select id="lp-layout"></select></label>' +
        '<button type="button" class="button demo-small" id="lp-open" title="Load the chosen layout into the editor (unsaved changes are lost).">Open</button>' +
        '<button type="button" class="button demo-small primary" id="lp-switch" title="Run the live crowd on the chosen layout. The running event is ended and its reports are kept.">Use this layout</button>' +
        '<span class="lp-sep" aria-hidden="true"></span>' +
        '<button type="button" class="button demo-small" id="lp-add" title="Add a booth with a table and a visitor area, in the first free spot.">Add booth</button>' +
        '<button type="button" class="button demo-small" id="lp-remove" title="Remove the selected booth.">Remove booth</button>' +
        '<label class="lp-field" title="The selected booth\'s name, as visitors see it."><span class="demo-label">Booth name</span><input id="lp-name" maxlength="60" placeholder="Select a booth"></label>' +
        '<span class="lp-sep" aria-hidden="true"></span>' +
        '<label class="lp-field" title="Save under this name: a-z, 0-9, - and _ only. The original classroom cannot be overwritten."><span class="demo-label">Save as</span><input id="lp-save-name" maxlength="40" placeholder="my-layout" pattern="[a-z0-9_-]+"></label>' +
        '<button type="button" class="button demo-small" id="lp-save" title="Save this layout under the name. Refused while a problem is listed in red.">Save</button>' +
        '<button type="button" class="button demo-small" id="lp-done" title="Leave the editor and show the live crowd again (unsaved changes are kept until you reload).">Done</button>' +
      '</div>' +
      '<ul class="lp-issues" id="lp-issues" aria-live="polite"></ul>';
    $('lp-hint-hide') && $('lp-hint-hide').addEventListener('click', () => {
      try { localStorage.setItem(HINT_KEY, '1'); } catch (_) { /* session only */ }
      $('lp-hint').remove();
    });
    $('lp-open').addEventListener('click', () => open($('lp-layout').value));
    $('lp-switch').addEventListener('click', switchTo);
    $('lp-add').addEventListener('click', addBooth);
    $('lp-remove').addEventListener('click', removeBooth);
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
      plan = { base: l.name, name: l.name, title: l.title, readonly: l.readonly, width: l.width, depth: l.depth,
        door: l.door.slice(), stage: (l.stage || l.desk) ? (l.stage || l.desk).slice() : null, anchors: l.anchors || [],
        booths: l.booths.map(b => ({ id: b.id, name: b.name, table: b.table.slice(), area: b.area.slice() })) };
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
    if (!on) { $('demo-l-plan').innerHTML = ''; return; }
    try {
      await loadList();
      if (!plan) await open(active); else { draw(); check(); }
    } catch (e) { say(e.message, true); }
  }

  // ------------------------------------------------------------ editing
  const booth = id => plan && plan.booths.find(b => b.id === id);
  function syncSelection() {
    const b = booth(selected);
    $('lp-name').value = b ? b.name : '';
    $('lp-name').disabled = !b;
    $('lp-remove').disabled = !b;
  }
  const overlaps = (a, b) => a[0] < b[2] - 1e-6 && b[0] < a[2] - 1e-6 && a[1] < b[3] - 1e-6 && b[1] < a[3] - 1e-6;
  function addBooth() {
    if (!plan) return;
    if (plan.booths.length >= 16) { say('A layout has at most 16 booths.', true); return; }
    let n = plan.booths.length + 1;
    while (booth('booth-' + n)) n++;
    // a free spot: the visitor area clear of everything, the table 0.9 m (an aisle) from other tables and the stage
    const grow = (r, m) => [r[0] - m, r[1] - m, r[2] + m, r[3] + m];
    const solid = plan.booths.map(b => b.table).concat(plan.stage ? [plan.stage] : []);
    const taken = plan.booths.flatMap(b => [b.table, b.area]).concat(plan.stage ? [plan.stage] : [],
      [[plan.door[0], 0, plan.door[1], 1.0]]);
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
  function removeBooth() {
    if (!plan || !booth(selected)) return;
    if (plan.booths.length <= 1) { say('A layout needs at least one booth.', true); return; }
    plan.booths = plan.booths.filter(b => b.id !== selected);
    selected = null;
    syncSelection();
    draw();
    check();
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
  const handle = (r, part, id) => '<rect x="' + (u(r[2]) - 9) + '" y="' + (u(r[3]) - 9) + '" width="18" height="18" rx="3" class="lp-handle" data-part="' + part + '"' + (id ? ' data-id="' + esc(id) + '"' : '') + '><title>Drag to resize</title></rect>';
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
    const unreachable = new Set(result ? result.unreachable : []);
    let h = '<rect x="0" y="0" width="' + u(W) + '" height="' + u(Dp) + '" class="lp-floor" data-part="floor"/>';
    for (let x = 1; x < W; x++) h += '<line x1="' + u(x) + '" y1="0" x2="' + u(x) + '" y2="' + u(Dp) + '" class="dm-grid"/>';
    for (let y = 1; y < Dp; y++) h += '<line x1="0" y1="' + u(y) + '" x2="' + u(W) + '" y2="' + u(y) + '" class="dm-grid"/>';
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
    h += '<rect x="0" y="0" width="' + u(W) + '" height="' + u(Dp) + '" class="dm-wall lp-wall"/>';
    const [d0, d1] = plan.door;
    h += '<g class="lp-door-g"><line x1="' + u(d0) + '" y1="0" x2="' + u(d1) + '" y2="0" class="dm-door"/>' +
      '<rect x="' + u(d0) + '" y="-24" width="' + u(d1 - d0) + '" height="40" class="lp-door-hit" data-part="door"><title>Door: drag along the wall</title></rect>' +
      '<text x="' + u((d0 + d1) / 2) + '" y="-14" text-anchor="middle" class="dm-axis">Door</text></g>';
    h += '<text x="0" y="-14" text-anchor="start" class="dm-axis">Editing · ' + esc(W) + ' m × ' + esc(Dp) + ' m · snap 0.1 m</text>';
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
    return [m.x / S, m.y / S];
  }
  const clampMove = (r, dx, dy) => {
    const w = r[2] - r[0], h = r[3] - r[1];
    const x0 = Math.max(0, Math.min(plan.width - w, snap(r[0] + dx))), y0 = Math.max(0, Math.min(plan.depth - h, snap(r[1] + dy)));
    return [r1(x0), r1(y0), r1(x0 + w), r1(y0 + h)];
  };
  const resize = (r, x, y, least) => [r[0], r[1], r1(Math.min(plan.width, Math.max(r[0] + least, snap(x)))),
    r1(Math.min(plan.depth, Math.max(r[1] + least, snap(y))))];

  function wire() {
    const svg = $('demo-map');
    if (!svg || svg.dataset.planWired) return;
    svg.dataset.planWired = '1';
    svg.addEventListener('pointerdown', e => {
      if (!editing || !plan || e.button > 0) return;
      const el = e.target.closest('[data-part]');
      if (!el || !$('demo-l-plan').contains(el)) return;
      const part = el.dataset.part, id = el.dataset.id || null;
      if (part === 'floor') { selected = null; syncSelection(); draw(); return; }
      const p = metres(e);
      if (!p) return;
      if (id) { selected = id; syncSelection(); }
      const b = booth(id);
      drag = { part, id, start: p, pointerId: e.pointerId,
        table: b && b.table.slice(), area: b && b.area.slice(), stage: plan.stage && plan.stage.slice(), door: plan.door.slice() };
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
      else if (drag.part === 'door') {
        const w = drag.door[1] - drag.door[0];
        const x0 = Math.max(0, Math.min(plan.width - w, snap(drag.door[0] + dx)));
        plan.door = [r1(x0), r1(x0 + w)];
      }
      draw();
      scheduleCheck();
    });
    const up = e => {
      if (!drag || e.pointerId !== drag.pointerId) return;
      drag = null;
      try { svg.releasePointerCapture(e.pointerId); } catch (_) { /* not captured */ }
      check();
    };
    svg.addEventListener('pointerup', up);
    svg.addEventListener('pointercancel', up);
    document.addEventListener('keydown', e => {
      if (!editing || !plan || !booth(selected)) return;
      if (e.target && /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) return;
      const k = { ArrowLeft: [-SNAP, 0], ArrowRight: [SNAP, 0], ArrowUp: [0, -SNAP], ArrowDown: [0, SNAP] }[e.key];
      if (!k) return;
      e.preventDefault();
      const b = booth(selected);
      const t = clampMove(b.table, k[0], k[1]);
      b.area = clampMove(b.area, t[0] - b.table[0], t[1] - b.table[1]);
      b.table = t;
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
