// Live demo part: the dashboard's Exhibitor (#exhibitor), Attendee (#attendee) and Security staff
// (#staff) launcher pages.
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

  // /api/demo/lan, once LocusDemo.lan() has answered: {lan, ips, port}, or null if it could not be read.
  let lanState = null;
  async function loadLanState() {
    if (window.LocusDemo && window.LocusDemo.lan) lanState = await window.LocusDemo.lan();
  }
  const NO_WIFI = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M5 12.6a10 10 0 0 1 4-2.4M14.8 10.1a10 10 0 0 1 4.2 2.5' +
    'M8.5 16a5 5 0 0 1 7 0"/><circle cx="12" cy="19.3" r=".9"/><path d="m3.5 3.5 17 17"/></svg>';
  const WIFI = '<span class="role-nb">Wi-Fi</span>';          // never "Wi-" at the end of a line

  // The QR code that opens `path` on a phone on the same Wi-Fi. When phones cannot reach this server it says how to let
  // them in (README, "LAN option") and links the page on this computer instead.
  // o: {opens: one sentence, what scanning opens; local: the text of the link on this computer}
  function qrBlock(el, path, o) {
    const demo = window.LocusDemo;
    const url = demo && demo.lanUrl ? demo.lanUrl(path) : null;
    const local = '<p class="role-qr-local">On this computer: <a href="' + esc(path) + '" target="_blank" rel="noopener" ' +
      'title="Open it in a new tab on this computer.">' + esc(o.local) + '</a></p>';
    if (url) {
      const svg = demo.qrSvg(url);
      el.innerHTML = (svg ? '<div class="demo-qr" role="img" aria-label="QR code for ' + esc(url) + '">' + svg + '</div>' : '') +
        '<p class="role-qr-text">Scan it with a phone on the same ' + WIFI + '. ' + esc(o.opens) + '</p>' +
        '<p class="role-qr-url"><a href="' + esc(url) + '" target="_blank" rel="noopener" title="The address the QR code opens.">' + esc(url) + '</a></p>';
    } else if (lanState && lanState.lan) {
      el.innerHTML = '<p class="role-qr-title">' + NO_WIFI + '<span>This computer\'s ' + WIFI + ' address was not found</span></p>' +
        '<p class="role-qr-text">Phones may connect, but the QR code needs that address. On the phone, open ' +
        '<code>http://&lt;this PC\'s Wi-Fi IP&gt;:' + esc(lanState.port) + esc(path) + '</code>.</p>' + local;
    } else {
      el.innerHTML = '<p class="role-qr-title">' + NO_WIFI + '<span>Phones can\'t open it yet</span></p>' +
        '<p class="role-qr-text">The server only answers this computer. To let a phone on the same ' + WIFI + ' in:</p>' +
        '<ol class="role-qr-steps"><li>Start it with <code>start_windows.bat</code>, or set <code>LOCUSCONNECT_HOST=0.0.0.0</code> yourself.</li>' +
        '<li>Restart the server and reload this page. The QR code appears here.</li></ol>' +
        '<p class="role-qr-note">There is no login, so do this only on a ' + WIFI + ' you trust.</p>' + local;
    }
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
    await loadLanState();
    qrBlock($('ex-qr'), path, { opens: 'It opens this booth\'s exhibitor app, with its private code.', local: 'Open the exhibitor app' });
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
  // A long Simulation leaves thousands of summaries behind: the list keeps the latest ones (the simulator numbers its
  // visitors in order) and the "Previewing" card gives the full count. Ids sort as people read them: A2 before A10.
  const LEFT_LISTED = 30;
  const byId = (a, b) => a.localeCompare(b, undefined, { numeric: true, sensitivity: 'base' });
  function renderPeople() {
    const sel = $('at-person');
    $('at-empty').hidden = people.present.length + people.left.length > 0;
    renderWho();
    const present = [...people.present].sort(byId);
    const leftAll = [...people.left].sort(byId);
    const left = leftAll.slice(-LEFT_LISTED);
    const key = JSON.stringify([present, left, leftAll.length]) + '|' + atPerson;
    if (sel.dataset.key === key) return;
    if (document.activeElement === sel) { sel.dataset.stale = '1'; return; }   // never rebuild the list while it is in use
    sel.dataset.key = key;
    delete sel.dataset.stale;
    const opt = (t, gone) => '<option value="' + esc(t) + '"' + (gone ? ' data-left="1"' : '') + (t === atPerson ? ' selected' : '') + '>' +
      esc(t) + (gone ? ' (left, summary ready)' : '') + '</option>';
    let html = '<option value=""' + (atPerson ? '' : ' selected') + '>Nobody (shows \u201cWho are you?\u201d)</option>';
    html += '<optgroup label="In the room">' + present.map(t => opt(t, false)).join('') + '</optgroup>';
    html += '<optgroup label="Left \u00b7 summary ready' + (leftAll.length > left.length ? ' (latest ' + left.length + ' of ' + leftAll.length + ')' : '') + '">' +
      left.map(t => opt(t, true)).join('') + '</optgroup>';
    if (atPerson && !present.includes(atPerson) && !left.includes(atPerson)) html += opt(atPerson, people.left.includes(atPerson));
    sel.innerHTML = html;
  }
  // The "Previewing" card: who the phone below belongs to, what it shows for them, and how many people there are.
  const WHO = {
    none: [null, '', 'The phone shows \u201cWho are you?\u201d, the first screen a visitor sees. Choose a person above to see their phone.'],
    in: ['In the room', 'is-in', 'Their phone follows only this tag: where they are, the booths near them, their visits and the room.'],
    left: ['Left \u00b7 summary ready', 'is-left', 'They have left the room. Their phone shows their summary: time in the room, distance walked and the booths they visited.'],
    away: ['Not sending', 'is-away', 'This tag is not sending positions right now. Its phone shows it again as soon as it does.'],
  };
  let whoKey = '';
  function renderWho() {
    const state = !atPerson ? 'none' : people.present.includes(atPerson) ? 'in' : people.left.includes(atPerson) ? 'left' : 'away';
    const k = state + '|' + atPerson + '|' + people.present.length + '|' + people.left.length;
    if (k === whoKey) return;                    // polled every 2 s: write only what changed
    whoKey = k;
    const [pill, cls, text] = WHO[state];
    $('at-who').className = 'panel at-card at-who' + (cls ? ' ' + cls : '');
    $('at-who-name').textContent = atPerson || 'Nobody chosen';
    const p = $('at-who-state');
    p.hidden = !pill;
    p.className = 'at-pill' + (cls ? ' ' + cls : '');
    p.textContent = pill || '';
    $('at-who-text').textContent = text;
    const n = people.present.length, l = people.left.length;
    const count = $('at-count');
    count.hidden = !(n + l);
    count.textContent = n + (n === 1 ? ' person' : ' people') + ' in the room' + (l ? ' \u00b7 ' + l + ' left' : '');
  }
  function renderAtQr() {
    qrBlock($('at-qr'), atPath(), {
      opens: atPerson ? 'It opens ' + atPerson + '\u2019s phone.' : 'It opens \u201cWho are you?\u201d, so each visitor enters their own tag.',
      local: 'Open the phone page',
    });
  }
  async function pollPeople() {
    try {
      const r = await fetch('/api/attendee/people');
      if (r.ok) people = await r.json();
      if (people.listed === false) {
        // The public list is empty by design (attendees never see each other, in any mode). This page runs on the
        // organizer's computer, so it takes the people in the room from its own /ws/demo snapshot and the summaries
        // from the organizer's events list. renderPeople() sorts them.
        const snap = window.LocusDemo && window.LocusDemo.state.snapshot;
        const e = await fetch(tokened('/api/demo/events'));
        const cur = e.ok ? (await e.json()).current : null;
        const left = cur ? (cur.people_reports || []).map(p => p.tag) : [];
        const gone = new Set(left);
        const present = snap && snap.tags ? [...new Set(snap.tags.map(t => t.tag))].filter(t => !gone.has(t)) : [];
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
    await loadLanState();
    renderAtQr();
  }
  function wireAttendee() {
    $('at-person').addEventListener('change', e => { atPerson = e.target.value; setFrame(); renderWho(); renderAtQr(); });
    $('at-person').addEventListener('blur', () => { if ($('at-person').dataset.stale) renderPeople(); });
    $('at-open').addEventListener('click', () => window.open(atPath(), '_blank', 'noopener'));
    $('at-copy').addEventListener('click', () => copy((window.LocusDemo && window.LocusDemo.lanUrl(atPath())) || absolute(atPath()), 'at-feedback'));
    if (window.LocusNoise && window.LocusDemo) {
      noiseSwitch = window.LocusNoise.create({
        id: 'attendee-noise', on: true,
        onChange: async on => {
          try { await window.LocusDemo.control('noise', { on }); return true; } catch (_) { return false; }
        },
      });
      const room = $('at-room');                 // a room-wide setting: kept apart from this person's links
      room.prepend(noiseSwitch.el);
      room.hidden = false;
    }
  }

  // ------------------------------------------------------------ Security staff page
  const staffPath = () => (links && links.staff) || null;
  async function renderStaff() {
    if (!staffPath()) await loadLinks();
    const path = staffPath();
    if (!path) { $('st-qr').innerHTML = '<p class="demo-muted">The staff link is not available. Reload the page.</p>'; return; }
    if ($('st-frame').getAttribute('src') !== path) $('st-frame').setAttribute('src', path);
    await loadLanState();
    qrBlock($('st-qr'), path, { opens: 'It opens the Security staff page.', local: 'Open the Security staff page' });
  }
  function wireStaff() {
    $('st-open').addEventListener('click', () => { const p = staffPath(); if (p) window.open(p, '_blank', 'noopener'); });
    $('st-copy').addEventListener('click', () => {
      const p = staffPath();
      if (p) copy((window.LocusDemo && window.LocusDemo.lanUrl(p)) || absolute(p), 'st-feedback');
    });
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
    if (page === 'staff') { renderStaff(); return; }
    if (page !== 'exhibitor' && page !== 'attendee') return;
    if (window.LocusDemo && !subscribed) { subscribed = true; window.LocusDemo.onSnapshot(onSnap); }
    if (page === 'exhibitor') renderExhibitor();
    else { renderAttendee(); pollTimer = setInterval(pollPeople, 2000); }
  }
  let subscribed = false;
  function init() {
    wireExhibitor();
    wireAttendee();
    wireStaff();
    window.addEventListener('hashchange', onRoute);
    onRoute();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
