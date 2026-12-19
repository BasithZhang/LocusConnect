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
  // One line under the controls: is the kit sending, do its anchors fit the room, which corner is which.
  const CORNER = { 'top-left': 'top left', 'top-right': 'top right', 'bottom-right': 'bottom right', 'bottom-left': 'bottom left' };
  let kitKey = '', kitBusy = false, kitHold = 0;
  function kitBox() {
    let el = $('uwb-live');
    const bar = document.querySelector('#demo-root .demo-bar');
    if (!el && bar) {
      el = document.createElement('div');
      el.id = 'uwb-live';
      el.className = 'uwb-live';
      el.setAttribute('role', 'status');
      el.hidden = true;
      bar.after(el);
      el.addEventListener('change', async e => {
        const s = e.target;
        if (!s.matches('select')) return;
        const anchor = $('uwb-live-anchor').value, corner = $('uwb-live-corner').value;
        if (s.id === 'uwb-live-anchor') { syncCorner(); return; }
        try { const k = await req('POST', '/api/demo/uwb-live', { anchor, corner }); showKit(k, true); drawIds(k.anchors); } catch (err) { showKit({ error: err.message }, true); kitHold = Date.now() + 6000; }
      });
    }
    return el;
  }
  let kit = null;
  function syncCorner() {
    const a = kit && (kit.anchors || []).find(x => x.id === $('uwb-live-anchor').value);
    $('uwb-live-corner').value = (a && a.corner) || '';
  }
  function kitText(k) {
    const n = (k.anchors || []).length, live = (k.tags || []).filter(t => t.age <= 3);
    if (k.error) return ['bad', k.error];
    if (!k.receiving && !n) return ['wait', 'Waiting for the UWB kit on port ' + k.port + '. Start udp_transmitter.py on the other computer, on the same Wi-Fi.'];
    if (!k.fit) return ['wait', (k.receiving ? 'Receiving tags. ' : '') + (k.why || '') + ' The anchors come every 10 s.'];
    const stretched = 'Stretched to the room: the anchors, as measured by LEAPS, are not a room-sized rectangle (scale ' + k.fit.scale.join(' × ') + ', corners up to ' + k.fit.miss_m + ' m off), so positions are approximate. Check the anchor positions in LEAPS.';
    if (k.fit.off) return ['ask', live.length + (live.length === 1 ? ' tag' : ' tags') + ' live, ' + k.hz + ' readings/s · ' + stretched + (k.fit.ambiguous ? ' Set where one anchor hangs.' : '')];
    const fitted = (k.anchors || []).filter(a => a.corner).length + ' anchors in the corners, scale ' + k.fit.scale.join(' × ');
    if (!k.receiving) return ['wait', 'The kit is connected but no tag is sending. ' + fitted + '.'];
    return [k.fit.ambiguous ? 'ask' : 'ok', live.length + (live.length === 1 ? ' tag' : ' tags') + ' live, ' + k.hz + ' readings/s · ' + fitted + '.' +
      (k.fit.ambiguous ? ' The room also fits turned round: set where one anchor hangs.' : '')];
  }
  function showKit(k, force) {
    const el = kitBox();
    if (!el) return;
    const keep = kit;
    kit = k.anchors ? k : Object.assign({}, keep, k);
    const [cls, text] = kitText(kit);
    const list = kit.fit ? kit.anchors : [];
    const key = JSON.stringify([list.map(a => [a.id, a.corner]), !!kit.fit]);
    if (key !== kitKey || force || !$('uwb-live-text')) {
      kitKey = key;
      const pick = $('uwb-live-anchor') ? $('uwb-live-anchor').value : '';
      el.innerHTML = '<strong>UWB kit</strong><span id="uwb-live-text"></span>' + (!list.length ? '' :
        '<span class="uwb-live-set"><label for="uwb-live-anchor">Anchor</label><select id="uwb-live-anchor">' + list.map(a => '<option value="' + esc(a.id) + '">' + esc(a.label) + '</option>').join('') +
        '</select><label for="uwb-live-corner">hangs</label><select id="uwb-live-corner" title="Which corner of the map this anchor hangs in. One anchor is enough: the others follow."><option value="" disabled>not used</option>' +
        Object.keys(CORNER).map(c => '<option value="' + c + '">' + CORNER[c] + '</option>').join('') + '</select></span>');
      if (list.length) {
        if (list.some(a => a.id === pick)) $('uwb-live-anchor').value = pick;
        else { const f = list.find(a => a.corner); if (f) $('uwb-live-anchor').value = f.id; }
        syncCorner();
      }
    }
    el.dataset.state = cls;
    if ($('uwb-live-text').textContent !== text) $('uwb-live-text').textContent = text;
  }
  // each anchor's id on the map, at the corner marker it was fitted to (the markers come in CORNER's order)
  let idsKey = '';
  function drawIds(list) {
    const tags = $('demo-l-tags'), marks = document.querySelectorAll('#demo-map .dm-anchor');
    if (!tags) return;
    let g = $('uwb-live-ids');
    if (!g) {
      g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
      g.id = 'uwb-live-ids';
      g.setAttribute('pointer-events', 'none');
      tags.before(g);
    }
    let h = '';
    Object.keys(CORNER).forEach((c, i) => {
      const a = (list || []).find(x => x.corner === c);
      if (!a || !marks[i]) return;
      const b = marks[i].getBBox(), left = c.endsWith('left'), top = c.startsWith('top');
      h += '<text class="uwb-anchor-id" x="' + (left ? b.x : b.x + b.width) + '" y="' + (top ? b.y + b.height + 20 : b.y - 8) +
        '" text-anchor="' + (left ? 'start' : 'end') + '">' + esc(a.label) + '</text>';
    });
    if (h !== idsKey || (h && !g.firstChild)) { idsKey = h; g.innerHTML = h; }
  }
  async function pollKit() {
    const el = kitBox(), s = D() && D().state && D().state.snapshot;
    if (!el || kitBusy || document.hidden || Date.now() < kitHold) return;
    if (!s || s.mode !== 'realtime') { el.hidden = true; drawIds([]); return; }
    kitBusy = true;
    try {
      const k = await req('GET', '/api/demo/uwb-live');
      el.hidden = !k.enabled;
      if (k.enabled) showKit(k);
      drawIds(k.enabled && k.fit ? k.anchors : []);
    } catch (_) { el.hidden = true; }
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
