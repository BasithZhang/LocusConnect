// Live demo part: the dashboard's Exhibitor (#exhibitor) and Attendee (#attendee) launcher pages.
// Each shows a role's app in a live preview, with its QR code and link. These pages run on the organizer's
// computer, so they may show the booth codes. The /ws/demo socket (LocusDemo) stays open across the Live demo pages.
(() => {
  'use strict';
  const exPage = document.getElementById('page-exhibitor');
  const atPage = document.getElementById('page-attendee');
  if (!exPage || !atPage) return;
  const $ = id => document.getElementById(id);
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const tokened = u => window.LocusDemo && window.LocusDemo.withToken ? window.LocusDemo.withToken(u) : u;
  const pageOf = () => (window.LocusParts ? window.LocusParts.resolve(location.hash).page : '');

  let links = null;
  async function loadLinks() {
    try {
      const r = await fetch(tokened('/api/demo/links'));
      if (r.ok) links = await r.json();
    } catch (_) { /* keep the last answer */ }
    return links;
  }

  function absolute(path) { return location.origin + path; }

  function qrBlock(el, path, what) {
    const demo = window.LocusDemo;
    const url = demo && demo.lanUrl ? demo.lanUrl(path) : null;
    if (!url) {
      el.innerHTML = '<p class="demo-qr-note">QR code: start the server with <code>LOCUSCONNECT_HOST=0.0.0.0</code> so a phone on the same Wi-Fi can open ' +
        esc(what) + '. On this computer: <a href="' + esc(path) + '" target="_blank" rel="noopener" title="Open it in a new tab.">' + esc(absolute(path)) + '</a></p>';
      return;
    }
    const svg = demo.qrSvg(url);
    el.innerHTML = (svg ? '<div class="demo-qr" role="img" aria-label="QR code for ' + esc(url) + '">' + svg + '</div>' : '') +
      '<p class="demo-muted"><a href="' + esc(url) + '" target="_blank" rel="noopener" title="The address the QR code opens.">' + esc(url) + '</a></p>';
  }

  async function copy(text, feedbackId) {
    let ok = false;
    try { await navigator.clipboard.writeText(text); ok = true; } catch (_) { ok = false; }
    const fb = $(feedbackId);
    if (fb) { fb.textContent = ok ? 'Link copied.' : 'Copy failed; the link is ' + text; setTimeout(() => { fb.textContent = ''; }, 4000); }
  }

  function noiseText(snap) { return 'UWB noise ' + (snap && snap.noise === false ? 'Off' : 'On'); }

  // ------------------------------------------------------------ Exhibitor page
  let exBooth = null;
  function exPath() {
    const e = links && links.exhibitors.find(x => x.booth_id === exBooth);
    return e ? e.path : null;
  }
  async function renderExhibitor() {
    if (!links) await loadLinks();
    const sel = $('ex-booth');
    if (!links || !links.exhibitors.length) { $('ex-qr').innerHTML = '<p class="demo-muted">Booth links are not available. Reload the page.</p>'; return; }
    if (!sel.options.length) {
      sel.innerHTML = links.exhibitors.map(e => '<option value="' + esc(e.booth_id) + '">' + esc(e.name) + '</option>').join('');
    }
    if (!exBooth) exBooth = sel.value || links.exhibitors[0].booth_id;
    sel.value = exBooth;
    const path = exPath();
    const frame = $('ex-frame');
    if (frame.getAttribute('src') !== path) frame.setAttribute('src', path);
    if (window.LocusDemo && window.LocusDemo.lan) await window.LocusDemo.lan();
    qrBlock($('ex-qr'), path, 'this booth\'s exhibitor app');
  }
  function wireExhibitor() {
    $('ex-booth').addEventListener('change', e => { exBooth = e.target.value; renderExhibitor(); });
    $('ex-open').addEventListener('click', () => { const p = exPath(); if (p) window.open(p, '_blank', 'noopener'); });
    $('ex-copy').addEventListener('click', () => {
      const p = exPath();
      if (!p) return;
      const url = (window.LocusDemo && window.LocusDemo.lanUrl(p)) || absolute(p);
      copy(url, 'ex-feedback');
    });
  }

  // ------------------------------------------------------------ Attendee page
  let atPerson = '';          // '' = nobody picked
  let people = { present: [], left: [] };
  let noiseSwitch = null;
  function atPath() { return '/phone.html' + (atPerson ? '?tag=' + encodeURIComponent(atPerson) : ''); }
  function renderPeople() {
    const sel = $('at-person');
    const key = JSON.stringify(people) + '|' + atPerson;
    if (sel.dataset.key === key) return;
    sel.dataset.key = key;
    const opt = (t, left) => '<option value="' + esc(t) + '"' + (left ? ' data-left="1"' : '') + (t === atPerson ? ' selected' : '') + '>' +
      esc(t) + (left ? ' (left, summary ready)' : '') + '</option>';
    let html = '<option value=""' + (atPerson ? '' : ' selected') + '>Nobody (the phone shows its picker)</option>';
    html += '<optgroup label="In the room">' + people.present.map(t => opt(t, false)).join('') + '</optgroup>';
    html += '<optgroup label="Left · summary ready">' + people.left.map(t => opt(t, true)).join('') + '</optgroup>';
    if (atPerson && !people.present.includes(atPerson) && !people.left.includes(atPerson)) html += opt(atPerson, false);
    sel.innerHTML = html;
    $('at-empty').hidden = people.present.length + people.left.length > 0;
  }
  async function pollPeople() {
    try {
      const r = await fetch('/api/attendee/people');
      if (r.ok) people = await r.json();
      if (people.listed === false) {
        // Real-time: the public list is empty by design. This page runs on the organizer's computer, so it takes the
        // people in the room from its own /ws/demo snapshot and the summaries from the organizer's events list.
        const snap = window.LocusDemo && window.LocusDemo.state.snapshot;
        const e = await fetch(tokened('/api/demo/events'));
        const cur = e.ok ? (await e.json()).current : null;
        const left = cur ? (cur.people_reports || []).map(p => p.tag).sort() : [];
        const present = snap && snap.tags ? [...new Set(snap.tags.map(t => t.tag))].filter(t => !left.includes(t)).sort() : [];
        people = { mode: people.mode, listed: false, present, left };
      }
    } catch (_) { /* keep the last list */ }
    renderPeople();
  }
  function setFrame() {
    const frame = $('at-frame');
    const p = atPath().slice(1);
    if (frame.getAttribute('src') !== p) frame.setAttribute('src', p);
  }
  async function renderAttendee() {
    setFrame();
    await pollPeople();
    if (window.LocusDemo && window.LocusDemo.lan) await window.LocusDemo.lan();
    qrBlock($('at-qr'), atPath(), 'the attendee phone page');
  }
  function wireAttendee() {
    $('at-person').addEventListener('change', e => { atPerson = e.target.value; setFrame(); qrBlock($('at-qr'), atPath(), 'the attendee phone page'); });
    $('at-open').addEventListener('click', () => window.open(atPath(), '_blank', 'noopener'));
    $('at-copy').addEventListener('click', () => copy((window.LocusDemo && window.LocusDemo.lanUrl(atPath())) || absolute(atPath()), 'at-feedback'));
    if (window.LocusNoise && window.LocusDemo) {
      noiseSwitch = window.LocusNoise.create({
        id: 'attendee-noise', on: true,
        onChange: async on => {
          try { await window.LocusDemo.control('noise', { on }); return true; } catch (_) { return false; }
        },
      });
      $('at-feedback').before(noiseSwitch.el);
    }
  }

  // ------------------------------------------------------------ shared
  let pollTimer = null;
  function onSnap(snap) {
    const chip = $('ex-noise');
    if (chip) chip.textContent = noiseText(snap);
    if (noiseSwitch && snap) noiseSwitch.set(snap.noise !== false);
  }
  function onRoute() {
    const page = pageOf();
    clearInterval(pollTimer);
    pollTimer = null;
    if (page !== 'exhibitor' && page !== 'attendee') return;
    if (window.LocusDemo && !subscribed) { subscribed = true; window.LocusDemo.onSnapshot(onSnap); }
    if (page === 'exhibitor') renderExhibitor();
    else { renderAttendee(); pollTimer = setInterval(pollPeople, 2000); }
  }
  let subscribed = false;
  function init() {
    wireExhibitor();
    wireAttendee();
    window.addEventListener('hashchange', onRoute);
    onRoute();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
