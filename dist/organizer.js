// Organizer app additions on #demo: Safety and Air (estimated) blocks, End event and the ended banner, the
// Trends and Reports & links tabs, and the air alert in the live feed. demo.js owns the markup and the socket;
// this file only reads LocusDemo snapshots and sends controls. Loaded after demo.js, before ui-help.js.
(() => {
  'use strict';
  const demo = window.LocusDemo;
  if (!demo) return;
  const $ = id => document.getElementById(id);
  const withToken = demo.withToken;       // demo.js: adds the organizer token when the page URL has one
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const hhmm = t => fin(t) ? new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '—';
  const dur = s => {
    if (!fin(s)) return '—';
    s = Math.round(s);
    if (s < 60) return s + ' s';
    const m = Math.floor(s / 60), r = s % 60;
    return m < 60 ? m + ' min' + (r ? ' ' + r + ' s' : '') : Math.floor(m / 60) + ' h ' + (m % 60) + ' min';
  };
  const modeName = s => s && s.mode === 'realtime' ? 'Real-time' : 'Simulation';
  const boothName = id => {
    const v = demo.venue;
    const b = v && v.booths.find(x => x.id === id);
    return b ? b.name : String(id ?? '');
  };

  let wired = false, last = null, prevAlert = null, lastEventKey = '';
  let achPendingUntil = 0;

  // ------------------------------------------------------------ End event and ventilation
  function wire() {
    if (wired || !$('demo-end-event')) return;
    wired = true;
    $('demo-end-event').addEventListener('click', async () => {
      const s = demo.state.snapshot;
      if (!window.confirm('End the event in ' + modeName(s) + '? Live stats stop and every report is built. Reset starts a new event.')) return;
      try {
        await demo.control('end_event', {});
        demo.say('Event ended. The event, booth and personal reports are ready.', false);
        reportsKey = '';
        loadReports();
      } catch (e) { demo.say(e.message, true); }
    });
    const ach = $('demo-ach');
    const revert = () => { const s = demo.state.snapshot; if (s && s.env) ach.value = String(s.env.ach); };
    ach.addEventListener('change', async () => {
      const raw = String(ach.value).trim(), v = Number(raw);
      if (!raw || !Number.isFinite(v) || v < 0.5 || v > 12) {
        demo.say('Ventilation must be a number from 0.5 to 12.', true);
        revert();
        return;
      }
      achPendingUntil = Date.now() + 1500;
      try {
        await demo.control('ventilation', { ach: v });
        demo.say('Ventilation: ' + v + ' air changes per hour (used by the estimate).', false);
      } catch (e) {
        achPendingUntil = 0;
        demo.say(e.message || 'Ventilation must be a number from 0.5 to 12.', true);
        revert();
      }
    });
    document.querySelectorAll('.demo-tabs [data-tab]').forEach(b => b.addEventListener('click', () => {
      if (b.dataset.tab === 'reports') { reportsKey = ''; loadReports(); loadLinks(); }
      if (b.dataset.tab === 'trends') { trendsKey = ''; renderTrends(demo.state.snapshot); }
    }));
    $('demo-reports').addEventListener('click', onReportsClick);
    $('demo-reports').addEventListener('click', e => {
      if (e.target.id === 'demo-reports-random' && !demo.openRandomVisitor()) demo.say('No simulated people yet. Start the simulation first.', true);
    });
  }

  // ------------------------------------------------------------ Safety and Air blocks
  function renderSafety(s) {
    const sf = s.stats && s.stats.safety;
    if (!sf) return;
    $('demo-peak').textContent = fin(sf.peak_density)
      ? 'Peak ' + sf.peak_density.toFixed(1) + ' people per m² near ' + boothName(sf.peak_booth_id) + ' at ' + hhmm(sf.peak_t)
      : 'No peak yet';
    $('demo-above').textContent = 'At or above 2 per m²: ' + dur(sf.above2_s) + ' · at or above 4: ' + dur(sf.above4_s);
    const v = demo.venue;
    const exits = v && Array.isArray(v.doors) && v.doors.length ? v.doors.filter(d => d.role !== 'entrance') : [];
    const door = exits.length ? exits.reduce((s, d) => s + d.span[1] - d.span[0], 0) : (v && v.door ? (v.door[1] - v.door[0]) : 1);
    $('demo-clear-time').textContent = 'If everyone left now: about ' + dur(sf.clear_s) + ' through the ' + door.toFixed(1) + ' m ' +
      (exits.length > 1 ? 'of exits' : 'door') + ' (estimated)';
  }
  let assumeKey = '';
  function renderAir(s) {
    const e = s.env;
    if (!e) return;
    const air = $('demo-air');
    air.textContent = 'Air: ' + e.air;
    air.className = 'is-' + String(e.air || 'ok').toLowerCase();
    $('demo-co2').textContent = '≈ ' + e.co2_ppm + ' ppm CO₂';
    $('demo-temp').textContent = '≈ ' + Number(e.temp_c).toFixed(1) + ' °C';
    const ach = $('demo-ach');
    if (Date.now() >= achPendingUntil && document.activeElement !== ach) ach.value = String(e.ach);
    const k = (e.assumptions || []).join('|');
    if (k !== assumeKey) {
      assumeKey = k;
      $('demo-assume-list').innerHTML = (e.assumptions || []).map(a => '<li>' + esc(a) + '</li>').join('');
    }
    if (prevAlert !== true && e.alert) {   // also an alert that is already on when the page opens
      demo.state.events.unshift({ kind: 'air', t: Date.now() / 1000, co2_ppm: e.co2_ppm });
      demo.render();
    }
    prevAlert = !!e.alert;
  }
  function renderEvent(s) {
    const ev = s.event || {};
    const ended = ev.ended !== null && ev.ended !== undefined;
    const btn = $('demo-end-event');
    btn.disabled = ended;
    btn.title = ended ? 'This event has ended. Reset starts a new one.'
      : 'Freeze this mode\'s stats and build the event, booth and personal reports (asks first).';
    const banner = $('demo-ended');
    banner.hidden = !ended;
    if (ended && ev.report) $('demo-ended-link').setAttribute('href', withToken(ev.report));
    const k = (ev.id || '') + '|' + ended;
    if (k !== lastEventKey) {
      lastEventKey = k;
      reportsKey = '';
      if (isTab('reports')) loadReports();
    }
  }

  // ------------------------------------------------------------ Trends
  const isTab = t => { const l = $('demo-lower'); return l && l.dataset.tab === t; };
  function lineSvg(series, opts) {
    const W = 520, H = 170, L = 46, R = opts.refs && opts.refs.length ? 70 : 14, T = 10, B = 26;
    const pts = series.flatMap(s => s.points);
    if (!pts.length) return '';
    let x0 = Math.min(...pts.map(p => p[0])), x1 = Math.max(...pts.map(p => p[0]));
    if (x1 <= x0) x1 = x0 + 1;
    const ys = pts.map(p => p[1]).concat((opts.refs || []).map(r => r[0]));
    let y0 = opts.zero ? 0 : Math.min(...ys), y1 = Math.max(...ys);
    if (y1 <= y0) y1 = y0 + 1;
    const pad = (y1 - y0) * 0.08; y1 += pad; if (!opts.zero) y0 -= pad;
    const sx = x => L + (x - x0) / (x1 - x0) * (W - L - R), sy = y => T + (H - T - B) - (y - y0) / (y1 - y0) * (H - T - B);
    let out = '<svg class="demo-chart" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc(opts.label) + '"><title>' + esc(opts.label) + '</title>';
    for (let k = 0; k <= 3; k++) {
      const v = y0 + (y1 - y0) * k / 3;
      out += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + sy(v).toFixed(1) + '" y2="' + sy(v).toFixed(1) + '" stroke="#e6e6e6"/>' +
        '<text x="' + (L - 6) + '" y="' + (sy(v) + 4).toFixed(1) + '" text-anchor="end" fill="#666" font-size="11">' + (Math.abs(v) >= 100 ? Math.round(v) : v.toFixed(1)) + '</text>';
    }
    [x0, (x0 + x1) / 2, x1].forEach(x => {
      out += '<text x="' + sx(x).toFixed(1) + '" y="' + (H - 8) + '" text-anchor="middle" fill="#666" font-size="11">' + hhmm(x) + '</text>';
    });
    (opts.refs || []).forEach(([v, label]) => {
      out += '<line class="ref" x1="' + L + '" x2="' + (W - R) + '" y1="' + sy(v).toFixed(1) + '" y2="' + sy(v).toFixed(1) + '" stroke="#dc3c3d" stroke-dasharray="4 3"/>' +
        '<text x="' + (W - R + 4) + '" y="' + (sy(v) + 4).toFixed(1) + '" fill="#191919" font-size="11">' + esc(label) + '</text>';
    });
    series.forEach(s => {
      const d = s.points.map((p, i) => (i ? 'L' : 'M') + sx(p[0]).toFixed(1) + ',' + sy(p[1]).toFixed(1)).join(' ');
      out += '<path d="' + d + '" fill="none" stroke="' + s.color + '" stroke-width="2" stroke-linejoin="round"><title>' + esc(s.name) + '</title></path>';
      s.points.filter((_, i) => i % Math.max(1, Math.floor(s.points.length / 30)) === 0).forEach(p => {
        out += '<circle cx="' + sx(p[0]).toFixed(1) + '" cy="' + sy(p[1]).toFixed(1) + '" r="6" fill="transparent"><title>' + esc(s.name) + ': ' + p[1] + ' at ' + hhmm(p[0]) + '</title></circle>';
      });
    });
    return out + '</svg>';
  }
  let trendsKey = '', trendsAt = 0;
  function renderTrends(s) {
    const el = $('demo-trends');
    if (!el || !s || !s.stats || !isTab('trends')) return;
    const now = Date.now();
    if (trendsKey && now - trendsAt < 1000) return;
    trendsAt = now;
    const st = s.stats, a = st.attendance, f = st.flows, e = s.env || {};
    const k = JSON.stringify([a, f, st.curve.length, (e.curve || []).length]);
    if (k === trendsKey) return;
    trendsKey = k;
    const head = '<div class="demo-panel-head"><h2>Trends</h2><span class="mini-label">ATTENDANCE · FLOWS · AIR (ESTIMATED)</span></div>';
    const attendance = '<p id="demo-attendance">Now <strong>' + a.now + '</strong> · so far <strong>' + a.so_far + '</strong> · peak <strong>' + a.peak + '</strong>' +
      (fin(a.peak_t) ? ' at ' + hhmm(a.peak_t) : '') + ' · average visit ' + dur(a.avg_visit_s) +
      ' · in the last minute: ' + f.in_last_min + ' came in, ' + f.out_last_min + ' left</p>';
    if (!st.curve.length || !a.so_far) {
      el.innerHTML = head + '<div class="demo-scroll demo-trends-body">' + attendance +
        '<p class="demo-empty">No data yet. Start the simulated crowd or connect a tag; the curves fill every 10 s.</p></div>';
      return;
    }
    const att = lineSvg([{ name: 'People in the room', color: '#257de0', points: st.curve }], { label: 'People in the room over time', zero: true });
    const co2 = lineSvg([{ name: 'CO₂ (ppm, estimated)', color: '#257de0', points: (e.curve || []).map(p => [p[0], p[1]]) }],
      { label: 'Estimated CO₂ over time, with 1000 and 1400 ppm lines', refs: [[1000, '1000 ppm'], [1400, '1400 ppm']] });
    const temp = lineSvg([{ name: 'Temperature (°C, estimated)', color: '#f47230', points: (e.curve || []).map(p => [p[0], p[2]]) }],
      { label: 'Estimated temperature over time' });
    const flow = (f.per_min || []).slice(-10).map(([m, i, o]) => '<li>Minute ' + (m + 1) + ': ' + i + ' in, ' + o + ' out</li>').join('');
    el.innerHTML = head + '<div class="demo-scroll demo-trends-body">' + attendance +
      '<div class="demo-trend-grid"><figure><figcaption>People in the room</figcaption><div id="demo-attendance-chart">' + att + '</div></figure>' +
      '<figure><figcaption>CO₂ in ppm (estimated)</figcaption><div id="demo-env-chart">' + co2 + temp + '</div></figure></div>' +
      '<h3 class="demo-h3">Walking in and out per minute</h3><ul id="demo-flow" class="demo-flow">' + (flow || '<li>No one has come in or left yet.</li>') + '</ul></div>';
  }

  // ------------------------------------------------------------ Reports & links
  let reportsKey = '', reportsTimer = null, events = null, links = null;
  async function loadReports() {
    try {
      const r = await fetch(withToken('/api/demo/events'));
      if (r.ok) events = await r.json();
    } catch (_) { /* keep the last answer */ }
    renderReports();
  }
  async function loadLinks() {
    if (links) { renderReports(); return; }
    try {
      const r = await fetch(withToken('/api/demo/links'));
      if (r.ok) links = await r.json();
    } catch (_) { /* retried when the tab opens again */ }
    renderReports();
  }
  function eventItem(e, current) {
    const when = hhmm(e.started) + (e.ended ? '–' + hhmm(e.ended) : ' · running');
    const title = (current ? 'This event' : 'Event ' + esc(e.id)) + ' · ' + when + ' · ' + (e.people | 0) + ' people';
    const main = e.report ? '<a href="' + esc(withToken(e.report)) + '" target="_blank" rel="noopener" title="Open the event report in a new tab.">Event report</a>'
      : '<span class="demo-muted">' + (current ? 'Running: press End event to build its reports.' : 'No event report.') + '</span>';
    const booths = (e.booths || []).map(b => '<li><a href="' + esc(b.url) + '" target="_blank" rel="noopener" title="Open this booth\'s report.">' + esc(b.name) + '</a></li>').join('');
    const people = (e.people_reports || []).map(p => '<li><a href="' + esc(p.url) + '" target="_blank" rel="noopener" title="Open this person\'s summary.">' + esc(p.tag) + '</a></li>').join('');
    const more = booths || people ? '<details><summary title="Show the booth reports and personal summaries of this event.">Booth reports and personal summaries</summary>' +
      (booths ? '<ul class="demo-linklist">' + booths + '</ul>' : '') + (people ? '<ul class="demo-linklist">' + people + '</ul>' : '') + '</details>' : '';
    return '<li class="demo-report-item"><strong>' + title + '</strong> ' + main + more + '</li>';
  }
  // The panel is built once; the report list and the exhibitor links are refreshed separately, so an open QR code
  // stays open while the report list polls.
  let linksKey = '';
  function renderReports() {
    const el = $('demo-reports');
    if (!el) return;
    if (!$('demo-report-list')) {
      reportsKey = ''; linksKey = '';
      el.innerHTML = '<div class="demo-panel-head"><h2>Reports &amp; links</h2><span class="mini-label">THIS EVENT · LAST 5 · EXHIBITOR LINKS</span></div>' +
        '<div class="demo-scroll demo-reports-body"><div id="demo-report-list"></div>' +
        '<h3 class="demo-h3">Exhibitor links</h3><p class="demo-muted">Each booth has a private code for this server run; give the exhibitor its link or QR code.</p>' +
        '<table class="demo-table"><thead><tr><th>Booth</th><th>Code</th><th>Link</th></tr></thead><tbody id="demo-exhibitor-links"></tbody></table>' +
        '<h3 class="demo-h3">Visitor phones</h3><p class="demo-muted">Phones never list other people. Open the phone page as a simulated visitor to see what an attendee sees.</p>' +
        '<p><button type="button" class="button demo-small" id="demo-reports-random" title="Open the phone page as a random simulated person, in a new tab.">Open as a random visitor</button></p>' +
        '<p class="demo-muted">Visitors use the <a href="#attendee" title="Open the Attendee page with the phone QR code.">Attendee page</a> (phone QR code and a live phone preview).</p></div>';
    }
    const k = JSON.stringify(events);
    if (k !== reportsKey) {
      reportsKey = k;
      const list = [];
      if (events && events.current && (events.current.report || events.current.people)) list.push(eventItem(events.current, true));
      (events ? events.past : []).forEach(e => list.push(eventItem(e, false)));
      const hasReports = list.length && events && ((events.current && events.current.report) || events.past.length);
      $('demo-report-list').innerHTML = hasReports ? '<ul class="demo-reportlist">' + list.join('') + '</ul>'
        : '<p class="demo-empty">No reports yet. Press End event to build them; Reset also ends the event and keeps its reports.</p>';
    }
    const lk = links ? JSON.stringify(links.exhibitors) : '';
    if (lk !== linksKey) {
      linksKey = lk;
      $('demo-exhibitor-links').innerHTML = links ? links.exhibitors.map(x => '<tr><td>' + esc(x.name) + '</td><td><code>' + esc(x.code) + '</code></td>' +
        '<td><button type="button" class="button demo-small" data-copy="' + esc(x.path) + '" title="Copy this booth\'s private exhibitor link.">Copy</button> ' +
        '<button type="button" class="button demo-small" data-qr="' + esc(x.path) + '" aria-expanded="false" title="Show or hide this booth\'s QR code.">Show QR</button>' +
        '<div class="demo-inline-qr" hidden></div></td></tr>').join('') : '';
    }
  }
  async function onReportsClick(e) {
    const copyBtn = e.target.closest('[data-copy]');
    if (copyBtn) {
      const path = copyBtn.dataset.copy;
      const url = (demo.lanUrl && demo.lanUrl(path)) || location.origin + path;
      try { await navigator.clipboard.writeText(url); copyBtn.textContent = 'Copied'; } catch (_) { copyBtn.textContent = 'Copy failed'; }
      setTimeout(() => { copyBtn.textContent = 'Copy'; }, 1800);
      return;
    }
    const qrBtn = e.target.closest('[data-qr]');
    if (qrBtn) {
      const box = qrBtn.parentElement.querySelector('.demo-inline-qr');
      const open = box.hidden;
      box.hidden = !open;
      qrBtn.setAttribute('aria-expanded', String(open));
      qrBtn.textContent = open ? 'Hide QR' : 'Show QR';
      if (open) {
        if (demo.lan) await demo.lan();
        const url = demo.lanUrl && demo.lanUrl(qrBtn.dataset.qr);
        const svg = url ? demo.qrSvg(url) : '';
        box.innerHTML = svg ? '<div class="demo-qr">' + svg + '</div><p class="demo-muted">' + esc(url) + '</p>'
          : '<p class="demo-qr-note">Start the server with <code>LOCUSCONNECT_HOST=0.0.0.0</code> to scan this on a phone. Here: <a href="' + esc(qrBtn.dataset.qr) + '" target="_blank" rel="noopener" title="Open this exhibitor app here.">open the exhibitor app</a>.</p>';
      }
    }
  }

  // ------------------------------------------------------------ wiring
  function onSnap(s) {
    wire();
    if (!s || !$('demo-safety-block')) return;
    last = s;
    renderSafety(s);
    renderAir(s);
    renderEvent(s);
    renderTrends(s);
    if (isTab('reports') && !reportsTimer) {
      reportsTimer = setInterval(() => { if (isTab('reports')) { loadReports(); } else { clearInterval(reportsTimer); reportsTimer = null; } }, 3000);
    }
  }
  // Subscribe (which opens the /ws/demo socket) only once a Live demo page is shown.
  let subscribed = false;
  function onRoute() {
    const parts = window.LocusParts;
    if (subscribed || !parts || parts.resolve(location.hash).part !== 'demo') return;
    subscribed = true;
    demo.onSnapshot(onSnap);
    demo.ready.then(() => { if (last) onSnap(last); });
  }
  window.addEventListener('hashchange', onRoute);
  onRoute();
})();
