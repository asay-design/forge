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
    spendCard(d.config.current_version),
    recentNotes());
}

function meterTile(label, used, cap) {
  const pct = cap ? Math.min(100, Math.round(100 * used / cap)) : 0;
  return h('div', { class: 'tile' }, h('div', { class: 'k' }, label + ' · tokens'), h('div', { class: 'v' }, tok(used)),
    h('div', { class: 's' }, cap ? `of ${tok(cap)} budget (${pct}%)` : 'no budget set'),
    cap ? h('div', { class: 'meter' }, h('div', { class: 'fill' + (used > cap ? ' fail' : pct > 75 ? ' warn' : ''), style: { width: pct + '%' } })) : null);
}

function stepBar(step, it) {
  const i = STEPS.indexOf(step);
  const st = it ? itState(it) : 'you';
  return h('div', { class: 'stepbar' }, STEPS.slice(0, 5).map((x, k) => h('span', {
    class: k < i || step === 'done' ? 'done' : k === i ? 'now ' + st : '' }, STEP_LABEL[x])));
}

function iterationCard(it) {
  const run = latestRunOf(it);
  return h('div', { class: 'card' },
    h('div', { class: 'row wrap' }, h('h2', { class: 'grow' }, `${it.id} · ${it.title}`), stepChip(it)),
    stepBar(it.step, it),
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
      return [h('button', { class: 'btn primary', onclick: () => validateDialog(it) }, 'Try it and decide'), tryBox(it)];
    case 'review':
      return jobChip(`review:${it.id}`, 'Claude is explaining the build')
        || h('button', { class: 'btn primary', onclick: () => api('/api/it/review', { id: it.id }, 'Explaining…') }, 'Explain the build');
    case 'done':
      return [h('span', { class: 'muted' }, 'Done. Its explanation is in How it works.'),
        h('button', { class: 'btn sm', onclick: () => { UI.it = it.id; location.hash = 'plan'; } }, 'Open')];
    default: return null;
  }
}

// Try it: Forge runs the build waiting for validation (its own folder), never the project folder,
// which only has accepted work.
function pendingBuild(it) { return (D().pending_builds || []).find((x) => x.iteration === it.id); }
function tryBox(it, big) {
  const el = tryBoxInner(it, big);
  if (el) { el.dataset.it = it.id; el.dataset.big = big ? '1' : ''; }
  return el;
}
function refreshTryBoxes(it) {  // dialogs are not redrawn by the poll: swap the boxes in place
  document.querySelectorAll(`.try-box[data-it="${it.id}"]`).forEach((x) => x.replaceWith(tryBox(it, !!x.dataset.big)));
}
function tryBoxInner(it, big) {
  const t = D().tries?.[it.id]; const pb = pendingBuild(it);
  if (!pb) return null;
  const others = (pb.stacked_on || []);
  const what = h('div', { class: 'small muted' }, `You try ${it.id}'s build`, others.length ? `, which also contains ${others.join(', ')} (built before it, not accepted yet)` : '',
    '. Your project folder only gets it when you accept.');
  if (t?.alive) return h('div', { class: 'try-box on' },
    h('div', { class: 'row' }, chip('active', 'running'), t.url ? h('a', { class: 'btn sm primary', href: t.url, target: '_blank', rel: 'noopener' }, `Open ${t.url}`) : h('span', null, 'Opened in its app'),
      h('div', { class: 'grow' }), h('button', { class: 'btn sm ghost', onclick: async () => { await api('/api/try/stop', { id: it.id }, 'Stopped'); refreshTryBoxes(it); } }, 'Stop')), what);
  return h('div', { class: 'try-box' }, h('div', { class: 'row' },
    h('button', { class: 'btn ' + (big ? 'primary' : 'sm'), onclick: async () => {
      const r = await api('/api/try/start', { id: it.id }, (x) => x.url ? `Running on ${x.url}` : 'Started');
      refreshTryBoxes(it);
      if (r?.url) window.open(r.url, '_blank', 'noopener'); } }, 'Try it'),
    h('span', { class: 'small muted' }, 'starts this build on a free port')), what);
}

function validateDialog(it) {
  const d = D(); const pb = pendingBuild(it);
  const waitingFor = (pb?.stacked_on || []).filter((x) => d.iterations[x]?.step === 'validate');
  const crit = (it.requirements || []).flatMap((r) => (d.requirements[r]?.acceptance || []).filter((c) => c.check === 'manual'));
  const ticks = crit.map((c) => { const box = h('input', { type: 'checkbox' }); box.dataset.id = c.id; return [box, c]; });
  const issue = h('textarea', { class: 'input', rows: 3, placeholder: 'What is wrong, in your words (it becomes an issue and the next fix iteration)' });
  modal(`Try ${it.id} · ${it.title}`, [
    tryBox(it, true),
    crit.length ? h('div', null, h('div', { class: 'subhead' }, 'Only you can check these'),
      ticks.map(([box, c]) => h('label', { class: 'check-row' }, box, h('span', null, h('b', { class: 'mono small' }, c.id), ' ', c.text)))) : null,
    pb?.simulated?.length ? h('div', { class: 'warn-box' }, h('div', { class: 'subhead' }, 'Not proven by the automated tests'),
      h('div', { class: 'small' }, 'The tests run without these outside services (offline or with stand-ins). Passing tests say nothing about them: check them in the running build.'),
      h('ul', { class: 'small' }, pb.simulated.map((x) => h('li', null, x)))) : null,
    waitingFor.length ? h('div', { class: 'chip warn wrapchip' }, `Accept ${waitingFor.join(', ')} first: this build contains it.`) : null,
    h('label', { class: 'field' }, 'Report a problem', issue),
  ], (close) => [
    h('button', { class: 'btn', onclick: async () => { if (!issue.value.trim()) { toast('Describe the problem first', true); return; }
      if (await api('/api/it/validate', { id: it.id, issue: issue.value }, 'Problem recorded')) close(); } }, 'Report the problem'),
    h('button', { class: 'btn primary', disabled: waitingFor.length > 0, onclick: async () => {
      const manual = ticks.filter(([b]) => b.checked).map(([b]) => b.dataset.id);
      const r = await api('/api/it/validate', { id: it.id, ok: true, manual }, 'Accepted and merged');
      if (r) close(); else if (/rebuild it on top/.test(UI.lastError || '')) rebuildOffer(it, close); } }, 'Accept'),
  ]);
}

function rebuildOffer(it, close) {
  modal(`Rebuild ${it.id}?`, [h('p', null, `${it.id}'s build conflicts with work you accepted after it was built. Forge can build it again on top of that work; nothing in your project changes until you accept the new build.`)],
    (c2) => [h('button', { class: 'btn primary', onclick: async () => { if (await api('/api/it/rebuild', { id: it.id }, 'Building again on top')) { c2(); close(); } } }, 'Rebuild on top')]);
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
  if (a.kind === 'test_change') {
    const key = `tc:${a.ref}:${a.id}`;
    const f = draftField(key, { placeholder: 'Why (needed to keep the test)' });
    return h('div', { class: 'action col' },
      h('div', null, chip('warn', 'test change'), ` ${a.ref} · ${a.agent} asks to change `, h('b', { class: 'mono small' }, a.test || a.file)),
      h('div', { class: 'small' }, a.why),
      h('div', { class: 'tc-diff' }, h('div', { class: 'small muted' }, a.file), h('pre', { class: 'del' }, a.old), h('pre', { class: 'add' }, a.new)),
      h('div', { class: 'row' }, f,
        h('button', { class: 'btn', onclick: () => { const t = takeDraft(key); if (!t) return toast('Say why the test is right', true);
          api('/api/it/test_change', { id: a.ref, change: a.id, approve: false, reason: t }, 'Test kept; the build resumes'); } }, 'Keep the test'),
        h('button', { class: 'btn primary', onclick: () => api('/api/it/test_change', { id: a.ref, change: a.id, approve: true, reason: takeDraft(key) },
          'Test changed; the build resumes') }, 'Change it')));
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
      api('/api/it/new', { description: `Fix: ${a.text}`, title: `Fix ${a.ref}`, fix: [a.ref] }, 'Fix iteration created; Claude is drafting it') }, 'Plan a fix'),
      h('button', { class: 'btn sm ghost', onclick: () => { UI.version = D().issues[a.ref]?.version || UI.version; location.hash = 'plan'; } }, 'Not a problem…'));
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
        h('div', { class: 'row' }, h('span', { class: 'mono small' }, x.id), h('div', { class: 'grow' }), stepChip(x)),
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
    h('div', { class: 'small' }, x.text),
    x.closed ? h('div', { class: 'small muted' }, `Closed: ${x.closed.reason}`) : null,
    ['open', 'planned'].includes(x.status) ? h('div', { class: 'row' }, h('div', { class: 'grow' }), h('button', { class: 'btn sm ghost', onclick: () => {
      const r = h('input', { class: 'input', placeholder: 'Why it will not be fixed' });
      modal(`Close ${x.id}?`, [h('p', null, 'It stays in the record with your reason and stops waiting for a fix. Nothing is deleted.'), r],
        (close) => [h('button', { class: 'btn primary', onclick: async () => { if (await api('/api/issue/close', { id: x.id, reason: r.value }, 'Closed')) close(); } }, 'Close it')]);
    } }, 'Not a problem')) : null)));
}

function iterationDetail(it) {
  const d = D();
  const editable = ['spec', 'design'].includes(it.step);
  const pipe = it.pipeline ? d.pipelines[it.pipeline] : null;
  const decs = (it.decisions || []).map((x) => d.decisions[x]).filter(Boolean);
  const openUser = decs.filter((x) => x.status === 'open' && x.kind === 'user');
  return h('div', { class: 'col gap' },
    h('div', { class: 'row wrap' }, h('h1', { class: 'grow' }, `${it.id} · ${it.title}`), stepChip(it), askBtn(it.id)),
    stepBar(it.step, it),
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
    spendCard(it.version, it.id),
    !['done', 'dropped'].includes(it.step) && !it.legacy ? h('div', { class: 'row' }, h('div', { class: 'grow' }),
      h('button', { class: 'btn sm ghost danger', onclick: () => dropDialog(it) }, 'Drop this iteration')) : null);
}

function dropDialog(it) {
  const why = h('input', { class: 'input', placeholder: 'Why' });
  modal(`Drop ${it.id}?`, [h('p', null, 'Its requirements are marked dropped and its open decisions withdrawn; nothing is deleted.'), why],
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
    ds.diagram?.nodes?.length ? flowDiagram(ds.diagram, { perRow: 2 }) : null,
    ds.approach && deep('intermediate') ? md(ds.approach) : null,
    ds.files?.length && deep('intermediate') ? h('div', null, h('div', { class: 'subhead' }, 'Files'),
      h('div', { class: 'files' }, ds.files.map((f) => h('div', { class: f.change === 'new' ? 'new' : f.change === 'delete' ? 'del' : 'mod' },
        `${f.change === 'new' ? '+' : f.change === 'delete' ? '−' : '~'} ${f.path}`, f.note ? h('span', { class: 'muted' }, '  ' + f.note) : null)))) : null,
    ds.tests?.length && deep('expert') ? h('div', null, h('div', { class: 'subhead' }, 'Planned tests'), h('ul', { class: 'mono small' }, ds.tests.map((t) => h('li', null, t)))) : null);
}

// a left-to-right flow of the design's parts (layered by the edges)
/* A left-to-right diagram of parts and what flows between them (design "How it will work" and "How it works").
   Cycles and self-references are common in these graphs, so levels come from the graph with its back edges removed;
   edge labels go in a numbered list under the drawing instead of on top of it. */
function flowDiagram(g, opts = {}) {
  const nodes = (g.nodes || []).filter((n) => n && n.id);
  const ids = new Set(nodes.map((n) => n.id));
  const all = (g.edges || []).filter((e) => ids.has(e.from) && ids.has(e.to));
  const self = all.filter((e) => e.from === e.to);
  const edges = all.filter((e) => e.from !== e.to);
  // back edges: found by a depth-first walk in the given order
  const out = {}; edges.forEach((e, i) => (out[e.from] = out[e.from] || []).push(i));
  const back = new Set(); const mark = {};
  const walk = (id) => { mark[id] = 1; (out[id] || []).forEach((i) => { const t = edges[i].to;
    if (mark[t] === 1) back.add(i); else if (!mark[t]) walk(t); }); mark[id] = 2; };
  nodes.forEach((n) => { if (!mark[n.id]) walk(n.id); });
  // longest path on the forward edges
  const level = {}; nodes.forEach((n) => { level[n.id] = 0; });
  for (let k = 0; k < nodes.length; k++) edges.forEach((e, i) => { if (!back.has(i) && level[e.to] < level[e.from] + 1) level[e.to] = level[e.from] + 1; });
  const keys = [...new Set(Object.values(level))].sort((a, b) => a - b);
  const cols = keys.map((k) => nodes.filter((n) => level[n.id] === k));
  // order each column by where its parents sit, to reduce crossings
  const row = {}; cols[0]?.forEach((n, r) => { row[n.id] = r; });
  for (let c = 1; c < cols.length; c++) {
    const bary = (n) => { const ps = edges.filter((e, i) => !back.has(i) && e.to === n.id && row[e.from] != null).map((e) => row[e.from]);
      return ps.length ? ps.reduce((a, b) => a + b, 0) / ps.length : 1e3; };
    cols[c].sort((a, b) => bary(a) - bary(b)); cols[c].forEach((n, r) => { row[n.id] = r; });
  }
  // top to bottom: one row per level, so it fits the narrow middle column; long and backward links go round the side
  const W = 184, H = 54, GX = 34, GY = 62, PAD = 14, SIDE = 56;
  const per = opts.perRow || 3;  // a wide level wraps onto several rows
  const rows = []; cols.forEach((ns) => { for (let k = 0; k < ns.length; k += per) rows.push(ns.slice(k, k + per)); });
  cols.length = 0; rows.forEach((r) => cols.push(r));
  cols.forEach((ns, r) => ns.forEach((n) => { level[n.id] = r; }));
  const widest = Math.max(1, ...cols.map((c) => c.length));
  const inner = widest * W + (widest - 1) * GX;
  const pos = {};
  cols.forEach((ns, r) => { const off = (inner - (ns.length * W + (ns.length - 1) * GX)) / 2;
    ns.forEach((n, c) => { pos[n.id] = { x: PAD + SIDE + off + c * (W + GX), y: PAD + r * (H + GY) }; }); });
  const width = PAD * 2 + SIDE * 2 + inner;
  const height = PAD * 2 + cols.length * H + (cols.length - 1) * GY;
  const esc = (s) => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
  const lines = (t) => { const words = String(t || '').split(/\s+/); const ls = ['']; for (const w of words) {
      if ((ls[ls.length - 1] + ' ' + w).trim().length > 22 && ls[ls.length - 1]) ls.push(w); else ls[ls.length - 1] = (ls[ls.length - 1] + ' ' + w).trim(); }
    return ls.length > 2 ? [ls[0], ls.slice(1).join(' ').slice(0, 20) + '…'] : ls; };
  let svgs = '<defs><marker id="fa" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" class="ah"/></marker></defs>';
  const legend = [];
  const mid = (p) => [(p[0] + 3 * p[2] + 3 * p[4] + p[6]) / 8, (p[1] + 3 * p[3] + 3 * p[5] + p[7]) / 8];
  let sideR = 0, sideL = 0;
  edges.forEach((e, i) => {
    const a = pos[e.from], b = pos[e.to]; const span = level[e.to] - level[e.from]; let p, cls = 'fe';
    const rowOf = (id) => cols[level[id]]; const first = (id) => rowOf(id)[0].id === id; const last = (id) => rowOf(id).at(-1).id === id;
    if (back.has(i) || span !== 1) {
      // backward or skipping rows: round the side where the target sits at the edge of its row, so no box is crossed
      const left = first(e.to) && !last(e.to) ? true : last(e.to) && !first(e.to) ? false : a.x + W / 2 <= width / 2;
      if (back.has(i)) cls += ' back';
      if (left) { sideL += 1; const x = PAD + SIDE - 14 - (sideL % 3) * 12;
        p = [a.x, a.y + H / 2, x - 20, a.y + H / 2, x - 20, b.y + H / 2, b.x - 3, b.y + H / 2];
      } else { sideR += 1; const x = width - PAD - SIDE + 14 + (sideR % 3) * 12;
        p = [a.x + W, a.y + H / 2, x + 20, a.y + H / 2, x + 20, b.y + H / 2, b.x + W + 3, b.y + H / 2]; }
    } else {
      const x1 = a.x + W / 2, y1 = a.y + H, x2 = b.x + W / 2, y2 = b.y - 3;
      p = [x1, y1, x1, y1 + GY / 2, x2, y2 - GY / 2, x2, y2];
    }
    const d = `M${p[0]} ${p[1]} C${p[2]} ${p[3]} ${p[4]} ${p[5]} ${p[6]} ${p[7]}`;
    const num = e.label ? legend.push(e) : 0;
    svgs += `<path d="${d}" class="${cls}" marker-end="url(#fa)"><title>${esc(e.label || '')}</title></path>`;
    if (num) { const [mx, my] = mid(p); svgs += `<g class="fb"><circle cx="${mx}" cy="${my}" r="9"/><text x="${mx}" y="${my + 4}" text-anchor="middle">${num}</text><title>${esc(e.label)}</title></g>`; }
  });
  nodes.forEach((n) => { const p = pos[n.id]; const ls = lines(n.label || n.id);
    const on = opts.selected === n.id ? ' on' : ''; const cl = opts.onNode ? ' click' : '';
    svgs += `<g class="fnode${cl}" data-id="${esc(n.id)}"><title>${esc(n.label || n.id)}</title><rect x="${p.x}" y="${p.y}" width="${W}" height="${H}" rx="10" class="fn${on}${cl}"/>`
      + ls.map((t, k) => `<text x="${p.x + W / 2}" y="${p.y + H / 2 + 5 + (k - (ls.length - 1) / 2) * 16}" text-anchor="middle" class="ft">${esc(t)}</text>`).join('') + '</g>'; });
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`); svg.setAttribute('width', width); svg.setAttribute('height', height);
  svg.setAttribute('class', 'flow'); svg.setAttribute('role', 'img'); svg.style.maxWidth = '100%'; svg.style.height = 'auto';
  svg.innerHTML = svgs;
  if (opts.onNode) svg.querySelectorAll('g.fnode').forEach((el) => el.addEventListener('click', () => opts.onNode(el.dataset.id)));
  const name = (id) => nodes.find((n) => n.id === id)?.label || id;
  const notes = [...legend.map((e, k) => h('li', null, h('span', { class: 'fnum' }, k + 1), h('span', null, h('b', null, `${name(e.from)} → ${name(e.to)}`), ': ', e.label))),
    ...self.filter((e) => e.label).map((e) => h('li', null, h('span', { class: 'fnum' }, '↻'), h('span', null, h('b', null, name(e.from)), ': ', e.label)))];
  return h('div', { class: 'flow-box' }, h('div', { class: 'flow-wrap' }, svg), notes.length ? h('ol', { class: 'flow-legend' }, notes) : null);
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
  if (f.iteration !== 'all' && f.iteration !== 'any') decs = decs.filter((x) => x.iteration === f.iteration);
  if (f.kind !== 'all') decs = decs.filter((x) => x.kind === f.kind);
  const count = (st) => decs.filter((x) => st === 'all' || x.status === st).length;
  const pending = count('open');
  const status = f.status === 'auto' ? (pending ? 'open' : 'all') : f.status;  // opens on what waits for you
  const shown = decs.filter((x) => status === 'all' || x.status === status);
  const sel = UI.decSel && d.decisions[UI.decSel];
  const seg = (key, cur, opts) => h('div', { class: 'seg' }, opts.map(([v, l]) => h('button', { class: cur === v ? 'on' : '', onclick: () => { f[key] = v; render(); } }, l)));
  const table = shown.length ? decisionTable(shown) : h('div', { class: 'empty' }, status === 'open' ? 'Nothing waits for your decision.' : 'No decisions match.');
  return h('div', { class: 'col gap' },
    h('div', { class: 'toolbar' }, h('h1', null, 'Decisions'), h('span', { class: 'muted' }, `version ${versionOf(UI.version).label || ''}`), h('div', { class: 'grow' }),
      h('select', { class: 'input', style: { width: 'auto', maxWidth: '320px' }, onchange: (e) => { f.iteration = e.target.value; render(); } },
        h('option', { value: 'all', selected: f.iteration === 'all' }, 'All iterations'),
        h('option', { value: 'any', selected: f.iteration === 'any' }, 'All versions'),
        itsOf(UI.version).map((x) => h('option', { value: x.id, selected: f.iteration === x.id }, `${x.id} ${x.title}`)))),
    h('div', { class: 'toolbar wrap' },
      h('div', { class: 'seg big' }, [['open', `Pending${pending ? ' · ' + pending : ''}`], ['decided', `Decided · ${count('decided')}`],
        ['superseded', 'Replaced'], ['withdrawn', 'Withdrawn'], ['all', `All · ${count('all')}`]].map(([v, l]) =>
        h('button', { class: (status === v ? 'on' : '') + (v === 'open' && pending ? ' pend' : ''), onclick: () => { f.status = v; render(); } }, l))),
      h('div', { class: 'grow' }),
      seg('kind', f.kind, [['all', 'Any type'], ['user', 'Yours'], ['implementation', 'Implementation'], ['warning', 'Warnings']])),
    deep('intermediate') ? h('p', { class: 'muted small' }, 'Yours: they change what can be seen from outside the product (behaviour, interfaces, performance, cost, anything irreversible). Implementation: how the result is reached; Claude decided them with a reason and you can reopen any of them. Warnings: each one you accept is recorded with your reason.') : null,
    sel ? h('div', { class: 'split' }, h('div', { class: 'list-pane wide' }, table),
      h('div', { class: 'detail-pane' }, h('div', { class: 'row' }, h('div', { class: 'grow' }),
        h('button', { class: 'btn sm ghost', title: 'Close', onclick: () => { UI.decSel = null; render(); } }, '×')), decisionDetail(sel)))
      : table);
}

function decisionTable(decs, compact) {
  const d = D();
  return h('table', { class: 't' }, h('thead', null, h('tr', null, ['ID', 'Question', 'Resolution', 'Type'].filter(Boolean).map((x) => h('th', null, x)))),
    h('tbody', null, decs.map((x) => {
      const opt = (x.options || []).find((o) => o.key === x.chosen);
      return h('tr', { class: 'click' + (UI.decSel === x.id ? ' sel' : ''), onclick: () => { UI.decSel = x.id; if (compact) location.hash = 'decisions'; render(); } },
        h('td', { class: 'mono nowrap' }, x.id), h('td', null, x.title),
        h('td', null, x.status === 'open' ? chip('warn', 'decide') : x.status === 'superseded' ? chip('idle', 'replaced' + (x.superseded_by ? ' by ' + x.superseded_by : x.replaced_by_redraft_of ? ' in a redraft' : '')) : x.status === 'withdrawn' ? chip('idle', 'withdrawn') : (opt?.name || x.chosen)),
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
    x.status === 'withdrawn' ? h('div', { class: 'resolved-box' }, h('b', null, 'Withdrawn: '), x.withdrawn?.reason || '',
      h('div', { class: 'small muted' }, `${x.withdrawn?.by === 'forge' ? 'by Forge' : 'by you'} on ${x.withdrawn?.date || ''}`)) : null,
    x.status === 'open' ? h('div', { class: 'col' }, why, exp,
      h('div', { class: 'row' }, h('button', { class: 'btn sm ghost', title: 'Keep it in the record as no longer applying', onclick: () => {
        const r = h('input', { class: 'input', placeholder: 'Why it no longer applies' });
        modal(`Withdraw ${x.id}?`, [h('p', null, 'It stays in the record, with your reason, but stops waiting for you. Nothing is deleted.'), r],
          (close) => [h('button', { class: 'btn primary', onclick: async () => { if (await api('/api/withdraw', { id: x.id, reason: r.value }, 'Withdrawn')) close(); } }, 'Withdraw')]);
      } }, 'No longer applies'), h('div', { class: 'grow muted small' }, 'Pick an option above, then say why.'),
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
      h('td', { class: 'mono' }, x.id), h('td', null, x.title), h('td', null, stepChip(x)))))) : h('div', { class: 'muted' }, 'None.'),
    h('div', { class: 'row wrap mt' },
      h('button', { class: 'btn sm', onclick: () => { UI.version = v.id; UI.decFilter = { kind: 'all', status: 'all', iteration: 'all' }; UI.decSel = null; location.hash = 'decisions'; } }, `Decisions of ${v.label}`),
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
      h('td', { class: 'small' }, (x.runs || []).join(', ')), h('td', null, stepChip(x)))))));
}

// Where the tokens went, by phase. Planning includes Claude Code sessions opened in the project folder.
const PHASE_LABEL = { planning: 'Planning', building: 'Building', explaining: 'Explaining', questions: 'Questions' };
const PHASE_HINT = { planning: 'drafts, redrafts, chat that changed the plan, Claude Code sessions in the project folder',
  building: 'the agents of each build', explaining: 'technical reviews after you accept', questions: 'chat consultations' };
function spendCard(vid, iid) {
  const sp = D().spend?.[vid];
  if (!sp) return null;
  const ph = iid ? sp.iterations[iid] : sp.phases;
  if (!ph) return null;
  const max = Math.max(1, ...Object.values(ph).map((x) => x.weighted));
  const rows = Object.keys(PHASE_LABEL).map((k) => h('div', { class: 'spend-row' },
    h('div', { class: 'spend-k' }, h('b', null, PHASE_LABEL[k]), h('div', { class: 'small muted' }, PHASE_HINT[k])),
    h('div', { class: 'spend-bar' }, h('div', { class: 'fill ph-' + k, style: { width: (100 * ph[k].weighted / max) + '%' } })),
    h('div', { class: 'spend-v' }, h('b', null, tok(ph[k].weighted)), h('div', { class: 'small muted' }, `${tok(ph[k].total)} all`)),
    deep('intermediate') ? h('div', { class: 'small muted spend-parts' }, Object.entries(ph[k].parts).map(([p, x]) => `${p} ${tok(x.weighted)}`).join(' · ')) : null));
  return h('div', { class: 'card' },
    h('div', { class: 'row' }, h('h2', { class: 'grow' }, iid ? `Tokens of ${iid} by phase` : `Where the tokens went · version ${versionOf(vid).label || ''}`),
      iid ? null : h('button', { class: 'btn sm ghost', title: 'Read the Claude Code sessions of this folder now', onclick: () => api('/api/usage/import', {}, (r) => r.changed ? 'Sessions read' : 'No new session activity') }, 'Refresh sessions')),
    h('div', { class: 'small muted' }, 'Cost-weighted tokens (cache reads 0.1×, output 5×), with all tokens below each.'),
    rows,
    iid ? null : h('div', { class: 'small muted' }, sp.sessions ? `${sp.sessions} Claude Code transcript(s) counted.` : 'No Claude Code session in the project folder yet.',
      ' Sessions are read from Claude Code\'s transcripts of this folder; open Claude Code in the project folder so its planning is counted.'));
}
