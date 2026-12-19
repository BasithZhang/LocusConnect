// Experiments & Results: per-scenario results of the Live Monitor rooms (GET /api/scenario-results) and the controlled
// validation of the JuPedSim runs (GET /api/validation). Rule: a 1 m x 1 m cell is congested at >= 5 people. Read-only.
(() => {
  'use strict';
  const page = document.getElementById('page-experiments');
  if (!page) return;
  const esc = t => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
  const pct = v => v === null || v === undefined ? '—' : (v * 100).toFixed(1) + ' %';
  const cells = list => list.length ? list.map(c => '(' + c.replace(',', ', ') + ')').join(' ') : 'none';
  const box = document.createElement('section');
  box.className = 'panel scenario-results';
  box.setAttribute('aria-labelledby', 'scenario-results-title');
  box.innerHTML = '<div class="panel-header"><div><h2 id="scenario-results-title">Scenario results · Live Monitor rooms</h2>' +
    '<p>Every room × positions × movement, per frame: does some 1 m² cell hold ≥ 5 people, from the positions the fog node received vs from the exact simulated positions.</p></div>' +
    '<span class="badge neutral" id="scenario-results-badge">Loading…</span></div>' +
    '<div class="scenario-results-summary" id="scenario-results-summary"></div>' +
    '<div class="scenario-results-scroll"><table class="scenario-results-table"><thead><tr><th>Room</th><th>Positions</th><th>Movement</th>' +
    '<th title="fullest 1 m² cell over the run: exact positions / positions the fog node received">Fullest cell (true / fog)</th><th>Accuracy</th><th>Recall</th><th>False alerts</th>' +
    '<th title="mean |people counted − true people| per occupied 1 m² cell">Count error</th>' +
    '<th title="tag readings that had not arrived (UWB blocked or late)">Missing readings</th><th>Truly congested cells → alerted</th></tr></thead>' +
    '<tbody id="scenario-results-body"></tbody></table></div>' +
    '<p class="scenario-results-note">Accuracy = frames classified the same as the exact positions (congested = some 1 m² cell holds ≥ 5 people). Recall = congested frames the fog node also flagged. ' +
    'Scripted runs feed exact positions, so they test the fog logic itself; JuPedSim runs add the UWB model (noise, walls, bodies, delay). Both rooms use the same 1 m grid and the same threshold of 5. ' +
    'Alert timing is measured by the controlled evaluation above.</p>';
  page.append(box);

  // No table to show: say why and what to do next, in place of the empty table
  function noResults(badge, text) {
    document.getElementById('scenario-results-badge').textContent = badge;
    box.querySelectorAll('.scenario-results-scroll, .scenario-results-note').forEach(e => e.remove());
    const note = document.createElement('p');
    note.className = 'results-empty';
    note.setAttribute('role', 'status');
    note.textContent = text;
    document.getElementById('scenario-results-summary').replaceWith(note);
  }
  async function load() {
    try {
      // every JuPedSim row is computed from data/jupedsim: without it the server cannot build the table
      const st = await LocusParts.dataStatus();
      if (st && st.jupedsim_replays === 0) {
        noResults('Needs data/jupedsim', 'This table needs data/jupedsim, which was not found: its JuPedSim rows are computed from those runs. ' +
          'Put the group\'s data/ folder in the repo root (see README, Data), then reload this page.');
        return;
      }
      const res = await fetch('/api/scenario-results');
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const rows = await res.json();
      document.getElementById('scenario-results-body').innerHTML = rows.map(r => {
        const ok = r.missed_cells.length === 0 && r.false_alert_cells.length === 0;
        return '<tr><td>' + esc(r.room) + '</td><td>' + esc(r.positions) + '</td><td><strong>' + esc(r.movement) + '</strong></td><td>' +
          r.peak_true_cell + ' / ' + r.peak_fog_cell + ' people</td><td>' + pct(r.accuracy) + '</td><td>' + pct(r.recall) + '</td><td>' + pct(r.false_alert_rate) +
          '</td><td>' + r.count_mae.toFixed(2) + '</td><td>' + r.missing_readings + '</td><td class="' + (ok ? 'res-ok' : 'res-bad') + '">' + (ok ? '✓ ' : '✗ ') +
          esc(cells(r.congested_cells)) + ' → ' + esc(cells(r.alerted_cells)) + '</td></tr>';
      }).join('');
      const scripted = rows.filter(r => r.positions.startsWith('Scripted')), jps = rows.filter(r => !r.positions.startsWith('Scripted'));
      const okOf = list => list.every(r => !r.missed_cells.length && !r.false_alert_cells.length);
      document.getElementById('scenario-results-badge').textContent = rows.length + ' scenarios · measured';
      document.getElementById('scenario-results-summary').innerHTML =
        '<span><strong>' + rows.length + '</strong> scenarios</span>' +
        '<span><strong>' + (okOf(scripted) ? 'all' : 'not all') + '</strong> scripted congested cells alerted, no false alerts</span>' +
        '<span><strong>' + jps.filter(r => r.alerted_cells.length).length + ' / ' + jps.filter(r => r.congested_cells.length).length + '</strong> congested JuPedSim + UWB runs alerted</span>';
    } catch (e) {
      noResults('Unavailable', 'Could not load the scenario results (' + (e && e.message ? e.message : 'no answer') + '). Check that the server is running, then reload this page.');
    }
  }
  load();

  // Controlled validation of the JuPedSim runs: the fog node fed true positions vs fed the UWB model
  const val = document.createElement('section');
  val.className = 'panel scenario-results';
  val.setAttribute('aria-labelledby', 'validation-title');
  val.innerHTML = '<div class="panel-header"><div><h2 id="validation-title">Controlled validation · JuPedSim runs</h2>' +
    '<p>Every JuPedSim run of the Live Monitor rooms (open lab and corridor room, 5 / 10 / 15 / 20 people) fed through the fog node twice: with the true positions and with the UWB model. Reference: the true positions.</p></div>' +
    '<span class="badge neutral" id="validation-badge">Loading…</span></div>' +
    '<div class="validation-cards" id="validation-cards"></div>' +
    '<div class="scenario-results-scroll"><table class="scenario-results-table"><thead><tr><th>Fog input</th><th>Room</th><th>Movement</th><th>People</th><th>Fullest cell (true / fog)</th><th>Accuracy</th>' +
    '<th>Congested / normal frames</th><th>Crossings alerted ≤ 2 s</th><th>Alert delay</th><th>False alerts</th><th>Processing (max)</th></tr></thead>' +
    '<tbody id="validation-body"></tbody></table></div>' +
    '<p class="scenario-results-note">Crossing = a 1 m² cell truly reaches 5 people; it passes when the fog node raises an alert for that same cell within 2 s of simulated time. ' +
    'Alert delay is in simulated time (0.5 s = one UWB frame). False alerts = alerts with no true crossing of that cell within 2 s. ' +
    'Processing = backend time per frame on this machine; browser render latency is measured by the controlled evaluation above.</p>' +
    '<p class="validation-findings" id="validation-findings"></p>' +
    '<h3 class="cell-size-title">Grid cell size · same runs, alert at 5 people per cell</h3>' +
    '<div class="scenario-results-scroll"><table class="scenario-results-table"><thead><tr><th>Cell</th><th>Alert at</th><th>Fog input</th><th>Accuracy</th><th>Recall</th>' +
    '<th>Congested frames</th><th>Crossings alerted ≤ 2 s</th><th>False alerts</th></tr></thead><tbody id="cell-size-body"></tbody></table></div>' +
    '<p class="scenario-results-note">Every JuPedSim run of the Live Monitor rooms (all crowd sizes) counted on each grid. A cell alerts at 5 people at every size (= 20 / 5 / 2.2 / 1.25 persons/m² for 0.5 / 1 / 1.5 / 2 m cells). ' +
    'Small cells need a very dense group and UWB noise (≈ 0.5 m) scatters people across cell borders; large cells absorb the noise but alert at a lower density. Change the cell size on the Live Monitor or the Venue page.</p>';
  page.append(val);
  const sec = v => v === null || v === undefined ? '—' : v.toFixed(1) + ' s';
  (async () => {
    try {
      const st = await LocusParts.dataStatus();
      if (st && st.jupedsim_replays === 0) {
        document.getElementById('validation-badge').textContent = 'Needs data/jupedsim';
        val.querySelectorAll('.scenario-results-scroll, .scenario-results-note, .validation-findings, .cell-size-title').forEach(e => e.remove());
        const none = document.createElement('p');
        none.className = 'data-needed';
        none.setAttribute('role', 'status');
        none.textContent = 'This panel needs data/jupedsim, which was not found. Put the group\'s data/ folder in the repo root (see README, Data), then reload this page.';
        document.getElementById('validation-cards').replaceWith(none);
        return;
      }
      const v = await (await fetch('/api/validation')).json();
      document.getElementById('validation-cards').innerHTML = Object.entries(v.summary).map(([k, s]) =>
        '<div class="validation-card"><h3>' + esc(k) + '</h3>' +
        '<p><strong>' + pct(s.accuracy) + '</strong> classification (' + s.frames.toLocaleString() + ' frames: ' + s.congested_frames.toLocaleString() + ' congested, ' + s.normal_frames.toLocaleString() + ' normal) ' + (s.classification_target_met ? '✓ ≥ 90 %' : '✗ < 90 %') + '</p>' +
        '<p><strong>' + s.detected_within_2s + ' / ' + s.crossings + '</strong> crossings alerted within 2 s ' + (s.alert_target_met ? '✓' : '✗') + ' · recall ' + pct(s.recall) + ' · false-alert rate ' + pct(s.false_alert_rate) + ' · ' + s.false_alerts + ' false alerts · fullest cell seen: ' + s.peak_fog_cell + ' people</p></div>').join('');
      document.getElementById('validation-body').innerHTML = v.runs.map(r =>
        '<tr><td><strong>' + esc(r.input) + '</strong></td><td>' + esc(r.room) + '</td><td>' + esc(r.movement) + '</td><td>' + r.people + '</td><td>' + r.peak_true_cell + ' / ' + r.peak_fog_cell +
        '</td><td>' + pct(r.accuracy) + '</td><td>' + r.congested_frames + ' / ' + r.normal_frames + '</td><td class="' + (r.missed_crossings ? 'res-bad' : 'res-ok') + '">' +
        (r.crossings ? r.detected_within_2s + ' / ' + r.crossings : 'none (normal run)') + '</td><td>' + (r.detected_within_2s ? sec(r.mean_delay_s) + ' (max ' + sec(r.max_delay_s) + ')' : '—') +
        '</td><td>' + r.false_alerts + '</td><td>' + r.processing_max_ms.toFixed(2) + ' ms</td></tr>').join('');
      document.getElementById('cell-size-body').innerHTML = (v.cell_sizes || []).map(r =>
        '<tr><td><strong>' + r.cell_m + ' × ' + r.cell_m + ' m</strong></td><td>' + r.threshold + ' people</td><td>' + esc(r.input) + '</td><td>' + pct(r.accuracy) + '</td><td>' + pct(r.recall) +
        '</td><td>' + r.congested_frames.toLocaleString() + ' / ' + r.frames.toLocaleString() + '</td><td class="' + (r.crossings && r.detected_within_2s < r.crossings ? 'res-bad' : 'res-ok') + '">' +
        (r.crossings ? r.detected_within_2s + ' / ' + r.crossings : 'none reached') + '</td><td>' + r.false_alerts + '</td></tr>').join('');
      const ok = Object.values(v.summary).every(s => s.classification_target_met && s.alert_target_met);
      document.getElementById('validation-badge').textContent = ok ? 'Targets met · measured' : 'Measured · target missed';
      const t = v.summary['True positions'], u = v.summary['UWB model'];
      document.getElementById('validation-findings').innerHTML =
        '<strong>Findings.</strong> Fed the true positions, the fog node reproduces the reference exactly (' + pct(t.accuracy) + ', ' + t.detected_within_2s + ' / ' + t.crossings + ' crossings, ' + t.false_alerts + ' false alerts), so its cell counting and alert logic is correct. ' +
        'Fed the UWB model it reaches ' + pct(u.accuracy) + ' classification, recall ' + pct(u.recall) + ' and ' + u.detected_within_2s + ' / ' + u.crossings + ' crossings within 2 s: ' +
        'the lab UWB model places a tag about 0.5 m (median) from the person, which is half a cell, so 5 people standing in one 1 m² cell are reported spread over 2–4 neighbouring cells and the count rarely reaches 5 in any single cell. ' +
        'The alerts it does raise (' + u.false_alerts + ' unmatched) come during real crowding, but in a neighbouring cell or after the matching window. ' +
        '<strong>Limitation:</strong> a 1 m cell is finer than this UWB accuracy. Ways to close the gap for the final: count over a 2 × 2 m window (alert at 20 people), smooth each tag over a few frames before counting, or add anchors to reduce the error.';
    } catch (_) { document.getElementById('validation-badge').textContent = 'Unavailable'; }
  })();
})();
