(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const NS = 'http://www.w3.org/2000/svg';
  // These are display labels for the fixed room, never a position or density model.
  const zones = [{ id: 'A', area: 24 }, { id: 'B', area: 36 }, { id: 'C', area: 12 }];
  const scenarioDetails = {
    dispersed: 'Participants move within their initial zones. 48 s repeatable cycle.',
    convergence: 'Participants converge into Zone A, then return. Reference keyframe: 24 s. 48 s repeatable cycle.',
    narrow: 'Three participants gather in the narrow Zone C, then return. Reference keyframe: 24 s. 48 s repeatable cycle.'
  };
  const pages = { live: 'Live Monitor', experiments: 'Experiments & Results', configuration: 'Configuration' };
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
  const markerNodes = new Map();
  const escape = value => String(value).replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));
  const number = (value, places = 2) => Number.isFinite(value) ? value.toFixed(places) : '—';
  const formatTime = value => {
    if (!Number.isFinite(value)) return '—';
    const minutes = Math.floor(value / 60);
    const seconds = (value % 60).toFixed(1).padStart(4, '0');
    return String(minutes).padStart(2, '0') + ':' + seconds;
  };
  function showPage() {
    const requested = location.hash.slice(1);
    const page = pages[requested] ? requested : 'live';
    for (const key of Object.keys(pages)) $('page-' + key).hidden = key !== page;
    document.querySelectorAll('[data-page]').forEach(link => {
      link.classList.toggle('active', link.dataset.page === page);
      if (link.dataset.page === page) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    });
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
  for (const zone of zones) {
    const card = document.createElement('article');
    card.className = 'zone-card'; card.id = 'zone-' + zone.id;
    card.innerHTML = '<div class="zone-title"><strong>Zone ' + zone.id + '</strong><span class="zone-area">' + zone.area + ' m²</span></div>' +
      '<div class="zone-values"><span><b id="occupancy-' + zone.id + '">—</b> participants</span><span class="zone-density"><span id="density-' + zone.id + '">—</span><small>/m²</small></span></div>' +
      '<div class="zone-meter" aria-hidden="true"><span id="meter-' + zone.id + '"></span></div><div class="zone-status" id="status-' + zone.id + '">Awaiting backend</div>';
    $('zone-cards').append(card);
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
    const where = tag.zone === 'invalid' ? 'Invalid position · not plotted'
      : tag.zone === 'outside' ? 'Outside monitoring floor · not plotted' : 'Zone ' + tag.zone;
    $('tag-detail').textContent = prefix + tag.id + ' · ' + coords + ' · ' + where;
  }
  function renderEvents() {
    if (!state) return;
    const events = state.events;
    const historical = streamStatus().historical;
    const key = JSON.stringify([state.session_id, state.threshold, state.zones.map(zone => zone.exceeded), events, historical]);
    if (lastEventKey === key) return;
    lastEventKey = key;
    $('event-counter').textContent = events.length + (events.length === 1 ? ' event' : ' events');
    const active = state.zones.filter(zone => zone.exceeded);
    $('active-alert').classList.toggle('has-alert', active.length > 0);
    const headline = active.length ? 'Threshold exceeded · Zone' + (active.length > 1 ? 's ' : ' ') + active.map(zone => zone.id).join(', ') : 'No zones exceed the threshold';
    $('active-alert').innerHTML = '<span class="alert-symbol" aria-hidden="true">' + (active.length ? '△' : '○') + '</span><div><strong>' + escape(headline) + '</strong><p>' + (historical ? 'Last received frame' : 'Received simulation frame') + ' · D ' + (active.length ? '&gt;' : '≤') + ' ' + number(state.threshold) + ' participants/m²</p></div>';
    if (!events.length) {
      $('event-log').innerHTML = '<div class="empty-events"><strong>No transitions recorded</strong><p>Start Convergence or Narrow Passage to observe backend threshold events.</p></div>';
      return;
    }
    $('event-log').innerHTML = events.slice(-8).reverse().map(event => '<div class="event-row ' + (event.kind === 'EXCEEDED' ? 'exceeded' : 'cleared') + '"><time title="' + escape(event.event_time) + '">' + formatTime(event.elapsed) + '</time><strong>Zone ' + escape(event.zone) + ' · ' + (event.kind === 'EXCEEDED' ? 'Threshold exceeded' : 'Threshold cleared') + '</strong><span>' + number(event.density) + '/m²</span></div>').join('');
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
        $('connection-notice').innerHTML = '<strong>Local simulation connected.</strong> Python generates positions; the fog node calculates zones, density, and alerts. Physical UWB is not connected.';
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
    $('start-button').disabled = pending || !status.usable || !!(state && state.running);
    $('pause-button').disabled = pending || !status.usable || !(state && state.running);
    $('reset-button').disabled = pending || !status.usable;
    $('scenario-select').disabled = pending || !status.usable;
    $('threshold-input').disabled = pending || !status.usable;
    $('threshold-submit').disabled = pending || !status.usable;
    $('control-feedback').textContent = pending ? 'Waiting for backend confirmation…' : controlMessage;
    $('control-feedback').classList.toggle('is-error', controlError && !pending);
    if (state) {
      const playback = state.playback === 'running' ? 'Running' : state.playback === 'paused' ? 'Paused' : 'Ready';
      $('playback-state').textContent = playback + (status.historical ? ' · Last received' : state.running ? ' · Simulation' : '');
    }
    $('playback-controls')?.setAttribute('aria-busy', String(pending));
    renderSelection();
    renderEvents();
  }
  function timestamp(id, value) {
    const element = $(id);
    element.textContent = value ? value.replace('T', ' ').replace('Z', ' UTC') : '—';
    if (value) element.setAttribute('datetime', value);
    else element.removeAttribute('datetime');
  }
  function acceptSnapshot(next, fromStream) {
    if (!next || next.type !== 'state' || typeof next.instance_id !== 'string' || !next.instance_id || !Number.isSafeInteger(next.revision) || !Array.isArray(next.tags) || !Array.isArray(next.zones) || !Array.isArray(next.events)) return;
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
    const thresholdChanged = !state || state.threshold !== next.threshold;
    state = next;
    $('kpi-tags').innerHTML = escape(state.tracked_count) + '<small>/ 5</small>';
    $('kpi-peak').innerHTML = number(state.peak) + '<small>participants/m²</small>';
    const peaks = state.zones.filter(zone => zone.density === state.peak).map(zone => zone.id);
    $('kpi-peak-zone').textContent = 'Zone' + (peaks.length > 1 ? 's ' : ' ') + peaks.join(' & ');
    $('kpi-exceeded').innerHTML = escape(state.exceeded) + '<small>/ 3</small>';
    $('kpi-alert-card').classList.toggle('is-exceeded', state.exceeded > 0);
    $('kpi-threshold').textContent = 'Experimental rule: D > ' + number(state.threshold);
    $('threshold-label').textContent = 'D > ' + number(state.threshold) + ' participants/m²';
    $('assigned-count').textContent = state.assigned_count + ' / 5';
    $('outside-count').textContent = state.outside;
    $('invalid-count').textContent = state.invalid;
    for (const zone of state.zones) {
      if (!zones.some(known => known.id === zone.id)) continue;
      $('occupancy-' + zone.id).textContent = zone.occupancy;
      $('density-' + zone.id).textContent = number(zone.density);
      $('map-density-' + zone.id).textContent = number(zone.density) + '/m²';
      $('zone-' + zone.id).classList.toggle('is-exceeded', zone.exceeded);
      $('status-' + zone.id).innerHTML = '<i class="status-dot" aria-hidden="true"></i>' + (zone.exceeded ? 'Threshold exceeded' : 'Below experimental threshold');
      // Presentation scales only: density and exceeded status arrive from Python.
      $('meter-' + zone.id).style.width = Math.min(100, Math.max(0, zone.density / (5 / 12) * 100)) + '%';
      $('shade-' + zone.id).setAttribute('fill', zone.exceeded ? '#DC5A40' : '#0E9488');
      $('shade-' + zone.id).setAttribute('fill-opacity', String(0.06 + Math.min(1, Math.max(0, zone.density / (5 / 12))) * 0.40));
    }
    for (const nodes of markerNodes.values()) {
      nodes.group.hidden = true;
      nodes.group.style.display = 'none';
      nodes.group.setAttribute('tabindex', '-1');
    }
    for (const tag of state.tags) {
      const nodes = ensureMarker(tag);
      const visible = zones.some(zone => zone.id === tag.zone) && Number.isFinite(tag.x) && Number.isFinite(tag.y);
      nodes.group.hidden = !visible;
      nodes.group.style.display = visible ? '' : 'none';
      nodes.group.setAttribute('tabindex', visible ? '0' : '-1');
      if (!visible) continue;
      nodes.group.setAttribute('transform', 'translate(' + (60 + tag.x * 70).toFixed(2) + ' ' + (64 + tag.y * 70).toFixed(2) + ')');
      nodes.group.setAttribute('aria-label', tag.id + ', Zone ' + tag.zone + ', x ' + number(tag.x) + ' meters, y ' + number(tag.y) + ' meters');
      nodes.title.textContent = tag.id + ' · Zone ' + tag.zone + ' · (' + number(tag.x) + ', ' + number(tag.y) + ') m';
    }
    $('elapsed-time').textContent = formatTime(state.elapsed);
    $('start-button').innerHTML = '<svg class="ui-icon" viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="M4 3 13 8 4 13Z" fill="currentColor" stroke="none"/></svg> ' + (state.playback === 'paused' ? 'Resume' : 'Start');
    $('playback-state').textContent = state.playback === 'running' ? 'Running · Simulation' : state.playback === 'paused' ? 'Paused' : 'Ready';
    $('scenario-select').value = state.scenario;
    $('scenario-description').textContent = scenarioDetails[state.scenario] || 'Backend simulation scenario.';
    if (thresholdChanged) {
      $('threshold-input').value = number(state.threshold);
      $('threshold-feedback').textContent = 'Current backend threshold: ' + number(state.threshold) + ' participants/m².';
      $('threshold-feedback').classList.remove('is-error');
      $('threshold-input').removeAttribute('aria-invalid');
    }
    $('source-label').textContent = 'Python position simulator';
    $('source-settings').textContent = '2 Hz source frames · seed ' + state.seed;
    $('frame-id').textContent = state.frame_id;
    timestamp('event-time', state.event_time);
    timestamp('received-at', state.received_at);
    renderConnection();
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
  async function control(action, extra = {}) {
    if (pending || !streamStatus().usable) return false;
    pending = true; controlError = false; renderConnection();
    try {
      const next = await requestJSON('/api/control', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action, ...extra }) });
      if (!next || next.type !== 'state') throw new Error('Backend did not confirm the action.');
      if (streamInstanceId !== null && next.instance_id !== streamInstanceId) {
        throw new Error('The backend restarted before this response arrived. Check the received state and retry.');
      }
      acceptSnapshot(next, false);
      controlMessage = action === 'configure' ? 'Threshold applied. Backend time and events reset.'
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
    renderConnection();
    current.addEventListener('open', () => {
      if (socket !== current) return;
      connected = true;
      lastHeartbeatAt = null;
      reconnectDelay = 1000;
      renderConnection();
    });
    current.addEventListener('message', event => {
      if (socket !== current) return;
      try { acceptSnapshot(JSON.parse(event.data), true); }
      catch (_) { /* Malformed messages cannot replace the last received snapshot. */ }
    });
    current.addEventListener('error', () => { if (socket === current) current.close(); });
    current.addEventListener('close', () => {
      if (socket !== current) return;
      connected = false;
      renderConnection();
      reconnectTimer = setTimeout(connect, reconnectDelay);
      reconnectDelay = Math.min(10000, reconnectDelay * 2);
    });
  }
  async function loadCatalog() {
    try {
      const catalog = await requestJSON('/api/catalog');
      if (!Array.isArray(catalog)) throw new Error('Invalid catalog response.');
      $('test-catalog').innerHTML = catalog.map(row => '<tr><td>' + escape(row.case_id) + '</td><td>' + escape(row.planned_condition) + '</td><td>' + [row.clean_occupancy_A, row.clean_occupancy_B, row.clean_occupancy_C].map(escape).join(' / ') + '</td><td>' + escape(row.clean_outside) + '</td><td><span class="reference-class">' + escape(row.planned_reference_class) + '</span></td><td><span class="not-run">Not run yet</span></td></tr>').join('');
    } catch (_) {
      const row = document.createElement('tr');
      const cell = document.createElement('td');
      cell.colSpan = 6;
      cell.textContent = 'Catalog unavailable. Reopen Experiments & Results to retry. No research cases have been run.';
      row.append(cell); $('test-catalog').replaceChildren(row);
    }
  }
  $('start-button').addEventListener('click', () => control('start'));
  $('pause-button').addEventListener('click', () => control('pause'));
  $('reset-button').addEventListener('click', () => control('reset'));
  $('scenario-select').addEventListener('change', event => control('scenario', { scenario: event.target.value }));
  $('threshold-form').addEventListener('submit', async event => {
    event.preventDefault();
    const input = $('threshold-input');
    const feedback = $('threshold-feedback');
    const value = Number(input.value);
    if (input.value.trim() === '' || !Number.isFinite(value) || value < 0.01 || value > 0.50 || !input.validity.valid) {
      feedback.textContent = 'Enter 0.01–0.50, in steps of 0.01 participants/m².';
      feedback.classList.add('is-error'); input.setAttribute('aria-invalid', 'true'); return;
    }
    const applied = await control('configure', { threshold: value });
    feedback.textContent = applied ? 'Applied ' + number(value) + ' participants/m². Backend time and events reset.' : controlMessage || 'A fresh backend connection is required.';
    feedback.classList.toggle('is-error', !applied);
    if (applied) { input.removeAttribute('aria-invalid'); input.value = number(value); }
  });
  window.addEventListener('hashchange', () => {
    showPage();
    if (currentPage === 'experiments') loadCatalog();
  });
  setInterval(renderConnection, 250);
  showPage(); renderConnection();
  loadCatalog();
  requestJSON('/api/state').then(next => acceptSnapshot(next, false)).catch(() => { /* WebSocket reconnect remains active. */ });
  connect();
})();
