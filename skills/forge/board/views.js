/* Forge board v2 — Status, Plan, Decisions and Versions. */
'use strict';

// ---------------------------------------------------------------- Status
function viewStatus() {
  const d = D(); const s = d.status; const it = currentIt();
  const v = versionOf(UI.version);
  const u = s.usage;
  return h('div', { class: 'col gap' },
    h('div', { class: 'toolbar' }, h('h1', null, 'Status'), h('span', { class: 'muted' }, `${v.label || ''} ${v.name || ''}`),
      h('div', { class: 'grow' }), askBtn(null, 'Ask about the project')),
    v.goal ? h('div', { class: 'goal' }, v.goal) : null,
    it ? iterationCard(it) : h('div', { class: 'card' }, h('h2', null, 'No iteration yet'),
      h('p', { class: 'muted' }, 'Describe the first feature you want. Claude drafts the requirement, the design and the pipeline; you review them before anything is built.')),
    actionList(),
    newIterationCard(),
    h('div', { class: 'tiles' },
      meterTile('This iteration', u.iteration_weighted, u.per_iteration),
      meterTile(`Version ${s.label || ''}`, u.version_weighted, u.per_version),
      h('div', { class: 'tile' }, h('div', { class: 'k' }, 'All tokens (version)'), h('div', { class: 'v' }, tok(u.version_total)),
        h('div', { class: 's' }, 'budgets count cost-weighted tokens: cache reads at 0.1×, output at 5×')),
      h('div', { class: 'tile' }, h('div', { class: 'k' }, 'Iterations'), h('div', { class: 'v' }, s.iterations),
        h('div', { class: 's' }, Object.entries(s.steps).map(([k, n]) => `${n} ${STEP_LABEL[k] || k}`).join(' · ') || '–'))),
    recentNotes());
}

function meterTile(label, used, cap) {
  const pct = cap ? Math.min(100, Math.round(100 * used / cap)) : 0;
  return h('div', { class: 'tile' }, h('div', { class: 'k' }, label + ' · tokens'), h('div', { class: 'v' }, tok(used)),
    h('div', { class: 's' }, cap ? `of ${tok(cap)} budget (${pct}%)` : 'no budget set'),
    cap ? h('div', { class: 'meter' }, h('div', { class: 'fill' + (pct > 90 ? ' fail' : pct > 70 ? ' warn' : ''), style: { width: pct + '%' } })) : null);
}

function stepBar(step) {
  const i = STEPS.indexOf(step);
  return h('div', { class: 'stepbar' }, STEPS.slice(0, 5).map((x, k) => h('span', {
    class: k < i || step === 'done' ? 'done' : k === i ? 'now' : '' }, STEP_LABEL[x])));
}

function iterationCard(it) {
  const run = latestRunOf(it);
  return h('div', { class: 'card' },
    h('div', { class: 'row wrap' }, h('h2', { class: 'grow' }, `${it.id} · ${it.title}`), chip(STEP_STATE[it.step], STEP_LABEL[it.step])),
    stepBar(it.step),
    h('div', { class: 'row wrap mt' }, nextStepFor(it, run)),
    run ? h('div', { class: 'muted small mt' }, `Last build ${run.id}: `, chip(RUN_STATE[run.state] || 'idle', run.state),
      run.started ? h('span', null, ' started ', h('span', { 'data-since': run.started }, rel(run.started))) : null) : null);
}

function latestRunOf(it) {
  const id = (it.runs || [])[it.runs?.length - 1];
  return id ? D().runs.find((r) => r.id === id) : null;
}

function nextStepFor(it, run) {
  const kit = D().kit;
  switch (it.step) {
    case 'spec':
      return [jobChip(`draft:${it.id}`, 'Claude is drafting') || h('button', { class: 'btn primary', onclick: () => api('/api/it/draft', { id: it.id }, 'Drafting…') }, 'Draft with Claude'),
        h('span', { class: 'muted small' }, 'Claude writes the requirement, the design, the decisions and the pipeline for you to review.')];
    case 'design':
      return [h('button', { class: 'btn primary', onclick: () => { UI.it = it.id; location.hash = 'plan'; } }, 'Review the design'),
        h('span', { class: 'muted small' }, 'Read it, decide what is yours to decide, then approve to build.')];
    case 'build':
      if (run && run.state === 'fail') return [
        h('button', { class: 'btn primary', title: 'Finished agents keep their work; failed ones try again', onclick: () => api('/api/run/resume', { run: run.id }, 'Continuing') }, 'Continue this run'),
        h('button', { class: 'btn', onclick: () => api('/api/run/start', { id: it.id }, 'Build started') }, 'Build again from scratch')];
      if (!run) return h('button', { class: 'btn primary', onclick: () => api('/api/run/start', { id: it.id }, 'Build started') }, 'Build');
      if (run.state === 'waiting' || run.state === 'stopped') return h('button', { class: 'btn primary', onclick: () => api('/api/run/resume', { run: run.id }, 'Resumed') }, 'Resume the build');
      return h('button', { class: 'btn', onclick: () => { UI.it = it.id; location.hash = 'pipeline'; } }, 'Watch it in the pipeline');
    case 'validate':
      return [h('button', { class: 'btn primary', onclick: () => validateDialog(it) }, 'Try it and decide'),
        kit?.validation_media?.length ? h('span', { class: 'muted small' }, 'How to try it: ' + kit.validation_media.join(' · ')) : null];
    case 'review':
      return jobChip(`review:${it.id}`, 'Claude is explaining the build')
        || h('button', { class: 'btn primary', onclick: () => api('/api/it/review', { id: it.id }, 'Explaining…') }, 'Explain the build');
    case 'done':
      return [h('span', { class: 'muted' }, 'Done. Its explanation is in How it works.'),
        h('button', { class: 'btn sm', onclick: () => { UI.it = it.id; location.hash = 'plan'; } }, 'Open')];
    default: return null;
  }
}

function validateDialog(it) {
  const run = latestRunOf(it);
  const wt = run?.integration?.worktree;
  const issue = h('textarea', { class: 'input', rows: 3, placeholder: 'What is wrong, in your words (it becomes an issue and the next fix iteration)' });
  modal(`Try ${it.id} · ${it.title}`, [
    h('p', null, 'The build is ready on its own branch. Try it, then accept it (it is merged into your branch) or report what is wrong.'),
    wt ? h('div', null, h('div', { class: 'muted small' }, 'Built version, ready to try in:'), h('code', { class: 'cmd' }, wt)) : null,
    D().kit?.validation_media?.length ? h('ul', null, D().kit.validation_media.map((m) => h('li', null, m))) : null,
    h('label', { class: 'field' }, 'Report a problem', issue),
  ], (close) => [
    h('button', { class: 'btn', onclick: async () => { if (!issue.value.trim()) { toast('Describe the problem first', true); return; }
      if (await api('/api/it/validate', { id: it.id, issue: issue.value }, 'Problem recorded')) close(); } }, 'Report the problem'),
    h('button', { class: 'btn primary', onclick: async () => { if (await api('/api/it/validate', { id: it.id, ok: true }, 'Accepted and merged')) close(); } }, 'Accept'),
  ]);
}

function actionList() {
  const acts = D().status.actions;
  if (!acts.length) return h('div', { class: 'next' }, h('b', null, 'Nothing is waiting on you. '), D().status.next);
  return h('div', { class: 'card action-card' },
    h('h2', null, 'Action required'),
    h('div', { class: 'col' }, acts.map(actionRow)));
}

function actionRow(a) {
  const d = D();
  const row = (body, ...btns) => h('div', { class: 'action' }, h('div', { class: 'grow' }, chip('warn', a.kind), ' ', body), ...btns);
  if (a.kind === 'question') {
    const key = `ans:${a.ref}:${a.id}`;
    const f = draftField(key, { placeholder: 'Your answer' });
    return h('div', { class: 'action col' }, h('div', null, chip('warn', 'question'), ` ${a.ref} · ${a.text}`),
      h('div', { class: 'row' }, f, h('button', { class: 'btn primary', onclick: () => {
        const t = takeDraft(key); if (!t) return toast('Write an answer first', true);
        api('/api/it/answer', { id: a.ref, question: a.id, text: t }, 'Answered; the build resumes'); } }, 'Answer')));
  }
  if (a.kind === 'warning' || a.kind === 'decision') {
    return row(`${a.ref} · ${a.text}`, h('button', { class: 'btn sm', onclick: () => { UI.decSel = a.ref; location.hash = 'decisions'; } }, 'Decide'));
  }
  if (a.kind === 'approval') return row(a.text, h('button', { class: 'btn sm', onclick: () => { UI.it = a.ref; location.hash = 'plan'; } }, 'Review'));
  if (a.kind === 'validation') return row(a.text, h('button', { class: 'btn sm', onclick: () => validateDialog(d.iterations[a.ref]) }, 'Try it'));
  if (a.kind === 'budget') {
    return row(a.text, h('button', { class: 'btn sm', onclick: budgetDialog }, 'Change budget'),
      h('button', { class: 'btn sm', onclick: () => api('/api/run/resume', { run: a.ref }, 'Resumed') }, 'Resume'));
  }
  if (a.kind === 'issue') {
    return row(`${a.ref} · ${a.text}`, h('button', { class: 'btn sm', onclick: () =>
      api('/api/it/new', { description: `Fix: ${a.text}`, title: `Fix ${a.ref}`, fix: [a.ref] }, 'Fix iteration created; Claude is drafting it') }, 'Plan a fix'));
  }
  return row(`${a.ref} · ${a.text}`, a.action === 'resume' ? h('button', { class: 'btn sm', onclick: () => api('/api/run/resume', { run: a.ref }, 'Resumed') }, 'Resume') : null);
}

function budgetDialog() {
  const b = D().config.budget || {};
  const pi = h('input', { class: 'input', type: 'number', value: b.per_iteration || '' });
  const pv = h('input', { class: 'input', type: 'number', value: b.per_version || '' });
  const ml = h('input', { class: 'input', type: 'number', value: b.max_loops || 3 });
  modal('Budget', [h('p', { class: 'muted' }, 'Forge checks the budget before starting each block and pauses when the next one would cross it. Tokens are raw (cache reads included).'),
    h('label', { class: 'field' }, 'Per iteration (tokens)', pi), h('label', { class: 'field' }, 'Per version (tokens)', pv),
    h('label', { class: 'field' }, 'Loops per builder', ml)],
  (close) => [h('button', { class: 'btn primary', onclick: async () => { if (await api('/api/budget', { per_iteration: pi.value, per_version: pv.value, max_loops: ml.value }, 'Budget saved')) close(); } }, 'Save')]);
}

function newIterationCard() {
  const v = versionOf(UI.version);
  if (['closed', 'abandoned'].includes(v.status)) return null;
  const f = draftField('newit', { rows: 3, placeholder: 'The next feature, in your words. Example: "When I hover a country its border lights up and its name shows; it goes away when I leave, even moving fast."' });
  return h('div', { class: 'card' }, h('h2', null, 'Next feature'), f,
    h('div', { class: 'row mt' }, h('div', { class: 'grow muted small' }, 'Claude drafts it; nothing is built until you approve the design.'),
      h('button', { class: 'btn primary', onclick: () => { const t = takeDraft('newit'); if (!t) return toast('Describe the feature first', true);
        api('/api/it/new', { description: t }, (r) => `${r.id} created; Claude is drafting it`); } }, 'Create and draft')));
}

function recentNotes() {
  const notes = Object.values(D().notes).slice(-5).reverse();
  if (!notes.length) return null;
  return h('div', { class: 'card' }, h('h2', null, 'Recent consultations'),
    h('div', { class: 'feed' }, notes.map((n) => h('div', { class: 'item click', onclick: () => showNote(n.id) },
      h('span', { class: 'when' }, n.date), h('span', { class: 'mono' }, n.id), h('span', { class: 'grow' }, n.summary)))));
}

// ---------------------------------------------------------------- Plan
function viewPlan() {
  const its = itsOf(UI.version);
  const it = currentIt();
  return h('div', { class: 'split' },
    h('div', { class: 'list-pane' },
      h('div', { class: 'row' }, h('h2', { class: 'grow' }, 'Iterations'), h('button', { class: 'btn sm', onclick: () => { location.hash = 'status'; setTimeout(() => $('#main textarea')?.focus(), 50); } }, 'New')),
      its.length ? its.map((x) => h('div', { class: 'li' + (it && x.id === it.id ? ' on' : ''), onclick: () => { UI.it = x.id; render(); } },
        h('div', { class: 'row' }, h('span', { class: 'mono small' }, x.id), h('div', { class: 'grow' }), chip(STEP_STATE[x.step], STEP_LABEL[x.step])),
        h('div', null, x.title), x.legacy ? h('div', { class: 'muted small' }, 'from Forge v1') : null))
        : h('div', { class: 'empty' }, 'No iterations in this version yet.'),
      issuesList()),
    h('div', { class: 'detail-pane' }, it ? iterationDetail(it) : h('div', { class: 'empty' }, 'Select an iteration.')));
}

function issuesList() {
  const iss = Object.values(D().issues).filter((x) => x.version === UI.version);
  if (!iss.length) return null;
  return h('div', { class: 'mt' }, h('div', { class: 'subhead' }, 'Issues'), iss.map((x) => h('div', { class: 'li' },
    h('div', { class: 'row' }, h('span', { class: 'mono small' }, x.id), h('div', { class: 'grow' }), chip(x.status === 'open' ? 'warn' : x.status === 'fixed' ? 'pass' : 'idle', x.status)),
    h('div', { class: 'small' }, x.text))));
}

function iterationDetail(it) {
  const d = D();
  const editable = ['spec', 'design'].includes(it.step);
  const pipe = it.pipeline ? d.pipelines[it.pipeline] : null;
  const decs = (it.decisions || []).map((x) => d.decisions[x]).filter(Boolean);
  const openUser = decs.filter((x) => x.status === 'open' && x.kind === 'user');
  return h('div', { class: 'col gap' },
    h('div', { class: 'row wrap' }, h('h1', { class: 'grow' }, `${it.id} · ${it.title}`), chip(STEP_STATE[it.step], STEP_LABEL[it.step]), askBtn(it.id)),
    stepBar(it.step),
    it.description ? h('div', { class: 'quote' }, h('div', { class: 'muted small' }, 'What you asked for'), it.description) : null,
    h('div', { class: 'row wrap' }, nextStepFor(it, latestRunOf(it)), jobChip(`draft:${it.id}`, 'Claude is drafting')),
    (it.requirements || []).map((r) => reqCard(d.requirements[r], editable)),
    it.design ? designCard(it) : null,
    decs.length ? h('div', { class: 'card' }, h('h2', null, 'Decisions'), decisionTable(decs, true)) : null,
    pipe && deep('intermediate') ? pipelineSummary(it, pipe) : null,
    it.step === 'design' ? h('div', { class: 'card approve' },
      h('div', { class: 'grow' }, openUser.length ? `Decide ${openUser.map((x) => x.id).join(', ')} first.` :
        pipe?.check?.errors?.length ? `The pipeline has problems: ${pipe.check.errors.join('; ')}` : 'Approve the requirement, the design and the pipeline as they are. Nothing is built before this.'),
      h('button', { class: 'btn', onclick: () => api('/api/it/draft', { id: it.id }, 'Redrafting…') }, 'Redraft'),
      h('button', { class: 'btn primary', disabled: !!openUser.length || !!pipe?.check?.errors?.length,
        onclick: () => api('/api/it/approve', { id: it.id, build: true }, 'Approved; the build started') }, 'Approve and build')) : null,
    it.explanation ? h('div', { class: 'card' }, h('h2', null, 'How it was built'), md(it.explanation),
      (it.deviations || []).length ? h('div', null, h('div', { class: 'subhead' }, 'Where it departs from the design'), h('ul', null, it.deviations.map((x) => h('li', null, x)))) : null) : null,
    (it.questions || []).length ? h('div', { class: 'card' }, h('h2', null, 'Questions from the agents'),
      it.questions.map((q) => h('div', { class: 'note2' }, h('b', null, `${q.id} · ${q.agent}: `), q.text, h('div', { class: q.answer ? 'resolved' : 'muted' }, q.answer ? '→ ' + q.answer : 'waiting for your answer (Status)')))) : null,
    !['done', 'dropped'].includes(it.step) && !it.legacy ? h('div', { class: 'row' }, h('div', { class: 'grow' }),
      h('button', { class: 'btn sm ghost danger', onclick: () => dropDialog(it) }, 'Drop this iteration')) : null);
}

function dropDialog(it) {
  const why = h('input', { class: 'input', placeholder: 'Why' });
  modal(`Drop ${it.id}?`, [h('p', null, 'Its requirements are marked dropped; nothing is deleted.'), why],
    (close) => [h('button', { class: 'btn danger', onclick: async () => { if (!why.value.trim()) return toast('Say why', true);
      if (await api('/api/it/drop', { id: it.id, reason: why.value }, 'Dropped')) close(); } }, 'Drop')]);
}

function reqCard(r, editable) {
  if (!r) return null;
  return h('div', { class: 'card' },
    h('div', { class: 'row' }, h('h2', { class: 'grow' }, `${r.id} · ${r.title}`), chip(r.status === 'passing' ? 'pass' : r.status === 'failing' ? 'fail' : 'idle', r.status),
      editable ? h('button', { class: 'btn sm', onclick: () => editReq(r) }, 'Edit') : null, askBtn(r.id)),
    r.description ? h('p', { class: 'ink2' }, r.description) : null,
    h('div', { class: 'subhead' }, 'Acceptance criteria'),
    h('table', { class: 't' }, h('tbody', null, (r.acceptance || []).map((c) => h('tr', null,
      h('td', { class: 'mono nowrap' }, c.id), h('td', null, c.text),
      h('td', { class: 'nowrap' }, chip('idle', c.check === 'test' ? 'automated test' : c.check === 'manual' ? 'you try it' : 'code review')))))));
}

function editReq(r) {
  const title = h('input', { class: 'input', value: r.title });
  const desc = h('textarea', { class: 'input', rows: 3, value: r.description || '' });
  const crit = h('textarea', { class: 'input', rows: 6, value: (r.acceptance || []).map((c) => `${c.check}: ${c.text}`).join('\n') });
  modal(`Edit ${r.id}`, [h('label', { class: 'field' }, 'Title', title), h('label', { class: 'field' }, 'Description', desc),
    h('label', { class: 'field' }, 'Criteria, one per line: "test: …", "manual: …" or "review: …"', crit)],
  (close) => [h('button', { class: 'btn primary', onclick: async () => {
    const acceptance = crit.value.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
      const m = l.match(/^(test|manual|review):\s*(.*)$/); return m ? { check: m[1], text: m[2] } : { check: 'test', text: l }; });
    if (await api('/api/req/edit', { id: r.id, title: title.value, description: desc.value, acceptance }, 'Saved')) close(); } }, 'Save')]);
}

function designCard(it) {
  const ds = it.design;
  return h('div', { class: 'card' },
    h('div', { class: 'row' }, h('h2', { class: 'grow' }, 'How it will work'), askBtn(it.id, 'Ask about the design')),
    h('p', null, ds.summary),
    ds.diagram?.nodes?.length ? flowDiagram(ds.diagram) : null,
    ds.approach && deep('intermediate') ? md(ds.approach) : null,
    ds.files?.length && deep('intermediate') ? h('div', null, h('div', { class: 'subhead' }, 'Files'),
      h('div', { class: 'files' }, ds.files.map((f) => h('div', { class: f.change === 'new' ? 'new' : f.change === 'delete' ? 'del' : 'mod' },
        `${f.change === 'new' ? '+' : f.change === 'delete' ? '−' : '~'} ${f.path}`, f.note ? h('span', { class: 'muted' }, '  ' + f.note) : null)))) : null,
    ds.tests?.length && deep('expert') ? h('div', null, h('div', { class: 'subhead' }, 'Planned tests'), h('ul', { class: 'mono small' }, ds.tests.map((t) => h('li', null, t)))) : null);
}

// a left-to-right flow of the design's parts (layered by the edges)
function flowDiagram(g) {
  const nodes = g.nodes || []; const edges = g.edges || [];
  const level = {}; nodes.forEach((n) => { level[n.id] = 0; });
  for (let i = 0; i < nodes.length; i++) edges.forEach((e) => { if (level[e.from] != null && level[e.to] != null && level[e.to] <= level[e.from]) level[e.to] = level[e.from] + 1; });
  const cols = {}; nodes.forEach((n) => { (cols[level[n.id]] = cols[level[n.id]] || []).push(n); });
  const W = 170, H = 46, GX = 70, GY = 22;
  const pos = {};
  Object.entries(cols).forEach(([c, ns]) => ns.forEach((n, r) => { pos[n.id] = { x: 10 + c * (W + GX), y: 10 + r * (H + GY) }; }));
  const width = 20 + Object.keys(cols).length * (W + GX); const height = 20 + Math.max(...Object.values(cols).map((x) => x.length)) * (H + GY);
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`); svg.setAttribute('class', 'flow'); svg.setAttribute('role', 'img');
  svg.style.maxWidth = width + 'px';
  let html = '<defs><marker id="fa" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" class="ah"/></marker></defs>';
  const esc = (s) => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;');
  edges.forEach((e) => { const a = pos[e.from], b = pos[e.to]; if (!a || !b) return;
    const x1 = a.x + W, y1 = a.y + H / 2, x2 = b.x - 4, y2 = b.y + H / 2;
    html += `<path d="M${x1} ${y1} C${x1 + 35} ${y1} ${x2 - 35} ${y2} ${x2} ${y2}" class="fe" marker-end="url(#fa)"/>`;
    if (e.label) html += `<text x="${(x1 + x2) / 2}" y="${(y1 + y2) / 2 - 6}" class="fl" text-anchor="middle">${esc(e.label).slice(0, 26)}</text>`; });
  nodes.forEach((n) => { const p = pos[n.id];
    html += `<rect x="${p.x}" y="${p.y}" width="${W}" height="${H}" rx="8" class="fn"/><text x="${p.x + W / 2}" y="${p.y + H / 2 + 4}" text-anchor="middle" class="ft">${esc(n.label || n.id).slice(0, 24)}</text>`; });
  svg.innerHTML = html;
  return h('div', { class: 'flow-wrap' }, svg);
}

function pipelineSummary(it, pipe) {
  const est = D().kit ? estimateFor(pipe.doc) : null;
  return h('div', { class: 'card' },
    h('div', { class: 'row' }, h('h2', { class: 'grow' }, `Pipeline · template ${pipe.doc.template}`),
      est ? h('span', { class: 'muted small' }, `estimated ${tok(est)} tokens`) : null,
      h('button', { class: 'btn sm', onclick: () => { UI.it = it.id; location.hash = 'pipeline'; } }, 'Open')),
    h('table', { class: 't' }, h('tbody', null,
      (pipe.doc.agents || []).map((a) => h('tr', null, h('td', { class: 'mono' }, a.id), h('td', null, a.name), h('td', null, a.role === 'tests' ? 'writes the tests' : 'builds'),
        h('td', { class: 'mono small' }, a.assignee === 'user' ? 'you' : `${a.model} · ${a.effort}`), h('td', { class: 'mono small' }, (a.owns || []).join(', ') || 'any file'),
        h('td', { class: 'small muted' }, a.after?.length ? 'after ' + a.after.join(', ') : 'first'))),
      (pipe.doc.checks || []).map((c) => h('tr', null, h('td', { class: 'mono' }, c.id), h('td', null, c.name),
        h('td', null, c.kind === 'script' ? 'script (no tokens)' : 'review'), h('td', { class: 'mono small' }, (c.run || []).join(', ') || c.model),
        h('td', { class: 'small' }, (c.criteria || []).join(' ')), h('td', { class: 'small muted' }, 'judges ' + c.feeds))))),
    pipe.check.warnings.length ? h('div', { class: 'small warn-ink' }, pipe.check.warnings.join(' · ')) : null);
}
function estimateFor(doc) {
  const est = D().kit?.estimates || {};
  const e = { tests: 40000, build: 60000, review: 8000, ...(D().config.kit?.estimates || {}) };
  return (doc.agents || []).reduce((s, a) => s + (a.assignee === 'user' ? 0 : (est[a.role || 'build'] || e[a.role || 'build'] || 50000)), 0)
    + (doc.checks || []).filter((c) => c.kind === 'review').length * (e.review || 8000);
}

// ---------------------------------------------------------------- Decisions
function viewDecisions() {
  const d = D(); const f = UI.decFilter;
  let decs = Object.values(d.decisions);
  if (UI.version) decs = decs.filter((x) => !x.version || x.version === UI.version || f.iteration === 'any');
  if (f.kind !== 'all') decs = decs.filter((x) => x.kind === f.kind);
  if (f.status !== 'all') decs = decs.filter((x) => x.status === f.status);
  if (f.iteration !== 'all' && f.iteration !== 'any') decs = decs.filter((x) => x.iteration === f.iteration);
  const sel = UI.decSel && d.decisions[UI.decSel];
  const seg = (key, opts) => h('div', { class: 'seg' }, opts.map(([v, l]) => h('button', { class: f[key] === v ? 'on' : '', onclick: () => { f[key] = v; render(); } }, l)));
  return h('div', { class: 'col gap' },
    h('div', { class: 'toolbar' }, h('h1', null, 'Decisions'), h('span', { class: 'muted' }, `version ${versionOf(UI.version).label || ''}`), h('div', { class: 'grow' }),
      seg('kind', [['all', 'All'], ['user', 'Yours'], ['implementation', 'Implementation'], ['warning', 'Warnings']]),
      seg('status', [['all', 'Any'], ['open', 'Open'], ['decided', 'Decided'], ['superseded', 'Replaced']]),
      h('select', { class: 'input', style: { width: 'auto' }, onchange: (e) => { f.iteration = e.target.value; render(); } },
        h('option', { value: 'all', selected: f.iteration === 'all' }, 'All iterations'),
        h('option', { value: 'any', selected: f.iteration === 'any' }, 'All versions'),
        itsOf(UI.version).map((x) => h('option', { value: x.id, selected: f.iteration === x.id }, `${x.id} ${x.title}`)))),
    h('p', { class: 'muted small' }, 'Yours: they change what can be seen from outside the product (behaviour, interfaces, performance, cost, anything irreversible). Implementation: how the result is reached; Claude decided them with a reason and you can reopen any of them. Warnings: each one you accept is recorded with your reason.'),
    h('div', { class: 'split' },
      h('div', { class: 'list-pane wide' }, decs.length ? decisionTable(decs) : h('div', { class: 'empty' }, 'No decisions match.')),
      h('div', { class: 'detail-pane' }, sel ? decisionDetail(sel) : h('div', { class: 'empty' }, 'Select a decision to see its options, history and the consultations about it.'))));
}

function decisionTable(decs, compact) {
  const d = D();
  return h('table', { class: 't' }, h('thead', null, h('tr', null, ['ID', 'Question', 'Resolution', 'Type'].filter(Boolean).map((x) => h('th', null, x)))),
    h('tbody', null, decs.map((x) => {
      const opt = (x.options || []).find((o) => o.key === x.chosen);
      return h('tr', { class: 'click' + (UI.decSel === x.id ? ' sel' : ''), onclick: () => { UI.decSel = x.id; if (compact) location.hash = 'decisions'; render(); } },
        h('td', { class: 'mono nowrap' }, x.id), h('td', null, x.title),
        h('td', null, x.status === 'open' ? chip('warn', 'open') : x.status === 'superseded' ? chip('idle', 'replaced' + (x.superseded_by ? ' by ' + x.superseded_by : '')) : (opt?.name || x.chosen)),
        h('td', null, chip(x.kind === 'user' ? 'active' : x.kind === 'warning' ? 'warn' : 'idle', (x.decided_by === 'claude' ? 'Claude · ' : '') + KIND_LABEL[x.kind])));
    })));
}

function decisionDetail(x) {
  const d = D();
  const notes = Object.values(d.notes).filter((n) => n.ref === x.id || (n.refs || []).includes(x.id));
  const key = `why:${x.id}`;
  const why = draftField(key, { rows: 2, placeholder: x.kind === 'warning' ? 'Why it is acceptable (or what the fix should do)' : 'Why, in your words' });
  const exp = x.kind === 'warning' ? h('input', { class: 'input', placeholder: 'Look at it again at version… (optional, e.g. 3.3)' }) : null;
  let pick = x.chosen;
  const opts = h('table', { class: 't opts' }, h('tbody', null, (x.options || []).map((o) => h('tr', {
    class: (o.key === x.chosen ? 'chosen' : '') + (x.status === 'open' ? ' click' : ''),
    onclick: x.status === 'open' ? (e) => { pick = o.key; e.currentTarget.parentElement.querySelectorAll('tr').forEach((r) => r.classList.remove('sel')); e.currentTarget.classList.add('sel'); } : null },
  h('td', { class: 'mono' }, o.key), h('td', null, h('b', null, o.name), o.summary ? h('div', { class: 'small ink2' }, o.summary) : null),
  h('td', { class: 'small' }, (o.pros || []).length ? h('ul', null, o.pros.map((p) => h('li', null, '+ ' + p))) : null),
  h('td', { class: 'small' }, (o.cons || []).length ? h('ul', null, o.cons.map((p) => h('li', null, '− ' + p))) : null)))));
  return h('div', { class: 'col gap' },
    h('div', { class: 'row' }, h('h2', { class: 'grow' }, `${x.id} · ${x.title}`), askBtn(x.id)),
    h('div', { class: 'row wrap small muted' }, chip(x.kind === 'user' ? 'active' : x.kind === 'warning' ? 'warn' : 'idle', KIND_LABEL[x.kind]),
      x.iteration ? h('span', null, 'from ', x.iteration) : null, x.version ? h('span', null, ' · ', x.version) : null, x.date ? h('span', null, ' · ' + x.date) : null),
    x.context ? h('div', { class: 'ink2' }, x.context) : null,
    x.warning && deep('intermediate') ? h('div', { class: 'mono small' }, `${x.warning.tool_id} · ${x.warning.file || ''}${x.warning.line ? ':' + x.warning.line : ''}`) : null,
    opts,
    x.status === 'decided' ? h('div', { class: 'resolved-box' }, h('b', null, (x.decided_by === 'claude' ? 'Claude chose ' : 'You chose ') + x.chosen + ': '), x.rationale,
      x.expires ? h('div', { class: 'small' }, 'To look at again at version ' + x.expires) : null) : null,
    x.status === 'open' ? h('div', { class: 'col' }, why, exp,
      h('div', { class: 'row' }, h('div', { class: 'grow muted small' }, 'Pick an option above, then say why.'),
        h('button', { class: 'btn primary', onclick: () => {
          const w = (UI.drafts[key] || '').trim(); if (!pick) return toast('Pick an option first', true); if (!w) return toast('Say why', true);
          api('/api/decide', { id: x.id, choice: pick, why: w, expires: exp?.value || undefined }, 'Decided').then((r) => { if (r) delete UI.drafts[key]; }); } }, 'Decide'))) : null,
    x.status === 'decided' ? h('div', { class: 'row' }, h('div', { class: 'grow' }), h('button', { class: 'btn sm', onclick: () => {
      const why2 = h('input', { class: 'input', placeholder: 'Why reopen it' });
      modal(`Reopen ${x.id}?`, [h('p', null, 'It becomes yours to decide; the current choice is kept in its history.'), why2],
        (close) => [h('button', { class: 'btn primary', onclick: async () => { if (await api('/api/reopen', { id: x.id, reason: why2.value }, 'Reopened')) close(); } }, 'Reopen')]);
    } }, 'Reopen')) : null,
    (x.history || []).length ? h('div', null, h('div', { class: 'subhead' }, 'History'), x.history.map((p) => h('div', { class: 'dec-prev small' },
      `${p.date || ''}: ${p.chosen} (${p.decided_by || '?'}) · ${p.rationale || ''}`, p.reopened ? ` · reopened ${p.reopened}${p.reason ? ': ' + p.reason : ''}` : ''))) : null,
    notes.length ? h('div', null, h('div', { class: 'subhead' }, 'Consultations'), notes.map((n) => h('div', { class: 'small click', onclick: () => showNote(n.id) }, h('span', { class: 'mono' }, n.id), ' ', n.summary))) : null);
}

// ---------------------------------------------------------------- Versions
function viewVersions() {
  const d = D();
  const vs = Object.values(d.versions);
  const sel = d.versions[UI.verSel] || versionOf(UI.version);
  return h('div', { class: 'col gap' },
    h('div', { class: 'toolbar' }, h('h1', null, 'Versions'), h('div', { class: 'grow' }),
      h('button', { class: 'btn sm', onclick: budgetDialog }, 'Budget'),
      h('button', { class: 'btn sm', onclick: newVersionDialog }, 'New version')),
    h('div', { class: 'vtl' }, vs.map((v) => h('button', { class: 'vchip' + (v.id === sel.id ? ' on' : '') + (v.status === 'active' ? ' cur' : ''),
      onclick: () => { UI.verSel = v.id; render(); } }, `${v.label || v.id}`, h('span', { class: 'muted small' }, ' ' + v.status)))),
    versionCard(sel),
    kitCard(),
    legacyRuns());
}

function versionCard(v) {
  const d = D();
  const its = itsOf(v.id);
  const decs = Object.values(d.decisions).filter((x) => x.version === v.id);
  const notes = Object.values(d.notes).filter((x) => x.version === v.id);
  const tag = `v${v.label || v.id}`;
  const hasTag = d.tags.includes(tag);
  const usage = v.id === d.status.version ? d.status.usage.version_total : null;
  return h('div', { class: 'card' },
    h('div', { class: 'row' }, h('h2', { class: 'grow' }, `${v.label || v.id} · ${v.name || ''}`), chip(v.status === 'closed' ? 'pass' : v.status === 'active' ? 'active' : 'idle', v.status), askBtn(v.id)),
    v.goal ? h('p', { class: 'ink2' }, v.goal) : null,
    h('div', { class: 'kvgrid' },
      kv('Iterations', `${its.length} (${its.filter((x) => x.step === 'done').length} done)`),
      kv('Decisions', `${decs.length}: ${decs.filter((x) => x.kind === 'user').length} yours, ${decs.filter((x) => x.kind === 'implementation').length} implementation, ${decs.filter((x) => x.kind === 'warning').length} warnings`),
      kv('Consultations', `${notes.length} note(s)`),
      usage != null ? kv('Tokens', tok(usage)) : null,
      kv('Dates', `${v.dates?.created || ''}${v.dates?.closed ? ' → ' + v.dates.closed : ''}`),
      v.product_commit ? kv('Product at', h('span', { class: 'mono' }, v.product_commit.slice(0, 10))) : null,
      hasTag ? kv('Ledger tag', h('span', { class: 'mono' }, tag)) : null),
    h('div', { class: 'subhead' }, 'Iterations'),
    its.length ? h('table', { class: 't' }, h('tbody', null, its.map((x) => h('tr', { class: 'click', onclick: () => { UI.it = x.id; UI.version = v.id; location.hash = 'plan'; } },
      h('td', { class: 'mono' }, x.id), h('td', null, x.title), h('td', null, chip(STEP_STATE[x.step], STEP_LABEL[x.step])))))) : h('div', { class: 'muted' }, 'None.'),
    h('div', { class: 'row wrap mt' },
      h('button', { class: 'btn sm', onclick: () => { UI.version = v.id; UI.decFilter = { kind: 'all', status: 'all', iteration: 'all' }; location.hash = 'decisions'; } }, `Decisions of ${v.label}`),
      hasTag ? h('button', { class: 'btn sm', onclick: () => { UI.docTag = tag; location.hash = 'how'; } }, `How it worked in ${v.label}`) : null,
      compareControl(v),
      v.status !== 'closed' ? h('button', { class: 'btn sm', onclick: () => api('/api/version/close', { id: v.id }, (r) => `Closed and tagged ${r.tag}`) }, 'Close this version') : null),
    UI.compare ? compareView(UI.compare) : null);
}
const kv = (k, v) => h('div', { class: 'kvi' }, h('div', { class: 'k' }, k), h('div', null, v));

function compareControl(v) {
  const tags = D().tags.filter((t) => t !== `v${v.label}`);
  if (!tags.length) return null;
  return h('select', { class: 'input', style: { width: 'auto' }, onchange: async (e) => {
    if (!e.target.value) { UI.compare = null; render(); return; }
    const [a, b] = await Promise.all([getJson('/api/at/' + e.target.value), D().tags.includes(`v${v.label}`) ? getJson('/api/at/v' + v.label) : Promise.resolve(null)]);
    UI.compare = { from: a, to: b || { tag: 'now', docs: D().docs, decisions: D().decisions, notes: D().notes, iterations: D().iterations } }; render();
  } }, h('option', { value: '' }, 'Compare with…'), tags.map((t) => h('option', { value: t }, t)));
}

function compareView(c) {
  const diff = (a, b) => ({ added: Object.keys(b).filter((k) => !a[k]), changed: Object.keys(b).filter((k) => a[k] && JSON.stringify(a[k]) !== JSON.stringify(b[k])) });
  const dd = diff(c.from.decisions || {}, c.to.decisions || {});
  const bl = (x) => Object.fromEntries((x.docs?.blocks || []).map((b) => [b.id, b]));
  const db = diff(bl(c.from), bl(c.to));
  const nn = diff(c.from.notes || {}, c.to.notes || {});
  const list = (title, ids, labeler) => ids.length ? h('div', null, h('div', { class: 'subhead' }, title), h('ul', null, ids.map((i) => h('li', null, labeler(i))))) : null;
  return h('div', { class: 'card inset mt' }, h('h3', null, `What changed from ${c.from.tag} to ${c.to.tag}`),
    list('New decisions', dd.added, (i) => `${i} · ${c.to.decisions[i].title}`),
    list('Changed decisions', dd.changed, (i) => `${i} · ${c.to.decisions[i].title}: now ${c.to.decisions[i].chosen || 'open'}`),
    list('New parts of How it works', db.added, (i) => `${bl(c.to)[i].name}: ${bl(c.to)[i].summary}`),
    list('Changed parts', db.changed, (i) => bl(c.to)[i].name),
    list('New consultations', nn.added, (i) => `${i} · ${c.to.notes[i].summary}`),
    !dd.added.length && !dd.changed.length && !db.added.length && !db.changed.length && !nn.added.length ? h('div', { class: 'muted' }, 'No differences.') : null);
}

function newVersionDialog() {
  const label = h('input', { class: 'input', placeholder: 'e.g. 1.1' });
  const name = h('input', { class: 'input' });
  const goal = h('textarea', { class: 'input', rows: 2 });
  modal('New version', [h('label', { class: 'field' }, 'Label', label), h('label', { class: 'field' }, 'Name', name), h('label', { class: 'field' }, 'Goal', goal)],
    (close) => [h('button', { class: 'btn primary', onclick: async () => { if (!label.value.trim()) return toast('A label is needed', true);
      const r = await api('/api/version/new', { label: label.value, name: name.value, goal: goal.value }, 'Version created'); if (r) { UI.version = r.id; close(); } } }, 'Create')]);
}

function kitCard() {
  const k = D().kit;
  if (!k) return h('div', { class: 'card' }, h('h2', null, 'Kit'), h('p', { class: 'muted' }, 'This project has no kit: forge.py kit use <name>.'));
  const up = k.upgrade;
  return h('div', { class: 'card' }, h('div', { class: 'row' }, h('h2', { class: 'grow' }, `Kit · ${k.name} ${k.version}`),
    up?.changed ? h('button', { class: 'btn sm', onclick: () => api('/api/kit/upgrade', {}, 'Kit upgraded') }, `Upgrade to ${up.available}`) : chip('pass', 'up to date')),
  h('p', { class: 'ink2' }, k.description),
  deep('intermediate') ? h('div', { class: 'kvgrid' },
    kv('Checks (no tokens)', Object.entries(k.checks).map(([n, desc]) => h('div', { class: 'small' }, h('span', { class: 'mono' }, n), ': ', desc))),
    kv('Always yours to decide', h('ul', { class: 'small' }, k.user_decisions.map((x) => h('li', null, x)))),
    kv('Needs your OK first', h('ul', { class: 'small' }, k.needs_approval.map((x) => h('li', null, x)))),
    k.weak_at.length ? kv('Claude is weak at', h('ul', { class: 'small' }, k.weak_at.map((x) => h('li', null, x)))) : null) : null,
  deep('expert') ? h('div', null, h('div', { class: 'subhead' }, 'Settings'), h('pre', { class: 'prompt' }, JSON.stringify(k.settings, null, 1))) : null);
}

function legacyRuns() {
  const legacy = Object.values(D().iterations).filter((x) => x.legacy);
  if (!legacy.length) return null;
  return h('div', { class: 'card' }, h('h2', null, 'History from Forge v1'),
    h('p', { class: 'muted small' }, 'Versions built before the move to iterations. Their runs, requirements and decisions are kept as they were.'),
    h('table', { class: 't' }, h('tbody', null, legacy.map((x) => h('tr', null, h('td', { class: 'mono' }, x.id), h('td', null, x.title),
      h('td', { class: 'small' }, (x.runs || []).join(', ')), h('td', null, chip(STEP_STATE[x.step], STEP_LABEL[x.step])))))));
}
