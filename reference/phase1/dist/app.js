(function () {
  'use strict';
  const Demo = window.LocusDemo;
  const session = new Demo.Session();
  const $ = id => document.getElementById(id);
  const NS = 'http://www.w3.org/2000/svg';
  let selectedTag = 'tag_01';
  let lastFrameAt = null;
  let currentPage = null;
  const pages = { live: 'Live Monitor', experiments: 'Experiments & Results', configuration: 'Configuration' };
  const formatTime = value => {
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
    const el = document.createElementNS(NS, name);
    for (const [key, value] of Object.entries(attributes)) el.setAttribute(key, value);
    return el;
  }
  const markerNodes = new Map();
  for (let i = 0; i < Demo.IDS.length; i++) {
    const id = Demo.IDS[i];
    const group = makeSvg('g', { class: 'tag-point', role: 'button', tabindex: '0', 'aria-label': 'Inspect ' + id, 'aria-pressed': 'false' });
    group.append(makeSvg('circle', { class: 'tag-halo', r: '26' }), makeSvg('circle', { class: 'tag-circle', r: '17' }));
    const text = makeSvg('text', { x: '0', y: '0' }); text.textContent = String(i + 1); group.append(text);
    const title = makeSvg('title', {}); group.append(title);
    const select = () => { selectedTag = id; renderSelection(); };
    group.addEventListener('click', select);
    group.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); select(); } });
    $('tag-markers').append(group); markerNodes.set(id, { group, title });
  }
  for (const zone of Demo.ZONES) {
    const card = document.createElement('article'); card.className = 'zone-card'; card.id = 'zone-' + zone.id;
    card.innerHTML = '<div class="zone-title"><strong>Zone ' + zone.id + '</strong><span class="zone-area">' + zone.area + ' m²</span></div>' +
      '<div class="zone-values"><span><b id="occupancy-' + zone.id + '">0</b> participants</span><span class="zone-density"><span id="density-' + zone.id + '">0.00</span><small>/m²</small></span></div>' +
      '<div class="zone-meter" aria-hidden="true"><span id="meter-' + zone.id + '"></span></div><div class="zone-status" id="status-' + zone.id + '"></div>';
    $('zone-cards').append(card);
  }
  function renderSelection() {
    for (const [id, nodes] of markerNodes) {
      nodes.group.classList.toggle('is-selected', id === selectedTag);
      nodes.group.setAttribute('aria-pressed', String(id === selectedTag));
    }
    const tag = session.state.tags.find(t => t.id === selectedTag);
    const where = Demo.ZONES.some(z => z.id === tag.zone) ? 'Zone ' + tag.zone : tag.zone;
    $('tag-detail').textContent = tag.id + ' · x ' + tag.x.toFixed(2) + ' m · y ' + tag.y.toFixed(2) + ' m · ' + where;
  }
  function renderEvents() {
    const events = session.events;
    $('event-counter').textContent = events.length + (events.length === 1 ? ' event' : ' events');
    const active = session.state.zones.filter(z => z.exceeded);
    $('active-alert').classList.toggle('has-alert', active.length > 0);
    const headline = active.length ? 'Threshold exceeded · Zone' + (active.length > 1 ? 's ' : ' ') + active.map(z => z.id).join(', ') : 'No zones exceed the threshold';
    $('active-alert').innerHTML = '<span class="alert-symbol" aria-hidden="true">' + (active.length ? '△' : '○') + '</span><div><strong>' + headline + '</strong><p>Current demo frame · D ' + (active.length ? '>' : '≤') + ' ' + session.threshold.toFixed(2) + ' participants/m²</p></div>';
    if (!events.length) {
      $('event-log').innerHTML = '<div class="empty-events"><strong>No transitions recorded</strong><p>Start Convergence or Narrow Passage to preview threshold events.</p></div>';
      return;
    }
    $('event-log').innerHTML = events.slice(-8).reverse().map(event => '<div class="event-row ' + event.kind.toLowerCase() + '"><time>' + formatTime(event.elapsed) + '</time><strong>Zone ' + event.zone + ' · ' + (event.kind === 'EXCEEDED' ? 'Threshold exceeded' : 'Threshold cleared') + '</strong><span>' + event.density.toFixed(2) + '/m²</span></div>').join('');
  }
  function renderFreshness() {
    if (!session.running) {
      $('freshness').textContent = session.frame === 0 ? 'Browser frame: Ready' : 'Browser frame: Paused';
    } else {
      const age = lastFrameAt === null ? 0 : Math.max(0, (performance.now() - lastFrameAt) / 1000);
      $('freshness').textContent = 'Browser frame age: ' + age.toFixed(1) + ' s' + (age > 2 ? ' · Stale demo frame' : '');
    }
  }
  let lastEventKey = '';
  function render() {
    const state = session.state;
    $('kpi-tags').innerHTML = state.tags.length + '<small>/ 5</small>';
    $('kpi-peak').innerHTML = state.peak.toFixed(2) + '<small>participants/m²</small>';
    const peaks = state.zones.filter(z => z.density === state.peak).map(z => z.id);
    $('kpi-peak-zone').textContent = 'Zone' + (peaks.length > 1 ? 's ' : ' ') + peaks.join(' & ');
    $('kpi-exceeded').innerHTML = state.exceeded + '<small>/ 3</small>';
    $('kpi-alert-card').classList.toggle('is-exceeded', state.exceeded > 0);
    $('kpi-threshold').textContent = 'Experimental rule: D > ' + session.threshold.toFixed(2);
    $('threshold-label').textContent = 'D > ' + session.threshold.toFixed(2) + ' participants/m²';
    $('assigned-count').textContent = state.zones.reduce((sum, z) => sum + z.occupancy, 0) + ' / 5';
    $('outside-count').textContent = state.outside; $('invalid-count').textContent = state.invalid;
    for (const zone of state.zones) {
      $('occupancy-' + zone.id).textContent = zone.occupancy;
      $('density-' + zone.id).textContent = zone.density.toFixed(2);
      $('map-density-' + zone.id).textContent = zone.density.toFixed(2) + '/m²';
      $('zone-' + zone.id).classList.toggle('is-exceeded', zone.exceeded);
      $('status-' + zone.id).innerHTML = '<i class="status-dot" aria-hidden="true"></i>' + (zone.exceeded ? 'Threshold exceeded' : 'Below experimental threshold');
      $('meter-' + zone.id).style.width = Math.min(100, zone.density / (5 / 12) * 100) + '%';
      $('shade-' + zone.id).setAttribute('fill', zone.exceeded ? '#DC5A40' : '#0E9488');
      $('shade-' + zone.id).setAttribute('fill-opacity', String(0.06 + Math.min(1, zone.density / (5 / 12)) * 0.40));
    }
    for (const tag of state.tags) {
      const node = markerNodes.get(tag.id);
      node.group.setAttribute('transform', 'translate(' + (60 + tag.x * 70).toFixed(2) + ' ' + (64 + tag.y * 70).toFixed(2) + ')');
      node.group.setAttribute('aria-label', tag.id + ', Zone ' + tag.zone + ', x ' + tag.x.toFixed(2) + ' meters, y ' + tag.y.toFixed(2) + ' meters');
      node.title.textContent = tag.id + ' · Zone ' + tag.zone + ' · (' + tag.x.toFixed(2) + ', ' + tag.y.toFixed(2) + ') m';
    }
    $('elapsed-time').textContent = formatTime(session.elapsed);
    $('start-button').disabled = session.running;
    $('start-button').innerHTML = '<span aria-hidden="true">▶</span> ' + (session.frame > 0 ? 'Resume' : 'Start');
    $('pause-button').disabled = !session.running;
    $('playback-state').textContent = session.running ? 'Running · Demo' : session.frame > 0 ? 'Paused' : 'Ready';
    const scenario = Demo.SCENARIOS[session.scenario];
    $('scenario-description').textContent = scenario.detail + ' Reference keyframe (24 s): ' + scenario.counts + '. 48 s repeatable cycle.';
    const eventKey = JSON.stringify([session.threshold, state.zones.map(z => z.exceeded), session.events]);
    if (lastEventKey !== eventKey) { renderEvents(); lastEventKey = eventKey; }
    renderSelection(); renderFreshness();
  }
  $('start-button').addEventListener('click', () => { session.start(); lastFrameAt = performance.now(); render(); });
  $('pause-button').addEventListener('click', () => { session.pause(); render(); });
  $('reset-button').addEventListener('click', () => { session.reset(); lastFrameAt = null; render(); });
  $('scenario-select').addEventListener('change', event => { session.setScenario(event.target.value); lastFrameAt = null; render(); });
  $('threshold-form').addEventListener('submit', event => {
    event.preventDefault();
    const input = $('threshold-input'); const feedback = $('threshold-feedback');
    const value = Number(input.value);
    if (input.value.trim() === '' || !Number.isFinite(value) || value < 0.01 || value > 0.50 || !input.validity.valid) {
      feedback.textContent = 'Enter 0.01–0.50, in steps of 0.01 participants/m².';
      feedback.classList.add('is-error'); input.setAttribute('aria-invalid', 'true'); return;
    }
    session.configure(value); lastFrameAt = null;
    feedback.textContent = 'Applied ' + value.toFixed(2) + ' participants/m². Demo time and events reset.';
    feedback.classList.remove('is-error'); input.removeAttribute('aria-invalid'); input.value = value.toFixed(2);
    render();
  });
  const catalog = [
    ['N01', 'Dispersed baseline', '2 / 2 / 1', 0, 'Normal'],
    ['N02', 'Shifted dispersed positions', '2 / 2 / 1', 0, 'Normal'],
    ['N03', 'Higher occupancy in B', '1 / 3 / 1', 0, 'Normal'],
    ['N04', 'Boundary x = 4 belongs to B', '1 / 3 / 1', 0, 'Normal'],
    ['N05', 'Boundary x = 10 belongs to C', '2 / 2 / 1', 0, 'Normal'],
    ['N06', 'Right edge x = 12 is outside', '2 / 2 / 0', 1, 'Normal'],
    ['N07', 'Bottom edge y = 6 is outside', '1 / 3 / 0', 1, 'Normal'],
    ['N08', 'Movement remains below threshold', '2 / 2 / 1', 0, 'Normal'],
    ['N09', 'Position-noise variant · clean reference', '2 / 2 / 1', 0, 'Normal'],
    ['N10', 'Delayed-update variant · clean reference', '2 / 2 / 1', 0, 'Normal'],
    ['C01', 'Convergence into A', '3 / 2 / 0', 0, 'Congested'],
    ['C02', 'Four participants in A', '4 / 1 / 0', 0, 'Congested'],
    ['C03', 'Five participants in A', '5 / 0 / 0', 0, 'Congested'],
    ['C04', 'Three participants in narrow C', '1 / 1 / 3', 0, 'Congested'],
    ['C05', 'Two participants in C', '2 / 1 / 2', 0, 'Congested'],
    ['C06', 'Four participants in B', '1 / 4 / 0', 0, 'Congested'],
    ['C07', 'Boundary x = 4 produces B crossing', '1 / 4 / 0', 0, 'Congested'],
    ['C08', 'Boundary x = 10 produces C crossing', '2 / 1 / 2', 0, 'Congested'],
    ['C09', 'Position-noise variant · A reference', '3 / 2 / 0', 0, 'Congested'],
    ['C10', 'Delayed crossing into C', '1 / 1 / 3', 0, 'Congested']
  ];
  $('test-catalog').innerHTML = catalog.map(c => '<tr><td>' + c[0] + '</td><td>' + c[1] + '</td><td>' + c[2] + '</td><td>' + c[3] + '</td><td><span class="reference-class">' + c[4] + '</span></td><td><span class="not-run">Not run yet</span></td></tr>').join('');
  window.addEventListener('hashchange', showPage);
  const frameTimer = setInterval(() => { if (session.running) { session.tick(); lastFrameAt = performance.now(); render(); } }, 500);
  const freshnessTimer = setInterval(renderFreshness, 250);
  showPage(); render();
})();
