// Live demo (#demo): the presenter's top bar and the organizer monitor (spec 7.2, 7.6, 7.8).
// One /ws/demo socket per page; window.LocusDemo shares it (and the venue) with the phone panel (phone.js).
// The fog node decides everything (presence, visits, heat); this page only draws snapshots and sends controls.
(() => {
  'use strict';
  const page = document.getElementById('page-demo');
  const root = document.getElementById('demo-root');
  if (!page || !root) return;

  const $ = id => document.getElementById(id);
  // The organizer token (printed in the server console) for opening the organizer pages from another device: kept
  // from the page URL (?token=) for this tab and added to /ws/demo, /api/demo/control and the other organizer
  // requests and report links. The organizer's own computer (loopback) needs none, so the local demo is unchanged.
  const orgToken = (() => {
    try {
      const t = new URLSearchParams(location.search).get('token');
      if (t) sessionStorage.setItem('lc-organizer-token', t);
      return t || sessionStorage.getItem('lc-organizer-token') || '';
    } catch (_) { return ''; }
  })();
  const withToken = url => orgToken && url ? url + (url.includes('?') ? '&' : '?') + 'token=' + encodeURIComponent(orgToken) : url;
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  // SVG user units per metre: 100 in the classroom; a big venue (the 180 m festival ground) gets fewer, so the map
  // keeps about the classroom's size in units and every dot, label and line drawn in units stays readable
  let S = 100;
  const scaleFor = (W, D) => 100 * Math.min(1, 12 / Math.max(W, D, 1));
  const u = m => Math.round(m * S * 10) / 10;
  // People are drawn to scale: a dot is a body of radius BODY_R m (never under MIN_DOT_PX on screen, so nobody vanishes),
  // and the map zooms (wheel, drag to pan, double-click to fit) so a queue at a stall shows as separate people. The
  // classroom (S = 100) has no zoom. M scales every marker drawn at a person (booth counts only shrink, never grow).
  const BODY_R = 0.2, MIN_DOT_PX = 1;
  const dotUnits = () => (S < 100 ? 7 : 12);   // the dot's r in units before scaling (demo.css: 7 on a big venue)
  let M = 1;
  const zoom = { base: null, k: 1, cx: 0, cy: 0 };
  function pxPerUnit() {
    const m = document.getElementById('demo-map');
    const ctm = m && m.getScreenCTM && m.getScreenCTM();
    return ctm && ctm.a > 0 ? ctm.a : 1;
  }
  function markerScale() {
    const r = Math.max(BODY_R * S, MIN_DOT_PX / pxPerUnit());
    return Math.round((r / dotUnits()) * 1000) / 1000;
  }
  const sc = () => (M === 1 ? '' : ' scale(' + M + ')');
  function applyViewBox() {
    const m = document.getElementById('demo-map');
    if (!m || !zoom.base) return;
    const [x, y, w, h] = zoom.base;
    let vb = zoom.base;
    if (zoom.k > 1) {
      const vw = w / zoom.k, vh = h / zoom.k;
      const cx = Math.max(x + vw / 2, Math.min(x + w - vw / 2, zoom.cx));
      const cy = Math.max(y + vh / 2, Math.min(y + h - vh / 2, zoom.cy));
      zoom.cx = cx; zoom.cy = cy;
      vb = [cx - vw / 2, cy - vh / 2, vw, vh].map(v => Math.round(v * 10) / 10);
    }
    const txt = vb.join(' ');
    if (m.getAttribute('viewBox') !== txt) m.setAttribute('viewBox', txt);
    m.style.setProperty('--zk', String(zoom.k));   // demo.css: lines and labels keep their on-screen size when zoomed
  }
  function setBaseViewBox(vb) {
    const same = zoom.base && zoom.base.join(' ') === vb.join(' ');
    zoom.base = vb;
    if (!same) zoom.k = 1;               // another layout: back to the whole ground
    applyViewBox();
  }
  // Set markup only when it changed: the map re-renders several times a second, most layers rarely change.
  const setHtml = (el, html) => { if (el && el.__html !== html) { el.__html = html; el.innerHTML = html; } };
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const clockCache = new Map();
  const clock = t => {
    if (!fin(t)) return '—';
    const k = Math.floor(t);
    let v = clockCache.get(k);
    if (v === undefined) {
      v = new Date(k * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
      if (clockCache.size > 400) clockCache.clear();
      clockCache.set(k, v);
    }
    return v;
  };
  const MAX_EVENTS = 60;
  const PLACE_EVERY_MS = 100;             // ~10 Hz while dragging
  const FEED_EMPTY = 'Nothing yet. Visits, crowding alerts, reviews and photos appear here as they happen.';
  // The feed's filter: [kind, name, tooltip, empty text]. A visit is an arrival or a departure; an alert is crowding or air.
  const FEED_KINDS = [
    ['all', 'All', 'Everything, newest first.', FEED_EMPTY],
    ['alert', 'Alerts', 'Only the crowding and air alerts.', 'No alerts yet. A crowded spot or poor air shows up here.'],
    ['review', 'Reviews', 'Only the visitors\' star ratings and reviews.', 'No reviews yet. Visitors rate a booth on their phone after a visit.'],
    ['photo', 'Photos', 'Only the photos visitors shared.', 'No photos yet. Visitors can add one with their review.'],
    ['visit', 'Visits', 'Only people arriving at and leaving booths.', 'No visits yet. A visit counts after 4 s in front of a booth.'],
  ];
  const FEED_KEY = 'locus.demo.feed.filter';
  const MAX_NOTES = 40;                   // alerts kept beside the visits (MAX_EVENTS), so a busy room does not push them out
  // Crowd levels are shares of Max people (backend/crowd_rules.LEVEL_SHARES); the hub sends the counts (snapshot.crowd).
  const LEVELS = [{ id: 'quiet', name: 'Quiet', share: 0.10 }, { id: 'easy', name: 'Easy', share: 0.25 },
    { id: 'busy', name: 'Busy', share: 0.50 }, { id: 'crowded', name: 'Crowded', share: 0.75 }];
  const MAX_TIP = 'Max people (10-300, kept per layout): the crowd levels are shares of it (Quiet 10 %, Easy 25 %, Busy 50 %, Crowded 75 %). The 9 m x 7 m classroom holds about 60-75 simulated people before the doorway jams; above that the room stays full. The NYCU festival ground starts at 200: up to about 150 people the simulator keeps 20 updates a second on this computer, at 225 about 5 and at 300 about 2.5 (the map still moves at 20 frames a second).';
  const levelCounts = cap => Object.fromEntries(LEVELS.map(l => [l.id, Math.max(1, Math.ceil(l.share * cap - 1e-9))]));
  let crowdCap = 100, crowdLevels = levelCounts(100);
  const INTENTS = {
    pitch: { name: 'Pitch listener', tip: 'Goes to Startup Alley and stays for the current talk, maybe one booth, then leaves.' },
    talker: { name: 'Exhibitor talker', tip: '1-3 booths, long talks with the exhibitors (about 90 s each).' },
    browser: { name: 'Browser / looker', tip: 'Many booths, short glances (about 15 s), wanders and pauses to look around.' },
    goal: { name: 'Goal-directed', tip: '1-2 booths, walks briskly, then leaves.' },
    social: { name: 'Social', tip: 'Meets people and chats in the aisle; walks slowly.' },
  };
  const GRID_DESC = 'counts people in each square of the floor (Grid cell: 1 m by default) per m² of free floor. At 5 per m² with 1 m squares this is the midterm rule: 5 people in one square alert. With UWB noise On it can show extra, noise-made outlines in dense crowds.';

  const UWB_RATE_TIP = 'UWB update rate with noise On. 10 Hz: the LEAPS kit, with the dropouts, delays and outliers fitted to its recordings (about 8 readings a second arrive). 20 Hz: twice as many readings with the same per-reading error, dropout and outlier chances. Noise Off sends the exact positions 20 times a second either way. The display smooths either through the fog node\'s tracker.';
  const listeners = new Set();
  const state = {
    venue: null,
    snapshot: null,
    connected: false,
    heatMode: 'crowd',                    // 'crowd' | 'followed' | 'off' (client-side only)
    showTruth: false,
    showIntent: true,
    ramp: null,          // {from, to}: the crowd level the presenter picked, until the room gets there
    tab: 'overview',                      // the side panel's tab (remembered)
    events: [],                           // accumulated arrive events (client-side), newest first
    followed: { tag: null, grid: null, path: null, cell: 0.25 },
    smooth: stored('locus.demo.smooth', '1') !== '0',   // Smooth display (dist/live-motion.js); Off: raw points
  };
  function stored(key, dflt) { try { return localStorage.getItem(key) || dflt; } catch (_) { return dflt; } }
  function store(key, v) { try { localStorage.setItem(key, v); } catch (_) { /* session only */ } }
  // Drawing (dist/live-motion.js): with Smooth display a noisy tag's dot follows the fog node's tracker (outliers gated,
  // Kalman-smoothed, a dropout bridged for up to 0.6 s), an exact one glides between samples, and trails get a light
  // 3-point smoothing; off, every dot and trail point is exactly as received.
  const Motion = window.LocusMotion;
  const motion = Motion ? Motion.create() : null;
  const truthMotion = Motion ? Motion.create() : null;
  const nowS = () => performance.now() / 1000;

  // ------------------------------------------------------------ control API
  async function control(action, body) {
    const r = await fetch(withToken('/api/demo/control'), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(Object.assign({ action }, body || {})),
    });
    let data = null;
    try { data = await r.json(); } catch (_) { /* empty body */ }
    if (!r.ok) {
      const d = data && data.detail;
      const msg = typeof d === 'string' ? d : Array.isArray(d) && d[0] && d[0].msg ? d[0].msg : 'Request failed (' + r.status + ')';
      throw new Error(msg);
    }
    return data;
  }

  let feedbackTimer = null;
  function say(text, isError) {
    const el = $('demo-feedback');
    if (!el) return;
    el.textContent = text || '';
    el.classList.toggle('is-error', !!isError);
    clearTimeout(feedbackTimer);
    if (text) feedbackTimer = setTimeout(() => { el.textContent = ''; }, 6000);
  }
  async function act(action, body, okText) {
    try {
      const res = await control(action, body);
      if (okText) say(okText, false);
      return res;
    } catch (e) {
      say(e.message, true);
      return null;
    }
  }

  // ------------------------------------------------------------ socket
  // The fog node sends a full snapshot twice a second (on a settings change at once) and, between them, fast frames
  // with only what moves. A key a frame leaves out keeps its last value ("feed" is sent only when it changed);
  // "density" is merged key by key, so the field and the method stay while the alerts move.
  function mergeFrame(last, msg) {
    if (!last) return msg;
    const out = Object.assign({}, last, msg);
    if (msg.density) out.density = Object.assign({}, last.density || {}, msg.density);
    return out;
  }
  let socket = null, started = false, retryMs = 1000, retryTimer = null;
  function connect() {
    clearTimeout(retryTimer);
    let ws;
    try {
      ws = new WebSocket((location.protocol === 'https:' ? 'wss:' : 'ws:') + '//' + location.host + withToken('/ws/demo'));
    } catch (_) { scheduleReconnect(); return; }
    socket = ws;
    ws.onopen = () => { retryMs = 1000; state.connected = true; renderConnection(); };
    let full = null;   // the last full snapshot; fast frames (20 Hz: dots, truth, alerts, clocks) are merged into it
    ws.onmessage = ev => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch (_) { return; }
      if (!msg || !Array.isArray(msg.tags)) return;
      onFrame(full = mergeFrame(full, msg));
    };
    ws.onclose = () => {
      if (socket !== ws) return;
      state.connected = false;
      renderConnection();
      scheduleReconnect();
    };
    ws.onerror = () => { try { ws.close(); } catch (_) { /* already closed */ } };
  }
  function scheduleReconnect() {
    clearTimeout(retryTimer);
    retryTimer = setTimeout(connect, retryMs);
    retryMs = Math.min(10000, Math.round(retryMs * 1.7));
  }

  let venueTries = 0;
  async function loadVenue() {
    try {
      const r = await fetch('/api/demo/venue', { cache: 'no-store' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      state.venue = await r.json();
      api.venue = state.venue;
      resolveVenue(state.venue);
      buildStatic();
      if (state.snapshot) render();
    } catch (_) {
      venueTries++;
      setTimeout(loadVenue, Math.min(10000, 1500 * venueTries));
    }
  }

  function start() {
    if (started) return;
    started = true;
    buildShell();
    loadVenue();
    connect();
    startAnimation();
  }

  // ------------------------------------------------------------ frames
  // A frame's data work (motion, events, caches) runs at once; the DOM work is drawn at most once per animation frame
  // and the whole monitor at most 5 times a second (the dots keep moving every frame in animate()). Crowding alert
  // outlines are the exception: they are redrawn at once when their set changes.
  const RENDER_MS = 200;
  let rafPending = 0, renderCost = 20, lastFull = 0, forceFull = false, trailTimer = 0, lastRenderMode = null;
  function scheduleRender(force) {
    if (force) forceFull = true;
    if (!rafPending) rafPending = requestAnimationFrame(flushRender);
  }
  function flushRender() {
    rafPending = 0;
    const s = state.snapshot;
    if (page.hidden || !built || !s) return;
    const now = performance.now();
    if (forceFull || now - lastFull >= Math.max(RENDER_MS, 3 * renderCost)) {
      forceFull = false;
      lastFull = now;
      clearTimeout(trailTimer); trailTimer = 0;
      render();
      renderCost = renderCost * 0.7 + (performance.now() - now) * 0.3;
    } else {
      if (state.venue) renderAlerts(s);
      if (!trailTimer) trailTimer = setTimeout(() => { trailTimer = 0; scheduleRender(false); }, Math.max(RENDER_MS, 3 * renderCost) - (now - lastFull) + 5);
    }
  }
  let lastMode = null, followPendingUntil = 0, venueLoading = false;
  function onFrame(snap) {
    if (lastMode !== null && snap.mode !== lastMode) {   // the other mode keeps separate data: start the view afresh
      state.events = [];
      feedSeen = null;
      clearFollowedCache();
      endDrag(false);
      if (motion) { motion.clear(); truthMotion.clear(); }
    }
    lastMode = snap.mode;
    // another organizer view (or this one) switched the layout: the full frames carry the venue's revision
    if (snap.type === 'full' && snap.venue_rev !== undefined) {
      if (state.venueRev !== undefined && snap.venue_rev !== state.venueRev && !venueLoading) {
        venueLoading = true;
        loadVenue().finally(() => { venueLoading = false; });
      }
      state.venueRev = snap.venue_rev;
    }
    if (motion) {
      const now = nowS();
      motion.update(snap.tags, { noise: snap.noise !== false, smooth: state.smooth }, now);
      truthMotion.update(snap.truth || [], { noise: false, smooth: state.smooth }, now);
    }
    state.snapshot = snap;
    if (window.LocusTestTag) window.LocusTestTag.setNoise(snap.noise !== false);
    syncModeBadge();
    if (snap.mode !== 'realtime' && testNames().length) releaseTestTags();   // test tags exist only in Real-time

    for (const e of snap.events || []) {
      if (e && (e.kind === 'arrive' || e.kind === 'leave')) state.events.unshift(e);
    }
    for (const e of (snap.density && snap.density.events) || []) {   // crowding alerts; a clear only removes the outline
      if (e && e.kind === 'alert') state.events.unshift({ kind: 'crowded', id: e.id, t: e.t, booth_id: e.booth_id, people: e.people, density: e.density });
    }
    if (state.events.length > MAX_EVENTS) {   // newest first: keep the newest visits, and the alerts beside them
      let visits = 0, notes = 0;
      state.events = state.events.filter(e => (e.kind === 'arrive' || e.kind === 'leave') ? ++visits <= MAX_EVENTS : ++notes <= MAX_NOTES);
    }

    const hf = snap.heat && snap.heat.followed;
    if (!hf) clearFollowedCache();
    else {
      if (hf.tag !== state.followed.tag) { clearFollowedCache(); state.followed.tag = hf.tag; }
      if (fin(hf.cell)) state.followed.cell = hf.cell;
      if (hf.grid) state.followed.grid = hf.grid;
      if (hf.path) { state.followed.path = hf.path; state.followed.pathSmooth = hf.path_smooth || null; }
    }

    const ha = snap.heat && snap.heat.trails;        // everyone's trails come every 2 s; keep them in between
    if (ha && ha.grid) state.trails = { grid: ha.grid, cell: ha.cell, lines: ha.lines || {} };

    autoFollow(snap);
    for (const fn of listeners) {
      try { fn(snap); } catch (err) { console.error(err); }   // a faulty listener must not stop the monitor
    }
    if (!page.hidden) scheduleRender(snap.mode !== lastRenderMode);
  }
  function clearFollowedCache() {
    state.followed.tag = null; state.followed.grid = null; state.followed.path = null; state.followed.pathSmooth = null;
  }

  // Simulation: follow the first simulated person when nobody (or a person who left) is followed.
  // Real-time: follow an actual tag (a real one first, then TEST#), never a simulated person, so the heatmap and the
  // phone stay on the real person even with the simulated crowd layer on. A follow the presenter picked stays while it exists.
  let manualFollow = null;
  function autoFollow(snap) {
    if (Date.now() < followPendingUntil || drag) return;
    const cur = snap.follow ? snap.tags.find(t => t.tag === snap.follow) : null;
    let pick = null;
    if (snap.mode === 'simulation') {
      if (cur) return;
      pick = snap.tags.filter(t => t.kind === 'simulated').map(t => t.tag).sort()[0];
    } else {
      if (cur && fin(cur.x) && (cur.kind !== 'simulated' || manualFollow === cur.tag)) return;   // a faded (no fix) tag is replaced
      const isTest = window.LocusTestTag ? window.LocusTestTag.isTestName : () => false;
      const actual = snap.tags.filter(t => t.kind === 'actual' && fin(t.x)).map(t => t.tag).sort();
      pick = actual.find(t => !isTest(t)) || actual[0];
    }
    if (!pick) return;
    followPendingUntil = Date.now() + 2000;
    control('follow', { tag: pick }).catch(e => say(e.message, true));
  }

  // ------------------------------------------------------------ shell
  let built = false;
  // ------------------------------------------------------------ Overview tab: cards
  // Each card: an icon, a title and, on the right, an optional status badge; numbers sit in small tiles.
  const OV_ICON = {
    crowd: '<circle cx="9" cy="8" r="3.2"/><path d="M3.5 19v-1.2A4.3 4.3 0 0 1 7.8 13.5h2.4a4.3 4.3 0 0 1 4.3 4.3V19"/><path d="M15.5 4.9a3.2 3.2 0 0 1 0 6.2M17.5 13.7a4.3 4.3 0 0 1 3 4.1V19"/>',
    safety: '<path d="M12 3 4.5 6v5.5c0 4.6 3.2 8.1 7.5 9.5 4.3-1.4 7.5-4.9 7.5-9.5V6z"/><path d="m9 12 2.2 2.2L15.2 10"/>',
    air: '<path d="M3 8.5h10a2.6 2.6 0 1 0-2.6-2.6"/><path d="M3 12.5h15a2.6 2.6 0 1 1-2.6 2.6"/><path d="M3 16.5h6.5"/>',
    follow: '<circle cx="12" cy="12" r="7.5"/><circle cx="12" cy="12" r="3"/><path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22"/>',
    display: '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/>',
    legend: '<path d="M9 6.5h11M9 12h11M9 17.5h11"/><circle cx="4.5" cy="6.5" r="1.3"/><circle cx="4.5" cy="12" r="1.3"/><circle cx="4.5" cy="17.5" r="1.3"/>',
    nofix: '<path d="M5 12.6a10 10 0 0 1 4-2.4M14.8 10.1a10 10 0 0 1 4.2 2.5M8.5 16a5 5 0 0 1 7 0"/><circle cx="12" cy="19.3" r=".9" fill="currentColor"/><path d="m3.5 3.5 17 17"/>',
    // the side panel's tabs, and the cards of the other tabs
    overview: '<rect x="3.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.6"/>',
    booth: '<path d="M4 9.5 5.6 4.5h12.8L20 9.5"/><path d="M4 9.5a2.67 2.67 0 0 0 5.33 0 2.67 2.67 0 0 0 5.34 0 2.67 2.67 0 0 0 5.33 0"/><path d="M5.5 12.2v7.3h13v-7.3"/><path d="M10 19.5v-4.3h4v4.3"/>',
    feed: '<path d="M3 12h3.8l2.5-6.5 5.2 13 2.6-6.5H21"/>',
    density: '<circle cx="12" cy="12" r="2.2"/><circle cx="12" cy="12" r="5.6"/><circle cx="12" cy="12" r="9"/>',
    trends: '<path d="M3.5 19.5h17"/><path d="m5 15.5 4.6-4.6 3.4 3 6-6.4"/><path d="M15.2 7.5H19v3.8"/>',
    reports: '<path d="M7 3.5h7l4.5 4.5v12.5h-11.5z"/><path d="M14 3.5V8h4.5"/><path d="M9.5 12.5h5M9.5 16h5"/>',
    uwb: '<circle cx="12" cy="12" r="1.8"/><path d="M8.3 8.3a5.3 5.3 0 0 0 0 7.4M15.7 8.3a5.3 5.3 0 0 1 0 7.4M5.4 5.4a9.3 9.3 0 0 0 0 13.2M18.6 5.4a9.3 9.3 0 0 1 0 13.2"/>',
    analysis: '<circle cx="10.5" cy="10.5" r="6.6"/><path d="m15.4 15.4 5.1 5.1"/><path d="m7.6 12.4 2-2.3 1.9 1.6 2-2.5"/>',
    accuracy: '<circle cx="12" cy="12" r="8.5"/><path d="m8.4 12.2 2.5 2.5 4.8-5"/>',
    temp: '<path d="M14 14.6V5.2a2 2 0 0 0-4 0v9.4a4.2 4.2 0 1 0 4 0z"/><path d="M12 15.5v-5"/>',
    flow: '<path d="M4 8.5h11.5M12 5l3.5 3.5L12 12"/><path d="M20 15.5H8.5M12 12l-3.5 3.5L12 19"/>',
    event: '<rect x="3.5" y="5" width="17" height="15" rx="2.2"/><path d="M3.5 9.8h17M8 3v4M16 3v4"/>',
    history: '<path d="M3.8 12a8.2 8.2 0 1 0 2.4-5.8"/><path d="M3.8 3.8v4.4h4.4"/><path d="M12 7.8V12l2.9 1.9"/>',
    link: '<path d="M10.2 13.8a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1.1 1.1"/><path d="M13.8 10.2a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1.1-1.1"/>',
    phone: '<rect x="7" y="2.8" width="10" height="18.4" rx="2.3"/><path d="M11 17.9h2"/>',
    record: '<circle cx="12" cy="12" r="8.2"/><circle cx="12" cy="12" r="3.3" fill="currentColor" stroke="none"/>',
    run: '<path d="M4.5 6.5v11L11.5 12z"/><path d="M12.5 6.5v11l7-5.5z"/>',
    align: '<path d="M12 3.5v17M3.5 12h17"/><path d="m9.5 6 2.5-2.5L14.5 6M9.5 18l2.5 2.5 2.5-2.5M6 9.5 3.5 12 6 14.5M18 9.5l2.5 2.5-2.5 2.5"/>',
    fit: '<path d="M4 9V5.5A1.5 1.5 0 0 1 5.5 4H9M15 4h3.5A1.5 1.5 0 0 1 20 5.5V9M20 15v3.5a1.5 1.5 0 0 1-1.5 1.5H15M9 20H5.5A1.5 1.5 0 0 1 4 18.5V15"/><path d="m8.8 12.2 2.2 2.2 4.4-4.6"/>',
    tip: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5.2"/><circle cx="12" cy="7.9" r=".95" fill="currentColor" stroke="none"/>',
    // the map's header: Edit layout (the same folded plan as the Layout builder) and Clear trails
    layout: '<path d="M9 4 3 6.5v13.5l6-2.5 6 2.5 6-2.5V4l-6 2.5z"/><path d="M9 4v13.5M15 6.5V20"/>',
    erase: '<path d="M8.6 19.5 4.2 15.1a1.6 1.6 0 0 1 0-2.3l8.6-8.6a1.6 1.6 0 0 1 2.3 0l4.6 4.6a1.6 1.6 0 0 1 0 2.3l-8.4 8.4"/><path d="M8.6 19.5H20"/><path d="m8.4 8.6 7 7"/>',
  };
  const ovIcon = (icon, cls) => '<svg class="' + (cls || 'ov-ic') + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" ' +
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' + (OV_ICON[icon] || '') + '</svg>';
  const ovHead = (icon, title, right) => '<h3 class="ov-head">' + ovIcon(icon) + '<span class="ov-title">' + title + '</span>' + (right || '') + '</h3>';
  const ovStat = (k, v, d) => '<span class="ov-k">' + k + '</span><span class="ov-v">' + v + '</span><span class="ov-d">' + d + '</span>';
  // a side-panel tab: its icon and its name (the name is the tab's whole text, so the tests and screen readers read it)
  const TAB_PANEL = { overview: 'demo-overview', booths: 'demo-booths', feed: 'demo-feed-panel', density: 'demo-density-tab', trends: 'demo-trends',
    reports: 'demo-reports', uwb: 'demo-uwb-tab', analysis: 'demo-analysis-tab' };
  const tabBtn = (id, label, tip, extra) => '<button type="button" role="tab" id="demo-tab-' + id + '" data-tab="' + id + '" aria-selected="' + (id === 'overview') + '" tabindex="' + (id === 'overview' ? 0 : -1) +
    '" aria-controls="' + TAB_PANEL[id] + '" title="' + tip + '">' + ovIcon(id === 'booths' ? 'booth' : id, 'demo-tab-ic') + '<span class="demo-tab-name">' + label + '</span>' + (extra || '') + '</button>';
  const LEGEND = [
    ['lg-actual', 'Actual tag'], ['lg-sim', 'Simulated person'], ['lg-follow', 'Followed · drag to move'], ['lg-truth', 'True position'],
    ['lg-raw', 'Raw UWB reading (noise On)', 'With UWB noise On the faint small dot is the raw UWB reading. With Smooth display On the person&#39;s dot is the fog node&#39;s tracked estimate (outliers dropped, Kalman-smoothed); Off, it is the newest reading. Density and its alerts use the tracked estimate; visits use the readings.'],
    ['lg-area', 'Booth presence area'], ['lg-anchor', 'UWB anchor'],
  ];

  function buildShell() {
    if (built) return;
    built = true;
    root.innerHTML =
      '<div class="demo-bar" role="group" aria-label="Demo controls">' +
        '<div class="demo-seg" role="group" aria-label="Mode">' +
          '<button type="button" id="demo-mode-sim" data-mode="simulation" aria-pressed="false">Simulation</button>' +
          '<button type="button" id="demo-mode-rt" data-mode="realtime" aria-pressed="false">Real-time</button>' +
        '</div>' +
        '<div class="demo-sources" id="demo-sources" hidden><span class="demo-label">Sources</span>' +
          '<label title="Use positions sent by real tags, test tags and scripts; turn off to ignore them"><input type="checkbox" id="demo-src-actual"> Actual</label>' +
          '<label title="Add simulated people on top of your real tag(s); turn off to show only real tags"><input type="checkbox" id="demo-src-sim"> Simulated crowd</label></div>' +
        '<span class="demo-chip" id="demo-src-status" title="">Sources: —</span>' +
        '<div class="noise-switch" role="group" aria-label="UWB noise" id="demo-noise" title="On: simulated UWB error (jitter, blocked links, dropouts, delay). Off: exact positions.">' +
          '<span class="noise-switch-label">UWB noise</span>' +
          '<button type="button" data-noise="on" aria-pressed="true">On</button>' +
          '<button type="button" data-noise="off" aria-pressed="false">Off</button>' +
          '<select id="demo-uwb-rate" class="demo-uwb-rate" aria-label="UWB update rate" title="' + UWB_RATE_TIP + '">' +
            '<option value="10">10 Hz</option><option value="20">20 Hz</option></select></div>' +
        '<span class="demo-test" id="demo-test"><button type="button" class="button demo-small" id="demo-add-test" >Add test tag</button>' +
          '<span class="demo-test-list" id="demo-test-list" aria-label="Test tags"></span></span>' +
        '<span class="demo-bar-end">' +
          '<span class="demo-plink"><button type="button" class="button demo-small" id="demo-phone-link" aria-expanded="false" aria-controls="demo-qr-pop">QR codes</button>' +
            '<div class="demo-qr-pop" id="demo-qr-pop" role="dialog" aria-label="Phone and Security staff QR codes" hidden></div></span>' +
          '<button type="button" class="button demo-small demo-present-btn" id="demo-present" aria-pressed="false" title="Hide the sidebar and top bar and go full screen (Esc to leave)">' +
            '<svg viewBox="0 0 24 24" width="13" height="13" aria-hidden="true" focusable="false"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>' +
            '<span id="demo-present-text">Presentation</span></button>' +
          '<button type="button" class="button demo-small" id="demo-end-event" title="Freeze this mode\'s stats and build the event, booth and personal reports (asks first).">End event</button>' +
          '<button type="button" class="button demo-small demo-danger" id="demo-reset">Reset</button>' +
          '<span class="demo-conn" id="demo-conn" role="status">Connecting…</span>' +
        '</span>' +
      '</div>' +
      '<p class="demo-feedback" id="demo-feedback" role="status" aria-live="polite"></p>' +
      '<p class="demo-ended" id="demo-ended" role="status" hidden>Event ended. <a id="demo-ended-link" href="#" target="_blank" rel="noopener" title="Open this event\'s report in a new tab.">See report</a></p>' +
      '<div class="demo-body">' +
        '<div class="demo-phone-col"><div id="demo-phone" class="demo-phone" aria-label="Phone view">' +
          '<div class="demo-phone-placeholder"><span class="demo-phone-notch" aria-hidden="true"></span>Phone view</div></div></div>' +
        '<div class="demo-monitor">' +
          '<article class="panel demo-map-panel">' +
            // The header, in four groups the CSS lays out by its width (two tidy rows; one row when very wide): the room on
            // screen, what the map draws, the Simulation speed (ffwd-analysis.js fills the slot) and the two work modes.
            '<div class="demo-map-head"><div class="mh-bar">' +
              '<div class="mh-title"><h2>Organizer monitor</h2><p class="mh-sub" id="demo-map-sub">Classroom</p></div>' +
              '<div class="mh-view">' +
                '<span class="mh-label" aria-hidden="true">Heatmap</span>' +
                '<div class="demo-seg mh-seg" role="group" aria-label="Heatmap" id="demo-heat">' +
                  '<button type="button" data-heat="crowd" aria-pressed="true" title="Everybody\'s trail: where each person walked in the last 2 minutes, over a faint tint of the last 30. While the Density tab is open: the density right now, as its Method measures it.">Crowd</button>' +
                  '<button type="button" data-heat="followed" aria-pressed="false" title="Heatmap of the followed person: the longer they stayed in a spot, the warmer it gets. Their trail is drawn too.">Followed person</button>' +
                  '<button type="button" data-heat="off" aria-pressed="false" title="No heatmap and no trail: only the room and the people.">Off</button></div>' +
                '<button type="button" class="button demo-small mh-btn" id="demo-clear" title="Erase the walking trails drawn on the map. Visits and reviews are kept.">' + ovIcon('erase', 'mh-ic') + '<span>Clear trails</span></button>' +
              '</div>' +
              '<div class="mh-speed" id="demo-speed-slot"></div>' +
              '<div class="mh-modes">' +
                '<button type="button" class="button demo-small mh-btn mh-mode" id="demo-edit-layout" aria-pressed="false" title="Plan the room: drag and resize booths, move the door and stage, add or remove booths, then save a named layout and run the crowd on it.">' + ovIcon('layout', 'mh-ic') + '<span>Edit layout</span></button>' +
                '<button type="button" class="button demo-small mh-btn mh-mode" id="demo-uwb" aria-pressed="false" aria-controls="uwb-panel" title="Real UWB data: play a LEAPS recording as a tag in Real-time, and line the kit\'s own frame up with the room (origin, turn, flips, shift, scale).">' + ovIcon('uwb', 'mh-ic') + '<span>UWB data</span></button>' +
              '</div>' +
            '</div></div>' +
            '<div class="lp-panel" id="lp-panel" hidden></div>' +
            '<div class="demo-map-body">' +
              '<div class="demo-map-wrap"><svg id="demo-map" class="demo-map" viewBox="-30 -42 960 784" preserveAspectRatio="xMidYMid meet" role="img" aria-label="Classroom map with booths, tags and heatmap">' +
                '<defs><filter id="demo-blur-crowd" x="-5%" y="-5%" width="110%" height="110%"><feGaussianBlur stdDeviation="9"/></filter>' +
                '<filter id="demo-blur-follow" x="-5%" y="-5%" width="110%" height="110%"><feGaussianBlur stdDeviation="4"/></filter></defs>' +
                '<g id="demo-l-base"></g><g id="demo-l-booths"></g><g id="demo-l-heat"></g><g id="demo-l-furniture"></g><g id="demo-l-alerts"></g>' +
                '<g id="demo-l-counts"></g><g id="demo-l-path"></g><g id="demo-l-truth"></g><g id="demo-l-test"></g><g id="demo-l-raw"></g><g id="demo-l-tags"></g><g id="demo-l-align"></g><g id="demo-l-plan"></g>' +
              '</svg><span class="demo-offline" id="demo-offline" hidden>Disconnected · reconnecting…</span></div>' +
            '</div>' +
          '</article>' +
            '<aside class="demo-lower demo-side" id="demo-lower" data-tab="overview" aria-label="Organizer panel">' +
              '<div class="demo-side-status" id="demo-side-status">' +
        '<span class="demo-chip demo-ramp-chip" id="demo-level-status" hidden></span>' +
        '<span class="demo-rate-note" id="demo-rate-note" hidden></span>' +
              '</div>' +
              '<div class="demo-tabs" role="tablist" aria-label="Organizer panel">' +
                tabBtn('overview', 'Overview', 'The crowd, safety, air, the followed person and the map legend.') +
                tabBtn('booths', 'Booths', 'Per-booth counts, queue, visits and dwell; click a booth for its card.') +
                tabBtn('feed', 'Feed', 'The live feed of visits, alerts, reviews and photos; the number counts new alerts, reviews and photos.',
                  ' <span class="demo-count" id="demo-feed-count"></span>') +
                tabBtn('density', 'Density', 'How crowd density is measured, the alert level, and how well it agrees with the truth.') +
                tabBtn('trends', 'Trends', 'Attendance, flows and the estimated air over time.') +
                tabBtn('reports', 'Reports', 'Reports of this and past events, and each booth\'s exhibitor link.') +
                tabBtn('uwb', 'UWB data', 'Real UWB data: play a LEAPS recording and line the kit up with the room.') +
                tabBtn('analysis', 'Analysis', 'Fast-forward the Simulation, record it, stop and analyse the layout.') +
              '</div>' +
              '<section class="demo-tabpanel" id="demo-overview" role="tabpanel" aria-labelledby="demo-tab-overview">' +
                // Crowd: how busy the room gets, and the simulator that makes the crowd
                '<div class="demo-side-block ov-card demo-crowd-block">' + ovHead('crowd', 'Crowd') +
                  '<div class="demo-seg demo-seg-sm demo-levels" role="group" aria-label="Crowd level" id="demo-levels" title="Pick how busy the room gets (a share of Max people). It changes gradually: people stream in at the door (or drift home) over about half a minute to a minute.">' +
                    LEVELS.map(l => '<button type="button" data-level="' + l.id + '" aria-pressed="false" title="About ' + crowdLevels[l.id] + ' people">' + l.name + ' <span class="lv-n">' + crowdLevels[l.id] + '</span></button>').join('') + '</div>' +
                  '<div class="demo-people-row"><span class="demo-people">' +
                    '<label for="demo-people" title="People: a custom crowd size, up to Max people"><span class="demo-label">People</span>' +
                      '<input type="number" id="demo-people" min="1" max="100" step="1" value="25" inputmode="numeric"></label>' +
                    '<label class="demo-max" for="demo-max-people" title="' + MAX_TIP + '"><span class="demo-label">Max people</span>' +
                      '<input type="number" id="demo-max-people" min="10" max="300" step="1" value="100" inputmode="numeric"></label></span></div>' +
                  '<div class="ov-foot">' +
                    '<span class="demo-sim"><span class="demo-chip" id="demo-sim-chip">Simulator —</span>' +
                      '<button type="button" class="button demo-small" id="demo-sim-restart">Restart</button></span>' +
                    '<label class="demo-auto" title="Reset the mode you switch to, on every mode switch"><input type="checkbox" id="demo-auto-reset"> Auto-reset on mode switch</label>' +
                  '</div></div>' +
                // Safety: crowded spots right now, then the event's numbers so far
                '<div class="demo-side-block ov-card" id="demo-safety-block">' + ovHead('safety', 'Safety', '<span class="ov-badge" id="demo-safety-badge" hidden></span>') +
                  '<div class="demo-alert-level"><span id="demo-alert-level">Alerts at 5 /m²</span> <button type="button" class="button demo-small" id="demo-alert-change" title="Change the alert level, the density method or the Grid cell size (Density tab).">Change</button></div>' +
                  '<ul class="demo-alerts" id="demo-alerts"></ul>' +
                  '<div class="ov-stats demo-safety-lines">' +
                    '<div class="ov-stat" id="demo-peak">' + ovStat('Peak density', '—', 'No peak yet') + '</div>' +
                    '<div class="ov-stat" id="demo-above">' + ovStat('Time ≥ 2 /m²', '—', '≥ 4 /m²: —') + '</div>' +
                    '<div class="ov-stat" id="demo-clear-time">' + ovStat('Time to empty', '—', 'estimate') + '</div></div>' +
                  '<div class="ov-note" id="demo-method-desc"></div></div>' +
                // Air, estimated from the people in the room
                '<div class="demo-side-block ov-card" id="demo-air-block">' + ovHead('air', 'Air <span class="ov-title-note">estimated</span>', '<span id="demo-air" class="is-ok">OK</span>') +
                  '<div class="ov-stats ov-stats-2">' +
                    '<div class="ov-stat"><span class="ov-k">CO₂</span><span class="ov-v" id="demo-co2">≈ 420 ppm</span></div>' +
                    '<div class="ov-stat"><span class="ov-k">Temperature</span><span class="ov-v" id="demo-temp">≈ 24.0 °C</span></div></div>' +
                  '<label class="demo-ach" for="demo-ach"><span class="demo-label">Ventilation</span><input type="number" id="demo-ach" min="0.5" max="12" step="0.5" value="3" title="Air changes per hour used by the estimate; 3 is typical for a classroom. Kept across Reset."><span>air changes per hour</span></label>' +
                  '<details class="demo-assume"><summary title="Show how the air values are estimated.">How is this estimated?</summary><ul id="demo-assume-list"></ul></details></div>' +
                // The followed person, and their phone
                '<div class="demo-side-block ov-card" id="demo-visitor-block">' + ovHead('follow', 'Followed person') +
                  '<label class="demo-follow" for="demo-follow"><span class="demo-label">Follow</span><select id="demo-follow"><option value="">Nobody</option></select></label>' +
                  '<div id="demo-followed"><span class="ov-empty">Nobody yet</span></div>' +
                  '<p class="demo-muted ov-note" id="demo-visitor-hint">Phones never list other people. Open one phone as a simulated visitor.</p>' +
                  '<div class="demo-visitor-btns">' +
                    '<button type="button" class="button demo-small primary" id="demo-visitor-this" title="Open the phone page as the person you follow (a simulated person), in a new tab.">Open as this visitor</button>' +
                    '<button type="button" class="button demo-small" id="demo-visitor-copy" title="Copy the phone link of the followed simulated person, to open on another device on the same Wi-Fi.">Copy link</button>' +
                    '<button type="button" class="button demo-small" id="demo-visitor-random" title="Open the phone page as a random simulated person, in a new tab.">Open as a random visitor</button>' +
                  '</div></div>' +
                // What the map draws, and what its marks mean
                '<div class="demo-side-block ov-card demo-display-block">' + ovHead('display', 'Map display') +
                  '<div class="ov-switches">' +
                    '<label class="demo-truth ov-switch"><input type="checkbox" id="demo-truth"><span>True position<small>The exact spot beside each UWB reading</small></span></label>' +
                    '<label class="demo-truth ov-switch" title="Colour ring per simulated person: what they came for"><input type="checkbox" id="demo-intent" checked><span>Intentions<small>A colour ring: what each visitor came for</small></span></label>' +
                    '<label class="demo-truth ov-switch" title="On: with UWB noise On (or a real kit) each dot follows the fog node&#39;s tracker, like a real UWB system: readings that would need an impossible speed or stand out from the recent ones are dropped, a Kalman filter smooths the rest, and a dropout is bridged by prediction for up to 0.6 s (the dot slows to a stop, then catches up smoothly). With noise Off a dot glides between the exact samples. Trails get a light 3-point smoothing. Off: every dot and trail point exactly as received."><input type="checkbox" id="demo-smooth"><span>Smooth display<small>Dots follow the fog node&#39;s tracker</small></span></label>' +
                  '</div></div>' +
                '<div class="demo-side-block ov-card ov-legend-card">' + ovHead('legend', 'Legend') +
                  '<ul class="demo-legend">' + LEGEND.map(([cls, text, tip]) => '<li' + (tip ? ' title="' + tip + '"' : '') + '><i class="' + cls + '"></i><span>' + text + '</span></li>').join('') +
                    '<li id="demo-legend-density" title="How the crowd density is measured now (Density tab)."><i class="lg-cell"></i><span>Density: DBSCAN + Grid</span></li></ul>' +
                  '<div class="ov-intents" id="demo-intents-wrap" hidden><span class="ov-sublabel">Visitor intentions</span><ul class="demo-intents" id="demo-intents" aria-label="Intentions"></ul></div>' +
                  '<div class="demo-heat-key" id="demo-heat-key"></div></div>' +
                '<div class="demo-side-block ov-card ov-warn-card" id="demo-nofix-block" hidden>' + ovHead('nofix', 'No fix') + '<div id="demo-nofix"></div></div>' +
                '<details class="demo-srclist" id="demo-srclist"><summary>Source status</summary>' +
                  '<ul id="demo-srclist-rows" aria-label="Sources heard from in the last 30 seconds"></ul></details>' +
              '</section>' +
            // Booths: the totals, then one row per booth (a click opens its card above)
            '<section class="panel demo-booths demo-tabpanel" id="demo-booths" role="tabpanel" aria-labelledby="demo-tab-booths">' +
              '<div class="demo-panel-head"><h2 id="demo-booths-title">Booths</h2><span class="mini-label" id="demo-booths-sub">NOW · QUEUE · VISITS · STOPPED · DWELL · ★</span></div>' +
              '<div class="demo-scroll">' +
                '<div class="demo-booth-card" id="demo-booth-card" hidden></div>' +
                '<div class="demo-side-block ov-card bt-card">' + ovHead('booth', 'Booths') +
                  '<div class="ov-stats bt-sum">' +
                    '<div class="ov-stat" id="demo-bsum-now">' + ovStat('At booths now', '—', '&nbsp;') + '</div>' +
                    '<div class="ov-stat" id="demo-bsum-queue">' + ovStat('Waiting', '—', '&nbsp;') + '</div>' +
                    '<div class="ov-stat" id="demo-bsum-visits">' + ovStat('Visits', '—', '&nbsp;') + '</div></div>' +
                  '<p class="ov-note demo-booth-hint" id="demo-booth-hint">Click a booth on the map or in the list for its details, and the talks at Startup Alley.</p>' +
                  '<table class="demo-table bt-table"><thead><tr>' +
                    '<th scope="col" title="The booth, its category and its average star rating.">Booth</th>' +
                    '<th scope="col" class="num" title="Now: people at the booth right now. Under it, the queue: people waiting beside the booth while it is full.">Now<small>queue</small></th>' +
                    '<th scope="col" class="num" title="Visits so far this event (4 s or more in front of the booth). The bar compares the booths.">Visits</th>' +
                    '<th scope="col" class="num" title="Stopped: the share of the people who came within 1.5 m that stopped for a visit (stoppers out of stoppers and passers-by). Hover a booth for the counts.">Stopped</th>' +
                    '<th scope="col" class="num" title="Average dwell time: how long a visit lasted, on average (minutes:seconds).">Dwell</th>' +
                  '</tr></thead><tbody id="demo-booth-rows"></tbody></table>' +
                '</div></div>' +
            '</section>' +
            // Feed: one filter row, then the items, newest first
            '<section class="panel demo-feed-panel demo-tabpanel" id="demo-feed-panel" role="tabpanel" aria-labelledby="demo-tab-feed">' +
              '<div class="demo-panel-head"><h2 id="demo-feed-title">Live feed</h2><span class="mini-label">VISITS · ALERTS · REVIEWS · PHOTOS</span></div>' +
              '<div class="fd-bar" role="group" aria-label="Show in the feed" id="demo-feed-filter" title="Show everything, or only one kind of item.">' +
                FEED_KINDS.map(([k, name, tip]) => '<button type="button" data-feed="' + k + '" aria-pressed="' + (k === 'all') + '" title="' + tip + '">' + name +
                  '<span class="fd-n" id="demo-feed-n-' + k + '"></span></button>').join('') + '</div>' +
              '<div class="demo-scroll"><ul class="demo-feed" id="demo-feed"><li class="demo-empty">' + FEED_EMPTY + '</li></ul></div>' +
            '</section>' +
              // Density: the method and the alert level, then how well the method agrees with the truth
              '<section class="demo-tabpanel" id="demo-density-tab" role="tabpanel" aria-labelledby="demo-tab-density">' +
                '<div class="demo-side-block ov-card dn-card">' + ovHead('density', 'Crowd density') +
                  '<span class="ov-sublabel ov-sublabel-top">Method</span>' +
                  '<div class="demo-seg demo-seg-sm demo-methods" role="group" aria-label="Density method" id="demo-method" title="How the fog node measures crowd density for the heatmap and the alerts. Hover a method for what it does.">' +
                    '<span class="demo-label">Density</span><button type="button" data-method="grid" aria-pressed="true">Grid</button></div>' +
                  '<p class="dn-desc" id="demo-method-note"></p>' +
                  '<span class="ov-sublabel">Alert level</span>' +
                  '<label class="demo-follow demo-thr" for="demo-threshold"><span class="demo-label">Alert at</span><input type="number" id="demo-threshold" min="1" max="6" step="0.5" value="5" title="Density in people per m² at which a crowded spot alerts after 1 s, for every method; it clears after 3 s below. 1 to 6, default 5."><span class="dn-unit">people per m²</span></label>' +
                  '<p class="ov-note dn-thr-note" id="demo-thr-note">A spot turns red after 1 s at or above this and clears after 3 s below. From 1 to 6; 5 is the default.</p>' +
                  '<span class="ov-sublabel">Grid squares</span>' +
                  '<label class="demo-follow demo-cell" for="demo-grid-cell"><span class="demo-label">Grid cell</span><select id="demo-grid-cell" title="Grid only: the size of the squares the floor is cut into. Density = people in a square / its free floor (tables and the stage left out). A square alerts when it holds Alert at × its area people: at 5 per m², 2 / 5 / 12 / 20 people for 0.5 / 1 / 1.5 / 2 m. Default 1 m.">' +
                '<option value="0.5">0.5 m</option><option value="1" selected>1 m</option><option value="1.5">1.5 m</option><option value="2">2 m</option></select></label>' +
                '</div>' +
                '<div class="demo-side-block ov-card" id="demo-accuracy-block">' + ovHead('accuracy', 'Accuracy <span class="ov-title-note">vs the true positions</span>') +
                  '<div id="demo-accuracy"></div>' +
                  '<div class="ov-switches dn-ref"><label class="demo-truth ov-switch demo-ref-toggle" for="demo-ref-toggle" title="Draw where the true positions say it is crowded (thin dashed outlines), to compare with the method\'s red alert outlines. Simulation only.">' +
                    '<input type="checkbox" id="demo-ref-toggle"><span>Show the reference on the map<small>Dashed outlines where it is truly crowded</small></span></label></div>' +
                '</div>' +
              '</section>' +
              '<section class="panel demo-trends demo-tabpanel" id="demo-trends" role="tabpanel" aria-labelledby="demo-tab-trends"></section>' +
              '<section class="panel demo-reports demo-tabpanel" id="demo-reports" role="tabpanel" aria-labelledby="demo-tab-reports"></section>' +
              // UWB data: what it is and how to start; the tools (uwb-tools.js) take the tab's place once opened
              '<section class="demo-tabpanel" id="demo-uwb-tab" role="tabpanel" aria-labelledby="demo-tab-uwb">' +
                '<div class="lp-panel uwb-panel" id="uwb-panel" hidden></div>' +
                '<div class="demo-side-block ov-card demo-uwb-empty">' + ovHead('uwb', 'UWB data') +
                  '<p class="ov-lead">Play a real LEAPS recording as a tag in Real-time, and line the kit\'s own frame up with the room so its positions land in the right place.</p>' +
                  '<ol class="ov-steps"><li>Load the tag stream of a LEAPS kit (a CSV file).</li><li>Pick the kit\'s origin, then turn and flip until the purple track lies in the room, or press Auto-fit.</li><li>Save: live UWB data uses the alignment from then on.</li></ol>' +
                  '<button type="button" class="button demo-small primary ov-wide" id="demo-uwb-open" title="Open the UWB data tools (the same as UWB data above the map).">Open UWB tools</button>' +
                  '<p class="ov-note">Organizer only. The alignment is saved with the layout in use.</p>' +
                '</div>' +
              '</section>' +
              // Analysis: the run (ffwd-analysis.js fills the slot) and the recording (recorder.js)
              '<section class="demo-tabpanel" id="demo-analysis-tab" role="tabpanel" aria-labelledby="demo-tab-analysis">' +
                '<div class="demo-side-block ov-card" id="demo-run-card">' + ovHead('run', 'Simulation run', '<span class="ov-badge" id="demo-run-badge" hidden></span>') +
                  '<p class="ov-lead demo-analysis-hint">Fast-forward the simulated crowd, then stop the run to see what to change in the layout.</p>' +
                  '<ol class="ov-steps" id="demo-run-steps">' +
                    '<li><b>Let the crowd run.</b> Speed it up with ×2 to ×10 above the map.</li>' +
                    '<li><b>Stop &amp; analyse.</b> The run ends like End event, with its bottlenecks, stuck spots and layout suggestions.</li>' +
                    '<li><b>Improve the layout</b> with Edit layout, press Reset and run again to compare.</li></ol>' +
                  '<div class="demo-run-slot" id="demo-run-slot"></div>' +
                  '<p class="ov-note demo-run-rt" id="demo-run-rt" hidden>Simulation only: switch the mode to Simulation to fast-forward and analyse a run.</p>' +
                '</div>' +
                '<div class="demo-side-block ov-card" id="demo-rec-card">' + ovHead('record', 'Recording') +
                  '<p class="ov-lead">Record this mode, Simulation or Real-time, to replay and analyse it later in Venue replay. Event time counts: a ×5 run records ×5.</p>' +
                  '<div class="demo-rec-slot" id="demo-rec-slot"></div>' +
                '</div>' +
              '</section>' +
            '</aside>' +
          '</div>' +
        '</div>' +
      '</div>';
    wire();
    if (typeof window.mountPhone === 'function') window.mountPhone($('demo-phone'), { standalone: false, source: api });
  }

  // ------------------------------------------------------------ side panel tabs
  const TAB_KEY = 'locus.demo.panel.tab';
  function tabButtons() { return Array.from(root.querySelectorAll('.demo-tabs [data-tab]')); }
  function setTab(name) {
    const btns = tabButtons();
    if (!btns.some(b => b.dataset.tab === name)) name = 'overview';
    state.tab = name;
    const lower = $('demo-lower');
    if (lower) lower.dataset.tab = name;
    btns.forEach(b => {
      const on = b.dataset.tab === name;
      b.setAttribute('aria-selected', String(on));
      b.tabIndex = on ? 0 : -1;
    });
    store(TAB_KEY, name);
    if (name === 'feed' && state.snapshot) renderFeed(state.snapshot);   // seen: the tab's number clears at once
  }
  function wireTabs() {
    const btns = tabButtons();
    btns.forEach(b => b.addEventListener('click', () => setTab(b.dataset.tab)));
    $('demo-lower').querySelector('.demo-tabs').addEventListener('keydown', e => {
      const list = tabButtons();
      const i = list.indexOf(document.activeElement);
      if (i < 0) return;
      let j = null;
      if (e.key === 'ArrowRight' || e.key === 'ArrowDown') j = (i + 1) % list.length;
      else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') j = (i - 1 + list.length) % list.length;
      else if (e.key === 'Home') j = 0;
      else if (e.key === 'End') j = list.length - 1;
      if (j === null) return;
      e.preventDefault();
      list[j].focus();
      list[j].click();
    });
    setTab(stored(TAB_KEY, 'overview'));
    const first = $('demo-lower').dataset.tab;
    if (first === 'reports' || first === 'trends') tabButtons().find(b => b.dataset.tab === first).click();
  }

  function wire() {
    root.querySelectorAll('[data-mode]').forEach(b => b.addEventListener('click', () => {
      const s = state.snapshot;
      if (s && s.mode === b.dataset.mode) return;
      act('mode', { mode: b.dataset.mode });
    }));
    const srcChange = () => {
      const actual = $('demo-src-actual').checked, simulated = $('demo-src-sim').checked;
      if (!actual && !simulated) {
        say('At least one source must stay on.', true);
        syncSources(true);
        return;
      }
      sourcesPendingUntil = Date.now() + 1500;
      act('sources', { actual, simulated });
    };
    $('demo-src-actual').addEventListener('change', srcChange);
    $('demo-src-sim').addEventListener('change', srcChange);
    $('demo-noise').addEventListener('click', e => {
      const b = e.target.closest('[data-noise]');
      if (!b) return;
      const on = b.dataset.noise === 'on';
      if (state.snapshot && state.snapshot.noise === on) return;
      noisePendingUntil = Date.now() + 1500;
      setNoiseButtons(on);
      act('noise', { on }, on ? 'Noise on: positions carry simulated UWB error.' : 'Noise off: positions are exact.');
    });
    $('demo-uwb-rate').addEventListener('change', e => {
      const hz = Number(e.target.value);
      ratePendingUntil = Date.now() + 1500;
      act('uwb_rate', { hz }, 'UWB update rate: ' + hz + ' Hz' + (hz === 10 ? ' (the LEAPS kit).' : '.'));
    });
    $('demo-present').addEventListener('click', () => setPresenting(!presenting));
    document.addEventListener('keydown', e => {
      if (e.key !== 'Escape' || !presenting || !$('demo-qr-pop').hidden) return;   // Esc closes the phone-link popup first
      setPresenting(false);
    });
    document.addEventListener('fullscreenchange', () => { if (presenting && !document.fullscreenElement) setPresenting(false); });
    $('demo-sim-restart').addEventListener('click', () => act('sim_restart', {}, 'Restarting the simulator…'));
    $('demo-people').addEventListener('change', () => {
      const el = $('demo-people');
      const n = Math.round(Number(el.value));
      if (!Number.isFinite(n) || n < 1 || n > crowdCap) { say('People must be between 1 and ' + crowdCap + ' (Max people).', true); return; }
      el.value = n;
      setLevel(n, 'Crowd size set to ' + n + '.');
    });
    $('demo-levels').addEventListener('click', e => {
      const b = e.target.closest('[data-level]');
      if (!b) return;
      const l = LEVELS.find(x => x.id === b.dataset.level);
      const n = crowdLevels[l.id];
      setLevel(n, l.name + ': the room fills (or empties) to about ' + n + ' people within about a minute.', l.id);
    });
    $('demo-max-people').addEventListener('change', async () => {
      const el = $('demo-max-people');
      const asked = Math.round(Number(el.value));
      if (!Number.isFinite(asked)) { say('Max people must be a number from 10 to 300.', true); return; }
      const before = state.snapshot ? crowdCount(state.snapshot) : null;
      const r = await act('max_people', { max_people: asked });
      if (!r) return;
      el.value = r.max_people;
      applyCrowd({ max_people: r.max_people, levels: r.levels, level: r.level });
      say('Max people: ' + r.max_people + (r.max_people !== asked ? ' (kept within 10-300)' : '') + '.' +
        (r.level ? ' ' + r.level[0].toUpperCase() + r.level.slice(1) + ' is now ' + r.people + ' people.' : ''), false);
      if (before !== null && r.people !== before) { state.ramp = { from: before, to: r.people }; rampStall = null; }
    });
    $('demo-intent').addEventListener('change', e => { state.showIntent = e.target.checked; render(); });
    $('demo-clear').addEventListener('click', async () => {
      if (await act('clear_trails', {}, 'Trails cleared.')) { clearFollowedCache(); render(); }
    });
    $('demo-auto-reset').addEventListener('change', e => {
      autoPendingUntil = Date.now() + 1500;
      act('auto_reset', { on: e.target.checked });
    });
    $('demo-reset').addEventListener('click', async () => {
      const mode = state.snapshot && state.snapshot.mode === 'realtime' ? 'Real-time' : 'Simulation';
      if (!window.confirm('Reset ' + mode + '? This deletes its visits, reviews, photos and trails and restarts the crowd. The other mode is not touched.')) return;
      if (await act('reset', {}, mode + ' reset.')) {
        state.events = []; clearFollowedCache(); followPendingUntil = 0; render();
      }
    });
    $('demo-heat').addEventListener('click', e => {
      const b = e.target.closest('[data-heat]');
      if (!b) return;
      state.heatMode = b.dataset.heat;
      render();
    });
    $('demo-truth').addEventListener('change', e => { state.showTruth = e.target.checked; render(); });
    $('demo-method').addEventListener('click', e => {
      const b = e.target.closest('[data-method]');
      if (b && b.getAttribute('aria-pressed') !== 'true') sendDensity(b.dataset.method);
    });
    $('demo-threshold').addEventListener('change', () => sendDensity());
    $('demo-grid-cell').addEventListener('change', () => sendDensity());
    $('demo-alert-change').addEventListener('click', () => { setTab('density'); $('demo-threshold').focus(); });
    $('demo-ref-toggle').addEventListener('change', e => {
      showRef = !!e.target.checked;
      store('lc-density-ref', showRef ? '1' : '0');
      if (state.snapshot && state.venue) renderAlerts(state.snapshot);
    });
    $('demo-smooth').checked = state.smooth;
    $('demo-smooth').addEventListener('change', e => {
      state.smooth = e.target.checked;
      store('locus.demo.smooth', state.smooth ? '1' : '0');
      say(state.smooth ? 'Smooth display on: dots follow the fog node\'s tracker (outliers dropped, dropouts bridged up to 0.6 s).' : 'Smooth display off: raw points, exactly as received.');
      render();
    });
    $('demo-l-furniture').addEventListener('click', e => { const g = e.target.closest('[data-booth]'); if (g) showBoothCard(g.getAttribute('data-booth')); });
    $('demo-booth-card').addEventListener('click', e => { if (e.target.closest('.demo-card-close')) closeBoothCard(); });
    $('demo-booth-rows').addEventListener('click', e => { const r = e.target.closest('[data-booth-row]'); if (r) showBoothCard(r.dataset.boothRow); });
    $('demo-booth-rows').addEventListener('keydown', e => {
      const r = e.target.closest('[data-booth-row]');
      if (r && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); showBoothCard(r.dataset.boothRow); }
    });
    $('demo-visitor-this').addEventListener('click', () => openVisitor(followedSim()));
    $('demo-visitor-random').addEventListener('click', () => openVisitor(randomSim()));
    $('demo-visitor-copy').addEventListener('click', async e => {
      const tag = followedSim();
      if (!tag) return;
      await lan();
      const url = lanUrl(visitorPath(tag)) || location.origin + visitorPath(tag);
      const btn = e.currentTarget;
      let ok = false;
      try { await navigator.clipboard.writeText(url); ok = true; } catch (_) { ok = false; }
      btn.textContent = ok ? 'Copied' : 'Copy failed';
      setTimeout(() => { btn.textContent = 'Copy link'; }, 1800);
    });
    $('demo-follow').addEventListener('change', e => {
      followPendingUntil = Date.now() + 2000;
      manualFollow = e.target.value || null;
      act('follow', { tag: e.target.value || null });
    });
    wireTabs();
    $('demo-feed').addEventListener('click', e => {
      const b = e.target.closest('[data-hide]');
      if (!b) return;
      b.disabled = true;
      act('hide', { id: b.dataset.hide }, 'Hidden from the feed and the booth card.');
    });
    $('demo-feed-filter').addEventListener('click', e => {
      const b = e.target.closest('[data-feed]');
      if (!b || b.dataset.feed === feedFilter) return;
      feedFilter = b.dataset.feed;
      store(FEED_KEY, feedFilter);
      feedKey = '';
      if (state.snapshot) renderFeed(state.snapshot);
      $('demo-feed-panel').querySelector('.demo-scroll').scrollTop = 0;
    });
    $('demo-uwb-open').addEventListener('click', () => { const b = $('demo-uwb'); if (b && b.getAttribute('aria-pressed') !== 'true') b.click(); });
    wireDrag();
    wireZoom();
    wireTestTags();
    wirePhoneLink();
    fitHeight();
    window.addEventListener('resize', fitHeight);
    if (window.ResizeObserver) new ResizeObserver(fitHeight).observe(root.querySelector('.demo-bar'));
    if (window.ResizeObserver) new ResizeObserver(scalePhone).observe($('demo-phone'));
    scalePhone();
  }

  // The phone is laid out as a ~700 px tall phone and scaled to the frame (CSS: .demo-phone .ph-embedded), so a taller
  // frame shows bigger text instead of more empty space. Never below 0.85 (the content scrolls instead).
  const PHONE_DESIGN_H = 700;
  function scalePhone() {
    const f = $('demo-phone');
    if (!f || !f.clientHeight || page.hidden) return;
    const H = f.clientHeight, W = f.clientWidth;
    const pad = Math.max(10, Math.round(H * 0.016));
    const ih = H - 2 * pad, iw = W - 2 * pad;
    const s = Math.max(0.85, Math.min(2.4, ih / PHONE_DESIGN_H));
    const set = (k, v) => { if (f.style.getPropertyValue(k) !== v) f.style.setProperty(k, v); };
    set('--ph-pad', pad + 'px');
    set('--ph-fr', Math.round(pad * 3.6) + 'px');
    set('--ph-s', s.toFixed(3));
    set('--ph-iw', (iw / s).toFixed(1) + 'px');
    set('--ph-ih', (ih / s).toFixed(1) + 'px');
  }

  // side-by-side layouts: phone and monitor take the height left below the bar (the bar may wrap to two rows)
  function fitHeight() {
    const body = root.querySelector('.demo-body');
    if (!body || page.hidden) return;
    const top = body.getBoundingClientRect().top + window.scrollY;
    const h = Math.max(420, window.innerHeight - top - 16);
    body.style.setProperty('--demo-h', h + 'px');
  }

  // ------------------------------------------------------------ static map
  function buildStatic() {
    const v = state.venue;
    if (!v || !built) return;
    const W = v.room.width, D = v.room.depth;
    S = scaleFor(W, D);
    const big = S < 100, poly = v.walkable && v.walkable.outer && v.walkable.outer.length > 2;
    setBaseViewBox([-30, -42, u(W) + 60, u(D) + (big ? 110 : 84)]);
    $('demo-map').classList.toggle('is-big', big);
    // the header names the room (or the plan) on screen; its size is drawn on the map, and both are in the tooltip
    const sub = $('demo-map-sub');
    sub.textContent = (v.name || 'Classroom') + (big ? ' · scroll to zoom, drag to pan, double-click to fit' : '');
    sub.title = 'On the map: ' + (v.name || 'Classroom') + ', ' + W + ' m × ' + D + ' m' + (big ? '. Scroll to zoom, drag to pan, double-click to fit.' : '');
    const tables = new Set(v.booths.map(b => b.table.join(',')));
    const ring = pts => 'M' + pts.map(p => u(p[0]) + ' ' + u(p[1])).join('L') + 'Z';
    const outline = poly ? ring(v.walkable.outer) + (v.walkable.holes || []).map(ring).join('') : '';
    let base = '';
    if (poly) {        // a festival ground: the box around it is not walkable (grey), buildings from OpenStreetMap
      base += '<rect x="0" y="0" width="' + u(W) + '" height="' + u(D) + '" class="dm-outside"/>' +
        '<clipPath id="demo-box-clip"><rect x="0" y="0" width="' + u(W) + '" height="' + u(D) + '"/></clipPath><g clip-path="url(#demo-box-clip)">';
      for (const b of v.buildings || []) {     // only the parts inside the map's box
        base += '<path d="' + ring(b) + '" class="dm-building"><title>Building (outline © OpenStreetMap contributors)</title></path>';
      }
      base += '</g>';
      base += '<path d="' + outline + '" fill-rule="evenodd" class="dm-floor"/>';
    } else {
      base += '<rect x="0" y="0" width="' + u(W) + '" height="' + u(D) + '" class="dm-floor"/>';
    }
    const step = big ? 10 : 1;          // grid lines every metre, every 10 m on a big venue
    let grid = '';
    for (let x = step; x < W; x += step) grid += '<line x1="' + u(x) + '" y1="0" x2="' + u(x) + '" y2="' + u(D) + '" class="dm-grid"/>';
    for (let y = step; y < D; y += step) grid += '<line x1="0" y1="' + u(y) + '" x2="' + u(W) + '" y2="' + u(y) + '" class="dm-grid"/>';
    if (poly) {
      base += '<clipPath id="demo-walk-clip"><path d="' + outline + '" clip-rule="evenodd"/></clipPath><g clip-path="url(#demo-walk-clip)">' + grid + '</g>';
    } else base += grid;
    for (const b of v.booths) {
      const [x0, y0, x1, y1] = b.area;
      base += '<rect x="' + u(x0) + '" y="' + u(y0) + '" width="' + u(x1 - x0) + '" height="' + u(y1 - y0) + '" rx="' + (big ? 2 : 6) + '" class="dm-area"/>';
    }
    base += poly ? '<path d="' + outline + '" fill-rule="evenodd" class="dm-wall"/>'
      : '<rect x="0" y="0" width="' + u(W) + '" height="' + u(D) + '" class="dm-wall"/>';
    if (big) {          // a scale bar (bottom left) and the map credit (bottom right)
      const bar = W >= 100 ? 20 : 10, by = u(D) + 62;
      base += '<g class="dm-scale"><path d="M0 ' + (by - 8) + 'V' + by + 'H' + u(bar) + 'V' + (by - 8) + '" class="dm-scale-bar"/>' +
        '<text x="' + (u(bar) + 10) + '" y="' + (by + 2) + '" class="dm-axis">' + bar + ' m</text></g>';
      if (v.attribution) base += '<text x="' + u(W) + '" y="' + (by + 2) + '" text-anchor="end" class="dm-axis dm-credit">© OpenStreetMap contributors</text>';
    }
    if (window.LocusLayoutDraw) base += LocusLayoutDraw.marks(v, W, D, u, { prefix: 'dm', k: 100 / S });   // doors, barriers, closed areas, obstacles
    for (const z of v.zones || []) {    // blocks of booths (the expo): the name in the walkway above the block
      const [x0, y0, x1] = z.rect;
      base += '<text x="' + u((x0 + x1) / 2) + '" y="' + u(y0 + 1.3) + '" text-anchor="middle" dominant-baseline="middle" class="dm-zone">' +
        esc(z.name) + '</text>';
    }
    // the room's size: in a corner whose wall half holds no door label (top right, top left, bottom right, bottom left)
    const ds = window.LocusLayoutDraw ? LocusLayoutDraw.doorsOf(v, W, D) : [];
    const taken = (wall, right) => ds.some(d => d.wall === wall && (right ? d.b > W / 2 : d.a < W / 2));
    const corner = [['top', true], ['top', false], ['bottom', true], ['bottom', false]].find(([w, r]) => !taken(w, r)) || ['top', true];
    base += '<text x="' + (corner[1] ? u(W) : 0) + '" y="' + (corner[0] === 'top' ? -14 : u(D) + 30) + '" text-anchor="' +
      (corner[1] ? 'end' : 'start') + '" class="dm-axis">' + esc(W) + ' m × ' + esc(D) + ' m · ' + step + ' m grid</text>';
    $('demo-l-base').innerHTML = base;

    let fur = '';
    const elements = new Set((v.closed || []).concat(v.blocks || [], v.outside || []).map(r => r.join(',')));   // drawn with the doors (outside: grey above)
    for (const o of v.obstacles) {
      if (tables.has(o.join(',')) || elements.has(o.join(','))) continue;
      const [x0, y0, x1, y1] = o;
      // the stage: a raised platform, a solid darker block with a heavier front edge (the side facing the room)
      fur += '<g class="dm-stage-g"><title>Stage</title>' +
        '<rect x="' + u(x0) + '" y="' + u(y0) + '" width="' + u(x1 - x0) + '" height="' + u(y1 - y0) + '" rx="4" class="dm-stage"/>' +
        '<line x1="' + u(x0) + '" y1="' + u(y1) + '" x2="' + u(x1) + '" y2="' + u(y1) + '" class="dm-stage-front"/>' +
        '<text x="' + u((x0 + x1) / 2) + '" y="' + (u((y0 + y1) / 2) + 6) + '" text-anchor="middle" class="dm-stage-label">STAGE</text></g>';
    }
    for (const b of v.booths) {
      const [x0, y0, x1, y1] = b.table;
      const cx = u((x0 + x1) / 2), cy = u((y0 + y1) / 2), tall = (y1 - y0) > (x1 - x0) + 1e-6;   // a square table stays level
      const room = u(Math.max(x1 - x0, y1 - y0)) - 12;
      fur += '<g data-booth="' + esc(b.id) + '"><title>' + esc(b.name) + ' · ' + esc(b.category_label) + ' · click for its card</title>' +
        '<rect x="' + u(x0) + '" y="' + u(y0) + '" width="' + u(x1 - x0) + '" height="' + u(y1 - y0) + '" rx="5" class="dm-table"/>' +
        '<g transform="translate(' + cx + ' ' + cy + ')' + (tall ? ' rotate(-90)' : '') + '">' +
        fitText(b.name, -4, 'dm-booth', 23, room) + fitText(b.category_label, 19, 'dm-cat', 16, room) + '</g></g>';
    }
    for (const a of v.anchors || []) {
      const ax = u(a[0]), ay = u(a[1]);
      const k = S < 100 ? 0.55 : 1;      // 56 anchors round a festival ground: smaller marks
      fur += '<path d="M' + ax + ' ' + (ay - 11 * k) + 'L' + (ax + 10 * k) + ' ' + (ay + 7 * k) + 'L' + (ax - 10 * k) + ' ' + (ay + 7 * k) + 'Z" class="dm-anchor"><title>UWB anchor</title></path>';
    }
    $('demo-l-furniture').innerHTML = fur;
    labelsFitted = false;
  }

  // a label that is squeezed (never overflows its table) when the estimated width is too long
  // a name like "C41 · Robotics Lab" (the expo's numbered booths) keeps only "C41" when the whole name would be tiny
  function fitText(text, y, cls, size, room) {
    const i = String(text).indexOf(' · ');
    const short = i > 0 ? ' data-short="' + esc(String(text).slice(0, i)) + '"' : '';
    return '<text y="' + y + '" text-anchor="middle" class="' + cls + '" data-room="' + Math.round(room) + '"' + short + '>' + esc(text) + '</text>';
  }
  // squeeze a label only when its measured width is wider than its table (needs the page to be visible)
  let labelsFitted = false;
  function fitLabels() {
    if (labelsFitted || page.hidden) return;
    const texts = $('demo-l-furniture').querySelectorAll('text[data-room]');   // font-size is in SVG user units
    if (!texts.length) return;
    for (const t of texts) {
      let w = t.getComputedTextLength();
      if (!w) return;                       // not laid out yet: try again on the next frame
      const room = Number(t.getAttribute('data-room'));
      if (w > 2 * room && t.dataset.short) {   // under half size: the booth number alone, readable
        t.textContent = t.dataset.short;
        w = t.getComputedTextLength();
      }
      if (w > room) {                       // shrink the font (squeezing glyphs looks broken in rotated text)
        const size = parseFloat(getComputedStyle(t).fontSize) || 20;
        t.style.fontSize = (size * room / w).toFixed(1) + 'px';
      }
    }
    labelsFitted = true;
  }

  // ------------------------------------------------------------ render
  const boothName = id => {
    const b = state.venue && state.venue.booths.find(x => x.id === id);
    return b ? b.name : String(id ?? '');
  };
  let sourcesPendingUntil = 0, autoPendingUntil = 0, noisePendingUntil = 0, densityPendingUntil = 0, ratePendingUntil = 0;

  // ------------------------------------------------------------ crowd density: method, alert level, outlines
  const fmtNum = v => String(Math.round(v * 100) / 100);
  const methodLabel = id => {
    const d = state.snapshot && state.snapshot.density;
    const m = d && (d.methods || []).find(x => x.id === id);
    return m ? m.label : String(id);
  };
  const glossary = label => (window.LocusHelp && window.LocusHelp.GLOSSARY[label]) || '';
  const methodSentence = label => label === 'Grid' ? 'Counts people in each square of the floor (Grid cell, 1 m by default) per m² of free floor.' : glossary(label);
  const setPressed = (b, on) => { const v = String(on); if (b.getAttribute('aria-pressed') !== v) b.setAttribute('aria-pressed', v); };
  const pressMethod = id => $('demo-method').querySelectorAll('[data-method]').forEach(b => setPressed(b, b.dataset.method === id));
  const currentMethod = () => { const b = $('demo-method').querySelector('[aria-pressed=true]'); return b ? b.dataset.method : 'grid'; };
  function restoreDensity() {
    const d = state.snapshot && state.snapshot.density;
    if (!d) return;
    pressMethod(d.method);
    $('demo-threshold').value = fmtNum(d.threshold);
    if (fin(d.cell_m)) $('demo-grid-cell').value = fmtNum(d.cell_m);
  }
  async function sendDensity(picked) {
    const method = picked || currentMethod();
    pressMethod(method);
    const raw = String($('demo-threshold').value).trim();
    const threshold = Number(raw);
    if (!raw || !Number.isFinite(threshold) || threshold < 1 || threshold > 6) {
      say('Alert at must be a number from 1 to 6.', true);
      restoreDensity();
      return;
    }
    const cell = Number($('demo-grid-cell').value) || 1;
    densityPendingUntil = Date.now() + 1500;
    const res = await act('density', { method, threshold, cell },
      'Density method: ' + methodLabel(method) + (method === 'grid' ? ' (' + fmtNum(cell) + ' m cells)' : '') + '. Alerts at ' + fmtNum(threshold) + ' /m².');
    if (!res) { densityPendingUntil = 0; restoreDensity(); }
  }
  let methodOptsKey = '', methodDescKey = '';
  function syncDensity(s) {
    const d = s.density;
    if (!d) return;
    const sel = $('demo-method'), thr = $('demo-threshold');
    // the glossary (ui-help.js) loads after this file: describe the methods again once it is there
    const help = window.LocusHelp ? '' : '?';
    const k = (d.methods || []).map(m => m.id + ':' + m.label).join(',') + help;
    if (k !== methodOptsKey) {
      methodOptsKey = k;
      sel.innerHTML = '<span class="demo-label">Density</span>' + (d.methods || []).map(m => '<button type="button" data-method="' + esc(m.id) + '" aria-pressed="false" title="' +
        esc(m.label + ': ' + methodSentence(m.label)) + '">' + esc(m.label) + '</button>').join('');
      pressMethod(d.method);
    }
    const cellSel = $('demo-grid-cell');
    if (Date.now() >= densityPendingUntil) {
      pressMethod(d.method);
      if (document.activeElement !== thr) thr.value = fmtNum(d.threshold);
      if (fin(d.cell_m) && document.activeElement !== cellSel) cellSel.value = fmtNum(d.cell_m);
    }
    const cellTxt = d.method === 'grid' && fin(d.cell_m) ? ', ' + fmtNum(d.cell_m) + ' m cells' : '';
    const lvl = 'Alerts at ' + fmtNum(d.threshold) + ' /m² · ' + methodLabel(d.method) + cellTxt;
    if ($('demo-alert-level').textContent !== lvl) $('demo-alert-level').textContent = lvl;
    const leg = $('demo-legend-density').querySelector('span'), legTxt = 'Density: ' + methodLabel(d.method) + cellTxt;
    if (leg.textContent !== legTxt) leg.textContent = legTxt;
    const label = methodLabel(d.method);
    if (label + help !== methodDescKey) {
      methodDescKey = label + help;
      const g = glossary(label);
      $('demo-method-desc').innerHTML = label === 'Grid'
        ? '<strong>Grid</strong>: ' + esc(GRID_DESC)
        : '<strong><abbr class="term" title="' + esc(g) + '">' + esc(label) + '</abbr></strong>: ' + esc(g);
      // the Density tab: what the chosen method does, in one or two lines
      $('demo-method-note').innerHTML = '<strong>' + esc(label) + '</strong> · ' + esc(label === 'Grid' ? GRID_DESC.charAt(0).toUpperCase() + GRID_DESC.slice(1) : methodSentence(label));
    }
    const ul = $('demo-alerts');
    const alerts = d.alerts || [];
    ul.innerHTML = alerts.length
      ? alerts.map(a => '<li class="is-alert">Crowded near <strong>' + esc(boothName(a.booth_id)) + '</strong> · ' + (a.people | 0) + ' people · ' + (fin(a.density) ? a.density.toFixed(1) : '—') + ' /m²' +
          '<span class="demo-staff">' + staffLine(a) + '</span></li>').join('')
      : '<li class="demo-empty">No crowded spots. A spot alerts after 1\u00a0s at or above ' + esc(fmtNum(d.threshold)) + '\u00a0/m² (Alert at).</li>';
    const badge = $('demo-safety-badge');            // the Safety card's status, readable at a glance
    const badgeText = alerts.length ? alerts.length + (alerts.length === 1 ? ' crowded spot' : ' crowded spots') : 'All clear';
    if (badge && badge.textContent !== badgeText) {
      badge.textContent = badgeText;
      badge.className = 'ov-badge ' + (alerts.length ? 'is-bad' : 'is-ok');
      badge.hidden = false;
    }
    renderAccuracy(s);
  }
  // The reference (Simulation only): people in the 1 m² around each true position, crowded for 2 s. The organizer can
  // draw it on the map and compare it with the method's alerts in the Density tab.
  let showRef = stored('lc-density-ref', '0') === '1';
  const pct = v => fin(v) ? Math.round(v * 100) + ' %' : '—';
  const dens = v => fin(v) ? v.toFixed(1) + ' /m²' : '—';
  let accKey = '';
  function renderAccuracy(s) {
    const d = s.density || {};
    const a = d.accuracy;
    let html;
    if (s.mode !== 'simulation') {
      html = '<p class="ov-empty">Accuracy can\'t be measured in Real-time: there are no true positions to compare with, only the tags\' readings. Use the Simulation to see how well a method agrees with the truth.</p>';
    } else if (!a) {
      html = '<p class="ov-empty">Waiting for the first frames…</p>';
    } else {
      // two tiles (agreement lately and since the start), then the method beside the reference, right now
      const row = (name, m) => '<tr><th scope="row">' + name + '</th><td>' + dens(m.max_density) + '</td><td>' +
        (m.alerting ? '<span class="demo-acc-on">Crowded</span>' : '<span class="demo-acc-off">No</span>') + '</td></tr>';
      const win = Math.round((a.window_s || 120) / 60);
      const none = a.f1_total === null || a.f1_total === undefined;
      const F1_TIP = 'Time-F1: how much of the alert time is near real crowding (precision) and how much of the real crowding has an alert nearby (recall), within 1.5 m, frame by frame. 100 % = the method alerts exactly when and where the reference does.';
      html = '<span class="ov-sublabel ov-sublabel-top">Agreement (time-F1)</span>' +
        '<div class="ov-stats ov-stats-2 demo-acc-f1" title="' + esc(F1_TIP) + '">' +
          '<div class="ov-stat"><span class="ov-k">Last ' + win + ' min</span><span class="ov-v" id="demo-acc-win">' + pct(a.f1_window) + '</span><span class="ov-d">' + (none ? 'no crowding yet' : 'with the reference') + '</span></div>' +
          '<div class="ov-stat"><span class="ov-k">Since the start</span><span class="ov-v" id="demo-acc-total">' + pct(a.f1_total) + '</span><span class="ov-d">' + (none ? 'no crowding yet' : 'with the reference') + '</span></div></div>' +
        '<span class="ov-sublabel">Right now</span>' +
        '<table class="demo-acc-table"><thead><tr><th scope="col"><span class="dn-vh">Source</span></th><th scope="col">Max density</th><th scope="col">Alerting</th></tr></thead><tbody>' +
        row('Reference', a.reference) + row(esc(methodLabel(d.method)), a.method) + '</tbody></table>' +
        '<p class="ov-note demo-acc-note">Reference: people in the 1 m² around each person, from the true positions; a crowded spot counts after 2 s at or above Alert at.</p>';
    }
    if (html !== accKey) { accKey = html; $('demo-accuracy').innerHTML = html; }
    const box = $('demo-ref-toggle');
    box.disabled = s.mode !== 'simulation';
    box.checked = showRef;
  }
  function outlineSvg(cls, pts, label, title) {
    const top = Math.min(...pts.map(p => p[1]));
    const cx = pts.reduce((acc, p) => acc + p[0], 0) / pts.length;
    return '<g class="' + cls + '"><title>' + esc(title) + '</title><polygon points="' + pts.map(p => u(p[0]) + ',' + u(p[1])).join(' ') + '"/>' +
      (label ? '<text class="' + cls + '-label" x="' + u(cx) + '" y="' + (u(top) - 6) + '" text-anchor="middle">' + esc(label) + '</text>' : '') + '</g>';
  }
  function renderAlerts(s) {
    const d = s.density;
    let out = '';
    const alertIds = new Set(((d && d.alerts) || []).map(a => a.x + ',' + a.y));
    if (d && (d.method === 'dbscan' || d.method === 'combined')) {           // every DBSCAN cluster, thin, with its density
      for (const c of d.clusters || []) {
        const pts = (c.outline || []).filter(p => fin(p[0]) && fin(p[1]));
        if (pts.length < 3 || alertIds.has(c.x + ',' + c.y)) continue;
        out += outlineSvg('dm-cluster', pts, dens(c.density), 'DBSCAN cluster: ' + (c.people | 0) + ' people · ' + dens(c.density));
      }
    }
    if (showRef && s.mode === 'simulation' && d && d.accuracy) {
      for (const r of d.accuracy.reference.hotspots || []) {
        const pts = (r.outline || []).filter(p => fin(p[0]) && fin(p[1]));
        if (pts.length < 3) continue;
        out += outlineSvg('dm-ref', pts, '', 'Reference: crowded by the true positions · ' + (r.people | 0) + ' people · ' + dens(r.density));
      }
    }
    for (const a of (d && d.alerts) || []) {
      const pts = (a.outline || []).filter(p => fin(p[0]) && fin(p[1]));
      if (pts.length < 3) continue;
      const top = Math.min(...pts.map(p => p[1]));
      const cx = pts.reduce((acc, p) => acc + p[0], 0) / pts.length;
      const label = (a.people | 0) + ' people · ' + (fin(a.density) ? a.density.toFixed(1) : '—') + ' /m²';
      out += '<g class="dm-alert" data-alert="' + esc(a.id) + '"><title>Crowded near ' + esc(boothName(a.booth_id)) + ': ' + esc(label) + '</title>' +
        '<polygon points="' + pts.map(p => u(p[0]) + ',' + u(p[1])).join(' ') + '"/>' +
        '<text class="dm-alert-label" x="' + u(cx) + '" y="' + (u(top) - 8) + '" text-anchor="middle">' + esc(label) + '</text></g>';
    }
    setHtml($('demo-l-alerts'), out);
  }
  function setNoiseButtons(on) {
    $('demo-noise').querySelectorAll('[data-noise]').forEach(b => b.setAttribute('aria-pressed', String((b.dataset.noise === 'on') === on)));
  }

  // Presentation: hide the dashboard's sidebar and top bar (html.demo-presenting), go full screen if the browser lets us.
  let presenting = false;
  function setPresenting(on) {
    on = !!on;
    if (on === presenting) return;
    presenting = on;
    document.documentElement.classList.toggle('demo-presenting', on);
    const btn = $('demo-present');
    if (btn) { btn.setAttribute('aria-pressed', String(on)); $('demo-present-text').textContent = on ? 'Exit presentation' : 'Presentation'; }
    try {
      if (on && document.documentElement.requestFullscreen) {
        const p = document.documentElement.requestFullscreen();
        if (p && p.catch) p.catch(() => {});
      } else if (!on && document.fullscreenElement && document.exitFullscreen) {
        const p = document.exitFullscreen();
        if (p && p.catch) p.catch(() => {});
      }
    } catch (_) { /* full screen is optional */ }
    requestAnimationFrame(() => { fitHeight(); window.dispatchEvent(new Event('resize')); });
  }

  function syncSources(force) {
    const s = state.snapshot;
    if (!s) return;
    if (!force && Date.now() < sourcesPendingUntil) return;
    $('demo-src-actual').checked = !!s.sources.actual;
    $('demo-src-sim').checked = !!s.sources.simulated;
  }

  function renderConnection() {
    if (!built) return;
    const c = $('demo-conn');
    c.textContent = state.connected ? 'Live' : (started ? 'Disconnected' : 'Connecting…');
    c.classList.toggle('is-live', state.connected);
    c.classList.toggle('is-down', !state.connected);
    $('demo-offline').hidden = state.connected;
  }

  function render() {
    const s = state.snapshot;
    if (!built || !s) return;
    renderConnection();
    renderBar(s);
    lastRenderMode = s.mode;
    renderMap(s);
    fitLabels();
    renderBooths(s);
    renderFeed(s);
    renderPhoneLink();
  }

  function renderSourceList(st) {
    const ul = $('demo-srclist-rows');
    const rows = st.length ? st.map(x => {
      const li = document.createElement('li');
      li.className = x.used ? 'is-used' : 'is-unused';
      const name = document.createElement('span');
      name.className = 'demo-src-name';
      name.textContent = String(x.source);
      const meta = document.createElement('span');
      meta.className = 'demo-src-meta';
      meta.textContent = x.kind + ' · ' + (fin(x.last_age) ? x.last_age.toFixed(1) + ' s ago' : '—');
      const use = document.createElement('span');
      use.className = 'demo-src-use';
      use.textContent = x.used ? 'used' : 'not used';
      li.append(name, meta, use);
      return li;
    }) : [Object.assign(document.createElement('li'), { className: 'is-empty', textContent: 'Nothing is sending positions. Turn on the simulated crowd or add a test tag.' })];
    ul.replaceChildren(...rows);
  }

  function renderBar(s) {
    const rt = s.mode === 'realtime';
    $('demo-mode-sim').setAttribute('aria-pressed', String(!rt));
    $('demo-mode-rt').setAttribute('aria-pressed', String(rt));
    $('demo-sources').hidden = !rt;
    syncSources(false);
    if (Date.now() >= noisePendingUntil) setNoiseButtons(s.noise !== false);
    const rate = $('demo-uwb-rate');
    if (Date.now() >= ratePendingUntil && fin(s.uwb_rate) && document.activeElement !== rate) rate.value = String(s.uwb_rate);
    rate.disabled = s.noise === false;
    syncDensity(s);
    if (Date.now() >= autoPendingUntil) $('demo-auto-reset').checked = !!s.auto_reset;

    const st = Array.isArray(s.sources_status) ? s.sources_status : [];
    const live = st.filter(x => x.used && fin(x.last_age) && x.last_age <= 1.0);
    const unused = st.filter(x => !x.used);
    const chip = $('demo-src-status');
    chip.textContent = (live.length ? live.length + (live.length === 1 ? ' source live' : ' sources live') : 'No source live') +
      (unused.length ? ' · ' + unused.length + ' unused' : '');
    chip.className = 'demo-chip ' + (live.length ? 'is-ok' : 'is-idle');
    chip.title = st.length ? (unused.length ? unused.length + ' not used in ' + (rt ? 'Real-time' : 'Simulation') + '\n' : '') + st.map(x => x.source + ' (' + x.kind + ') · ' + (fin(x.last_age) ? x.last_age.toFixed(1) + ' s ago' : '—') + (x.used ? '' : ' · not used')).join('\n') : 'Nothing is sending positions.';

    renderSourceList(st);
    renderTestUi(s);

    const sim = s.sim || {};
    const simChip = $('demo-sim-chip');
    const reason = sim.reason ? ': ' + sim.reason : '';
    if (sim.status === 'running') {
      simChip.textContent = 'Simulator running' + (fin(sim.people) ? ' · ' + sim.people + ' people' : '');
      simChip.className = 'demo-chip is-ok';
    } else if (sim.status === 'missing') {
      simChip.textContent = 'Simulator missing' + reason;
      simChip.className = 'demo-chip is-warn';
    } else {
      simChip.textContent = 'Simulator stopped' + reason;
      simChip.className = 'demo-chip is-idle';
    }
    simChip.title = sim.status === 'running' ? 'Simulator running' + (fin(sim.people) ? ', ' + sim.people + ' people' : '') : simChip.textContent;
    const people = $('demo-people');
    if (document.activeElement !== people && fin(sim.people) && sim.people >= 1) people.value = sim.people;
    people.disabled = rt && !s.sources.simulated;
    applyCrowd(s.crowd);
    $('demo-max-people').disabled = people.disabled;
    const target = fin(sim.people) ? sim.people : null;
    const picked = s.crowd && s.crowd.level;
    const lk = target + '|' + picked + '|' + people.disabled;
    if (lk !== levelKey) {     // only touch the DOM when it changes (the bar renders 20 times a second)
      levelKey = lk;
      $('demo-levels').querySelectorAll('[data-level]').forEach(b => {
        b.setAttribute('aria-pressed', String(picked ? b.dataset.level === picked : crowdLevels[b.dataset.level] === target));
        b.disabled = people.disabled;
      });
    }
    const note = $('demo-rate-note');
    const slow = sim.status === 'running' && fin(s.sim_rate) && s.sim_rate < 15;
    const noteText = slow ? 'Your machine is running behind at ' + crowdCount(s) + ' people — updates slowed to ' + Math.round(s.sim_rate) + ' Hz' : '';
    if (note.textContent !== noteText) { note.textContent = noteText; note.hidden = !slow; }
    renderRamp(s);
  }

  // Crowd level: the simulator moves towards the new target gradually; show "Filling up… 34 → 60" until it is there.
  let levelKey = '', rampKey = '', intentKey = '';
  function crowdCount(s) {
    const truth = s.truth || [];
    return truth.length ? truth.length : (s.tags || []).filter(t => t.kind === 'simulated').length;
  }
  async function setLevel(n, okText, level) {
    const from = state.snapshot ? crowdCount(state.snapshot) : null;
    try { await (level ? control('level', { level }) : control('people', { n })); } catch (e) { say(e.message, true); return; }
    say(okText, false);
    state.ramp = { from, to: n };
    rampStall = null;
    if (state.snapshot) renderRamp(state.snapshot);
  }
  // Max people and the level counts (snapshot.crowd or a control reply): chip labels, input limits.
  function applyCrowd(c) {
    if (!c || !fin(c.max_people)) return;
    const key = c.max_people + '|' + c.level;
    if (key === crowdKey) return;
    crowdKey = key;
    crowdCap = c.max_people;
    crowdLevels = c.levels || levelCounts(crowdCap);
    const max = $('demo-max-people');
    if (document.activeElement !== max) max.value = crowdCap;
    $('demo-people').max = crowdCap;
    $('demo-levels').querySelectorAll('[data-level]').forEach(b => {
      const l = LEVELS.find(x => x.id === b.dataset.level);
      b.innerHTML = l.name + ' <span class="lv-n">' + crowdLevels[l.id] + '</span>';
      b.title = 'About ' + crowdLevels[l.id] + ' people (' + Math.round(l.share * 100) + ' % of Max people ' + crowdCap + ')';
    });
    levelKey = '';
  }
  // "Filling up… 34 → 60" until the room is there; if it has not grown for STALL_S the room is full (the doorway
  // jams before the target in a small room): say so instead of promising more.
  const STALL_S = 20;
  let rampStall = null, crowdKey = '';
  function renderRamp(s) {
    const el = $('demo-level-status');
    const r = state.ramp, now = crowdCount(s);
    if (r && (Math.abs(now - r.to) <= 1 || (r.from !== null && (r.to - r.from) * (r.to - now) < 0))) state.ramp = null;
    let text = '', stalled = false;
    if (state.ramp) {
      const t = Date.now() / 1000;
      if (!rampStall || now > rampStall.best) rampStall = { best: now, since: t };
      stalled = now < r.to && t - rampStall.since >= STALL_S;
      text = stalled ? 'Room full at ' + now + ' (asked ' + r.to + ')' : (now < r.to ? 'Filling up… ' : 'Emptying… ') + now + ' → ' + r.to;
    }
    if (text === rampKey) return;
    rampKey = text;
    el.hidden = !text;
    el.textContent = text;
    el.title = stalled ? 'No more people have fitted in for ' + STALL_S + ' s: the doorway is jammed. The simulator keeps letting people in as others leave.'
      : 'People in the room now → the crowd level you picked. It changes gradually.';
  }

  function heldPos(tag) {     // where the presenter holds (or just dropped) a dragged tag
    if (drag && drag.tag === tag && drag.moved) return [drag.x, drag.y];
    if (dropped && dropped.tag === tag && Date.now() < dropped.until) return [dropped.x, dropped.y];
    return null;
  }
  function tagPos(t) {
    const held = heldPos(t.tag);
    if (held) { if (motion) motion.hold(t.tag, held[0], held[1], nowS()); return held; }
    if (!fin(t.x) || !fin(t.y)) return null;
    return (motion && motion.pos(t.tag, nowS())) || [t.x, t.y];
  }

  // Every animation frame: move each dot (and the true-position marks) to where it is drawn now, and end the trail at it.
  let animating = false;
  const setT = (g, p) => {
    const t = 'translate(' + u(p[0]) + ' ' + u(p[1]) + ')' + sc();
    if (g.__t !== t) { g.__t = t; g.setAttribute('transform', t); }
  };
  // Load governor: a dot update costs layout and paint of the whole map. Measure how long the page took to come back
  // after the last one (the next frame's time) and leave about twice that before the next, so a slow computer keeps
  // answering clicks and scrolling at a steady frame rate while the dots move a little less often.
  let lastUpdateTs = 0, updateCost = 16.7, afterUpdate = false;
  function animate(ts) {
    requestAnimationFrame(animate);
    if (afterUpdate) { updateCost = updateCost * 0.7 + Math.min(400, ts - lastUpdateTs) * 0.3; afterUpdate = false; }
    if (document.hidden || page.hidden || !built || !motion || !state.snapshot) return;
    // With a big crowd every move re-lays-out and repaints the map: draw the dots at ~30 per second (positions come
    // from the clock, so the motion stays smooth) and keep the main thread free for the rest of the page.
    if (tagEls.size > 30 && ts - lastUpdateTs < Math.min(300, 2.2 * updateCost)) return;
    lastUpdateTs = ts; afterUpdate = true;
    const now = nowS();
    for (const g of $('demo-l-tags').children) {
      const tag = g.getAttribute('data-tag');
      if (heldPos(tag)) continue;
      const p = motion.pos(tag, now);
      if (p) setT(g, p);
    }
    for (const g of $('demo-l-truth').children) {
      const p = truthMotion.pos(g.getAttribute('data-truth'), now);
      if (p) setT(g, p);
    }
    const tail = $('demo-path-tail');
    if (tail) {
      const tag = tail.getAttribute('data-tag');
      const p = heldPos(tag) || motion.pos(tag, now);
      const x0 = Number(tail.getAttribute('data-x')), y0 = Number(tail.getAttribute('data-y'));
      tail.setAttribute('d', p ? 'M' + x0 + ' ' + y0 + 'L' + u(p[0]) + ' ' + u(p[1]) : '');
    }
  }
  function startAnimation() {
    if (animating) return;
    animating = true;
    requestAnimationFrame(animate);
  }

  // Keep one SVG element per key under `layer`: create new ones, drop the gone ones, call fill(key, el, isNew) for each.
  const tagEls = new Map(), truthEls = new Map(), rawEls = new Map();
  function syncKeyed(layer, store, keys, fill, tagName) {
    const want = new Set(keys);
    for (const [k, el] of store) if (!want.has(k)) { el.remove(); store.delete(k); }
    for (const k of keys) {
      let el = store.get(k), isNew = false;
      if (!el) { el = document.createElementNS('http://www.w3.org/2000/svg', tagName || 'g'); store.set(k, el); layer.appendChild(el); isNew = true; }
      fill(k, el, isNew);
    }
  }

  function renderMap(s) {
    const v = state.venue;
    M = markerScale();
    const tags = s.tags;
    const followTag = s.follow;
    const single = tags.length <= 1;

    root.querySelectorAll('[data-heat]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.heat === state.heatMode)));
    $('demo-truth').checked = state.showTruth;

    renderFollowSelect(tags, followTag);
    if (!v) return;

    // booth highlights and people counts
    const bs = new Map((s.booths || []).map(b => [b.id, b]));
    let hl = '', counts = '';
    for (const b of v.booths) {
      const n = (bs.get(b.id) || {}).people || 0;
      if (!n) continue;
      const [x0, y0, x1, y1] = b.area;
      hl += '<rect x="' + u(x0) + '" y="' + u(y0) + '" width="' + u(x1 - x0) + '" height="' + u(y1 - y0) + '" rx="6" class="dm-area-on"/>';
      counts += '<g transform="translate(' + (M >= 1 ? (u(x0) + 19) + ' ' + (u(y0) + 19) : u(x0) + ' ' + u(y0)) + ')' + (M < 1 ? sc() : '') + '"><circle r="15" class="dm-count"/><text y="5" text-anchor="middle" class="dm-count-text">' + n + '</text><title>' + esc(b.name) + ': ' + n + ' at the booth now</title></g>';
    }
    setHtml($('demo-l-booths'), hl);
    setHtml($('demo-l-counts'), counts);

    // heatmap, then the crowding alert outlines (shown in every heatmap mode: they are a safety signal)
    renderHeat(s);
    renderAlerts(s);

    // followed trail on top: a polyline through the recorded points (2 a second), broken at gaps; Smooth display
    // draws the fog node's tracked estimate (when it sends one) with each point averaged with its neighbours. The
    // tail joins the last point to the dot while the person has a fix.
    const ps = state.followed.pathSmooth;
    const path = state.smooth && ps && ps.length > 1 ? ps : state.followed.path;
    let pathSvg = '';
    if (followTag && path && path.length > 1 && (state.heatMode === 'followed' || (state.heatMode === 'crowd' && single)) && Motion) {
      const tp = Motion.trailPath(path, { smooth: state.smooth, toUnits: u });
      pathSvg = '<path d="' + tp.d + '" class="dm-path"/>';
      const end = tp.end, ft = tags.find(t => t.tag === followTag);
      if (end && ft && fin(ft.x)) pathSvg += '<path id="demo-path-tail" class="dm-path" d="" data-tag="' + esc(followTag) + '" data-x="' + u(end[0]) + '" data-y="' + u(end[1]) + '"/>';
    }
    if (heatKind() === 'trails' && state.trails && !single) {      // Crowd: everybody's recent path, one line each
      const line = l => { let d = 'M' + u(l[0]) + ' ' + u(l[1]); for (let i = 2; i < l.length; i += 2) d += 'L' + u(l[i]) + ' ' + u(l[i + 1]); return d; };
      pathSvg = Object.values(state.trails.lines).map(ls => '<path class="dm-trail" d="' + ls.map(line).join('') + '"/>').join('');
    }
    setHtml($('demo-l-path'), pathSvg);

    // truth overlay: one element per person, kept between frames (animate() moves them)
    const truthLayer = $('demo-l-truth');
    const truthNow = state.showTruth ? (s.truth || []).filter(t => fin(t.x) && fin(t.y)) : [];
    const truthByTag = new Map(truthNow.map(t => [t.tag, t]));
    syncKeyed(truthLayer, truthEls, truthNow.map(t => t.tag), (tag, g, isNew) => {
      if (!isNew) return;
      const t = truthByTag.get(tag);
      const p = (truthMotion && truthMotion.pos(tag, nowS())) || [t.x, t.y];
      g.setAttribute('data-truth', tag);
      g.setAttribute('transform', 'translate(' + u(p[0]) + ' ' + u(p[1]) + ')' + sc());
      g.innerHTML = '<path d="M-7 -7L7 7M7 -7L-7 7" class="dm-truth"/>';
    });

    // intentions of the simulated people (from the simulator's truth), shown as a coloured ring
    const intentOf = new Map();
    for (const t of s.truth || []) if (t.intent && INTENTS[t.intent]) intentOf.set(t.tag, t.intent);
    renderIntentLegend(intentOf);

    // tags (followed one last, so it is on top): one <g> per person, kept between frames. Only a new person gets a
    // position here (animate() moves them every frame); the markup is rebuilt only when what it shows changes.
    const ordered = tags.slice().sort((a, b) => (a.tag === followTag) - (b.tag === followTag));
    const noFix = [];
    const showRaw = s.noise !== false && !!motion;
    const seenTags = [], rawNow = [];
    for (const t of ordered) {
      if (showRaw && fin(t.x) && fin(t.y) && !heldPos(t.tag)) rawNow.push(t);
      const p = tagPos(t);
      if (!p) { noFix.push(t); continue; }
      const isF = t.tag === followTag;
      const isT = isTestOwned(t.tag);
      const cls = 'dm-tag ' + (t.kind === 'simulated' ? 'is-sim' : 'is-actual') + (isF ? ' is-followed' : '') + (isT ? ' is-test' : '');
      const intent = t.kind === 'simulated' ? intentOf.get(t.tag) : null;
      const label = esc(t.tag) + ' · ' + (t.kind === 'simulated' ? 'simulated' : 'actual') + (intent ? ' · ' + esc(INTENTS[intent].name) : '') + (t.booth ? ' · at ' + esc(boothName(t.booth)) : '') + (isT ? ' · test tag (drag, or arrow keys)' : isF ? ' · followed (drag to move)' : ' · click to follow');
      const inner = '<title>' + label + '</title>' +
        '<circle r="' + (isF ? 32 : 24) + '" class="dm-hit"/>' +
        (isF ? '<circle r="25" class="dm-ring"/>' : '') +
        (intent && state.showIntent ? '<circle r="17" class="dm-intent is-' + intent + '"/>' : '') +
        '<circle r="12" class="dm-dot"/>' +
        (isF ? '<text y="-34" text-anchor="middle" class="dm-tag-label">' + esc(t.tag) + '</text>' : '');
      seenTags.push([t.tag, cls, inner, p, isF]);
    }
    const seenByTag = new Map(seenTags.map(r => [r[0], r]));
    syncKeyed($('demo-l-tags'), tagEls, seenTags.map(x => x[0]), (tag, g, isNew) => {
      const x = seenByTag.get(tag);
      if (isNew) {
        g.setAttribute('data-tag', tag);
        g.setAttribute('transform', 'translate(' + u(x[3][0]) + ' ' + u(x[3][1]) + ')' + sc());
      }
      if (g.__cls !== x[1]) { g.__cls = x[1]; g.setAttribute('class', x[1]); }
      if (g.__inner !== x[2]) {
        g.__inner = x[2];
        g.innerHTML = x[2];
        if (x[4] && g.nextSibling) g.parentNode.appendChild(g);     // the followed one goes on top
      }
    });
    const rawLayer = $('demo-l-raw');
    const rawByTag = new Map(rawNow.map(t => [t.tag, t]));
    syncKeyed(rawLayer, rawEls, rawNow.map(t => t.tag), (tag, c, isNew) => {
      if (isNew) c.setAttribute('class', 'dm-raw');
      const rr = String(Math.round(4 * M * 100) / 100);
      if (c.__r !== rr) { c.__r = rr; c.setAttribute('r', rr); }
      const t = rawByTag.get(tag);
      const cx = String(u(t.x)), cy = String(u(t.y));
      if (c.__cx !== cx) { c.__cx = cx; c.setAttribute('cx', cx); }
      if (c.__cy !== cy) { c.__cy = cy; c.setAttribute('cy', cy); }
    }, 'circle');
    renderTestTrue();

    // side panel
    const ft = tags.find(t => t.tag === followTag);
    const fEl = $('demo-followed');
    const person = (tag, sub, gone) => '<span class="ov-person' + (gone ? ' is-gone' : '') + '"><i class="ov-avatar" aria-hidden="true"></i>' +
      '<span class="ov-person-txt"><strong>' + esc(tag) + '</strong><span class="ov-sub">' + sub + '</span></span></span>';
    if (!followTag) setHtml(fEl, '<span class="ov-empty">Nobody yet. Click a person on the map, or pick one above.</span>');
    else if (!ft) setHtml(fEl, person(followTag, 'Not seen right now', true));
    else {
      setHtml(fEl, person(ft.tag, (ft.kind === 'simulated' ? 'Simulated person' : 'Actual tag') + ' · <b>' +
        (tagPos(ft) ? (ft.booth ? 'At ' + esc(boothName(ft.booth)) : 'Walking') : 'No fix') + '</b>'));
    }
    renderVisitorButtons();
    $('demo-nofix-block').hidden = !noFix.length;
    setHtml($('demo-nofix'), noFix.map(t => '<span class="demo-nofix-item">' + esc(t.tag) + ' <small>no fix · ' + (fin(t.age) ? t.age.toFixed(1) + ' s' : '—') + '</small></span>').join(''));

    const key = $('demo-heat-key');
    const hk = heatKind();
    if (hk === 'followed' || hk === 'trails') setHtml(key, '<span class="ov-sublabel">Heatmap · ' + (hk === 'trails' ? 'everybody\'s trails' : 'followed person') + '</span><span class="demo-ramp is-follow"></span><span class="demo-ramp-label"><span>' + (hk === 'trails' ? 'few passed' : 'brief') + '</span><span>' + (hk === 'trails' ? 'busy' : 'long stay') + '</span></span>');
    else if (hk === 'density') setHtml(key, '<span class="ov-sublabel">Heatmap · crowd density now</span><span class="demo-ramp is-crowd"></span><span class="demo-ramp-label"><span>few</span><span>crowded</span></span>');
    else setHtml(key, '');
  }

  function renderIntentLegend(intentOf) {
    const el = $('demo-intents');
    const n = {};
    for (const k of intentOf.values()) n[k] = (n[k] || 0) + 1;
    const key = state.showIntent + JSON.stringify(n);
    if (key === intentKey) return;   // only touch the DOM when the counts change
    intentKey = key;
    $('demo-intent').checked = state.showIntent;
    const wrap = $('demo-intents-wrap');
    if (!state.showIntent || !intentOf.size) { el.hidden = true; el.innerHTML = ''; if (wrap) wrap.hidden = true; return; }
    el.hidden = false;
    if (wrap) wrap.hidden = false;
    el.innerHTML = Object.keys(INTENTS).map(k => '<li title="' + esc(INTENTS[k].tip) + '"><i class="lg-intent is-' + k + '"></i>' +
      '<span>' + esc(INTENTS[k].name) + '</span> <span class="ov-count">' + (n[k] || 0) + '</span></li>').join('');
  }

  // The heat grid is painted into a tiny canvas (one pixel per cell), smoothed up once and shown as ONE <image>: no
  // hundreds of <rect>s under a map-wide SVG blur. Repainted at most 4 times a second.
  let heatKey = '', heatAt = 0, heatCanvas = null, heatBig = null;
  const HEAT_RGB = { density: [37, 99, 235], trails: [220, 90, 64], followed: [220, 90, 64] };
  // Crowd = everyone's trails; with the Density tab open it shows the density now, so a Method can be judged on the map.
  const heatKind = () => (state.heatMode === 'crowd' ? (state.tab === 'density' ? 'density' : 'trails') : state.heatMode);
  // Trails get full colour from the 98th percentile up: one jammed door must not wash out everybody else's trails.
  function topValue(grid) {
    const on = grid.flat().filter(v => v > 0).sort((a, b) => a - b);
    return on[Math.floor(0.98 * (on.length - 1))];
  }
  function renderHeat(s) {
    const layer = $('demo-l-heat');
    let grid = null, cell = 0.25, kind = heatKind();
    if (kind === 'followed') { grid = state.followed.grid; cell = state.followed.cell || 0.25; }
    else if (kind === 'trails' && state.trails) { grid = state.trails.grid; cell = state.trails.cell || 0.25; }
    else if (kind === 'density' && s.density && s.density.field) { grid = s.density.field.grid; cell = s.density.field.cell || 0.5; }
    else if (kind === 'density' && s.heat && s.heat.crowd) { grid = s.heat.crowd.grid; cell = s.heat.crowd.cell || 0.5; }
    // repaint only when the grid object changed (the followed grid arrives at most once per second)
    const k = kind + '|' + (grid ? '' : 'none');
    if (grid && grid === renderHeat.lastGrid && k === heatKey) return;
    const now = performance.now();
    if (grid && k === heatKey && now - heatAt < 250) return;     // at most 4 repaints a second
    heatAt = now;
    renderHeat.lastGrid = grid;
    heatKey = k;
    if (!grid || kind === 'off') { setHtml(layer, ''); return; }
    let max = 0;
    for (const row of grid) for (const val of row) if (fin(val) && val > max) max = val;
    if (max <= 0) { setHtml(layer, ''); return; }
    // Grid keeps today's colour scale; the smooth methods scale to twice the alert level
    const d = s.density;
    const smooth = d && d.field && d.method !== 'grid';
    const scale = kind === 'density' ? Math.max(max, smooth ? 2 * (d.threshold || 2) : 8) : kind === 'trails' ? topValue(grid) : max;
    const rows = grid.length, cols = Math.max(...grid.map(r => r.length));
    if (!heatCanvas) { heatCanvas = document.createElement('canvas'); heatBig = document.createElement('canvas'); }
    heatCanvas.width = cols; heatCanvas.height = rows;
    const ctx = heatCanvas.getContext('2d');
    const img = ctx.createImageData(cols, rows);
    const rgb = HEAT_RGB[kind];
    for (let r = 0; r < rows; r++) {
      const row = grid[r];
      for (let c = 0; c < row.length; c++) {
        const val = row[c];
        if (!fin(val) || val <= 0) continue;
        const o = kind === 'trails' ? 0.3 * Math.sqrt(Math.min(1, val / scale)) : kind === 'density' ? Math.min(0.7, 0.12 + 0.6 * (val / scale)) : 0.1 + 0.72 * Math.sqrt(Math.min(1, val / scale));
        const i = (r * cols + c) * 4;
        img.data[i] = rgb[0]; img.data[i + 1] = rgb[1]; img.data[i + 2] = rgb[2]; img.data[i + 3] = Math.round(o * 255);
      }
    }
    ctx.putImageData(img, 0, 0);
    const K = 6;                                              // smooth the cells up (bilinear) into a soft picture
    heatBig.width = cols * K; heatBig.height = rows * K;
    const bg = heatBig.getContext('2d');
    bg.imageSmoothingEnabled = true; bg.imageSmoothingQuality = 'high';
    bg.drawImage(heatCanvas, 0, 0, cols * K, rows * K);
    const w = u(cols * cell), h = u(rows * cell);
    let image = layer.firstChild;
    if (!image || image.tagName !== 'image') {
      layer.innerHTML = '';
      layer.__html = null;
      image = document.createElementNS('http://www.w3.org/2000/svg', 'image');
      image.setAttribute('preserveAspectRatio', 'none');
      image.setAttribute('class', 'dm-heat-img');
      layer.appendChild(image);
    }
    image.setAttribute('width', w); image.setAttribute('height', h);
    image.setAttribute('x', 0); image.setAttribute('y', 0);
    image.setAttribute('href', heatBig.toDataURL('image/png'));
  }

  // ------------------------------------------------------------ phone as a simulated visitor (organizer pages only)
  // The phone never lists people. The organizer picks one here; the link carries only the tag, because a phone's own
  // stream (/ws/attendee?tag=) holds nothing but that tag and its personal summary key arrives on that stream.
  const visitorPath = tag => '/phone.html?tag=' + encodeURIComponent(tag);
  const simTags = () => ((state.snapshot && state.snapshot.tags) || []).filter(t => t.kind === 'simulated' && fin(t.x));
  const followedSim = () => {
    const f = state.snapshot && state.snapshot.follow;
    const t = f && simTags().find(x => x.tag === f);
    return t ? t.tag : null;
  };
  const randomSim = () => { const l = simTags(); return l.length ? l[Math.floor(Math.random() * l.length)].tag : null; };
  function openVisitor(tag) {
    if (tag) window.open(visitorPath(tag), '_blank', 'noopener');
  }
  let visitorKey = '';
  function renderVisitorButtons() {
    const f = followedSim(), any = simTags().length > 0;
    const k = (f || '') + '|' + any;
    if (k === visitorKey) return;
    visitorKey = k;
    $('demo-visitor-this').disabled = !f;
    $('demo-visitor-copy').disabled = !f;
    $('demo-visitor-random').disabled = !any;
    $('demo-visitor-hint').textContent = !any ? 'No simulated people yet. Start the simulation, then open a phone as one of them.'
      : f ? 'Phones never list other people. Following ' + f + ': open its phone, or pick another visitor.'
      : 'Phones never list other people. Follow a simulated person on the map to open its phone, or open a random one.';
  }

  let followOptsKey = '';
  function renderFollowSelect(tags, followTag) {
    const sel = $('demo-follow');
    const list = tags.slice().sort((a, b) => String(a.tag).localeCompare(String(b.tag)));
    const k = (followTag || '') + '|' + list.map(t => t.tag + (fin(t.x) ? '' : '!') + (t.kind === 'simulated' ? 's' : 'a')).join(',');
    if (k === followOptsKey || document.activeElement === sel) return;
    followOptsKey = k;
    let html = '<option value="">Nobody</option>';
    if (followTag && !list.some(t => t.tag === followTag)) html += '<option value="' + esc(followTag) + '">' + esc(followTag) + ' (not seen)</option>';
    for (const t of list) {
      html += '<option value="' + esc(t.tag) + '">' + esc(t.tag) + (t.kind === 'simulated' ? ' · sim' : ' · actual') + (fin(t.x) ? '' : ' (no fix)') + '</option>';
    }
    sel.innerHTML = html;
    sel.value = followTag || '';
  }

  // The booth card: details, next demo, and (Startup Alley) Now speaking, Up next and demo captions.
  let cardBooth = null, cardMount = null;
  const intFmt = new Intl.NumberFormat();
  const int = n => intFmt.format(n | 0);
  const mmss = v => { const s = Math.round(v); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };   // a dwell in a column
  const longDur = v => {                                                                                                // a dwell in a sentence
    if (!fin(v)) return '—';
    const s = Math.round(v);
    return s < 60 ? s + '\u00a0s' : Math.floor(s / 60) + '\u00a0min' + (s % 60 ? ' ' + (s % 60) + '\u00a0s' : '');
  };
  const tile = (k, v, d, tip) => '<div class="ov-stat"' + (tip ? ' title="' + esc(tip) + '"' : '') + '>' + ovStat(esc(k), v, d) + '</div>';
  const plural = (n, one, many) => int(n) + ' ' + (n === 1 ? one : many);
  function showBoothCard(id) {
    const v = state.venue, b = v && v.booths.find(x => x.id === id);
    if (!b || !window.LocusBooth) return;
    const host = $('demo-booth-card');
    if (cardMount) cardMount.destroy();
    cardBooth = id;
    host.hidden = false;
    $('demo-booth-hint').hidden = true;
    host.innerHTML = '<div class="demo-card-head"><div class="bc-title"><strong class="demo-card-name">' + esc(b.name) + '</strong>' +
        '<span class="bc-sub"><span class="demo-bcat">' + esc(b.category_label) + '</span><span class="bc-rate"></span></span></div>' +
      '<button type="button" class="button demo-small demo-card-close" title="Close this booth card.">Close</button></div>' +
      '<p class="demo-card-desc">' + esc(b.description) + '</p><div class="ov-stats bc-stats demo-card-live" aria-live="off"></div><div class="demo-card-body"></div>';
    cardMount = window.LocusBooth.mount(host.querySelector('.demo-card-body'), b, { clock: state.snapshot && state.snapshot.clock });
    setTab('booths');
    $('demo-booths').querySelector('.demo-scroll').scrollTop = 0;
    boothKey = '';                                   // mark its row
    if (state.snapshot) renderBooths(state.snapshot);
  }
  // The card's numbers: now (and the queue), visits, how many stopped, how long they stayed; the rating by the name.
  function renderBoothCard(s) {
    if (!cardMount || !s) return;
    cardMount.update(s.clock || null);
    const bs = (s.booths || []).find(b => b.id === cardBooth) || {};
    const st = ((s.stats && s.stats.booths) || []).find(b => b.id === cardBooth) || {};
    const card = $('demo-booth-card');
    const q = st.queue | 0, stop = st.stoppers | 0, near = stop + (st.passers | 0);
    const wait = fin(st.avg_dwell_s) && q ? Math.max(1, Math.round(q * st.avg_dwell_s / 60)) : 0;
    setHtml(card.querySelector('.demo-card-live'),
      tile('At the booth now', int(bs.people), q ? q + ' waiting' + (wait ? ' · about ' + wait + '\u00a0min' : '') : 'No queue',
        'People at the booth now' + (q ? '; ' + q + ' waiting beside it, about ' + wait + ' min' : '; nobody waiting')) +
      tile('Visits', int(bs.visits), 'so far', 'Visits so far this event (4 s or more in front of the booth)') +
      tile('Stopped', near ? Math.round(100 * stop / near) + '\u00a0%' : '—', near ? int(stop) + ' of ' + int(near) + ' nearby' : 'No one nearby yet',
        near ? stop + ' stopped for a visit; ' + (near - stop) + ' came within 1.5 m but passed by' : 'Nobody has come within 1.5 m yet') +
      tile('Avg dwell', longDur(st.avg_dwell_s), 'per visit', 'How long a visit lasted, on average'));
    const rate = card.querySelector('.bc-rate');
    const r = fin(bs.stars_avg) ? '★ ' + bs.stars_avg.toFixed(1) + ' · ' + plural(bs.stars_n | 0, 'review', 'reviews') : 'No reviews yet';
    if (rate.textContent !== r) rate.textContent = r;
  }
  function closeBoothCard() {
    if (cardMount) cardMount.destroy();
    cardMount = null; cardBooth = null;
    $('demo-booth-card').hidden = true; $('demo-booth-card').innerHTML = '';
    $('demo-booth-hint').hidden = false;
    boothKey = '';
    if (state.snapshot) renderBooths(state.snapshot);
  }

  // The totals above the list, then one row per booth: now (the queue under it), visits (a bar to compare), the share
  // that stopped, the average dwell; the rating sits by the category. Every count is in the row's tooltip too.
  let boothKey = '';
  function renderBooths(s) {
    const v = state.venue;
    if (!v) return;
    renderBoothCard(s);
    const bs = new Map((s.booths || []).map(b => [b.id, b]));
    const st = new Map(((s.stats && s.stats.booths) || []).map(b => [b.id, b]));
    const att = s.stats && s.stats.attendance;
    const k = JSON.stringify(s.booths || []) + JSON.stringify((s.stats && s.stats.booths) || []) + '|' + cardBooth + '|' + (att ? att.now : '');
    if (k === boothKey) return;
    boothKey = k;
    let now = 0, queue = 0, queued = 0, visits = 0, dwellW = 0, dwellN = 0;
    v.booths.forEach(b => {
      const x = bs.get(b.id) || {}, y = st.get(b.id) || {};
      now += x.people | 0; queue += y.queue | 0; queued += y.queue ? 1 : 0; visits += x.visits | 0;
      if (fin(y.avg_dwell_s) && x.visits) { dwellW += y.avg_dwell_s * x.visits; dwellN += x.visits; }
    });
    const top = Math.max(1, ...v.booths.map(b => (bs.get(b.id) || {}).visits | 0));
    const sum = (id, k2, val, d, tip) => { const el = $(id); setHtml(el, ovStat(k2, val, d)); if (el.title !== tip) el.title = tip; };
    sum('demo-bsum-now', 'At booths now', int(now), att && fin(att.now) ? 'of ' + int(att.now) + ' in the room' : '&nbsp;',
      'People at a booth right now' + (att && fin(att.now) ? ', of the ' + att.now + ' in the room' : ''));
    sum('demo-bsum-queue', 'Waiting', int(queue), queue ? 'at ' + plural(queued, 'booth', 'booths') : 'No queue',
      queue ? queue + ' people waiting beside a full booth' : 'Nobody is waiting at a booth');
    sum('demo-bsum-visits', 'Visits', int(visits), dwellN ? 'avg ' + longDur(dwellW / dwellN) : 'so far',
      'Visits so far this event' + (dwellN ? '; a visit lasted ' + longDur(dwellW / dwellN).replace(/\u00a0/g, ' ') + ' on average' : ''));
    $('demo-booth-rows').innerHTML = v.booths.map(b => {
      const x = bs.get(b.id) || {}, y = st.get(b.id) || {};
      const n = x.people | 0, q = y.queue | 0, vis = x.visits | 0, stop = y.stoppers | 0, pass = y.passers | 0;
      const near = stop + pass, sel = b.id === cardBooth;
      const rate = fin(x.stars_avg) ? '<span class="bt-rate" title="' + x.stars_avg.toFixed(1) + ' of 5 stars from ' + plural(x.stars_n | 0, 'review', 'reviews') + '">★\u00a0' + x.stars_avg.toFixed(1) + '</span>' : '';
      const tip = b.name + ': ' + n + ' at the booth now' + (q ? ', ' + q + ' waiting' : '') + ' · ' + vis + ' visits · ' +
        (near ? stop + ' stopped, ' + pass + ' passed by' : 'nobody nearby yet') + (fin(y.avg_dwell_s) ? ' · a visit lasts ' + longDur(y.avg_dwell_s).replace(/\u00a0/g, ' ') + ' on average' : '') + '. Click for details.';
      return '<tr data-booth-row="' + esc(b.id) + '" tabindex="0" title="' + esc(tip) + '" class="' + (n ? 'is-busy' : '') + (sel ? ' is-sel' : '') + '"' + (sel ? ' aria-current="true"' : '') + '>' +
        '<td class="bt-name"><span class="demo-bname">' + esc(b.name) + '</span><span class="demo-bcat">' + esc(b.category_label) + rate + '</span></td>' +
        '<td class="num bt-now"><b>' + n + '</b>' + (q ? '<small class="bt-q">+' + q + '</small>' : '') + '</td>' +
        '<td class="num bt-vis">' + int(vis) + '<span class="bt-bar" aria-hidden="true"><span style="width:' + (100 * vis / top).toFixed(1) + '%"></span></span></td>' +
        '<td class="num">' + (near ? Math.round(100 * stop / near) + '\u00a0%' : '<span class="bt-none">—</span>') + '</td>' +
        '<td class="num">' + (fin(y.avg_dwell_s) ? mmss(y.avg_dwell_s) : '<span class="bt-none">—</span>') + '</td></tr>';
    }).join('');
  }

  // The feed: everything newest first, or one kind (alerts, reviews, photos, visits). A visit is one quiet line, so the
  // alerts, reviews and photos stand out. The tab's number counts the alerts, reviews and photos that came in since
  // the feed was last looked at (red when one of them is an alert); what is there when the page opens counts as seen.
  let feedKey = '', feedFilter = stored(FEED_KEY, 'all'), feedSeen = null, feedBadgeKey = '';
  const feedKind = i => i.src === 'server' ? (i.f.type === 'photo' ? 'photo' : 'review') : (i.e.kind === 'arrive' || i.e.kind === 'leave') ? 'visit' : 'alert';
  // hours and minutes in the list (the exact time on hover), so a visit stays on one line
  const shortClockCache = new Map();
  const shortClock = t => {
    if (!fin(t)) return '—';
    const k = Math.floor(t / 60);
    let v = shortClockCache.get(k);
    if (v === undefined) {
      v = new Date(k * 60000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
      if (shortClockCache.size > 200) shortClockCache.clear();
      shortClockCache.set(k, v);
    }
    return v;
  };
  const feedTime = t => '<time class="fd-time" title="' + esc(clock(t)) + '">' + esc(shortClock(t)) + '</time>';
  function feedItem(i) {
    if (i.kind === 'visit') {
      const e = i.e, left = e.kind === 'leave';
      return '<li class="demo-item is-visit' + (left ? ' is-leave' : '') + '"><span class="fd-ic" aria-hidden="true">' + (left ? '←' : '→') + '</span>' +
        '<span class="fd-line"><strong>' + esc(e.tag) + '</strong> ' + (left ? 'left' : 'arrived at') + ' <strong>' + esc(boothName(e.booth_id)) + '</strong></span>' + feedTime(e.t) + '</li>';
    }
    if (i.kind === 'alert') {
      const e = i.e, air = e.kind === 'air';
      return '<li class="demo-item is-alert"><span class="demo-ico" aria-hidden="true">!</span><div class="demo-item-body">' +
        (air ? '<span><strong>Air poor</strong></span><span class="demo-meta">≈\u00a0' + (e.co2_ppm | 0) + '\u00a0ppm CO₂ · estimated from the number of people</span>'
          : '<span>Crowded near <strong>' + esc(boothName(e.booth_id)) + '</strong></span><span class="demo-meta">' + (e.people | 0) + ' people · ' +
            (fin(e.density) ? e.density.toFixed(1) : '—') + '\u00a0/m² · crowding alert</span>') + '</div>' + feedTime(e.t) + '</li>';
    }
    const f = i.f, photo = i.kind === 'photo';
    const who = '<span class="demo-meta">' + esc(f.tag) + (f.kind === 'simulated' ? ' <span class="demo-kind">sim</span>' : '') + '</span>';
    const side = '<div class="fd-side">' + feedTime(f.t) + '<button type="button" class="demo-hide" data-hide="' + esc(f.id) + '" aria-label="Hide this ' + (photo ? 'photo' : 'review') +
      '" title="Hide this ' + (photo ? 'photo' : 'review') + ' from the feed and the booth card.">Hide</button></div>';
    if (photo) {
      return '<li class="demo-item is-photo"><img class="demo-thumb" src="' + esc(f.url) + '" alt="Photo at ' + esc(boothName(f.booth_id)) + '" loading="lazy" width="56" height="56">' +
        '<div class="demo-item-body"><span>Photo at <strong>' + esc(boothName(f.booth_id)) + '</strong></span>' + who + '</div>' + side + '</li>';
    }
    const n = Math.max(0, Math.min(5, Math.round(Number(f.stars) || 0)));
    return '<li class="demo-item is-review"><span class="demo-ico demo-star" aria-hidden="true">★</span><div class="demo-item-body">' +
      '<span class="fd-head"><span class="demo-stars" role="img" aria-label="' + n + ' of 5 stars">' + '★'.repeat(n) + '<span class="demo-stars-off">' + '★'.repeat(5 - n) + '</span></span>' +
      '<strong>' + esc(boothName(f.booth_id)) + '</strong></span>' +
      (f.text ? '<span class="demo-review-text">' + esc(f.text) + '</span>' : '') + who + '</div>' + side + '</li>';
  }
  function renderFeed(s) {
    if (!FEED_KINDS.some(x => x[0] === feedFilter)) feedFilter = 'all';
    const all = [];
    for (const f of s.feed || []) all.push({ src: 'server', t: f.t, f });
    for (const e of state.events) all.push({ src: 'visit', t: e.t, e });
    all.sort((a, b) => (b.t || 0) - (a.t || 0));
    const counts = { all: all.length, alert: 0, review: 0, photo: 0, visit: 0 };
    all.forEach(i => { i.kind = feedKind(i); counts[i.kind]++; });
    // the tab's number
    const notable = all.filter(i => i.kind !== 'visit');
    const newest = notable.length ? notable[0].t || 0 : 0;
    if (feedSeen === null || state.tab === 'feed') feedSeen = Math.max(feedSeen || 0, newest);
    const fresh = notable.filter(i => (i.t || 0) > feedSeen);
    const freshAlerts = fresh.filter(i => i.kind === 'alert').length;
    const bk = fresh.length + '|' + freshAlerts;
    if (bk !== feedBadgeKey) {
      feedBadgeKey = bk;
      const badge = $('demo-feed-count');
      badge.textContent = fresh.length ? (fresh.length > 99 ? '99+' : String(fresh.length)) : '';
      badge.classList.toggle('is-alert', freshAlerts > 0);
      const kinds = ['alert', 'review', 'photo'].map(k => [k, fresh.filter(i => i.kind === k).length]).filter(x => x[1]);
      badge.title = fresh.length ? 'New since you last looked: ' + kinds.map(([k, c]) => c + ' ' + k + (c === 1 ? '' : 's')).join(', ') : '';
    }
    // the filter row: which one is on, and how many alerts, reviews and photos there are
    $('demo-feed-filter').querySelectorAll('[data-feed]').forEach(b => {
      const k = b.dataset.feed;
      setPressed(b, k === feedFilter);
      const n = k === 'all' || k === 'visit' || !counts[k] ? '' : String(counts[k]);
      const el = b.querySelector('.fd-n');
      if (el.textContent !== n) el.textContent = n;
    });
    const items = (feedFilter === 'all' ? all : all.filter(i => i.kind === feedFilter)).slice(0, 40);
    const k = feedFilter + '|' + items.map(i => i.src === 'server' ? i.f.id : 'v' + i.e.kind + (i.e.tag || i.e.id) + i.e.booth_id + i.e.t).join('|') + '|' + (state.venue ? 1 : 0);
    if (k === feedKey) return;
    feedKey = k;
    const ul = $('demo-feed');
    ul.innerHTML = items.length ? items.map(feedItem).join('') : '<li class="demo-empty">' + esc(FEED_KINDS.find(x => x[0] === feedFilter)[3]) + '</li>';
  }

  // ------------------------------------------------------------ drag and follow on the map
  let dropped = null;   // where the followed tag was released, shown until the server has it
  let drag = null;      // {tag, pointerId, startX, startY, x, y, moved, followed, lastSent}
  function toMetres(e) {
    const svg = $('demo-map');
    const ctm = svg.getScreenCTM();
    if (!ctm) return null;
    const pt = svg.createSVGPoint();
    pt.x = e.clientX; pt.y = e.clientY;
    const m = pt.matrixTransform(ctm.inverse());
    const v = state.venue;
    const W = v ? v.room.width : 9, D = v ? v.room.depth : 7;
    return [Math.max(0.05, Math.min(W - 0.05, m.x / S)), Math.max(0.05, Math.min(D - 0.05, m.y / S))];
  }
  function sendPlace(d, dragging) {
    d.lastSent = Date.now();
    control('place', { tag: d.tag, x: Math.round(d.x * 1000) / 1000, y: Math.round(d.y * 1000) / 1000, dragging })
      .catch(e => say(e.message, true));
  }
  function endDrag(send) {
    const d = drag;
    if (!d) return;
    drag = null;
    clearTimeout(d.timer);
    if (send && d.followed && d.moved && !d.test) {
      sendPlace(d, false);
      dropped = { tag: d.tag, x: d.x, y: d.y, until: Date.now() + 700 };   // no jump back before the next frame
    }
  }
  function wireZoom() {
    // Big venues only: wheel zooms about the pointer, a drag on empty ground pans, double-click fits the whole ground
    const svg = $('demo-map');
    let pan = null;
    const toUnits = e => {
      const ctm = svg.getScreenCTM();
      if (!ctm) return null;
      const pt = svg.createSVGPoint();
      pt.x = e.clientX; pt.y = e.clientY;
      return pt.matrixTransform(ctm.inverse());
    };
    const rerender = () => { applyViewBox(); if (state.snapshot) renderMap(state.snapshot); };
    svg.addEventListener('wheel', e => {
      if (S >= 100 || !zoom.base) return;
      const p = toUnits(e);
      if (!p) return;
      e.preventDefault();
      const k = Math.max(1, Math.min(24, zoom.k * (e.deltaY < 0 ? 1.25 : 0.8)));
      if (k === zoom.k) return;
      const [x, y, w, h] = svg.getAttribute('viewBox').split(' ').map(Number);
      const fx = (p.x - x) / w, fy = (p.y - y) / h;          // keep the point under the pointer where it is
      const vw = zoom.base[2] / k, vh = zoom.base[3] / k;
      zoom.k = k;
      zoom.cx = p.x - fx * vw + vw / 2;
      zoom.cy = p.y - fy * vh + vh / 2;
      rerender();
    }, { passive: false });
    svg.addEventListener('dblclick', e => {
      if (S >= 100 || zoom.k === 1 || e.target.closest('[data-tag],[data-part]')) return;
      zoom.k = 1;
      rerender();
    });
    svg.addEventListener('pointerdown', e => {
      if (S >= 100 || zoom.k === 1 || e.button > 0 || e.target.closest('[data-tag],[data-part],a,button')) return;
      pan = { id: e.pointerId, x: e.clientX, y: e.clientY, cx: zoom.cx, cy: zoom.cy };
      try { svg.setPointerCapture(e.pointerId); } catch (_) { /* pointer already gone */ }
    });
    svg.addEventListener('pointermove', e => {
      if (!pan || e.pointerId !== pan.id) return;
      const k = pxPerUnit();
      zoom.cx = pan.cx - (e.clientX - pan.x) / k;
      zoom.cy = pan.cy - (e.clientY - pan.y) / k;
      applyViewBox();
    });
    const end = e => { if (pan && e.pointerId === pan.id) { pan = null; if (state.snapshot) renderMap(state.snapshot); } };
    svg.addEventListener('pointerup', end);
    svg.addEventListener('pointercancel', end);
  }

  function wireDrag() {
    const svg = $('demo-map');
    svg.addEventListener('pointerdown', e => {
      const g = e.target.closest('[data-tag]');
      const s = state.snapshot;
      if (!g || !s || e.button > 0) return;
      const tag = g.getAttribute('data-tag');
      const known = s.tags.find(t => t.tag === tag);
      if (!known) return;
      const p = toMetres(e);
      if (!p) return;
      drag = { tag, pointerId: e.pointerId, startX: e.clientX, startY: e.clientY, x: p[0], y: p[1], moved: false, followed: tag === s.follow, lastSent: 0, timer: null, test: isTestOwned(tag) };
      if (drag.test) selectTest(tag);
      try { svg.setPointerCapture(e.pointerId); } catch (_) { /* pointer already gone */ }
      e.preventDefault();
    });
    svg.addEventListener('pointermove', e => {
      if (!drag || e.pointerId !== drag.pointerId) return;
      if (!drag.moved && Math.hypot(e.clientX - drag.startX, e.clientY - drag.startY) < 4) return;
      if (!drag.followed && !drag.test) return;   // only the followed tag (or a test tag) can be dragged
      const p = toMetres(e);
      if (!p) return;
      drag.moved = true;
      if (drag.test) {                       // a test tag is moved here, not on the server: its samples carry the move
        window.LocusTestTag.set(drag.tag, p[0], p[1], 'monitor');
        renderTestTrue();
        return;
      }
      drag.x = p[0]; drag.y = p[1];
      if (state.snapshot) renderMap(state.snapshot);
      const wait = PLACE_EVERY_MS - (Date.now() - drag.lastSent);
      if (wait <= 0) sendPlace(drag, true);
      else if (!drag.timer) {
        const d = drag;
        d.timer = setTimeout(() => { d.timer = null; if (drag === d) sendPlace(d, true); }, wait);
      }
    });
    const up = e => {
      if (!drag || e.pointerId !== drag.pointerId) return;
      const d = drag;
      if (!d.moved && !d.followed && e.type === 'pointerup') {
        drag = null;
        followPendingUntil = Date.now() + 2000;
        manualFollow = d.tag;
        act('follow', { tag: d.tag });
      } else {
        endDrag(true);                       // release (or a lost pointer) ends the drag: dragging false
      }
      try { svg.releasePointerCapture(e.pointerId); } catch (_) { /* not captured */ }
      if (state.snapshot) renderMap(state.snapshot);
    };
    svg.addEventListener('pointerup', up);
    svg.addEventListener('pointercancel', up);
    svg.addEventListener('lostpointercapture', up);
    // fallback: a release outside the map (or a lost capture) still ends the drag with dragging: false
    window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', up);
  }

  // ------------------------------------------------------------ test tags (a demo without UWB hardware)
  // The page owns each test tag's true position (window.LocusTestTag) and posts noisy samples of it; the map shows the
  // server's noisy position like any actual tag, plus a faint ring at the true position.
  const TT_SPEED = 1.2;                    // m/s with an arrow key held
  const TT_WHY = 'Switch to Real-time with Actual on';
  let selTest = null, ttKey = '';
  const testNames = () => window.LocusTestTag ? window.LocusTestTag.ownedBy('monitor') : [];
  const isTestOwned = tag => testNames().includes(tag);
  function canTest(s) { return !!s && s.mode === 'realtime' && !!(s.sources && s.sources.actual); }
  function selectTest(tag) { selTest = tag; ttKey = ''; if (state.snapshot) renderTestUi(state.snapshot); }
  function releaseTestTags() {
    if (window.LocusTestTag) window.LocusTestTag.releaseAll('monitor');
    selTest = null; ttKey = '';
    renderTestTrue();
    if (state.snapshot) renderTestUi(state.snapshot);
  }
  async function addTestTag() {
    const s = state.snapshot, T = window.LocusTestTag;
    if (!T || !state.venue || !canTest(s)) { say(TT_WHY + '.', true); return; }
    T.setRoom(state.venue.room.width, state.venue.room.depth);
    const name = T.nextName(s.tags.map(t => t.tag));
    const k = testNames().length, v = state.venue;
    const ent = window.LocusLayoutDraw ? LocusLayoutDraw.doorsOf(v, v.room.width, v.room.depth).find(d => d.role !== 'exit') : null;
    const door = v.door || [7.5, 8.5];
    const at = ent ? ent.pt((ent.a + ent.b) / 2, 0.5 + 0.25 * (k % 6)) : [(door[0] + door[1]) / 2, 0.5 + 0.25 * (k % 6)];
    T.set(name, at[0], at[1], 'monitor');   // just inside the first entrance, staggered into the room
    selectTest(name);
    renderTestTrue();
    if (!s.follow) {                       // nothing followed yet: the phone panel shows the new tag
      followPendingUntil = Date.now() + 2000;
      await T.flush();                     // the hub knows the tag before it is asked to follow it
      act('follow', { tag: name });
    }
  }
  function renderTestUi(s) {
    const btn = $('demo-add-test');
    if (!btn) return;
    const ok = canTest(s);
    btn.disabled = !ok;
    btn.title = ok ? 'Add a tag you can drag or move with the arrow keys; it sends its position like a UWB kit' : TT_WHY;
    const names = testNames();
    const key = names.join(',') + '|' + selTest;
    if (key === ttKey) return;
    ttKey = key;
    $('demo-test-list').innerHTML = names.map(n =>
      '<span class="demo-tt' + (n === selTest ? ' is-sel' : '') + '"><button type="button" class="demo-tt-name" data-tt-sel="' + esc(n) + '" title="Select ' + esc(n) + ' for the arrow keys" aria-pressed="' + (n === selTest) + '">' + esc(n) + '</button>' +
      '<button type="button" class="demo-tt-x" data-tt-rm="' + esc(n) + '" aria-label="Remove ' + esc(n) + '" title="Remove ' + esc(n) + '">×</button></span>').join('');
  }
  function renderTestTrue() {
    const layer = $('demo-l-test');
    if (!layer) return;
    setHtml(layer, testNames().map(n => {
      const p = window.LocusTestTag.get(n);
      return p ? '<circle class="dm-testtrue" cx="' + u(p[0]) + '" cy="' + u(p[1]) + '" r="20"><title>' + esc(n) + ' true position</title></circle>' : '';
    }).join(''));
  }
  function typingTarget(el) {
    if (!el || !el.tagName) return false;
    const t = el.tagName;
    if (t === 'INPUT') return !/^(checkbox|button|submit|reset)$/i.test(el.type);
    return t === 'TEXTAREA' || t === 'SELECT' || el.isContentEditable;
  }
  function wireTestTags() {
    const T = window.LocusTestTag;
    if (!T) { const b = $('demo-add-test'); if (b) { b.disabled = true; b.title = 'Test tags are unavailable (testtag.js did not load)'; } return; }
    T.onError(msg => say(msg, true));
    T.onChange(() => { ttKey = ''; if (state.snapshot) renderTestUi(state.snapshot); });
    $('demo-add-test').addEventListener('click', addTestTag);
    $('demo-test-list').addEventListener('click', e => {
      const rm = e.target.closest('[data-tt-rm]'), sel = e.target.closest('[data-tt-sel]');
      if (rm) {
        const n = rm.getAttribute('data-tt-rm');
        T.release(n, 'monitor');
        if (selTest === n) selTest = testNames().slice(-1)[0] || null;
        ttKey = ''; renderTestTrue(); if (state.snapshot) renderTestUi(state.snapshot);
      } else if (sel) selectTest(sel.getAttribute('data-tt-sel'));
    });
    // arrow keys move the selected test tag smoothly while held (a frame loop, not key-repeat steps)
    const held = new Set();
    let raf = 0, last = 0;
    const stop = () => { held.clear(); cancelAnimationFrame(raf); raf = 0; };
    const frame = now => {
      raf = 0;
      if (!held.size) return;
      const dt = Math.min(0.1, Math.max(0, (now - last) / 1000));
      last = now;
      const dx = (held.has('ArrowRight') ? 1 : 0) - (held.has('ArrowLeft') ? 1 : 0);
      const dy = (held.has('ArrowDown') ? 1 : 0) - (held.has('ArrowUp') ? 1 : 0);
      const cur = selTest && T.get(selTest);
      if ((dx || dy) && cur) {
        const n = Math.hypot(dx, dy);
        T.set(selTest, cur[0] + dx / n * TT_SPEED * dt, cur[1] + dy / n * TT_SPEED * dt, 'monitor');
        renderTestTrue();
      }
      raf = requestAnimationFrame(frame);
    };
    window.addEventListener('keydown', e => {
      if (!/^Arrow(Left|Right|Up|Down)$/.test(e.key) || e.ctrlKey || e.altKey || e.metaKey) return;
      if (page.hidden || typingTarget(document.activeElement) || !selTest || !T.has(selTest)) return;
      e.preventDefault();
      held.add(e.key);
      if (!raf) { last = performance.now(); raf = requestAnimationFrame(frame); }
    });
    window.addEventListener('keyup', e => { held.delete(e.key); if (!held.size) stop(); });
    window.addEventListener('blur', stop);
  }

  // A crowding alert's level (backend/staff.py) and the security staff's answer to it
  function staffLine(a) {
    return (a.level === 'act' ? '<b>Act</b>: still crowded after 30\u00a0s' : '<b>Look</b>: new, may clear by itself') + ' · ' +
      (a.staff ? esc(a.staff.who) + (a.staff.state === 'there' ? ' is there' : ' is going') : 'no staff yet');
  }

  // ------------------------------------------------------------ phone link (QR when the server is on the LAN)
  let lanInfo = null, lanIp = null, linkKey = '';
  let securityToken = null, securityTokenError = null, securityTokenPromise = null;
  async function loadLan() {
    try {
      const r = await fetch('/api/demo/lan');
      if (r.ok) lanInfo = await r.json();
    } catch (_) { /* keep the last answer */ }
    linkKey = '';
    renderPhoneLink();
  }
  function phoneUrl() {
    const s = state.snapshot;
    const tag = s && s.follow ? '?tag=' + encodeURIComponent(s.follow) : '';
    return lanUrl('/phone.html' + tag);
  }
  // The address of `path` (starting with /) for a phone on the same Wi-Fi, or null when the server is bound to this
  // computer only (or its LAN address is unknown). Call loadLan() first; it is fetched once per page.
  function lanUrl(path) {
    if (!lanInfo || !lanInfo.lan) return null;
    const ips = Array.isArray(lanInfo.ips) ? lanInfo.ips.filter(x => typeof x === 'string') : [];
    const here = location.hostname;
    if (!lanIp || !ips.includes(lanIp)) lanIp = ips.includes(here) ? here : ips[0] || null;
    if (!lanIp && here && here !== 'localhost' && here !== '127.0.0.1') lanIp = here;
    if (!lanIp) return null;
    const port = Number.isInteger(lanInfo.port) ? lanInfo.port : 8000;
    return 'http://' + lanIp + ':' + port + path;
  }
  function qrSvg(url) {
    if (!url) return '';
    try { return window.QRCode ? window.QRCode.toSvg(url, { ecl: 'M', border: 4, dark: '#132A46' }) : ''; } catch (_) { return ''; }
  }
  let lanPromise = null;
  function lan() {
    if (!lanPromise) lanPromise = loadLan().then(() => lanInfo);
    return lanPromise;
  }
  async function loadSecurityToken() {
    if (!securityTokenPromise) {
      securityTokenPromise = (async () => {
        const response = await fetch(withToken('/api/demo/security-link'));
        if (!response.ok) {
          securityTokenError = response.status === 403
            ? 'Open the Organizer page on this computer to show the staff QR code.'
            : 'Could not load the staff QR code (' + response.status + ').';
          return;
        }
        const data = await response.json();
        if (typeof data.token !== 'string' || !data.token) {
          securityTokenError = 'The server returned an invalid staff link.';
          return;
        }
        securityToken = data.token;
      })().catch(error => {
        securityTokenError = 'Could not load the staff QR code: ' + error.message;
      });
    }
    await securityTokenPromise;
    linkKey = '';
    renderPhoneLink();
  }
  function securityQrHtml() {
    let html = '<div class="demo-security-qr"><strong>Security staff</strong>';
    if (!lanInfo) html += '<p class="demo-muted">Checking the server address…</p>';
    else if (!lanInfo.lan) html += '<p class="demo-qr-note">Start the server with <code>LOCUSCONNECT_HOST=0.0.0.0</code> to use this QR on another device.</p>';
    else if (securityTokenError) html += '<p class="demo-qr-note">' + esc(securityTokenError) + '</p>';
    else if (!securityToken) html += '<p class="demo-muted">Preparing the secure link…</p>';
    else {
      const url = lanUrl('/security.html?token=' + encodeURIComponent(securityToken));
      if (!url) html += '<p class="demo-qr-note">The server is on the LAN, but its Wi-Fi address was not found.</p>';
      else {
        const svg = qrSvg(url);
        html += (svg ? '<div class="demo-qr" role="img" aria-label="Security Staff QR code">' + svg + '</div>' : '') +
          '<p class="demo-muted">Scan on the phone. It opens the Security staff page: crowded spots only, no positions.</p>';
      }
    }
    return html + '</div>';
  }
  function renderPhoneLink() {
    const pop = $('demo-qr-pop');
    if (!pop || pop.hidden) return;
    const s = state.snapshot;
    const url = phoneUrl();
    const ips = lanInfo && Array.isArray(lanInfo.ips) ? lanInfo.ips : [];
    const k = (lanInfo ? JSON.stringify(lanInfo) : '-') + '|' + (url || '') + '|' + (s && s.follow || '') +
      '|' + (securityToken || '') + '|' + (securityTokenError || '');
    if (k === linkKey) return;
    linkKey = k;
    const local = 'phone.html' + (s && s.follow ? '?tag=' + encodeURIComponent(s.follow) : '');
    const who = s && s.follow ? 'as <strong>' + esc(s.follow) + '</strong> (the followed person)' : 'asking for the visitor\'s own tag id (nobody is followed)';
    let html;
    if (!lanInfo) html = '<p class="demo-muted">Checking how the server is bound…</p>';
    else if (!lanInfo.lan) {
      html = '<p class="demo-qr-note">Phone link: start with <code>LOCUSCONNECT_HOST=0.0.0.0</code> to open on a phone.</p>' +
        '<p class="demo-muted">On this computer: <a href="' + esc(local) + '" target="_blank" rel="noopener">open the phone view</a> ' + who + '.</p>';
    } else if (!url) {
      html = '<p class="demo-qr-note">The server is on the LAN, but this computer\'s IP address was not found. Open <code>http://&lt;this PC\'s Wi-Fi IP&gt;:' + esc(lanInfo.port) + '/' + esc(local) + '</code> on the phone.</p>';
    } else {
      const svg = qrSvg(url);
      html = (svg ? '<div class="demo-qr" role="img" aria-label="QR code for ' + esc(url) + '">' + svg + '</div>' : '') +
        '<p class="demo-muted">Scan on a phone on the same Wi-Fi. It opens ' + who + '.</p>' +
        (ips.length > 1 ? '<label class="demo-qr-ip"><span class="demo-label">Address</span><select id="demo-qr-ip">' +
          ips.map(ip => '<option value="' + esc(ip) + '"' + (ip === lanIp ? ' selected' : '') + '>' + esc(ip) + '</option>').join('') + '</select></label>' : '') +
        '<div class="demo-qr-url"><input type="text" id="demo-qr-url" readonly value="' + esc(url) + '" aria-label="Phone link"><button type="button" class="button demo-small" id="demo-qr-copy">Copy</button></div>';
    }
    pop.innerHTML = html + securityQrHtml();
  }
  function wirePhoneLink() {
    const btn = $('demo-phone-link'), pop = $('demo-qr-pop');
    const close = () => { pop.hidden = true; btn.setAttribute('aria-expanded', 'false'); };
    btn.addEventListener('click', () => {
      const open = pop.hidden;
      pop.hidden = !open;
      btn.setAttribute('aria-expanded', String(open));
      if (open) { linkKey = ''; renderPhoneLink(); loadLan(); loadSecurityToken(); }
    });
    document.addEventListener('pointerdown', e => {
      if (!pop.hidden && !pop.contains(e.target) && e.target !== btn && !btn.contains(e.target)) close();
    });
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && !pop.hidden) { close(); btn.focus(); } });
    pop.addEventListener('change', e => {
      if (e.target.id === 'demo-qr-ip') { lanIp = e.target.value; linkKey = ''; renderPhoneLink(); }
    });
    pop.addEventListener('click', async e => {
      if (e.target.id !== 'demo-qr-copy') return;
      const input = $('demo-qr-url');
      let ok = false;
      try { await navigator.clipboard.writeText(input.value); ok = true; } catch (_) {
        input.select();
        try { ok = document.execCommand('copy'); } catch (_) { ok = false; }
      }
      e.target.textContent = ok ? 'Copied' : 'Select and copy';
      setTimeout(() => { e.target.textContent = 'Copy'; }, 1800);
    });
  }

  // ------------------------------------------------------------ public API and routing
  let resolveVenue;
  const venueReady = new Promise(r => { resolveVenue = r; });
  const api = {
    venue: null,
    ready: venueReady,                    // resolves with the venue once loaded
    state,
    onSnapshot(fn) {
      if (typeof fn !== 'function') return () => {};
      listeners.add(fn);
      start();
      if (state.snapshot) { try { fn(state.snapshot); } catch (err) { console.error(err); } }
      return () => listeners.delete(fn);
    },
    control,
    withToken,
    say,
    render: () => { if (state.snapshot) renderFeed(state.snapshot); },
    setTab,
    lanUrl,
    openRandomVisitor() { const t = randomSim(); openVisitor(t); return t; },   // organizer.js: Reports & links
    simVisitors: () => simTags().map(t => t.tag),
    openVisitor,
    qrSvg,
    lan,                                  // resolves with /api/demo/lan once (null if it failed)
    start: () => start(),
    reloadVenue: () => loadVenue(),       // layout-planner.js: after switching the layout
    // the side panel's card parts, for the tabs other files fill (organizer.js, uwb-tools.js): an icon, a card head
    // (icon, title, optional badge on the right) and a stat tile's inside (label, value, detail)
    ui: { icon: ovIcon, head: ovHead, stat: ovStat },
    scale: () => S,                       // SVG units per metre on the map now (alert-banner.js, layout-planner.js)
    frame(W, D) {                         // layout-planner.js: show a W x D layout (the festival over the classroom)
      S = scaleFor(W, D);
      setBaseViewBox([-30, -42, u(W) + 60, u(D) + (S < 100 ? 110 : 84)]);
    },
  };
  window.LocusDemo = api;

  // The top bar's mode badge says SIMULATION on every page; on the Live demo pages (Organizer, Exhibitor, Attendee),
  // which all show this demo's live data, it follows the demo's own mode.
  function syncModeBadge() {
    const text = document.getElementById('mode-badge-text');
    if (!text) return;
    const live = window.LocusParts ? window.LocusParts.resolve(location.hash).part === 'demo' : location.hash.slice(1).split('?')[0] === 'demo';
    const mode = live && state.snapshot ? state.snapshot.mode : 'simulation';
    text.textContent = mode === 'realtime' ? 'REAL-TIME' : 'SIMULATION';
  }

  function onRoute() {
    const isDemo = location.hash.slice(1).split('?')[0] === 'demo';
    syncModeBadge();
    if (!isDemo) setPresenting(false);
    if (window.LocusTestTag) { if (isDemo) window.LocusTestTag.resume(); else window.LocusTestTag.pause(); }   // not on screen: send nothing
    if (isDemo) { start(); requestAnimationFrame(fitHeight); render(); }
  }
  window.addEventListener('hashchange', onRoute);
  onRoute();
})();
