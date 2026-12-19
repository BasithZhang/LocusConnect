// Attendee phone view (spec 7.5, 7.7, 7.8): map with you-are-here, booth card that opens on arrival, reviews and
// photos (visit-gated by the fog node), and My visits. One component, two homes:
//   mountPhone(container, {standalone: false})          inside #demo: uses window.LocusDemo (no second socket) and
//                                                        is the person the hub follows;
//   mountPhone(container, {standalone: true, tag: 'S07'}) phone.html: its own /ws/attendee socket, which carries only
//                                                        this tag's position (never anyone else's); it never changes
//                                                        the hub's follow, and shows a picker when no tag is chosen.
// The fog node decides presence and visits; the phone only remembers the arrive/leave events it has seen.
(() => {
  'use strict';
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const clock = t => fin(t) ? new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '';
  const clockS = t => fin(t) ? new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '';
  let S = 100;                                     // SVG user units per metre (30 on a big venue: venue-mini.js)
  const u = m => Math.round(m * S * 10) / 10;
  const MAX_TEXT = 280;
  const MAX_PHOTO_BYTES = 2 * 1024 * 1024;
  const MAX_SIDE = 1600;
  const PHOTO_URL = /^\/api\/demo\/photo\/[A-Za-z0-9_.-]+$/;
  let seq = 0;

  const STAR = '★';
  const MODE_LABEL = { simulation: 'Simulation', realtime: 'Real-time' };
  // Small line icons (24 x 24, stroked in the text colour by phone.css); decorative, so hidden from screen readers.
  const ICON_PATH = {
    pin: '<path d="M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21Z"/><circle cx="12" cy="9.5" r="2.5"/>',
    back: '<path d="m14.5 5.5-6.5 6.5 6.5 6.5"/>',
    people: '<circle cx="9" cy="8" r="3.2"/><path d="M3.5 19.5c.5-3.4 2.7-5.5 5.5-5.5s5 2.1 5.5 5.5"/><path d="M15.5 5.2a3 3 0 0 1 0 5.6M17.5 14.4c1.6.8 2.7 2.6 3 5.1"/>',
    gift: '<rect x="4" y="9" width="16" height="11" rx="1.5"/><path d="M3 9h18M12 9v11"/><path d="M12 9c-1.5-3.5-5.5-4-5.5-1.5S10 9 12 9Zm0 0c1.5-3.5 5.5-4 5.5-1.5S14 9 12 9Z"/>',
    alert: '<path d="M12 4 2.8 19.5h18.4Z"/><path d="M12 10v4.2"/><circle cx="12" cy="17" r=".4"/>',
    exit: '<path d="M13 4H6.5A1.5 1.5 0 0 0 5 5.5v13A1.5 1.5 0 0 0 6.5 20H13"/><path d="M10 12h10m-3.5-3.5L20 12l-3.5 3.5"/>',
    check: '<circle cx="12" cy="12" r="8.5"/><path d="m8.3 12.3 2.5 2.5 5-5.2"/>',
    info: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5.2"/><circle cx="12" cy="7.8" r=".4"/>',
    tag: '<circle cx="12" cy="8" r="3.6"/><path d="M5 20c.7-3.9 3.4-6.2 7-6.2s6.3 2.3 7 6.2"/>',
  };
  const icon = (name, cls) => '<svg class="ph-ic' + (cls ? ' ' + cls : '') + '" viewBox="0 0 24 24" aria-hidden="true" focusable="false">' + ICON_PATH[name] + '</svg>';

  function errorText(status, detail, kind) {
    if (status === 409) return 'Visit this booth first';
    if (status === 413) return 'Photo too large';
    if (status === 422) return typeof detail === 'string' ? detail : (kind === 'photo' ? 'That photo could not be read.' : 'Check the stars and the text.');
    if (!status) return 'Could not reach the fog node. Try again.';
    return 'Something went wrong (' + status + '). Try again.';
  }
  function detailOf(data) {
    const d = data && data.detail;
    if (typeof d === 'string') return d;
    if (Array.isArray(d) && d[0] && typeof d[0].msg === 'string') return d[0].msg;
    return null;
  }

  // ---------------------------------------------------------------- data sources
  // Embedded: the dashboard's shared socket. Stand-alone: an own socket with reconnect and backoff.
  function hubSource(hub) {
    return {
      venue: hub.ready,
      subscribe(fn) { return hub.onSnapshot(fn); },
      onConnection() { return () => {}; },
    };
  }
  // An attendee frame (/ws/attendee) mapped to the snapshot shape the phone reads: only this person's own tag.
  function toSnap(f) {
    return {
      tags: f.me ? [f.me] : [], events: f.events || [], booths: f.booths || [], feed: f.feed || [],
      mode: f.mode, noise: f.noise, sources: f.sources || {}, room: f.room || null, event: f.event || null,
      summary: f.summary || null, clock: f.clock || null, speed: f.speed || 1,
      layout: f.layout || null, venue_rev: f.layout ? f.layout.rev : undefined,
    };
  }
  function ownSource(getTag) {
    let socket = null, retryMs = 1000, retryTimer = null, closed = false;
    const frameFns = new Set(), connFns = new Set();
    const setConn = on => { for (const fn of connFns) fn(on); };
    function connect() {
      if (closed) return;
      clearTimeout(retryTimer);
      let ws;
      try {
        const tag = getTag();
        ws = new WebSocket((location.protocol === 'https:' ? 'wss:' : 'ws:') + '//' + location.host + '/ws/attendee' +
          (tag ? '?tag=' + encodeURIComponent(tag) : ''));
      } catch (_) { schedule(); return; }
      socket = ws;
      ws.onopen = () => { retryMs = 1000; setConn(true); };
      ws.onmessage = ev => {
        let frame;
        try { frame = JSON.parse(ev.data); } catch (_) { return; }
        if (!frame || frame.role !== 'attendee') return;
        const snap = toSnap(frame);
        for (const fn of frameFns) { try { fn(snap); } catch (err) { console.error(err); } }
      };
      ws.onclose = () => {
        if (socket !== ws) return;
        setConn(false);
        schedule();
      };
      ws.onerror = () => { try { ws.close(); } catch (_) { /* already closed */ } };
    }
    function schedule() {
      if (closed) return;
      clearTimeout(retryTimer);
      retryTimer = setTimeout(connect, retryMs);
      retryMs = Math.min(10000, Math.round(retryMs * 1.7));
    }
    const venue = new Promise(resolve => {
      let tries = 0;
      const load = async () => {
        if (closed) return;
        try {
          const r = await fetch('/api/demo/venue', { cache: 'no-store' });
          if (!r.ok) throw new Error('HTTP ' + r.status);
          resolve(await r.json());
        } catch (_) {
          tries++;
          setTimeout(load, Math.min(10000, 1500 * tries));
        }
      };
      load();
    });
    connect();
    return {
      venue,
      subscribe(fn) { frameFns.add(fn); return () => frameFns.delete(fn); },
      onConnection(fn) { connFns.add(fn); return () => connFns.delete(fn); },
      retag() {                                     // the chosen tag changed: a new socket for it
        if (closed) return;
        clearTimeout(retryTimer);
        retryMs = 1000;
        const ws = socket;
        socket = null;
        if (ws) { try { ws.close(); } catch (_) { /* closed */ } }
        connect();
      },
      close() {
        closed = true;
        clearTimeout(retryTimer);
        if (socket) { const ws = socket; socket = null; try { ws.close(); } catch (_) { /* closed */ } }
      },
    };
  }

  // ---------------------------------------------------------------- photo preparation
  function loadImage(file) {
    if (window.createImageBitmap) {
      return createImageBitmap(file).catch(() => loadViaImg(file));
    }
    return loadViaImg(file);
  }
  function loadViaImg(file) {
    return new Promise((resolve, reject) => {
      const url = URL.createObjectURL(file);
      const img = new Image();
      img.onload = () => { URL.revokeObjectURL(url); resolve(img); };
      img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('unreadable')); };
      img.src = url;
    });
  }
  const toBlob = (canvas, q) => new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', q));
  async function preparePhoto(file) {
    const img = await loadImage(file);
    const w0 = img.width, h0 = img.height;
    if (!w0 || !h0) throw new Error('unreadable');
    const k = Math.min(1, MAX_SIDE / Math.max(w0, h0));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(w0 * k));
    canvas.height = Math.max(1, Math.round(h0 * k));
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#fff';                        // transparent PNGs become white, not black
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    if (img.close) img.close();
    let blob = await toBlob(canvas, 0.85);
    if (blob && blob.size > MAX_PHOTO_BYTES) blob = await toBlob(canvas, 0.7);
    if (!blob) throw new Error('unreadable');
    return blob;
  }
  const blobToBase64 = blob => new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => { const s = String(fr.result || ''); resolve(s.slice(s.indexOf(',') + 1)); };
    fr.onerror = () => reject(new Error('unreadable'));
    fr.readAsDataURL(blob);
  });
  function postPhoto(body, onProgress) {
    return new Promise(resolve => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/api/demo/photo');
      xhr.setRequestHeader('Content-Type', 'application/json');
      xhr.upload.onprogress = e => { if (e.lengthComputable) onProgress(e.loaded / e.total); };
      xhr.onload = () => {
        let data = null;
        try { data = JSON.parse(xhr.responseText); } catch (_) { /* empty */ }
        resolve({ status: xhr.status, data });
      };
      xhr.onerror = () => resolve({ status: 0, data: null });
      xhr.send(JSON.stringify(body));
    });
  }

  // ---------------------------------------------------------------- the component
  function mountPhone(container, options) {
    const opts = options || {};
    const standalone = !!opts.standalone;
    const MM = window.LocusMiniMap;
    const id = 'ph' + (++seq);
    const st = {
      venue: null,
      snap: null,
      connected: !standalone,
      tag: standalone ? (opts.tag || null) : null,
      mode: null,
      view: standalone && !opts.tag ? 'picker' : 'map',   // map | booth | visits | picker
      open: null,                                   // booth id on the card
      auto: false,                                  // the card was opened by an arrive event
      visits: [],                                   // {booth_id, start, end}, oldest first
      visited: new Set(),
      firstFrame: true,
      drafts: {},                                   // booth id -> {stars, text}
      showForm: false,
      reviewBusy: false,
      photoBusy: false,
      move: false,                                  // "Move me" is on (Real-time only)
      moveTag: null,                                // the tag Move me sends as
      moveGrace: 0,                                 // until when a follow we just asked for may still be on its way
      dragging: false,
      eventId: undefined,                           // the event this session belongs to; a new event resets it
      summaryReady: false,
      summaryUrl: null,
      summary: null,                                // the personal summary JSON, once loaded
      lastFrameAt: 0,                               // wall-clock receipt time, not simulated event time
      showAllNearby: false,
      highlightedHotspot: -1,
      showAllReviews: false,  // three recent reviews by default, rest on request
    };
    const source = standalone ? ownSource(() => st.tag) : hubSource(opts.source || window.LocusDemo);

    container.classList.add('ph-host');
    container.innerHTML =
      '<div class="ph' + (standalone ? ' ph-standalone' : ' ph-embedded') + '" id="' + id + '">' +
        (standalone ? '' : '<span class="ph-notch" aria-hidden="true"></span>') +
        // Header: the event, its mode, and who this phone is (always in view) with how fresh the data is.
        // How the data is made (noise, connection) and Change person sit behind Details.
        '<header class="ph-head">' +
          '<div class="ph-head-row"><div class="ph-brand"><small class="ph-head-eyebrow">Event companion</small>' +
            '<strong class="ph-venue">Tech Expo</strong></div>' +
            '<span class="ph-mode"></span></div>' +
          '<div class="ph-status">' +
            '<span class="ph-who" title="The tag this phone follows. Only this tag\'s own position reaches the phone."></span>' +
            '<span class="ph-fresh is-waiting" role="status">Waiting for data</span>' +
            '<button type="button" class="ph-tech-btn" aria-expanded="false" aria-controls="' + id + '-tech" title="How this phone gets its data: the UWB noise setting and the connection' +
              (standalone ? ', and Change person' : '') + '.">Details</button></div>' +
          '<div class="ph-tech" id="' + id + '-tech" hidden>' +
            '<p class="ph-privacy">Only your own position reaches this phone. Other visitors are never shown.</p>' +
            '<div class="ph-tech-chips"><span class="ph-chip ph-simchip" hidden>Simulated person</span>' +
              '<span class="ph-chip ph-noise" title="Set by the organizer for the whole room. On: positions include simulated UWB error. Off: exact positions.">UWB noise On</span>' +
              '<span class="ph-chip ph-conn" hidden></span>' +
              (standalone ? '<button type="button" class="ph-link ph-change">Change person</button>' : '') +
            '</div></div>' +
        '</header>' +
        '<p class="ph-ended" role="status" hidden></p>' +
        '<div class="ph-body">' +
          '<section class="ph-view ph-v-map" aria-label="Map">' +
            '<div class="ph-glance">' + icon('pin', 'ph-glance-ic') +
              '<div class="ph-glance-text"><strong class="ph-glance-heading">Your location</strong>' +
              '<span class="ph-glance-meta">Waiting for your location</span></div>' +
              '<button class="ph-glance-room" type="button" hidden title="Open Room: where the crowded spots are, the estimated air and the nearest exit."></button></div>' +
            '<div class="ph-mapbox"><svg class="ph-map" viewBox="-25 -45 950 770" role="img" aria-label="Venue map: tap a booth to open it"></svg>' +
              '<button type="button" class="ph-zoom" hidden></button>' +
              '<ul class="ph-legend" aria-label="Map key"><li><i class="ph-key ph-key-me"></i>You</li><li><i class="ph-key ph-key-visited"></i>Visited</li>' +
                '<li><i class="ph-key ph-key-crowd"></i>Crowded</li><li><i class="ph-key ph-key-exit"></i>Exit</li></ul></div>' +
            '<p class="ph-fix"></p>' +
            '<div class="ph-move" hidden><label class="ph-move-label"><input type="checkbox" class="ph-move-cb"> Move me</label>' +
              '<small class="ph-move-note"></small></div>' +
            '<div class="ph-section-head"><h3 class="ph-h">Nearby booths</h3><span class="ph-sort-note">Nearest first</span></div>' +
            '<ul class="ph-near"></ul>' +
            '<button type="button" class="ph-near-more" hidden title="Show every booth in the room, or only the three nearest."></button>' +
          '</section>' +
          '<section class="ph-view ph-v-booth" aria-label="Booth" hidden></section>' +
          '<section class="ph-view ph-v-visits" aria-label="My visits" hidden></section>' +
          '<section class="ph-view ph-v-picker" aria-label="Choose a person" hidden></section>' +
          '<section class="ph-view ph-v-room" aria-label="Room" hidden></section>' +
          '<section class="ph-view ph-v-summary" aria-label="Your summary" hidden></section>' +
        '</div>' +
        '<p class="ph-toast" role="status" aria-live="polite" hidden></p>' +
        '<nav class="ph-tabs" aria-label="Phone">' +
          '<button type="button" data-tab="map" aria-current="page"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2Zm0 0v14m6-12v14"/></svg>Map</button>' +
          '<button type="button" data-tab="visits"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21Z"/><circle cx="12" cy="9.5" r="2.5"/></svg>My visits <em class="ph-badge" hidden></em></button>' +
          '<button type="button" data-tab="room" title="How busy and how fresh the room is, crowds to avoid and the way out."><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20V9l8-5 8 5v11Z"/><path d="M10 20v-6h4v6"/></svg>Room</button>' +
        '</nav>' +
      '</div>';
    const root = container.querySelector('#' + id);
    const q = sel => root.querySelector(sel);
    const el = {
      venue: q('.ph-venue'), who: q('.ph-who'), mode: q('.ph-mode'), simchip: q('.ph-simchip'), conn: q('.ph-conn'),
      map: q('.ph-map'), zoom: q('.ph-zoom'), fix: q('.ph-fix'), near: q('.ph-near'), body: q('.ph-body'),
      vMap: q('.ph-v-map'), vBooth: q('.ph-v-booth'), vVisits: q('.ph-v-visits'), vPicker: q('.ph-v-picker'),
      toast: q('.ph-toast'), badge: q('.ph-badge'), moveCb: q('.ph-move-cb'), moveNote: q('.ph-move-note'),
      vRoom: q('.ph-v-room'), vSummary: q('.ph-v-summary'), noise: q('.ph-noise'), ended: q('.ph-ended'),
      fresh: q('.ph-fresh'), glance: q('.ph-glance'), glanceTitle: q('.ph-glance-heading'),
      glanceMeta: q('.ph-glance-meta'), glanceRoom: q('.ph-glance-room'), nearMore: q('.ph-near-more'), moveWrap: q('.ph-move'),
      techBtn: q('.ph-tech-btn'), tech: q('.ph-tech'),
    };
    if (standalone && window.LocusHelp && window.LocusHelp.hint) window.LocusHelp.hint(el.body, 'phone');

    // ------------------------------------------------ helpers
    const booth = bid => st.venue && st.venue.booths.find(b => b.id === bid);
    const boothName = bid => { const b = booth(bid); return b ? b.name : String(bid ?? ''); };
    const me = () => st.snap && st.tag ? st.snap.tags.find(t => t.tag === st.tag) || null : null;
    const myPos = () => { const t = me(); return t && fin(t.x) && fin(t.y) ? [t.x, t.y] : null; };
    function distToRect(p, r) {
      const dx = Math.max(r[0] - p[0], 0, p[0] - r[2]);
      const dy = Math.max(r[1] - p[1], 0, p[1] - r[3]);
      return Math.hypot(dx, dy);
    }
    const isMine = f => f.mine === true || (f.tag != null && f.tag === st.tag);
    // How busy a booth is, in words: "No one there now", "3 people there · no queue", "6 people there · 2 waiting, about 4 min".
    function busyText(stat, where) {
      const queue = fin(stat.queue) && stat.queue >= 0 ? Math.round(stat.queue) : null;
      const people = fin(stat.people) && stat.people >= 0 ? Math.round(stat.people) : null;
      const wait = queue !== null && queue > 0 && fin(stat.wait_min) && stat.wait_min > 0 ? Math.round(stat.wait_min) : null;
      if (people === null && queue === null) return 'No live count';
      const parts = [];
      if (people !== null) parts.push(people === 0 && !queue ? 'No one ' + where + ' now' : people + (people === 1 ? ' person ' : ' people ') + where);
      if (queue) parts.push(queue + ' waiting' + (wait === null ? '' : ', about ' + wait + ' min'));
      else if (queue === 0 && people) parts.push('no queue');
      return parts.join(' · ') || 'No queue';
    }
    const dur = s => !fin(s) ? '—' : s >= 3600 ? Math.floor(s / 3600) + ' h ' + Math.floor((s % 3600) / 60) + ' min'
      : s >= 60 ? Math.floor(s / 60) + ' min ' + Math.round(s % 60) + ' s' : Math.round(s) + ' s';
    // where an exit is, in words: "top right", "left", ... (ex: {x, y, wall}; default the first door on the top wall)
    function doorWhere(ex) {
      const v = st.venue;
      if (!v) return 'entrance';
      const W = v.room.width, D = v.room.depth;
      if (!ex || !fin(ex.x)) {
        if (!Array.isArray(v.door)) return 'entrance';
        ex = { x: (v.door[0] + v.door[1]) / 2, y: 0, wall: 'top' };
      }
      const wall = ex.wall || 'top';
      if (wall === 'top' || wall === 'bottom') return wall + (ex.x < W / 3 ? ' left' : ex.x > 2 * W / 3 ? ' right' : '');
      return (ex.y < D / 3 ? 'top ' : ex.y > 2 * D / 3 ? 'bottom ' : '') + wall + (ex.y < D / 3 || ex.y > 2 * D / 3 ? '' : ' wall');
    }
    let toastTimer = null;
    function toast(text) {
      el.toast.textContent = text;
      el.toast.hidden = !text;
      clearTimeout(toastTimer);
      if (text) toastTimer = setTimeout(() => { el.toast.hidden = true; }, 4000);
    }

    function resetSession() {
      st.visits = []; st.visited = new Set(); st.firstFrame = true;
      st.drafts = {}; st.showForm = false;
      if (st.view === 'booth' || st.view === 'visits') setView('map');
      st.open = null; st.auto = false;
      st.summaryReady = false; st.summaryUrl = null; st.summary = null;
      if (st.view === 'summary') setView('map');
      boothBuiltFor = null; visitsKey = ''; nearKey = ''; mapKey = ''; summaryKey = ''; roomKey = '';
      roomReady = false; airAssumptionsKey = ''; roomHotsKey = '';
      st.highlightedHotspot = -1; st.showAllNearby = false;
    }
    function setTag(tag) {
      st.tag = tag;
      resetSession();
      if (standalone && source.retag) source.retag();
    }

    // ------------------------------------------------ views
    function setView(view) {
      st.view = view;
      el.vMap.hidden = view !== 'map';
      el.vBooth.hidden = view !== 'booth';
      el.vVisits.hidden = view !== 'visits';
      el.vPicker.hidden = view !== 'picker';
      el.vRoom.hidden = view !== 'room';
      el.vSummary.hidden = view !== 'summary';
      const current = view === 'map' || view === 'booth' ? 'map' : view;
      root.querySelectorAll('.ph-tabs [data-tab]').forEach(b => {
        if (b.dataset.tab === current) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
      });
      q('.ph-tabs').hidden = view === 'picker';
      el.body.scrollTop = 0;
    }
    function openBooth(bid, auto) {
      if (!booth(bid)) return;
      const same = st.view === 'booth' && st.open === bid;
      st.open = bid; st.auto = !!auto;
      if (!same) { st.showForm = false; boothBuiltFor = null; setView('booth'); }
      render();
    }
    function foldToMap() {
      st.open = null; st.auto = false; boothBuiltFor = null;
      setView('map');
      render();
    }
    // a leave folds the card unless the visitor is busy writing or uploading on it
    function canFold() {
      if (st.reviewBusy || st.photoBusy) return false;
      const a = document.activeElement;
      if (a && el.vBooth.contains(a) && a.tagName === 'TEXTAREA') return false;
      const d = st.drafts[st.open];
      return !(d && st.showForm && (d.text || d.stars));
    }

    // ------------------------------------------------ frames
    // Embedded in the organizer page the phone is a side view of a 20 Hz stream: redraw it at most 5 times a second.
    let lastDraw = 0, drawTimer = 0;
    function renderSoon() {
      if (standalone) { render(); return; }
      const now = performance.now();
      if (now - lastDraw >= 200) { lastDraw = now; clearTimeout(drawTimer); drawTimer = 0; render(); return; }
      if (!drawTimer) drawTimer = setTimeout(() => { drawTimer = 0; lastDraw = performance.now(); render(); }, 200 - (now - lastDraw) + 5);
    }
    // The organizer switched layout (Edit layout / Use this layout): load the new venue and redraw, no reload needed.
    // Every frame carries the layout counter; the venue says which counter it was loaded at.
    let venueTry = 0, venueLoading = false;
    async function reloadVenue() {
      if (venueLoading || Date.now() - venueTry < 1500) return;
      venueLoading = true; venueTry = Date.now();
      try {
        const r = await fetch('/api/demo/venue', { cache: 'no-store' });
        if (r.ok) {
          const v = await r.json();
          st.venue = v; mapBuilt = false; mapKey = ''; nearKey = '';
          st.visited = new Set([...st.visited].filter(bid => booth(bid)));
          if ((st.view === 'booth' && !booth(st.open)) || st.view === 'visits') setView('map');
          st.open = booth(st.open) ? st.open : null;
          render();
        }
      } catch (_) { /* the next frame tries again */ }
      venueLoading = false;
    }
    function onFrame(snap) {
      st.lastFrameAt = Date.now();
      if (st.venue && snap.venue_rev !== undefined && st.venue.rev !== undefined && snap.venue_rev !== st.venue.rev) reloadVenue();
      if (st.mode !== null && snap.mode !== st.mode) { resetSession(); toast('Switched to ' + (MODE_LABEL[snap.mode] || snap.mode) + '.'); }
      st.mode = snap.mode;
      const evId = snap.event ? snap.event.id || null : null;
      if (st.eventId !== undefined && evId !== st.eventId && snap.event) resetSession();   // a new event: a new session
      if (snap.event) st.eventId = evId;
      if (window.LocusTestTag) window.LocusTestTag.setNoise(snap.noise !== false);   // Move me: sigma 0 while Noise is off
      if (st.move && snap.mode !== 'realtime') stopMove();
      if (!standalone) {
        const tag = snap.follow || null;
        const waiting = st.move && Date.now() < st.moveGrace && tag !== st.moveTag;   // our follow is still on its way
        if (tag !== st.tag && !waiting) {
          if (st.move && tag !== st.moveTag) stopMove();                              // someone else is followed now
          st.tag = tag; resetSession();
        }
      }
      st.snap = snap;
      const sum = snap.summary;
      const ready = !!(st.tag && sum && sum.ready && sum.url);
      if (ready && !st.summaryReady) {
        st.summaryReady = true; st.summaryUrl = sum.url; st.summary = null; summaryKey = '';
        if (st.view !== 'picker' || standalone) { setView('summary'); toast('You left. Here is your summary.'); }
        loadSummary(sum.url);
      } else if (!ready && st.summaryReady) {
        st.summaryReady = false; st.summaryUrl = null; st.summary = null;
        if (st.view === 'summary') setView('map');
      }
      if (st.tag) {
        for (const e of snap.events || []) {
          if (!e || e.tag !== st.tag || !booth(e.booth_id)) continue;
          if (e.kind === 'arrive') {
            st.visits.push({ booth_id: e.booth_id, start: e.t, end: null });
            st.visited.add(e.booth_id);
            if (st.view === 'map') openBooth(e.booth_id, true);
          } else if (e.kind === 'leave') {
            const v = st.visits.slice().reverse().find(x => x.booth_id === e.booth_id && x.end === null);
            if (v) v.end = e.t;
            if (st.view === 'booth' && st.open === e.booth_id) {
              if (canFold()) { foldToMap(); toast('You left ' + boothName(e.booth_id) + '.'); }
            }
          }
        }
        // a visit already in progress when the phone connected (or an arrive missed while reconnecting)
        const t = me();
        if (t && t.booth && booth(t.booth) && !st.visits.some(v => v.booth_id === t.booth && v.end === null)) {
          st.visits.push({ booth_id: t.booth, start: null, end: null });
          st.visited.add(t.booth);
          if (st.firstFrame && st.view === 'map') openBooth(t.booth, true);
        }
        if (t) st.firstFrame = false;
        // the fog node's record of this visitor's visits in this event: complete after a reload or a reconnect
        if (Array.isArray(snap.visits) && snap.visits.length >= st.visits.filter(v => v.start !== null).length) {
          st.visits = snap.visits.filter(v => booth(v.booth_id)).map(v => ({ booth_id: v.booth_id, start: v.start, end: v.end }));
          if (t && t.booth && booth(t.booth) && !st.visits.some(v => v.booth_id === t.booth && v.end === null)) {
            st.visits.push({ booth_id: t.booth, start: null, end: null });
          }
          for (const v of st.visits) st.visited.add(v.booth_id);
        }
      }
      updateFreshness();
      renderSoon();
    }

    // A received frame can stop without the socket explicitly closing (e.g. an embedded monitor pauses).
    // Only the phone's locally observed receipt age is claimed; it is not a network or sensor timestamp.
    const ago = s => (s < 60 ? s + ' s' : Math.floor(s / 60) + ' min') + ' ago';
    function updateFreshness() {
      const age = st.lastFrameAt ? Math.max(0, Math.floor((Date.now() - st.lastFrameAt) / 1000)) : null;
      const offline = !st.connected;
      const delayed = age !== null && age >= 8;
      const label = age === null ? (offline ? 'Offline · no data yet' : 'Waiting for data')
        : offline ? 'Offline · updated ' + ago(age)
        : delayed ? 'Delayed · updated ' + ago(age)
        : age < 2 ? 'Live' : 'Updated ' + ago(age);
      if (el.fresh.textContent !== label) el.fresh.textContent = label;
      el.fresh.classList.toggle('is-stale', offline || delayed);
      el.fresh.classList.toggle('is-waiting', age === null);
    }

    // ------------------------------------------------ render
    function render() {
      renderHead();
      if (!st.venue) return;
      if (st.view === 'map') renderMap();
      else if (st.view === 'booth') renderBooth();
      else if (st.view === 'visits') renderVisits();
      else if (st.view === 'picker') renderPicker();
      else if (st.view === 'room') renderRoom();
      else if (st.view === 'summary') renderSummary();
      const n = st.visits.length;
      el.badge.hidden = !n;
      el.badge.textContent = n ? String(n) : '';
    }

    function renderHead() {
      updateFreshness();
      const s = st.snap;
      const fast = s && s.mode === 'simulation' && s.speed && (s.speed.requested || s.speed) > 1 ? (s.speed.requested || s.speed) : 0;
      el.mode.textContent = s ? (fast ? 'Simulation · ' + fast + '×' : (MODE_LABEL[s.mode] || s.mode)) : '…';
      el.mode.className = 'ph-mode' + (s && s.mode === 'realtime' ? ' is-rt' : '');
      const t = me();
      // who this phone is, short enough for the header row (a very narrow phone drops the word "Tag"; the icon says it);
      // where they are is the map's first line
      const gone = !t && st.summaryReady;          // left by the door: not missing, done (their summary is ready)
      const who = !st.tag ? (standalone ? 'No tag chosen' : 'Nobody followed')
        : '<span class="ph-who-k">Tag </span>' + esc(st.tag) + (t ? '' : gone ? ' · left' : ' · not seen');
      if (el.who.dataset.key !== who) { el.who.dataset.key = who; el.who.innerHTML = who; }
      el.who.classList.toggle('is-missing', !t && !gone);
      el.simchip.hidden = !(t && t.kind === 'simulated');
      if (standalone) {
        el.conn.hidden = st.connected;
        el.conn.textContent = 'Offline · reconnecting…';
      }
      const noise = 'UWB noise ' + (s && s.noise === false ? 'Off' : 'On');
      if (el.noise.textContent !== noise) el.noise.textContent = noise;
      const ev = s && s.event;
      const ended = !!(ev && ev.ended !== null && ev.ended !== undefined);
      el.ended.hidden = !ended;
      const eh = !ended ? '' : 'The event has ended.' + (st.summaryUrl
        ? ' <a class="ph-ended-link" href="' + esc(st.summaryUrl) + '" target="_blank" rel="noopener" title="Open your summary as a page you can keep.">Your summary</a>' : '');
      if (el.ended.dataset.key !== eh) { el.ended.dataset.key = eh; el.ended.innerHTML = eh; }
    }

    // map: static parts once per venue, then the dot and booth states per frame
    let mapBuilt = false, mapKey = '', nearKey = '', hotKey = '';
    let mapBig = false, mapM = null, win = null, vbKey = '', zoomNear = true;
    function renderHots() {
      const hots = (st.snap && st.snap.room && st.snap.room.hotspots) || [];
      if (st.highlightedHotspot >= hots.length) st.highlightedHotspot = -1;
      const k = JSON.stringify([st.highlightedHotspot, hots.map(h => [h.booth_id, h.outline])]);
      if (k === hotKey) return;
      hotKey = k;
      el.map.querySelector('.pm-hots').innerHTML = hots.map((h, i) =>
        '<polygon class="pm-hot' + (i === st.highlightedHotspot ? ' is-target' : '') + '" points="' +
        (h.outline || []).map(p => u(p[0]) + ',' + u(p[1])).join(' ') + '"><title>Crowded near ' +
        esc(h.booth_id ? boothName(h.booth_id) : 'here') + '</title></polygon>').join('');
    }
    function buildMap() {
      const v = st.venue;
      const m = MM.metrics(v);
      S = m.S;
      mapBig = m.big; mapM = m; win = null; vbKey = '';
      el.map.setAttribute('viewBox', MM.wholeBox(m).join(' '));
      let g = MM.floor(v, m) + MM.booths(v, m, { interactive: true });
      g += '<g class="pm-hots"></g>';
      g += '<g class="pm-me" hidden><circle r="46" class="pm-pulse"/><circle r="20" class="pm-dot"/></g>';
      el.map.innerHTML = g;
      el.venue.textContent = v.name || 'Tech Expo';
      el.zoom.hidden = !mapBig;
      mapBuilt = true;
      hotKey = '';
      el.glanceRoom.dataset.key = '';                // booth names may have changed with the layout
    }
    // a big venue: a window of 40 m that follows the visitor (re-centred when they near its edge), or the whole ground
    function placeView(dp) {
      if (!mapBig) return 1;
      const m = mapM;
      let box;
      if (!zoomNear || !dp) box = MM.wholeBox(m);
      else {
        const half = MM.WIN_M / 2;
        if (!win || Math.abs(dp[0] - win[0]) > 0.3 * MM.WIN_M || Math.abs(dp[1] - win[1]) > 0.25 * MM.WIN_M) win = [dp[0], dp[1]];
        box = MM.windowBox(m, win[0], win[1]);
      }
      const k = box.join(' ');
      if (k !== vbKey) { vbKey = k; el.map.setAttribute('viewBox', k); }
      el.zoom.textContent = zoomNear ? 'Show the whole ground' : 'Zoom to me';
      return MM.dotScale(m, box);
    }
    function renderMap() {
      if (!mapBuilt) buildMap();
      const t = me(), p = myPos();
      const dot = el.map.querySelector('.pm-me');
      const lp = st.move && TT() && st.tag ? TT().get(st.tag) : null;     // while moving, the dot follows the finger
      const dp = lp || p;
      const z = placeView(dp);                                   // 1 in a room; on a big venue the dot keeps its on-screen size
      if (dp) {
        dot.removeAttribute('hidden');
        dot.setAttribute('transform', 'translate(' + u(dp[0]) + ' ' + u(dp[1]) + ')' + (z !== 1 ? ' scale(' + z.toFixed(2) + ')' : ''));
        dot.classList.toggle('is-sim', !!t && t.kind === 'simulated');
      } else dot.setAttribute('hidden', '');
      renderHots();
      renderMove();
      // the first line: where you are and how full the room is; a crowd alert only when there is one
      const r = st.snap && st.snap.room || {};
      const hots = Array.isArray(r.hotspots) ? r.hotspots : [];
      const n = Number.isInteger(r.people) && r.people >= 0 ? r.people : null;
      el.glanceTitle.textContent = !st.tag ? (standalone ? 'Choose who you are' : 'Nobody followed yet')
        : !p ? 'Location not available'
        : t && t.booth ? 'You\'re at ' + boothName(t.booth) : 'You\'re in the event hall';
      el.glanceMeta.textContent = !st.snap ? 'Waiting for the room…'
        : (n === null ? 'Room count unavailable' : n + (n === 1 ? ' person' : ' people') + ' in the room') +
          (r.busyness ? ' · ' + r.busyness : '');
      el.glance.classList.toggle('is-here', !!(p && t && t.booth));
      const ak = hots.length + '|' + hots.map(h => h.booth_id || '').join(',');
      if (el.glanceRoom.dataset.key !== ak) {
        el.glanceRoom.dataset.key = ak;
        el.glanceRoom.hidden = !hots.length;
        const where = [...new Set(hots.map(h => h.booth_id ? boothName(h.booth_id) : 'the middle of the room'))];
        el.glanceRoom.innerHTML = !hots.length ? '' : icon('alert', 'ph-alert-ic') +
          '<span class="ph-glance-alert"><strong>' + (hots.length === 1 ? 'Crowded spot' : hots.length + ' crowded spots') + '</strong>' +
          '<span>near ' + esc(where.join(', ')) + '</span></span><span class="ph-row-arrow" aria-hidden="true">›</span>';
      }
      el.fix.textContent = !st.tag ? (standalone ? '' : 'Select a person on the organizer monitor to follow.')
        : !t ? 'Waiting for this tag to send a position…'
        : !p ? 'No position available for your tag right now.'
        : 'Tap a booth to see what is on there.';

      const here = t && t.booth;
      const k = (here || '') + '|' + [...st.visited].sort().join(',');
      if (k !== mapKey) {
        mapKey = k;
        el.map.querySelectorAll('.pm-booth').forEach(g => {
          const bid = g.getAttribute('data-booth');
          g.classList.toggle('is-here', bid === here);
          g.classList.toggle('is-visited', st.visited.has(bid));
        });
      }

      const stats = new Map((st.snap && st.snap.booths || []).map(b => [b.id, b]));
      const rows = st.venue.booths.map(b => ({ b, d: p ? distToRect(p, b.area) : null, stat: stats.get(b.id) || {} }));
      if (p) rows.sort((a, b) => (a.b.id === here ? -1 : b.b.id === here ? 1 : a.d - b.d));
      const nk = JSON.stringify([st.showAllNearby, !!p, rows.map(r => [r.b.id,
        r.d === null ? null : Math.round(r.d * 2) / 2, st.visited.has(r.b.id), r.stat.people, r.stat.queue, r.stat.wait_min])]);
      if (nk === nearKey) return;
      nearKey = nk;
      const visible = p && !st.showAllNearby ? rows.slice(0, 3) : rows;
      el.near.innerHTML = !p ? '<li class="ph-near-empty">Nearby booths show up here once your position is known.</li>' :
        visible.map(({ b, d, stat }) => {
          const dist = b.id === here ? '<span class="ph-dist is-here">You\'re here</span>'
            : '<span class="ph-dist">' + (d < 0.25 ? 'Next to you' : (Math.round(d * 2) / 2).toFixed(1) + ' m') + '</span>';
          const context = busyText(stat, 'there');
          return '<li><button type="button" class="ph-row ph-near-row" data-open="' + esc(b.id) + '">' +
            '<span class="ph-row-main"><strong>' + esc(b.name) + '</strong><small>' + esc(b.category_label) +
            (st.visited.has(b.id) ? ' · <span class="ph-ok">Visited</span>' : '') + '</small>' +
            '<small class="ph-queue-info">' + esc(context) + '</small></span>' +
            '<span class="ph-row-side">' + dist + '<span class="ph-row-arrow" aria-hidden="true">›</span></span></button></li>';
        }).join('');
      el.nearMore.hidden = !p || rows.length <= 3;
      el.nearMore.textContent = st.showAllNearby ? 'Show nearest three' : 'Show all ' + rows.length + ' booths';
    }

    // booth card: built once per open (so typing is never interrupted), live parts refreshed by key
    let boothBuiltFor = null, liveKey = '', binfo = null;
    function buildBooth() {
      const b = booth(st.open);
      if (!b) return;
      boothBuiltFor = st.open;
      st.showAllReviews = false;
      liveKey = '';
      const d = st.drafts[b.id] || (st.drafts[b.id] = { stars: 0, text: '' });
      // What it is and how busy it is first, then what you can do there, then the booth's own details and the feed.
      el.vBooth.innerHTML =
        '<button type="button" class="ph-back">' + icon('back') + '<span>Map</span></button>' +
        '<div class="ph-here" hidden>' + icon('pin') + '<span>You\'re at <strong>' + esc(b.name) + '</strong></span></div>' +
        '<div class="ph-card ph-card-head"><span class="ph-cat">' + esc(b.category_label) + '</span>' +
          '<h3>' + esc(b.name) + '</h3><div class="ph-card-meta"><span class="ph-rating"></span><span class="ph-vbadge"></span></div>' +
          '<p class="ph-desc">' + esc(b.description) + '</p>' +
          '<p class="ph-fact ph-busy-now" title="How many people are at this booth right now, and how many wait beside it. Only counts, never who."></p>' +
          (b.offer ? '<p class="ph-fact ph-offer">' + icon('gift') + '<span><strong>Offer:</strong> ' + esc(b.offer) + '</span></p>' : '') +
        '</div>' +
        '<p class="ph-gate" hidden>' + icon('info') + '<span>Rating and photos open after your visit: stand at the booth for a few seconds.</span></p>' +
        '<div class="ph-actions"><button type="button" class="ph-btn ph-rate" aria-expanded="false">Rate &amp; review</button>' +
          '<label class="ph-btn ph-btn-alt ph-photo-btn"><input type="file" accept="image/*" capture="environment" class="ph-file"><span>Add photo</span></label></div>' +
        '<p class="ph-msg ph-photo-msg" role="status" aria-live="polite"></p>' +
        '<form class="ph-form" hidden novalidate>' +
          '<div class="ph-stars" role="radiogroup" aria-label="Your rating">' +
            [1, 2, 3, 4, 5].map(n => '<button type="button" role="radio" data-star="' + n + '" aria-checked="false" aria-label="' + n + ' star' + (n > 1 ? 's' : '') + '">' + STAR + '</button>').join('') +
          '</div>' +
          '<textarea class="ph-text" maxlength="' + MAX_TEXT + '" rows="3" placeholder="What did you think? (optional)" aria-label="Your review"></textarea>' +
          '<div class="ph-form-row"><span class="ph-count">0 / ' + MAX_TEXT + '</span><button type="submit" class="ph-btn ph-post">Post review</button></div>' +
          '<p class="ph-msg ph-review-msg" role="status" aria-live="polite"></p>' +
        '</form>' +
        '<section class="ph-card ph-about" aria-label="About ' + esc(b.name) + '"><h4 class="ph-card-title">About the booth</h4>' +
          '<div class="ph-binfo"></div></section>' +
        '<div class="ph-section-head"><h4 class="ph-h">Photos</h4><span class="ph-photo-count"></span></div><div class="ph-photos"></div>' +
        '<div class="ph-section-head ph-review-head"><h4 class="ph-h">Reviews</h4><span class="ph-review-count" aria-live="off"></span></div>' +
        '<ul class="ph-reviews"></ul><button type="button" class="ph-reviews-more" aria-expanded="false" hidden title="Show every recent review of this booth, or only the latest three."></button>';
      if (binfo) binfo.destroy();
      binfo = window.LocusBooth ? window.LocusBooth.mount(el.vBooth.querySelector('.ph-binfo'), b, { clock: st.snap && st.snap.clock }) : null;
      const text = el.vBooth.querySelector('.ph-text');
      text.value = d.text;
      syncForm();
    }
    function syncForm() {
      const b = booth(st.open);
      if (!b) return;
      const d = st.drafts[b.id];
      const form = el.vBooth.querySelector('.ph-form');
      form.hidden = !st.showForm;
      el.vBooth.querySelector('.ph-rate').setAttribute('aria-expanded', String(st.showForm));
      el.vBooth.querySelectorAll('[data-star]').forEach(s => {
        const n = Number(s.dataset.star);
        s.classList.toggle('is-on', n <= d.stars);
        s.setAttribute('aria-checked', String(n === d.stars));
      });
      el.vBooth.querySelector('.ph-count').textContent = d.text.length + ' / ' + MAX_TEXT;
      el.vBooth.querySelector('.ph-post').disabled = st.reviewBusy;
      el.vBooth.querySelector('.ph-post').textContent = st.reviewBusy ? 'Posting…' : 'Post review';
      const pb = el.vBooth.querySelector('.ph-photo-btn');
      pb.classList.toggle('is-busy', st.photoBusy);
      el.vBooth.querySelector('.ph-file').disabled = st.photoBusy;
    }
    function renderBooth() {
      if (boothBuiltFor !== st.open) buildBooth();
      const b = booth(st.open);
      if (!b) return;
      const t = me();
      const here = !!t && t.booth === b.id;
      const s = st.snap || {};
      const bs = (s.booths || []).find(x => x.id === b.id) || {};
      const items = (s.feed || []).filter(f => f && f.booth_id === b.id);
      if (binfo) binfo.update(s.clock || null);   // the countdown, Now speaking and the captions follow the event clock
      const k = [bs.people, bs.queue, bs.wait_min, here, st.visited.has(b.id), bs.stars_avg, bs.stars_n, items.map(f => f.id + (isMine(f) ? 'm' : '')).join(',')].join('|');
      if (k === liveKey) return;
      liveKey = k;
      const pc = fin(bs.people) ? Math.max(0, Math.round(bs.people)) : null, qc = fin(bs.queue) ? Math.max(0, Math.round(bs.queue)) : 0;
      const busyNow = pc === null && !qc ? 'no live count'
        : (!pc && !qc ? 'nobody' : (pc || 0) + (pc === 1 ? ' person' : ' people')) +
          (qc ? ' · ' + qc + ' waiting' + (fin(bs.wait_min) && bs.wait_min > 0 ? ', about ' + Math.round(bs.wait_min) + ' min' : '') : pc ? ' · no queue' : '');
      el.vBooth.querySelector('.ph-busy-now').innerHTML = icon('people') + '<span><strong>At the booth now:</strong> ' + esc(busyNow) + '</span>';
      el.vBooth.querySelector('.ph-here').hidden = !here;
      const visited = st.visited.has(b.id);
      const vb = el.vBooth.querySelector('.ph-vbadge');
      vb.className = 'ph-vbadge ' + (here ? 'is-here' : visited ? 'is-visited' : 'is-not');
      vb.textContent = here ? 'Visiting now' : visited ? 'Visited' : 'Not visited yet';
      // Reviews and photos are visit-gated by the fog node. This phone only knows the visits it has seen, so it
      // explains the rule instead of locking the buttons (a visit from before the phone opened still counts).
      el.vBooth.querySelector('.ph-gate').hidden = here || visited;
      el.vBooth.querySelector('.ph-actions').classList.toggle('is-soft', !here && !visited);
      el.vBooth.querySelector('.ph-rating').innerHTML = fin(bs.stars_avg)
        ? '<span class="ph-star">' + STAR + '</span> <strong>' + bs.stars_avg.toFixed(1) + '</strong> <small>(' + (bs.stars_n | 0) + (bs.stars_n === 1 ? ' review' : ' reviews') + ')</small>'
        : '<small class="ph-muted">No ratings yet</small>';
      const photos = items.filter(f => f.type === 'photo' && typeof f.url === 'string' && PHOTO_URL.test(f.url));
      el.vBooth.querySelector('.ph-photo-count').textContent = photos.length ? Math.min(photos.length, 12) + (photos.length === 1 ? ' photo' : ' photos') : '';
      el.vBooth.querySelector('.ph-photos').innerHTML = photos.length
        ? photos.slice(0, 12).map(f => '<a href="' + esc(f.url) + '" target="_blank" rel="noopener" title="Open this photo full size."><img src="' + esc(f.url) + '" alt="Photo at ' + esc(b.name) + (isMine(f) ? ' (yours)' : '') + '" loading="lazy"></a>').join('')
        : '<p class="ph-muted">No photos yet.</p>';
      const reviews = items.filter(f => f.type === 'review');
      const count = Math.min(reviews.length, 15);
      const shown = st.showAllReviews ? count : Math.min(3, count);
      el.vBooth.querySelector('.ph-review-count').textContent = count ? count + (count === 1 ? ' review' : ' reviews') : '';
      el.vBooth.querySelector('.ph-reviews').innerHTML = reviews.length
        ? reviews.slice(0, shown).map(f => {
          const n = Math.max(0, Math.min(5, Math.round(Number(f.stars) || 0)));
          return '<li><div class="ph-rev-top"><span class="ph-stars-ro" aria-label="' + n + ' of 5 stars">' + STAR.repeat(n) + '<span>' + STAR.repeat(5 - n) + '</span></span>' +
            '<small>' + (isMine(f) ? 'You' : 'A visitor') + ' · ' + esc(clock(f.t)) + '</small></div>' +
            (f.text ? '<p>' + esc(f.text) + '</p>' : '') + '</li>';
        }).join('')
        : '<li class="ph-muted">No reviews yet. Be the first.</li>';
      const more = el.vBooth.querySelector('.ph-reviews-more');
      more.hidden = count <= 3;
      more.setAttribute('aria-expanded', String(st.showAllReviews));
      more.textContent = st.showAllReviews ? 'Show fewer reviews ↑' : 'View all ' + count + ' reviews ↓';
    }

    let visitsKey = '';
    function renderVisits() {
      const k = (st.mode || '') + '|' + st.visits.map(v => v.booth_id + v.start + '-' + v.end).join(',') + '|' + (st.tag || '');
      if (k === visitsKey) return;
      visitsKey = k;
      const list = st.visits.slice().reverse();
      const n = new Set(st.visits.map(v => v.booth_id)).size;
      el.vVisits.innerHTML = '<h3 class="ph-title">My visits</h3>' +
        '<p class="ph-muted ph-lead">' + (list.length ? n + (n === 1 ? ' booth' : ' booths') + ' so far. ' : '') +
          'Booths you stopped at since you opened this page; tap one to see it again.</p>' +
        (list.length ? '<ul class="ph-visits">' + list.map(v => {
          const stay = fin(v.start) && fin(v.end) ? Math.max(0, Math.round(v.end - v.start)) : null;
          const when = v.end === null
            ? '<span class="ph-now">Here now</span>' + (fin(v.start) ? ' since ' + esc(clock(v.start)) : '')
            : (fin(v.start) ? 'At ' + esc(clock(v.start)) : 'Left at ' + esc(clock(v.end))) + (stay !== null ? ' · stayed ' + esc(dur(stay)) : '');
          return '<li><button type="button" class="ph-row" data-open="' + esc(v.booth_id) + '">' + icon(v.end === null ? 'pin' : 'check', 'ph-row-ic') +
            '<span class="ph-row-main"><strong>' + esc(boothName(v.booth_id)) + '</strong>' +
            '<small>' + when + '</small></span><span class="ph-row-arrow" aria-hidden="true">›</span></button></li>';
        }).join('') + '</ul>'
          : '<div class="ph-empty">' + icon('pin', 'ph-empty-ic') + '<strong>No visits yet</strong><span>Stand in front of a booth for a few seconds: its card opens by itself and the visit shows here.</span></div>');
    }

    // The phone never lists other people, in any mode: it asks for the id of your own tag. In Simulation the organizer's
    // "Open as this visitor" link opens this page with the tag already set.
    let pickerKey = '';
    const knownTags = () => (st.snap ? st.snap.tags.map(t => t.tag) : []).concat(st.tag ? [st.tag] : []);
    function renderPicker() {
      const loaded = !!st.snap;
      const canNew = canMove();
      const sim = !!(st.snap && st.snap.mode === 'simulation');
      const k = (loaded ? 1 : 0) + (canNew ? 'm' : '') + (sim ? 's' : '');
      if (k === pickerKey) return;
      pickerKey = k;
      // The picker is rebuilt when Move me becomes available (the first frame); keep a tag id typed before that.
      const oldField = el.vPicker.querySelector('#ph-tag-id');
      const kept = oldField ? { value: oldField.value, focused: document.activeElement === oldField,
        start: oldField.selectionStart, end: oldField.selectionEnd } : null;
      el.vPicker.innerHTML = '<div class="ph-picker-head">' + icon('tag', 'ph-picker-ic') + '<h3 class="ph-title">Who are you?</h3>' +
        '<p class="ph-muted ph-lead">Enter the id of the tag you are wearing. This phone only follows your own tag; the organizer\'s monitor does not change.</p></div>' +
        '<form class="ph-card ph-tag-form" novalidate><label class="ph-label" for="ph-tag-id">Your tag id</label>' +
          '<input id="ph-tag-id" class="ph-input" type="text" maxlength="32" autocomplete="off" autocapitalize="characters" spellcheck="false" ' +
          'aria-describedby="ph-tag-hint" title="Type the id printed on the tag you are wearing." placeholder="e.g. A1">' +
          '<p id="ph-tag-hint" class="ph-hint">It is printed on your tag (for example A1). For privacy this phone does not list the people in the room.' +
          (sim ? ' In the Simulation nobody wears a real tag: the organizer opens a simulated visitor\'s phone for you, with "Open as this visitor" or a QR code.' : '') + '</p>' +
          '<p class="ph-tag-err" role="alert" hidden>Enter your tag id (1 to 32 characters).</p>' +
          '<button type="submit" class="ph-btn ph-tag-go" title="Show your own tag on this phone.">Show my tag</button></form>' +
        (canNew ? '<p class="ph-or"><span>or</span></p><p class="ph-muted ph-or-note">No tag with you? Use a test tag.</p>' +
          '<button type="button" class="ph-row ph-move-new" data-move-new title="Make a new test tag and drag your own dot on the map (Real-time only)."><span class="ph-row-main"><strong>Move me</strong><small>Make a test tag and drag your own dot on the map</small></span>' +
          '<span class="ph-row-arrow" aria-hidden="true">›</span></button>' : '');
      const field = el.vPicker.querySelector('#ph-tag-id');
      if (field && kept) {
        field.value = kept.value;
        if (kept.focused) { field.focus(); try { field.setSelectionRange(kept.start, kept.end); } catch (_) { /* not a text field */ } }
      }
    }

    // ------------------------------------------------ Room: busyness, estimated air, crowds to avoid, the way out
    let roomKey = '', roomReady = false, airAssumptionsKey = '', roomHotsKey = '';
    function renderRoom() {
      const r = st.snap && st.snap.room;
      if (!r) {
        if (roomKey !== '-') {
          roomKey = '-'; roomReady = false;
          el.vRoom.innerHTML = '<h3 class="ph-title">Room status</h3><p class="ph-muted">Waiting for room information…</p>';
        }
        return;
      }
      if (!roomReady) {
        roomReady = true; roomKey = ''; airAssumptionsKey = ''; roomHotsKey = '';
        // This DOM is stable across frames, so a user reading the open assumptions
        // disclosure does not lose focus or scroll position during streaming.
        el.vRoom.innerHTML =
          '<div class="ph-room-heading"><h3 class="ph-title">Room status</h3>' +
            '<p class="ph-busy" title="How full the room is right now, counted from the tags in it."></p>' +
            '<p class="ph-room-coverage"></p></div>' +
          '<section class="ph-card ph-airbox" aria-label="Estimated air">' +
            '<div class="ph-air-head"><span class="ph-air"></span><span class="ph-est"></span></div>' +
            '<div class="ph-air-stats">' +
              '<div class="ph-air-stat"><span class="ph-metric-label">CO₂</span>' +
                '<div class="ph-metric-value"><span class="ph-air-number ph-co2"></span><span class="ph-metric-unit">ppm</span></div></div>' +
              '<div class="ph-air-stat"><span class="ph-metric-label">Temperature</span>' +
                '<div class="ph-metric-value"><span class="ph-air-number ph-temp"></span><span class="ph-metric-unit">°C</span></div></div></div>' +
            '<p class="ph-air-note"></p>' +
            '<details class="ph-air-details"><summary>How is this estimated?</summary>' +
              '<ul class="ph-assumptions"></ul></details></section>' +
          '<div class="ph-section-head"><h4 class="ph-h">Crowded spots</h4><span class="ph-section-sub">Experimental</span></div>' +
          '<ul class="ph-avoid"></ul>' +
          '<h4 class="ph-h">Nearest exit</h4><p class="ph-card ph-exit"></p>' +
          '<p class="ph-exit-note">A straight-line distance, not a planned evacuation route.</p>';
      }
      const a = r.air || {}, p = myPos(), hots = Array.isArray(r.hotspots) ? r.hotspots : [];
      let ex = r.exit || {};
      if (p && Array.isArray(r.exits) && r.exits.length > 1) {
        ex = r.exits.reduce((m, e) => Math.hypot(p[0] - e.x, p[1] - e.y) < Math.hypot(p[0] - m.x, p[1] - m.y) ? e : m, r.exits[0]);
      }
      let dist = ex.distance_m;
      if (!fin(dist) && p && fin(ex.x) && fin(ex.y)) dist = Math.round(Math.hypot(p[0] - ex.x, p[1] - ex.y) * 10) / 10;
      const label = String(a.air || '');
      const cls = ['ok', 'stuffy', 'poor'].includes(label.toLowerCase()) ? label.toLowerCase() : 'unknown';
      const n = Number.isInteger(r.people) && r.people >= 0 ? r.people : null;
      el.vRoom.querySelector('.ph-busy').textContent = String(r.busyness || 'Unknown') + ' · ' +
        (n === null ? 'count unavailable' : n + (n === 1 ? ' person' : ' people') + ' here');
      el.vRoom.querySelector('.ph-room-coverage').textContent = st.mode === 'simulation'
        ? 'Counted from the simulated visitors in the room.'
        : 'Counted from the tags in the room; people without a tag are not included.';
      const airTag = el.vRoom.querySelector('.ph-air');
      airTag.textContent = 'Air: ' + (label || 'unavailable');
      airTag.className = 'ph-air is-' + cls;
      el.vRoom.querySelector('.ph-co2').textContent = fin(a.co2_ppm) ? '≈ ' + Math.round(a.co2_ppm) : '—';
      el.vRoom.querySelector('.ph-temp').textContent = fin(a.temp_c) ? '≈ ' + a.temp_c.toFixed(1) : '—';
      el.vRoom.querySelector('.ph-air-note').textContent =
        'Worked out from how many people are in the room and how it is aired; not a sensor reading or a safety check.' +
        (st.mode === 'simulation' ? '' : ' People without a tag are not counted.');
      const assumptions = Array.isArray(a.assumptions) ? a.assumptions : [];
      const ak = JSON.stringify(assumptions);
      if (ak !== airAssumptionsKey) {
        airAssumptionsKey = ak;
        el.vRoom.querySelector('.ph-assumptions').innerHTML = assumptions.length
          ? assumptions.map(x => '<li>' + esc(x) + '</li>').join('')
          : '<li>Model assumptions are unavailable for this frame.</li>';
        const est = el.vRoom.querySelector('.ph-est');      // the model in one hover, for whoever wonders how
        est.textContent = 'Estimate';
        est.title = 'Estimated, not measured. ' + (assumptions.length ? assumptions.join(' ') : 'The model assumptions are unavailable for this frame.');
      }
      const hk = JSON.stringify(hots.map(h => [h.booth_id, h.outline]));
      if (hk !== roomHotsKey) {
        roomHotsKey = hk;
        el.vRoom.querySelector('.ph-avoid').innerHTML = hots.length
          ? hots.map((h, i) => '<li><button type="button" class="ph-hotlink" data-hotspot-index="' + i + '" title="Show this crowded spot on the map.">' +
            icon('alert', 'ph-alert-ic') + '<span class="ph-hot-text"><strong>Crowded near ' + esc(h.booth_id ? boothName(h.booth_id) : 'the middle of the room') + '</strong>' +
            '<span>Show on map</span></span><span class="ph-row-arrow" aria-hidden="true">›</span></button></li>').join('')
          : '<li class="ph-calm">' + icon('check') + '<span>No crowded spots right now.</span></li>';
      }
      const exitHtml = icon('exit') + '<span><strong>Door at the ' + esc(doorWhere(ex)) + '</strong>' +
        (fin(dist) && p ? '<span>' + dist.toFixed(1) + ' m from you</span>' : '<span>The distance shows once your position is known.</span>') + '</span>';
      const exitEl = el.vRoom.querySelector('.ph-exit');
      if (exitEl.dataset.key !== exitHtml) { exitEl.dataset.key = exitHtml; exitEl.innerHTML = exitHtml; }
      roomKey = 'ready';
    }

    // ------------------------------------------------ Summary: after this person left by the door
    let summaryKey = '';
    async function loadSummary(url) {
      const jsonUrl = url.replace(/\.html(\?|$)/, '.json$1');
      for (let i = 0; i < 3 && st.summaryUrl === url && !st.summary; i++) {
        try {
          const r = await fetch(jsonUrl);
          if (r.ok) { const data = await r.json(); if (st.summaryUrl === url) { st.summary = data; summaryKey = ''; render(); } return; }
        } catch (_) { /* retried */ }
        await new Promise(res => setTimeout(res, 1000));
      }
    }
    function renderSummary() {
      const k = (st.summaryUrl || '') + '|' + (st.summary ? 1 : 0);
      if (k === summaryKey) return;
      summaryKey = k;
      const s = st.summary;
      const booths = s && Array.isArray(s.booths) ? s.booths : [];
      const venue = (s && s.meta && s.meta.venue) || '';
      el.vSummary.innerHTML = '<h3 class="ph-title">Your summary</h3>' +
        (!st.summaryUrl ? '<p class="ph-muted">No summary yet. It appears when you leave by the door.</p>'
          : !s ? '<p class="ph-muted">Loading your summary…</p>'
          : '<p class="ph-muted ph-lead">Thanks for visiting' + (venue ? ' ' + esc(venue) : '') + '.' +
              (s.meta && fin(s.meta.left_at) ? ' You left at ' + esc(clock(s.meta.left_at)) + '.' : '') + '</p>' +
            '<div class="ph-stats"><div class="ph-card ph-stat"><span>Time in the room</span><strong>' + esc(dur(s.total_s)) + '</strong></div>' +
            '<div class="ph-card ph-stat"><span>Distance walked</span><strong>' + (fin(s.distance_m) ? esc(s.distance_m.toFixed(1)) + ' m' : '—') + '</strong></div></div>' +
            '<h4 class="ph-h">Booths you visited</h4><ul class="ph-sum-booths">' + (booths.length
              ? booths.map(b => '<li>' + icon('check') + '<strong>' + esc(b.name) + '</strong><span>' + esc(dur(b.seconds)) + '</span></li>').join('')
              : '<li class="ph-muted">You did not stop at a booth.</li>') + '</ul>') +
        (st.summaryUrl ? '<a class="ph-btn ph-summary-link" href="' + esc(st.summaryUrl) + '" target="_blank" rel="noopener" title="Open your summary as a page you can download and keep.">Open and save my summary</a>' : '');
    }

    // ------------------------------------------------ Move me (Real-time only): a test tag you drag on this map
    // The page keeps the true position and posts noisy samples of it (testtag.js, source "test", kind "actual").
    // For a TEST# tag it keeps sending while Move me is on. For any other tag (a real kit, a simulated person) it
    // sends only while the finger is down, so the kit takes over again as soon as you let go.
    const TT = () => window.LocusTestTag || null;
    const canMove = () => !!(TT() && st.snap && st.snap.mode === 'realtime' && st.snap.sources && st.snap.sources.actual);
    function renderMove() {
      const rt = !!(st.snap && st.snap.mode === 'realtime');
      const can = canMove();
      el.moveWrap.hidden = !(can || st.move);
      el.moveCb.disabled = !can && !st.move;
      el.moveCb.checked = st.move;
      el.map.classList.toggle('is-moving', st.move);
      el.moveNote.textContent = st.move
        ? (TT().isTestName(st.moveTag) ? 'Drag on the map to move ' + st.moveTag + '.' : 'Drag on the map. While you hold it, this replaces the position of ' + st.moveTag + '.')
        : !TT() ? 'Not available on this page.'
        : !rt ? 'Real-time only.'
        : !can ? 'Turn Actual on in the monitor to use this.' : '';
    }
    const startSpot = () => {
      const v = st.venue;
      if (v && window.LocusLayoutDraw) {   // just inside the first entrance
        const d = LocusLayoutDraw.doorsOf(v, v.room.width, v.room.depth).find(x => x.role !== 'exit');
        if (d) return d.pt((d.a + d.b) / 2, 0.5);
      }
      const d = v && Array.isArray(v.door) ? v.door : [7.5, 8.5];
      return [(d[0] + d[1]) / 2, 0.5];   // the door is an x range on y=0
    };
    async function startMove(newTag) {
      if (!canMove() || !st.venue) { renderMove(); return; }
      const T = TT();
      T.setRoom(st.venue.room.width, st.venue.room.depth);
      let tag = st.tag;
      if (!tag || newTag) {                         // no tag yet: make the next free TEST#
        tag = T.nextName(knownTags());
        const [x, y] = startSpot();
        T.set(tag, x, y, 'phone');
        st.moveTag = tag; st.move = true; st.moveGrace = Date.now() + 2500;
        if (standalone) {
          setTag(tag);
          try { const url = new URL(location.href); url.searchParams.set('tag', tag); history.replaceState(null, '', url); } catch (_) { /* the tag still works for this page */ }
          setView('map');
        } else {
          await T.flush();                          // the hub knows the tag before it is asked to follow it
          try { await (opts.source || window.LocusDemo).control('follow', { tag }); } catch (_) { /* the monitor shows the error */ }
          st.tag = tag; resetSession();
        }
      } else {
        st.moveTag = tag; st.move = true;
        if (T.isTestName(tag)) {                    // keep sending from where the tag is now: no jump
          const cur = T.get(tag) || myPos() || startSpot();
          T.set(tag, cur[0], cur[1], 'phone');
        } else toast(tag + ' is a kit tag: your drag overrides it while you hold it.');
      }
      render();
    }
    function stopMove() {
      const tag = st.moveTag;
      st.move = false; st.moveTag = null; st.dragging = false;
      if (tag && TT()) TT().release(tag, 'phone');
      if (el && el.moveCb) renderMove();
    }
    function mapPoint(e) {
      const ctm = el.map.getScreenCTM();
      if (!ctm || !st.venue) return null;
      const pt = el.map.createSVGPoint();
      pt.x = e.clientX; pt.y = e.clientY;
      const m = pt.matrixTransform(ctm.inverse());
      return TT().place(m.x / S, m.y / S);
    }
    function moveTo(e) {
      const p = mapPoint(e);
      if (p && st.moveTag) { TT().set(st.moveTag, p[0], p[1], 'phone'); renderMap(); }
    }
    el.map.addEventListener('pointerdown', e => {
      if (!st.move || e.button > 0 || !st.moveTag) return;
      st.dragging = true;
      try { el.map.setPointerCapture(e.pointerId); } catch (_) { /* pointer already gone */ }
      e.preventDefault();
      moveTo(e);
    });
    el.map.addEventListener('pointermove', e => { if (st.move && st.dragging) moveTo(e); });
    const endMove = () => {
      if (!st.dragging) return;
      st.dragging = false;
      if (st.move && st.moveTag && TT() && !TT().isTestName(st.moveTag)) {   // a kit tag is only overridden while held
        TT().release(st.moveTag, 'phone');
      }
    };
    el.map.addEventListener('pointerup', endMove);
    el.map.addEventListener('pointercancel', endMove);
    el.map.addEventListener('lostpointercapture', endMove);
    el.zoom.addEventListener('click', () => { zoomNear = !zoomNear; win = null; renderMap(); });
    el.moveCb.addEventListener('change', () => { if (el.moveCb.checked) startMove(false); else { stopMove(); render(); } });

    // ------------------------------------------------ actions
    async function postReview() {
      const b = booth(st.open);
      if (!b || st.reviewBusy) return;
      const d = st.drafts[b.id];
      const msg = el.vBooth.querySelector('.ph-review-msg');
      const say = (text, bad) => { msg.textContent = text; msg.classList.toggle('is-error', !!bad); };
      if (!st.tag) { say('Pick who you are first.', true); return; }
      if (!(d.stars >= 1 && d.stars <= 5)) { say('Choose 1 to 5 stars.', true); return; }
      if (d.text.length > MAX_TEXT) { say('Keep it to ' + MAX_TEXT + ' characters.', true); return; }
      st.reviewBusy = true; syncForm(); say('');
      const bid = b.id;
      let status = 0, data = null;
      try {
        const r = await fetch('/api/demo/review', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ tag: st.tag, booth_id: bid, stars: d.stars, text: d.text }),
        });
        status = r.status;
        try { data = await r.json(); } catch (_) { /* empty */ }
      } catch (_) { status = 0; }
      st.reviewBusy = false;
      if (boothBuiltFor !== bid) return;          // the card closed meanwhile
      syncForm();
      if (status >= 200 && status < 300) {
        st.visited.add(bid);
        st.drafts[bid] = { stars: 0, text: '' };
        el.vBooth.querySelector('.ph-text').value = '';
        st.showForm = false; syncForm(); liveKey = '';
        el.vBooth.querySelector('.ph-photo-msg').textContent = '';
        const pm = el.vBooth.querySelector('.ph-photo-msg');
        pm.classList.remove('is-error'); pm.textContent = 'Thanks! Your review is posted.';
      } else {
        say(errorText(status, detailOf(data), 'review'), true);
      }
      render();
    }

    async function uploadPhoto(file) {
      const b = booth(st.open);
      if (!b || st.photoBusy) return;
      const bid = b.id;
      const msg = el.vBooth.querySelector('.ph-photo-msg');
      const say = (text, bad) => { if (boothBuiltFor === bid) { msg.textContent = text; msg.classList.toggle('is-error', !!bad); } };
      if (!st.tag) { say('Pick who you are first.', true); return; }
      st.photoBusy = true; syncForm(); say('Preparing photo…');
      let status = 0, data = null;
      try {
        const blob = await preparePhoto(file);
        if (blob.size > MAX_PHOTO_BYTES) status = 413;
        else {
          const b64 = await blobToBase64(blob);
          say('Uploading ' + (blob.size / 1048576).toFixed(1) + ' MB…');
          const res = await postPhoto({ tag: st.tag, booth_id: bid, jpeg_base64: b64 },
            f => say('Uploading… ' + Math.round(f * 100) + '%'));
          status = res.status; data = res.data;
        }
      } catch (_) { status = 422; data = { detail: 'That file is not a photo this browser can read.' }; }
      st.photoBusy = false;
      if (boothBuiltFor === bid) {
        syncForm();
        el.vBooth.querySelector('.ph-file').value = '';
      }
      if (status >= 200 && status < 300) { st.visited.add(bid); liveKey = ''; say('Photo added.'); }
      else say(errorText(status, detailOf(data), 'photo'), true);
      render();
    }

    // ------------------------------------------------ wiring
    root.addEventListener('click', e => {
      const t = e.target;
      if (t.closest('[data-move-new]')) { startMove(true); return; }
      if (t.closest('.ph-tech-btn')) {
        const open = el.tech.hidden;
        el.tech.hidden = !open;
        el.techBtn.setAttribute('aria-expanded', String(open));
        return;
      }
      if (t.closest('.ph-glance-room')) { setView('room'); roomKey = ''; render(); return; }
      if (t.closest('.ph-near-more')) { st.showAllNearby = !st.showAllNearby; nearKey = ''; render(); return; }
      if (t.closest('.ph-reviews-more')) { st.showAllReviews = !st.showAllReviews; liveKey = ''; render(); return; }
      const hot = t.closest('[data-hotspot-index]');
      if (hot) {
        const hots = st.snap && st.snap.room && st.snap.room.hotspots || [];
        const index = Number(hot.getAttribute('data-hotspot-index'));
        if (!Number.isInteger(index) || index < 0 || index >= hots.length) return;
        st.highlightedHotspot = index;
        hotKey = '';
        setView('map');
        render();
        toast('The crowded spot is marked in red on the map.');
        return;
      }
      if (st.move && t.closest('.ph-map')) return;     // a drag on the map is not a tap on a booth
      const open = t.closest('[data-open]');
      if (open) { openBooth(open.getAttribute('data-open'), false); return; }
      const mapBooth = t.closest('.pm-booth');
      if (mapBooth) { openBooth(mapBooth.getAttribute('data-booth'), false); return; }
      const tab = t.closest('.ph-tabs [data-tab]');
      if (tab) {
        if (tab.dataset.tab === 'visits') { setView('visits'); visitsKey = ''; }
        else if (tab.dataset.tab === 'room') { setView('room'); roomKey = ''; }
        else { st.open = null; boothBuiltFor = null; setView('map'); nearKey = ''; mapKey = ''; }
        render();
        return;
      }
      if (t.closest('.ph-back')) { foldToMap(); return; }
      if (t.closest('.ph-rate')) {
        st.showForm = !st.showForm; syncForm();
        if (st.showForm) { const f = el.vBooth.querySelector('[data-star]'); if (f) f.focus(); }
        return;
      }
      const star = t.closest('[data-star]');
      if (star && st.open) { st.drafts[st.open].stars = Number(star.dataset.star); syncForm(); return; }
      if (t.closest('.ph-change')) {
        el.tech.hidden = true; el.techBtn.setAttribute('aria-expanded', 'false');
        pickerKey = ''; st.open = null; setView('picker'); render();
      }
    });
    function chooseTag(tag) {
      setTag(tag);
      try {
        const url = new URL(location.href);
        url.searchParams.set('tag', st.tag);
        history.replaceState(null, '', url);
      } catch (_) { /* old browser: the tag still works for this page */ }
      setView('map');
      render();
    }
    root.addEventListener('keydown', e => {
      const g = e.target.closest && e.target.closest('.pm-booth');
      if (g && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); openBooth(g.getAttribute('data-booth'), false); }
    });
    root.addEventListener('input', e => {
      if (e.target.classList.contains('ph-text') && st.open) {
        st.drafts[st.open].text = e.target.value.slice(0, MAX_TEXT);
        el.vBooth.querySelector('.ph-count').textContent = st.drafts[st.open].text.length + ' / ' + MAX_TEXT;
      }
    });
    root.addEventListener('submit', e => {
      e.preventDefault();
      const form = e.target.closest && e.target.closest('.ph-tag-form');
      if (!form) { postReview(); return; }
      const tag = form.querySelector('#ph-tag-id').value.trim();
      const err = form.querySelector('.ph-tag-err');
      err.hidden = tag.length >= 1 && tag.length <= 32;
      if (err.hidden) chooseTag(tag);
    });
    root.addEventListener('change', e => {
      if (e.target.classList.contains('ph-file')) {
        const f = e.target.files && e.target.files[0];
        if (f) uploadPhoto(f);
      }
    });

    let unsubscribe = () => {};
    const offConn = source.onConnection(on => { st.connected = on; renderHead(); });
    const freshnessTimer = setInterval(updateFreshness, 3000);
    Promise.resolve(source.venue).then(v => {
      if (!v) return;
      st.venue = v;
      el.venue.textContent = v.name || 'Tech Expo';    // also on the picker, before any map is drawn
      mapBuilt = false;
      render();
    });
    unsubscribe = source.subscribe(onFrame);
    setView(st.view);
    render();

    return {
      get tag() { return st.tag; },
      destroy() {
        stopMove();
        unsubscribe(); offConn();
        if (source.close) source.close();
        clearTimeout(toastTimer);
        clearInterval(freshnessTimer);
        container.innerHTML = '';
        container.classList.remove('ph-host');
      },
    };
  }

  window.mountPhone = mountPhone;

  // phone.html: mount full-screen on the page's #phone-root
  const standaloneRoot = document.getElementById('phone-root');
  if (standaloneRoot) {
    const tag = new URLSearchParams(location.search).get('tag');
    const clean = tag && tag.length <= 32 ? tag : null;   // any tag the hub accepts (escaped everywhere)
    mountPhone(standaloneRoot, { standalone: true, tag: clean });
  }
})();
