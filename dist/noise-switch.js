// One "UWB noise On/Off" switch, worded and styled the same on every page that shows simulated UWB positions.
// LocusNoise.create({id, on, enabled, reason, onChange}) -> {el, set(on), setEnabled(enabled, reason)}.
// A click calls onChange(on); if that resolves false (the server refused) the switch returns to its previous state.
(() => {
  'use strict';
  const ENABLED_TITLE = 'On: simulated UWB error (jitter, blocked links, dropouts, delay). Off: exact positions.';

  function create(opts) {
    const el = document.createElement('div');
    el.className = 'noise-switch';
    el.id = opts.id;
    el.setAttribute('role', 'group');
    el.setAttribute('aria-label', 'UWB noise');
    el.innerHTML = '<span class="noise-switch-label">UWB noise</span>' +
      '<button type="button" data-noise="on" aria-pressed="false">On</button>' +
      '<button type="button" data-noise="off" aria-pressed="false">Off</button>';
    const buttons = [...el.querySelectorAll('[data-noise]')];
    let current = !!opts.on, enabled = true;

    // A disabled switch shows neither button pressed: there is no UWB track, so neither On nor Off is in effect.
    function paint() {
      buttons.forEach(b => b.setAttribute('aria-pressed', String(enabled && (b.dataset.noise === 'on') === current)));
    }
    function set(on) { current = !!on; paint(); }
    function setEnabled(value, reason) {
      enabled = !!value;
      buttons.forEach(b => { b.disabled = !enabled; });
      paint();
      if (enabled) { el.removeAttribute('aria-disabled'); el.title = ENABLED_TITLE; }
      else { el.setAttribute('aria-disabled', 'true'); el.title = reason || 'Not available here.'; }
    }
    el.addEventListener('click', async e => {
      const b = e.target.closest('[data-noise]');
      if (!b || !enabled) return;
      const on = b.dataset.noise === 'on';
      if (on === current) return;
      const before = current;
      set(on);
      let ok = false;
      try { ok = (await opts.onChange(on)) !== false; } catch (_) { ok = false; }
      if (!ok) set(before);
    });
    set(opts.on);
    setEnabled(opts.enabled !== false, opts.reason);
    return { el, set, setEnabled };
  }

  window.LocusNoise = { create, ENABLED_TITLE };
})();
