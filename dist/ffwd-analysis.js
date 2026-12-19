// Fast-forward and Stop & analyse on #demo (Simulation only, organizer). Speed x1/x2/x5/x10 runs the simulated
// crowd faster than real time; every stat, dwell, alert and the talk clock follow the simulated time
// (backend/sim_clock.py). A chip says when the speed is not yet, or not quite, what was asked. Stop & analyse ends the run like
// End event and opens the analysis: suggestions, bottlenecks, a dwell heatmap, blocking booths, stuck spots,
// crowded time and what each kind of visitor got (backend/analysis.py). demo.js owns the bar and the socket.
(() => {
  'use strict';
  const demo = window.LocusDemo;
  if (!demo) return;
  const $ = id => document.getElementById(id);
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const pct = v => fin(v) ? Math.round(v * 100) + ' %' : '—';
  const hhmm = t => fin(t) ? new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '—';
  const dur = s => {
    if (!fin(s)) return '—';
    s = Math.round(s);
    if (s < 60) return s + ' s';
    const m = Math.floor(s / 60), r = s % 60;
    return m + ' min' + (r && m < 10 ? ' ' + r + ' s' : '');
  };
  const SPEEDS = [1, 2, 5, 10];
  const HINT_KEY = 'locus.hint.analysis';
  const HINT = 'Suggestions come first, in plain words. The map shows where people stood longest (blue), the ' +
    'bottlenecks (red, numbered as in the list) and where people got stuck in an aisle (orange). Open the full report ' +
    'to download or print it. Fix the layout with Edit layout, then run again to compare.';
  let built = false, pendingSpeed = 0, pendingUntil = 0, open = false;

  // ------------------------------------------------------------ the bar: speed and Stop & analyse
  function build() {
    if (built || !$('demo-end-event') || !$('demo-analysis-tab')) return;
    built = true;
    // The run controls live in the side panel's Analysis tab (demo.js builds its run card), so the bar keeps one row.
    const row = document.createElement('div');
    row.className = 'demo-runrow';
    ($('demo-run-slot') || $('demo-analysis-tab') || $('demo-srclist')).append(row);
    const wrap = document.createElement('span');
    wrap.className = 'demo-ffwd';
    wrap.id = 'demo-ffwd';
    wrap.innerHTML = '<span class="demo-label" title="Simulation only: fast-forward the crowd, then stop the run and see what to change in the layout.">Simulation run</span>';
    // The speed buttons sit in the map's header, so they are always in sight (Stop & analyse stays in this tab); the
    // chip beside them speaks only when the speed is not what was asked for.
    const speedBox = document.createElement('span');
    speedBox.className = 'demo-speedbox';
    speedBox.id = 'demo-speedbox';
    speedBox.innerHTML = '<span class="mh-label" aria-hidden="true">Speed</span>' +
      '<div class="demo-seg mh-seg" role="group" aria-label="Simulation speed" id="demo-speed" title="Fast-forward: run the simulated crowd 1, 2, 5 or 10 times faster than real time. Visits, dwell, alerts, air and the talk clock all follow the simulated time.">' +
        SPEEDS.map(n => '<button type="button" data-speed="' + n + '" aria-pressed="' + (n === 1) + '" title="' +
          (n === 1 ? 'Real time: one simulated second per second.' : 'Run the Simulation ' + n + ' times faster than real time.') + '">×' + n + '</button>').join('') +
      '</div>' +
      '<span class="demo-chip" id="demo-speed-chip" hidden title=""></span>';
    ($('demo-speed-slot') || document.querySelector('#page-demo .demo-map-tools') || wrap).append(speedBox);
    row.append(wrap);
    const stop = document.createElement('button');
    stop.type = 'button';
    stop.className = 'button demo-small primary demo-stop';
    stop.id = 'demo-stop-analyse';
    stop.textContent = 'Stop & analyse';
    stop.title = 'End this Simulation run (like End event: the reports are built) and open its analysis: bottlenecks, where people stood, stuck spots, crowded time and layout suggestions.';
    wrap.append(stop);
    const ended = $('demo-ended');
    if (ended) {
      const see = document.createElement('a');
      see.href = '#';
      see.setAttribute('role', 'button');
      see.id = 'demo-see-analysis';
      see.textContent = 'See analysis';
      see.title = 'Open the analysis of this event again: bottlenecks, stuck spots and layout suggestions.';
      ended.append(' · ', see);
      see.addEventListener('click', e => { e.preventDefault(); reopen(); });
    }
    $('demo-speed').addEventListener('click', e => {
      const b = e.target.closest('[data-speed]');
      if (!b) return;
      setSpeed(Number(b.dataset.speed));
    });
    stop.addEventListener('click', stopAndAnalyse);
  }

  async function setSpeed(n) {
    const s = demo.state.snapshot;
    if (s && s.speed && s.speed.requested === n) return;
    pendingSpeed = n;
    pendingUntil = Date.now() + 2000;
    pressSpeed(n);
    try {
      await demo.control('speed', { speed: n });
      demo.say(n === 1 ? 'Real time: the Simulation runs at ×1.' : 'Fast-forward ×' + n + ': the crowd, the stats and the talk clock run ' + n + ' times faster.', false);
    } catch (e) {
      pendingUntil = 0;
      demo.say(e.message, true);
    }
  }
  function pressSpeed(n) {
    $('demo-speed').querySelectorAll('[data-speed]').forEach(b => { const v = String(Number(b.dataset.speed) === n); if (b.getAttribute('aria-pressed') !== v) b.setAttribute('aria-pressed', v); });
  }

  function render(s) {
    build();
    if (!built) return;
    const simMode = s.mode === 'simulation';
    const ev = s.event || {};
    const ended = ev.ended !== null && ev.ended !== undefined;
    $('demo-ffwd').hidden = !simMode;
    $('demo-speedbox').hidden = !simMode;
    const stop = $('demo-stop-analyse');
    stop.disabled = false;
    stop.textContent = ended ? 'Open the analysis' : 'Stop & analyse';
    const see = $('demo-see-analysis');
    if (see) see.hidden = !simMode;
    const sp = s.speed || { requested: 1, achieved: null };
    const req = Date.now() < pendingUntil ? pendingSpeed : sp.requested;
    pressSpeed(req);
    const chip = $('demo-speed-chip');
    // Short words, the speed first (a narrow header cuts the end of the chip, never the number), as it sits in the map's
    // header; the whole story is in its tooltip. When the simulator keeps up there is nothing to add: the blue speed
    // button already says it.
    let text = '', cls = 'demo-chip is-ok', tip = '';
    if (simMode && sp.requested > 1) {
      const a = sp.achieved;
      if (!fin(a)) {
        text = '×' + sp.requested + ' starting…';
        cls = 'demo-chip is-idle';
        tip = 'Fast-forward ×' + sp.requested + ' starts once the simulator sends its clock. Without a running simulator the Simulation stays at ×1.';
      } else if (a < sp.requested * 0.9) {
        const got = a >= 10 ? Math.round(a) : a.toFixed(1);
        text = '×' + got + ' only';
        cls = 'demo-chip is-warn';
        tip = '×' + sp.requested + ' was asked, but this computer cannot step the crowd that fast, so the whole Simulation (stats, dwell, alerts, talks) runs at ×' + got + ' instead. Fewer people run faster.';
      }
    }
    chip.hidden = !text;
    if (chip.textContent !== text) chip.textContent = text;
    chip.className = cls;
    chip.title = tip;
    // the Analysis tab's run card: its state at a glance, and the steps only where they apply (Simulation)
    const badge = $('demo-run-badge');
    if (badge) {
      const speed = Number(sp.requested) > 1 ? ' · ×' + sp.requested : '';
      const bt = !simMode ? '' : ended ? 'Ended' : 'Running' + speed;
      if (badge.textContent !== bt) badge.textContent = bt;
      badge.className = 'ov-badge ' + (ended ? 'is-idle' : 'is-ok');
      badge.hidden = !bt;
      badge.title = ended ? 'This run has ended. Analysis opens it again; Reset starts a new run.' : bt ? 'The simulated crowd is running' + (speed ? ' ' + sp.requested + ' times faster than real time' : ' in real time') + '.' : '';
    }
    const steps = $('demo-run-steps'), rt = $('demo-run-rt');
    if (steps) steps.hidden = !simMode;
    if (rt) rt.hidden = simMode;
    stop.title = ended ? 'Open the analysis of this run again: bottlenecks, stuck spots and layout suggestions.'
      : 'End this Simulation run (like End event: the reports are built) and open its analysis: bottlenecks, where people stood, stuck spots, crowded time and layout suggestions.';
  }

  // ------------------------------------------------------------ Stop & analyse and the analysis view
  async function stopAndAnalyse() {
    const s = demo.state.snapshot;
    const ev = (s && s.event) || {};
    if (ev.ended !== null && ev.ended !== undefined) return reopen();
    if (!window.confirm('Stop this Simulation run and analyse it? The event ends like End event: its event, booth and personal reports are built. Reset starts a new run.')) return;
    const btn = $('demo-stop-analyse');
    btn.disabled = true;
    try {
      const r = await fetch(demo.withToken('/api/demo/stop-analyse'), { method: 'POST' });
      const data = await r.json().catch(() => null);
      if (!r.ok) throw new Error((data && typeof data.detail === 'string') ? data.detail : 'Stop & analyse failed (' + r.status + ')');
      demo.say('Run stopped. The analysis and the reports are ready.', false);
      show(data, true);
    } catch (e) {
      demo.say(e.message, true);
    } finally {
      btn.disabled = false;
    }
  }
  async function reopen() {
    try {
      const r = await fetch(demo.withToken('/api/demo/analysis'));
      const data = await r.json().catch(() => null);
      if (!r.ok) throw new Error((data && typeof data.detail === 'string') ? data.detail : 'No analysis yet.');
      show(data);
    } catch (e) { demo.say(e.message, true); }
  }

  function mapSvg(data) {
    const v = demo.venue, an = data.analysis;
    if (!v) return '';
    const W = v.room.width, D = v.room.depth, S = 60 * Math.min(1, 12 / Math.max(W, D));   // a big venue: smaller scale
    const out = ['<svg class="an-map" viewBox="-10 -10 ' + (W * S + 20) + ' ' + (D * S + 20) + '" role="img" aria-label="Room map: where people stood, bottlenecks and stuck spots">',
      '<rect x="0" y="0" width="' + W * S + '" height="' + D * S + '" class="an-floor"/>'];
    const g = an.dwell.grid, c = an.dwell.cell;
    let top = 0;
    g.forEach(row => row.forEach(x => { if (x > top) top = x; }));
    if (top > 0) g.forEach((row, iy) => row.forEach((x, ix) => {
      if (x <= 0) return;
      const k = Math.min(1, x / top);
      out.push('<rect x="' + ix * c * S + '" y="' + iy * c * S + '" width="' + c * S + '" height="' + c * S + '" fill="rgba(35,112,205,' + (0.12 + 0.78 * k).toFixed(2) + ')"><title>' + x + ' person-minutes standing</title></rect>');
    }));
    (v.obstacles || []).forEach(o => out.push('<rect x="' + o[0] * S + '" y="' + o[1] * S + '" width="' + (o[2] - o[0]) * S + '" height="' + (o[3] - o[1]) * S + '" class="an-solid"/>'));
    v.booths.forEach(b => {
      const a = b.area;
      out.push('<rect x="' + a[0] * S + '" y="' + a[1] * S + '" width="' + (a[2] - a[0]) * S + '" height="' + (a[3] - a[1]) * S + '" class="an-area"/>' +
        '<text x="' + (a[0] + a[2]) / 2 * S + '" y="' + (a[1] + a[3]) / 2 * S + '" class="an-label">' + esc(b.name) + '</text>');
    });
    if (window.LocusLayoutDraw) out.push(LocusLayoutDraw.marks(v, W, D, m => Math.round(m * S * 10) / 10, { prefix: 'an', labels: false, k: 60 / S }));
    an.stuck.spots.forEach(p => {
      const x = p.at[0] * S, y = p.at[1] * S;
      out.push('<path d="M' + x + ' ' + (y - 9) + 'L' + (x + 9) + ' ' + y + 'L' + x + ' ' + (y + 9) + 'L' + (x - 9) + ' ' + y + 'Z" class="an-stuck"><title>Stuck spot: ' + esc(p.near) + '</title></path>');
    });
    an.bottlenecks.forEach((b, i) => {
      out.push('<g class="an-bn"><circle cx="' + b.at[0] * S + '" cy="' + b.at[1] * S + '" r="13"><title>Bottleneck ' + (i + 1) + ': ' + esc(b.near) + '</title></circle>' +
        '<text x="' + b.at[0] * S + '" y="' + (b.at[1] * S + 4) + '">' + (i + 1) + '</text></g>');
    });
    out.push('</svg>');
    return out.join('');
  }

  function section(title, body) { return '<section class="an-sec"><h3>' + esc(title) + '</h3>' + body + '</section>'; }

  // fresh: just stopped (suggested layouts start working out at once); otherwise they show if already worked out
  function show(data, fresh) {
    const an = data && data.analysis;
    if (!an) return;
    let el = $('an-view');
    if (!el) {
      el = document.createElement('div');
      el.id = 'an-view';
      el.className = 'an-view';
      el.setAttribute('role', 'dialog');
      el.setAttribute('aria-modal', 'true');
      el.setAttribute('aria-labelledby', 'an-title');
      document.body.append(el);
      el.addEventListener('click', e => {
        if (e.target === el || e.target.closest('[data-an-close]')) close();
        if (e.target.closest('#an-hint-hide')) {
          try { localStorage.setItem(HINT_KEY, '1'); } catch (_) { /* session only */ }
          const h = $('an-hint'); if (h) h.remove();
        }
      });
      document.addEventListener('keydown', e => { if (open && e.key === 'Escape') close(); });
    }
    let hintOff = false;
    try { hintOff = localStorage.getItem(HINT_KEY) === '1'; } catch (_) { /* no storage */ }
    const m = data.meta || {};
    const bn = an.bottlenecks.length
      ? '<ol class="an-list">' + an.bottlenecks.map(b => b.kind === 'door'
        ? '<li><strong>' + esc(b.near) + '</strong> · door jam · ' + b.width_m.toFixed(1) + ' m wide · jammed ' + pct(b.busy_share) + ' of the time (' + dur(b.jam_s) +
          ') · up to ' + b.queue_max + ' people queuing</li>'
        : '<li><strong>' + esc(b.near.charAt(0).toUpperCase() + b.near.slice(1)) + '</strong> · ' +
          (b.stuck ? b.stuck + ' times stuck (20 s or more, longest ' + dur(b.longest_s) + ') · ' : '') +
          (b.lost_min !== undefined ? b.lost_min + ' person-min standing · ' : '') +
          b.width_m.toFixed(1) + ' m wide · busy ' + pct(b.busy_share) + ' of the time · ' + b.density + ' people per m² while in use · ' +
          b.speed_mps + ' m/s' + (b.planner_narrow ? ' · <span class="an-flag" title="Edit layout shows this aisle as a red band: narrower than 0.9 m.">narrow in Edit layout</span>' : '') + '</li>').join('') + '</ol>'
      : '<p class="demo-muted">No bottleneck: no door jammed and nobody stood still again and again in an aisle.</p>';
    const doors = (an.doors || []).length
      ? '<table class="demo-table an-table an-doors"><thead><tr><th title="Each door of the layout, numbered as in Edit layout.">Door</th><th title="Entrance, exit, or in and out.">Role</th>' +
        '<th title="People who came in by this door.">In</th><th title="People who left by this door.">Out</th>' +
        '<th title="People queuing at the door (slow, within 1.5 m of it, not at a booth), on average over the run.">Queue (avg)</th>' +
        '<th title="The longest queue at the door.">Longest</th><th title="How long 4 or more people queued at the door.">Jammed</th></tr></thead><tbody>' +
        an.doors.map(d => '<tr><td>' + esc(d.name) + '</td><td>' + esc(d.role_text) + '</td><td>' + d.in + '</td><td>' + d.out + '</td><td>' +
          d.queue_avg.toFixed(1) + '</td><td>' + d.queue_max + '</td><td>' + dur(d.jam_s) + ' (' + pct(d.jam_share) + ')</td></tr>').join('') + '</tbody></table>'
      : '';
    const st = an.stuck;
    const stuck = '<p>Still in an aisle for ' + st.stuck_s + ' s or more (stuck): <strong>' + st.stuck + '</strong> times · ' + st.near_stuck_s + '–' + st.stuck_s +
      ' s (near-stuck): <strong>' + st.near_stuck + '</strong> times. Aisle chats count too.</p>' +
      (st.spots.length ? '<ul class="an-list">' + st.spots.map(p => '<li>' + esc(p.near.charAt(0).toUpperCase() + p.near.slice(1)) + ': ' + p.stuck + ' stuck, ' + p.near_stuck + ' near-stuck, longest ' + dur(p.longest_s) + '</li>').join('') + '</ul>' : '');
    const bl = an.blocking.length
      ? '<ul class="an-list">' + an.blocking.map(p => '<li>' + esc(p.a_name) + ' and ' + esc(p.b_name) + ': ' + dur(p.seconds) + ' (' + pct(p.share) + ' of the run)</li>').join('') + '</ul>'
      : '<p class="demo-muted">No two full booths stood in each other\'s way.</p>';
    const c = an.crowded;
    const crowded = (c.periods.length
      ? '<p>' + c.level + ' or more people in the room (peak ' + c.peak + ') for ' + dur(c.crowded_s) + ': ' + c.periods.map(p => hhmm(p.start) + '–' + hhmm(p.end)).join(', ') + '.</p>'
      : '<p class="demo-muted">The room never filled up.</p>') +
      '<p>2 or more people per m² somewhere: ' + dur(c.above2_s) + ' · 4 or more: ' + dur(c.above4_s) + ' · crowding alerts: ' + c.alerts + '.</p>';
    const intents = an.intentions.length
      ? '<table class="demo-table an-table"><thead><tr><th title="What the simulated visitors came for.">Visitors</th><th title="How many came with this intention.">People</th><th title="Whether they got what they came for.">Outcome</th><th title="Different booths each visited, on average.">Booths each</th><th title="Average time from arriving to leaving.">Time in room</th></tr></thead><tbody>' +
        an.intentions.map(r => '<tr><td>' + esc(r.label) + '</td><td>' + r.people + '</td><td>' + esc(r.outcome.text) + '</td><td>' + r.booths_per_visit + '</td><td>' + dur(r.avg_time_s) + '</td></tr>').join('') + '</tbody></table>'
      : '<p class="demo-muted">Intentions are known only for the simulated crowd.</p>';
    el.innerHTML =
      '<div class="an-box">' +
        '<header class="an-head"><div><h2 id="an-title">Analysis</h2><p class="demo-muted">What slowed people down in this run, and what to change in the layout · ' +
          esc(m.venue || '') + ' · ' + hhmm(m.started) + '–' + hhmm(m.ended) + ' (' + dur(m.duration_s) + ' simulated)</p></div>' +
          '<div class="an-actions"><a class="button demo-small" id="an-report" target="_blank" rel="noopener" href="' + esc(demo.withToken(data.report)) + '" title="Open the full event report in a new tab, with this analysis, to download or print.">Open full report</a>' +
          '<button type="button" class="button demo-small" data-an-close id="an-close" title="Close the analysis and go back to the live map (Esc).">Close</button></div></header>' +
        (hintOff ? '' : '<aside class="howto" id="an-hint" aria-label="How to read the analysis"><span class="howto-text"><strong>How to read this</strong> ' + esc(HINT) + '</span><button type="button" class="howto-hide" id="an-hint-hide" title="Hide this hint">Hide</button></aside>') +
        (an.summary ? '<p class="an-summary" id="an-summary"><strong>' + esc(an.summary) + '</strong></p>' : '') +
        '<section class="an-sec an-suggest"><h3>Suggestions</h3><ul class="an-list">' + an.suggestions.map(x => '<li>' + esc(x) + '</li>').join('') + '</ul></section>' +
        '<section class="an-sec an-sugg" id="an-sugg" aria-live="polite"></section>' +
        '<div class="an-grid"><div class="an-mapcol">' + mapSvg(data) +
          '<p class="an-key"><span class="an-k an-k-dwell"></span>Where people stood (darker: longer) <span class="an-k an-k-bn"></span>Bottleneck <span class="an-k an-k-stuck"></span>Stuck spot</p></div>' +
        '<div class="an-col">' + section('Bottlenecks', bn) + section('Stuck and near-stuck spots', stuck) + section('Booths that blocked each other', bl) + '</div></div>' +
        (doors ? section('Doors', doors) : '') +
        section('Crowded time', crowded) +
        section('What each kind of visitor got', intents) +
      '</div>';
    if (window.LocusSuggest && $('an-sugg')) window.LocusSuggest.mount($('an-sugg'), data, !!fresh);
    el.hidden = false;
    open = true;
    const closeBtn = $('an-close');
    if (closeBtn) closeBtn.focus();
  }
  function close() {
    const el = $('an-view');
    if (el) el.hidden = true;
    open = false;
  }

  window.LocusAnalysis = { show, close, reopen };
  demo.onSnapshot(render);
})();
