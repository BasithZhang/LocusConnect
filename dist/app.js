(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const NS = 'http://www.w3.org/2000/svg';
  // Display geometry only: the fog node (Python) assigns cells, counts people and decides alerts.
  const M_PX = 70, ORIGIN_X = 60, ORIGIN_Y = 64;
  const fmtM = v => String(Math.round(v * 100) / 100);
  const cellM = () => (state && state.cell_m) || 1;
  // 1 m cells are named by their indices = their corner in metres; other sizes by their metre range
  const cellName = id => {
    const [x, y] = String(id).split(',').map(Number), m = cellM();
    return m === 1 ? 'Cell (' + x + ', ' + y + ')' : 'Cell x ' + fmtM(x * m) + '–' + fmtM((x + 1) * m) + ' m, y ' + fmtM(y * m) + '–' + fmtM((y + 1) * m) + ' m';
  };
  const cellArea = () => fmtM(cellM() * cellM()) + ' m²';
  const scenarioDetails = {
    dispersed: 'Scripted, exact positions: five people stay spread over the lab; no 1 m² cell ever holds more than 1. Normal case: no alert. 48 s repeatable cycle.',
    convergence: 'Scripted, exact positions: from about 6 s all five walk into cell (3, 2) and stand together (5 people in 1 m² → alert from about 16 s), then walk back. 48 s repeatable cycle.',
    narrow: 'Scripted, exact positions: all five queue into cell (11, 2) against the east wall (5 people in 1 m² → alert), then walk back. 48 s repeatable cycle.',
    jps_dispersed: 'JuPedSim run (venue-sim): people wander and keep apart. The fog node counts people per 1 m² cell from simulated UWB readings (4 corner anchors); the true positions are kept separately. Plays once (60 s); Reset replays it.',
    jps_convergence: 'JuPedSim run (venue-sim): everyone walks into cell (3, 2) and stands there about 30 s, so the true count reaches 5. Fog input: simulated UWB readings (noise ≈ 0.5 m, body blocking, delay), which scatter the group over neighbouring cells. Plays once (60 s).',
    jps_narrow: 'JuPedSim run (venue-sim): everyone queues into cell (11, 2) at the east wall for about 30 s. Fog input: simulated UWB readings. Plays once (60 s); Reset replays it.',
    corridor_dispersed: 'Scripted, corridor room: one person in each corridor arm, exact positions (no UWB). Normal case: no alert. Cells under the partitions can never hold anyone.',
    corridor_convergence: 'Scripted, corridor room: people from all four arms meet in the intersection cell (7, 3): 5 people in 1 m² → alert. Exact positions (no UWB).',
    corridor_narrow: 'Scripted, corridor room: everyone walks into the dead end of the east corridor, cell (11, 2): 5 people in 1 m² → alert. Exact positions (no UWB).',
    jps_corridor_dispersed: 'JuPedSim run in the corridor room: one person in each corridor arm, everyone stays in their own part (normal case). Walls block UWB links. Plays once (60 s).',
    jps_corridor_convergence: 'JuPedSim run in the corridor room: people from all four arms meet in the intersection cell (7, 3) and stay about 30 s. Fog input: simulated UWB readings. Plays once (60 s).',
    jps_corridor_narrow: 'JuPedSim run in the corridor room: everyone walks into the dead end of the east corridor, cell (11, 2), for about 30 s. Fog input: simulated UWB readings. Plays once (60 s).',
    jps_mixed: 'JuPedSim run, open lab with an entrance in the north wall (x 2–4 m), a narrow exit in the south wall (x 8.6–9.4 m) and an attraction in the middle of the room: about 35 % gather around the attraction for 40–70 s, 15 % browse, the rest come in through the north door — some stop at the attraction 15–35 s, some pass straight through — and queue out through the narrow exit. People outside the room are shown as outside. Fog input: simulated UWB readings. Plays once (90 s).',
    jps_corridor_mixed: 'JuPedSim run, corridor room: people come in at the end of the north arm and leave at the end of the south arm, crossing the intersection; others stand or browse in the corridors. Fog input: simulated UWB readings. Plays once (90 s).'
  };
  const pages = { live: 'Live Monitor', experiments: 'Experiments & Results', density: 'Density methods', configuration: 'Architecture & configuration', venue: 'Venue Simulation', insights: 'Crowd Insights', operations: 'Live Operations', companion: 'Crowd Companion', demo: 'Organizer', exhibitor: 'Exhibitor', attendee: 'Attendee', staff: 'Security staff', portal: 'Exhibitor Portal' };
  let state = null;
  let streamInstanceId = null;
  const retiredInstances = new Set();
  let selectedTag = 'tag_01';
  let currentPage = null;
  let socket = null;
  let connected = false;
  let pending = false;
  let lastHeartbeatAt = null;
  let lastDataAt = null;
  let lastFrameKey = null;
  let reconnectDelay = 1000;
  let reconnectTimer = null;
  let controlMessage = '';
  let controlError = false;
  let lastEventKey = '';
  let lastConnectionKey = '';
  let viewerId = null;
  let viewerReady = false;
  let evaluationStatus = { status: 'idle', run_id: null, completed_cases: 0, total_cases: 20 };
  let evaluationPending = false;
  let evaluationMessage = '';
  let evaluationError = false;
  let evaluationRefreshPending = false;
  let evaluationPollTimer = null;
  let evaluationPollDeadline = 0;
  let evaluationPollRunId = null;
  let evaluationStatusKnown = false;
  let evaluationAckMessage = '';
  let acknowledgedRunId = null;
  let latestRun = null;
  let catalogRows = [];
  let scrolledEvaluationRun = null;
  const scheduledAcks = new Set();
  const acknowledgedFrames = new Set();
  const markerNodes = new Map();
  const escape = value => String(value).replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));
  const number = (value, places = 2) => Number.isFinite(value) ? value.toFixed(places) : '—';
  const percentage = value => Number.isFinite(value) ? (value * 100).toFixed(1) + '%' : 'N/A';
  const formatTime = value => {
    if (!Number.isFinite(value)) return '—';
    const minutes = Math.floor(value / 60);
    const seconds = (value % 60).toFixed(1).padStart(4, '0');
    return String(minutes).padStart(2, '0') + ':' + seconds;
  };
  const lastKey = id => 'locus.part.' + id;
  function renderParts(page, part) {
    const parts = window.LocusParts;
    try { if (page !== 'portal') sessionStorage.setItem(lastKey(part), page); } catch (_) { /* storage blocked: links keep their defaults */ }
    document.querySelectorAll('.part-switcher a').forEach(link => {
      const current = link.dataset.part === part;
      let last = null;
      try { last = sessionStorage.getItem(lastKey(link.dataset.part)); } catch (_) { /* ignore */ }
      const info = parts.PARTS.find(p => p.id === link.dataset.part);
      if (last && info.pages.includes(last) && last !== 'portal') link.setAttribute('href', '#' + last);
      if (current) link.setAttribute('aria-current', 'page'); else link.removeAttribute('aria-current');
    });
    document.querySelectorAll('.sidebar .nav-link[data-part]').forEach(link => { link.hidden = link.dataset.part !== part; });
    const info = parts.PARTS.find(p => p.id === part), intro = $('part-intro');
    if (intro) {
      intro.innerHTML = '';
      const name = document.createElement('strong'); name.textContent = info.name;
      const purpose = document.createElement('span'); purpose.textContent = ' ' + info.purpose + ' ';
      const needs = document.createElement('span'); needs.className = 'part-needs'; needs.id = 'part-needs';
      needs.textContent = 'Needs: ' + info.needs;
      intro.append(name, purpose, needs);
      intro.title = info.name + '. ' + info.purpose + ' Needs: ' + info.needs;
      if (part === 'venue') parts.dataStatus().then(st => {
        if (!st || st.present !== false || $('part-intro').firstChild !== name) return;
        const warn = document.createElement('span'); warn.className = 'part-warning'; warn.id = 'part-warning';
        warn.textContent = 'data/ folder not found.';
        name.after(warn);
      });
    }
  }
  function showPage() {
    const hash = location.hash;
    const { page, part } = window.LocusParts.resolve(hash);
    const raw = hash.slice(1).split('?')[0];
    if (!Object.hasOwn(pages, raw) && raw !== 'architecture') history.replaceState(null, '', '#' + page);
    for (const key of Object.keys(pages)) $('page-' + key).hidden = key !== page;
    document.querySelectorAll('[data-page]').forEach(link => {
      link.classList.toggle('active', link.dataset.page === page);
      if (link.dataset.page === page) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    });
    renderParts(page, part);
    $('breadcrumb-page').textContent = pages[page];
    document.title = pages[page] + ' · LocusConnect Crowd Monitor';
    if (currentPage !== null && currentPage !== page) {
      $('main-content').focus({ preventScroll: true });
      window.scrollTo({ top: 0, behavior: 'instant' });
    }
    currentPage = page;
  }
  function makeSvg(name, attributes) {
    const element = document.createElementNS(NS, name);
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
    return element;
  }
  function ensureMarker(tag) {
    if (markerNodes.has(tag.id)) return markerNodes.get(tag.id);
    const group = makeSvg('g', { class: 'tag-point', role: 'button', tabindex: '0', 'aria-label': 'Inspect ' + tag.id, 'aria-pressed': 'false' });
    group.append(makeSvg('circle', { class: 'tag-halo', r: '26' }), makeSvg('circle', { class: 'tag-circle', r: '17' }));
    const text = makeSvg('text', { x: '0', y: '0' });
    text.textContent = tag.id.replace(/^tag_0?/, '');
    const title = makeSvg('title', {});
    group.append(text, title);
    const select = () => { selectedTag = tag.id; renderSelection(); };
    group.addEventListener('click', select);
    group.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); select(); }
    });
    $('tag-markers').append(group);
    const nodes = { group, title };
    markerNodes.set(tag.id, nodes);
    return nodes;
  }
  function streamStatus() {
    const now = performance.now();
    const heartbeatStale = lastHeartbeatAt === null || now - lastHeartbeatAt > 2000;
    const frameStale = !!(state && state.running && (lastDataAt === null || now - lastDataAt > 2000));
    const stale = connected && (heartbeatStale || frameStale);
    return { stale, heartbeatStale, frameStale, historical: !!state && (!connected || stale), usable: connected && !!state && !stale };
  }
  function renderSelection() {
    for (const [id, nodes] of markerNodes) {
      nodes.group.classList.toggle('is-selected', id === selectedTag);
      nodes.group.setAttribute('aria-pressed', String(id === selectedTag));
    }
    if (!state) return;
    const tag = state.tags.find(item => item.id === selectedTag);
    const prefix = streamStatus().historical ? 'Last received · ' : '';
    if (!tag) {
      $('tag-detail').textContent = prefix + selectedTag + ' · No position in the received frame.';
      return;
    }
    const coords = Number.isFinite(tag.x) && Number.isFinite(tag.y)
      ? 'x ' + number(tag.x) + ' m · y ' + number(tag.y) + ' m'
      : 'Coordinates unavailable';
    const where = tag.cell === 'invalid' ? 'Invalid position · not plotted'
      : tag.cell === 'outside' ? 'Outside monitoring floor · not plotted' : cellName(tag.cell);
    $('tag-detail').textContent = prefix + tag.id + ' · ' + coords + ' · ' + where;
  }
  function renderEvents() {
    if (!state) return;
    const events = state.events;
    const historical = streamStatus().historical;
    const key = JSON.stringify([state.session_id, state.threshold, state.cells.filter(cell => cell.exceeded).map(cell => cell.id), events, historical]);
    if (lastEventKey === key) return;
    lastEventKey = key;
    $('event-counter').textContent = events.length + (events.length === 1 ? ' event' : ' events');
    const active = state.cells.filter(cell => cell.exceeded);
    // The visible summary represents only each active cell's current onset.
    // Retained, cleared history must never be acknowledged as a current alert.
    const onsetIds = active.map(cell => [...events].reverse().find(event => event.cell === cell.id))
      .filter(event => event && event.kind === 'EXCEEDED').map(event => event.id);
    $('active-alert').dataset.cellIds = JSON.stringify(active.map(cell => cell.id).sort());
    $('active-alert').dataset.eventIds = JSON.stringify(onsetIds);
    $('active-alert').classList.toggle('has-alert', active.length > 0);
    const headline = active.length ? 'Threshold reached · ' + active.map(cell => cellName(cell.id) + ' holds ' + cell.occupancy).join(', ')
      : 'No ' + cellArea() + ' cell holds ' + (state.cell_need || state.threshold) + ' or more people';
    $('active-alert').innerHTML = '<span class="alert-symbol" aria-hidden="true">' + (active.length ? '△' : '○') + '</span><div><strong>' + escape(headline) + '</strong><p>' + (historical ? 'Last received frame' : 'Received simulation frame') + ' · rule: ≥ ' + escape(state.threshold) + ' persons/m² = ' + escape(state.cell_need || state.threshold) + ' people in one ' + cellArea() + ' cell</p></div>';
    if (!events.length) {
      $('event-log').innerHTML = '<div class="empty-events"><strong>No transitions recorded</strong><p>Start Convergence or Narrow passage: an event appears when a ' + cellArea() + ' cell reaches ' + escape(state.cell_need || state.threshold) + ' people.</p></div>';
      return;
    }
    $('event-log').innerHTML = events.slice(-8).reverse().map(event => '<div class="event-row ' + (event.kind === 'EXCEEDED' ? 'exceeded' : 'cleared') + '" data-event-id="' + escape(event.id) + '"><time title="' + escape(event.event_time) + '">' + formatTime(event.elapsed) + '</time><strong>' + escape(cellName(event.cell)) + ' · ' + (event.kind === 'EXCEEDED' ? 'Threshold reached' : 'Threshold cleared') + '</strong><span>' + escape(event.occupancy) + ' people</span></div>').join('');
  }
  function renderConnection() {
    const status = streamStatus();
    const connectionText = connected ? status.stale ? 'STALE STREAM' : state ? 'CONNECTED · LOCAL FOG' : 'CONNECTING' : socket && socket.readyState === WebSocket.CONNECTING ? 'CONNECTING' : 'DISCONNECTED';
    $('connection-badge').textContent = connectionText;
    $('connection-badge').classList.toggle('is-connected', connected && !!state && !status.stale);
    $('connection-badge').classList.toggle('is-stale', status.stale);
    $('fog-status').textContent = connected ? status.stale ? 'Connected · stale' : state ? 'Connected' : 'Awaiting state' : 'Disconnected';
    $('pipeline-status').textContent = connected && state ? status.stale ? 'Stream stale' : 'Connected' : 'Awaiting connection';
    $('page-live').classList.toggle('has-historical-data', status.historical);
    const key = JSON.stringify([connectionText, !!state]);
    if (lastConnectionKey !== key) {
      lastConnectionKey = key;
      if (status.historical) {
        $('connection-notice').innerHTML = '<strong>' + (status.stale ? 'Stale backend stream.' : 'Backend disconnected.') + '</strong> Values below are the last received frame; current positions and alerts are unknown. Controls require a fresh connection. Physical UWB is not connected.';
      } else if (connected && state) {
        $('connection-notice').innerHTML = '<strong>Local simulation connected.</strong> Python generates positions; the fog node counts people per 1 m² cell and raises the alerts. Physical UWB is not connected.';
      } else {
        $('connection-notice').innerHTML = '<strong>Waiting for the local fog node.</strong> No source frame has arrived. Reconnection is automatic. Physical UWB is not connected.';
      }
    }
    if (!state) {
      $('freshness').textContent = 'Frame freshness: unknown';
    } else if (!connected) {
      $('freshness').textContent = 'Disconnected · last received frame';
    } else if (status.heartbeatStale) {
      $('freshness').textContent = 'Stale stream · no heartbeat for >2 s';
    } else if (state.running) {
      const age = lastDataAt === null ? 0 : Math.max(0, (performance.now() - lastDataAt) / 1000);
      $('freshness').textContent = 'Source frame age: ' + age.toFixed(1) + ' s' + (status.frameStale ? ' · Stale' : '');
    } else {
      $('freshness').textContent = (state.playback === 'paused' ? 'Paused' : 'Ready') + ' · heartbeat current';
    }
    const evaluationActive = evaluationIsActive();
    $('start-button').disabled = pending || evaluationActive || !status.usable || !!(state && state.running);
    $('pause-button').disabled = pending || evaluationActive || !status.usable || !(state && state.running);
    $('reset-button').disabled = pending || evaluationActive || !status.usable;
    $('scenario-select').disabled = pending || evaluationActive || !status.usable;
    $('threshold-input').disabled = pending || evaluationActive || !status.usable;
    $('lab-cell-size').disabled = pending || evaluationActive || !status.usable;
    $('threshold-submit').disabled = pending || evaluationActive || !status.usable;
    $('control-feedback').textContent = evaluationActive ? 'Controlled evaluation owns the source. Demo controls unlock when it finishes or is cancelled.' : pending ? 'Waiting for backend confirmation…' : controlMessage;
    $('control-feedback').classList.toggle('is-error', controlError && !pending);
    if (state) {
      const playback = state.playback === 'running' ? 'Running' : state.playback === 'paused' ? 'Paused' : 'Ready';
      $('playback-state').textContent = playback + (status.historical ? ' · Last received' : state.running ? ' · Simulation' : '');
    }
    $('playback-controls')?.setAttribute('aria-busy', String(pending));
    renderSelection();
    renderEvents();
    renderEvaluationControls();
  }
  function timestamp(id, value) {
    const element = $(id);
    element.textContent = value ? value.replace('T', ' ').replace('Z', ' UTC') : '—';
    if (value) element.setAttribute('datetime', value);
    else element.removeAttribute('datetime');
  }
  // Occupied cells only: shade by count (teal), red when the fog node says the cell reached the threshold.
  function renderCells() {
    const layer = $('cell-layer'), labels = $('cell-labels');
    const CELL_PX = M_PX * cellM();
    const grid = document.getElementById('meter-grid');
    if (grid && grid.getAttribute('width') !== String(CELL_PX)) {
      grid.setAttribute('width', CELL_PX); grid.setAttribute('height', CELL_PX);
      grid.querySelector('path').setAttribute('d', 'M' + CELL_PX + ' 0H0V' + CELL_PX);
    }
    const n = Math.ceil(12 / cellM() - 1e-9) * Math.ceil(6 / cellM() - 1e-9), need = state.cell_need || state.threshold;
    $('kpi-grid').innerHTML = n + '<small>cells of ' + cellArea() + '</small>';
    $('kpi-grid-foot').textContent = '12 m × 6 m floor · ' + fmtM(cellM()) + ' m × ' + fmtM(cellM()) + ' m cells';
    $('kpi-peak-label').textContent = 'Fullest ' + cellArea() + ' cell';
    $('map-sub').textContent = 'People per ' + fmtM(cellM()) + ' m × ' + fmtM(cellM()) + ' m cell · 12 m × 6 m';
    $('map-footnote').textContent = 'Top-left origin · each square is one ' + fmtM(cellM()) + ' m × ' + fmtM(cellM()) + ' m cell · Select a tag to inspect its position';
    $('legend-threshold').textContent = 'Cell at the threshold (≥ ' + need + ' people)';
    $('cell-panel-sub').textContent = 'People per ' + cellArea() + ' cell · alert at ' + need + ' people (' + state.threshold + ' persons/m²)';
    $('threshold-unit').textContent = '(persons/m² · now ' + need + ' people per ' + cellArea() + ' cell)';
    if (document.activeElement !== $('lab-cell-size')) $('lab-cell-size').value = String(cellM());
    const rects = [], texts = [];
    for (const cell of state.cells) {
      const x = ORIGIN_X + cell.x * CELL_PX, y = ORIGIN_Y + cell.y * CELL_PX;
      const share = Math.min(1, cell.occupancy / cell.needed);
      rects.push(makeSvg('rect', { class: 'cell-shade' + (cell.exceeded ? ' is-exceeded' : ''), x, y, width: CELL_PX, height: CELL_PX,
        fill: cell.exceeded ? '#DC5A40' : '#0E9488', 'fill-opacity': String(cell.exceeded ? 0.55 : 0.08 + 0.42 * share), 'data-cell': cell.id }));
      const t = makeSvg('text', { x: x + CELL_PX - 5, y: y + CELL_PX - 6, 'text-anchor': 'end', class: 'cell-count' + (cell.exceeded ? ' is-exceeded' : '') });
      t.textContent = cell.occupancy;
      texts.push(t);
    }
    layer.replaceChildren(...rects);
    labels.replaceChildren(...texts);
    const top = state.cells.slice(0, 6);
    $('cell-list').innerHTML = top.length ? top.map(cell => '<article class="zone-card cell-card' + (cell.exceeded ? ' is-exceeded' : '') + '" data-cell="' + escape(cell.id) + '">' +
      '<div class="zone-title"><strong>' + escape(cellName(cell.id)) + '</strong><span class="zone-area">' + cellArea() + '</span></div>' +
      '<div class="zone-values"><span><b class="cell-occupancy">' + escape(cell.occupancy) + '</b> ' + (cell.occupancy === 1 ? 'person' : 'people') + '</span><span class="zone-density"><span>' + escape(fmtM(cell.density)) + '</span><small>/m²</small></span></div>' +
      '<div class="zone-meter" aria-hidden="true"><span style="width:' + Math.min(100, cell.occupancy / cell.needed * 100) + '%"></span></div>' +
      '<div class="zone-status"><i class="status-dot" aria-hidden="true"></i>' + (cell.exceeded ? 'Threshold reached (≥ ' + escape(cell.needed) + ' people)' : (cell.needed - cell.occupancy) + ' below the threshold') + '</div></article>').join('')
      : '<p class="cell-empty">No one on the monitored floor.</p>';
  }
  function acceptSnapshot(next, fromStream) {
    if (!next || next.type !== 'state' || typeof next.instance_id !== 'string' || !next.instance_id || !Number.isSafeInteger(next.revision) || !Array.isArray(next.tags) || !Array.isArray(next.cells) || !Array.isArray(next.events)) return;
    if (fromStream && next.instance_id !== streamInstanceId) {
      if (retiredInstances.has(next.instance_id)) return;
      if (streamInstanceId !== null) retiredInstances.add(streamInstanceId);
      streamInstanceId = next.instance_id;
      state = null;
      lastFrameKey = null;
      lastDataAt = null;
      lastEventKey = '';
    }
    // HTTP may show an initial historical snapshot, but cannot establish a new
    // backend instance or roll the UI back after a process restart.
    if (!fromStream && streamInstanceId !== null && next.instance_id !== streamInstanceId) return;
    if (state && next.instance_id === state.instance_id && next.revision < state.revision) return;
    const now = performance.now();
    if (fromStream) lastHeartbeatAt = now;
    const frameKey = String(next.session_id) + ':' + String(next.frame_id);
    if (lastFrameKey !== frameKey || (next.running && !(state && state.running))) {
      lastDataAt = now;
      lastFrameKey = frameKey;
    }
    const thresholdChanged = !state || state.threshold !== next.threshold || state.cell_m !== next.cell_m;
    const previousEvaluationRun = state?.evaluation?.run_id;
    state = next;
    // Read-only hook for live-extras.js (anchors, truth vs UWB, density chart); it never changes state.
    window.dispatchEvent(new CustomEvent('locus:state', { detail: next }));
    if (next.evaluation?.active) {
      evaluationStatus = { ...evaluationStatus, status: 'running', ...next.evaluation,
        completed_cases: Math.max(0, next.evaluation.case_index - 1) };
      beginEvaluationPolling();
    } else if (fromStream && previousEvaluationRun) {
      refreshEvaluation();
    }
    $('kpi-tags').innerHTML = escape(state.tracked_count) + '<small>/ ' + escape(state.people || 5) + '</small>';
    $('kpi-peak').innerHTML = escape(state.peak) + '<small>' + (state.peak === 1 ? 'person' : 'people') + '</small>';
    $('kpi-peak-zone').textContent = state.peak_cell ? cellName(state.peak_cell) + ' · ' + fmtM(state.peak / (cellM() * cellM())) + ' persons/m²' : 'Nobody on the floor';
    $('kpi-exceeded').innerHTML = escape(state.exceeded) + '<small>' + (state.exceeded === 1 ? 'cell' : 'cells') + '</small>';
    $('kpi-alert-card').classList.toggle('is-exceeded', state.exceeded > 0);
    $('kpi-threshold').textContent = 'Rule: ≥ ' + state.threshold + ' persons/m² = ' + (state.cell_need || state.threshold) + ' people in one ' + cellArea() + ' cell';
    $('threshold-label').textContent = '≥ ' + state.threshold + ' persons/m² · ' + (state.cell_need || state.threshold) + ' people per ' + cellArea() + ' cell';
    $('assigned-count').textContent = state.assigned_count + ' / ' + (state.people || 5);
    $('outside-count').textContent = state.outside;
    $('invalid-count').textContent = state.invalid;
    renderCells();
    for (const nodes of markerNodes.values()) {
      nodes.group.hidden = true;
      nodes.group.style.display = 'none';
      nodes.group.setAttribute('tabindex', '-1');
    }
    for (const tag of state.tags) {
      const nodes = ensureMarker(tag);
      const visible = tag.cell !== 'outside' && tag.cell !== 'invalid' && Number.isFinite(tag.x) && Number.isFinite(tag.y);
      nodes.group.hidden = !visible;
      nodes.group.style.display = visible ? '' : 'none';
      nodes.group.setAttribute('tabindex', visible ? '0' : '-1');
      if (!visible) continue;
      nodes.group.setAttribute('transform', 'translate(' + (60 + tag.x * 70).toFixed(2) + ' ' + (64 + tag.y * 70).toFixed(2) + ')');
      nodes.group.setAttribute('aria-label', tag.id + ', ' + cellName(tag.cell) + ', x ' + number(tag.x) + ' meters, y ' + number(tag.y) + ' meters');
      nodes.title.textContent = tag.id + ' · ' + cellName(tag.cell) + ' · (' + number(tag.x) + ', ' + number(tag.y) + ') m';
    }
    $('elapsed-time').textContent = formatTime(state.elapsed);
    $('start-button').innerHTML = '<svg class="ui-icon" viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="M4 3 13 8 4 13Z" fill="currentColor" stroke="none"/></svg> ' + (state.playback === 'paused' ? 'Resume' : 'Start');
    $('playback-state').textContent = state.playback === 'running' ? 'Running · Simulation' : state.playback === 'paused' ? 'Paused' : 'Ready';
    $('scenario-select').value = state.scenario;
    $('scenario-description').textContent = state.evaluation?.active
      ? 'Controlled case ' + state.evaluation.case_id + ' · exact fixture observations through the Python fog. Keep the threshold events panel visible.'
      : (scenarioDetails[state.scenario] || 'Backend simulation scenario.') + ((state.people || 5) > 5 && !String(state.scenario).startsWith('jps_')
        ? ' Running with ' + state.people + ' people: everyone starts in a different cell' + (/dispersed/.test(state.scenario) ? ' and stays there.' : '; they pack 5 to a cell into the ' + Math.ceil(state.people / 5) + ' cells around the gathering spot.')
        : String(state.scenario).startsWith('jps_') ? ' Running the ' + state.people + '-person JuPedSim run.' : '')
        + (String(state.scenario).startsWith('jps_') && state.fog_input === 'truth' ? ' Fog input: the exact simulated positions (no UWB noise).' : '');
    if (thresholdChanged) {
      $('threshold-input').value = String(state.threshold);
      $('threshold-feedback').textContent = 'Current backend threshold: ' + state.threshold + ' persons/m² (' + (state.cell_need || state.threshold) + ' people per ' + cellArea() + ' cell).';
      $('threshold-feedback').classList.remove('is-error');
      $('threshold-input').removeAttribute('aria-invalid');
    }
    const replay = String(state.scenario || '').startsWith('jps_');
    $('source-label').textContent = state.evaluation?.active ? 'Controlled evaluation fixture'
      : replay ? 'venue-sim replay (JuPedSim + UWB model)' : 'Python position simulator';
    $('source-settings').textContent = state.evaluation?.active ? '2 Hz evaluation frames · declared noise / delay only'
      : replay ? '2 Hz recorded frames · fog receives UWB readings' : '2 Hz source frames · seed ' + state.seed;
    $('frame-id').textContent = state.frame_id;
    timestamp('event-time', state.event_time);
    timestamp('received-at', state.received_at);
    $('page-live').dataset.renderedFrame = evaluationFrameKey(state);
    renderConnection();
    if (fromStream) acknowledgeVisibleSnapshot(next);
  }
  async function requestJSON(url, options) {
    const abort = new AbortController();
    const timeout = setTimeout(() => abort.abort(), 8000);
    try {
      const response = await fetch(url, { ...options, signal: abort.signal, cache: 'no-store' });
      if (!response.ok) {
        let detail = '';
        try {
          const error = await response.json();
          if (typeof error.detail === 'string') detail = error.detail;
        } catch (_) { /* HTTP status remains useful for non-JSON failures. */ }
        throw new Error(detail || 'Backend returned HTTP ' + response.status + '.');
      }
      return await response.json();
    } finally { clearTimeout(timeout); }
  }
  function evaluationIsActive() {
    return evaluationPending || evaluationStatus.status === 'running' || !!state?.evaluation?.active;
  }
  function evaluationFrameKey(snapshot) {
    const context = snapshot?.evaluation;
    return context?.active ? JSON.stringify([context.run_id, context.case_id, snapshot.instance_id,
      snapshot.session_id, snapshot.frame_id, snapshot.revision]) : '';
  }
  function alertPanelVisible() {
    const alert = $('active-alert');
    if (document.visibilityState !== 'visible' || currentPage !== 'live' || $('page-live').hidden || !alert.isConnected) return false;
    const style = getComputedStyle(alert);
    const rect = alert.getBoundingClientRect();
    return style.display !== 'none' && style.visibility === 'visible' && Number(style.opacity) > 0 &&
      rect.width > 0 && rect.height > 0 && rect.top >= 0 && rect.left >= 0 &&
      rect.bottom <= window.innerHeight && rect.right <= window.innerWidth;
  }
  function acknowledgeVisibleSnapshot(snapshot) {
    const context = snapshot.evaluation;
    if (!context?.active || typeof context.render_token !== 'string' || !context.render_token || !viewerReady || !viewerId) return;
    const key = evaluationFrameKey(snapshot);
    if (acknowledgedRunId !== context.run_id) {
      acknowledgedRunId = context.run_id;
      scheduledAcks.clear(); acknowledgedFrames.clear(); evaluationAckMessage = '';
    }
    if (acknowledgedFrames.has(key) || scheduledAcks.has(key)) return;
    if (scrolledEvaluationRun !== context.run_id && currentPage === 'live' && document.visibilityState === 'visible') {
      scrolledEvaluationRun = context.run_id;
      $('active-alert').scrollIntoView({ block: 'center', behavior: 'instant' });
    }
    const sourceSocket = socket;
    const selectedViewer = viewerId;
    const token = context.render_token;
    scheduledAcks.add(key);
    requestAnimationFrame(() => requestAnimationFrame(() => {
      scheduledAcks.delete(key);
      if (acknowledgedFrames.has(key) || sourceSocket !== socket || sourceSocket?.readyState !== WebSocket.OPEN ||
          selectedViewer !== viewerId || !viewerReady || !streamStatus().usable ||
          evaluationFrameKey(state) !== key || state.evaluation.render_token !== token ||
          $('page-live').dataset.renderedFrame !== key || !alertPanelVisible()) return;
      let activeCells, eventIds;
      try {
        // Read the state represented by the actual alert DOM, not a later API result.
        activeCells = JSON.parse($('active-alert').dataset.cellIds);
        eventIds = JSON.parse($('active-alert').dataset.eventIds);
      } catch (_) { return; }
      if (!Array.isArray(activeCells) || !Array.isArray(eventIds)) return;
      acknowledgedFrames.add(key);
      requestJSON('/api/evaluation/ack', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ viewer_id: selectedViewer, run_id: context.run_id, case_id: context.case_id,
          instance_id: snapshot.instance_id, session_id: snapshot.session_id, frame_id: snapshot.frame_id,
          revision: snapshot.revision, render_token: token, active_cells: activeCells, event_ids: eventIds })
      }).catch(error => {
        evaluationAckMessage = 'A render acknowledgement was not confirmed; saved outcomes determine any miss or delay. ' + error.message;
        renderEvaluationControls();
      });
    }));
  }
  function renderEvaluationControls() {
    const active = evaluationIsActive();
    const context = state?.evaluation?.active ? state.evaluation : evaluationStatus;
    const usable = streamStatus().usable;
    $('evaluation-start').disabled = active || !usable || !viewerReady || !evaluationStatusKnown;
    $('evaluation-cancel').disabled = evaluationPending || !context.run_id || !active;
    const progress = context.case_id ? ' · ' + context.case_id + ' (' + context.case_index + ' / ' + context.total_cases + ')' : '';
    const statusLabel = evaluationPending ? 'Requesting backend confirmation…'
      : active ? 'Running controlled evaluation' + progress + ' · ' + (evaluationStatus.completed_cases || 0) + ' completed'
      : evaluationStatus.status === 'completed' ? 'Controlled evaluation completed. Results use the saved completed run.'
      : evaluationStatus.status === 'cancelled' ? 'Run cancelled. Partial evidence is saved; achieved metrics require a completed run.'
      : evaluationStatus.status === 'failed' ? 'Run failed. ' + (evaluationStatus.error || 'Review saved evidence before retrying.')
      : viewerReady && usable ? 'Ready. Start a run to measure all 20 cases.' : 'Awaiting a registered, fresh live viewer.';
    $('evaluation-status').textContent = evaluationMessage || statusLabel;
    $('evaluation-status').classList.toggle('is-error', evaluationError || evaluationStatus.status === 'failed');
    $('evaluation-progress').textContent = active
      ? 'Evaluation: ' + (context.case_id || 'starting') + progress.replace(' · ' + context.case_id, '') +
        (alertPanelVisible() ? ' · alert panel visible' : ' · keep threshold events visible; acknowledgements paused') +
        (evaluationAckMessage ? ' · ' + evaluationAckMessage : '')
      : evaluationMessage && evaluationError ? 'Evaluation: ' + evaluationMessage : 'Controlled evaluation: ' + evaluationStatus.status;
  }
  function completedRun(value) {
    return !!value && value.status === 'completed' && typeof value.run_id === 'string' &&
      value.metrics?.case_count === 20 && Array.isArray(value.cases) && value.cases.length === 20 &&
      value.manifest && value.artifacts && typeof value.artifacts.metrics === 'string';
  }
  function renderCatalog() {
    if (!catalogRows.length) return;
    const measured = new Map((latestRun?.cases || []).map(row => [row.case_id, row]));
    $('test-catalog').innerHTML = catalogRows.map(row => {
      const result = measured.get(row.case_id);
      const observed = result ? '<strong class="case-measured">' + escape(result.observed_class) + ' · ' + escape(result.confusion) + '</strong>' +
        '<small>Fullest cell: ' + (result.observed_peak_cell ? escape(cellName(result.observed_peak_cell)) + ' = ' + escape(result.observed_peak) : 'none') +
        ' · outside ' + escape(result.observed_outside) + '<br>MAE ' + number(result.density_mae, 4) +
        ' · alerts ≤2 s ' + escape(result.alerts_within_2s) + ' / ' + escape(result.crossings_total) + '</small>'
        : '<span class="not-run">Not run yet</span>';
      return '<tr><td>' + escape(row.case_id) + '</td><td>' + escape(row.planned_condition) + '</td><td>' +
        escape(cellName(row.clean_fullest_cell)) + ' = ' + escape(row.clean_fullest_count) + '</td><td>' +
        escape(row.clean_outside) + '</td><td><span class="reference-class">' + escape(row.planned_reference_class) +
        '</span></td><td>' + observed + '</td></tr>';
    }).join('');
  }
  function renderEvaluationResults() {
    const run = latestRun;
    $('evaluation-evidence').hidden = !run;
    $('evaluation-executed').textContent = run ? run.metrics.case_count + ' / 20 executed · latest completed run' : '0 / 20 executed';
    $('evaluation-result-badge').textContent = run ? 'Measured · completed run' : 'Not run yet';
    $('catalog-result-badge').textContent = run ? 'Measured cases' : 'Plan only';
    if (!run) {
      $('evaluation-notice').innerHTML = '<strong>No completed research run is recorded.</strong> Simulation playback, engineering checks, and cancelled runs do not populate achieved research results.';
      $('metrics-subtitle').textContent = 'Research results remain empty until actual controlled runs';
      $('evaluation-targets').textContent = 'Targets only · Achieved values: Not run yet';
      for (const id of ['accuracy', 'recall', 'false-alert', 'density', 'alert']) $('metric-' + id + '-value').textContent = '—';
      $('metric-accuracy').textContent = 'Not run yet · n = 0 cases';
      $('metric-recall-detail').textContent = 'Not run yet · TP + FN = 0';
      $('metric-false-alert-detail').textContent = 'Not run yet · FP + TN = 0';
      $('metric-density-detail').textContent = 'Not run yet · people per 1 m² cell';
      $('metric-alert-detail').textContent = 'Not run yet · 0 crossing events';
      $('metric-confusion-value').innerHTML = 'TP — &nbsp; FP —<br>TN — &nbsp; FN —';
      $('metric-confusion-detail').textContent = 'Not run yet · no observed labels';
      $('research-footer').textContent = 'Local simulation · No completed research run recorded';
      $('catalog-foot').textContent = 'Observed labels, TP/FP/TN/FN contributions, density errors, and response times await a completed run. Aborted runs do not populate achieved metrics.';
      renderCatalog(); return;
    }
    const metrics = run.metrics;
    $('evaluation-notice').innerHTML = '<strong>Measured controlled simulation results.</strong> These values come from the latest completed saved run. Physical UWB and real-world crowd safety remain unevaluated.';
    $('metrics-subtitle').textContent = 'Latest completed run · ' + metrics.normal_count + ' Normal / ' + metrics.congested_count + ' Congested';
    $('metric-accuracy-value').textContent = percentage(metrics.accuracy);
    $('metric-accuracy').textContent = 'n = ' + metrics.case_count + ' cases · Normal ' + metrics.normal_count + ' / Congested ' + metrics.congested_count;
    $('metric-recall-value').textContent = percentage(metrics.recall);
    $('metric-recall-detail').textContent = 'TP ' + metrics.TP + ' / (TP + FN = ' + (metrics.TP + metrics.FN) + ')';
    $('metric-false-alert-value').textContent = percentage(metrics.false_alert_rate);
    $('metric-false-alert-detail').textContent = 'FP ' + metrics.FP + ' / (FP + TN = ' + (metrics.FP + metrics.TN) + ')';
    $('metric-density-value').textContent = Number.isFinite(metrics.density_mae) ? number(metrics.density_mae, 4) : 'N/A';
    $('metric-density-detail').textContent = metrics.density_pairs + ' cell-frame pairs · people per 1 m² cell';
    $('metric-alert-value').textContent = percentage(metrics.alert_success_rate);
    $('metric-alert-detail').textContent = metrics.alerts_within_2s + ' / ' + metrics.crossings_total + ' crossings ≤2 s · ' + metrics.alerts_late + ' late · ' + metrics.alerts_missing + ' missing';
    $('metric-confusion-value').innerHTML = 'TP ' + escape(metrics.TP) + ' &nbsp; FP ' + escape(metrics.FP) + '<br>TN ' + escape(metrics.TN) + ' &nbsp; FN ' + escape(metrics.FN);
    $('metric-confusion-detail').textContent = 'Observation-frame labels · ' + metrics.case_count + ' cases';
    const target = value => value === true ? 'Target attained' : value === false ? 'Target not attained' : 'Target not evaluated';
    $('evaluation-targets').textContent = 'Classification: ' + target(metrics.classification_target_met) + ' · Visible alert response: ' + target(metrics.latency_target_met);
    $('evaluation-run-id').textContent = run.run_id;
    timestamp('evaluation-run-date', run.completed_at);
    const hashes = run.manifest;
    $('evaluation-hashes').textContent = 'Fixture SHA-256: ' + (hashes.fixture_sha256 || 'Unavailable') +
      '\nCatalog SHA-256: ' + (hashes.catalog_sha256 || 'Unavailable') + '\nSource SHA-256: ' + (hashes.source_sha256 || 'Unavailable');
    $('evaluation-latency-detail').textContent = 'Matched ACK latency: mean ' + (Number.isFinite(metrics.latency_mean_s) ? number(metrics.latency_mean_s, 3) + ' s' : 'N/A') +
      ' · max ' + (Number.isFinite(metrics.latency_max_s) ? number(metrics.latency_max_s, 3) + ' s' : 'N/A') +
      ' · n = ' + metrics.latency_samples + ' matched acknowledgements. Noise-free mismatches: ' + metrics.noise_free_mismatches +
      '. Missing and late alerts remain in the crossing denominator.';
    const links = [];
    for (const [name, path] of Object.entries(run.artifacts)) {
      if (!['manifest', 'frames', 'cases', 'crossings', 'metrics', 'fixtures'].includes(name) || typeof path !== 'string') continue;
      try {
        const url = new URL(path, location.origin);
        if (url.origin !== location.origin || !url.pathname.startsWith('/api/evaluation/runs/' + run.run_id + '/artifacts/')) continue;
        const link = document.createElement('a');
        link.href = url.pathname; link.textContent = name + (name === 'frames' ? '.jsonl' : '.json');
        links.push(link);
      } catch (_) { /* Artifact links must remain on this local run endpoint. */ }
    }
    $('evaluation-artifacts').replaceChildren(...links);
    $('catalog-foot').textContent = 'Observed values are joined to the planned catalog by case ID from completed run ' + run.run_id + '. Download raw frames and crossings to inspect noise, delays, misses, and acknowledgement evidence.';
    $('research-footer').textContent = 'Controlled simulation · Latest completed run: ' + run.run_id;
    renderCatalog();
  }
  function beginEvaluationPolling(reset = false) {
    const runId = state?.evaluation?.active ? state.evaluation.run_id : evaluationStatus.run_id;
    if (reset || evaluationPollRunId !== runId) {
      evaluationPollRunId = runId; evaluationPollDeadline = Date.now() + 240000;
    }
    if (!evaluationIsActive() || evaluationRefreshPending || evaluationPollTimer || Date.now() >= evaluationPollDeadline) return;
    evaluationPollTimer = setTimeout(() => { evaluationPollTimer = null; refreshEvaluation(); }, 1000);
  }
  async function refreshEvaluation() {
    if (evaluationRefreshPending) return;
    evaluationRefreshPending = true;
    const results = await Promise.allSettled([requestJSON('/api/evaluation/status'), requestJSON('/api/evaluation/latest')]);
    const [statusResult, latestResult] = results;
    if (statusResult.status === 'fulfilled' && ['idle', 'running', 'completed', 'cancelled', 'failed'].includes(statusResult.value?.status)) {
      evaluationStatus = statusResult.value; evaluationStatusKnown = true;
      if (evaluationStatus.status !== 'running') { clearTimeout(evaluationPollTimer); evaluationPollTimer = null; }
    }
    if (latestResult.status === 'fulfilled') {
      latestRun = completedRun(latestResult.value) ? latestResult.value : null;
      renderEvaluationResults();
    }
    if (results.every(result => result.status === 'rejected')) {
      evaluationMessage = 'Evaluation status unavailable. Reopen this page to retry; no new results are assumed.';
      evaluationError = true;
    }
    evaluationRefreshPending = false;
    renderConnection(); beginEvaluationPolling();
  }
  async function startEvaluation() {
    if (evaluationIsActive() || !viewerReady || !streamStatus().usable) return;
    evaluationPending = true; evaluationMessage = ''; evaluationError = false; evaluationAckMessage = '';
    // The selected viewer must already show Live before the source can publish a case.
    location.hash = 'live'; showPage(); renderConnection();
    try {
      const result = await requestJSON('/api/evaluation/start', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ viewer_id: viewerId }) });
      evaluationStatus = result; evaluationStatusKnown = true; beginEvaluationPolling(true);
    } catch (error) {
      evaluationMessage = 'Evaluation did not start. ' + error.message; evaluationError = true;
    } finally { evaluationPending = false; renderConnection(); refreshEvaluation(); }
  }
  async function cancelEvaluation() {
    const runId = state?.evaluation?.run_id || evaluationStatus.run_id;
    if (evaluationPending || !runId || !evaluationIsActive()) return;
    evaluationPending = true; evaluationMessage = ''; evaluationError = false; renderConnection();
    try {
      evaluationStatus = await requestJSON('/api/evaluation/cancel', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ run_id: runId }) });
    } catch (error) {
      evaluationMessage = 'Cancellation not confirmed. ' + error.message; evaluationError = true;
    } finally { evaluationPending = false; renderConnection(); refreshEvaluation(); }
  }
  async function control(action, extra = {}) {
    if (pending || evaluationIsActive() || !streamStatus().usable) return false;
    pending = true; controlError = false; renderConnection();
    try {
      const next = await requestJSON('/api/control', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action, ...extra }) });
      if (!next || next.type !== 'state') throw new Error('Backend did not confirm the action.');
      if (streamInstanceId !== null && next.instance_id !== streamInstanceId) {
        throw new Error('The backend restarted before this response arrived. Check the received state and retry.');
      }
      acceptSnapshot(next, false);
      controlMessage = action === 'cell_size' ? 'Grid changed to ' + fmtM(extra.cell_size) + ' m cells: a cell now alerts at ' + state.cell_need + ' people (' + state.threshold + ' persons/m²). Events reset.'
        : action === 'configure' ? 'Threshold applied. Backend time and events reset.'
        : action === 'scenario' ? 'Scenario applied. Backend time and events reset.'
        : action === 'reset' ? 'Backend time and events reset.'
        : action === 'pause' ? 'Backend paused.' : 'Backend playback started.';
      return true;
    } catch (error) {
      controlError = true;
      controlMessage = 'Action not confirmed. ' + (error.name === 'AbortError' ? 'Backend request timed out.' : error.message) + ' Received state is retained.';
      if (state) $('scenario-select').value = state.scenario;
      return false;
    } finally {
      pending = false; renderConnection();
    }
  }
  function connect() {
    clearTimeout(reconnectTimer);
    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const current = new WebSocket(protocol + '//' + location.host + '/ws');
    socket = current;
    connected = false;
    viewerReady = false;
    viewerId = null;
    renderConnection();
    current.addEventListener('open', () => {
      if (socket !== current) return;
      connected = true;
      lastHeartbeatAt = null;
      reconnectDelay = 1000;
      viewerId = crypto.randomUUID();
      current.send(JSON.stringify({ type: 'evaluation_viewer', viewer_id: viewerId }));
      renderConnection();
    });
    current.addEventListener('message', event => {
      if (socket !== current) return;
      try {
        const message = JSON.parse(event.data);
        if (message?.type === 'evaluation_viewer_ready' && message.viewer_id === viewerId) {
          viewerReady = true; renderConnection();
        } else acceptSnapshot(message, true);
      }
      catch (_) { /* Malformed messages cannot replace the last received snapshot. */ }
    });
    current.addEventListener('error', () => { if (socket === current) current.close(); });
    current.addEventListener('close', () => {
      if (socket !== current) return;
      connected = false;
      viewerReady = false;
      renderConnection();
      reconnectTimer = setTimeout(connect, reconnectDelay);
      reconnectDelay = Math.min(10000, reconnectDelay * 2);
    });
  }
  async function loadCatalog() {
    try {
      const catalog = await requestJSON('/api/catalog');
      if (!Array.isArray(catalog)) throw new Error('Invalid catalog response.');
      catalogRows = catalog;
      renderCatalog();
    } catch (_) {
      const row = document.createElement('tr');
      const cell = document.createElement('td');
      cell.colSpan = 6;
      cell.textContent = 'Catalog unavailable. Reopen Experiments & Results to retry. No new research results are assumed.';
      row.append(cell); $('test-catalog').replaceChildren(row);
    }
  }
  $('start-button').addEventListener('click', () => control('start'));
  $('pause-button').addEventListener('click', () => control('pause'));
  $('reset-button').addEventListener('click', () => control('reset'));
  $('evaluation-start').addEventListener('click', startEvaluation);
  $('evaluation-cancel').addEventListener('click', cancelEvaluation);
  $('scenario-select').addEventListener('change', event => control('scenario', { scenario: event.target.value }));
  $('lab-cell-size').addEventListener('change', event => {
    const m = Number(event.target.value);
    if (!Number.isFinite(m) || m < 0.25 || m > 6) {
      controlMessage = 'Cell size must be 0.25–6 m.'; controlError = true; event.target.value = String(cellM()); renderConnection(); return;
    }
    control('cell_size', { cell_size: m });
  });
  $('threshold-form').addEventListener('submit', async event => {
    event.preventDefault();
    const input = $('threshold-input');
    const feedback = $('threshold-feedback');
    const value = Number(input.value);
    if (input.value.trim() === '' || !Number.isInteger(value) || value < 2 || value > 20 || !input.validity.valid) {
      feedback.textContent = 'Enter a whole number of persons/m² from 2 to 20.';
      feedback.classList.add('is-error'); input.setAttribute('aria-invalid', 'true'); return;
    }
    const applied = await control('configure', { threshold: value });
    feedback.textContent = applied ? 'Applied ' + value + ' persons/m² (' + state.cell_need + ' people per ' + cellArea() + ' cell). Backend time and events reset.' : controlMessage || 'A fresh backend connection is required.';
    feedback.classList.toggle('is-error', !applied);
    if (applied) { input.removeAttribute('aria-invalid'); input.value = String(value); }
  });
  window.addEventListener('hashchange', () => {
    showPage();
    if (currentPage === 'experiments') { loadCatalog(); refreshEvaluation(); beginEvaluationPolling(true); }
  });
  setInterval(renderConnection, 250);
  showPage(); renderConnection();
  loadCatalog();
  refreshEvaluation();
  requestJSON('/api/state').then(next => acceptSnapshot(next, false)).catch(() => { /* WebSocket reconnect remains active. */ });
  connect();
})();
