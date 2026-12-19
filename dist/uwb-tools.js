// UWB data (Live demo, organizer only): play a LEAPS recording (CSV) as a tag in Real-time, and align the kit's own
// frame with the room. The fog node does the work (backend/uwb_api.py, backend/alignment.py): the replay goes through
// the normal ingest, and the saved alignment (room.json "alignment" of the layout in use) is applied on the way in.
// Here: the panel, a live preview of the loaded track on the map (purple), dragging it to shift, Auto-fit, Save.
(() => {
  'use strict';
  const D = () => window.LocusDemo;
  const $ = id => document.getElementById(id);
  const S = 100;                                   // SVG units per metre (as demo.js)
  const u = m => Math.round(m * S * 10) / 10;
  const r2 = v => Math.round(v * 100) / 100;
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const HINT_KEY = 'locus.hint.uwb';
  const HINT = 'Load a LEAPS recording (the tag stream CSV): it plays as a tag in Real-time at its recorded timing. ' +
    'Its points show in purple. Pick where the kit\'s origin is (the room centre or an anchor in a corner), turn and ' +
    'flip until the track lies in the room, drag it to fine-tune, or press Auto-fit. Save applies it to live data.';
  const MAX_DRAW = 800;

  let open = false, rec = null, points = [], cfg = null, presets = [], saved = null, poll = null, drag = null;

  const req = async (method, url, body, raw) => {
    const r = await fetch(D().withToken(url), {
      method, headers: raw ? { 'Content-Type': 'text/csv' } : body ? { 'Content-Type': 'application/json' } : {},
      body: raw || (body !== undefined ? JSON.stringify(body) : undefined),
    });
    let data = null;
    try { data = await r.json(); } catch (_) { /* empty */ }
    if (!r.ok) {
      const d = data && data.detail;
      throw new Error(typeof d === 'string' ? d : 'Request failed (' + r.status + ')');
    }
    return data;
  };
  const say = (t, err) => { const el = $('uwb-status'); if (el) { el.textContent = t || ''; el.classList.toggle('is-error', !!err); } };

  // ------------------------------------------------------------ the transform (as backend/demo_venue.Alignment)
  function apply(a, x, y) {
    x *= a.scale; y *= a.scale;
    if (a.flip_x) x = -x;
    if (a.flip_y) y = -y;
    const r = a.rotation_deg * Math.PI / 180, c = Math.cos(r), s = Math.sin(r);
    return [x * c - y * s + a.dx, x * s + y * c + a.dy];
  }
  const presetXY = id => { const p = presets.find(q => q.id === id); return p ? [p.x, p.y] : [0, 0]; };
  function alignment() {
    const [bx, by] = presetXY(cfg.preset);
    return { dx: r2(bx + cfg.shift[0]), dy: r2(by + cfg.shift[1]), rotation_deg: cfg.rot, flip_x: cfg.flipX,
      flip_y: cfg.flipY, scale: cfg.scale, preset: cfg.preset };
  }
  function fromAlignment(a) {
    const preset = a.preset && presets.some(p => p.id === a.preset) ? a.preset : 'identity';
    const [bx, by] = presetXY(preset);
    cfg = { preset, shift: [r2(a.dx - bx), r2(a.dy - by)], rot: a.rotation_deg || 0, flipX: !!a.flip_x,
      flipY: !!a.flip_y, scale: a.scale || 1 };
  }

  // ------------------------------------------------------------ panel
  function buildPanel() {
    const panel = $('uwb-panel');
    if (!panel || panel.dataset.built) return;
    panel.dataset.built = '1';
    let hintOff = false;
    try { hintOff = localStorage.getItem(HINT_KEY) === '1'; } catch (_) { /* no storage */ }
    // three cards in the side panel's UWB data tab, in the order of the work: the recording, lining it up, fit and save
    const head = (D() && D().ui && D().ui.head) || ((icon, title) => '<h3 class="ov-head"><span class="ov-title">' + title + '</span></h3>');
    const sw = (id, text, tip, on) => '<label class="demo-truth ov-switch uwb-switch" title="' + tip + '"><input type="checkbox" id="' + id + '"' + (on ? ' checked' : '') + '><span>' + text + '</span></label>';
    panel.innerHTML =
      (hintOff ? '' : '<aside class="howto lp-hint" id="uwb-hint" aria-label="How to use UWB data"><span class="howto-text"><strong>How to use</strong> ' + esc(HINT) + '</span>' +
        '<button type="button" class="howto-hide" id="uwb-hint-hide" title="Hide this hint">Hide</button></aside>') +
      '<div class="demo-side-block ov-card uwb-card">' + head('uwb', 'LEAPS recording') +
        '<label class="uwb-file" title="A LEAPS / Qorvo tag stream saved as CSV (seq, received_at, tag_id, x, y, z, ..., device_timestamp_us). At most 2 MB.">' +
          '<span class="demo-label">Load a LEAPS recording</span><input type="file" id="uwb-file" accept=".csv,text/csv"></label>' +
        '<p class="uwb-rec" id="uwb-rec">No recording loaded.</p>' +
        '<div class="uwb-row">' +
          '<button type="button" class="button demo-small" id="uwb-play" title="Play the loaded recording from the start (switches to Real-time).">▶ Play</button>' +
          '<button type="button" class="button demo-small" id="uwb-stop" title="Stop the replay. The tag fades out like a tag that stopped sending.">■ Stop</button>' +
          sw('uwb-loop', 'Loop', 'Start again from the beginning when the recording ends.', true) +
        '</div></div>' +
      '<div class="demo-side-block ov-card uwb-card">' + head('align', 'Line up with the room') +
        '<label class="uwb-field" title="Where the kit\'s origin (0, 0) is in the room. The anchors were put in the room\'s corners."><span class="demo-label">Origin</span><select id="uwb-preset"></select></label>' +
        '<div class="uwb-field"><span class="demo-label">Turn</span><div class="uwb-turn">' +
          '<button type="button" class="button demo-small" id="uwb-rot-l" title="Turn the kit\'s frame 90° anticlockwise.">↺ 90°</button>' +
          '<label class="uwb-range" title="Fine turn of the kit\'s frame, in degrees."><input type="range" id="uwb-rot" min="-180" max="180" step="1" value="0" aria-label="Fine turn"><span id="uwb-rot-val">0°</span></label>' +
          '<button type="button" class="button demo-small" id="uwb-rot-r" title="Turn the kit\'s frame 90° clockwise.">↻ 90°</button>' +
        '</div></div>' +
        '<div class="uwb-flips">' + sw('uwb-flipx', 'Flip x', 'Mirror the kit\'s x axis.') +
          sw('uwb-flipy', 'Flip y', 'Mirror the kit\'s y axis (a kit with y pointing up, on a map with y pointing down).') + '</div>' +
        '<div class="uwb-row uwb-scale-row">' +
          '<label class="uwb-inline" title="Metres of the kit per metre of the room. Leave at 1 unless the track is clearly too big or too small."><span class="demo-label">Scale</span><input type="number" id="uwb-scale" min="0.5" max="2" step="0.01" value="1"></label>' +
          '<span class="uwb-shift" id="uwb-shift" title="Drag the purple track on the map to shift it.">Shift 0, 0 m</span></div>' +
        '<p class="ov-note">Drag the purple track on the map to shift it into place.</p></div>' +
      '<div class="demo-side-block ov-card uwb-card">' + head('fit', 'Fit and save') +
        '<p class="uwb-status" id="uwb-status" role="status" aria-live="polite"></p>' +
        '<div class="uwb-actions">' +
          '<button type="button" class="button demo-small" id="uwb-autofit" title="Try every origin, 90° turn and flip (and shifts up to 1.5 m) and keep the one that puts the most points where people can be. Scale stays 1 unless nothing fits.">Auto-fit</button>' +
          '<button type="button" class="button demo-small primary" id="uwb-save" title="Save this alignment with the layout in use; live UWB data (and the replay) use it from now on.">Save</button>' +
          '<button type="button" class="button demo-small" id="uwb-reset" title="Back to no alignment: the kit\'s x, y are used as room metres.">Clear</button>' +
          '<button type="button" class="button demo-small" id="uwb-done" title="Close the UWB tools (the replay keeps playing).">Done</button></div>' +
        '<div class="lp-bar uwb-cands" id="uwb-cands" aria-live="polite"></div></div>';
    $('uwb-hint-hide') && $('uwb-hint-hide').addEventListener('click', () => {
      try { localStorage.setItem(HINT_KEY, '1'); } catch (_) { /* session only */ }
      $('uwb-hint').remove();
    });
    $('uwb-file').addEventListener('change', loadFile);
    $('uwb-play').addEventListener('click', () => control('play'));
    $('uwb-stop').addEventListener('click', () => control('stop'));
    $('uwb-loop').addEventListener('change', () => { if (rec && rec.loaded) control(null); });
    $('uwb-preset').addEventListener('change', e => { cfg.preset = e.target.value; cfg.shift = [0, 0]; changed(); });
    $('uwb-rot-l').addEventListener('click', () => { cfg.rot = norm(cfg.rot - 90); changed(); });
    $('uwb-rot-r').addEventListener('click', () => { cfg.rot = norm(cfg.rot + 90); changed(); });
    $('uwb-rot').addEventListener('input', e => { cfg.rot = Number(e.target.value); changed(); });
    $('uwb-flipx').addEventListener('change', e => { cfg.flipX = e.target.checked; changed(); });
    $('uwb-flipy').addEventListener('change', e => { cfg.flipY = e.target.checked; changed(); });
    $('uwb-scale').addEventListener('change', e => {
      const v = Number(e.target.value);
      if (!(v >= 0.5 && v <= 2)) { say('Scale must be from 0.5 to 2.', true); e.target.value = cfg.scale; return; }
      cfg.scale = v; changed();
    });
    $('uwb-autofit').addEventListener('click', autofit);
    $('uwb-save').addEventListener('click', save);
    $('uwb-reset').addEventListener('click', reset);
    $('uwb-done').addEventListener('click', () => setOpen(false));
    $('uwb-cands').addEventListener('click', e => {
      const b = e.target.closest('[data-cand]');
      if (!b) return;
      fromAlignment(JSON.parse(b.dataset.cand));
      changed('Candidate applied (not saved yet).');
    });
  }
  const norm = d => { let v = ((d + 180) % 360 + 360) % 360 - 180; return v === -180 ? 180 : v; };

  function syncInputs() {
    const sel = $('uwb-preset');
    const opts = [{ id: 'identity', label: 'Room corner (0, 0): no change' }].concat(presets);
    const k = opts.map(p => p.id).join(',');
    if (sel.dataset.k !== k) {
      sel.dataset.k = k;
      sel.innerHTML = opts.map(p => '<option value="' + esc(p.id) + '">' + esc(p.label) + (p.id.startsWith('anchor') ? ' (corner)' : '') + '</option>').join('');
    }
    sel.value = cfg.preset;
    $('uwb-rot').value = cfg.rot;
    $('uwb-rot-val').textContent = cfg.rot + '°';
    $('uwb-flipx').checked = cfg.flipX;
    $('uwb-flipy').checked = cfg.flipY;
    if (document.activeElement !== $('uwb-scale')) $('uwb-scale').value = cfg.scale;
    $('uwb-shift').textContent = 'Shift ' + r2(cfg.shift[0]) + ', ' + r2(cfg.shift[1]) + ' m';
  }

  function inside(a) {
    const v = D().venue;
    if (!v || !points.length) return null;
    const W = v.room.width, H = v.room.depth;
    let k = 0;
    for (const [px, py] of points) {
      const [x, y] = apply(a, px, py);
      if (x < 0 || y < 0 || x > W || y > H) continue;
      if ((v.obstacles || []).some(o => x > o[0] && x < o[2] && y > o[1] && y < o[3])) continue;
      k++;
    }
    return k / points.length;
  }

  function changed(msg) {
    syncInputs();
    draw();
    const share = inside(alignment());
    const dirty = !saved || JSON.stringify(strip(alignment())) !== JSON.stringify(strip(saved));
    say((msg ? msg + ' ' : '') + (share === null ? 'Load a recording to see it on the map.' :
      Math.round(share * 100) + ' % of the recording lies where people can be.') + (dirty ? ' Not saved.' : ' Saved.'));
  }
  const strip = a => ({ dx: r2(a.dx), dy: r2(a.dy), r: a.rotation_deg, fx: !!a.flip_x, fy: !!a.flip_y, s: a.scale });

  // ------------------------------------------------------------ preview on the map
  function draw() {
    const g = $('demo-l-align');
    if (!g) return;
    if (!open || !cfg) { g.innerHTML = ''; return; }
    const a = alignment();
    const v = D().venue;
    let h = '<g class="uwb-preview">';
    if (v) h += '<rect class="uwb-hit" data-uwb-drag="1" x="' + u(-0.3) + '" y="' + u(-0.42) + '" width="' + u(v.room.width + 0.6) + '" height="' + u(v.room.depth + 0.84) + '"><title>Drag to shift the recording</title></rect>';
    if (points.length) {
      const step = Math.max(1, Math.ceil(points.length / MAX_DRAW));
      let d = '', dots = '';
      for (let i = 0; i < points.length; i += step) {
        const [x, y] = apply(a, points[i][0], points[i][1]);
        d += (i ? 'L' : 'M') + u(x) + ' ' + u(y);
        dots += '<circle cx="' + u(x) + '" cy="' + u(y) + '" r="3.5"/>';
      }
      h += '<path d="' + d + '" pointer-events="none"/>' + '<g pointer-events="none">' + dots + '</g>';
    }
    const [ox, oy] = apply(a, 0, 0), [xx, xy] = apply(a, 0.6, 0), [yx, yy] = apply(a, 0, 0.6);
    h += '<g pointer-events="none"><circle class="uwb-origin" cx="' + u(ox) + '" cy="' + u(oy) + '" r="9"/>' +
      '<line class="uwb-axis" x1="' + u(ox) + '" y1="' + u(oy) + '" x2="' + u(xx) + '" y2="' + u(xy) + '"/>' +
      '<line class="uwb-axis" x1="' + u(ox) + '" y1="' + u(oy) + '" x2="' + u(yx) + '" y2="' + u(yy) + '" stroke-dasharray="6 5"/>' +
      '<text x="' + u(xx) + '" y="' + u(xy) + '" class="dm-axis">x</text><text x="' + u(yx) + '" y="' + u(yy) + '" class="dm-axis">y</text></g>';
    g.innerHTML = h + '</g>';
  }

  function metres(e) {
    const svg = $('demo-map');
    const ctm = svg && svg.getScreenCTM();
    if (!ctm) return null;
    const pt = svg.createSVGPoint();
    pt.x = e.clientX; pt.y = e.clientY;
    const m = pt.matrixTransform(ctm.inverse());
    return [m.x / S, m.y / S];
  }
  function wireDrag() {
    const svg = $('demo-map');
    if (!svg || svg.dataset.uwbWired) return;
    svg.dataset.uwbWired = '1';
    svg.addEventListener('pointerdown', e => {
      if (!open || !cfg || e.button > 0 || !e.target.closest('[data-uwb-drag]')) return;
      const m = metres(e);
      if (!m) return;
      drag = { from: m, shift: cfg.shift.slice() };
      svg.setPointerCapture && svg.setPointerCapture(e.pointerId);
      e.preventDefault();
      e.stopPropagation();
    }, true);
    svg.addEventListener('pointermove', e => {
      if (!drag) return;
      const m = metres(e);
      if (!m) return;
      cfg.shift = [r2(drag.shift[0] + m[0] - drag.from[0]), r2(drag.shift[1] + m[1] - drag.from[1])];
      syncInputs();
      draw();
    });
    const end = () => { if (drag) { drag = null; changed(); } };
    svg.addEventListener('pointerup', end);
    svg.addEventListener('pointercancel', end);
  }

  // ------------------------------------------------------------ server
  function showRec(r) {
    rec = r;
    const el = $('uwb-rec');
    if (!el) return;
    if (!r || !r.loaded) { el.textContent = 'No recording loaded.'; return; }
    el.textContent = (r.name ? r.name + ': ' : '') + r.frames + ' frames, ' + r.duration_s + ' s' + (r.hz ? ' (' + r.hz + ' Hz)' : '') +
      ', tag ' + (r.tags || []).join(', ') + ' · ' + (r.playing ? 'playing ' + r.position_s + ' s' + (r.loop ? ' (loop)' : '') : r.finished ? 'finished' : 'stopped');
    if ($('uwb-loop') && document.activeElement !== $('uwb-loop')) $('uwb-loop').checked = !!r.loop;
  }
  async function refresh(withPoints) {
    const r = await req('GET', '/api/demo/leaps' + (withPoints ? '' : '?points=false'));
    if (withPoints) points = r.points || [];
    showRec(r);
  }
  async function loadFile(e) {
    const f = e.target.files && e.target.files[0];
    if (!f) return;
    if (f.size > 2000000) { say('The file is larger than 2 MB.', true); e.target.value = ''; return; }
    say('Loading ' + f.name + '…');
    try {
      const loop = $('uwb-loop').checked;
      await req('POST', '/api/demo/leaps?loop=' + loop + '&name=' + encodeURIComponent(f.name.slice(0, 80)), undefined, f);
      await refresh(true);
      changed('Loaded ' + f.name + ': playing in Real-time as tag ' + ((rec && rec.tags) || []).join(', ') + '.');
    } catch (err) { say(err.message, true); }
    e.target.value = '';
  }
  async function control(action) {          // play | stop, or null: only the Loop box changed
    try {
      const loop = $('uwb-loop').checked;
      showRec(await req('POST', '/api/demo/leaps/control', { action: action || 'loop', loop }));
    } catch (err) { say(err.message, true); }
  }
  async function loadAlignment() {
    const a = await req('GET', '/api/demo/alignment');
    presets = a.presets || [];
    saved = a.saved ? a.alignment : null;
    fromAlignment(a.saved ? a.alignment : { dx: 0, dy: 0, rotation_deg: 0, scale: 1, preset: 'identity' });
  }
  async function autofit() {
    say('Auto-fit: trying every origin, turn and flip…');
    try {
      const res = await req('POST', '/api/demo/alignment/autofit');
      fromAlignment(res.best.alignment);
      const name = c => (presets.find(p => p.id === c.preset) || { label: c.preset }).label + ', ' + c.rotation_deg + '°' + (c.flip_y ? ', flip y' : '') +
        (c.scale !== 1 ? ', scale ' + c.scale : '') + ' · ' + Math.round(c.inside * 100) + ' %';
      const others = (res.candidates || []).slice(1, 5);
      $('uwb-cands').innerHTML = '<span class="demo-label">' + (res.ambiguous ? 'These fit about as well, check against a walk you know:' : 'Next best:') + '</span>' +
        others.map(c => '<button type="button" class="button demo-small" data-cand="' + esc(JSON.stringify(c.alignment)) + '" title="Use this candidate (not saved yet)">' + esc(name(c)) + '</button>').join('');
      changed('Auto-fit: ' + name(res.best) + (res.ambiguous ? ' (ambiguous).' : '.'));
    } catch (err) { say(err.message, true); }
  }
  async function save() {
    try {
      const a = await req('POST', '/api/demo/alignment', { alignment: alignment() });
      saved = a.alignment;
      changed('Alignment saved with the layout ' + a.layout + '.');
    } catch (err) { say(err.message, true); }
  }
  async function reset() {
    try {
      await req('POST', '/api/demo/alignment', { alignment: null });
      saved = null;
      fromAlignment({ dx: 0, dy: 0, rotation_deg: 0, scale: 1, preset: 'identity' });
      $('uwb-cands').innerHTML = '';
      changed('Alignment removed: the kit\'s x, y are used as they are.');
    } catch (err) { say(err.message, true); }
  }

  async function setOpen(on) {
    buildPanel();
    open = on;
    $('demo-uwb').setAttribute('aria-pressed', String(on));
    $('uwb-panel').hidden = !on;
    if (window.LocusDemo && window.LocusDemo.setTab) {
      if (on) window.LocusDemo.setTab('uwb');
      else if (window.LocusDemo.state.tab === 'uwb') window.LocusDemo.setTab('overview');
    }
    const mp = document.querySelector('.demo-map-panel');
    if (mp) mp.classList.toggle('is-aligning', on);
    clearInterval(poll);
    if (!on) { draw(); return; }
    wireDrag();
    try {
      await loadAlignment();
      await refresh(true);
      changed();
    } catch (err) { say(err.message, true); }
    poll = setInterval(() => { if (open && !document.hidden) refresh(false).catch(() => {}); }, 1000);
  }

  // ------------------------------------------------------------ the real kit, live from another computer (Real-time)
  // A line under the controls: is the kit sending, do its anchors fit the room. "Place anchors": drag each anchor on
  // the map, or type where it is, in metres from the map's top-left corner.
  const CORNER = { 'top-left': 'top left', 'top-right': 'top right', 'bottom-right': 'bottom right', 'bottom-left': 'bottom left' };
  const URL_KIT = '/api/demo/uwb-live';
  let kit = null, kitKey = '', kitBusy = false, note = null, placing = null, grab = null, idsKey = '';
  const SVGNS = 'http://www.w3.org/2000/svg';

  function kitBox() {
    let el = $('uwb-live');
    const bar = document.querySelector('#demo-root .demo-bar');
    if (el || !bar) return el;
    el = document.createElement('div');
    el.id = 'uwb-live';
    el.className = 'uwb-live';
    el.hidden = true;
    bar.after(el);
    el.addEventListener('change', e => {
      const t = e.target;
      if (t.id === 'uwb-live-anchor') syncCorner();
      else if (t.id === 'uwb-live-corner') send({ anchor: $('uwb-live-anchor').value, corner: t.value });
      else if (t.dataset.place) typed();
    });
    el.addEventListener('click', e => {
      const b = e.target.closest('button');
      if (!b) return;
      if (b.id === 'uwb-live-place') { placing = {}; kit.anchors.forEach(a => { if (a.room) placing[a.id] = a.room.slice(); }); render(); }
      else if (b.id === 'uwb-live-done') { placing = null; note = null; render(); }
      else if (b.id === 'uwb-live-auto') { placing = null; send({ places: null }); }
    });
    return el;
  }
  async function send(body) {
    try { kit = await req('POST', URL_KIT, body); note = null; } catch (err) { note = { text: err.message, until: Date.now() + 8000 }; }
    if (placing && !note) (kit.anchors || []).forEach(a => { if (a.room) placing[a.id] = a.room.slice(); });
    render();
  }
  function typed() {            // the x, y boxes: an anchor with an empty box is left out
    const out = {};
    for (const a of kit.anchors) {
      const v = ['x', 'y'].map(k => { const el = document.querySelector('[data-place="' + a.id + '"][data-axis="' + k + '"]'); return el && el.value !== '' ? Number(el.value) : NaN; });
      if (v.every(Number.isFinite)) out[a.id] = v;
    }
    placing = out;
    if (Object.keys(out).length < 3) { note = { text: 'Place at least three anchors.', until: Date.now() + 8000 }; render(); return; }
    send({ places: out });
  }
  function syncCorner() {
    const a = kit && (kit.anchors || []).find(x => x.id === $('uwb-live-anchor').value);
    $('uwb-live-corner').value = (a && a.corner) || '';
  }
  function kitText(k) {
    const n = (k.anchors || []).length, live = (k.tags || []).filter(t => t.age <= 3);
    if (note && Date.now() < note.until) return ['bad', note.text];
    if (k.error) return ['bad', k.error];
    if (!k.receiving && !n) return ['wait', 'Waiting for the UWB kit on port ' + k.port + '. Start udp_transmitter.py on the other computer, on the same Wi-Fi.'];
    if (!k.fit) return ['wait', (k.receiving ? 'Receiving tags. ' : '') + (k.why || '') + ' The anchors come every 10 s.'];
    const f = k.fit, size = 'scale ' + f.scale.join(' × ');
    const quiet = (k.tags || []).filter(t => t.age > 1.5 && t.age <= 30).map(t => t.tag + ' silent for ' + Math.round(t.age) + ' s');
    const head = (k.receiving ? live.length + (live.length === 1 ? ' tag' : ' tags') + ' live, ' + k.hz + ' readings/s · ' : 'No tag is sending · ') +
      (quiet.length ? quiet.join(', ') + ' · ' : '') +
      (k.lost > 0.05 ? 'the Wi-Fi loses ' + Math.round(k.lost * 100) + ' %: on the other computer add --target ' + k.my_ip + ' · ' : '');
    if (f.placed) {
      return [f.swapped ? 'ask' : k.receiving ? 'ok' : 'wait', head + k.anchors.filter(a => a.room).length + ' anchors where you placed them.' +
        (f.swapped ? ' Two of them look swapped: going round the room, LEAPS has them in the other order.' : '') +
        (f.differs_m > 0.3 ? ' LEAPS measured the distances between them ' + f.differs_m + ' m differently on average.' : '')];
    }
    if (f.off) return ['ask', head + 'the anchors are stretched to the room\'s corners (' + size + '), but LEAPS did not measure a room-sized rectangle. If they are not in the corners, press Place anchors.'];
    return [f.ambiguous ? 'ask' : k.receiving ? 'ok' : 'wait', head + k.anchors.filter(a => a.corner).length + ' anchors in the corners, ' + size + '.' +
      (f.ambiguous ? ' The room also fits turned round: set where one anchor hangs.' : '')];
  }
  function render() {
    const el = kitBox();
    if (!el || !kit) return;
    const [cls, text] = kitText(kit);
    const list = kit.fit ? kit.anchors : [], placed = !!(kit.fit && kit.fit.placed);
    const key = JSON.stringify([list.map(a => [a.id, a.corner]), placed, placing]);
    if (key !== kitKey || !$('uwb-live-text')) {
      kitKey = key;
      const pick = $('uwb-live-anchor') ? $('uwb-live-anchor').value : '';
      const foc = document.activeElement && el.contains(document.activeElement) ? document.activeElement.dataset : null;
      const box = (a, k, i) => '<label>' + k + ' <input type="number" step="0.1" min="0" data-place="' + esc(a.id) + '" data-axis="' + k + '" value="' +
        (placing[a.id] ? r2(placing[a.id][i]) : '') + '" aria-label="' + esc(a.label) + ' ' + k + ' in metres"></label>';
      el.innerHTML = '<strong>UWB kit</strong><span id="uwb-live-text" role="status"></span>' + (!list.length ? '' : placing ?
        '<div class="uwb-live-place"><span>Drag each anchor on the map, or type its place in metres from the map\'s top-left corner:</span>' +
          list.map(a => '<span class="uwb-live-row"><b>' + esc(a.label) + '</b>' + box(a, 'x', 0) + box(a, 'y', 1) + '</span>').join('') +
          '<span class="uwb-live-row"><button type="button" class="button demo-small primary" id="uwb-live-done">Done</button>' +
          '<button type="button" class="button demo-small" id="uwb-live-auto" title="Forget these places and put the anchors in the room\'s corners again.">Back to corners</button></span></div>' :
        '<span class="uwb-live-set">' + (placed ? '' : '<label for="uwb-live-anchor">Anchor</label><select id="uwb-live-anchor">' + list.map(a => '<option value="' + esc(a.id) + '">' + esc(a.label) + '</option>').join('') +
          '</select><label for="uwb-live-corner">hangs</label><select id="uwb-live-corner" title="Which corner of the map this anchor hangs in. One anchor is enough: the others follow."><option value="" disabled>not used</option>' +
          Object.keys(CORNER).map(c => '<option value="' + c + '">' + CORNER[c] + '</option>').join('') + '</select>') +
          '<button type="button" class="button demo-small" id="uwb-live-place" title="Say where each anchor really is: drag it on the map or type its x and y.">Place anchors</button></span>');
      if (list.length && !placing && !placed) {
        if (list.some(a => a.id === pick)) $('uwb-live-anchor').value = pick;
        else { const f = list.find(a => a.corner); if (f) $('uwb-live-anchor').value = f.id; }
        syncCorner();
      }
      if (foc && foc.place) { const f = el.querySelector('[data-place="' + foc.place + '"][data-axis="' + foc.axis + '"]'); if (f) f.focus(); }
    }
    el.dataset.state = cls;
    if ($('uwb-live-text').textContent !== text) $('uwb-live-text').textContent = text;
    drawIds(list);
  }

  // the anchors on the map at their places, with their ids; draggable while placing
  function pxPerM() {
    const v = D().venue, m = document.querySelectorAll('#demo-map .dm-anchor');
    if (!v || m.length < 3 || (v.anchors || []).length < 3) return S;
    const mid = e => { const b = e.getBBox(); return b.x + b.width / 2; };
    const d = v.anchors[1][0] - v.anchors[0][0];
    return Math.abs(d) > 0.1 ? (mid(m[1]) - mid(m[0])) / d : S;
  }
  function drawIds(list) {
    const svg = $('demo-map'), top = $('demo-l-align');
    if (!svg || !top) return;
    let g = $('uwb-live-ids');
    if (!g) {
      g = document.createElementNS(SVGNS, 'g');
      g.id = 'uwb-live-ids';
      top.after(g);
      wirePlace(svg);
    }
    const v = D().venue, k = pxPerM();
    let h = '';
    for (const a of list || []) {
      const p = (placing && placing[a.id]) || (!placing && a.room);
      if (!p || !v) continue;
      const x = p[0] * k, y = p[1] * k, left = p[0] < v.room.width / 2, up = p[1] < v.room.depth / 2;
      h += '<g class="uwb-anchor' + (placing ? ' is-placing' : '') + '" data-anchor="' + esc(a.id) + '"><title>' + esc(a.label) + ' at ' + r2(p[0]) + ', ' + r2(p[1]) + ' m' + (placing ? ': drag to where it is' : '') + '</title>' +
        (placing ? '<circle cx="' + x + '" cy="' + y + '" r="24"/>' : '') +
        '<path class="dm-kit-anchor" d="M' + x + ' ' + (y - 11) + 'L' + (x + 10) + ' ' + (y + 7) + 'L' + (x - 10) + ' ' + (y + 7) + 'Z"/>' +
        '<text class="uwb-anchor-id" x="' + (left ? x - 10 : x + 10) + '" y="' + (up ? y + (placing ? 42 : 27) : y - (placing ? 30 : 18)) + '" text-anchor="' + (left ? 'start' : 'end') + '">' + esc(a.label) + '</text></g>';
    }
    svg.classList.toggle('has-kit', !!h);
    if (h !== idsKey || (h && !g.firstChild)) { idsKey = h; g.innerHTML = h; }
  }
  function wirePlace(svg) {
    const at = e => {
      const ctm = svg.getScreenCTM(), v = D().venue;
      if (!ctm || !v) return null;
      const pt = svg.createSVGPoint();
      pt.x = e.clientX; pt.y = e.clientY;
      const m = pt.matrixTransform(ctm.inverse()), k = pxPerM();
      return [Math.max(0, Math.min(v.room.width, m.x / k)), Math.max(0, Math.min(v.room.depth, m.y / k))].map(r2);
    };
    svg.addEventListener('pointerdown', e => {
      const t = placing && e.button <= 0 && e.target.closest('[data-anchor]');
      if (!t) return;
      grab = t.dataset.anchor;
      svg.setPointerCapture && svg.setPointerCapture(e.pointerId);
      e.preventDefault();
      e.stopPropagation();
    }, true);
    svg.addEventListener('pointermove', e => {
      const p = grab && placing && at(e);
      if (!p) return;
      e.stopPropagation();
      placing[grab] = p;
      ['x', 'y'].forEach((k, i) => { const el = document.querySelector('[data-place="' + grab + '"][data-axis="' + k + '"]'); if (el) el.value = p[i]; });
      drawIds(kit.anchors);
    }, true);
    const end = () => { if (!grab) return; grab = null; if (placing) send({ places: Object.assign({}, placing) }); };
    svg.addEventListener('pointerup', end, true);
    svg.addEventListener('pointercancel', end, true);
  }

  async function pollKit() {
    const el = kitBox(), s = D() && D().state && D().state.snapshot;
    if (!el || kitBusy || grab || document.hidden) return;
    if (!s || s.mode !== 'realtime') { el.hidden = true; placing = null; drawIds([]); return; }
    kitBusy = true;
    try {
      const k = await req('GET', URL_KIT);
      if (!grab) {
        el.hidden = !k.enabled;
        if (k.enabled) { kit = k; render(); } else drawIds([]);
      }
    } catch (_) { el.hidden = true; drawIds([]); }
    kitBusy = false;
  }
  setInterval(pollKit, 1000);

  function init() {
    const btn = $('demo-uwb');
    if (!btn) return false;
    if (btn.dataset.wired) return true;
    btn.dataset.wired = '1';
    btn.addEventListener('click', () => setOpen(!open));
    return true;
  }
  const mo = new MutationObserver(() => { if (init()) mo.disconnect(); });
  if (!init()) mo.observe(document.getElementById('demo-root') || document.body, { childList: true, subtree: true });
  window.LocusUwbTools = { setOpen, apply, get cfg() { return cfg; }, alignment: () => (cfg ? alignment() : null) };
})();
