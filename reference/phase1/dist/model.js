/* Phase 1 only: browser-side demo data. Replace with fog-node output in Phase 2. */
(function (root) {
  'use strict';
  const IDS = ['tag_01', 'tag_02', 'tag_03', 'tag_04', 'tag_05'];
  const ZONES = [
    { id: 'A', minX: 0, maxX: 4, area: 24, width: 4 },
    { id: 'B', minX: 4, maxX: 10, area: 36, width: 6 },
    { id: 'C', minX: 10, maxX: 12, area: 12, width: 2 }
  ];
  const SCENARIOS = {
    dispersed: { label: 'Dispersed', detail: 'Participants move within their initial zones.', counts: 'A 2 · B 2 · C 1', focus: 'No zone exceeded at the reference keyframe.' },
    convergence: { label: 'Convergence', detail: 'One participant moves into Zone A as another leaves Zone C.', counts: 'A 3 · B 2 · C 0', focus: 'Zone A exceeds the default threshold at the reference keyframe.' },
    narrow: { label: 'Narrow Passage', detail: 'Three participants gather in the narrow Zone C, then return.', counts: 'A 1 · B 1 · C 3', focus: 'Zone C exceeds the default threshold at the reference keyframe.' }
  };
  const START = [[1.3, 2.1], [2.8, 4.1], [5.6, 1.8], [8.0, 4.2], [11.1, 2.8]];
  const TARGETS = {
    dispersed: START,
    convergence: [[1.4, 2.2], [2.7, 4.2], [3.2, 1.5], [6.4, 3.3], [8.7, 4.6]],
    narrow: [[2.0, 2.6], [7.4, 4.4], [10.45, 1.4], [11.3, 4.2], [10.9, 2.8]]
  };
  function zoneAt(x, y) {
    if (typeof x !== 'number' || typeof y !== 'number' || !Number.isFinite(x) || !Number.isFinite(y)) return 'invalid';
    if (x < 0 || x >= 12 || y < 0 || y >= 6) return 'outside';
    return x < 4 ? 'A' : x < 10 ? 'B' : 'C';
  }
  function analyze(tags, threshold) {
    if (!Number.isFinite(threshold) || threshold < 0) throw new Error('Threshold must be a non-negative number.');
    if (tags.length !== 5 || new Set(tags.map(t => t.id)).size !== 5 || tags.some(t => !IDS.includes(t.id))) {
      throw new Error('A normal demo frame requires exactly five distinct expected tag IDs.');
    }
    const points = tags.map(t => ({ ...t, zone: zoneAt(t.x, t.y) }));
    const zones = ZONES.map(z => {
      const occupancy = points.filter(t => t.zone === z.id).length;
      const density = occupancy / z.area;
      return { ...z, occupancy, density, threshold, exceeded: density > threshold };
    });
    return {
      tags: points, zones,
      outside: points.filter(t => t.zone === 'outside').length,
      invalid: points.filter(t => t.zone === 'invalid').length,
      peak: Math.max(...zones.map(z => z.density)),
      exceeded: zones.filter(z => z.exceeded).length
    };
  }
  function smooth(x) { return x * x * (3 - 2 * x); }
  function weight(t) {
    if (t < 6) return 0;
    if (t < 18) return smooth((t - 6) / 12);
    if (t <= 28) return 1;
    if (t < 42) return 1 - smooth((t - 28) / 14);
    return 0;
  }
  function positions(scenario, elapsed, seed = 9) {
    if (!SCENARIOS[scenario]) throw new Error('Unknown scenario.');
    const t = ((elapsed % 48) + 48) % 48;
    const w = scenario === 'dispersed' ? 0 : weight(t);
    return IDS.map((id, i) => {
      const phase = (i + 1) * (seed + 1) * 0.37;
      const dx = 0.11 * (Math.sin(t * Math.PI / 24 + phase) - Math.sin(phase));
      const dy = 0.14 * (Math.cos(t * Math.PI / 24 + phase) - Math.cos(phase));
      return { id, x: START[i][0] + w * (TARGETS[scenario][i][0] - START[i][0]) + dx,
        y: START[i][1] + w * (TARGETS[scenario][i][1] - START[i][1]) + dy };
    });
  }
  class Session {
    constructor() { this.scenario = 'dispersed'; this.threshold = 0.10; this.seed = 9; this.reset(); }
    reset() {
      this.running = false; this.frame = 0; this.elapsed = 0; this.events = [];
      this.state = analyze(positions(this.scenario, 0, this.seed), this.threshold);
      return this.state;
    }
    setScenario(value) {
      if (!SCENARIOS[value]) throw new Error('Unknown scenario.');
      this.scenario = value; return this.reset();
    }
    configure(value) {
      if (!Number.isFinite(value) || value < 0.01 || value > 0.50) throw new Error('Enter a threshold from 0.01 to 0.50 participants/m².');
      this.threshold = value; return this.reset();
    }
    start() { this.running = true; }
    pause() { this.running = false; }
    tick() {
      if (!this.running) return this.state;
      this.frame += 1; this.elapsed = this.frame / 2;
      const next = analyze(positions(this.scenario, this.elapsed, this.seed), this.threshold);
      for (const zone of next.zones) {
        const previous = this.state.zones.find(z => z.id === zone.id);
        if (zone.exceeded !== previous.exceeded) this.events.push({
          elapsed: this.elapsed, frame: this.frame, zone: zone.id,
          kind: zone.exceeded ? 'EXCEEDED' : 'CLEARED',
          occupancy: zone.occupancy, density: zone.density
        });
      }
      this.events = this.events.slice(-100); this.state = next;
      return next;
    }
  }
  const api = { IDS, ZONES, SCENARIOS, zoneAt, analyze, positions, Session };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.LocusDemo = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
