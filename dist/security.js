// The Security staff page. Its WebSocket (/ws/security) carries crowded zones as totals only: never a person's position
// or tag id (backend/roles.py, security_frame). Levels come from the server: "look" for a new one, "act" once the
// zone has stayed crowded (backend/staff.py). Staff answer a zone here and the organizer sees who is going.
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const NS = 'http://www.w3.org/2000/svg';
  const token = new URLSearchParams(location.search).get('token');
  const withToken = path => token ? path + '?token=' + encodeURIComponent(token) : path;
  const NAME_KEY = 'locusconnect-staff-name';
  const LEVEL = { look: 'Look', act: 'Act' };
  const TONES = { look: [[660, 0, 0.18]], act: [[1320, 0, 0.14], [1110, 0.2, 0.14], [1320, 0.4, 0.22]] };
  const ALARM_EVERY_MS = 3000;
  const ZOOM_M = 40;            // on a big venue "Map" zooms to this many metres

  let venue = null, venueRev = null, venueLoading = false, metrics = null;
  let frame = null, zoomId = null;
  let audio = null, soundOn = false, alarmTimer = null;
  let levels = null;            // alert id -> level as last heard (null before the first frame: no sound for old alerts)
  let reconnectDelay = 1000;

  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  };
  const svg = (tag, attrs) => {
    const n = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    return n;
  };
  const setText = (n, t) => { if (n.textContent !== t) n.textContent = t; };
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const dur = s => {
    s = Math.max(0, Math.round(s || 0));
    return s < 60 ? s + ' s' : Math.floor(s / 60) + ' min ' + String(s % 60).padStart(2, '0') + ' s';
  };
  const clock = t => fin(t) ? new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '';
  const mid = a => [(a.rect[0] + a.rect[2]) / 2, (a.rect[1] + a.rect[3]) / 2];
  function message(text) {
    const m = $('security-message');
    m.hidden = !text;
    setText(m, text || '');
  }

  // ------------------------------------------------------------ map (the phone's drawing code, so every layout works)
  let box = [0, 0, 900, 700];
  async function loadVenue(rev) {
    if (venueLoading) return;
    venueLoading = true;
    try {
      const r = await fetch('/api/demo/venue');
      if (!r.ok) throw new Error('HTTP ' + r.status);
      venue = await r.json();
      metrics = window.LocusMiniMap.metrics(venue);
      $('security-floor').innerHTML = window.LocusMiniMap.floor(venue, metrics) + window.LocusMiniMap.booths(venue, metrics);
      venueRev = rev;
      zoomId = null;
      setView();
      renderMarks();
    } catch (e) {           // the next frame (twice a second) tries again
      setText($('map-title'), 'Venue map (not loaded yet)');
      await new Promise(done => setTimeout(done, 3000));
      return;
    } finally { venueLoading = false; }
    setText($('map-title'), 'Venue map');
  }
  function setView() {
    if (!metrics) return;
    const a = frame && frame.zones.find(x => x.id === zoomId);
    const near = !!a && metrics.big;
    box = near ? window.LocusMiniMap.windowBox(metrics, ...mid(a), Math.max(ZOOM_M, (a.rect[2] - a.rect[0]) * 1.4)) : window.LocusMiniMap.wholeBox(metrics);
    $('security-map').setAttribute('viewBox', box.join(' '));
    $('security-whole').hidden = !near;
  }
  function showOnMap(id) {
    zoomId = id;
    setView();
    renderMarks();
    $('security-map').scrollIntoView({ behavior: 'smooth', block: 'center' });
  }
  let markKey = '';
  function renderMarks() {
    if (!metrics || !frame) return;
    const layer = $('security-marks');
    const alerts = frame.zones;
    const k = box[2] / 900;      // marks keep one on-screen size on any venue
    const key = alerts.map(a => a.id + a.level + (a.staff ? 1 : 0) + a.clearing).join('|') + '|' + zoomId;
    if (key !== markKey) {       // rebuilt only when something changed, so the pulse runs on smoothly
      markKey = key;
      layer.replaceChildren(...alerts.map(a => {
        const g = svg('g', { class: 'spot' + (a.id === zoomId ? ' is-picked' : ''), 'data-level': a.level, 'data-alert-id': a.id });
        const [x0, y0, x1, y1] = a.rect.map(metrics.u);
        g.append(svg('rect', { x: x0, y: y0, width: x1 - x0, height: y1 - y0, rx: 8 * k, class: 'zone-shape' + (a.staff || a.clearing ? '' : ' is-open') }));
        const badge = svg('g', { class: 'zone-badge' });
        badge.append(svg('circle', { r: 30, class: 'spot-centre' }), svg('text', { class: 'spot-count', y: 11 }));
        g.append(badge);
        return g;
      }));
    }
    alerts.forEach((a, i) => {
      const g = layer.children[i].querySelector('.zone-badge'), [x, y] = mid(a);
      g.setAttribute('transform', 'translate(' + metrics.u(x) + ' ' + metrics.u(y) + ') scale(' + k.toFixed(3) + ')');
      setText(g.querySelector('.spot-count'), String(a.people | 0));
    });
  }

  // ------------------------------------------------------------ alerts
  function card(a) {
    const c = el('article', 'alert-item');
    c.dataset.alertId = a.id;
    const head = el('div', 'alert-heading');
    head.append(el('span', 'alert-level'), el('strong', 'alert-place'), el('span', 'alert-time'));
    const buttons = el('div', 'alert-buttons');
    for (const [act, label] of [['going', "I'm going"], ['there', "I'm there"], ['cancel', 'Cancel'], ['map', 'Map']]) {
      const b = el('button', act === 'going' ? 'primary' : '', label);
      b.type = 'button';
      b.dataset.act = act;
      buttons.append(b);
    }
    c.append(head, el('p', 'alert-details'), el('p', 'alert-exit'), el('p', 'alert-staff'), buttons);
    return c;
  }
  function fill(c, a) {
    c.dataset.level = a.level;
    const q = s => c.querySelector(s);
    c.classList.toggle('is-clearing', a.clearing);
    setText(q('.alert-level'), a.clearing ? 'Clearing' : LEVEL[a.level] || 'Look');
    setText(q('.alert-place'), a.where);
    setText(q('.alert-time'), dur(a.for_s));
    setText(q('.alert-details'), (a.people | 0) + ' people · ' + (fin(a.density) ? a.density.toFixed(1) : '—') + ' per m²' +
      (a.near ? ' · near ' + a.near : '') + (a.groups > 1 ? ' · ' + a.groups + ' groups' : ''));
    setText(q('.alert-exit'), a.exit ? 'Nearest exit: ' + a.exit.wall + ' wall, about ' + Math.round(a.exit.distance_m) + ' m' : '');
    const s = a.staff;
    setText(q('.alert-staff'), s ? s.who + (s.state === 'there' ? ' is there' : ' is going') : '');
    q('.alert-staff').hidden = !s;
    q('[data-act=going]').hidden = !!s;
    q('[data-act=there]').hidden = !!s && s.state === 'there';
    q('[data-act=there]').classList.toggle('primary', !!s);
    q('[data-act=cancel]').hidden = !s;
  }
  function renderAlerts(alerts) {
    const root = $('security-alerts');
    if (!alerts.length) {
      if (!root.querySelector('.is-clear')) root.replaceChildren(el('p', 'empty-state is-clear', 'No crowded zones right now.'));
      return;
    }
    const old = new Map([...root.querySelectorAll('.alert-item')].map(n => [n.dataset.alertId, n]));
    const cards = alerts.map(a => { const c = old.get(String(a.id)) || card(a); fill(c, a); return c; });
    // only touch the list when its order or members change, so a button is never replaced under a finger
    if (root.children.length !== cards.length || cards.some((c, i) => root.children[i] !== c)) root.replaceChildren(...cards);
  }
  async function answer(id, state) {
    message('');
    try {
      const r = await fetch(withToken('/api/security/respond'), {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id, state, who: $('security-who').value }),
      });
      if (!r.ok) {
        const body = await r.json().catch(() => ({}));
        message(typeof body.detail === 'string' ? body.detail : 'Your answer was not sent (' + r.status + ').');
      }
    } catch (_) { message('Your answer was not sent: no connection to the fog node.'); }
  }

  let logKey = '';
  function renderLog(log) {
    const key = JSON.stringify(log);
    if (key === logKey) return;
    logKey = key;
    if (!log.length) { $('security-log').replaceChildren(el('li', 'empty-state', 'Nothing yet.')); return; }
    $('security-log').replaceChildren(...log.map(e => {
      const li = el('li');
      li.append(el('strong', '', e.where || 'Open floor'), el('span', '', clock(e.started) + ' · lasted ' + dur(e.lasted_s) +
        ' · up to ' + (e.people | 0) + ' people, ' + (fin(e.density) ? e.density.toFixed(1) : '—') + ' per m²' +
        (e.who ? ' · ' + e.who + (fin(e.answer_s) ? ' answered after ' + dur(e.answer_s) : ' was on it') : '')));
      return li;
    }));
  }

  function receive(f) {
    if (!f || f.role !== 'security') return;
    const alerts = [...f.zones].sort((a, b) =>
      (b.level === 'act') - (a.level === 'act') || !!a.staff - !!b.staff || b.for_s - a.for_s);
    f.zones = alerts;
    frame = f;
    if (f.layout.rev !== venueRev) loadVenue(f.layout.rev);

    const act = alerts.filter(a => a.level === 'act' && !a.clearing);
    const open = act.filter(a => !a.staff);
    const early = f.early || [];            // getting crowded: shown, never sounded
    $('security-status').dataset.level = act.length ? 'act' : alerts.length ? 'look' : early.length ? 'early' : 'clear';
    const count = n => n + (n === 1 ? ' zone' : ' zones');
    setText($('security-headline'), act.length ? 'Act: ' + count(act.length) + ' still crowded'
      : alerts.length ? 'Look: ' + count(alerts.length) + ' crowded'
      : early.length ? 'Getting crowded: ' + count(early.length) : 'All clear');
    setText($('security-subline'), open.length === 1 ? 'Nobody is going to ' + (open[0].where || 'it') + ' yet'
      : open.length ? 'Nobody is going to ' + open.length + ' of them yet'
      : act.length ? 'Staff are on it' : alerts.length ? 'New, so it may clear by itself'
      : early.length ? 'About 4 people in a square metre, so keep an eye on it' : 'No crowded zones');
    $('security-early').hidden = !early.length;
    setText($('security-early'), 'Getting crowded: ' + early.slice(0, 4).map(e => e.where).join(', ') +
      (early.length > 4 ? ' and ' + (early.length - 4) + ' more' : ''));

    setText($('security-people'), fin(f.room.people) ? String(f.room.people) : '—');
    setText($('security-air'), fin(f.air.co2_ppm) ? Math.round(f.air.co2_ppm) + ' ppm' + (f.air.alert ? ' · open doors' : '') : '—');
    $('security-air').classList.toggle('is-bad', !!f.air.alert);
    setText($('security-mode'), (f.mode === 'realtime' ? 'Real tags' : 'Simulation') + (f.speed > 1 ? ' ×' + f.speed : ''));
    setText($('security-act-after'), String(f.act_after_s));
    setText($('security-threshold-note'), fin(f.threshold) ? 'A zone alerts when part of it reaches ' + f.threshold + ' people per m².' : '');

    renderAlerts(alerts);
    if (zoomId !== null && !alerts.some(a => a.id === zoomId)) { zoomId = null; setView(); }
    renderMarks();
    renderLog(f.log || []);

    if (levels) {
      let play = null;
      for (const a of alerts) {
        const before = levels.get(a.id);
        if (a.staff || a.clearing || before === a.level) continue;
        if (a.level === 'act') play = 'act'; else if (!before) play = play || 'look';
      }
      if (play) signal(play);
    }
    levels = new Map(alerts.map(a => [a.id, a.level]));
    syncAlarm(open.length > 0);
  }

  // ------------------------------------------------------------ sound: one soft tone for a new zone; the alarm repeats
  // only while a zone that needs somebody has nobody going
  function signal(level) {
    if (!soundOn || !audio) return;
    for (const [freq, at, len] of TONES[level]) {
      const t = audio.currentTime + at, o = audio.createOscillator(), g = audio.createGain();
      o.frequency.value = freq;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.2, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + len);
      o.connect(g); g.connect(audio.destination);
      o.start(t); o.stop(t + len + 0.01);
    }
    if (navigator.vibrate) navigator.vibrate(level === 'act' ? [200, 100, 200] : 120);
  }
  function syncAlarm(on) {
    if (!on || !soundOn) { clearInterval(alarmTimer); alarmTimer = null; return; }
    if (!alarmTimer) alarmTimer = setInterval(() => signal('act'), ALARM_EVERY_MS);
  }
  async function toggleSound() {
    const b = $('security-sound');
    if (!soundOn) {
      try {
        audio = audio || new (window.AudioContext || window.webkitAudioContext)();
        await audio.resume();
      } catch (_) { message('This browser cannot play sound. Alerts still show on the page.'); return; }
    }
    soundOn = !soundOn;
    b.setAttribute('aria-pressed', String(soundOn));
    b.textContent = soundOn ? 'Sound is on' : 'Turn on sound';
    $('security-test').hidden = !soundOn;
    if (soundOn) signal('look');
    syncAlarm(!!levels && frame.zones.some(a => a.level === 'act' && !a.staff && !a.clearing));
  }

  // ------------------------------------------------------------ connection
  function connection(text, cls) {
    const c = $('security-connection');
    setText(c, text);
    c.className = 'connection' + (cls ? ' ' + cls : '');
  }
  function lost() {              // never leave an old "All clear" on the screen
    syncAlarm(false);
    levels = null;
    $('security-status').dataset.level = 'unknown';
    setText($('security-headline'), 'No live data');
    setText($('security-subline'), 'What is below may be old. Use your radio until this page reconnects.');
  }
  function connect() {
    const ws = new WebSocket((location.protocol === 'https:' ? 'wss:' : 'ws:') + '//' + location.host + withToken('/ws/security'));
    let over = false, heard = Date.now();
    const ended = code => {
      if (over) return;
      over = true;
      clearInterval(watch);
      lost();
      if (code === 4403) {
        connection('This staff link is not valid', 'is-error');
        message('Ask the organizer for the current staff QR code. Links change when the server restarts.');
        return;
      }
      connection('Connection lost, reconnecting…', 'is-error');
      setTimeout(connect, reconnectDelay);
      reconnectDelay = Math.min(10000, reconnectDelay * 2);
    };
    // frames come twice a second: silence means the Wi-Fi is gone, which a phone's socket may not notice for minutes
    const watch = setInterval(() => { if (Date.now() - heard > 6000) { ended(0); ws.close(); } }, 2000);
    ws.onmessage = e => {
      if (over) return;
      heard = Date.now();
      reconnectDelay = 1000;
      connection('Live', 'is-connected');
      receive(JSON.parse(e.data));
    };
    ws.onclose = e => ended(e.code);
  }

  try { $('security-who').value = localStorage.getItem(NAME_KEY) || ''; } catch (_) { /* private browsing */ }
  $('security-who').addEventListener('change', e => {
    try { localStorage.setItem(NAME_KEY, e.target.value.trim()); } catch (_) { /* private browsing */ }
  });
  $('security-sound').addEventListener('click', toggleSound);
  $('security-test').addEventListener('click', () => signal('act'));
  $('security-whole').addEventListener('click', () => { zoomId = null; setView(); renderMarks(); });
  $('security-alerts').addEventListener('click', e => {
    const b = e.target.closest('button[data-act]');
    if (!b) return;
    const id = Number(b.closest('.alert-item').dataset.alertId);
    if (b.dataset.act === 'map') showOnMap(id);
    else answer(id, b.dataset.act === 'cancel' ? null : b.dataset.act);
  });
  connect();
})();
