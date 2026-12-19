/* The three parts (Live demo, Venue replay, Research lab), hash routing and the shared "data folder not found" panel. */
(() => {
  const PARTS = [
    { id: 'demo', name: 'Live demo', pages: ['demo', 'exhibitor', 'attendee', 'staff'],
      purpose: 'Run the event as the organizer, an exhibitor, a visitor and security staff, live and with reports after the event.',
      needs: 'nothing; the simulated crowd uses JuPedSim (requirements-sim.txt), real tags use the Phone page on the same Wi-Fi' },
    { id: 'venue', name: 'Venue replay', pages: ['venue', 'insights', 'operations', 'companion', 'portal'],
      purpose: 'Replay recorded venue crowds: density, insights for organizers and booths, a visitor app.',
      needs: 'the data/ folder (venue recordings, not in git)' },
    { id: 'lab', name: 'Research lab', pages: ['live', 'experiments', 'density', 'configuration'],
      purpose: 'Test the fog node\'s crowd counting with controlled runs and measured accuracy.',
      needs: 'nothing for scripted runs; JuPedSim replays need data/jupedsim' }
  ];
  const ALIASES = { architecture: 'configuration' };
  const partOf = page => (PARTS.find(p => p.pages.includes(page)) || PARTS[0]).id;
  function resolve(hash) {
    const raw = String(hash || '').replace(/^#/, '').split('?')[0];
    const page = ALIASES[raw] || raw;
    const known = PARTS.some(p => p.pages.includes(page));
    return known ? { page, part: partOf(page) } : { page: 'demo', part: 'demo' };
  }

  let statusPromise = null;
  function dataStatus() {
    if (!statusPromise) statusPromise = fetch('/api/data-status').then(r => (r.ok ? r.json() : null)).catch(() => null);
    return statusPromise;
  }

  const HOW = 'The data/ folder is not in git. Put the group\'s data/ folder in the repo root next to backend/ (or generate it with venue-sim, see README, "Data"), then reload this page.';
  function panelOf(pageEl) {
    let panel = pageEl.querySelector(':scope > .data-missing');
    if (!panel) {
      panel = document.createElement('div');
      panel.className = 'data-missing';
      panel.setAttribute('role', 'status');
      const heading = pageEl.querySelector(':scope > .page-heading');
      if (heading) heading.after(panel); else pageEl.prepend(panel);
    }
    return panel;
  }
  function hideDataMissing(pageEl) { const p = pageEl.querySelector(':scope > .data-missing'); if (p) p.remove(); }
  function showDataMissing(pageEl, what, status) {
    const present = !status || status.present !== false;
    const panel = panelOf(pageEl);
    panel.innerHTML = '';
    const h = document.createElement('strong');
    h.textContent = present ? 'No ' + what + ' in data/ yet' : 'Data folder not found';
    const p = document.createElement('p');
    p.textContent = HOW;
    panel.append(h, p);
  }
  // Show the panel when data/ lacks `key` (a count in /api/data-status), else remove it.
  async function needData(pageEl, key, what) {
    if (!pageEl) return;
    const status = await dataStatus();
    if (status && !status[key]) showDataMissing(pageEl, what, status); else hideDataMissing(pageEl);
  }

  window.LocusParts = { PARTS, partOf, resolve, dataStatus, showDataMissing, hideDataMissing, needData };
})();
