// Live demo recording (#demo): "● Record" on the run-controls line, in Simulation and Real-time (LEAPS CSV replays
// included). "■ Stop" asks for a name and saves the recording for Venue replay; "● REC 02:13" shows while recording
// (event time: a x5 run counts x5). The fog node records (backend/recordings.py); this file only sends the controls
// and reads the "recording" field of each /ws/demo frame.
(() => {
  'use strict';
  const D = window.LocusDemo;
  if (!D) return;
  const $ = id => document.getElementById(id);
  const NAME_RE = /^[a-z0-9_-]{1,64}$/;
  const mmss = t => { const s = Math.max(0, Math.floor(t || 0)); return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0'); };
  let btn = null, ind = null, rec = { state: 'idle' }, busy = false;

  function build() {
    if (btn) return true;
    // in the Analysis tab's Recording card (demo.js), else on the run-controls line (dist/ffwd-analysis.js)
    const row = document.getElementById('demo-rec-slot') || document.querySelector('#page-demo .demo-runrow');
    if (!row) return false;
    const box = document.createElement('span');
    box.className = 'demo-recbox';
    row.append(box);
    ind = document.createElement('span');
    ind.className = 'demo-rec-ind';
    ind.id = 'demo-rec-ind';
    ind.setAttribute('role', 'status');
    ind.hidden = true;
    btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'button demo-small demo-rec';
    btn.id = 'demo-rec';
    btn.textContent = '● Record';
    btn.title = 'Record this mode (Simulation or Real-time) to replay and analyse it later in Venue replay.';
    box.append(ind, btn);
    btn.addEventListener('click', onClick);
    return true;
  }

  async function call(path, body, method) {
    const r = await fetch(D.withToken(path), {
      method: method || 'POST', headers: { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    let data = null;
    try { data = await r.json(); } catch (_) { /* empty body */ }
    if (!r.ok) {
      const d = data && data.detail;
      throw new Error(typeof d === 'string' ? d : Array.isArray(d) && d[0] && d[0].msg ? d[0].msg : 'Request failed (' + r.status + ')');
    }
    return data;
  }

  function askName(hint) {
    for (;;) {
      const name = window.prompt((hint ? hint + '\n\n' : '') + 'Name this recording (a-z, 0-9, _ and -), for example booth_rush_1:', '');
      if (name === null) return null;
      const n = name.trim();
      if (NAME_RE.test(n)) return n;
      hint = 'Use only lower-case letters, digits, _ and - (at most 64).';
    }
  }

  async function onClick() {
    if (busy) return;
    busy = true;
    try {
      if (rec.state === 'idle') {
        show(await call('/api/recordings/start', {}));
        D.say('Recording. Press ■ Stop to name and save it.', false);
        return;
      }
      let hint = rec.state === 'full' ? rec.reason : '';
      for (;;) {
        const name = askName(hint);
        if (name === null) {
          if (window.confirm('Discard this recording? Cancel keeps it' + (rec.state === 'recording' ? ' recording.' : '.'))) {
            show(await call('/api/recordings/discard', {}));
            D.say('Recording discarded.', false);
          }
          return;
        }
        try {
          const out = await call('/api/recordings/stop', { name });
          show({ state: 'idle' });
          D.say('Saved recording "' + out.name + '" (' + mmss(out.duration_s) + '). Open it in Venue replay under "Live demo recording".', false);
          return;
        } catch (err) { hint = err.message; }
      }
    } catch (err) {
      D.say(err.message, true);
    } finally { busy = false; }
  }

  function show(r) {
    if (!r || !build()) return;
    const prev = rec.state;
    rec = r;
    const on = r.state === 'recording', full = r.state === 'full';
    btn.textContent = on ? '■ Stop' : full ? '■ Save…' : '● Record';
    btn.classList.toggle('is-recording', on || full);
    btn.title = on ? 'Stop recording and name it.' : full ? 'The recording stopped by itself: name it to keep it.'
      : 'Record this mode (Simulation or Real-time) to replay and analyse it later in Venue replay.';
    ind.hidden = !(on || full);
    ind.classList.toggle('is-full', full);
    ind.textContent = on ? '● REC ' + mmss(r.elapsed) : full ? '● REC stopped · ' + mmss(r.elapsed) : '';
    ind.title = full ? r.reason : on ? 'Recording: ' + mmss(r.elapsed) + ' of event time (limit ' + Math.round((r.max_s || 3600) / 60) + ' min)' : '';
    if (full && prev === 'recording') D.say(r.reason, true);
  }

  D.ready.then(() => build());
  D.onSnapshot(s => { if (s && s.recording && !busy) show(s.recording); });
  window.LocusRecorder = { state: () => rec };
})();
