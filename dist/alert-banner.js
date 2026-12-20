// The organizer's crowding alert banner on #demo: a strip across the top of the map while a density alert is on
// (the hub's steady alerts: a hotspot at or above Alert at for 1 s, cleared after 3 s below). It names the place
// (nearest booth, door, stage or area), the density, the people in it and how long it has lasted; "Show on map"
// rings the hotspot. Several alerts: the worst (densest) one and "+N more". When the last one clears the banner says
// so for a few seconds, then goes. The estimated CO2 alert (environment module) is a second line.
// demo.js owns the socket and the map; this file only reads LocusDemo snapshots. The attendee and exhibitor pages
// never load it, and their frames carry no alert positions (backend/roles.py).
(() => {
  'use strict';
  const demo = window.LocusDemo;
  if (!demo) return;
  const $ = id => document.getElementById(id);
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const setHtml = (n, html) => { if (n.__html !== html) { n.__html = html; n.innerHTML = html; } };
  const setText = (n, text) => { if (n.textContent !== text) n.textContent = text; };
  const setClass = (n, cls) => { if (n.className !== cls) n.className = cls; };
  const CLEARED_MS = 5000;        // the "cleared" state stays this long
  const FOCUS_MS = 6000;          // "Show on map" rings the hotspot this long
  const RED_AT = 1.5;             // density at 1.5 x Alert at or more: red, else orange
  // SVG user units per metre: demo.js's scale (100 in the classroom, less on a big venue so the map keeps its size)
  const u = m => Math.round(m * ((window.LocusDemo && window.LocusDemo.scale) ? window.LocusDemo.scale() : 100) * 10) / 10;

  const dur = s => {
    if (!fin(s)) return '—';
    s = Math.max(0, Math.round(s));
    if (s < 60) return s + ' s';
    const m = Math.floor(s / 60), r = s % 60;
    return m < 60 ? m + ' min ' + String(r).padStart(2, '0') + ' s' : Math.floor(m / 60) + ' h ' + (m % 60) + ' min';
  };

  let el = null, shown = null, lastWhere = '', clearedUntil = 0, clearTimer = 0, focusTimer = 0, focusId = null;

  function ensure() {
    if (el && el.isConnected) return el;
    const wrap = document.querySelector('#demo-root .demo-map-wrap');
    if (!wrap) return null;
    el = document.createElement('div');
    el.id = 'demo-alert-banner';
    el.className = 'demo-alert-banner';
    el.setAttribute('role', 'alert');
    el.hidden = true;
    el.innerHTML =
      '<div class="dab-main"><span class="dab-icon" aria-hidden="true">!</span>' +
        '<span class="dab-text" id="dab-text"></span>' +
        '<span class="dab-more" id="dab-more" hidden></span>' +
        '<button type="button" class="button demo-small dab-show" id="dab-show" title="Ring the crowded spot on the map for a few seconds.">Show on map</button></div>' +
      '<div class="dab-air" id="dab-air" hidden></div>';
    wrap.insertBefore(el, wrap.firstChild);
    el.querySelector('#dab-show').addEventListener('click', () => { if (shown) focus(shown); });
    return el;
  }

  function worst(alerts) {
    return alerts.slice().sort((a, b) => (b.density - a.density) || ((b.people | 0) - (a.people | 0)))[0];
  }

  // Ring the hotspot (its outline, grown) in a layer above the dots; the map's own alert outline also pulses.
  function focus(a) {
    const svg = $('demo-map');
    if (!svg) return;
    let g = $('demo-l-focus');
    if (!g) {
      g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
      g.id = 'demo-l-focus';
      svg.appendChild(g);
    }
    const pts = (a.outline || []).filter(p => fin(p[0]) && fin(p[1]));
    let r = 1.2;
    for (const p of pts) r = Math.max(r, Math.hypot(p[0] - a.x, p[1] - a.y) + 0.6);
    const stroke = 8;                          // map units: the map keeps about the same size on any venue
    const ru = Math.max(u(r), 45);             // a ring that stands out on a 180 m festival map too
    g.innerHTML = '<circle class="dab-ring" cx="' + u(a.x) + '" cy="' + u(a.y) + '" r="' + ru + '" style="stroke-width:' + stroke + 'px"><title>Crowded here</title></circle>' +
      '<circle class="dab-ring dab-ring2" cx="' + u(a.x) + '" cy="' + u(a.y) + '" r="' + Math.round(ru * 1.6) + '" style="stroke-width:' + (stroke / 2) + 'px"/>';
    focusId = a.id;
    if (window.LocusDemo && typeof window.LocusDemo.focusMap === 'function') window.LocusDemo.focusMap(a.x, a.y, r);
    clearTimeout(focusTimer);
    focusTimer = setTimeout(unfocus, FOCUS_MS);
  }
  function unfocus() {
    const g = $('demo-l-focus');
    if (g) g.innerHTML = '';
    focusId = null;
  }

  function render(s) {
    const b = ensure();
    if (!b) return;
    const d = s.density || {};
    const alerts = (d.zones || []).filter(a => a && fin(a.density) && !a.clearing);   // zones, not groups
    const env = s.env || {};
    const air = !!env.alert;
    const now = Date.now();
    const airEl = b.querySelector('#dab-air');
    airEl.hidden = !air;
    if (air) setText(airEl, 'Air: estimated CO₂ ' + (fin(env.co2_ppm) ? Math.round(env.co2_ppm) : '—') + ' ppm (above the alert level). Open doors or windows, or slow arrivals.');

    if (alerts.length) {
      const a = worst(alerts);
      shown = a;
      lastWhere = a.where || '';
      clearTimeout(clearTimer); clearTimer = 0; clearedUntil = 0;
      const thr = fin(d.threshold) ? d.threshold : 5;
      const red = a.density >= RED_AT * thr;
      setClass(b, 'demo-alert-banner ' + (red ? 'is-red' : 'is-orange'));
      b.hidden = false;
      setHtml(b.querySelector('#dab-text'), '<strong>Crowded</strong>: <strong>' + esc(a.where || 'a booth') + '</strong> · ' +
        a.density.toFixed(1) + ' people/m² · ' + (a.people | 0) + ' people · for ' + esc(dur(a.for_s)) +
        (a.staff ? ' · <strong>' + esc(a.staff.who) + '</strong> ' + (a.staff.state === 'there' ? 'is there' : 'is going')
          : a.level === 'act' ? ' · <strong>send staff</strong>' : ''));
      const more = b.querySelector('#dab-more');
      more.hidden = alerts.length < 2;
      setText(more, '+' + (alerts.length - 1) + ' more');
      more.title = alerts.filter(x => x !== a).map(x => (x.where || '?') + ' ' + x.density.toFixed(1) + ' /m²').join(' · ');
      b.querySelector('#dab-show').hidden = false;
      if (focusId !== null && !alerts.some(x => x.id === focusId)) unfocus();
      return;
    }
    if (shown) {                              // the last alert just cleared: say so for a moment
      shown = null;
      clearedUntil = now + CLEARED_MS;
      clearTimeout(clearTimer);
      clearTimer = setTimeout(() => { clearTimer = 0; if (demo.state.snapshot) render(demo.state.snapshot); }, CLEARED_MS + 50);
      unfocus();
    }
    if (now < clearedUntil) {
      setClass(b, 'demo-alert-banner is-cleared');
      b.hidden = false;
      setHtml(b.querySelector('#dab-text'), '<strong>Cleared</strong>: no crowded zones now' + (lastWhere ? ' (was ' + esc(lastWhere) + ')' : '') + '.');
      b.querySelector('#dab-more').hidden = true;
      b.querySelector('#dab-show').hidden = true;
      return;
    }
    const early = (d.early || []).map(e => e.where);   // about 4 people in a square metre: a quiet step before an alert
    if (early.length) {
      setClass(b, 'demo-alert-banner is-early');
      b.hidden = false;
      setHtml(b.querySelector('#dab-text'), '<strong>Getting crowded</strong>: ' + esc(early.slice(0, 3).join(', ')) +
        (early.length > 3 ? ' and ' + (early.length - 3) + ' more' : ''));
      b.querySelector('#dab-more').hidden = true;
      b.querySelector('#dab-show').hidden = true;
      return;
    }
    if (air) {                                // only the air alert: a slimmer banner with the air line
      setClass(b, 'demo-alert-banner is-orange is-air-only');
      b.hidden = false;
      setHtml(b.querySelector('#dab-text'), '<strong>Air</strong>: estimated, not measured');
      b.querySelector('#dab-more').hidden = true;
      b.querySelector('#dab-show').hidden = true;
      return;
    }
    b.hidden = true;
  }

  demo.onSnapshot(render);
  demo.alertBanner = { render: () => demo.state.snapshot && render(demo.state.snapshot), focus };
})();
