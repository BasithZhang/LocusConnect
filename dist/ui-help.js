/* How-to hints, tooltips and a plain-language glossary, shared by every page. Load last. */
(() => {
  'use strict';
  const PAGES = ['demo', 'venue', 'insights', 'operations', 'companion', 'portal', 'live', 'experiments', 'density', 'configuration'];

  const GLOSSARY = {
    'σ': 'Sigma: the typical size of the position error, in metres.',
    'NLOS': 'Non-line-of-sight: a wall or body blocks the radio path between a tag and an anchor, so the distance reads too long.',
    'DBSCAN': 'Groups people who stand within 1 m of each other (at least 3); nearby groups merge into one, and a group\'s density is its size divided by the floor it covers.',
    'KDE': 'Kernel density estimate: spreads each person over a soft circle about 1.5 m across and adds the circles up, giving a smooth crowd map.',
    'Voronoi': 'Gives each person the floor that is closer to them than to anyone else, up to 2 m away; a small share means a crowded spot.',
    'k-NN': 'Nearest neighbours: how far you must go from a spot to reach 4 people; a short distance means a dense spot.',
    'MAE': 'Mean absolute error: the average size of the difference from the true value.',
    'Precision': 'The share of alerts that matched real crowding.',
    'Recall': 'The share of real crowding that raised an alert.',
    'F1': 'One score from 0 to 1 combining how many real crowding cases were caught and how many alerts were right.',
    'UWB': 'Ultra-wideband: short-range radio tags and wall anchors that locate each person to about half a metre.',
    'fog node': 'The local computer at the venue that counts people per cell and raises alerts; positions never leave it.'
  };

  const HINTS = {
    demo: 'Pick a mode, then walk into a booth. Choose a density Method and an Alert at level beside the heatmap; a crowded spot gets a red outline and a Live feed item.',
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
  const onDemoPage = () => window.LocusParts.resolve(location.hash).page === 'demo';
  function showHints() {
    PAGES.forEach(page => {
      const section = document.getElementById('page-' + page);
      const heading = section && section.querySelector('.page-heading');
      if (!heading) return;
      const inBar = page === 'demo';
      const existing = document.querySelector('.howto[data-hint="' + page + '"]');
      if (isDismissed(page)) { if (existing) existing.remove(); return; }
      if (existing) { if (inBar) existing.hidden = !onDemoPage(); return; }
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

  // The control-title rule: every visible control in the top bar and on the current page has a title on
  // itself, on its <label>, or on its nearest [role=group].
  function untitledControls(asElements) {
    const roots = [document.querySelector('.topbar'), document.querySelector('.page:not([hidden])')].filter(Boolean);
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
  function refresh() {
    showHints();
    const main = document.getElementById('main-content');
    annotate(main);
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
    const main = document.getElementById('main-content');
    // Titles go on at once (live pages rebuild their controls several times a second); the glossary is debounced.
    const onChange = () => { applyTooltips(document); later(); };
    if (main) new MutationObserver(onChange).observe(main, { childList: true, subtree: true, characterData: true });
    const bar = document.querySelector('.topbar');
    if (bar) new MutationObserver(onChange).observe(bar, { childList: true, subtree: true });
  }

  window.LocusHelp = { GLOSSARY, HINTS, TOOLTIPS, annotate, showHints, applyTooltips, untitledControls };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
