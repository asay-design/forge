/* Forge board — runs: live progress, loops, validators, flags, events, prompts. */
'use strict';

function runsOfVersion() { return D().runs.filter((r) => r.version === UI.version); }

function wantedRun() {
  if (UI.view === 'runs') {
    const runs = runsOfVersion();
    if (!UI.run || !D().runs.find((r) => r.id === UI.run)) UI.run = runs[0]?.id || null;
    return UI.run;
  }
  if (UI.view === 'pipeline' && typeof overlayRun === 'function') return overlayRun()?.id || null;
  return null;
}

async function refreshRunDetail(force) {
  if (!S.data) return;
  const id = wantedRun();
  if (!id) { UI.runDetail = null; return; }
  if (!force && UI.runDetail?.meta.id === id && UI.runDetailTag === S.etag) return;
  try {
    const r = await fetch('/api/run/' + id);
    if (r.ok) { UI.runDetail = await r.json(); UI.runDetailTag = S.etag; }
  } catch (e) { /* offline: keep the last detail */ }
  if (!force) requestRender();
}

const EVENT_TEXT = {
  run_started: (e) => ['▶', 'active', `Run started (${e.pipeline || ''})`],
  run_finished: (e) => [e.result === 'pass' ? '✓' : '✕', RUN_STATE[e.result] || 'idle', `Run finished: ${e.result}`],
  agent_started: (e) => ['●', 'active', `${e.agent} started loop ${e.loop}`],
  agent_finished: (e) => ['◼', 'idle', `${e.agent} finished loop ${e.loop}${e.tokens ? ` · ${tok(e.tokens)} tokens` : ''}`],
  validator_started: (e) => ['⧗', 'active', `${e.validator} running checks`],
  validator_result: (e) => [(e.failed || []).length ? '✕' : '✓', (e.failed || []).length ? 'fail' : 'pass',
    `${e.validator}: ${(e.passed || []).length} passed, ${(e.failed || []).length} failed${(e.failed || []).length ? ' — ' + e.failed.join(', ') : ''}`],
  flag_opened: (e) => ['⚑', 'fail', `${e.flag} opened`],
  flag_resolved: (e) => ['✓', 'pass', `${e.flag} resolved`],
  flag_carried: (e) => ['↻', 'warn', `${e.flag} still failing from an earlier run`],
  loop: (e) => ['↻', 'warn', `${e.agent} goes to loop ${e.loop} to fix ${(e.reason || []).join(', ')}`],
  budget_hit: (e) => ['■', 'fail', `${e.agent || 'Run'} hit the ${e.limit} budget`],
  warning: (e) => ['!', 'warn', e.message || 'warning'],
  tests_locked: (e) => [ic('lock'), 'pass', `${e.agent}'s tests locked (v${e.version}, ${e.files} file(s))`],
  tests_reopened: (e) => [ic('unlock'), 'warn', `You reopened ${e.agent}'s tests: ${e.reason}`],
  tests_tampered: (e) => ['✕', 'fail', `${e.agent} changed locked tests (${(e.files || []).join(', ')}); ${e.validator}'s result thrown away`],
  test_disputed: (e) => ['?', 'warn', `${e.validator} disputes the test for ${e.criterion} (${e.flag}): you decide`],
  dispute_upheld: (e) => ['✓', 'pass', `You upheld the test for ${e.criterion} (${e.flag})`],
};

function viewRuns() {
  const runs = runsOfVersion();
  wantedRun();
  if (!runs.length) {
    return h('div', null, h('div', { class: 'toolbar' }, h('h1', null, 'Runs')),
      h('div', { class: 'empty' }, `No runs for ${UI.version} yet. Design a pipeline, then start a run from the Pipeline view.`));
  }
  const detail = UI.runDetail && UI.runDetail.meta.id === UI.run ? UI.runDetail : null;
  if (!detail) refreshRunDetail();
  return h('div', null,
    h('div', { class: 'toolbar' }, h('h1', { class: 'grow' }, 'Runs'), h('span', { class: 'small muted' }, `${runs.length} run(s) in ${UI.version}`)),
    h('div', { class: 'runs' + (UI.runsListHidden ? ' list-hidden' : '') },
      UI.runsListHidden ? h('div', { class: 'runlist strip', title: 'Show the list of runs', onclick: toggleRunsList },
        foldBtn(true, false, toggleRunsList, 'the list of runs'), h('div', { class: 'vlabel' }, `Runs · ${UI.run || ''}`))
      : h('div', { class: 'runlist' }, h('div', { class: 'row rl-head' }, h('span', { class: 'grow small muted' }, `${runs.length} run(s)`), foldBtn(false, false, toggleRunsList, 'the list of runs')), runs.map((r) => h('div', { class: 'ri nolink' + (r.id === UI.run ? ' on' : ''), 'data-id': r.id, onclick: () => { UI.run = r.id; UI.runDetail = null; refreshRunDetail(true).then(render); } },
        h('div', { class: 'row' }, h('b', { class: 'mono grow' }, r.id), chip(RUN_STATE[r.result] || 'idle', r.result, r.result === 'running' ? 'pulse' : '')),
        h('div', { class: 'small muted' }, `${r.pipeline} · ${rel(r.started)}`),
        h('div', { class: 'small ink2' }, r.result === 'running' ? [h('span', { 'data-since': r.started }), ' · in progress'] : [dur(r.duration_s), ' · ', tok(r.tokens?.total), ' tokens'])))),
      detail ? runDetail(detail) : h('div', { class: 'empty' }, 'Loading run…')));
}

function toggleRunsList() {
  UI.runsListHidden = !UI.runsListHidden;
  localStorage.setItem('forge.runsList', UI.runsListHidden ? 'hidden' : 'shown');
  render();
}

function analyse(detail) {
  const pipe = detail.pipeline; const ev = detail.events;
  const maxOf = (a) => a.max_loops || pipe.budget?.max_loops || D().config.budget?.max_loops || 3;
  const feeds = {}; (pipe.validators || []).forEach((v) => { feeds[v.id] = (v.feeds || [])[0]; });
  const agents = {}; const cur = {};
  for (const a of pipe.agents || []) agents[a.id] = { spec: a, max: maxOf(a), cells: [], tokens: 0 };
  for (const e of ev) {
    const A = agents[e.agent];
    if (e.kind === 'agent_started' && A) { cur[e.agent] = e.loop; A.cells[e.loop - 1] = { state: 'active', phase: 'building', results: [], started: e.ts }; }
    if (e.kind === 'agent_finished' && A) { const c = A.cells[e.loop - 1]; if (c) { c.phase = A.spec.role === 'tests' ? 'to lock' : 'validating'; c.tokens = e.tokens; c.ended = e.ts; } A.tokens += e.tokens || 0; }
    if (e.kind === 'tests_locked' && A) { const c = A.cells[(cur[e.agent] || 1) - 1]; if (c) { c.state = 'pass'; c.phase = `locked v${e.version}`; } }
    if (e.kind === 'validator_result') {
      const a = feeds[e.validator]; const c = agents[a]?.cells[(cur[a] || 1) - 1];
      if (c) { c.results.push(e); c.state = (e.failed || []).length ? 'fail' : 'pass'; c.phase = c.state === 'pass' ? 'passed' : 'failed'; }
    }
  }
  return agents;
}

function runDetail(detail) {
  const m = detail.meta; const running = m.result === 'running';
  const agents = analyse(detail);
  const runFlags = D().flags.filter((f) => f.history.some((e) => e.run === m.id));
  const loopsUsed = Object.values(agents).reduce((s, a) => s + a.cells.length, 0);
  // every block that spent tokens: builders, test writers and checkers
  const spend = [...Object.values(agents).map((a) => ({ spec: a.spec, tokens: a.tokens })),
    ...(detail.pipeline.validators || []).map((v) => ({ spec: v, tokens: detail.events.filter((e) => e.kind === 'validator_result' && e.validator === v.id).reduce((s, e) => s + (e.tokens || 0), 0) }))]
    .filter((b) => b.tokens);
  const totalTok = running ? spend.reduce((s, b) => s + b.tokens, 0) : m.tokens?.total;
  const maxTok = Math.max(1, ...spend.map((b) => b.tokens));
  const openNow = runFlags.filter((f) => f.status === 'open');

  return h('div', { class: 'col', style: { gap: '14px' } },
    h('div', { class: 'card' },
      h('div', { class: 'row' }, h('h2', { class: 'mono nolink' }, m.id), chip(RUN_STATE[m.result] || 'idle', running ? 'running' : m.result, running ? 'pulse' : ''),
        h('span', { class: 'grow' }), h('span', { class: 'small muted' }, `${m.pipeline} · ${new Date(m.started).toLocaleString()}`)),
      h('div', { class: 'kv', style: { marginTop: '12px' } },
        tile('Duration', running ? h('span', { 'data-since': m.started }, '') : dur(m.duration_s)),
        tile('Tokens', tok(totalTok), m.tokens?.by_model ? Object.entries(m.tokens.by_model).map(([k, v]) => `${k} ${tok(v)}`).join(' · ') : null),
        tile('Loops', loopsUsed, `${Object.keys(agents).length} agent(s)`),
        tile('Flags', `${openNow.length} open`, `${runFlags.length} raised or carried`),
        tile('Reproducibility', h('span', { class: 'mono', style: { fontSize: '13px' } }, (m.pipeline_hash || '').replace('sha256:', '').slice(0, 10)),
          `base ${(m.commits?.base || '–').slice(0, 7)}`))),

    h('div', { class: 'card' },
      h('div', { class: 'section-title' }, h('h2', { class: 'grow' }, 'Progress by agent'), h('span', { class: 'small muted' }, 'each box is one build → check loop')),
      h('div', { class: 'lanes' }, Object.values(agents).map((a) => h('div', { class: 'lane' },
        h('div', null, h('div', null, h('b', { class: 'mono' }, a.spec.id), ' ', a.spec.name), h('div', { class: 'small muted' }, `${a.spec.model} · ${a.spec.effort} · ${(a.spec.requirements || []).join(', ')}`)),
        h('div', { class: 'cells' }, Array.from({ length: a.max }, (_, i) => {
          const c = a.cells[i];
          if (!c) return h('div', { class: 'cell idle' }, h('div', { class: 'l' }, `LOOP ${i + 1}`), 'not needed' );
          if (a.spec.role === 'tests') {
            const st = c.state === 'active' && !running ? 'idle' : c.state;
            return h('div', { class: `cell ${st}` + (st === 'active' ? ' pulse' : '') }, h('div', { class: 'l' }, i ? `REOPEN ${i}` : 'WRITE'),
              h('div', null, st === 'pass' ? [ic('lock'), ' ', c.phase] : st === 'active' ? 'writing…' : c.phase), h('div', { class: 'small muted' }, c.tokens ? tok(c.tokens) + ' tok' : ''));
          }
          const st = c.state === 'active' && !running ? 'idle' : c.state;
          const failed = c.results.flatMap((r) => r.failed || []);
          return h('div', { class: `cell ${st}` + (st === 'active' ? ' pulse' : ''), title: failed.length ? 'Failed: ' + failed.join(', ') : '' },
            h('div', { class: 'l' }, `LOOP ${i + 1}`),
            h('div', null, st === 'active' ? c.phase + '…' : st === 'pass' ? '✓ passed' : st === 'fail' ? `✕ ${failed.length} failed` : c.phase),
            h('div', { class: 'small muted' }, c.tokens ? tok(c.tokens) + ' tok' : ''));
        })),
        a.spec.role === 'tests' ? h('div', { style: { textAlign: 'right' } }, chip(a.cells.some((c) => c.state === 'pass') ? 'pass' : 'idle', 'test writer')) :
        h('div', { style: { textAlign: 'right' } }, a.cells.length ? chip(a.cells[a.cells.length - 1].state === 'pass' ? 'pass' : a.cells[a.cells.length - 1].state === 'active' && running ? 'active' : 'fail',
          a.cells[a.cells.length - 1].state === 'pass' ? 'done' : a.cells[a.cells.length - 1].state === 'active' && running ? 'working' : a.cells.length >= a.max ? 'budget' : 'failing') : chip('idle', 'waiting'))))),
      spend.length ? [
        h('div', { class: 'subhead' }, 'Tokens by block'),
        spend.map((a) => h('div', { class: 'hbar', title: `${a.spec.id}: ${a.tokens.toLocaleString()} tokens` },
          h('span', { class: 'mono' }, `${a.spec.id} · ${a.spec.model}`),
          h('div', { class: 'track' }, h('div', { class: 'fill', style: { width: `${(a.tokens / maxTok) * 100}%` } })),
          h('span', { style: { textAlign: 'right' } }, tok(a.tokens))))] : null),

    lockCard(detail),

    runFlags.length ? h('div', { class: 'card', style: { padding: '0' } },
      h('div', { style: { padding: '14px 16px 0' } }, h('h2', null, 'Flags in this run')),
      h('table', { class: 't' }, h('tr', null, h('th', null, 'Flag'), h('th', null, 'Now'), h('th', null, 'Criterion'), h('th', null, 'Why'), h('th', null, 'Agent')),
        runFlags.map((f) => h('tr', null, h('td', { class: 'mono' }, f.id), h('td', null, chip(FLAG_STATE[f.status] || 'idle', f.status)),
          h('td', { class: 'mono' }, f.criterion), h('td', null, f.summary), h('td', { class: 'mono' }, f.agent))))) : null,

    h('div', { style: { display: 'grid', gridTemplateColumns: '1.4fr 1fr', gap: '14px' } },
      h('div', { class: 'card' }, h('div', { class: 'row' }, h('h2', { class: 'grow' }, 'Event log'), running ? chip('active', 'live', 'pulse') : null),
        h('div', { class: 'log', 'data-scroll-key': 'log', style: { marginTop: '8px' } }, [...detail.events].reverse().map((e) => {
          const [icon, st, text] = (EVENT_TEXT[e.kind] || ((x) => ['•', 'idle', x.kind]))(e);
          return h('div', { class: 'e' }, h('span', { class: 'muted mono', style: { fontSize: '11.5px' } }, clock(e.ts)),
            h('span', { style: { color: `var(--${st === 'pass' ? 'good-ink' : st === 'fail' ? 'bad-ink' : st === 'warn' ? 'warn-ink' : st === 'active' ? 'accent' : 'muted'})`, textAlign: 'center' } }, icon),
            h('span', null, text));
        }))),
      h('div', { class: 'card' }, h('h2', null, 'Prompts sent'),
        h('p', { class: 'small muted', style: { margin: '4px 0 8px' } }, 'The exact text each block received — rerunnable and reviewable.'),
        detail.prompts.length ? h('div', { class: 'col', style: { gap: '4px' } }, detail.prompts.map((name) => h('button', { class: 'btn sm ghost', style: { justifyContent: 'flex-start' },
          onclick: async () => { const t = await getText(`/api/run/${m.id}/prompts/${name}`); modal(`${m.id} · ${name}`, h('pre', { class: 'prompt' }, t)); } }, '▤ ', h('span', { class: 'mono' }, name))))
          : h('div', { class: 'small muted' }, 'No prompts recorded for this run.'),
        h('div', { class: 'subhead' }, 'Models used'),
        h('div', { class: 'col', style: { gap: '2px' } }, Object.entries(m.models || {}).map(([k, v]) => h('div', { class: 'small' }, h('span', { class: 'mono' }, k), h('span', { class: 'muted' }, ` → ${v}`)))))));
}

// what the test writers locked, every reopen with the user's reason, and any tampering caught
function lockCard(detail) {
  const lock = detail.tests_lock || {};
  const ids = Object.keys(lock);
  if (!ids.length) return null;
  const tampered = detail.events.filter((e) => e.kind === 'tests_tampered');
  return h('div', { class: 'card' },
    h('div', { class: 'section-title' }, h('h2', { class: 'grow' }, ic('lock'), ' Locked tests'),
      h('span', { class: 'small muted' }, 'written before the build · only you can change them')),
    ids.map((w) => { const e = lock[w];
      return h('div', { style: { marginBottom: '10px' } },
        h('div', { class: 'row' }, h('b', { class: 'mono' }, w),
          e.reopen ? chip('warn', 'reopened, waiting for the writer') : chip('pass', `v${e.version} · ${Object.keys(e.files || {}).length} file(s)`),
          h('span', { class: 'grow' }), e.locked ? h('span', { class: 'small muted' }, rel(e.locked)) : null),
        h('div', { class: 'row wrap', style: { marginTop: '6px' } }, Object.keys(e.files || {}).map((f) => h('span', { class: 'chip outline mono', title: e.files[f] }, f))),
        (e.history || []).filter((x) => x.reason).map((x) => h('div', { class: 'small', style: { marginTop: '4px' } }, h('span', { class: 'muted' }, `v${x.version} because you said: `), x.reason)),
        e.reopen ? h('div', { class: 'small', style: { marginTop: '4px' } }, h('span', { class: 'muted' }, 'Reopened: '), e.reopen.reason) : null,
        (e.upheld || []).map((u) => h('div', { class: 'small', style: { marginTop: '4px' } }, h('span', { class: 'muted' }, `Upheld ${u.criterion}`), u.reason ? ': ' + u.reason : '')));
    }),
    tampered.length ? h('div', { class: 'small', style: { color: 'var(--bad-ink)' } }, `✕ Caught ${tampered.length} change(s) to locked tests; those results were thrown away.`) : null);
}

function tile(k, v, s) {
  return h('div', { class: 'tile', style: { padding: '10px 12px' } }, h('div', { class: 'k' }, k), h('div', { class: 'v' }, v), s ? h('div', { class: 's' }, s) : null);
}
