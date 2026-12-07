/* Forge board v2 — the live pipeline: who is working, on what, with what result. */
'use strict';

function viewPipeline() {
  const d = D();
  const its = itsOf(UI.version).filter((x) => x.pipeline && !x.legacy);
  const it = currentIt();
  if (!it || !it.pipeline || it.legacy) {
    return h('div', { class: 'col gap' }, h('h1', null, 'Pipeline'),
      h('div', { class: 'empty' }, its.length ? 'Select an iteration with a pipeline.' : 'No iteration has a pipeline yet: it is drafted with the design.'),
      its.length ? itPicker(its, it) : null);
  }
  const runs = (it.runs || []).map((x) => d.runs.find((r) => r.id === x)).filter(Boolean);
  const latest = latestRunOf(it);
  const run = (UI.run && runs.find((r) => r.id === UI.run)) || latest;
  const past = run && latest && run.id !== latest.id;
  const detail = run ? UI.runDetail[run.id] : null;
  if (run && !detail && !UI.runAsked?.[run.id]) { UI.runAsked = { ...(UI.runAsked || {}), [run.id]: 1 }; refreshRunDetails(true); }
  // a run is shown with the pipeline it ran with (its snapshot), not the iteration's pipeline as it is now
  const current = d.pipelines[it.pipeline]?.doc || {};
  const pipe = detail?.pipeline?.agents ? detail.pipeline : current;
  const changed = detail?.pipeline?.agents && JSON.stringify(stripPipe(detail.pipeline)) !== JSON.stringify(stripPipe(current));
  const states = blockStates(pipe, detail);
  const editable = it.step === 'design' && !past;
  if (!UI.block || !states[UI.block]) UI.block = (pipe.agents || [])[0]?.id;
  return h('div', { class: 'col gap' },
    h('div', { class: 'toolbar' }, h('h1', null, 'Pipeline'), itPicker(its, it), runs.length > 1 ? runPicker(runs, run) : null, h('div', { class: 'grow' }),
      hint(editable ? 'This is the plan Claude drafted. You can change any block before approving the design.'
        : 'Each run keeps the pipeline it ran with: pick a run to see how it was built. The latest run updates live.'),
      past ? null : runControls(it, run)),
    run ? runSummary(run, detail, changed) : null,
    h('div', { class: 'dag-wrap' }, dag(pipe, states)),
    UI.block ? blockDetail(it, pipe, UI.block, states, detail, editable, run) : null,
    run && detail ? runLog(detail) : null);
}

function stripPipe(p) {  // what shapes a run: blocks, models, files, instructions (not ids of the file or comments)
  return { agents: (p.agents || []).map((a) => [a.id, a.role, a.model, a.effort, a.owns, a.after, a.instructions, a.assignee, a.requirements]),
    checks: (p.checks || []).map((c) => [c.id, c.kind, c.run, c.feeds, c.criteria, c.model]) };
}

function runPicker(runs, run) {
  return h('select', { class: 'input', style: { width: 'auto' }, title: 'Which run', onchange: (e) => { UI.run = e.target.value; UI.block = null; render(); } },
    runs.slice().reverse().map((r, i) => h('option', { value: r.id, selected: run && r.id === run.id },
      `${r.id} · ${r.state === 'pass' ? 'tests pass' : r.state}${i === 0 ? ' · latest' : ''}${r.started ? ' · ' + new Date(r.started).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''}`)));
}

// how a run went, from its events: when, how long, what it cost, on which commit, and whether the pipeline changed since
function runSummary(run, detail, changed) {
  const ev = detail?.events || [];
  const m = detail?.meta || {};
  const t0 = ev[0]?.ts || run.started; const t1 = ev.filter((e) => e.kind === 'run_finished').at(-1)?.ts || m.ended;
  const mins = t0 && t1 ? Math.max(1, Math.round((new Date(t1) - new Date(t0)) / 60000)) : null;
  const money = ev.reduce((s, e) => s + (e.usage ? (e.usd ?? costOf(e.usage, e.model || ev.filter((x) => x.kind === 'agent_started' && x.agent === e.agent).at(-1)?.model)) : 0), 0);
  const tokens = ev.reduce((s, e) => s + totalTok(e.usage), 0);
  const loops = ev.filter((e) => e.kind === 'agent_started').length;
  return h('div', { class: 'run-sum' }, chip(RUN_STATE[run.state] || 'idle', `${run.id} · ${run.state === 'pass' ? 'tests pass' : run.state}`),
    t0 ? h('span', null, new Date(t0).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })) : null,
    mins ? h('span', null, `${mins} min`) : run.state === 'running' ? h('span', null, 'running · ', h('span', { 'data-since': t0 }, rel(t0))) : null,
    h('span', null, `${loops} agent loop(s)`),
    h('span', { title: `${tok(tokens)} tokens` }, usd(money)),
    m.commits?.base ? h('span', { class: 'mono small', title: 'the product commit it was built on' }, 'on ' + String(m.commits.base).slice(0, 7)) : null,
    (m.stacked_on || []).length ? h('span', null, 'on top of ' + m.stacked_on.join(', ')) : null,
    changed ? h('span', { class: 'chip idle', title: 'The iteration was redrafted or edited after this run; this is the pipeline as it ran.' }, 'pipeline changed since') : null);
}

function itPicker(its, it) {
  return h('select', { class: 'input', style: { width: 'auto' }, onchange: (e) => { UI.it = e.target.value; UI.run = null; UI.block = null; render(); } },
    its.map((x) => h('option', { value: x.id, selected: it && x.id === it.id }, `${x.id} · ${x.title}`)));
}

function runControls(it, run) {
  if (it.step === 'build' && run && run.state === 'fail') return [
    h('button', { class: 'btn primary', title: 'Finished agents keep their work; failed ones try again', onclick: () => api('/api/run/resume', { run: run.id }, 'Continuing') }, 'Continue this run'),
    h('button', { class: 'btn', onclick: () => api('/api/run/start', { id: it.id }, 'Build started') }, 'Build again from scratch')];
  if (it.step === 'build' && !run) return h('button', { class: 'btn primary', onclick: () => api('/api/run/start', { id: it.id }, 'Build started') }, 'Build');
  if (run && (run.state === 'waiting' || run.state === 'stopped')) return h('button', { class: 'btn primary', onclick: () => api('/api/run/resume', { run: run.id }, 'Resumed') }, 'Resume');
  return null;
}

// per block: state, loops, tokens, last activity — all from the run's events
function blockStates(pipe, detail) {
  const st = {};
  for (const a of pipe.agents || []) st[a.id] = { kind: 'agent', state: 'idle', loops: [], tokens: 0, live: 0, activity: [], last: '' };
  for (const c of pipe.checks || []) st[c.id] = { kind: 'check', state: 'idle', loops: [], results: [], tokens: 0 };
  for (const e of detail?.events || []) {
    const a = st[e.agent]; const c = st[e.check];
    switch (e.kind) {
      case 'agent_started': if (a) { a.state = 'active'; a.loops.push('active'); a.live = 0; a.model = e.model; a.last = `loop ${e.loop} started`; } break;
      case 'agent_activity': if (a) { a.activity.push(e); a.last = e.text; a.live = e.live_usd ?? a.live; a.liveTok = e.live_tokens || a.liveTok; } break;
      case 'agent_finished': if (a) { a.tokens += totalTok(e.usage); a.usd = (a.usd || 0) + (e.usd ?? costOf(e.usage, e.model || a.model)); a.live = 0; a.liveTok = 0; a.state = 'checking'; a.last = e.error || 'checking…'; } break;
      case 'agent_feedback': if (a) { a.loops[a.loops.length - 1] = 'fail'; a.state = 'idle'; a.last = 'tests failed; looping'; } break;
      case 'agent_done': if (a) { a.loops[a.loops.length - 1] = 'pass'; a.state = 'pass'; a.last = 'done'; } break;
      case 'agent_failed': if (a) { if (a.loops.length) a.loops[a.loops.length - 1] = 'fail'; a.state = 'fail'; a.last = e.reason; } break;
      case 'agent_question': if (a) { a.state = 'warn'; a.last = 'asked you something'; } break;
      case 'agent_unblocked': if (a) { a.state = 'idle'; a.last = 'answered; waiting to resume'; } break;
      case 'owns_violation': if (a) a.last = 'changed files it may not; undone'; break;
      case 'budget_hit': if (a) { a.state = 'warn'; a.last = 'paused: budget'; } break;
      case 'check_started': if (c) { c.state = 'active'; } break;
      case 'check_result':
        if (c) { c.state = e.ok ? 'pass' : 'fail'; c.loops.push(e.ok ? 'pass' : 'fail'); c.results.push(e); c.tokens += totalTok(e.usage); c.usd = (c.usd || 0) + (e.usd ?? (e.usage ? costOf(e.usage, e.model || 'haiku') : 0)); }
        else if (a && e.check === 'tests-exist') a.testsCheck = e;
        break;
      default: break;
    }
  }
  return st;
}

function dag(pipe, states) {
  const agents = pipe.agents || []; const checks = pipe.checks || [];
  const level = {};
  const lv = (id, seen = new Set()) => {
    if (level[id] != null) return level[id];
    if (seen.has(id)) return 0;
    seen.add(id);
    const a = agents.find((x) => x.id === id);
    const deps = (a?.after || []).filter((x) => agents.some((y) => y.id === x));
    level[id] = deps.length ? Math.max(...deps.map((x) => lv(x, seen))) + 2 : 0;
    return level[id];
  };
  agents.forEach((a) => lv(a.id));
  checks.forEach((c) => { level[c.id] = (level[c.feeds] ?? 0) + 1; });
  const cols = {};
  [...agents, ...checks].forEach((b) => { (cols[level[b.id]] = cols[level[b.id]] || []).push(b); });
  const W = 210, H = 104, GX = 46, GY = 18;
  const pos = {};
  const colKeys = Object.keys(cols).map(Number).sort((a, b) => a - b);
  colKeys.forEach((c, ci) => cols[c].forEach((b, r) => { pos[b.id] = { x: 10 + ci * (W + GX), y: 10 + r * (H + GY) }; }));
  const width = 20 + colKeys.length * (W + GX); const height = 20 + Math.max(1, ...Object.values(cols).map((x) => x.length)) * (H + GY);
  const wrap = h('div', { class: 'dag', style: { width: width + 'px', height: height + 'px' } });
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('class', 'edges'); svg.setAttribute('width', width); svg.setAttribute('height', height);
  let paths = '';
  const curve = (a, b) => `M${a.x + W} ${a.y + H / 2} C${a.x + W + 24} ${a.y + H / 2} ${b.x - 24} ${b.y + H / 2} ${b.x} ${b.y + H / 2}`;
  agents.forEach((a) => (a.after || []).forEach((x) => { if (pos[x]) paths += `<path d="${curve(pos[x], pos[a.id])}" class="${states[a.id]?.state === 'active' ? 'live' : ''}"/>`; }));
  checks.forEach((c) => { if (pos[c.feeds]) paths += `<path d="${curve(pos[c.feeds], pos[c.id])}" class="${states[c.id]?.state === 'fail' ? 'fail' : ''}"/>`; });
  svg.innerHTML = paths;
  wrap.append(svg);
  for (const b of [...agents, ...checks]) {
    const s = states[b.id] || {}; const p = pos[b.id];
    const isAgent = !!agents.find((x) => x.id === b.id);
    wrap.append(h('div', { class: `node ${isAgent ? 'agent' : 'check'} ${b.role === 'tests' ? 'tests' : ''} st-${s.state} ${UI.block === b.id ? 'sel' : ''}`,
      style: { left: p.x + 'px', top: p.y + 'px', width: W + 'px', height: H + 'px' }, onclick: () => { UI.block = b.id; render(); } },
    h('div', { class: 'nh' }, h('span', { class: 'kind' }, isAgent ? (b.role === 'tests' ? 'TESTS' : b.assignee === 'user' ? 'YOU' : 'AGENT') : (b.kind === 'script' ? 'SCRIPT' : 'REVIEW')),
      h('span', { class: 'nname' }, b.name || b.id)),
    h('div', { class: 'nb' },
      h('div', { class: 'mono small muted' }, isAgent ? (b.assignee === 'user' ? 'built by you' : `${b.model} · ${b.effort}`) : (b.kind === 'script' ? (b.run || []).join(', ') + ' · 0 tokens' : `${b.model} · ${b.effort}`)),
      h('div', { class: 'small nlast' }, s.state === 'active' ? h('span', { class: 'pulse' }, '● ') : null, s.last || (s.results?.length ? `${s.results.length} run(s)` : 'waiting')),
      h('div', { class: 'row small' }, h('div', { class: 'loops' }, (s.loops || []).map((x) => h('span', { class: x }))), h('div', { class: 'grow' }),
        (s.tokens || s.live) ? h('span', { class: 'mono', title: `${tok((s.tokens || 0) + (s.liveTok || 0))} tokens` }, usd((s.usd || 0) + (s.live || 0))) : null))));
  }
  return wrap;
}

function blockDetail(it, pipe, id, states, detail, editable, run) {
  const a = (pipe.agents || []).find((x) => x.id === id);
  const c = (pipe.checks || []).find((x) => x.id === id);
  const s = states[id] || {};
  const forbidden = (pipe.agents || []).filter((x) => x.role === 'tests').flatMap((x) => x.owns || []);
  const cap = D().status.usage.usd_block_cap;
  if (a) {
    const report = detail ? Object.entries(detail.reports || {}).filter(([k]) => k.startsWith(id + '-loop')).map(([, v]) => v).pop() : null;
    const k = (x) => `pl:${id}:${x}`;
    const running = s.state === 'active';
    return h('div', { class: 'col gap' },
      h('div', { class: 'card col' },
        h('div', { class: 'row' }, h('h2', { class: 'grow' }, `${a.id} · ${a.name}`), chip(s.state === 'pass' ? 'pass' : s.state === 'fail' ? 'fail' : s.state === 'active' ? 'active' : s.state === 'warn' ? 'warn' : 'idle', s.state === 'idle' ? 'waiting' : s.state),
          run ? askBtn(`${run.id}/${a.id}`) : null),
        h('div', { class: 'kvgrid' },
          kv('Task', (a.requirements || []).join(', ') || '–'),
          kv('Model', a.assignee === 'user' ? 'you build this block' : `${a.model} · ${a.effort}`),
          kv('Spend', h('span', null, h('b', null, usd((s.usd || 0) + (s.live || 0))), cap ? h('span', { class: 'muted' }, ` · cap ${usd(cap)} per loop`) : null,
            (s.tokens || s.liveTok) ? h('span', { class: 'muted small' }, ` · ${tok((s.tokens || 0) + (s.liveTok || 0))} tokens`) : null, hint(API_NOTE)))),
        section(k('setup'), 'Setup', () => h('div', { class: 'kvgrid' },
          kv('Role', a.role === 'tests' ? 'writes the tests before anything is built' : 'builds'),
          kv('Runs after', (a.after || []).join(', ') || 'first'),
          kv('May change', h('span', { class: 'mono small' }, (a.owns || []).join(', ') || 'any file')),
          a.role !== 'tests' && forbidden.length ? kv('May not change', h('span', { class: 'mono small' }, forbidden.join(', '))) : null,
          a.instructions ? kv('Your instructions', a.instructions) : null), { open: editable, cls: 'sub',
          actions: editable ? h('button', { class: 'btn sm', onclick: () => editBlock(it, a) }, 'Change') : null }),
        report?.explanation && deep('intermediate') ? section(k('said'), 'What it says it did', () => md(report.explanation), { open: false, cls: 'sub' }) : null,
        (report?.needs || []).length ? section(k('needs'), 'Needs from you', () => h('ul', null, report.needs.map((n) => h('li', null, h('b', null, n.what), n.why ? ' · ' + n.why : ''))),
          { cls: 'sub', badge: chip('warn', String(report.needs.length)) }) : null,
        section(k('act'), 'Activity', () => [s.activity?.length ? h('div', { class: 'log' }, s.activity.slice(-60).reverse().map((e) => h('div', { class: 'e2' }, h('span', { class: 'mono muted' }, clock(e.ts)), h('span', null, e.text))))
          : h('div', { class: 'muted' }, 'Nothing yet.'),
        detail && deep('expert') ? h('div', { class: 'row wrap mt' }, (detail.prompts || []).filter((p) => p.startsWith(a.id + '-')).map((p) =>
          h('button', { class: 'btn sm ghost', onclick: async () => modal(p, h('pre', { class: 'prompt' }, await getText(`/api/run/${detail.meta.id}/prompts/${p}`) || '')) }, p))) : null],
        { open: running, cls: 'sub', peek: s.last || '' })));
  }
  if (c) {
    const last = s.results?.[s.results.length - 1];
    return h('div', { class: 'card' },
      h('div', { class: 'row' }, h('h2', { class: 'grow' }, `${c.id} · ${c.name}`), last ? chip(last.ok ? 'pass' : 'fail', last.ok ? 'passing' : 'failing') : chip('idle', 'not run yet')),
      h('div', { class: 'kvgrid' },
        kv('Judges', c.feeds), kv('How', c.kind === 'script' ? `kit check ${(c.run || []).join(', ')}: a script, no tokens` : `a reviewer (${c.model}) reads the change`),
        kv('Criteria', (c.criteria || []).join(' ') || '–')),
      last ? h('div', null,
        h('div', { class: 'subhead' }, `Loop ${last.loop || ''} results`),
        h('table', { class: 't' }, h('tbody', null, Object.entries(last.criteria || {}).map(([k, v]) => h('tr', null, h('td', { class: 'mono' }, k), h('td', null, chip(v === 'passed' ? 'pass' : 'fail', v)))))),
        last.failed?.length ? h('div', { class: 'small' }, h('b', null, 'Failing: '), last.failed.join(', ')) : null,
        last.missing?.length ? h('div', { class: 'small' }, h('b', null, 'No test for: '), last.missing.join(', ')) : null,
        (last.errors || []).map((e) => h('div', { class: 'small bad-ink' }, e)),
        last.metrics && deep('intermediate') ? h('div', { class: 'kvgrid mt' }, Object.entries(last.metrics).map(([k, v]) => kv(k, String(v)))) : null,
        last.warnings ? h('div', { class: 'small mt' }, `${last.warnings} warning(s), ${last.new_warnings || 0} new (each new one is a decision for you)`) : null) : null);
  }
  return null;
}

function editBlock(it, a) {
  const model = h('select', { class: 'input' }, ['haiku', 'sonnet', 'opus', 'fable'].map((m) => h('option', { value: m, selected: a.model === m }, m)));
  const effort = h('select', { class: 'input' }, ['low', 'medium', 'high', 'xhigh', 'max'].map((m) => h('option', { value: m, selected: a.effort === m }, m)));
  const owns = h('textarea', { class: 'input', rows: 3, value: (a.owns || []).join('\n') });
  const instr = h('textarea', { class: 'input', rows: 4, value: a.instructions || '' });
  const who = h('select', { class: 'input' }, [['claude', 'Claude builds it'], ['user', 'I build it myself']].map(([v, l]) => h('option', { value: v, selected: (a.assignee || 'claude') === v }, l)));
  modal(`${a.id} · ${a.name}`, [h('label', { class: 'field' }, 'Who builds it', who), h('label', { class: 'field' }, 'Model', model), h('label', { class: 'field' }, 'Effort', effort),
    h('label', { class: 'field' }, 'Files it may change (globs, one per line)', owns), h('label', { class: 'field' }, 'Instructions (go into its prompt word for word)', instr)],
  (close) => [h('button', { class: 'btn primary', onclick: async () => {
    if (await api('/api/pipeline/block', { pipeline: it.pipeline, block: a.id, model: model.value, effort: effort.value, assignee: who.value,
      owns: owns.value.split('\n').map((x) => x.trim()).filter(Boolean), instructions: instr.value }, 'Saved')) close(); } }, 'Save')]);
}

const EVENT_TEXT = {
  run_started: 'Run started', runner_started: 'Runner started', runner_resumed: 'Runner resumed', runner_exited: 'Runner stopped: waiting for you',
  agent_started: (e) => `${e.agent} loop ${e.loop} started (${e.model})`, agent_finished: (e) => `${e.agent} finished loop ${e.loop} · ${usd(e.usd ?? costOf(e.usage, e.model))} (${tok(totalTok(e.usage))} tokens)`,
  agent_feedback: (e) => `${e.agent}: tests still failing, loop ${e.loop + 1}`, agent_done: (e) => `${e.agent} passed`, agent_failed: (e) => `${e.agent} failed: ${e.reason}`,
  agent_question: (e) => `${e.agent} asked you ${e.question}`, agent_unblocked: (e) => `${e.agent} got its answer`,
  check_result: (e) => `${e.check} on ${e.agent}: ${e.ok ? 'passing' : 'failing'}${e.failed?.length ? ' (' + e.failed.length + ' failing)' : ''}`,
  owns_violation: (e) => `${e.agent} changed ${e.files.join(', ')}; undone`, warning_new: (e) => `New warning ${e.tool_id} → ${e.decision}`,
  budget_hit: (e) => `Budget: ${e.message}`, waiting_on_user: (e) => `Waiting for you: ${e.message}`, merged: 'Work combined on the integration branch',
  run_finished: (e) => `Run finished: ${e.result}${e.reason ? ' · ' + e.reason : ''}`,
};
function runLog(detail) {
  const ev = detail.events.filter((e) => e.kind !== 'agent_activity' && e.kind !== 'check_started').slice(-80).reverse();
  return section('pl-log', `Run log · ${detail.meta.id}`, () =>
    h('div', { class: 'log' }, ev.map((e) => { const t = EVENT_TEXT[e.kind];
      return h('div', { class: 'e2' }, h('span', { class: 'mono muted' }, clock(e.ts)), h('span', null, typeof t === 'function' ? t(e) : t || e.kind)); })),
  { open: false, badge: ev.length });
}
