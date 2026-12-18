// Exhibitor app (/exhibitor?booth=<id>&code=<code>): one booth's live counts, reviews and photos, and its booth
// report after the event. Counts only: the /ws/exhibitor frames carry no positions and no tag ids.
// A socket closed with 4403 (the code is no longer valid) shows #ex-refused and stops reconnecting.
(() => {
  'use strict';
  const app = document.getElementById('ex-app');
  if (!app) return;
  const params = new URLSearchParams(location.search);
  const booth = params.get('booth') || '';
  const code = params.get('code') || '';
  const q = 'booth=' + encodeURIComponent(booth) + '&code=' + encodeURIComponent(code);
  const NEW_MS = 60000;
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const hhmm = t => fin(t) ? new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '';
  const dur = s => !fin(s) ? '—' : s < 60 ? Math.round(s) + ' s' : Math.floor(s / 60) + ' min ' + Math.round(s % 60) + ' s';

  app.innerHTML =
    '<header class="ex-head">' +
      '<h1 id="ex-name">Your booth</h1>' +
      '<span class="ex-chip" id="ex-mode" title="Simulation: a simulated crowd. Real-time: positions from real tags.">—</span>' +
      '<span class="ex-chip" id="ex-status" title="Live while the event runs; Event ended once the organizer ends it.">Connecting…</span>' +
      '<span class="noise-info" id="ex-noise" title="Set by the organizer for the whole room. Your numbers are counts only; no positions reach this page.">UWB noise —</span>' +
    '</header>' +
    '<p class="ex-purpose">Your booth\'s visitors, live, and your booth report after the event.</p>' +
    '<div class="ex-banner ex-refused" id="ex-refused" role="alert" hidden>This exhibitor link is not valid anymore. Ask the organizer for your booth\'s QR code.</div>' +
    '<div class="ex-banner" id="ex-ended" role="status" hidden>Event ended. <a id="ex-ended-link" href="#" target="_blank" rel="noopener" title="Open your booth report in a new tab.">See your booth report</a></div>' +
    '<p class="ex-empty" id="ex-empty" hidden>No visitors yet. Anyone who stands in front of your booth for 4 seconds counts as a visitor.</p>' +
    '<section class="ex-tiles" aria-label="Your booth, live">' +
      tile('ex-now', 'Visitors now', 'People in front of your booth right now.') +
      tile('ex-queue', 'Waiting nearby', 'People standing close to your booth, not yet in front of it (a queue).') +
      tile('ex-visits', 'Visits so far', 'Visits this event: someone stood in front of your booth for at least 4 seconds.') +
      tile('ex-conv', 'Stopped / passed by', 'Stoppers: visitors who stopped at your booth. Passers-by: people who walked past without stopping. Conversion rate: stoppers out of everyone who came near.') +
      tile('ex-dwell', 'Average dwell time', 'Average time a visitor stayed in front of your booth.') +
      tile('ex-rating', 'Rating', 'Average stars from visitors\' reviews, with the number of reviews.') +
    '</section>' +
    '<section class="ex-panel ex-venue" aria-labelledby="ex-venue-h"><h2 id="ex-venue-h">Venue map</h2>' +
      '<p class="ex-purpose" id="ex-venue-sub">The layout in use now, with your booth marked.</p>' +
      '<svg class="ph-map ex-map" id="ex-map" role="img" aria-label="Venue map with your booth marked"></svg></section>' +
    '<section class="ex-panel ex-card" aria-labelledby="ex-card-h"><h2 id="ex-card-h">Your booth card</h2>' +
      '<p class="ex-purpose" id="ex-card-note">What visitors read about your booth on their phones.</p><div id="ex-binfo"></div></section>' +
    '<div class="ex-cols">' +
      '<section class="ex-panel" aria-labelledby="ex-reviews-h"><h2 id="ex-reviews-h">Reviews</h2><ul class="ex-list" id="ex-reviews"></ul></section>' +
      '<section class="ex-panel" aria-labelledby="ex-photos-h"><h2 id="ex-photos-h">Photos</h2><ul class="ex-photos" id="ex-photos"></ul></section>' +
    '</div>' +
    '<section class="ex-panel ex-reports" aria-labelledby="ex-reports-h"><h2 id="ex-reports-h">Reports</h2><div id="ex-reports"></div></section>' +
    '<p class="ex-foot">Numbers update a few times a second. Keep this page open; it reconnects by itself.</p>';

  function tile(id, label, tip) {
    return '<div class="ex-tile" title="' + esc(tip) + '"><span class="ex-tile-label">' + esc(label) + '</span>' +
      '<span class="ex-tile-value" id="' + id + '">—</span><span class="ex-tile-foot" id="' + id + '-foot"></span></div>';
  }
  const $ = id => document.getElementById(id);
  if (window.LocusHelp && window.LocusHelp.hint) window.LocusHelp.hint(app, 'exhibitor-app');

  // ------------------------------------------------------------ booth card (details, talks and demo captions)
  let binfo = null, venueBooth = null;
  // The venue (the layout in use) is loaded once, and again whenever the frames carry another layout counter.
  let venue = null, venueTry = 0, venueLoading = false;
  function drawMap() {
    const MM = window.LocusMiniMap, map = $('ex-map');
    if (!MM || !venue || !map) return;
    const m = MM.metrics(venue);
    const mine = (venue.booths || []).find(b => b.id === booth);
    const c = mine ? [(mine.table[0] + mine.table[2]) / 2, (mine.table[1] + mine.table[3]) / 2] : [m.W / 2, m.D / 2];
    map.setAttribute('viewBox', (m.big ? MM.windowBox(m, c[0], c[1], 2 * MM.WIN_M) : MM.wholeBox(m)).join(' '));
    map.innerHTML = MM.floor(venue, m) + MM.booths(venue, m, { here: booth });
    $('ex-venue-sub').textContent = (venue.name || 'Venue') + (mine ? ': your booth is marked' : '') + '.';
  }
  async function loadVenue() {
    if (venueLoading || Date.now() - venueTry < 1500) return;
    venueLoading = true; venueTry = Date.now();
    try {
      const r = await fetch('/api/demo/venue', { cache: 'no-store' });
      if (r.ok) {
        venue = await r.json();
        venueBooth = (venue.booths || []).find(b => b.id === booth) || null;
        drawMap();
        if (venueBooth && window.LocusBooth) {
          $('ex-binfo').innerHTML = '';
          binfo = window.LocusBooth.mount($('ex-binfo'), venueBooth, { clock: lastFrame && lastFrame.clock });
          $('ex-card-note').textContent = venueBooth.description + ' Visitors read this on their phones.';
        }
      }
    } catch (_) { /* the live numbers still work without the card; the next frame tries again */ }
    venueLoading = false;
  }
  loadVenue();

  // ------------------------------------------------------------ render
  const firstSeen = new Map();   // review id -> when this page first showed it
  let started = false, lastEnded = undefined, convKey = '', reviewsKey = null, photosKey = null, lastFrame = null;
  function setText(id, text) { const el = $(id); if (el.textContent !== text) el.textContent = text; }
  function render(f) {
    if (!f || f.role !== 'exhibitor') return;
    lastFrame = f;
    if (f.layout && (!venue || venue.rev !== f.layout.rev)) loadVenue();     // another layout is in use: redraw
    if (binfo) binfo.update(f.clock || null);
    const name = (f.booth && f.booth.name) || booth;
    setText('ex-name', name);
    if (document.title !== 'LocusConnect · ' + name) document.title = 'LocusConnect · ' + name;
    setText('ex-mode', f.mode === 'realtime' ? 'Real-time' : (f.speed > 1 ? 'Simulation running at ×' + f.speed : 'Simulation'));
    setText('ex-noise', 'UWB noise ' + (f.noise ? 'On' : 'Off'));
    const ev = f.event || {};
    const ended = ev.ended !== null && ev.ended !== undefined;
    setStatus(ended ? 'ended' : 'live');
    $('ex-ended').hidden = !ended;
    if (ended && ev.report) $('ex-ended-link').setAttribute('href', ev.report);
    if (ended !== lastEnded || !started) { lastEnded = ended; loadReports(); }
    started = true;

    const now = f.now || {}, so = f.so_far || {}, r = f.rating || {};
    setText('ex-now', String(now.visitors | 0));
    setText('ex-queue', String(now.queue | 0));
    setText('ex-visits', String(so.visits | 0));
    const conv = fin(so.conversion) ? ' · ' + Math.round(so.conversion * 100) + ' % conversion rate' : '';
    const convHtml = esc((so.stoppers | 0) + ' / ' + (so.passers | 0)) + '<small>' + esc(conv) + '</small>';
    if (convHtml !== convKey) { convKey = convHtml; $('ex-conv').innerHTML = convHtml; }
    setText('ex-conv-foot', 'stoppers / passers-by');
    setText('ex-dwell', dur(so.avg_dwell_s));
    setText('ex-rating', fin(r.avg) ? '★ ' + r.avg.toFixed(1) : '—');
    setText('ex-rating-foot', (r.n | 0) + ' review' + ((r.n | 0) === 1 ? '' : 's'));
    setText('ex-visits-foot', fin(so.peak_t) ? 'Busiest at ' + hhmm(so.peak_t) : '');
    $('ex-empty').hidden = !!((so.visits | 0) || (now.visitors | 0) || (now.queue | 0));
    renderReviews(f.reviews || []);
    renderPhotos(f.photos || []);
  }
  function renderReviews(list) {
    const t = Date.now();
    list.forEach(x => { if (!firstSeen.has(x.id)) firstSeen.set(x.id, t); });
    const key = list.map(x => x.id + (t - firstSeen.get(x.id) < NEW_MS ? '*' : '')).join(',');
    if (key === reviewsKey) return;
    reviewsKey = key;
    $('ex-reviews').innerHTML = list.length ? list.map(x => {
      const isNew = t - firstSeen.get(x.id) < NEW_MS;
      const stars = '★'.repeat(Math.max(0, Math.min(5, x.stars | 0))) + '☆'.repeat(5 - Math.max(0, Math.min(5, x.stars | 0)));
      return '<li class="ex-review"><span class="ex-stars" aria-label="' + (x.stars | 0) + ' of 5 stars">' + stars + '</span>' +
        '<span class="ex-time">' + esc(hhmm(x.t)) + '</span>' + (isNew ? '<span class="is-new">New</span>' : '') +
        (x.text ? '<p>' + esc(x.text) + '</p>' : '') + '</li>';
    }).join('') : '<li class="ex-empty">No reviews yet. Visitors can rate your booth on their phone after a visit.</li>';
  }
  function renderPhotos(list) {
    const key = list.map(p => p.id).join(',');
    if (key === photosKey) return;
    photosKey = key;
    $('ex-photos').innerHTML = list.length ? list.map(p =>
      '<li><a href="' + esc(p.url) + '" target="_blank" rel="noopener" title="Open this photo in a new tab."><img src="' + esc(p.url) + '" alt="Visitor photo taken at ' + esc(hhmm(p.t)) + '" loading="lazy"></a></li>').join('')
      : '<li class="ex-empty">No photos yet.</li>';
  }
  async function loadReports() {
    let list = null;
    try {
      const r = await fetch('/api/exhibitor/reports?' + q);
      if (r.status === 403) { refuse(); return; }
      if (r.ok) list = await r.json();
    } catch (_) { /* keep what is shown */ }
    if (!list) return;
    $('ex-reports').innerHTML = list.length
      ? '<ul class="ex-list">' + list.map(e => '<li><a href="' + esc(e.url) + '" target="_blank" rel="noopener" title="Open this booth report in a new tab.">Booth report · ' +
        (e.mode === 'realtime' ? 'Real-time' : 'Simulation') + ' · ' + esc(hhmm(e.started)) + (e.ended ? '–' + esc(hhmm(e.ended)) : '') + '</a></li>').join('') + '</ul>'
      : '<p class="ex-empty">No report yet. It appears here when the organizer presses End event.</p>';
  }
  function setStatus(kind) {
    const el = $('ex-status');
    const text = { live: 'Live', ended: 'Event ended', offline: 'Offline · reconnecting…', refused: 'Link not valid' }[kind];
    if (el.textContent !== text) el.textContent = text;
    el.className = 'ex-chip ' + ({ live: 'is-live', ended: 'is-ended', offline: 'is-offline', refused: 'is-ended' }[kind]);
  }

  // ------------------------------------------------------------ connection
  let socket = null, retryMs = 1000, retryTimer = null, refused = false;
  function refuse() {
    refused = true;
    clearTimeout(retryTimer);
    $('ex-refused').hidden = false;
    setStatus('refused');
    if (socket) { try { socket.close(); } catch (_) { /* already closed */ } }
  }
  function connect() {
    if (refused) return;
    let ws, opened = false;
    try {
      ws = new WebSocket((location.protocol === 'https:' ? 'wss:' : 'ws:') + '//' + location.host + '/ws/exhibitor?' + q);
    } catch (_) { schedule(); return; }
    socket = ws;
    ws.onopen = () => { opened = true; retryMs = 1000; };
    ws.onmessage = ev => { try { render(JSON.parse(ev.data)); } catch (err) { console.error(err); } };
    ws.onclose = ev => {
      if (socket !== ws) return;
      if (ev.code === 4403) { refuse(); return; }
      if (!opened) {   // refused before the handshake (for example the server restarted with new codes): ask why
        fetch('/api/exhibitor/live?' + q).then(r => { if (r.status === 403) refuse(); else schedule(); }, schedule);
      } else schedule();
      if (!refused && lastFrame) setStatus('offline');
    };
    ws.onerror = () => { try { ws.close(); } catch (_) { /* already closed */ } };
  }
  function schedule() {
    if (refused) return;
    clearTimeout(retryTimer);
    retryTimer = setTimeout(connect, retryMs);
    retryMs = Math.min(10000, Math.round(retryMs * 1.7));
  }
  fetch('/api/exhibitor/live?' + q).then(r => {
    if (r.status === 403) { refuse(); return null; }
    return r.ok ? r.json() : null;
  }).then(f => { if (f && !lastFrame) render(f); }, () => {});
  connect();
  // the "New" badges fade after 60 s even when no new frame changes the list
  setInterval(() => { if (lastFrame) renderReviews(lastFrame.reviews || []); }, 5000);
})();
