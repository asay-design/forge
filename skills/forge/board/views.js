/* Forge board — overview, requirements, decisions, flags. */
'use strict';

// ---------------------------------------------------------------- overview
function gatesFor(vid) {
  const d = D(); const v = d.versions[vid] || {}; const reqs = reqsOf(vid);
  const decs = (v.decisions || []).map((x) => d.decisions[x]).filter(Boolean);
  const openStrat = Object.values(d.decisions).filter((x) => x.stage === 'strategy' && x.status === 'open');
  const pipe = d.pipelines[v.pipeline];
  const runs = d.runs.filter((r) => r.version === vid);
  const last = runs[0];
  const crit = new Set(criteriaOf(vid).map((c) => c.id));
  const vflags = openFlags().filter((f) => crit.has(f.criterion));
  const done = (s) => !['planning'].includes(v.status) || s;
  return [
    { n: 0, name: 'Strategy', gates: [
      ['Experience profile', Object.keys(d.profile || {}).length > 0],
      ['Version name and goal', !!(v.name && v.goal)],
      ['Out of scope listed', (v.out_of_scope || []).length > 0],
      ['No open strategy decisions', openStrat.length === 0],
    ] },
    { n: 1, name: 'Prerequisites', gates: [
      ['Requirements written', reqs.length > 0],
      ['Review notes resolved', reqs.every((r) => (r.review || []).every((x) => x.resolution))],
      ['Every must has a test criterion', reqs.filter((r) => r.priority === 'must').every((r) => (r.acceptance || []).some((c) => c.check === 'test'))],
      ['All approved or dropped', reqs.length > 0 && reqs.every((r) => r.status !== 'draft' && r.status !== 'reviewed')],
      ['Version frozen', done(false)],
    ] },
    { n: 2, name: 'Pipeline', gates: [
      ['Pipeline designed', !!pipe],
      ['Pre-flight: 0 errors', !!pipe && pipe.check.errors.length === 0],
      ['Run started', runs.length > 0],
    ] },
    { n: 3, name: 'Run & validate', gates: [
      ['Last run passed', last?.result === 'pass'],
      ['No open flags', runs.length > 0 && vflags.length === 0],
      ['Released', v.status === 'released'],
    ] },
  ];
}

function viewOverview() {
  const d = D(); const v = version(); const st = vstatus();
  const reqs = reqsOf(UI.version);
  const c = st.req_count || {};
  const stage = st.stage ?? (v.status === 'released' ? 4 : 0);
  const runs = d.runs.filter((r) => r.version === UI.version);
  const last = runs[0];
  const crit = new Set(criteriaOf(UI.version).map((x) => x.id));
  const vflags = openFlags().filter((f) => crit.has(f.criterion));
  const decs = (v.decisions || []).map((x) => d.decisions[x]).filter(Boolean);
  const total = reqs.length || 1;

  const steps = gatesFor(UI.version).map((s) => {
    const state = s.n < stage ? 'done' : s.n === stage ? 'current' : '';
    return h('div', { class: 'step ' + state },
      h('div', { class: 'n' }, `STAGE ${s.n}`),
      h('div', { class: 'name' }, s.name, state === 'done' ? h('span', { class: 'chip pass', style: { marginLeft: '8px' } }, '✓ done') : null),
      s.gates.map(([label, ok]) => h('div', { class: 'gate' },
        h('span', { class: 'i', style: { color: ok ? 'var(--good-ink)' : 'var(--muted)' } }, ok ? '✓' : '○'), label)));
  });

  const feed = [];
  for (const f of d.flags) for (const e of f.history) {
    if (!crit.has(f.criterion)) continue;
    feed.push({ ts: e.ts, icon: e.event === 'resolved' ? '✓' : e.event === 'carried' ? '↻' : '⚑',
      text: `${f.id} ${e.event} · ${f.criterion} — ${f.summary || ''}`, state: e.event === 'resolved' ? 'pass' : 'fail' });
  }
  for (const r of runs) {
    feed.push({ ts: r.started, icon: '▶', text: `${r.id} started (${r.pipeline})`, state: 'active' });
    if (r.ended) feed.push({ ts: r.ended, icon: r.result === 'pass' ? '✓' : '✕', text: `${r.id} finished: ${r.result}`, state: RUN_STATE[r.result] });
  }
  for (const x of decs) if (x.status === 'decided') feed.push({ ts: x.date, icon: '⇄', text: `${x.id} decided: ${x.options.find((o) => o.key === x.chosen)?.name || x.chosen}`, state: 'idle' });
  feed.sort((a, b) => String(b.ts).localeCompare(String(a.ts)));

  return h('div', null,
    h('div', { class: 'hero' },
      h('div', { class: 'grow' },
        h('div', { class: 'row' }, h('span', { class: 'mono muted' }, v.id), h('h1', null, v.name || 'Unnamed version')),
        h('div', { class: 'goal' }, v.goal || h('span', { class: 'muted' }, 'No goal yet — Claude asks for it in stage 0.')),
        (v.out_of_scope || []).length ? h('div', { class: 'row wrap', style: { marginTop: '10px' } },
          h('span', { class: 'small muted' }, 'Out of scope:'), v.out_of_scope.map((x) => h('span', { class: 'chip outline' }, x))) : null)),
    h('div', { class: 'next' }, h('span', null, '→'), h('div', { class: 'grow' }, h('b', null, 'Next: '), st.next || '—'),
      v.status === 'validating' && last?.result === 'pass' && !vflags.length
        ? h('button', { class: 'btn primary sm', onclick: () => modal(`Release ${v.id}?`, h('p', null, 'Mark this version as done. Its requirements, decisions and runs stay in the ledger as history.'),
          (close) => [h('button', { class: 'btn', onclick: close }, 'Cancel'), h('button', { class: 'btn primary', onclick: async () => { if (await api('/api/version/release', { id: v.id }, `${v.id} released`)) close(); } }, 'Release')]) }, 'Release version')
        : null),
    h('div', { class: 'stepper' }, steps),
    h('div', { class: 'tiles' },
      h('div', { class: 'tile' },
        h('div', { class: 'k' }, 'Requirements passing'),
        h('div', { class: 'v' }, `${c.pass || 0}`, h('span', { class: 'muted', style: { fontSize: '15px' } }, ` / ${reqs.length}`)),
        h('div', { class: 's' }, `${c.fail || 0} failing · ${c.active || 0} in progress · ${c.idle || 0} not started`),
        h('div', { class: 'segbar', title: 'passing · failing · in progress · not started' },
          [['pass', 'var(--good)'], ['fail', 'var(--bad)'], ['active', 'var(--accent)'], ['idle', 'var(--line-2)']]
            .filter(([k]) => c[k]).map(([k, col]) => h('div', { style: { flex: c[k] / total, background: col }, title: `${c[k]} ${k}` })))),
      h('div', { class: 'tile' },
        h('div', { class: 'k' }, 'Open flags'),
        h('div', { class: 'v', style: { color: vflags.length ? 'var(--bad-ink)' : '' } }, vflags.length),
        h('div', { class: 's' }, vflags.length ? vflags.slice(0, 2).map((f) => `${f.id} ${f.criterion}`).join(' · ') : 'Nothing failing')),
      h('div', { class: 'tile' },
        h('div', { class: 'k' }, 'Decisions'),
        h('div', { class: 'v' }, decs.filter((x) => x.status === 'decided').length, h('span', { class: 'muted', style: { fontSize: '15px' } }, ` / ${decs.length}`)),
        h('div', { class: 's' }, `${st.open_decisions?.length || 0} waiting for you (all versions)`)),
      h('div', { class: 'tile' },
        h('div', { class: 'k' }, 'Last run'),
        last ? [
          h('div', { class: 'v', style: { fontSize: '20px', marginTop: '6px' } }, chip(RUN_STATE[last.result] || 'idle', `${last.id} · ${last.result}`, last.result === 'running' ? 'pulse' : '')),
          h('div', { class: 's', style: { marginTop: '8px' } },
            last.result === 'running' ? h('span', { 'data-since': last.started }) : dur(last.duration_s), ' · ', tok(last.tokens?.total), ' tokens'),
        ] : h('div', { class: 's', style: { marginTop: '10px' } }, 'No runs yet'))),
    h('div', { class: 'section-title' }, h('h2', null, 'Recent activity')),
    feed.length ? h('div', { class: 'card feed' }, feed.slice(0, 10).map((f) =>
      h('div', { class: 'item' }, h('span', { class: 'when' }, rel(f.ts)),
        h('span', { style: { color: `var(--${f.state === 'pass' ? 'good-ink' : f.state === 'fail' ? 'bad-ink' : 'ink-2'})` } }, f.icon), h('span', null, f.text))))
      : h('div', { class: 'empty' }, 'Nothing has happened in this version yet.'));
}

// ---------------------------------------------------------------- requirements
function viewRequirements() {
  const v = version();
  const all = reqsOf(UI.version);
  const q = UI.reqSearch.toLowerCase();
  const groups = { all: () => true, open: (r) => ['draft', 'reviewed'].includes(r.status),
    approved: (r) => r.status === 'approved', building: (r) => ['building', 'passing', 'failing'].includes(r.status) };
  const list = all.filter(groups[UI.reqFilter]).filter((r) => !q || (r.id + r.title + r.description).toLowerCase().includes(q));
  const planning = v.status === 'planning';
  const blocking = all.filter((r) => !['approved', 'dropped'].includes(r.status) && !['building', 'passing', 'failing'].includes(r.status));

  const search = h('input', { class: 'input', placeholder: 'Search requirements…', style: { width: '220px' }, value: UI.reqSearch,
    oninput: (e) => { UI.reqSearch = e.target.value; const m = $('#reqlist'); m.replaceWith(reqList()); } });
  function reqList() {
    const items = all.filter(groups[UI.reqFilter]).filter((r) => !UI.reqSearch || (r.id + r.title + r.description).toLowerCase().includes(UI.reqSearch.toLowerCase()));
    return items.length ? h('div', { class: 'reqs', id: 'reqlist' }, items.map(reqRow))
      : h('div', { class: 'empty', id: 'reqlist' }, all.length ? 'No requirement matches.' : 'No requirements yet. Write the first one — in your own words.');
  }

  return h('div', null,
    h('div', { class: 'toolbar' },
      h('h1', { class: 'grow' }, 'Requirements', h('span', { class: 'muted', style: { fontWeight: 400, marginLeft: '8px', fontSize: '14px' } }, `${v.id} · ${list.length} of ${all.length}`)),
      h('div', { class: 'seg' }, Object.keys(groups).map((k) => h('button', { class: UI.reqFilter === k ? 'on' : '', onclick: () => { UI.reqFilter = k; render(); } }, k[0].toUpperCase() + k.slice(1)))),
      search,
      planning ? h('button', { class: 'btn', onclick: () => editRequirement() }, '+ New requirement') : null,
      planning ? h('button', { class: 'btn primary', disabled: blocking.length > 0 || !all.length,
        title: blocking.length ? `Approve or drop ${blocking.map((r) => r.id).join(', ')} first` : 'Freeze the requirement list for this version',
        onclick: () => confirmFreeze() }, 'Freeze version') : null),
    !planning ? h('div', { class: 'card small ink2', style: { marginBottom: '12px' } },
      `${v.id} is ${v.status}: its requirement list is frozen. New ideas go to a version in planning.`) : null,
    reqList());
}

function confirmFreeze() {
  modal(`Freeze ${UI.version}?`, h('div', null,
    h('p', null, 'Freezing fixes the list of requirements this version is chasing. After this, new ideas go into the next version.'),
    h('p', { class: 'muted small' }, 'You can still edit descriptions; the list itself stops changing.')),
  (close) => [h('button', { class: 'btn', onclick: close }, 'Cancel'),
    h('button', { class: 'btn primary', onclick: async () => { if (await api('/api/version/freeze', { id: UI.version }, `${UI.version} frozen`)) close(); } }, 'Freeze')]);
}

function reqRow(r) {
  const open = UI.open.has(r.id);
  const unresolved = (r.review || []).filter((x) => !x.resolution).length;
  const v = version();
  const canEdit = ['draft', 'reviewed', 'approved'].includes(r.status);
  const crit = new Map(openFlags().map((f) => [f.criterion, f]));
  const toggle = () => { open ? UI.open.delete(r.id) : UI.open.add(r.id); render(); };
  return h('div', { class: 'req' + (open ? ' open' : '') },
    h('div', { class: 'head', onclick: toggle },
      h('span', { class: 'chev' }, '▸'),
      h('span', { class: 'mono muted' }, r.id),
      h('span', { class: 'title grow', style: { textDecoration: r.status === 'dropped' ? 'line-through' : '' } }, r.title),
      unresolved ? h('span', { class: 'chip warn' }, `${unresolved} to resolve`) : null,
      h('span', { class: 'chip outline' }, r.priority),
      h('span', { class: 'small muted' }, `${(r.acceptance || []).length} criteria`),
      chip(REQ_STATE[r.status] || 'idle', r.status)),
    h('div', { class: 'body' },
      h('p', { class: 'desc' }, (r.description || '').trim() || h('span', { class: 'muted' }, 'No description.')),
      h('div', { class: 'subhead' }, 'Acceptance criteria'),
      (r.acceptance || []).length ? h('table', { class: 't' },
        h('tr', null, h('th', null, 'ID'), h('th', null, 'Criterion'), h('th', null, 'Check'), h('th', null, 'Now')),
        r.acceptance.map((c) => h('tr', null,
          h('td', { class: 'mono' }, c.id), h('td', null, c.text), h('td', null, h('span', { class: 'chip outline' }, c.check)),
          h('td', null, crit.get(c.id) ? chip('fail', crit.get(c.id).id) : r.status === 'passing' ? chip('pass', 'passing') : h('span', { class: 'muted' }, '—')))))
        : h('div', { class: 'muted small' }, 'None yet. Claude proposes them during review; you accept or edit.'),
      (r.touches || []).length ? [h('div', { class: 'subhead' }, 'Expected files'), h('div', { class: 'row wrap' }, r.touches.map((t) => h('span', { class: 'chip outline mono' }, t)))] : null,
      (r.review || []).length ? [h('div', { class: 'subhead' }, 'Peer review'), r.review.map((n, i) => reviewNote(r, n, i))] : null,
      h('div', { class: 'row', style: { marginTop: '14px' } },
        canEdit ? h('button', { class: 'btn sm', onclick: () => editRequirement(r) }, 'Edit') : null,
        ['draft', 'reviewed'].includes(r.status) ? h('button', { class: 'btn sm primary', disabled: unresolved > 0,
          title: unresolved ? 'Resolve the review notes first' : '',
          onclick: () => api('/api/requirement/status', { id: r.id, status: 'approved' }, `${r.id} approved`) }, 'Approve') : null,
        r.status === 'approved' && v.status === 'planning' ? h('button', { class: 'btn sm', onclick: () => api('/api/requirement/status', { id: r.id, status: 'reviewed' }, `${r.id} back to review`) }, 'Unapprove') : null,
        ['draft', 'reviewed', 'approved'].includes(r.status) && v.status === 'planning' ? h('button', { class: 'btn sm ghost danger', onclick: () => api('/api/requirement/status', { id: r.id, status: 'dropped' }, `${r.id} dropped`) }, 'Drop') : null,
        r.status === 'dropped' ? h('button', { class: 'btn sm', onclick: () => api('/api/requirement/status', { id: r.id, status: 'draft' }, `${r.id} restored`) }, 'Restore') : null)));
}

const NOTE_ICON = { question: ['?', 'var(--accent)'], risk: ['!', 'var(--warn-ink)'], suggestion: ['✦', 'var(--ink-2)'] };
function reviewNote(r, n, i) {
  const [icon, color] = NOTE_ICON[n.kind] || ['•', 'var(--muted)'];
  const input = h('input', { class: 'input', placeholder: 'Your answer…', value: n.resolution || '' });
  const save = () => api('/api/review/resolve', { id: r.id, index: i, resolution: input.value }, 'Answer saved');
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') save(); });
  return h('div', { class: 'note' },
    h('span', { style: { color, fontWeight: 700, textAlign: 'center' }, title: n.kind }, icon),
    h('div', null,
      h('div', null, h('span', { class: 'small muted' }, n.kind + ' · '), n.note),
      n.resolution
        ? h('div', { class: 'row resolution' }, h('span', { class: 'resolved grow' }, '✓ ', n.resolution),
          h('button', { class: 'btn sm ghost', onclick: (e) => { e.currentTarget.parentNode.replaceWith(h('div', { class: 'row resolution' }, input, h('button', { class: 'btn sm', onclick: save }, 'Save'))); input.focus(); } }, 'Change'))
        : h('div', { class: 'row resolution' }, input, h('button', { class: 'btn sm', onclick: save }, 'Save'))));
}

function editRequirement(r) {
  const isNew = !r;
  r = r || { title: '', description: '', priority: 'must', acceptance: [], touches: [] };
  const title = h('input', { class: 'input', value: r.title, maxlength: 80, placeholder: 'One line, in your words' });
  const desc = h('textarea', { class: 'input', rows: 3, value: (r.description || '').trim(), placeholder: 'What it does and why. Short paragraphs or bullets.' });
  const prio = h('select', { class: 'input' }, ['must', 'should', 'could'].map((p) => h('option', { value: p, selected: p === r.priority }, p)));
  const touches = h('input', { class: 'input mono', value: (r.touches || []).join(', '), placeholder: 'src/search/**, src/api/client.*' });
  const critBox = h('div', { class: 'col' });
  const addCrit = (c = { text: '', check: 'test' }) => {
    const t = h('input', { class: 'input', value: c.text, placeholder: 'Observable result, e.g. “shows City not found”' });
    const k = h('select', { class: 'input', style: { width: '110px' } }, ['test', 'manual', 'review'].map((x) => h('option', { value: x, selected: x === c.check }, x)));
    const row = h('div', { class: 'row crit' }, t, k, h('button', { class: 'btn sm ghost', onclick: () => row.remove(), title: 'Remove' }, '✕'));
    row._get = () => ({ text: t.value, check: k.value });
    critBox.append(row);
  };
  (r.acceptance || []).forEach(addCrit);
  if (isNew) addCrit();
  modal(isNew ? `New requirement in ${UI.version}` : `Edit ${r.id}`, [
    h('label', { class: 'field' }, 'Title', title, counted(title, 60)),
    h('label', { class: 'field' }, 'Description', desc),
    h('div', { class: 'row' }, h('label', { class: 'field grow' }, 'Priority', prio),
      h('label', { class: 'field', style: { flex: 2 } }, h('span', null, 'Expected files ', h('span', { class: 'hint' }, '(globs, comma separated — used to warn about overlapping agents)')), touches)),
    h('div', { class: 'field' }, h('span', { class: 'small ink2' }, 'Acceptance criteria'), critBox,
      h('div', null, h('button', { class: 'btn sm ghost', onclick: () => addCrit() }, '+ Criterion'))),
    !isNew && (r.review || []).length ? h('div', { class: 'small muted' }, 'Editing keeps the review notes; Claude may add new ones when it reviews again.') : null,
  ], (close) => [
    h('button', { class: 'btn', onclick: close }, 'Cancel'),
    h('button', { class: 'btn primary', onclick: async () => {
      const body = { id: isNew ? undefined : r.id, version: UI.version, title: title.value, description: desc.value, priority: prio.value,
        touches: touches.value.split(',').map((x) => x.trim()).filter(Boolean),
        acceptance: [...critBox.querySelectorAll('.crit')].map((x) => x._get()) };
      const res = await api('/api/requirement', body, (d) => `${d.id} saved`);
      if (res) { UI.open.add(res.id); close(); render(); }
    } }, isNew ? 'Create' : 'Save'),
  ]);
}

// ---------------------------------------------------------------- decisions
function viewDecisions() {
  const d = D();
  const all = Object.values(d.decisions).sort((a, b) => (a.status === 'open' ? 0 : 1) - (b.status === 'open' ? 0 : 1) || b.id.localeCompare(a.id));
  const open = all.filter((x) => x.status === 'open');
  const rest = all.filter((x) => x.status !== 'open');
  return h('div', null,
    h('div', { class: 'toolbar' }, h('h1', { class: 'grow' }, 'Decisions'),
      h('span', { class: 'small muted' }, d.config.peer?.recommend ? 'Claude may state a preference' : 'Claude lays out options; you choose')),
    open.length ? [h('div', { class: 'section-title' }, h('h2', null, 'Waiting for you'), chip('warn', String(open.length))), open.map(decisionCard)] : null,
    h('div', { class: 'section-title' }, h('h2', null, 'Decided')),
    rest.length ? h('div', { class: 'card', style: { padding: 0 } }, h('table', { class: 't' },
      h('tr', null, h('th', null, 'ID'), h('th', null, 'Question'), h('th', null, 'Chosen'), h('th', null, 'Why (your words)'), h('th', null, 'Stage'), h('th', null, 'Date')),
      rest.map((x) => h('tr', { class: 'click', onclick: () => modal(`${x.id} · ${x.title}`, decisionCard(x, true)) },
        h('td', { class: 'mono' }, x.id), h('td', null, x.title),
        h('td', null, h('b', null, x.chosen), ' ', x.options?.find((o) => o.key === x.chosen)?.name || ''),
        h('td', { class: 'ink2' }, x.rationale || ''), h('td', null, h('span', { class: 'chip outline' }, x.stage)), h('td', { class: 'muted small' }, x.date)))))
      : h('div', { class: 'empty' }, 'No decisions recorded yet.'));
}

function decisionCard(x, readOnly) {
  const decided = x.status !== 'open';
  const pick = UI.decPick[x.id];
  const why = h('textarea', { class: 'input', rows: 2, placeholder: 'Why this option? (your own words — this is what you will read in three months)', value: UI.decWhy[x.id] || '',
    oninput: (e) => { UI.decWhy[x.id] = e.target.value; } });
  const rows = (x.options || []).map((o) => h('tr', {
    class: (decided && o.key === x.chosen ? 'chosen ' : '') + (!decided && pick === o.key ? 'sel ' : '') + (!decided ? 'click' : ''),
    onclick: decided || readOnly ? null : () => { UI.decPick[x.id] = o.key; render(); } },
    h('td', { class: 'pick' }, decided ? (o.key === x.chosen ? '✓' : '') : h('input', { type: 'radio', name: x.id, checked: pick === o.key })),
    h('td', null, h('div', null, h('b', null, o.key), ' · ', h('b', null, o.name)), h('div', { class: 'small ink2' }, o.summary || '')),
    h('td', null, h('ul', null, (o.pros || []).map((p) => h('li', null, p)))),
    h('td', null, h('ul', null, (o.cons || []).map((p) => h('li', null, p)))),
    h('td', null, h('span', { class: 'effort' }, o.effort || '–'))));
  return h('div', { class: 'card dec' },
    h('div', { class: 'row' }, h('span', { class: 'mono muted' }, x.id), h('h2', { class: 'grow' }, x.title), h('span', { class: 'chip outline' }, x.stage),
      decided ? chip('pass', 'decided') : chip('warn', 'open')),
    x.context ? h('div', { class: 'context' }, x.context.trim()) : null,
    h('table', { class: 't opts' },
      h('tr', null, h('th', null, ''), h('th', null, 'Option'), h('th', null, 'Pros'), h('th', null, 'Cons'), h('th', null, 'Effort')), rows),
    x.recommendation && D().config.peer?.recommend ? h('div', { class: 'small ink2', style: { marginTop: '8px' } }, `Claude would pick ${x.recommendation.key}: ${x.recommendation.reason}`) : null,
    decided ? h('div', { class: 'small', style: { marginTop: '10px' } }, h('span', { class: 'muted' }, 'Your reason: '), x.rationale)
      : readOnly ? null : h('div', { class: 'col', style: { marginTop: '12px' } }, why,
        h('div', { class: 'row' }, h('span', { class: 'grow small muted' }, pick ? `Choosing ${pick}` : 'Pick an option above'),
          h('button', { class: 'btn primary', disabled: !pick, onclick: () => api('/api/decision/choose', { id: x.id, key: pick, rationale: why.value }, `${x.id} decided`) }, 'Decide'))));
}

// ---------------------------------------------------------------- flags
function viewFlags() {
  const d = D();
  const q = UI.flagSearch.toLowerCase();
  const reqTitle = (crit) => d.requirements[crit?.split('.')[0]]?.title || '';
  const list = d.flags
    .filter((f) => UI.flagFilter === 'all' || f.status === UI.flagFilter)
    .filter((f) => !q || [f.id, f.criterion, f.summary, f.agent, reqTitle(f.criterion)].join(' ').toLowerCase().includes(q))
    .sort((a, b) => String(b.opened_ts).localeCompare(String(a.opened_ts)));
  const counts = { open: 0, resolved: 0 };
  d.flags.forEach((f) => { counts[f.status] = (counts[f.status] || 0) + 1; });
  const search = h('input', { class: 'input', placeholder: 'Search id, criterion, reason…', style: { width: '240px' }, value: UI.flagSearch,
    oninput: (e) => { UI.flagSearch = e.target.value; clearTimeout(UI._fs); UI._fs = setTimeout(() => { render(); const s = $('main input'); s.focus(); s.setSelectionRange(s.value.length, s.value.length); }, 250); } });
  return h('div', null,
    h('div', { class: 'toolbar' }, h('h1', { class: 'grow' }, 'Flags'),
      h('div', { class: 'seg' }, [['open', `Open ${counts.open || 0}`], ['resolved', `Resolved ${counts.resolved || 0}`], ['all', `All ${d.flags.length}`]]
        .map(([k, l]) => h('button', { class: UI.flagFilter === k ? 'on' : '', onclick: () => { UI.flagFilter = k; render(); } }, l))),
      search),
    list.length ? h('div', { class: 'card', style: { padding: 0 } }, h('table', { class: 't' },
      h('tr', null, h('th', null, 'Flag'), h('th', null, 'Status'), h('th', null, 'Criterion'), h('th', null, 'Why it failed'), h('th', null, 'Agent'), h('th', null, 'Runs'), h('th', null, 'Opened')),
      list.flatMap((f) => {
        const runs = [...new Set(f.history.map((e) => e.run).filter(Boolean))];
        const row = h('tr', { class: 'click', onclick: () => { UI.flagOpen = UI.flagOpen === f.id ? null : f.id; render(); } },
          h('td', { class: 'mono' }, f.id), h('td', null, chip(FLAG_STATE[f.status] || 'idle', f.status)),
          h('td', null, h('div', { class: 'mono' }, f.criterion), h('div', { class: 'small muted' }, reqTitle(f.criterion))),
          h('td', null, f.summary), h('td', { class: 'mono' }, f.agent || ''),
          h('td', null, runs.map((r) => h('a', { href: '#runs', class: 'chip outline mono', style: { marginRight: '4px' }, onclick: (e) => { e.stopPropagation(); UI.run = r; } }, r))),
          h('td', { class: 'small muted' }, rel(f.opened_ts)));
        if (UI.flagOpen !== f.id) return [row];
        return [row, h('tr', null, h('td', { colspan: 7, style: { background: 'var(--sunken)' } },
          h('div', { class: 'subhead', style: { marginTop: 0 } }, 'History'),
          f.history.map((e) => h('div', { class: 'row small', style: { padding: '3px 0' } },
            h('span', { class: 'muted', style: { width: '150px' } }, new Date(e.ts).toLocaleString()),
            chip(e.event === 'resolved' ? 'pass' : e.event === 'carried' ? 'warn' : 'fail', e.event),
            h('span', { class: 'mono' }, `${e.run || ''} loop ${e.loop ?? '–'}`),
            e.validator ? h('span', { class: 'muted' }, `by ${e.validator}`) : null)),
          f.log ? h('div', { class: 'small', style: { marginTop: '8px' } }, h('span', { class: 'muted' }, 'Log: '), h('span', { class: 'mono' }, f.log)) : null))];
      })))
      : h('div', { class: 'empty' }, UI.flagFilter === 'open' ? 'No open flags. Everything validated is passing.' : 'No flags match.'));
}
