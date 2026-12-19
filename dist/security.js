// Standalone security page: its WebSocket receives aggregate crowd hotspots only.
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const NS = 'http://www.w3.org/2000/svg';
  const LEVEL = {
    watch: { rank: 1, label: 'Watch', symbol: '!', tones: [[660, 0, 0.16]] },
    high: { rank: 2, label: 'High', symbol: '!!', tones: [[990, 0, 0.14], [990, 0.24, 0.14]] },
    critical: { rank: 3, label: 'Critical', symbol: '!!!', tones: [[1320, 0, 0.14], [1110, 0.2, 0.14], [1320, 0.4, 0.22]] },
  };
  const canvas = $('security-map');
  const alertsRoot = $('security-alerts');
  let venue = null;
  let socket = null;
  let audio = null;
  let soundOn = false;
  let activeAlarmLevel = null;
  let alarmTimer = null;
  let hasSnapshot = false;
  let reconnectDelay = 1000;
  let reconnectTimer = null;
  let previousAlerts = new Map();
  let alertSignature = '';
  let sonarSignature = '';

  const svg = (tag, attrs, parent, text) => {
    const node = document.createElementNS(NS, tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    if (text !== undefined) node.textContent = text;
    if (parent) parent.append(node);
    return node;
  };

  function levelFor(alert, threshold) {
    const density = Number(alert.density);
    if (!Number.isFinite(density) || !Number.isFinite(threshold) || threshold <= 0) return 'watch';
    const ratio = density / threshold;
    return ratio >= 3 ? 'critical' : ratio >= 2 ? 'high' : 'watch';
  }

  function mapScale() {
    const room = venue.room;
    const pad = 36;
    const scale = Math.min((900 - pad * 2) / room.width, (700 - pad * 2) / room.depth);
    return {
      scale,
      x: (900 - room.width * scale) / 2,
      y: (700 - room.depth * scale) / 2,
    };
  }

  function mapPoint(x, y) {
    const s = mapScale();
    return [s.x + x * s.scale, s.y + y * s.scale];
  }

  function mapRect(values, cls, parent, label) {
    if (!Array.isArray(values) || values.length !== 4 || !values.every(Number.isFinite)) return;
    const s = mapScale();
    const [x0, y0, x1, y1] = values;
    const x = s.x + x0 * s.scale, y = s.y + y0 * s.scale;
    const width = (x1 - x0) * s.scale, height = (y1 - y0) * s.scale;
    svg('rect', { x, y, width, height, class: cls }, parent);
    if (label && width > 35 && height > 18) {
      svg('text', { x: x + width / 2, y: y + height / 2, class: 'map-label' }, parent, label);
    }
  }

  function drawMap() {
    if (!venue) return;
    const s = mapScale();
    const floor = document.createDocumentFragment();
    svg('rect', { x: s.x, y: s.y, width: venue.room.width * s.scale, height: venue.room.depth * s.scale, class: 'map-floor' }, floor);
    for (let x = 1; x < venue.room.width; x++) {
      const p1 = mapPoint(x, 0), p2 = mapPoint(x, venue.room.depth);
      svg('line', { x1: p1[0], y1: p1[1], x2: p2[0], y2: p2[1], class: 'map-grid' }, floor);
    }
    for (let y = 1; y < venue.room.depth; y++) {
      const p1 = mapPoint(0, y), p2 = mapPoint(venue.room.width, y);
      svg('line', { x1: p1[0], y1: p1[1], x2: p2[0], y2: p2[1], class: 'map-grid' }, floor);
    }
    for (const booth of venue.booths || []) {
      mapRect(booth.area, 'map-booth-area', floor);
      mapRect(booth.table, 'map-booth-table', floor, booth.name);
    }
    for (const block of venue.blocks || []) mapRect(block, 'map-obstacle', floor);
    for (const door of venue.doors || []) {
      const [x0, y0, x1, y1] = door.segment || [];
      if (![x0, y0, x1, y1].every(Number.isFinite)) continue;
      const a = mapPoint(x0, y0), b = mapPoint(x1, y1);
      svg('line', { x1: a[0], y1: a[1], x2: b[0], y2: b[1], class: 'map-door' }, floor);
    }
    const alertLayer = svg('g', { id: 'security-sonar-layer' }, floor);
    canvas.replaceChildren(floor);
    canvas.setAttribute('viewBox', '0 0 900 700');
    renderSonar(alertLayer, window.securitySnapshot || null);
  }

  function locationName(alert, snapshot) {
    const names = snapshot.booth_names || {};
    if (alert.booth_id && names[alert.booth_id]) return 'Near ' + names[alert.booth_id];
    return 'Open floor area';
  }

  function signal(level) {
    if (!soundOn || !audio) return;
    for (const [frequency, offset, duration] of LEVEL[level].tones) {
      const start = audio.currentTime + offset;
      const oscillator = audio.createOscillator();
      const gain = audio.createGain();
      oscillator.type = 'sine';
      oscillator.frequency.value = frequency;
      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.exponentialRampToValueAtTime(0.16, start + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + duration);
      oscillator.connect(gain);
      gain.connect(audio.destination);
      oscillator.start(start);
      oscillator.stop(start + duration + 0.01);
    }
  }

  function syncAlarm(level) {
    activeAlarmLevel = level;
    if (!soundOn || !audio || !activeAlarmLevel) {
      if (alarmTimer) clearInterval(alarmTimer);
      alarmTimer = null;
      return;
    }
    if (!alarmTimer) {
      signal(activeAlarmLevel);
      alarmTimer = setInterval(() => {
        if (soundOn && activeAlarmLevel) signal(activeAlarmLevel);
      }, 1000);
    }
  }

  async function toggleSound() {
    if (soundOn) {
      soundOn = false;
      syncAlarm(activeAlarmLevel);
      $('security-sound').setAttribute('aria-pressed', 'false');
      $('security-sound').textContent = 'Enable sound';
      $('security-test').disabled = true;
      $('security-audio-status').textContent = 'Sound muted. Visual sonar alerts remain active.';
      return;
    }
    const Audio = window.AudioContext || window.webkitAudioContext;
    if (!Audio) {
      $('security-audio-status').textContent = 'Audio is not supported in this browser; visual alerts remain active.';
      return;
    }
    try {
      audio = audio || new Audio();
      await audio.resume();
      soundOn = true;
      $('security-sound').setAttribute('aria-pressed', 'true');
      $('security-sound').textContent = 'Mute sound';
      $('security-test').disabled = false;
      const active = [...previousAlerts.values()].sort((a, b) => LEVEL[b].rank - LEVEL[a].rank)[0];
      syncAlarm(active || null);
      $('security-audio-status').textContent = active
        ? 'Sound enabled; repeating the highest active alert until all areas clear.'
        : 'Sound enabled; alerts will repeat until all areas clear.';
    } catch (error) {
      $('security-audio-status').textContent = 'Could not enable audio: ' + error.message;
    }
  }

  function createAlertCard(alert, level, snapshot) {
    const article = document.createElement('article');
    article.className = 'alert-item';
    article.dataset.level = level;
    article.dataset.alertId = String(alert.id);
    const heading = document.createElement('div');
    heading.className = 'alert-heading';
    const badge = document.createElement('span');
    badge.className = 'alert-level';
    badge.textContent = LEVEL[level].label.toUpperCase();
    const place = document.createElement('strong');
    place.dataset.field = 'place';
    heading.append(badge, place);
    const details = document.createElement('p');
    details.className = 'alert-details';
    const count = document.createElement('span');
    count.dataset.field = 'count';
    const density = document.createElement('span');
    density.dataset.field = 'density';
    details.append(count, document.createTextNode(' · '), density);
    article.append(heading, details);
    updateAlertCard(article, alert, snapshot);
    return article;
  }

  function updateAlertCard(card, alert, snapshot) {
    card.querySelector('[data-field=place]').textContent = locationName(alert, snapshot);
    card.querySelector('[data-field=count]').textContent = (alert.people | 0) + ' people';
    card.querySelector('[data-field=density]').textContent = Number.isFinite(Number(alert.density))
      ? Number(alert.density).toFixed(1) + ' people/m²' : 'Density unavailable';
  }

  function renderCards(snapshot, alerts, levels) {
    const signature = alerts.map(a => a.id + ':' + levels.get(a.id)).join('|');
    if (signature !== alertSignature) {
      alertSignature = signature;
      if (!alerts.length) {
        const empty = document.createElement('p');
        empty.className = 'empty-state';
        empty.textContent = 'No active crowded areas.';
        alertsRoot.replaceChildren(empty);
      } else {
        alertsRoot.replaceChildren(...alerts.map(alert => createAlertCard(alert, levels.get(alert.id), snapshot)));
      }
    }
    for (const alert of alerts) {
      const card = [...alertsRoot.children].find(node => node.dataset.alertId === String(alert.id));
      if (card) updateAlertCard(card, alert, snapshot);
    }
  }

  function renderSonar(layer, snapshot) {
    if (!venue || !snapshot || !layer) return;
    const alerts = snapshot.density.alerts || [];
    const signature = alerts.map(a => a.id + ':' + levelFor(a, snapshot.density.threshold)).sort().join('|');
    if (signature !== sonarSignature) {
      sonarSignature = signature;
      layer.replaceChildren(...alerts.map(alert => {
        const group = svg('g', { class: 'sonar-group', 'data-alert-id': alert.id, 'data-level': levelFor(alert, snapshot.density.threshold) });
        svg('circle', { cx: 0, cy: 0, r: 7, class: 'sonar-wave' }, group);
        svg('circle', { cx: 0, cy: 0, r: 7, class: 'sonar-wave wave-two' }, group);
        svg('circle', { cx: 0, cy: 0, r: 7, class: 'sonar-wave wave-three' }, group);
        svg('circle', { cx: 0, cy: 0, r: 9, class: 'sonar-center' }, group);
        svg('text', { x: 0, y: 0, class: 'sonar-count' }, group, String(alert.people | 0));
        const title = svg('title', {}, group);
        title.textContent = 'Aggregated crowd signal · ' + LEVEL[levelFor(alert, snapshot.density.threshold)].label;
        return group;
      }));
    }
    for (const alert of alerts) {
      const group = [...layer.children].find(node => node.dataset.alertId === String(alert.id));
      if (!group || !Number.isFinite(alert.x) || !Number.isFinite(alert.y)) continue;
      const [x, y] = mapPoint(alert.x, alert.y);
      group.setAttribute('transform', 'translate(' + x + ' ' + y + ')');
      const count = group.querySelector('.sonar-count');
      if (count.textContent !== String(alert.people | 0)) count.textContent = String(alert.people | 0);
    }
  }

  function receive(snapshot) {
    if (!snapshot || snapshot.role !== 'security') return;
    window.securitySnapshot = snapshot;
    const density = snapshot.density || {};
    const threshold = Number(density.threshold);
    const alerts = Array.isArray(density.alerts) ? [...density.alerts] : [];
    const levels = new Map(alerts.map(alert => [alert.id, levelFor(alert, threshold)]));
    const next = new Map(alerts.map(alert => [alert.id, levels.get(alert.id)]));
    for (const [id, level] of next) {
      const before = previousAlerts.get(id);
      if (hasSnapshot && (!before || LEVEL[level].rank > LEVEL[before].rank)) signal(level);
    }
    hasSnapshot = true;
    previousAlerts = next;
    alerts.sort((a, b) => LEVEL[levels.get(b.id)].rank - LEVEL[levels.get(a.id)].rank ||
      Number(b.density || 0) - Number(a.density || 0));
    const rank = Math.max(0, ...[...levels.values()].map(level => LEVEL[level].rank));
    const worst = Object.keys(LEVEL).find(level => LEVEL[level].rank === rank);
    syncAlarm(worst || null);
    $('security-mode').textContent = snapshot.mode === 'realtime' ? 'Real-time' : 'Simulation';
    $('security-count').textContent = String(alerts.length);
    $('security-highest').textContent = worst ? LEVEL[worst].label : 'Clear';
    $('security-highest').dataset.level = worst || 'clear';
    $('security-status-badge').textContent = worst ? LEVEL[worst].label.toUpperCase() : 'CLEAR';
    $('security-status-badge').dataset.level = worst || 'clear';
    $('security-threshold-note').textContent = Number.isFinite(threshold)
      ? 'Configured alert threshold: ' + threshold + ' people/m².' : 'Threshold unavailable.';
    renderCards(snapshot, alerts, levels);
    renderSonar($('security-sonar-layer'), snapshot);
    $('security-connection').textContent = 'Connected · ' + (snapshot.mode === 'realtime' ? 'Real-time' : 'Simulation');
    $('security-connection').classList.add('is-connected');
    $('security-connection').classList.remove('is-error');
  }

  async function loadVenue() {
    const response = await fetch('/api/demo/venue');
    if (!response.ok) throw new Error('Venue map request failed (' + response.status + ').');
    venue = await response.json();
    if (!venue.room || !Array.isArray(venue.booths)) throw new Error('The venue response is missing map geometry.');
    drawMap();
  }

  function scheduleReconnect() {
    if (reconnectTimer) return;
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      connect();
    }, reconnectDelay);
    reconnectDelay = Math.min(10000, reconnectDelay * 2);
  }

  function connect() {
    const url = new URL('/ws/security', location.href);
    url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const token = new URLSearchParams(location.search).get('token');
    if (token) url.searchParams.set('token', token);
    $('security-connection').textContent = 'Connecting to the fog node…';
    let ws;
    try {
      ws = new WebSocket(url);
    } catch (error) {
      $('security-connection').textContent = 'Could not open the alert stream: ' + error.message;
      $('security-connection').classList.add('is-error');
      scheduleReconnect();
      return;
    }
    socket = ws;
    ws.onopen = () => {
      reconnectDelay = 1000;
      $('security-connection').textContent = 'Connected · waiting for crowd data';
      $('security-connection').classList.add('is-connected');
      $('security-connection').classList.remove('is-error');
    };
    ws.onmessage = event => {
      try {
        receive(JSON.parse(event.data));
      } catch (error) {
        $('security-connection').textContent = 'Invalid crowd alert data: ' + error.message;
        $('security-connection').classList.add('is-error');
      }
    };
    ws.onerror = () => {
      $('security-connection').textContent = 'Alert stream error; reconnecting…';
      $('security-connection').classList.add('is-error');
    };
    ws.onclose = event => {
      if (socket !== ws) return;
      socket = null;
      if (event.code === 1008) {
        $('security-connection').textContent = 'Access denied. Open the Security staff link printed by the server.';
        $('security-connection').classList.add('is-error');
        return;
      }
      $('security-connection').textContent = 'Disconnected · reconnecting…';
      $('security-connection').classList.remove('is-connected');
      scheduleReconnect();
    };
  }

  $('security-sound').addEventListener('click', toggleSound);
  $('security-test').addEventListener('click', () => {
    signal('critical');
    $('security-audio-status').textContent = 'Critical signal test played.';
  });
  loadVenue().catch(error => {
    $('security-connection').textContent = 'Could not load building map: ' + error.message;
    $('security-connection').classList.add('is-error');
  });
  connect();
  $('security-test').disabled = true;
})();
