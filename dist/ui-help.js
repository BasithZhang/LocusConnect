/* How-to hints, tooltips and a plain-language glossary, shared by every page. Load last. */
(() => {
  'use strict';
  const PAGES = ['demo', 'exhibitor', 'attendee', 'staff', 'venue', 'insights', 'operations', 'companion', 'portal', 'live', 'experiments',
    'density', 'configuration', 'phone', 'exhibitor-app', 'report'];

  const GLOSSARY = {
    'σ': 'Sigma: the typical size of the position error, in metres.',
    'NLOS': 'Non-line-of-sight: a wall or body blocks the radio path between a tag and an anchor, so the distance reads too long.',
    'DBSCAN': 'Groups people who stand within 0.55 m of each other (at least 5 close by); a group bigger than 4 m² is split at its thinner links, and a group\'s density is its size divided by the floor it covers (grown by 0.15 m).',
    'DBSCAN + Grid': 'A spot is crowded if DBSCAN finds a dense group there, or if one 1 m floor square holds 5 people (at 5 per m²). The default: it passes all 20 midterm cases and does about as well as DBSCAN on simulated crowds.',
    'KDE': 'Kernel density estimate: spreads each person over a soft circle about 1 m across and adds the circles up, giving a smooth crowd map.',
    'Voronoi': 'Gives each person the floor that is closer to them than to anyone else, up to 2 m away; a small share means a crowded spot.',
    'k-NN': 'Nearest neighbours: how far you must go from a spot to reach 4 people; a short distance means a dense spot.',
    'MAE': 'Mean absolute error: the average size of the difference from the true value.',
    'Precision': 'The share of alerts that matched real crowding.',
    'Recall': 'The share of real crowding that raised an alert.',
    'F1': 'One score from 0 to 1 combining how many real crowding cases were caught and how many alerts were right.',
    'UWB': 'Ultra-wideband: short-range radio tags and wall anchors that locate each person to about half a metre.',
    'fog node': 'The local computer at the venue that counts people per cell and raises alerts; positions never leave it.',
    'CO₂': 'Carbon dioxide that people breathe out; here it is estimated from the number of people, not measured, and shows how fresh the air is.',
    'ppm': 'Parts per million: 1000 ppm means 0.1 % of the air.',
    'dwell time': 'How long a visitor stays at a booth.',
    'stoppers': 'People who stopped at the booth for a visit (4 s or more in front of it).',
    'passers-by': 'People who came within 1.5 m of the booth but did not stop.',
    'conversion rate': 'The share of people near a booth who stopped for a visit.',
    'air changes per hour': 'How many times per hour the ventilation replaces the room\'s air; 3 is typical for a classroom.'
  };

  const HINTS = {
    demo: 'Pick a mode, then walk into a booth. Choose a density Method and an Alert at level in the Density tab; a crowded spot gets a red outline and a Live feed item. In Simulation, Speed fast-forwards the crowd (×2 to ×10) and Stop & analyse ends the run and shows its bottlenecks and layout suggestions. Press End event to build the event, booth and personal reports; Reset also ends the event and keeps them.',
    exhibitor: 'Pick a booth to preview its exhibitor app, then give the exhibitor its QR code; each booth has its own private code.',
    attendee: 'Pick a person to preview their phone. The UWB noise switch here changes the whole room, as on the Organizer page.',
    staff: 'Give staff the QR code. A newly crowded zone says Look; one still crowded after 30 s says Act. When staff press "I\'m going", the Organizer page shows who.',
    phone: 'Pick who you are. The map shows only you; Room tells you how busy and how fresh the room is, and where crowds are.',
    'exhibitor-app': 'These are your booth\'s numbers, live. When the organizer ends the event, your booth report appears under Reports.',
    venue: 'Choose a location and crowd behaviour, read the Plan tab, then open Live run and press Start to replay the crowd. Click a zone to see its numbers.',
    insights: 'Pick a venue run, then read booth footfall, visitor journeys and gate flow. Use the UWB noise switch to compare simulated readings with exact positions.',
    operations: 'This is the organizer\'s control room: each zone shows its risk now, with a 2 to 5 minute forecast. Click a zone for details.',
    companion: 'This is the visitor\'s phone app: tap the map for calm routes, nearby booths and waits, and use Alerts, Meet and Help.',
    portal: 'This is one exhibitor\'s booth report, next to the venue median. Change the booth in the address (booth=...) or open it from Crowd Insights.',
    live: 'Press Start to run the 12 by 6 m lab. Choose a scenario and a cell size, then watch cells that reach the threshold turn red and appear under Threshold events.',
    experiments: 'Read the measured results of the 20 controlled cases, or press Run controlled evaluation and keep this tab open for about 135 seconds.',
    density: 'Pick a crowd size to read how each density method scored on the simulated runs, with UWB noise On and Off side by side. Time-F1 is the main score; the notes explain the surprises. The numbers come from scripts/density_compare.py.',
    configuration: 'Set the alert threshold here and read how the geometry, the pipeline and the simulation are configured.'
  };

  // Selector -> what the control does (not its label again). Only fills controls that have no title yet.
  const TOOLTIPS = {
    // Live demo
    '#demo-mode-sim': 'Use a simulated crowd that walks around the room; the phone follows one simulated person.',
    '#demo-mode-rt': 'Use positions sent by real tags, a test tag or a script instead of the simulated crowd.',
    '#demo-sim-restart': 'Restart the crowd simulator process if it stopped or says it is missing.',
    '#demo-people': 'How many simulated people walk around the room (1 to 60).',
    '#demo-phone-link': 'Show a QR code and address to open the visitor phone page on a real phone.',
    '#demo-clear': 'Erase the walking trails drawn on the map. Visits and reviews are kept.',
    '#demo-reset': 'Clear this mode\'s visits, reviews, photos and trails and restart the crowd (asks first).',
    '#demo-heat button': 'Choose what the heatmap on the map shows.',
    '#demo-follow': 'Choose which person the phone panel and the heatmap follow.',
    '#demo-truth': 'Draw each person\'s exact position beside the UWB reading, to see the error.',
    '#demo-tab-booths': 'Show the booth list beside the map.',
    '#demo-tab-feed': 'Show the live feed of visits, reviews and photos.',
    '#venue-threshold': 'People per m² at which a zone alerts (a whole number from 2 to 20).',
    '#venue-threshold-apply': 'Apply this zone alert threshold.',
    '#demo-tab-trends': 'Show attendance, flows and the estimated air over time.',
    '#demo-tab-reports': 'Show reports of this and past events, and each booth\'s exhibitor link.',
    '#demo-end-event': 'Freeze this mode\'s stats and build the event, booth and personal reports (asks first).',
    '#demo-ach': 'Air changes per hour used by the CO\u2082 and temperature estimate (0.5 to 12).',
    '#ex-booth': 'Choose the booth whose exhibitor app is shown below.',
    '#ex-open': 'Open this booth\'s exhibitor app in a new tab.',
    '#ex-copy': 'Copy this booth\'s private link.',
    '#ex-mode': 'Simulation: a simulated crowd. Real-time: positions from real tags.',
    '#ex-status': 'Live while the event runs; Event ended once the organizer ends it.',
    '#ex-ended-link': 'Open your booth report in a new tab.',
    '#ex-reports a': 'Open this booth report in a new tab.',
    '#at-person': 'Choose which person\'s phone is shown below; people who left show their summary.',
    '#at-open': 'Open this person\'s phone page in a new tab.',
    '#at-copy': 'Copy the link to this person\'s phone page.',
    '.ph-change': 'Choose which person the phone follows.',
    '.ph-back': 'Go back to the map.',
    '.ph-rate': 'Rate and review this booth, or add a photo (only after visiting it).',
    '.ph-file': 'Choose or take a photo of this booth to share.',
    '[data-star]': 'Rate this booth with this many stars.',
    '.ph-text': 'Write an optional review of this booth (up to 280 characters).',
    '.ph-post': 'Send your rating and review.',
    '.ph-row': 'Show this booth on the phone, with its details.',
    '.ph-tabs button': 'Switch the phone screen.',
    '.ph-move-cb': 'Drag your own dot on the phone map to move yourself (Real-time only).',
    '.ph-move-new': 'Make a new test tag and drag your own dot on the map (Real-time only).',
    '.ph-ended-link': 'Open your summary as a page you can keep.',
    '.ph-noise': 'Set by the organizer for the whole room. On: positions include simulated UWB error. Off: exact positions.',
    // Research lab
    '#show-truth': 'Draw each person\'s true position as a ring beside the UWB reading.',
    '#room-select': 'Choose the lab layout: an open room or a corridor with an intersection.',
    '#source-select': 'Scripted runs use exact paths; JuPedSim runs use simulated people with UWB readings.',
    '#scenario-select': 'Choose how the crowd moves: spread out, converging, or through a narrow passage.',
    '#start-button': 'Start or resume the run.',
    '#pause-button': 'Freeze the source frames; the connection stays open.',
    '#lab-speed': 'How fast the replay plays.',
    '#evaluation-start': 'Run the 20 controlled cases through the fog node. Keep this tab open for about 135 seconds.',
    '#evaluation-cancel': 'Stop the running evaluation; the partial evidence is saved as cancelled.',
    '#noise-ds': 'Choose which set of runs the noise table summarises.',
    '#lat-ds': 'Choose which set of runs the alert-delay table summarises.',
    '#lat-cell': 'Choose the cell size used to judge crowding in the alert-delay table.',
    '#dm-size': 'Show the scores for this many simulated people.',
    '#threshold-input': 'Persons per m² at which a cell raises a crowding alert (default 5).',
    '#threshold-submit': 'Apply the threshold and restart the simulation clock and events.',
    // Venue replay
    '#venue-location': 'Choose the planned venue to replay.',
    '#venue-behaviour': 'Choose how the crowd behaves in this venue.',
    '#venue-run': 'Choose a recorded crowd size for this venue and behaviour.',
    '#venue-custom-n': 'Type the number of people for a new simulated crowd.',
    '#venue-custom-go': 'Simulate a crowd of this size (needs venue-sim).',
    '#vt-plan': 'Show the planned layout, anchors and expected position accuracy.',
    '#vt-run': 'Replay the recorded crowd through the fog node.',
    '#vl-basemap': 'Choose the map design drawn under the venue plan.',
    '#vl-truth': 'Draw each person\'s true position beside the UWB reading.',
    '#vl-coverage': 'Shade the map by expected UWB position accuracy.',
    '#vl-anchors': 'Show the wall-mounted UWB anchors.',
    '#vl-layout': 'Show the planned layout: zones, booths and stages.',
    '.venue-zoom button': 'Zoom or fit the venue map.',
    '#venue-start': 'Start or resume the replay.',
    '#venue-pause': 'Pause the replay.',
    '#venue-reset': 'Go back to the start of the run.',
    '#venue-speed': 'How many times faster than real time the replay runs.',
    '#venue-loop': 'What happens when the run reaches its end.',
    '#venue-time': 'Drag to jump to another moment of the run.',
    '#venue-cell-size': 'Side of a counting cell in metres; a cell alerts when it holds the threshold density.',
    '#venue-cell-form button': 'Apply this cell size and restart the alert counting.',
    '.org-row': 'Find this zone on the map.',
    // Crowd insights, operations, companion, portal
    '#ins-run': 'Choose which recorded venue run the insights describe.',
    '#ins-metric': 'Choose what the booth map is coloured by.',
    '.ins-detail a.button': 'Open this booth\'s own report, as an exhibitor would see it.',
    'thead th button': 'Sort the table by this column.',
    '.ins-more': 'Show every row of this table.',
    '#ops-run': 'Choose which recorded venue run to watch.',
    '#ops-t': 'Drag to move through the event time.',
    '#ops-play': 'Play the event forward at 10 times real speed.',
    '.ops-moments button, .cc-moments button': 'Jump to this moment of the event.',
    '#ops-booth': 'Choose a booth to open its exhibitor report.',
    '#ops-portal-go': 'Open the exhibitor portal for the chosen booth.',
    '#cc-run': 'Choose which recorded venue run the phone app replays.',
    '#cc-time': 'Drag to move through the event time.',
    '#cc-play': 'Play the event forward.',
    '#cc-speed': 'How many times faster than real time the event plays.',
    '#cc-you': 'Choose which visitor you are in the app.',
    '#cc-place': 'Move the visitor by tapping a spot on the map.',
    '#cc-friends': 'Choose the friends who appear on your map.',
    '.cc-mapbtns button': 'Change how much of the venue the map shows.',
    '.cc-tabs button': 'Switch the app screen.',
    '#cc-clear': 'Clear the reports shown here.'
  };

  // ---- storage that may throw -------------------------------------------------------------
  const dismissedNow = new Set();
  const key = page => 'locus.hint.' + page;
  function isDismissed(page) {
    if (dismissedNow.has(page)) return true;
    try { return localStorage.getItem(key(page)) === '1'; } catch (_) { return false; }
  }
  function dismiss(page) {
    dismissedNow.add(page);
    try { localStorage.setItem(key(page), '1'); } catch (_) { /* session only */ }
  }
  function forgetAll() {
    dismissedNow.clear();
    PAGES.forEach(p => { try { localStorage.removeItem(key(p)); } catch (_) { /* nothing stored */ } });
  }

  // ---- how-to hints -----------------------------------------------------------------------
  // The Live demo sizes its map to the window height, so its hint sits in the top bar instead of above the toolbar.
  const onDemoPage = () => !!window.LocusParts && window.LocusParts.resolve(location.hash).page === 'demo';
  function makeHint(page) {
    const aside = document.createElement('aside');
    aside.className = 'howto';
    aside.dataset.hint = page;
    aside.setAttribute('aria-label', 'How to use this page');
    const text = document.createElement('span');
    text.className = 'howto-text';
    text.innerHTML = '<strong>How to use</strong> ';
    text.append(HINTS[page]);
    text.title = HINTS[page];
    const hide = document.createElement('button');
    hide.type = 'button';
    hide.className = 'howto-hide';
    hide.title = 'Hide this hint';
    hide.textContent = 'Hide';
    hide.addEventListener('click', () => { dismiss(page); aside.remove(); });
    aside.append(text, hide);
    return aside;
  }
  // A hint at the top of `container` (standalone apps: the phone page, the exhibitor app), unless dismissed.
  function hint(container, page) {
    if (!container || !HINTS[page] || isDismissed(page)) return;
    if (container.querySelector(':scope > .howto[data-hint="' + page + '"]')) return;
    container.prepend(makeHint(page));
  }
  function showHints() {
    PAGES.forEach(page => {
      const section = document.getElementById('page-' + page);
      const heading = section && section.querySelector('.page-heading');
      if (!heading) return;
      const inBar = page === 'demo';
      const existing = document.querySelector('.howto[data-hint="' + page + '"]');
      if (isDismissed(page)) { if (existing) existing.remove(); return; }
      if (existing) { if (inBar) existing.hidden = !onDemoPage(); return; }
      const aside = makeHint(page);
      const bar = document.querySelector('.topbar .topbar-badges');
      if (inBar && bar) { aside.hidden = !onDemoPage(); bar.before(aside); } else heading.after(aside);
    });
  }

  // ---- glossary ---------------------------------------------------------------------------
  const SKIP = new Set(['ABBR', 'BUTTON', 'SELECT', 'OPTION', 'INPUT', 'TEXTAREA', 'SCRIPT', 'STYLE', 'CODE', 'svg', 'SVG']);
  const escapeRe = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const terms = Object.keys(GLOSSARY).sort((a, b) => b.length - a.length);
  const lookup = new Map(terms.map(t => [t.toLowerCase(), t]));
  const TERM_RE = new RegExp('(?<![\\p{L}\\p{N}_])(' + terms.map(escapeRe).join('|') + ')(?![\\p{L}\\p{N}_])', 'giu');

  function annotate(root) {
    if (!root) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
      acceptNode(node) {
        if (node.nodeType === 1) {
          if (SKIP.has(node.tagName) || node.hidden || node.classList.contains('howto') || node.classList.contains('kpi-label')) return NodeFilter.FILTER_REJECT;
          return NodeFilter.FILTER_SKIP;
        }
        return node.nodeValue && node.nodeValue.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
      }
    });
    const found = [];
    for (let n = walker.nextNode(); n; n = walker.nextNode()) found.push(n);
    found.forEach(node => {
      const text = node.nodeValue;
      TERM_RE.lastIndex = 0;
      let last = 0, match, frag = null;
      while ((match = TERM_RE.exec(text))) {
        const canonical = lookup.get(match[1].toLowerCase());
        if (!canonical || (canonical !== 'fog node' && match[1] !== canonical)) continue;
        frag = frag || document.createDocumentFragment();
        frag.append(text.slice(last, match.index));
        const abbr = document.createElement('abbr');
        abbr.className = 'term';
        abbr.title = GLOSSARY[canonical];
        abbr.textContent = match[1];
        frag.append(abbr);
        last = match.index + match[0].length;
      }
      if (!frag) return;
      frag.append(text.slice(last));
      node.replaceWith(frag);
    });
  }

  // ---- tooltips ---------------------------------------------------------------------------
  function applyTooltips(root) {
    const scope = root || document;
    Object.entries(TOOLTIPS).forEach(([selector, tip]) => {
      let list = [];
      try { list = scope.querySelectorAll(selector); } catch (_) { return; }
      list.forEach(el => { if (!el.getAttribute('title')) el.title = tip; });
    });
  }

  // The same, for one freshly added element and what is inside it (the live pages add a few nodes many times a second).
  function applyTooltipsTo(node) {
    Object.entries(TOOLTIPS).forEach(([selector, tip]) => {
      try {
        if (node.matches(selector) && !node.getAttribute('title')) node.title = tip;
        node.querySelectorAll(selector).forEach(el => { if (!el.getAttribute('title')) el.title = tip; });
      } catch (_) { /* a selector this browser does not know */ }
    });
  }

  // The control-title rule: every visible control in the top bar and on the current page has a title on
  // itself, on its <label>, or on its nearest [role=group].
  function untitledControls(asElements) {
    const roots = [document.querySelector('.topbar'), document.querySelector('.page:not([hidden])')].filter(Boolean);
    if (!roots.length) roots.push(helpRoot() || document.body);
    const visible = el => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
    const out = [];
    roots.forEach(root => root.querySelectorAll('button, select, input:not([type=hidden]), textarea, a.button').forEach(el => {
      if (!visible(el)) return;
      const label = el.closest('label');
      const forLabels = el.labels ? [...el.labels] : [];
      const group = el.closest('[role=group]');
      const titled = [el, label, group, ...forLabels].some(x => x && (x.getAttribute('title') || '').trim());
      if (!titled && asElements) out.push(el);
      else if (!titled) out.push(el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (typeof el.className === 'string' && el.className ? '.' + el.className.trim().split(/\s+/)[0] : '') + ' "' + (el.textContent || el.value || el.getAttribute('aria-label') || '').trim().slice(0, 30) + '"');
    }));
    return out;
  }

  // ---- wiring -----------------------------------------------------------------------------
  const helpRoot = () => document.getElementById('main-content') || document.querySelector('[data-help-root]');
  function refresh() {
    showHints();
    annotate(helpRoot());
    applyTooltips(document);
  }
  // Debounced 200 ms, but never starved: a page that re-renders faster than that still gets annotated each second.
  let timer = null, firstPending = 0;
  function run() { clearTimeout(timer); timer = null; firstPending = 0; refresh(); }
  function later() {
    const now = Date.now();
    if (!firstPending) firstPending = now;
    clearTimeout(timer);
    timer = setTimeout(run, now - firstPending > 1000 ? 0 : 200);
  }

  function init() {
    const button = document.getElementById('show-hints');
    if (button) button.addEventListener('click', () => { forgetAll(); showHints(); });
    refresh();
    window.addEventListener('hashchange', refresh);
    const main = helpRoot();
    // Titles go on at once (live pages rebuild their controls several times a second); the glossary is debounced.
    // The live map (an <svg>) and text-only changes add no controls, so they cost nothing here.
    const inSvg = n => { const e = n.nodeType === 1 ? n : n.parentElement; return !!(e && e.closest && e.closest('svg')); };
    const onChange = records => {
      const real = records.filter(r => !inSvg(r.target));
      if (!real.length) return;
      const added = [];
      for (const r of real) for (const n of r.addedNodes) if (n.nodeType === 1) added.push(n);
      if (added.length > 12) applyTooltips(document);
      else for (const n of added) applyTooltipsTo(n);
      later();
    };
    if (main) new MutationObserver(onChange).observe(main, { childList: true, subtree: true, characterData: true });
    const bar = document.querySelector('.topbar');
    if (bar) new MutationObserver(onChange).observe(bar, { childList: true, subtree: true });
  }

  // "On this page" rows (.lab-jump) on the long report pages: a button scrolls to its section. Buttons, not links:
  // the address hash picks the page. data-jump-fallback names a section to use while the first is not built yet.
  document.addEventListener('click', e => {
    const button = e.target.closest && e.target.closest('[data-jump]');
    if (!button) return;
    const target = document.getElementById(button.dataset.jump) || document.getElementById(button.dataset.jumpFallback || '');
    if (!target) return;
    const smooth = !(window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches);
    (target.closest('.panel, .latency-block') || target).scrollIntoView({ behavior: smooth ? 'smooth' : 'auto', block: 'start' });
  });

  window.LocusHelp = { GLOSSARY, HINTS, TOOLTIPS, annotate, showHints, applyTooltips, untitledControls, hint };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
