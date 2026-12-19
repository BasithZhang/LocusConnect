// Booth details shared by the phone booth card, the exhibitor app and the Live demo booth card:
// team, highlights, tags, next demo with a countdown, and for Startup Alley "Now speaking", "Up next" and a captions
// panel (English, 中文, Bahasa Indonesia). The captions are scripted demo captions, not live speech: nothing is
// recorded or sent anywhere. The clock comes from the server frame (`clock.day_s`: event-day seconds; the Simulation
// plays the day faster than real time, Real-time uses the computer's clock).
(() => {
  'use strict';
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const mins = t => { const m = /^(\d\d):(\d\d)$/.exec(String(t)); return m ? (+m[1]) * 60 + (+m[2]) : NaN; };
  const hhmm = s => { const m = Math.floor(s / 60) % 1440; return String(Math.floor(m / 60)).padStart(2, '0') + ':' + String(m % 60).padStart(2, '0'); };
  const LANGS = [['en', 'English'], ['zh', '中文'], ['id', 'Bahasa Indonesia']];
  const LANG_KEY = 'locusconnect.captions.lang';
  const savedLang = () => { try { const v = localStorage.getItem(LANG_KEY); return LANGS.some(l => l[0] === v) ? v : 'en'; } catch (_) { return 'en'; } };
  const saveLang = v => { try { localStorage.setItem(LANG_KEY, v); } catch (_) { /* private mode: the choice lasts for this page */ } };
  let seq = 0;

  // The talk on now and the next one, for event-day second `d`.
  function nowNext(schedule, d) {
    const talks = Array.isArray(schedule) ? schedule : [];
    let now = null, next = null;
    for (const t of talks) {
      const a = mins(t.start) * 60, b = mins(t.end) * 60;
      if (d >= a && d < b) now = t;
      else if (d < a && !next) next = t;
    }
    return { now, next };
  }
  // Which caption line is showing: the talk's progress spreads its lines evenly over it.
  function lineIndex(talk, lang, d) {
    const lines = (talk.captions && (talk.captions[lang] || talk.captions.en)) || [];
    if (!lines.length) return -1;
    const a = mins(talk.start) * 60, b = mins(talk.end) * 60;
    return Math.max(0, Math.min(lines.length - 1, Math.floor((d - a) / (b - a) * lines.length)));
  }
  function nextDemo(demos, d) {
    const times = (Array.isArray(demos) ? demos : []).map(mins).filter(Number.isFinite).sort((x, y) => x - y);
    const t = times.find(m => m * 60 > d);
    return t === undefined ? null : { at: hhmm(t * 60), inMin: Math.max(1, Math.round((t * 60 - d) / 60)) };
  }
  const talkLine = t => '<strong>' + esc(t.startup) + '</strong> — ' + esc(t.title) + ' <span class="lb-speaker">(' + esc(t.speaker) + ')</span>';
  // a countdown people read at a glance: "in 25 min", "in 2 h", "in 8 h 2 min"
  const inText = m => m < 60 ? m + ' min' : Math.floor(m / 60) + ' h' + (m % 60 ? ' ' + (m % 60) + ' min' : '');

  // mount(host, booth): fills `host` with the booth details (and, for a booth with a schedule, the talk panel).
  // update(clock) refreshes the live parts; the language picker and the caption box are kept between updates.
  function mount(host, booth, opts) {
    const o = opts || {};
    const id = 'lb' + (++seq);
    const hasTalks = Array.isArray(booth.schedule) && booth.schedule.length > 0;
    host.classList.add('lb');
    host.innerHTML =
      '<div class="lb-details"></div>' +
      (hasTalks
        ? '<section class="lb-talks" aria-label="' + esc(booth.name) + ' talks">' +
            '<h4 class="lb-h">Now speaking</h4><p class="lb-now"></p><p class="lb-next"></p>' +
            '<div class="lb-cap"><div class="lb-cap-head">' +
              '<label class="lb-lang-label" for="' + id + '-lang">Captions language</label>' +
              '<select class="lb-lang" id="' + id + '-lang" title="Pick the language of the demo captions. They are scripted for this demo and do not come from live speech.">' +
                LANGS.map(l => '<option value="' + l[0] + '">' + esc(l[1]) + '</option>').join('') + '</select>' +
              '<span class="lb-cap-tag" title="These lines are written in advance and shown on a timer while the talk runs. Nothing is recorded or translated live.">Demo captions — not live speech</span>' +
            '</div><div class="lb-lines" aria-live="polite"></div></div>' +
          '</section>'
        : '');
    const el = {
      details: host.querySelector('.lb-details'), now: host.querySelector('.lb-now'), next: host.querySelector('.lb-next'),
      lang: host.querySelector('.lb-lang'), lines: host.querySelector('.lb-lines'),
    };
    let lang = savedLang(), detailsKey = '', nowKey = '', capKey = '';
    if (el.lang) {
      el.lang.value = lang;
      el.lang.addEventListener('change', () => { lang = el.lang.value; saveLang(lang); capKey = ''; if (last) update(last); });
    }
    let last = null;

    function renderDetails(d) {
      const nd = nextDemo(booth.demos, d);
      const k = [d === null ? '' : nd && nd.at + ':' + nd.inMin, booth.team].join('|');
      if (k === detailsKey) return;
      detailsKey = k;
      const tags = (booth.tags || []).map(t => '<span class="lb-tag">' + esc(t) + '</span>').join('');
      const hl = (booth.highlights || []).map(h => '<li>' + esc(h) + '</li>').join('');
      el.details.innerHTML =
        (booth.team ? '<p class="lb-team"><strong>Team:</strong> ' + esc(booth.team) + '</p>' : '') +
        (hl ? '<ul class="lb-highlights" aria-label="Highlights">' + hl + '</ul>' : '') +
        (tags ? '<p class="lb-tags" aria-label="Tags">' + tags + '</p>' : '') +
        ((booth.demos || []).length
          ? '<p class="lb-demo" title="The booth\'s next scheduled demo, on the event clock.">Next demo: ' +
            (d === null ? esc(booth.demos.join(', '))
              : nd ? '<strong>' + esc(nd.at) + '</strong> · in ' + inText(nd.inMin) : 'none left today') + '</p>' : '');
    }
    function update(clock) {
      last = clock;
      const d = clock && Number.isFinite(clock.day_s) ? clock.day_s : null;
      renderDetails(d);
      if (!hasTalks) return;
      if (d === null) {
        el.now.textContent = 'Waiting for the event clock…'; el.next.textContent = '';
        el.lines.innerHTML = '<p class="lb-empty">Captions start when a talk begins.</p>';
        return;
      }
      const { now, next } = nowNext(booth.schedule, d);
      const clockNote = (clock.source === 'sim' ? 'Event clock ' + hhmm(d) + ' (the simulation plays the day faster)' : 'It is ' + hhmm(d) + ' now');
      const nk = (now ? now.start : '-') + '|' + (next ? next.start : '-') + '|' + clockNote.slice(0, 20);
      if (nk !== nowKey) {
        nowKey = nk;
        el.now.innerHTML = now ? 'Now speaking: ' + talkLine(now) + ', until ' + esc(now.end) : 'No talk right now.';
        el.next.innerHTML = (next ? 'Up next: ' + talkLine(next) + ' at ' + esc(next.start) + '. ' : 'No more talks today. ') +
          '<span class="lb-clock">' + esc(clockNote) + '</span>';
      }
      if (!now) {
        if (capKey !== 'none') { capKey = 'none'; el.lines.innerHTML = '<p class="lb-empty">No talk right now. Captions start when the next talk begins.</p>'; }
        return;
      }
      const i = lineIndex(now, lang, d);
      const k = now.start + '|' + lang + '|' + i;
      if (k === capKey) return;
      capKey = k;
      const all = now.captions[lang] || now.captions.en;
      const from = Math.max(0, i - 2);
      el.lines.innerHTML = all.slice(from, i + 1).map((line, j) =>
        '<p class="lb-line' + (from + j === i ? ' is-current' : '') + '"' + (lang === 'en' ? '' : ' lang="' + (lang === 'zh' ? 'zh-Hant' : 'id') + '"') + '>' + esc(line) + '</p>').join('');
    }
    update(o.clock || null);
    return { update, destroy() { host.innerHTML = ''; host.classList.remove('lb'); } };
  }

  window.LocusBooth = { mount, nowNext, lineIndex, nextDemo, hhmm };
})();
