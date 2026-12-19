(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const canvas = $('leaps-map-canvas');
  if (!canvas) return;
  const ctx = canvas.getContext('2d', { alpha: false });

  // Offscreen static layer (grid, room border, axes, anchors)
  const bgCanvas = document.createElement('canvas');
  const bgCtx = bgCanvas.getContext('2d', { alpha: false });

  const MAX_ROWS = 250;
  const MAX_TRAIL = 80;
  const STATUS_THROTTLE_MS = 200;
  const TRAIL_BUCKETS = 4;
  const TAG_PALETTE = [
    { stroke: '#2563EB', soft: 'rgba(37, 99, 235, 0.14)', active: 'rgba(37, 99, 235, 0.24)', rgb: '37,99,235' },
    { stroke: '#7C3AED', soft: 'rgba(124, 58, 237, 0.14)', active: 'rgba(124, 58, 237, 0.24)', rgb: '124,58,237' },
    { stroke: '#0E9488', soft: 'rgba(14, 148, 136, 0.14)', active: 'rgba(14, 148, 136, 0.24)', rgb: '14,148,136' },
    { stroke: '#DB2777', soft: 'rgba(219, 39, 119, 0.14)', active: 'rgba(219, 39, 119, 0.24)', rgb: '219,39,119' },
    { stroke: '#D97706', soft: 'rgba(217, 119, 6, 0.14)', active: 'rgba(217, 119, 6, 0.24)', rgb: '217,119,6' },
  ];

  const escape = value => String(value).replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[char]));

  const state = {
    available: true,
    connected: false,
    error: null,
    broker: { host: 'localhost', port: 1883, username: 'leaps', network_id: '+' },
    totalPackets: 0,
    paused: false,
    selectedTag: null,
    tags: {},
    anchors: {},
    trails: {},
    rows: [],
    tagColors: new Map(),
    sse: null,
  };

  // Cached DOM references & dirty flags for minimal layout/paint work
  const cardRefs = new Map();
  const pendingRows = [];
  const dirtyTags = new Set();
  let dirtyStatus = true;
  let dirtyMap = true;
  let dirtyBg = true;
  let dirtyDetail = true;
  let dirtyTableFull = true;
  let dirtyFilter = true;
  let rafId = null;
  let lastStatusPaint = 0;
  let statusTimer = null;
  let lastHighlightRow = null;
  let mapBoundsKey = '';
  let cachedTransform = null;
  let logicalW = 760;
  let logicalH = 440;
  let dpr = 1;

  function isViewVisible() {
    return location.hash === '#leaps' && !document.hidden;
  }

  function colorForTag(tagId) {
    let color = state.tagColors.get(tagId);
    if (!color) {
      color = TAG_PALETTE[state.tagColors.size % TAG_PALETTE.length];
      state.tagColors.set(tagId, color);
    }
    return color;
  }

  function pushTrail(tagId, x, y) {
    const trail = state.trails[tagId] || (state.trails[tagId] = []);
    trail.push({ x, y });
    if (trail.length > MAX_TRAIL) trail.shift();
  }

  function activeRate() {
    let sum = 0;
    for (const tid in state.tags) sum += Number(state.tags[tid].hz) || 0;
    return sum;
  }

  function resizeCanvas() {
    const wrap = canvas.parentElement;
    const cssW = Math.max(320, Math.floor((wrap ? wrap.clientWidth - 32 : 760)));
    const cssH = Math.max(260, Math.min(460, Math.round(cssW * 0.56)));
    const nextDpr = Math.min(window.devicePixelRatio || 1, 2);
    if (cssW === logicalW && cssH === logicalH && nextDpr === dpr && canvas.width === Math.round(cssW * nextDpr)) {
      return;
    }
    logicalW = cssW;
    logicalH = cssH;
    dpr = nextDpr;
    canvas.width = Math.round(cssW * dpr);
    canvas.height = Math.round(cssH * dpr);
    canvas.style.height = cssH + 'px';
    bgCanvas.width = canvas.width;
    bgCanvas.height = canvas.height;
    dirtyBg = true;
    dirtyMap = true;
    scheduleFrame();
  }

  function scheduleFrame() {
    if (!isViewVisible() || rafId !== null) return;
    rafId = requestAnimationFrame(flushFrame);
  }

  function flushFrame(now) {
    rafId = null;
    if (!isViewVisible()) return;

    if (dirtyFilter) {
      dirtyFilter = false;
      updateFilterOptions();
    }

    if (dirtyStatus) {
      const elapsed = now - lastStatusPaint;
      if (elapsed >= STATUS_THROTTLE_MS) {
        dirtyStatus = false;
        lastStatusPaint = now;
        paintStatus();
      } else if (statusTimer === null) {
        statusTimer = setTimeout(() => {
          statusTimer = null;
          scheduleFrame();
        }, STATUS_THROTTLE_MS - elapsed + 4);
      }
    }

    if (dirtyTags.size) {
      for (const tid of dirtyTags) updateTagCard(tid);
      dirtyTags.clear();
    }

    if (dirtyDetail) {
      dirtyDetail = false;
      paintSelectedDetail();
    }

    if (dirtyTableFull) {
      dirtyTableFull = false;
      pendingRows.length = 0;
      rebuildStreamTable();
    } else if (pendingRows.length) {
      appendPendingRows();
    }

    if (dirtyMap) {
      dirtyMap = false;
      drawMap();
    }
  }

  function paintStatus() {
    const mqttCard = $('leaps-kpi-mqtt-card');
    const mqttVal = $('leaps-kpi-mqtt');
    const netId = state.broker.network_id || '+';
    const brokerLabel = `mqtt://${state.broker.host}:${state.broker.port}`;
    const topic = `leaps/${netId}/node/uplink/location/+`;
    const tagCount = Object.keys(state.tags).length;

    const statusLabel = state.connected ? 'Connected' : 'Offline';
    if (mqttVal.textContent !== statusLabel) mqttVal.textContent = statusLabel;
    mqttVal.classList.toggle('is-connected', state.connected);
    mqttVal.classList.toggle('is-offline', !state.connected);
    mqttCard.classList.toggle('is-connected', state.connected);
    mqttCard.classList.toggle('is-offline', !state.connected);

    $('leaps-kpi-broker').textContent = brokerLabel;
    $('leaps-kpi-tags').innerHTML = `${tagCount}<small>detected</small>`;
    $('leaps-kpi-network').textContent = `Network filter: ${netId}`;
    $('leaps-kpi-anchors').innerHTML = `${Object.keys(state.anchors).length}<small>anchors</small>`;
    $('leaps-kpi-packets').innerHTML = `${state.totalPackets}<small id="leaps-kpi-rate">${activeRate().toFixed(1)} Hz</small>`;
    $('leaps-buffer-count').textContent = String(state.rows.length);
    $('leaps-prov-topic').textContent = topic;

    const badge = $('leaps-stream-badge');
    if (state.paused) {
      badge.textContent = 'Paused';
      badge.className = 'badge neutral';
    } else if (state.connected) {
      badge.textContent = tagCount ? 'Live · MQTT' : 'Connected · idle';
      badge.className = 'badge connection is-connected';
    } else {
      badge.textContent = 'Disconnected';
      badge.className = 'badge connection is-stale';
    }

    const notice = $('leaps-notice-text');
    if (!state.available) {
      notice.innerHTML = '<strong>MQTT client unavailable.</strong> Install <code>paho-mqtt</code> (<code>pip install -r requirements.txt</code>) and restart LocusConnect.';
    } else if (state.connected) {
      notice.innerHTML = `<strong>LEAPS MQTT stream connected.</strong> Listening on <code>${escape(brokerLabel)}</code> · topic <code>${escape(topic)}</code>.`;
    } else {
      const err = state.error ? ` (${escape(state.error)})` : '';
      notice.innerHTML = `<strong>Waiting for LEAPS MQTT broker.</strong> Could not reach <code>${escape(brokerLabel)}</code>${err}. Start the LEAPS Docker stack or update broker settings.`;
    }
  }

  function updateFilterOptions() {
    const select = $('leaps-tag-filter');
    const current = select.value;
    const ids = Object.keys(state.tags).sort();
    const frag = document.createDocumentFragment();
    const allOpt = document.createElement('option');
    allOpt.value = 'ALL';
    allOpt.textContent = 'All tags';
    frag.appendChild(allOpt);
    for (const id of ids) {
      const opt = document.createElement('option');
      opt.value = id;
      opt.textContent = `${state.tags[id].label || id} (${id})`;
      frag.appendChild(opt);
    }
    select.replaceChildren(frag);
    select.value = ids.includes(current) ? current : 'ALL';
  }

  function paintSelectedDetail() {
    const detail = $('leaps-selected-detail');
    const firstKey = Object.keys(state.tags)[0];
    const tag = (state.selectedTag && state.tags[state.selectedTag]) || (firstKey ? state.tags[firstKey] : null);
    if (!tag) {
      detail.textContent = 'Awaiting live UWB tag coordinates from MQTT.';
      return;
    }
    const q = tag.quality ?? '—';
    const prefix = state.paused ? 'Paused · ' : '';
    detail.textContent = `${prefix}${tag.label || tag.node_id} (${tag.node_id}) · x ${Number(tag.x).toFixed(3)} m · y ${Number(tag.y).toFixed(3)} m · z ${Number(tag.z).toFixed(3)} m · quality ${q} · ${Number(tag.hz || 0).toFixed(1)} Hz`;
  }

  function ensureTagCard(tag) {
    let ref = cardRefs.get(tag.node_id);
    if (ref) return ref;

    const container = $('leaps-tag-cards');
    const empty = container.querySelector('.empty-events');
    if (empty) empty.remove();

    const color = colorForTag(tag.node_id);
    const article = document.createElement('article');
    article.className = 'leaps-tag-card';
    article.dataset.tagId = tag.node_id;
    article.innerHTML = `<div class="zone-title">
        <strong><span class="leaps-color-dot" style="background:${color.stroke}"></span><span data-f="label"></span> <span class="leaps-tag-badge">${escape(tag.node_id)}</span></strong>
        <span class="badge neutral" data-f="hz">0.0 Hz</span>
      </div>
      <div class="leaps-tag-coords">
        <div class="leaps-coord"><span>X (m)</span><strong data-f="x">—</strong></div>
        <div class="leaps-coord"><span>Y (m)</span><strong data-f="y">—</strong></div>
        <div class="leaps-coord"><span>Z (m)</span><strong data-f="z">—</strong></div>
      </div>
      <div class="zone-meter"><span data-f="meter" style="background:${color.stroke};width:0%"></span></div>
      <div class="leaps-tag-meta">
        <span data-f="net"></span>
        <span data-f="qual"></span>
        <span data-f="temp"></span>
        <span data-f="batt"></span>
        <span data-f="last"></span>
      </div>`;

    container.appendChild(article);
    ref = {
      root: article,
      label: article.querySelector('[data-f="label"]'),
      hz: article.querySelector('[data-f="hz"]'),
      x: article.querySelector('[data-f="x"]'),
      y: article.querySelector('[data-f="y"]'),
      z: article.querySelector('[data-f="z"]'),
      meter: article.querySelector('[data-f="meter"]'),
      net: article.querySelector('[data-f="net"]'),
      qual: article.querySelector('[data-f="qual"]'),
      temp: article.querySelector('[data-f="temp"]'),
      batt: article.querySelector('[data-f="batt"]'),
      last: article.querySelector('[data-f="last"]'),
    };
    cardRefs.set(tag.node_id, ref);
    return ref;
  }

  function updateTagCard(tagId) {
    const t = state.tags[tagId];
    if (!t) return;
    if (!state.selectedTag || !state.tags[state.selectedTag]) {
      state.selectedTag = tagId;
    }
    const ref = ensureTagCard(t);
    ref.root.classList.toggle('is-selected', tagId === state.selectedTag);
    const labelText = t.label || t.node_id;
    if (ref.label.textContent !== labelText) ref.label.textContent = labelText;
    ref.hz.textContent = `${Number(t.hz || 0).toFixed(1)} Hz`;
    ref.x.textContent = Number(t.x).toFixed(3);
    ref.y.textContent = Number(t.y).toFixed(3);
    ref.z.textContent = Number(t.z).toFixed(3);
    const qVal = Number.isFinite(Number(t.quality)) ? Math.max(0, Math.min(100, Number(t.quality))) : 0;
    ref.meter.style.width = `${qVal}%`;
    ref.net.textContent = `net: ${t.network_id || '—'}`;
    ref.qual.textContent = `quality: ${t.quality ?? '—'}`;
    ref.temp.textContent = `temp: ${t.temp != null ? t.temp + '°C' : '—'}`;
    ref.batt.textContent = `batt: ${t.batt != null ? t.batt + '%' : '—'}`;
    ref.last.textContent = `last: ${t.received_at || '—'}`;
  }

  function buildRowElement(p, showRaw, highlight) {
    const tr = document.createElement('tr');
    if (highlight) tr.className = 'leaps-row-new';
    const color = colorForTag(p.tag_id);

    const tdSeq = document.createElement('td');
    tdSeq.textContent = p.seq;
    const tdTime = document.createElement('td');
    tdTime.textContent = p.received_at;
    const tdTag = document.createElement('td');
    tdTag.innerHTML = `<span class="leaps-color-dot" style="background:${color.stroke}"></span>${escape(p.label)} <span style="color:#66788F">(${escape(p.tag_id)})</span>`;
    const tdX = document.createElement('td');
    tdX.textContent = Number(p.x).toFixed(4);
    const tdY = document.createElement('td');
    tdY.textContent = Number(p.y).toFixed(4);
    const tdZ = document.createElement('td');
    tdZ.textContent = Number(p.z).toFixed(4);
    const tdQ = document.createElement('td');
    tdQ.textContent = p.quality ?? '—';
    const tdHz = document.createElement('td');
    tdHz.textContent = Number(p.hz || 0).toFixed(1);

    tr.append(tdSeq, tdTime, tdTag, tdX, tdY, tdZ, tdQ, tdHz);
    if (showRaw) {
      const tdRaw = document.createElement('td');
      tdRaw.className = 'leaps-raw-cell';
      const rawJson = JSON.stringify(p.raw_payload);
      tdRaw.title = rawJson;
      tdRaw.textContent = rawJson;
      tr.appendChild(tdRaw);
    }
    return tr;
  }

  function updateRowCount() {
    const body = $('leaps-stream-body');
    const count = body.querySelector('.leaps-empty-row') ? 0 : body.rows.length;
    $('leaps-row-count').textContent = `${count} ${count === 1 ? 'row' : 'rows'}`;
  }

  function rebuildStreamTable() {
    const filter = $('leaps-tag-filter').value;
    const showRaw = $('leaps-show-raw').checked;
    $('leaps-raw-head').hidden = !showRaw;
    lastHighlightRow = null;

    const body = $('leaps-stream-body');
    const filtered = state.rows.filter(r => filter === 'ALL' || r.tag_id === filter);
    if (!filtered.length) {
      body.innerHTML = `<tr><td colspan="${showRaw ? 9 : 8}" class="leaps-empty-row">Waiting for live MQTT packets on leaps/+/node/uplink/location/+ …</td></tr>`;
      updateRowCount();
      return;
    }
    const frag = document.createDocumentFragment();
    for (let i = 0; i < filtered.length; i++) {
      frag.appendChild(buildRowElement(filtered[i], showRaw, false));
    }
    body.replaceChildren(frag);
    updateRowCount();
    if ($('leaps-auto-scroll').checked) {
      const wrap = $('leaps-table-wrap');
      wrap.scrollTop = wrap.scrollHeight;
    }
  }

  function appendPendingRows() {
    const filter = $('leaps-tag-filter').value;
    const showRaw = $('leaps-show-raw').checked;
    const body = $('leaps-stream-body');
    const items = pendingRows.splice(0, pendingRows.length);

    const frag = document.createDocumentFragment();
    let newest = null;
    for (let i = 0; i < items.length; i++) {
      const p = items[i];
      if (filter !== 'ALL' && p.tag_id !== filter) continue;
      const tr = buildRowElement(p, showRaw, i === items.length - 1);
      frag.appendChild(tr);
      newest = tr;
    }
    if (!newest) return;

    const emptyRow = body.querySelector('.leaps-empty-row');
    if (emptyRow) body.innerHTML = '';

    if (lastHighlightRow) lastHighlightRow.classList.remove('leaps-row-new');
    body.appendChild(frag);
    lastHighlightRow = newest;

    while (body.rows.length > MAX_ROWS) {
      body.deleteRow(0);
    }
    updateRowCount();

    if ($('leaps-auto-scroll').checked) {
      const wrap = $('leaps-table-wrap');
      wrap.scrollTop = wrap.scrollHeight;
    }
  }

  function computeTransform() {
    const anchorList = Object.values(state.anchors);
    const tagList = Object.values(state.tags);
    if (!anchorList.length && !tagList.length) return null;

    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const a of anchorList) {
      if (a.x < minX) minX = a.x; if (a.x > maxX) maxX = a.x;
      if (a.y < minY) minY = a.y; if (a.y > maxY) maxY = a.y;
    }
    for (const t of tagList) {
      if (t.x < minX) minX = t.x; if (t.x > maxX) maxX = t.x;
      if (t.y < minY) minY = t.y; if (t.y > maxY) maxY = t.y;
    }

    const padWorld = 1.4;
    // Expand bounds gently and snap to integer meters so static background stays cached!
    minX = Math.floor(minX - padWorld);
    maxX = Math.ceil(maxX + padWorld);
    minY = Math.floor(minY - padWorld);
    maxY = Math.ceil(maxY + padWorld);

    const spanX = Math.max(2, maxX - minX);
    const spanY = Math.max(2, maxY - minY);
    const margin = 46;
    const scale = Math.min((logicalW - margin * 2) / spanX, (logicalH - margin * 2) / spanY);
    const cx = (minX + maxX) / 2;
    const cy = (minY + maxY) / 2;
    const key = `${logicalW}x${logicalH}@${dpr}|${minX},${maxX},${minY},${maxY}|${anchorList.map(a => `${a.node_id}:${a.x},${a.y},${a.initiator}`).join(';')}`;
    return { minX, maxX, minY, maxY, spanX, scale, cx, cy, key };
  }

  function renderBackgroundLayer(tf) {
    bgCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    bgCtx.fillStyle = '#FFFFFF';
    bgCtx.fillRect(0, 0, logicalW, logicalH);

    if (!tf) {
      bgCtx.fillStyle = '#66788F';
      bgCtx.font = '14px Inter, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif';
      bgCtx.textAlign = 'center';
      bgCtx.fillText('Waiting for anchor or live UWB tag coordinates…', logicalW / 2, logicalH / 2);
      return;
    }

    const toScreenX = x => logicalW / 2 + (x - tf.cx) * tf.scale;
    const toScreenY = y => logicalH / 2 - (y - tf.cy) * tf.scale;

    // Grid
    const step = tf.spanX > 16 ? 2 : 1;
    bgCtx.strokeStyle = '#E6EDF5';
    bgCtx.lineWidth = 1;
    bgCtx.fillStyle = '#66788F';
    bgCtx.font = '11px Inter, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif';

    bgCtx.beginPath();
    for (let gx = tf.minX; gx <= tf.maxX; gx += step) {
      const sx = toScreenX(gx);
      if (sx < 36 || sx > logicalW - 16) continue;
      bgCtx.moveTo(sx, 20);
      bgCtx.lineTo(sx, logicalH - 28);
    }
    for (let gy = tf.minY; gy <= tf.maxY; gy += step) {
      const sy = toScreenY(gy);
      if (sy < 20 || sy > logicalH - 28) continue;
      bgCtx.moveTo(36, sy);
      bgCtx.lineTo(logicalW - 16, sy);
    }
    bgCtx.stroke();

    // Axis labels
    for (let gx = tf.minX; gx <= tf.maxX; gx += step) {
      const sx = toScreenX(gx);
      if (sx < 36 || sx > logicalW - 16) continue;
      bgCtx.textAlign = 'center';
      bgCtx.fillText(`${gx} m`, sx, logicalH - 10);
    }
    for (let gy = tf.minY; gy <= tf.maxY; gy += step) {
      const sy = toScreenY(gy);
      if (sy < 20 || sy > logicalH - 28) continue;
      bgCtx.textAlign = 'right';
      bgCtx.fillText(`${gy}`, 30, sy + 4);
    }

    // Origin axes
    const ox = toScreenX(0);
    const oy = toScreenY(0);
    bgCtx.strokeStyle = '#B8C6D6';
    bgCtx.lineWidth = 1.2;
    bgCtx.beginPath();
    if (ox >= 36 && ox <= logicalW - 16) { bgCtx.moveTo(ox, 20); bgCtx.lineTo(ox, logicalH - 28); }
    if (oy >= 20 && oy <= logicalH - 28) { bgCtx.moveTo(36, oy); bgCtx.lineTo(logicalW - 16, oy); }
    bgCtx.stroke();

    // Outer frame
    bgCtx.strokeStyle = '#A6B7CA';
    bgCtx.lineWidth = 1.5;
    bgCtx.strokeRect(36, 20, logicalW - 52, logicalH - 48);

    // Anchors
    bgCtx.font = '600 11px Inter, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif';
    bgCtx.textAlign = 'left';
    for (const a of Object.values(state.anchors)) {
      const sx = toScreenX(a.x);
      const sy = toScreenY(a.y);
      bgCtx.fillStyle = a.initiator ? '#D97706' : '#0E9488';
      bgCtx.strokeStyle = '#FFFFFF';
      bgCtx.lineWidth = 2;
      bgCtx.beginPath();
      bgCtx.moveTo(sx, sy - 9);
      bgCtx.lineTo(sx + 8, sy + 6);
      bgCtx.lineTo(sx - 8, sy + 6);
      bgCtx.closePath();
      bgCtx.fill();
      bgCtx.stroke();

      bgCtx.fillStyle = '#334F72';
      const label = `${a.label}${a.initiator ? ' ★' : ''} (${a.x.toFixed(1)}, ${a.y.toFixed(1)})`;
      bgCtx.fillText(label, sx + 11, sy + 4);
    }
  }

  function drawMap() {
    const tf = computeTransform();
    const key = tf ? tf.key : `empty:${logicalW}x${logicalH}@${dpr}`;
    if (dirtyBg || key !== mapBoundsKey) {
      dirtyBg = false;
      mapBoundsKey = key;
      cachedTransform = tf;
      renderBackgroundLayer(tf);
    }

    // Fast single-blit of cached static layer
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.drawImage(bgCanvas, 0, 0);
    if (!cachedTransform) return;

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const toScreenX = x => logicalW / 2 + (x - cachedTransform.cx) * cachedTransform.scale;
    const toScreenY = y => logicalH / 2 - (y - cachedTransform.cy) * cachedTransform.scale;

    ctx.font = '600 11px Inter, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif';
    ctx.textAlign = 'left';

    for (const [tid, t] of Object.entries(state.tags)) {
      const color = colorForTag(tid);
      const trail = state.trails[tid];
      if (trail && trail.length > 1) {
        const len = trail.length;
        ctx.lineWidth = 2.2;
        ctx.lineJoin = 'round';
        ctx.lineCap = 'round';
        for (let b = 0; b < TRAIL_BUCKETS; b++) {
          const start = Math.floor((b * (len - 1)) / TRAIL_BUCKETS);
          const end = Math.floor(((b + 1) * (len - 1)) / TRAIL_BUCKETS);
          if (end <= start) continue;
          const alpha = 0.14 + ((b + 1) / TRAIL_BUCKETS) * 0.56;
          ctx.strokeStyle = `rgba(${color.rgb},${alpha.toFixed(2)})`;
          ctx.beginPath();
          ctx.moveTo(toScreenX(trail[start].x), toScreenY(trail[start].y));
          for (let i = start + 1; i <= end; i++) {
            ctx.lineTo(toScreenX(trail[i].x), toScreenY(trail[i].y));
          }
          ctx.stroke();
        }
      }

      const sx = toScreenX(t.x);
      const sy = toScreenY(t.y);
      const selected = tid === state.selectedTag;

      ctx.fillStyle = selected ? color.active : color.soft;
      ctx.beginPath();
      ctx.arc(sx, sy, selected ? 18 : 14, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = color.stroke;
      ctx.strokeStyle = '#FFFFFF';
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      ctx.arc(sx, sy, 8, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();

      const text = `${t.label || tid} (${Number(t.x).toFixed(2)}, ${Number(t.y).toFixed(2)})`;
      const tw = ctx.measureText(text).width;
      const bx = sx + 12 + tw + 10 > logicalW - 12 ? sx - tw - 22 : sx + 12;
      const by = sy - 16 < 22 ? sy + 8 : sy - 16;

      ctx.fillStyle = 'rgba(255,255,255,0.92)';
      ctx.strokeStyle = selected ? color.stroke : '#CBD8E8';
      ctx.lineWidth = 1;
      ctx.beginPath();
      if (ctx.roundRect) {
        ctx.roundRect(bx, by, tw + 10, 20, 4);
      } else {
        ctx.rect(bx, by, tw + 10, 20);
      }
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = '#172B45';
      ctx.fillText(text, bx + 5, by + 13.5);
    }
  }

  function syncBrokerInputs() {
    $('leaps-cfg-host').value = state.broker.host || 'localhost';
    $('leaps-cfg-port').value = state.broker.port || 1883;
    $('leaps-cfg-net').value = state.broker.network_id || '+';
    if (state.broker.username !== undefined) $('leaps-cfg-user').value = state.broker.username;
  }

  function handleEvent(ev) {
    if (ev.type === 'snapshot') {
      state.available = ev.available !== false;
      state.connected = !!ev.connected;
      state.error = ev.error || null;
      if (ev.broker) {
        state.broker = { ...state.broker, ...ev.broker };
        syncBrokerInputs();
      }
      state.totalPackets = ev.total_packets || 0;
      state.tags = {};
      state.trails = {};
      cardRefs.clear();
      $('leaps-tag-cards').replaceChildren();
      state.anchors = {};
      for (const a of ev.anchors || []) {
        state.anchors[a.node_id] = a;
      }
      state.rows = (ev.history || []).slice(-MAX_ROWS);
      for (let i = 0; i < state.rows.length; i++) {
        const r = state.rows[i];
        pushTrail(r.tag_id, r.x, r.y);
      }
      for (const t of ev.tags || []) {
        state.tags[t.node_id] = t;
        if (!state.trails[t.node_id]) pushTrail(t.node_id, t.x, t.y);
        dirtyTags.add(t.node_id);
      }
      if (!Object.keys(state.tags).length) {
        $('leaps-tag-cards').innerHTML = '<div class="empty-events"><strong>No tags detected yet</strong><p>Waiting for packets on <code>leaps/+/node/uplink/location/+</code>.</p></div>';
      }
      dirtyStatus = true;
      dirtyFilter = true;
      dirtyDetail = true;
      dirtyTableFull = true;
      dirtyBg = true;
      dirtyMap = true;
      scheduleFrame();
      return;
    }

    if (ev.type === 'mqtt_status') {
      state.connected = !!ev.connected;
      state.error = ev.error || null;
      if (ev.host) state.broker.host = ev.host;
      if (ev.port) state.broker.port = ev.port;
      if (ev.network_id) state.broker.network_id = ev.network_id;
      dirtyStatus = true;
      scheduleFrame();
      return;
    }

    if (ev.type === 'anchor_update' && ev.anchor) {
      state.anchors[ev.anchor.node_id] = ev.anchor;
      dirtyStatus = true;
      dirtyBg = true;
      dirtyMap = true;
      scheduleFrame();
      return;
    }

    if (ev.type === 'tag_status' && ev.tag) {
      state.tags[ev.tag.node_id] = ev.tag;
      dirtyTags.add(ev.tag.node_id);
      dirtyDetail = true;
      scheduleFrame();
      return;
    }

    if (ev.type === 'tag_location' && ev.packet && ev.tag) {
      if (state.paused) return;
      const p = ev.packet;
      const t = ev.tag;
      state.totalPackets = p.seq;
      const isNew = !state.tags[t.node_id];
      state.tags[t.node_id] = t;
      pushTrail(t.node_id, p.x, p.y);
      state.rows.push(p);
      if (state.rows.length > MAX_ROWS) state.rows.shift();

      if (pendingRows.length < MAX_ROWS) pendingRows.push(p);
      else dirtyTableFull = true;

      dirtyStatus = true;
      if (isNew) dirtyFilter = true;
      dirtyTags.add(t.node_id);
      if (!state.selectedTag || state.selectedTag === t.node_id) dirtyDetail = true;
      dirtyMap = true;
      scheduleFrame();
    }
  }

  function connectStream() {
    if (state.sse) state.sse.close();
    const sse = new EventSource('/api/leaps/stream?limit=100');
    state.sse = sse;
    sse.onmessage = msg => {
      try {
        handleEvent(JSON.parse(msg.data));
      } catch (_) {
        // Ignore malformed messages
      }
    };
    sse.onerror = () => {
      if (state.connected) {
        state.connected = false;
        dirtyStatus = true;
        scheduleFrame();
      }
    };
  }

  // Single delegated click listener for all tag cards
  $('leaps-tag-cards').addEventListener('click', event => {
    const card = event.target.closest('.leaps-tag-card');
    if (!card) return;
    const prev = state.selectedTag;
    state.selectedTag = card.dataset.tagId;
    if (prev && cardRefs.has(prev)) cardRefs.get(prev).root.classList.remove('is-selected');
    card.classList.add('is-selected');
    dirtyDetail = true;
    dirtyMap = true;
    scheduleFrame();
  });

  $('leaps-pause-btn').addEventListener('click', () => {
    state.paused = !state.paused;
    const btn = $('leaps-pause-btn');
    btn.textContent = state.paused ? 'Resume stream' : 'Pause stream';
    btn.classList.toggle('is-paused', state.paused);
    btn.classList.toggle('primary', !state.paused);
    dirtyStatus = true;
    dirtyDetail = true;
    scheduleFrame();
  });

  $('leaps-clear-btn').addEventListener('click', async () => {
    state.rows = [];
    pendingRows.length = 0;
    for (const k of Object.keys(state.trails)) state.trails[k] = [];
    dirtyStatus = true;
    dirtyTableFull = true;
    dirtyMap = true;
    scheduleFrame();
    try { await fetch('/api/leaps/clear', { method: 'POST' }); } catch (_) {}
  });

  $('leaps-copy-btn').addEventListener('click', async () => {
    const btn = $('leaps-copy-btn');
    const old = btn.textContent;
    try {
      await navigator.clipboard.writeText(JSON.stringify(state.tags, null, 2));
      btn.textContent = 'Copied!';
    } catch (_) {
      btn.textContent = 'Copy failed';
    }
    setTimeout(() => { btn.textContent = old; }, 1200);
  });

  $('leaps-tag-filter').addEventListener('change', () => {
    dirtyTableFull = true;
    scheduleFrame();
  });
  $('leaps-show-raw').addEventListener('change', () => {
    dirtyTableFull = true;
    scheduleFrame();
  });

  $('leaps-broker-form').addEventListener('submit', async event => {
    event.preventDefault();
    const feedback = $('leaps-cfg-feedback');
    const payload = {
      host: $('leaps-cfg-host').value.trim(),
      port: Number($('leaps-cfg-port').value),
      username: $('leaps-cfg-user').value,
      password: $('leaps-cfg-pass').value,
      network_id: $('leaps-cfg-net').value.trim() || '+',
    };
    feedback.classList.remove('is-error');
    feedback.textContent = 'Reconnecting…';
    try {
      const res = await fetch('/api/leaps/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const next = await res.json();
      handleEvent({ type: 'snapshot', ...next });
      feedback.textContent = 'Settings applied. Waiting for MQTT handshake…';
    } catch (err) {
      feedback.classList.add('is-error');
      feedback.textContent = `Could not apply settings: ${err.message}`;
    }
  });

  if (typeof ResizeObserver !== 'undefined' && canvas.parentElement) {
    new ResizeObserver(() => {
      if (isViewVisible()) resizeCanvas();
    }).observe(canvas.parentElement);
  }

  function onVisibilityOrRoute() {
    if (isViewVisible()) {
      resizeCanvas();
      for (const tid of Object.keys(state.tags)) dirtyTags.add(tid);
      dirtyStatus = true;
      dirtyFilter = true;
      dirtyDetail = true;
      dirtyTableFull = true;
      dirtyMap = true;
      scheduleFrame();
    }
  }

  window.addEventListener('hashchange', onVisibilityOrRoute);
  document.addEventListener('visibilitychange', onVisibilityOrRoute);

  resizeCanvas();
  connectStream();
})();
