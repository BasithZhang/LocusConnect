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
  // A stat tile: a label, the value, a detail line; the whole sentence is its tooltip. Only touched when it changes.
  // keep a number with its unit (and "≈" with its number) on one line: "8 min 50 s" may wrap only as "8 min | 50 s"
  const glue = t => String(t).replace(/ (s|min|h|m|AM|PM)\b/g, '\u00a0$1').replace(/ (\/m²|ppm|°C)/g, '\u00a0$1').replace(/≈ /g, '≈\u00a0');
  function stat(id, k, v, d, sentence) {
    const el = $(id);
    const html = '<span class="ov-k">' + esc(k) + '</span><span class="ov-v">' + esc(glue(v)) + '</span><span class="ov-d">' + esc(glue(d)) + '</span>';
    if (el.__html !== html) { el.__html = html; el.innerHTML = html; }
    if (el.title !== sentence) el.title = sentence;
  }
  function renderSafety(s) {
    const sf = s.stats && s.stats.safety;
    if (!sf) return;
    const peak = fin(sf.peak_density);
    stat('demo-peak', 'Peak density', peak ? sf.peak_density.toFixed(1) + ' /m²' : '—',
      peak ? boothName(sf.peak_booth_id) + ' · ' + hhmm(sf.peak_t) : 'No peak yet',
      peak ? 'Peak ' + sf.peak_density.toFixed(1) + ' people per m² near ' + boothName(sf.peak_booth_id) + ' at ' + hhmm(sf.peak_t) : 'No peak yet');
    stat('demo-above', 'Time ≥ 2 /m²', dur(sf.above2_s), '≥ 4 /m²: ' + dur(sf.above4_s),
      'At or above 2 people per m²: ' + dur(sf.above2_s) + ' · at or above 4: ' + dur(sf.above4_s));
    const v = demo.venue;
    const exits = v && Array.isArray(v.doors) && v.doors.length ? v.doors.filter(d => d.role !== 'entrance') : [];
    const door = exits.length ? exits.reduce((s, d) => s + d.span[1] - d.span[0], 0) : (v && v.door ? (v.door[1] - v.door[0]) : 1);
    const via = door.toFixed(1) + ' m ' + (exits.length > 1 ? 'of exits' : 'door');
    stat('demo-clear-time', 'Time to empty', '≈ ' + dur(sf.clear_s), via + ' · estimate',
      'If everyone left now: about ' + dur(sf.clear_s) + ' through the ' + via + ' (estimated)');
  }
  let assumeKey = '';
  function renderAir(s) {
    const e = s.env;
    if (!e) return;
    const air = $('demo-air');                       // the Air card's status badge
    air.textContent = e.air;
    air.className = 'is-' + String(e.air || 'ok').toLowerCase();
    air.title = 'Air: ' + e.air + ' (estimated from the people in the room and the ventilation)';
    $('demo-co2').textContent = glue('≈ ' + e.co2_ppm + ' ppm');
    $('demo-temp').textContent = glue('≈ ' + Number(e.temp_c).toFixed(1) + ' °C');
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
  // Three tiles (now, so far, the last minute), then a card per chart: people in the room, CO₂ and temperature
  // (estimated), and walking in and out per minute. One series per line chart, so its card's title names it (no
  // legend); 2 px lines in the app blue, a hairline grid with round ticks, the limits dashed and named. A crosshair and a
  // tooltip follow the pointer, or the arrow keys once a chart has focus. Table shows the same numbers minute by minute.
  const isTab = t => { const l = $('demo-lower'); return l && l.dataset.tab === t; };
  const BLUE = '#2563EB', CORAL = '#DC5A40';           // the app's blue and coral: checked apart for colour-blind readers
  const VIEW_KEY = 'locus.demo.trends.view';
  let trendsView = (() => { try { return localStorage.getItem(VIEW_KEY) === 'table' ? 'table' : 'charts'; } catch (_) { return 'charts'; } })();
  const intFmt = new Intl.NumberFormat();
  const int = n => intFmt.format(Math.round(n));
  const ui = () => demo.ui || { head: (i, t, r) => '<h3 class="ov-head"><span class="ov-title">' + t + '</span>' + (r || '') + '</h3>', stat: (k, v, d) => k + ' ' + v + ' ' + d };
  const f1 = v => (Math.round(v * 10) / 10).toFixed(1);

  // round ticks: 3 or 4 steps of 1, 2, 2.5 or 5 times a power of ten
  function niceScale(lo, hi, n, zero, minStep) {
    if (zero) lo = Math.min(0, lo);
    if (!(hi > lo)) hi = lo + (minStep || 1);
    const raw = (hi - lo) / n, p = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / p;
    const step = Math.max(minStep || 0, (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p);
    const y0 = Math.floor(lo / step + 1e-9) * step, y1 = Math.max(y0 + step, Math.ceil(hi / step - 1e-9) * step);
    const ticks = [];
    for (let v = y0; v <= y1 + step / 2; v += step) ticks.push(Math.round(v / step) * step);
    return { y0, y1, ticks, step };
  }
  const tickText = (v, step) => step >= 1 ? int(v) : v.toFixed(1);
  const px = v => v.toFixed(1);

  // A line chart into its card: pts [[t, v]], o: {name, fmt(v), zero, minStep, minSpan, refs [[v, label]], area}
  function lineChart(el, pts, o) {
    const W = Math.max(220, Math.round(el.clientWidth)), H = 132, L = 40, R = 12, T = 12, B = 22;
    let x0 = pts[0][0], x1 = pts[pts.length - 1][0];
    if (x1 <= x0) x1 = x0 + 60;
    const ys = pts.map(p => p[1]);
    const top = Math.max(...ys), low = Math.min(...ys);
    // the first limit always shows (how far from it), the next only once the line gets past the one before
    const refs = (o.refs || []).filter((r, i) => i === 0 || top > o.refs[i - 1][0]);
    let lo = Math.min(low, ...refs.map(r => r[0])), hi = Math.max(top, ...refs.map(r => r[0]));
    if (!o.zero) {
      const span = Math.max(hi - lo, o.minSpan || 0), mid = (hi + lo) / 2;
      lo = Math.min(lo, mid - span / 2) - span * 0.08; hi = Math.max(hi, mid + span / 2) + span * 0.08;
    }
    const sc = niceScale(lo, hi, 3, o.zero, o.minStep);
    const sx = x => L + (x - x0) / (x1 - x0) * (W - L - R), sy = y => T + (H - T - B) * (1 - (y - sc.y0) / (sc.y1 - sc.y0));
    const base = sy(sc.y0);
    let svg = '<svg class="tr-svg" viewBox="0 0 ' + W + ' ' + H + '" width="' + W + '" height="' + H + '" role="img" aria-label="' + esc(o.name + ' over time: now ' + o.fmt(ys[ys.length - 1]) +
      ', lowest ' + o.fmt(low) + ', highest ' + o.fmt(top)) + '">';
    sc.ticks.forEach(v => {
      const y = px(sy(v));
      svg += '<line class="tr-grid' + (v === sc.y0 ? ' tr-base' : '') + '" x1="' + L + '" x2="' + (W - R) + '" y1="' + y + '" y2="' + y + '"/>' +
        '<text class="tr-tick" x="' + (L - 7) + '" y="' + px(sy(v) + 3.5) + '" text-anchor="end">' + tickText(v, sc.step) + '</text>';
    });
    [[x0, 'start', L], [(x0 + x1) / 2, 'middle', null], [x1, 'end', W - R]].forEach(([x, anchor, at]) => {
      svg += '<text class="tr-tick" x="' + px(at === null ? sx(x) : at) + '" y="' + (H - 6) + '" text-anchor="' + anchor + '">' + esc(hhmm(x)) + '</text>';
    });
    refs.forEach(([v, label]) => {
      const y = sy(v);
      svg += '<line class="tr-ref" x1="' + L + '" x2="' + (W - R) + '" y1="' + px(y) + '" y2="' + px(y) + '"/>' +
        '<text class="tr-ref-label" x="' + (W - R - 2) + '" y="' + px(y - 4) + '" text-anchor="end">' + esc(label) + '</text>';
    });
    const line = pts.map((p, i) => (i ? 'L' : 'M') + px(sx(p[0])) + ' ' + px(sy(p[1]))).join('');
    if (o.area) svg += '<path class="tr-area" d="' + line + 'L' + px(sx(pts[pts.length - 1][0])) + ' ' + px(base) + 'L' + px(sx(pts[0][0])) + ' ' + px(base) + 'Z"/>';
    const last = pts[pts.length - 1];
    svg += '<path class="tr-line" d="' + line + '"/><circle class="tr-end" cx="' + px(sx(last[0])) + '" cy="' + px(sy(last[1])) + '" r="4"/>' +
      '<g class="tr-hover"></g></svg>';
    el.__c = {
      W, n: pts.length, xAt: i => sx(pts[i][0]),
      nearest: x => { let b = 0; pts.forEach((p, i) => { if (Math.abs(sx(p[0]) - x) < Math.abs(sx(pts[b][0]) - x)) b = i; }); return b; },
      mark: i => '<line class="tr-cross" x1="' + px(sx(pts[i][0])) + '" x2="' + px(sx(pts[i][0])) + '" y1="' + T + '" y2="' + px(base) + '"/>' +
        '<circle class="tr-dot" cx="' + px(sx(pts[i][0])) + '" cy="' + px(sy(pts[i][1])) + '" r="4.5"/>',
      tip: i => '<strong>' + esc(o.fmt(pts[i][1])) + '</strong><span>' + esc(hhmm(pts[i][0])) + '</span>',
    };
    el.innerHTML = svg + '<div class="tr-tip" role="status" aria-live="polite" hidden></div>';
    hover(el);
  }

  // In and out per minute: in above the line (blue), out below it (coral), one slot per minute
  function flowChart(el, rows) {
    const W = Math.max(220, Math.round(el.clientWidth)), H = 128, L = 40, R = 12, T = 10, B = 22;
    const max = Math.max(1, ...rows.map(r => Math.max(r.i, r.o)));
    const sc = niceScale(0, max, 2, true, 1);
    const half = (H - T - B) / 2, mid = T + half, h = v => half * v / sc.y1;
    const slot = (W - L - R) / rows.length, bw = Math.max(3, Math.min(14, slot - 4));
    const cx = i => L + slot * (i + 0.5);
    // a bar with a rounded data end (4 px) and a square end on the middle line
    const bar = (x, y0, len, up) => {
      if (len <= 0) return '';
      const r = Math.min(4, len, bw / 2), y1 = up ? y0 - len : y0 + len, s = up ? 1 : -1, xl = x - bw / 2, xr = x + bw / 2;
      return 'M' + px(xl) + ' ' + px(y0) + 'V' + px(y1 + s * r) + 'Q' + px(xl) + ' ' + px(y1) + ' ' + px(xl + r) + ' ' + px(y1) +
        'H' + px(xr - r) + 'Q' + px(xr) + ' ' + px(y1) + ' ' + px(xr) + ' ' + px(y1 + s * r) + 'V' + px(y0) + 'Z';
    };
    let svg = '<svg class="tr-svg" viewBox="0 0 ' + W + ' ' + H + '" width="' + W + '" height="' + H + '" role="img" aria-label="' +
      esc('Walking in and out per minute, the last ' + rows.length + ' minutes: ' + rows.reduce((s, r) => s + r.i, 0) + ' came in, ' + rows.reduce((s, r) => s + r.o, 0) + ' left') + '">';
    [[sc.y1, mid - half], [0, mid], [sc.y1, mid + half]].forEach(([v, y], k) => {
      svg += '<line class="tr-grid' + (k === 1 ? ' tr-base' : '') + '" x1="' + L + '" x2="' + (W - R) + '" y1="' + px(y) + '" y2="' + px(y) + '"/>' +
        '<text class="tr-tick" x="' + (L - 7) + '" y="' + px(y + 3.5) + '" text-anchor="end">' + int(v) + '</text>';
    });
    let ins = '', outs = '';
    rows.forEach((r, i) => { ins += bar(cx(i), mid - 1, h(r.i), true); outs += bar(cx(i), mid + 1, h(r.o), false); });
    svg += '<path class="tr-in" d="' + ins + '"/><path class="tr-out" d="' + outs + '"/>';
    const first = rows[0], lastRow = rows[rows.length - 1];
    svg += '<text class="tr-tick" x="' + L + '" y="' + (H - 6) + '" text-anchor="start">' + esc(hhmm(first.t)) + '</text>' +
      '<text class="tr-tick" x="' + (W - R) + '" y="' + (H - 6) + '" text-anchor="end">' + esc(hhmm(lastRow.t)) + '</text><g class="tr-hover"></g></svg>';
    el.__c = {
      W, n: rows.length, xAt: cx,
      nearest: x => Math.max(0, Math.min(rows.length - 1, Math.floor((x - L) / slot))),
      mark: i => '<rect class="tr-slot" x="' + px(cx(i) - slot / 2) + '" y="' + T + '" width="' + px(slot) + '" height="' + px(H - T - B) + '" rx="3"/>',
      tip: i => '<strong>' + rows[i].i + ' in · ' + rows[i].o + ' out</strong><span>' + esc(hhmm(rows[i].t)) + (i === rows.length - 1 ? ' · this minute' : '') + '</span>',
    };
    el.innerHTML = svg + '<div class="tr-tip" role="status" aria-live="polite" hidden></div>';
    hover(el);
  }

  // The crosshair and the tooltip (pointer, or arrow keys with focus); kept at its place while the chart redraws
  function hover(el) {
    const paint = () => {
      const c = el.__c, g = el.querySelector('.tr-hover'), tip = el.querySelector('.tr-tip');
      if (!c || !g || !tip) return;
      const i = el.__i;
      if (i === null || i === undefined || i >= c.n) { g.innerHTML = ''; tip.hidden = true; return; }
      g.innerHTML = c.mark(i);
      tip.innerHTML = c.tip(i);
      tip.hidden = false;
      const w = el.clientWidth, tw = tip.offsetWidth, x = c.xAt(i) * w / c.W;
      tip.style.left = Math.max(0, Math.min(w - tw, x - tw / 2)) + 'px';
    };
    el.__paint = paint;
    if (!el.__wired) {
      el.__wired = true;
      el.tabIndex = 0;
      const at = e => { const c = el.__c, svg = el.querySelector('svg'); if (!c || !svg) return null; const r = svg.getBoundingClientRect(); return c.nearest((e.clientX - r.left) * c.W / r.width); };
      el.addEventListener('pointermove', e => { const i = at(e); if (i !== null && i !== el.__i) { el.__i = i; paint(); } });
      el.addEventListener('pointerleave', () => { if (document.activeElement !== el) { el.__i = null; paint(); } });
      el.addEventListener('focus', () => { if (el.__c && (el.__i === null || el.__i === undefined)) { el.__i = el.__c.n - 1; paint(); } });
      el.addEventListener('blur', () => { el.__i = null; paint(); });
      el.addEventListener('keydown', e => {
        const c = el.__c;
        if (!c) return;
        const cur = el.__i === null || el.__i === undefined ? c.n - 1 : el.__i;
        const next = { ArrowLeft: cur - 1, ArrowRight: cur + 1, Home: 0, End: c.n - 1 }[e.key];
        if (next === undefined) return;
        e.preventDefault();
        el.__i = Math.max(0, Math.min(c.n - 1, next));
        paint();
      });
    }
    if (el.__i !== null && el.__i !== undefined) { el.__i = Math.min(el.__i, el.__c.n - 1); paint(); }
  }

  // minute by minute (newest first): the flows, and the people and air at the end of each minute
  function minuteRows(st, e, started) {
    const per = new Map((st.flows.per_min || []).map(([m, i, o]) => [m, [i, o]]));
    const last = Math.max(-1, ...per.keys(), ...st.curve.map(p => Math.floor((p[0] - started) / 60)));
    const at = (curve, t1, k) => { let v = null; for (const p of curve) { if (p[0] < t1) v = p[k]; else break; } return v; };
    const rows = [];
    for (let m = last; m >= Math.max(0, last - 59); m--) {
      const t0 = started + m * 60, t1 = t0 + 60, f = per.get(m) || [0, 0];
      rows.push({ t: t0, i: f[0], o: f[1], people: at(st.curve, t1, 1), co2: at(e.curve || [], t1, 1), temp: at(e.curve || [], t1, 2) });
    }
    return rows;
  }

  let trendsKey = '', trendsAt = 0;
  function trendsShell(el) {
    if ($('demo-trends-main')) return;
    el.innerHTML = '<div class="demo-panel-head"><h2>Trends</h2><span class="mini-label">ATTENDANCE · FLOWS · AIR (ESTIMATED)</span></div>' +
      '<div class="demo-scroll demo-trends-body">' +
        '<div class="ov-stats tr-kpi" id="demo-attendance"><div class="ov-stat" id="demo-tr-now"></div><div class="ov-stat" id="demo-tr-sofar"></div><div class="ov-stat" id="demo-tr-flow"></div></div>' +
        '<div class="demo-seg demo-seg-sm tr-view" role="group" aria-label="Trends view" title="Charts, or the same numbers as a table.">' +
          '<button type="button" data-view="charts" aria-pressed="true" title="Show the trends as charts.">Charts</button>' +
          '<button type="button" data-view="table" aria-pressed="false" title="Show the same numbers minute by minute, as a table.">Table</button></div>' +
        '<div id="demo-trends-main"></div></div>';
    el.querySelector('.tr-view').addEventListener('click', ev => {
      const b = ev.target.closest('[data-view]');
      if (!b || b.dataset.view === trendsView) return;
      trendsView = b.dataset.view;
      try { localStorage.setItem(VIEW_KEY, trendsView); } catch (_) { /* session only */ }
      trendsKey = '';
      renderTrends(demo.state.snapshot);
    });
  }
  function renderTrends(s) {
    const el = $('demo-trends');
    if (!el || !s || !s.stats || !isTab('trends')) return;
    const now = Date.now();
    if (trendsKey && now - trendsAt < 1000) return;
    trendsAt = now;
    trendsShell(el);
    const st = s.stats, a = st.attendance, f = st.flows, e = s.env || {};
    const T = ui().stat;
    const set = (id, html, tip) => { const x = $(id); if (x.__html !== html) { x.__html = html; x.innerHTML = html; } if (x.title !== tip) x.title = tip; };
    set('demo-tr-now', T('In the room', int(a.now), fin(a.peak_t) && a.peak ? glue('peak\u00a0' + int(a.peak) + ' · ' + esc(hhmm(a.peak_t))) : 'no peak yet'),
      'People in the room now' + (fin(a.peak_t) && a.peak ? '; the most at once was ' + a.peak + ' at ' + hhmm(a.peak_t) : ''));
    set('demo-tr-sofar', T('Visitors so far', int(a.so_far), fin(a.avg_visit_s) ? 'stay ' + esc(dur(a.avg_visit_s)).replace(/ (s|min|h)\b/g, '\u00a0$1') : '&nbsp;'),
      'Different people this event' + (fin(a.avg_visit_s) ? '; on average a person stayed ' + dur(a.avg_visit_s) : ''));
    set('demo-tr-flow', T('Last minute', int(f.in_last_min) + ' / ' + int(f.out_last_min), 'came in / left'),
      'In the last minute ' + f.in_last_min + ' came in and ' + f.out_last_min + ' left');
    el.querySelectorAll('.tr-view [data-view]').forEach(b => { const v = String(b.dataset.view === trendsView); if (b.getAttribute('aria-pressed') !== v) b.setAttribute('aria-pressed', v); });

    const main = $('demo-trends-main');
    const w = main.clientWidth;
    const cur = e.curve || [];
    const k = JSON.stringify([trendsView, w, st.curve.length, st.curve[st.curve.length - 1], cur.length, cur[cur.length - 1], f.per_min, s.event && s.event.started, a.so_far]);
    if (k === trendsKey) return;
    trendsKey = k;
    if (!st.curve.length || !a.so_far) {
      main.innerHTML = '<div class="demo-side-block ov-card"><p class="ov-empty">No data yet. Start the simulated crowd or connect a tag; the curves fill every 10 s.</p></div>';
      main.__built = '';
      return;
    }
    const started = s.event && fin(s.event.started) ? s.event.started : st.curve[0][0];
    if (trendsView === 'table') {
      const rows = minuteRows(st, e, started);
      const cell = (v, fmt) => v === null || v === undefined ? '<td class="tr-none">—</td>' : '<td>' + fmt(v) + '</td>';
      main.innerHTML = '<div class="demo-side-block ov-card">' + ui().head('trends', 'Minute by minute <span class="ov-title-note">newest first</span>') +
        '<div class="tr-table-wrap"><table class="tr-table"><thead><tr><th scope="col" title="The minute, by its start.">Minute</th><th scope="col" title="People in the room at the end of the minute.">People</th>' +
        '<th scope="col" title="People who came in during the minute.">In</th><th scope="col" title="People who left during the minute.">Out</th>' +
        '<th scope="col" title="Estimated CO₂ at the end of the minute, in ppm.">CO₂</th><th scope="col" title="Estimated temperature at the end of the minute, in °C.">°C</th></tr></thead><tbody>' +
        rows.map(r => '<tr><th scope="row">' + esc(hhmm(r.t)) + '</th>' + cell(r.people, int) + cell(r.i, int) + cell(r.o, int) + cell(r.co2, int) + cell(r.temp, f1) + '</tr>').join('') +
        '</tbody></table></div><p class="ov-note">The last hour at most. People, CO₂ and °C cover the last 30 minutes; the air is estimated.</p></div>';
      main.__built = '';
      return;
    }
    if (main.__built !== 'charts') {
      const h = ui().head;
      main.innerHTML =
        '<div class="demo-side-block ov-card tr-card">' + h('crowd', 'People in the room') + '<div class="tr-chart" id="demo-attendance-chart"></div></div>' +
        '<div class="demo-side-block ov-card tr-card">' + h('air', 'CO₂ <span class="ov-title-note">estimated</span>', '<span class="tr-now" id="demo-tr-co2"></span>') + '<div class="tr-chart" id="demo-env-chart"></div></div>' +
        '<div class="demo-side-block ov-card tr-card">' + h('temp', 'Temperature <span class="ov-title-note">estimated</span>', '<span class="tr-now" id="demo-tr-temp"></span>') + '<div class="tr-chart" id="demo-temp-chart"></div></div>' +
        '<div class="demo-side-block ov-card tr-card">' + h('flow', 'In and out per minute', '<span class="tr-legend"><i class="tr-key-in"></i>In<i class="tr-key-out"></i>Out</span>') + '<div class="tr-chart" id="demo-flow"></div></div>';
      main.__built = 'charts';
    }
    lineChart($('demo-attendance-chart'), st.curve, { name: 'People in the room', fmt: v => int(v) + (v === 1 ? ' person' : ' people'), zero: true, minStep: 1, area: true });
    const co2 = cur.map(p => [p[0], p[1]]), temp = cur.map(p => [p[0], p[2]]);
    if (co2.length) {
      lineChart($('demo-env-chart'), co2, { name: 'CO₂ (estimated)', fmt: v => '≈ ' + int(v) + ' ppm', minStep: 10, minSpan: 200, refs: [[1000, '1000 ppm · stuffy'], [1400, '1400 ppm · poor']] });
      lineChart($('demo-temp-chart'), temp, { name: 'Temperature (estimated)', fmt: v => '≈ ' + f1(v) + ' °C', minSpan: 1 });
      $('demo-tr-co2').textContent = '≈\u00a0' + int(co2[co2.length - 1][1]) + '\u00a0ppm';
      $('demo-tr-temp').textContent = '≈\u00a0' + f1(temp[temp.length - 1][1]) + '\u00a0°C';
    }
    // the last 15 minutes, every minute (a quiet minute is a gap, not missing)
    const per = new Map((f.per_min || []).map(([m, i, o]) => [m, [i, o]]));
    const lastM = Math.max(0, ...per.keys(), Math.floor((st.curve[st.curve.length - 1][0] - started) / 60));
    const rows = [];
    for (let m = Math.max(0, lastM - 14); m <= lastM; m++) { const x = per.get(m) || [0, 0]; rows.push({ t: started + m * 60, i: x[0], o: x[1] }); }
    flowChart($('demo-flow'), rows);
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
  // One card for this event (its state, its report, then its booth reports and personal summaries), one for the past
  // events (a line each: when, how long, how many, how it ended), then the exhibitor links and the visitor phones.
  const ENDED_BY = { end: 'ended with End event', reset: 'ended by Reset', stop: 'ended by Stop & analyse', layout: 'ended by a layout change',
    shutdown: 'ended when the server stopped' };
  const day = t => fin(t) ? new Date(t * 1000).toLocaleDateString([], { day: 'numeric', month: 'short' }) : '';
  const span = e => hhmm(e.started) + (fin(e.ended) ? '–' + hhmm(e.ended) : '');
  const people = n => int(n) + (n === 1 ? ' person' : ' people');
  function moreReports(e) {          // the booth reports and the personal summaries, folded
    const b = e.booths || [], p = e.people_reports || [];
    const key = esc(e.id || 'current');
    return (b.length ? '<details class="rp-more" data-k="' + key + '-b"><summary title="Show this event\'s booth reports.">Booth reports <span class="ov-count">' + b.length + '</span></summary>' +
        '<div class="rp-chips">' + b.map(x => '<a href="' + esc(x.url) + '" target="_blank" rel="noopener" title="Open ' + esc(x.name) + '\'s booth report in a new tab.">' + esc(x.name) + '</a>').join('') + '</div></details>' : '') +
      (p.length ? '<details class="rp-more" data-k="' + key + '-p"><summary title="Show the personal summaries of this event\'s visitors.">Personal summaries <span class="ov-count">' + p.length + '</span></summary>' +
        '<div class="rp-people">' + p.map(x => '<a href="' + esc(x.url) + '" target="_blank" rel="noopener" title="Open ' + esc(x.tag) + '\'s personal summary in a new tab.">' + esc(x.tag) + '</a>').join('') + '</div></details>' : '');
  }
  function currentCard(e) {
    const ended = fin(e.ended);
    const badge = '<span class="ov-badge ' + (ended ? 'is-idle' : 'is-ok') + '">' + (ended ? 'Ended' : 'Running') + '</span>';
    return '<div class="demo-side-block ov-card rp-card">' + ui().head('event', 'This event', badge) +
      '<p class="rp-when"><strong>' + esc(ended ? day(e.started) + ' · ' + span(e) : 'Since ' + hhmm(e.started)) + '</strong>' +
        '<span>' + esc((ended ? dur(e.ended - e.started) + ' · ' : '') + people(e.people | 0)) + '</span></p>' +
      (e.report ? '<a class="button demo-small primary ov-wide" href="' + esc(withToken(e.report)) + '" target="_blank" rel="noopener" title="Open the event report in a new tab, to read, download or print.">Open the event report</a>'
        : '<p class="ov-note">Press <strong>End event</strong> at the top to build its event, booth and personal reports. Reset also ends it and keeps them.</p>') +
      moreReports(e) + '</div>';
  }
  function pastCard(list, mode) {
    return '<div class="demo-side-block ov-card rp-card">' + ui().head('history', 'Past events' + (mode ? ' <span class="ov-title-note">' + esc(mode) + '</span>' : ''), '<span class="ov-count">' + list.length + '</span>') +
      '<ul class="rp-past">' + list.map(e => '<li class="rp-ev"><div class="rp-ev-row"><div class="rp-ev-txt"><strong title="Event ' + esc(e.id) + '">' + esc(day(e.started) + ' · ' + span(e)) + '</strong>' +
          '<span>' + esc((fin(e.ended) && fin(e.started) ? dur(e.ended - e.started) + ' · ' : '') + people(e.people | 0) + (ENDED_BY[e.ended_by] ? ' · ' + ENDED_BY[e.ended_by] : '')) + '</span></div>' +
          (e.report ? '<a class="button demo-small" href="' + esc(withToken(e.report)) + '" target="_blank" rel="noopener" title="Open the report of this event in a new tab.">Report</a>' : '<span class="rp-none">No report</span>') +
        '</div>' + moreReports(e) + '</li>').join('') + '</ul></div>';
  }
  // The panel is built once; the report list and the exhibitor links are refreshed separately, so an open QR code
  // stays open while the report list polls (and an open list of reports stays open too).
  let linksKey = '';
  function renderReports() {
    const el = $('demo-reports');
    if (!el) return;
    if (!$('demo-report-list')) {
      reportsKey = ''; linksKey = '';
      const h = ui().head;
      el.innerHTML = '<div class="demo-panel-head"><h2>Reports &amp; links</h2><span class="mini-label">THIS EVENT · PAST EVENTS · EXHIBITOR LINKS</span></div>' +
        '<div class="demo-scroll demo-reports-body"><div id="demo-report-list"></div>' +
        '<div class="demo-side-block ov-card rp-card">' + h('link', 'Exhibitor links') +
          '<p class="ov-lead">Each booth has a private code for this server run. Give the exhibitor its link or QR code.</p>' +
          '<table class="rp-links"><thead><tr><th scope="col">Booth</th><th scope="col"><span class="dn-vh">Link</span></th></tr></thead><tbody id="demo-exhibitor-links"></tbody></table></div>' +
        '<div class="demo-side-block ov-card rp-card">' + h('phone', 'Visitor phones') +
          '<p class="ov-lead">Phones never list other people. Open the phone page as a simulated visitor to see what an attendee sees.</p>' +
          '<button type="button" class="button demo-small ov-wide" id="demo-reports-random" title="Open the phone page as a random simulated person, in a new tab.">Open as a random visitor</button>' +
          '<p class="ov-note">Visitors use the <a href="#attendee" title="Open the Attendee page with the phone QR code.">Attendee page</a> (phone QR code and a live phone preview).</p></div></div>';
    }
    const k = JSON.stringify(events);
    if (k !== reportsKey) {
      reportsKey = k;
      const box = $('demo-report-list');
      const open = new Set(Array.from(box.querySelectorAll('details[open]')).map(d => d.dataset.k));
      const cur = events && events.current && (events.current.report || events.current.people) ? events.current : null;
      const past = events ? events.past || [] : [];
      const hasReports = (cur || past.length) && ((events.current && events.current.report) || past.length);
      const mode = events && events.mode ? (events.mode === 'realtime' ? 'Real-time' : 'Simulation') : '';
      box.innerHTML = hasReports ? (cur ? currentCard(cur) : '') + (past.length ? pastCard(past, mode) : '')
        : '<div class="demo-side-block ov-card">' + ui().head('reports', 'Reports') +
          '<p class="ov-empty">No reports yet. Press End event to build them; Reset also ends the event and keeps its reports.</p></div>';
      box.querySelectorAll('details[data-k]').forEach(d => { if (open.has(d.dataset.k)) d.open = true; });
    }
    const lk = links ? JSON.stringify(links.exhibitors) : '';
    if (lk !== linksKey) {
      linksKey = lk;
      $('demo-exhibitor-links').innerHTML = links ? links.exhibitors.map(x => '<tr><td class="rp-booth"><span class="rp-bname">' + esc(x.name) + '</span>' +
          '<code class="rp-code" title="This booth\'s private code">' + esc(x.code) + '</code></td>' +
        '<td class="rp-act"><div class="rp-btns"><button type="button" class="button demo-small" data-copy="' + esc(x.path) + '" title="Copy this booth\'s private exhibitor link.">Copy link</button>' +
        '<button type="button" class="button demo-small" data-qr="' + esc(x.path) + '" aria-expanded="false" title="Show or hide this booth\'s QR code.">Show QR</button></div>' +
        '<div class="demo-inline-qr" hidden></div></td></tr>').join('') : '';
    }
  }
  async function onReportsClick(e) {
    const copyBtn = e.target.closest('[data-copy]');
    if (copyBtn) {
      const path = copyBtn.dataset.copy;
      const url = (demo.lanUrl && demo.lanUrl(path)) || location.origin + path;
      try { await navigator.clipboard.writeText(url); copyBtn.textContent = 'Copied'; } catch (_) { copyBtn.textContent = 'Copy failed'; }
      setTimeout(() => { copyBtn.textContent = 'Copy link'; }, 1800);
      return;
    }
    const qrBtn = e.target.closest('[data-qr]');
    if (qrBtn) {
      const box = qrBtn.closest('td').querySelector('.demo-inline-qr');     // under the row's two buttons
      if (!box) return;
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
