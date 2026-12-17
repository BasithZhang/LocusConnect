// Venue replay analysis on #venue: "Analyse this run" beside the playback buttons, and the same panel opens by itself
// when a replay ends (At the end: Stop). The numbers come from /api/venue/analysis (backend/venue_analysis.py):
// suggestions, a map of where people stood, bottlenecks and stuck spots, crowded time and, when the run has visitor
// types, what each kind of visitor got. The full report opens in a new tab, to download as HTML or JSON or to print.
(() => {
  'use strict';
  const V = window.LocusVenue;
  if (!V) return;
  const $ = id => document.getElementById(id);
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const pct = v => fin(v) ? Math.round(v * 100) + ' %' : '—';
  const cap = t => t ? t.charAt(0).toUpperCase() + t.slice(1) : '';
  const clock = t => { const s = Math.max(0, Math.round(t || 0)); return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0'); };
  const dur = s => {
    if (!fin(s)) return '—';
    s = Math.round(s);
    if (s < 60) return s + ' s';
    const m = Math.floor(s / 60), r = s % 60;
    return m + ' min' + (r && m < 10 ? ' ' + r + ' s' : '');
  };
  const HINT_KEY = 'locus.hint.venue-analysis';
  const HINT = 'Suggestions come first, in plain words. On the map, blue shows where people stood (darker: longer), red ' +
    'circles are the bottlenecks (numbered as in the list) and orange diamonds are walkway spots where people got stuck. ' +
    'Open the full report to download it (HTML or JSON) or print it.';
  let panel = null, btn = null, shownKey = null, busy = false;

  function build() {
    if (panel) return;
    const buttons = document.querySelector('#page-venue .playback-buttons');
    const events = document.querySelector('#page-venue .events-panel');
    if (!buttons || !events) return;
    btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'button';
    btn.id = 'venue-analyse';
    btn.textContent = 'Analyse this run';
    btn.title = 'Analyse the whole replayed run: bottlenecks, where people stood and got stuck, crowded time and layout suggestions. It also opens by itself when a replay ends.';
    buttons.append(btn);
    btn.addEventListener('click', () => load(true));
    panel = document.createElement('section');
    panel.className = 'panel venue-analysis run-only';
    panel.id = 'venue-analysis';
    panel.hidden = true;
    panel.setAttribute('aria-labelledby', 'va-title');
    events.before(panel);
    panel.addEventListener('click', e => {
      if (e.target.closest('[data-va-close]')) { panel.hidden = true; if (btn) btn.focus(); }
      if (e.target.closest('#va-hint-hide')) {
        try { localStorage.setItem(HINT_KEY, '1'); } catch (_) { /* session only */ }
        const h = $('va-hint'); if (h) h.remove();
      }
    });
  }

  async function load(scroll) {
    const s = V.state();
    if (!s || !s.run || busy) return;
    busy = true;
    build();
    if (btn) { btn.disabled = true; btn.textContent = 'Analysing…'; }
    panel.hidden = false;
    panel.innerHTML = '<div class="panel-header"><div><h2 id="va-title">Run analysis</h2><p>Analysing the whole run…</p></div></div>';
    try {
      const tok = u => (window.LocusDemo && window.LocusDemo.withToken ? window.LocusDemo.withToken(u) : u);   // recordings: organizer only
      const r = await fetch(tok('/api/venue/analysis?run=' + encodeURIComponent(s.run)));
      const data = await r.json().catch(() => null);
      if (!r.ok) throw new Error((data && typeof data.detail === 'string') ? data.detail : 'Analysis failed (' + r.status + ').');
      show(data);
      if (scroll) panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (e) {
      panel.innerHTML = '<div class="panel-header"><div><h2 id="va-title">Run analysis</h2><p class="va-error">' + esc(e.message) + '</p></div>' +
        '<button type="button" class="button" data-va-close>Close</button></div>';
    } finally {
      busy = false;
      if (btn) { btn.disabled = false; btn.textContent = 'Analyse this run'; }
    }
  }

  function mapSvg(an) {
    const m = V.map();
    if (!m || !m.bounds) return '';
    const [x0, y0, x1, y1] = m.bounds, W = x1 - x0, H = y1 - y0;
    const P = (x, y) => (x - x0).toFixed(1) + ' ' + (y1 - y).toFixed(1);
    const ring = polys => polys.map(p => [p.outer, ...(p.holes || [])].map(r => 'M' + r.map(([x, y]) => P(x, y)).join('L') + 'Z').join('')).join('');
    const out = ['<svg class="va-map" viewBox="0 0 ' + W.toFixed(1) + ' ' + H.toFixed(1) + '" role="img" aria-label="Venue map: where people stood, bottlenecks and stuck spots">'];
    (m.buildings || []).forEach(b => out.push('<path class="va-bld" d="' + ring([b]) + '"/>'));
    out.push('<path class="va-walk" fill-rule="evenodd" d="' + ring(m.walkable || []) + '"/>');
    (m.layout || []).filter(l => l.part === 'footprint' && (l.type === 'booth' || l.type === 'stage')).forEach(l => out.push('<path class="va-fp" d="' + ring(l.rings || []) + '"/>'));
    const d = an.dwell, c = d.cell, [ox, oy] = d.origin;
    let top = 0;
    d.cells.forEach(q => { if (q[2] > top) top = q[2]; });
    d.cells.forEach(([ix, iy, v]) => {
      const k = top ? Math.sqrt(Math.min(1, v / top)) : 0;   // square root: the few hottest cells do not wash out the rest
      out.push('<rect x="' + (ox + ix * c - x0).toFixed(1) + '" y="' + (y1 - (oy + (iy + 1) * c)).toFixed(1) + '" width="' + c + '" height="' + c + '" fill="rgba(35,112,205,' + (0.12 + 0.78 * k).toFixed(2) + ')"><title>' + v + ' person-minutes standing</title></rect>');
    });
    const r = Math.max(1.5, Math.min(W, H) / 60);
    an.stuck.spots.forEach(p => {
      const x = p.at[0] - x0, y = y1 - p.at[1];
      out.push('<path class="va-stuck" d="M' + x + ' ' + (y - r) + 'L' + (x + r) + ' ' + y + 'L' + x + ' ' + (y + r) + 'L' + (x - r) + ' ' + y + 'Z"><title>Stuck spot: ' + esc(p.place) + '</title></path>');
    });
    an.bottlenecks.forEach((b, i) => {
      const x = b.at[0] - x0, y = y1 - b.at[1];
      out.push('<g class="va-bn"><circle cx="' + x + '" cy="' + y + '" r="' + (r * 1.3).toFixed(1) + '"><title>Bottleneck ' + (i + 1) + ': ' + esc(b.near) + '</title></circle>' +
        '<text x="' + x + '" y="' + (y + r * 0.5).toFixed(1) + '" style="font-size:' + (r * 1.6).toFixed(1) + 'px">' + (i + 1) + '</text></g>');
    });
    out.push('</svg>');
    return out.join('');
  }

  const sec = (title, body) => '<section class="va-sec"><h3>' + esc(title) + '</h3>' + body + '</section>';

  function show(data) {
    const an = data.analysis, rep = data.report;
    let hintOff = false;
    try { hintOff = localStorage.getItem(HINT_KEY) === '1'; } catch (_) { /* no storage */ }
    const bn = an.bottlenecks.length
      ? '<ol class="va-list">' + an.bottlenecks.map(b => '<li><strong>' + esc(cap(b.near)) + '</strong>' + (b.open ? '' : ' · ' + b.width_m.toFixed(1) + ' m wide') +
          ' · busy ' + pct(b.busy_share) + ' of the time · ' + b.density + ' people per m² while in use · ' + b.speed_mps + ' m/s</li>').join('') + '</ol>'
      : '<p class="va-muted">No bottleneck: the busy walkways kept moving.</p>';
    const st = an.stuck;
    const stuck = '<p>Still on a walkway for ' + st.stuck_s + ' s or more (stuck): <strong>' + st.stuck + '</strong> times · ' + st.near_stuck_s + '–' + st.stuck_s +
      ' s (near-stuck): <strong>' + st.near_stuck + '</strong> times. Standing in a stage audience or at a stall does not count.</p>' +
      (st.spots.length ? '<ul class="va-list">' + st.spots.map(p => '<li>' + esc(p.place) + ': ' + p.stuck + ' stuck, ' + p.near_stuck + ' near-stuck, longest ' + dur(p.longest_s) + '</li>').join('') + '</ul>' : '');
    const stood = an.dwell.top.length
      ? '<ul class="va-list">' + an.dwell.top.map(t => '<li>' + esc(t.where) + ': ' + t.person_min + ' person-minutes</li>').join('') + '</ul>'
      : '<p class="va-muted">Nobody stood still long enough to show.</p>';
    const c = an.crowded;
    const crowded = (c.periods.length
      ? '<p>' + c.level.toLocaleString() + ' or more people in the venue (peak ' + c.peak.toLocaleString() + ') for ' + dur(c.crowded_s) + ': ' + c.periods.map(p => clock(p.start) + '–' + clock(p.end)).join(', ') + ' into the run.</p>'
      : '<p class="va-muted">The venue never filled up.</p>') +
      '<p>Some ' + c.density_cell_m + ' m × ' + c.density_cell_m + ' m spot at 2 or more people per m²: ' + dur(c.above2_s) + ' · 4 or more: ' + dur(c.above4_s) + ' · highest ' + c.peak_density + ' people per m².</p>';
    const it = an.intentions;
    const intents = it.available
      ? '<table class="va-table"><thead><tr><th>Visitors</th><th>People</th><th title="Stood still for 8 s or more somewhere.">Stopped</th><th>Stops each</th><th>Time in the venue</th></tr></thead><tbody>' +
        it.rows.map(r => '<tr><td>' + esc(r.label) + '</td><td>' + r.people.toLocaleString() + '</td><td>' + pct(r.stopped_share) + '</td><td>' + r.stops_each + '</td><td>' + dur(r.avg_time_s) + '</td></tr>').join('') + '</tbody></table>'
      : '<p class="va-muted" id="va-no-personas">' + esc(it.note) + '</p>';
    panel.innerHTML =
      '<div class="panel-header"><div><h2 id="va-title">Run analysis</h2><p>' + esc(an.title || an.run) + ' · ' + (an.people || 0).toLocaleString() + ' people · ' + dur(an.duration_s) + (String(an.run).startsWith('rec-') ? ' recorded' : ' simulated') + ' · from the ' + esc(an.source) + '</p></div>' +
        '<div class="va-actions"><a class="button" id="va-report" target="_blank" rel="noopener" href="' + esc(rep.html) + '" title="Open the full report in a new tab, to download (HTML or JSON) or print.">Open full report</a>' +
        '<a class="button" id="va-dl-html" href="' + esc(rep.download_html) + '" download title="Save the report as one HTML file you can open offline or print.">Download HTML</a>' +
        '<a class="button" id="va-dl-json" href="' + esc(rep.download_json) + '" download title="Save the numbers behind the report as JSON.">Download JSON</a>' +
        '<button type="button" class="button" data-va-close id="va-close" title="Close the analysis.">Close</button></div></div>' +
      '<div class="va-body">' +
        (hintOff ? '' : '<aside class="howto" id="va-hint" aria-label="How to read the analysis"><span class="howto-text"><strong>How to read this</strong> ' + esc(HINT) + '</span><button type="button" class="howto-hide" id="va-hint-hide" title="Hide this hint">Hide</button></aside>') +
        '<section class="va-sec va-suggest"><h3>Suggestions</h3><ul class="va-list" id="va-suggestions">' + an.suggestions.map(x => '<li>' + esc(x) + '</li>').join('') + '</ul></section>' +
        '<div class="va-grid"><div>' + mapSvg(an) +
          '<p class="va-key"><span class="va-k va-k-dwell"></span>Where people stood <span class="va-k va-k-bn"></span>Bottleneck <span class="va-k va-k-stuck"></span>Stuck spot</p></div>' +
        '<div>' + sec('Bottlenecks', bn) + sec('Stuck and near-stuck spots', stuck) + sec('Where people stood longest', stood) + '</div></div>' +
        sec('Crowded time', crowded) + sec('What each kind of visitor got', intents) +
      '</div>';
  }

  // A replay that ends (At the end: Stop) opens the analysis once per run and session.
  V.onState(s => {
    build();
    if (btn) btn.disabled = busy || !s.run || !!s.locked;
    if (!s.run || s.loop !== 'off' || s.playback !== 'paused' || !fin(s.t) || s.t < s.duration - 1e-6) return;
    const key = s.run + ':' + s.session_id;
    if (shownKey === key) return;
    shownKey = key;
    load(false);
  });
})();
