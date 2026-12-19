// Configuration page: the system architecture (midterm prototype as built, and the planned deployment).
(() => {
  'use strict';
  const page = document.getElementById('page-configuration');
  if (!page) return;
  const box = document.createElement('section');
  box.className = 'panel architecture-panel';
  box.setAttribute('aria-labelledby', 'architecture-title');
  const fig = (src, title, text) => '<figure><figcaption><strong>' + title + '</strong> ' + text + '</figcaption>' +
    '<a href="' + src + '" target="_blank" rel="noopener" title="Open full size"><img src="' + src + '" alt="' + title + '" loading="lazy"></a></figure>';
  box.innerHTML = '<div class="panel-header"><div><h2 id="architecture-title">System architecture</h2>' +
    '<p>Click a diagram to open it full size.</p></div></div><div class="architecture-figs">' +
    fig('img/architecture.png', 'Midterm prototype (built).', 'Simulated UWB positions (venue-sim: JuPedSim + UWB model) → one local fog node (this backend) → this dashboard.') +
    fig('img/planned_architecture.png', 'Planned deployment.', 'N UWB anchors per area → one fog node per area (positions stay local) → optional cloud with anonymous zone totals only.') +
    '</div>';
  page.append(box);

  // Threshold form: the people each cell size needs at the typed threshold (people_needed in backend/model.py),
  // the Live Monitor's current cell size marked "now". Reads app.js's snapshots ('locus:state'); changes nothing.
  const input = document.getElementById('threshold-input');
  const grid = document.getElementById('threshold-need');
  const caption = document.getElementById('threshold-need-caption');
  if (!input || !grid || !caption) return;
  const need = (t, m) => Math.max(1, Math.ceil(t * m * m - 1e-9));
  const fmt = v => String(Math.round(v * 100) / 100);
  const same = (a, b) => Math.abs(a - b) < 1e-9;
  let cellM = null, lastKey = '';                 // unknown until the first snapshot
  function paint() {
    const raw = input.value.trim(), t = Number(raw);
    const thr = raw === '' ? 5 : Number.isInteger(t) && t >= 2 && t <= 20 ? t : null;   // empty: the default until the backend answers
    const key = thr + '|' + cellM;
    if (key === lastKey) return;
    lastKey = key;
    const sizes = [0.5, 1, 1.5, 2];
    if (cellM !== null && !sizes.some(m => same(m, cellM))) sizes.push(cellM);
    sizes.sort((a, b) => a - b);
    caption.textContent = thr === null ? 'Enter a whole number from 2 to 20 to see the people each cell needs.' : 'At ' + thr + ' persons/m², a cell needs:';
    grid.innerHTML = sizes.map(m => {
      const now = cellM !== null && same(m, cellM), n = thr === null ? null : need(thr, m);
      return '<div' + (now ? ' class="is-now"' : '') + '><dt>' + fmt(m) + ' m cell' +
        (now ? ' <span class="need-now" title="The Live Monitor counts people in cells of this size now.">now</span>' : '') + '</dt>' +
        '<dd>' + (n === null ? '—' : n + ' <small>' + (n === 1 ? 'person' : 'people') + '</small>') + '</dd></div>';
    }).join('');
  }
  input.addEventListener('input', paint);
  // app.js fills the input after it announces a snapshot, so paint once it has
  window.addEventListener('locus:state', e => {
    const m = e.detail && e.detail.cell_m;
    if (Number.isFinite(m) && m > 0) cellM = m;
    queueMicrotask(paint);
  });
  paint();
})();
