// Test tags (no UWB hardware): the browser owns a "true" position per tag and posts noisy samples of it to the
// general input every 0.2 s as {source: "test", kind: "actual"}. Shared by the monitor (demo.js: Add test tag) and the
// phone (phone.js: Move me), so one page never sends the same tag twice. The fog node stays the only judge of presence.
(() => {
  'use strict';
  if (window.LocusTestTag) return;
  const SIGMA = 0.10;             // metres per axis while the hub's Noise switch is on
  let noisy = true;               // the hub's `noise` flag (monitor toolbar); off -> exact positions
  const EVERY_MS = 200;           // a position counts for 1 s, so 5 Hz keeps the tag fresh
  const ENDPOINT = '/api/positions/ingest';
  const TEST_RE = /^TEST(\d+)$/;

  function gauss() {              // Box-Muller
    const a = 1 - Math.random(), b = Math.random();
    return Math.sqrt(-2 * Math.log(a)) * Math.cos(2 * Math.PI * b);
  }
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const round3 = v => Math.round(v * 1000) / 1000;

  const entries = new Map();      // tag -> {x, y, owners: Set}
  const errorFns = new Set(), changeFns = new Set();
  let timer = null, paused = false, room = { w: 9, d: 7 }, failing = false;

  function changed() { for (const fn of changeFns) { try { fn(); } catch (e) { console.error(e); } } }
  function setRoom(w, d) { if (w > 0 && d > 0) room = { w, d }; }
  const place = (x, y) => [clamp(x, 0.05, room.w - 0.05), clamp(y, 0.05, room.d - 0.05)];

  function build() {
    const positions = [];
    for (const [tag, e] of entries) {
      positions.push({ tag, x: round3(e.x + (noisy ? SIGMA : 0) * gauss()), y: round3(e.y + (noisy ? SIGMA : 0) * gauss()) });
    }
    return positions.length ? { source: 'test', kind: 'actual', positions } : null;
  }
  async function flush() {
    if (paused || document.hidden) return;
    const msg = build();
    if (!msg) return;
    try {
      const r = await fetch(ENDPOINT, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(msg), keepalive: true });
      if (!r.ok && !failing) { failing = true; for (const fn of errorFns) fn('The fog node rejected the test position (' + r.status + ').'); }
      else if (r.ok) failing = false;
    } catch (_) {
      if (!failing) { failing = true; for (const fn of errorFns) fn('Could not reach the fog node to send the test position.'); }
    }
  }
  function ensureTimer() {
    if (entries.size && !timer) timer = setInterval(flush, EVERY_MS);
    else if (!entries.size && timer) { clearInterval(timer); timer = null; }
  }

  const api = {
    SIGMA, EVERY_MS, gauss, setRoom, place,
    /** Follow the hub's Noise switch: `false` sends exact positions (sigma 0). */
    setNoise(on) { noisy = on !== false; },
    /** The next free TEST number among the given tag names and the tags this page already sends. */
    nextName(tagNames) {
      let n = 0;
      for (const t of [...tagNames, ...entries.keys()]) { const m = TEST_RE.exec(String(t)); if (m) n = Math.max(n, Number(m[1])); }
      return 'TEST' + (n + 1);
    },
    isTestName: tag => TEST_RE.test(String(tag)),
    /** Start or move a tag; `owner` ('monitor' or 'phone') says who asked, so the other can leave it alone. */
    set(tag, x, y, owner) {
      const [px, py] = place(x, y);
      const e = entries.get(tag) || { x: px, y: py, owners: new Set() };
      e.x = px; e.y = py;
      if (owner) e.owners.add(owner);
      const isNew = !entries.has(tag);
      entries.set(tag, e);
      ensureTimer();
      if (isNew) { flush(); changed(); }
      return [px, py];
    },
    get: tag => { const e = entries.get(tag); return e ? [e.x, e.y] : null; },
    has: tag => entries.has(tag),
    ownedBy(owner) { return [...entries].filter(([, e]) => e.owners.has(owner)).map(([t]) => t); },
    /** `owner` stops needing the tag; it stops sending once nobody does. */
    release(tag, owner) {
      const e = entries.get(tag);
      if (!e) return;
      e.owners.delete(owner);
      if (!e.owners.size) { entries.delete(tag); ensureTimer(); }
      changed();
    },
    releaseAll(owner) { for (const t of this.ownedBy(owner)) this.release(t, owner); },
    /** Send once now (e.g. before asking the hub to follow the new tag). */
    flush,
    pause() { paused = true; },
    resume() { paused = false; },
    onError(fn) { errorFns.add(fn); return () => errorFns.delete(fn); },
    onChange(fn) { changeFns.add(fn); return () => changeFns.delete(fn); },
  };
  window.LocusTestTag = api;
  // leaving the page ends every test tag (a hidden page sends nothing: flush() skips while document.hidden)
  window.addEventListener('pagehide', () => { entries.clear(); ensureTimer(); });
})();
