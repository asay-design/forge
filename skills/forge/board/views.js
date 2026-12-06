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
      ['No open critical hazards', hzOf(vid).open_critical === 0],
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
        h('div', { class: 'row' }, h('span', { class: 'mono muted nolink' }, v.id), h('h1', null, v.name || 'Unnamed version')),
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
    budgetCard(),
    h('div', { class: 'section-title' }, h('h2', null, 'Recent activity')),
    feed.length ? h('div', { class: 'card feed' }, feed.slice(0, 10).map((f) =>
      h('div', { class: 'item' }, h('span', { class: 'when' }, rel(f.ts)),
        h('span', { style: { color: `var(--${f.state === 'pass' ? 'good-ink' : f.state === 'fail' ? 'bad-ink' : 'ink-2'})` } }, f.icon), h('span', null, f.text))))
      : h('div', { class: 'empty' }, 'Nothing has happened in this version yet.'));
}

// ---------------------------------------------------------------- requirements
const REQ_FILTERS = { all: () => true, open: (r) => ['draft', 'reviewed'].includes(r.status),
  approved: (r) => r.status === 'approved', building: (r) => ['building', 'passing', 'failing'].includes(r.status) };
const hzOf = (vid) => D().hazards?.[vid] || { detected: [], dependencies: [], recorded: [], clusters: [], files: {}, missing_touches: [], open_critical: 0, open_warning: 0, unanalyzed: 0 };
const groupOf = (r) => r.group || 'Ungrouped';

// hazards that concern one requirement: recorded on it or naming it, overlaps not analyzed yet, dependency problems
function hazardsFor(rid) {
  const r = D().requirements[rid]; const hz = hzOf(r?.version);
  const rec = hz.recorded.filter((x) => x.req === rid || (x.with || []).includes(rid));
  const det = hz.detected.filter((d) => d.reqs.includes(rid) && !d.analyzed);
  const dep = hz.dependencies.filter((d) => d.req === rid);
  const open = [...rec.filter((x) => !x.resolution), ...det, ...dep];
  return { rec, det, dep, critical: open.filter((x) => x.level === 'critical').length, warning: open.filter((x) => x.level === 'warning').length };
}

function hazardChip(rid) {
  const z = hazardsFor(rid);
  if (z.critical) return chip('fail', `${z.critical} critical`, 'hzchip');
  if (z.warning) return chip('warn', `${z.warning} hazard${z.warning > 1 ? 's' : ''}`, 'hzchip');
  return null;
}

function hintChip(r, agentModel) {
  const mh = r.model_hint; if (!mh?.model) return null;
  const off = agentModel && agentModel !== mh.model;
  return h('span', { class: 'chip ' + (off ? 'warn' : 'outline'), title: `Suggested model: ${mh.model}${mh.effort ? ' · ' + mh.effort : ''}${mh.reason ? ' — ' + mh.reason : ''}${off ? ` (agent uses ${agentModel})` : ''}` },
    off ? h('span', { class: 'i' }, '!') : null, `${mh.model}${mh.effort ? ' · ' + mh.effort : ''}`);
}

// requirements change freely (whatever their status) until their version is frozen
const reqEditable = (r) => D().versions[r.version]?.status === 'planning';

function viewRequirements() {
  const v = version();
  const all = reqsOf(UI.version);
  const planning = v.status === 'planning';
  const blocking = all.filter((r) => ['draft', 'reviewed'].includes(r.status));
  const hz = hzOf(UI.version);
  const shown = () => all.filter(REQ_FILTERS[UI.reqFilter])
    .filter((r) => !UI.reqSearch || [r.id, r.title, r.description, r.group].join(' ').toLowerCase().includes(UI.reqSearch.toLowerCase()));

  const search = h('input', { class: 'input', placeholder: 'Search requirements…  ( / )', style: { width: '220px' }, value: UI.reqSearch,
    oninput: (e) => { UI.reqSearch = e.target.value; $('#reqlist').replaceWith(reqList()); linkify($('#reqlist')); } });
  function reqList() {
    const items = shown();
    if (!items.length) return h('div', { class: 'empty', id: 'reqlist' }, all.length ? 'No requirement matches.' : 'No requirements yet. Write the first one — in your own words.  ( n )');
    const groups = {};
    items.forEach((r) => (groups[groupOf(r)] = groups[groupOf(r)] || []).push(r));
    const names = Object.keys(groups).sort((a, b) => (a === 'Ungrouped') - (b === 'Ungrouped') || a.localeCompare(b));
    const flat = names.length === 1 && names[0] === 'Ungrouped';
    return h('div', { id: 'reqlist', class: 'col', style: { gap: '12px' } }, names.map((g) => {
      const closed = UI.groupClosed.has(g);
      const rs = groups[g];
      const crit = rs.reduce((n, r) => n + hazardsFor(r.id).critical, 0);
      return h('div', { class: 'rgroup' },
        flat ? null : h('div', { class: 'ghead', onclick: () => { closed ? UI.groupClosed.delete(g) : UI.groupClosed.add(g); render(); } },
          h('span', { class: 'chev' + (closed ? '' : ' open') }, '▸'), h('b', null, g),
          h('span', { class: 'small muted' }, `${rs.length} requirement${rs.length > 1 ? 's' : ''}`),
          crit ? chip('fail', `${crit} critical`) : null,
          h('span', { class: 'grow' }),
          h('span', { class: 'small muted' }, `${rs.filter((r) => ['approved', 'building', 'passing'].includes(r.status)).length}/${rs.length} approved or further`)),
        closed ? null : h('div', { class: 'reqs' }, rs.map(reqRow)));
    }));
  }

  return h('div', null,
    h('div', { class: 'toolbar' },
      h('h1', { class: 'grow' }, 'Requirements', h('span', { class: 'muted', style: { fontWeight: 400, marginLeft: '8px', fontSize: '14px' } }, `${v.id} · ${shown().length} of ${all.length}`)),
      h('div', { class: 'seg' }, [['list', 'List'], ['map', `Dependency map${hz.open_critical ? ' · ' + hz.open_critical + ' critical' : ''}`]].map(([k, l]) =>
        h('button', { class: UI.reqMode === k ? 'on' : '', title: 'm', onclick: () => { UI.reqMode = k; render(); } }, l))),
      UI.reqMode === 'list' ? [
        h('div', { class: 'seg' }, Object.keys(REQ_FILTERS).map((k) => h('button', { class: UI.reqFilter === k ? 'on' : '', onclick: () => { UI.reqFilter = k; render(); } }, k[0].toUpperCase() + k.slice(1)))),
        search] : null,
      planning ? h('button', { class: 'btn', title: 'n', onclick: () => editRequirement() }, '+ New requirement') : null,
      planning ? h('button', { class: 'btn primary', disabled: blocking.length > 0 || !all.length || hz.open_critical > 0,
        title: blocking.length ? `Approve or drop ${blocking.map((r) => r.id).join(', ')} first` : hz.open_critical ? `${hz.open_critical} critical hazard(s) open` : 'Freeze the requirement list for this version',
        onclick: () => confirmFreeze() }, 'Freeze version') : null),
    !planning ? h('div', { class: 'card small ink2 row', style: { marginBottom: '12px' } },
      h('span', { class: 'grow' }, `${v.id} is ${v.status}: its requirements are locked. New ideas go to a version in planning.`),
      canUnfreeze(v) ? h('button', { class: 'btn sm', title: 'Possible until the first run starts', onclick: () => api('/api/version/unfreeze', { id: v.id }, `${v.id} is back in planning`) }, 'Unfreeze') : null) : null,
    UI.reqMode === 'map' ? viewHazardMap(all, hz) : reqList());
}

function confirmFreeze() {
  modal(`Freeze ${UI.version}?`, h('div', null,
    h('p', null, 'Freezing fixes the list of requirements this version is chasing. After this, new ideas go into the next version.'),
    h('p', { class: 'muted small' }, 'Its requirements lock: no edits, answers or status changes. You can unfreeze it until the first run starts.')),
  (close) => [h('button', { class: 'btn', onclick: close }, 'Cancel'),
    h('button', { class: 'btn primary', onclick: async () => { if (await api('/api/version/freeze', { id: UI.version }, `${UI.version} frozen`)) close(); } }, 'Freeze')]);
}

const canUnfreeze = (v) => v.status === 'frozen' && !D().runs.some((x) => x.version === v.id);

function confirmDelete(id, what, url) {
  modal(`Delete ${id}?`, h('div', null,
    h('p', null, what),
    h('p', { class: 'muted small' }, `It moves to .forge/trash/ with its discussion, and ${id} is never given to anything else. You can undo it right after (↶ Undo, u or Ctrl+Z).`)),
  (close) => [h('button', { class: 'btn', onclick: close }, 'Cancel'),
    h('button', { class: 'btn primary', 'data-primary': true, onclick: async () => { close(); await api(url, { id }, `${id} deleted`); } }, 'Delete')]);
}

function reqRow(r) {
  const open = UI.open.has(r.id);
  const unresolved = (r.review || []).filter((x) => !x.resolution).length;
  const v = version();
  const canEdit = reqEditable(r);
  const crit = new Map(openFlags().map((f) => [f.criterion, f]));
  const z = hazardsFor(r.id);
  const toggle = () => { open ? UI.open.delete(r.id) : UI.open.add(r.id); UI.reqCursor = r.id; render(); };
  return h('div', { class: 'req' + (open ? ' open' : '') + (UI.reqCursor === r.id ? ' cursor' : ''), 'data-id': r.id },
    h('div', { class: 'head', onclick: toggle },
      h('span', { class: 'chev' }, '▸'),
      h('span', { class: 'mono muted nolink' }, r.id),
      h('span', { class: 'title grow', style: { textDecoration: r.status === 'dropped' ? 'line-through' : '' } }, r.title),
      hazardChip(r.id),
      unresolved ? h('span', { class: 'chip warn' }, `${unresolved} to resolve`) : null,
      discChip(r.id),
      hintChip(r),
      h('span', { class: 'chip outline' }, r.priority),
      h('span', { class: 'small muted' }, `${(r.acceptance || []).length} criteria`),
      chip(REQ_STATE[r.status] || 'idle', r.status)),
    h('div', { class: 'body' },
      h('p', { class: 'desc' }, (r.description || '').trim() || h('span', { class: 'muted' }, 'No description.')),
      h('div', { class: 'subhead' }, 'Acceptance criteria'),
      (r.acceptance || []).length ? h('table', { class: 't' },
        h('tr', null, h('th', null, 'ID'), h('th', null, 'Criterion'), h('th', null, 'Check'), h('th', null, 'Now')),
        r.acceptance.map((c) => h('tr', null,
          h('td', { class: 'mono nolink' }, c.id), h('td', null, c.text), h('td', null, h('span', { class: 'chip outline' }, c.check)),
          h('td', null, crit.get(c.id) ? chip('fail', crit.get(c.id).id) : r.status === 'passing' ? chip('pass', 'passing') : h('span', { class: 'muted' }, '—')))))
        : h('div', { class: 'muted small' }, 'None yet. Claude proposes them during review; you accept or edit.'),
      h('div', { class: 'facts' },
        h('div', null, h('span', { class: 'muted' }, 'Group '), r.group || h('span', { class: 'muted' }, '—')),
        h('div', null, h('span', { class: 'muted' }, 'Depends on '), (r.depends_on || []).length ? r.depends_on.join(', ') : h('span', { class: 'muted' }, '—')),
        h('div', null, h('span', { class: 'muted' }, 'Suggested model '), r.model_hint?.model
          ? [h('b', null, r.model_hint.model), r.model_hint.effort ? ` · ${r.model_hint.effort}` : '', r.model_hint.reason ? h('span', { class: 'ink2' }, ` — ${r.model_hint.reason}`) : '']
          : h('span', { class: 'muted' }, '—'))),
      (r.touches || []).length ? [h('div', { class: 'subhead' }, 'Expected files'), h('div', { class: 'row wrap' }, r.touches.map((t) => h('span', { class: 'chip outline mono' }, t)))] : null,
      z.rec.length || z.det.length || z.dep.length ? [h('div', { class: 'subhead' }, 'Hazards'), hazardList(r, z)] : null,
      (r.review || []).length ? reviewSection(r) : null,
      discussionPanel(r.id),
      h('div', { class: 'row', style: { marginTop: '14px' } },
        canEdit ? h('button', { class: 'btn sm', title: 'e', onclick: () => editRequirement(r) }, 'Edit')
          : h('span', { class: 'small muted', title: 'Requirements can change until their version is frozen' }, ic('lock'), ` Locked: ${r.version} is ${D().versions[r.version]?.status}`),
        ['draft', 'reviewed'].includes(r.status) ? h('button', { class: 'btn sm primary', disabled: unresolved > 0 || z.rec.some((x) => x.req === r.id && x.level === 'critical' && !x.resolution),
          title: unresolved ? 'Resolve the review notes first' : 'a',
          onclick: () => api('/api/requirement/status', { id: r.id, status: 'approved' }, `${r.id} approved`) }, 'Approve') : null,
        r.status === 'approved' && v.status === 'planning' ? h('button', { class: 'btn sm', onclick: () => api('/api/requirement/status', { id: r.id, status: 'reviewed' }, `${r.id} back to review`) }, 'Unapprove') : null,
        ['draft', 'reviewed', 'approved'].includes(r.status) && v.status === 'planning' ? h('button', { class: 'btn sm ghost danger', onclick: () => api('/api/requirement/status', { id: r.id, status: 'dropped' }, `${r.id} dropped`) }, 'Drop') : null,
        r.status === 'dropped' && canEdit ? h('button', { class: 'btn sm', onclick: () => api('/api/requirement/status', { id: r.id, status: 'draft' }, `${r.id} restored`) }, 'Restore') : null,
        h('span', { class: 'grow' }),
        canEdit ? h('button', { class: 'btn sm ghost danger', title: 'Remove it from the ledger. Drop keeps it on the list as not wanted.',
          onclick: () => confirmDelete(r.id, `Removes “${r.title}” from ${r.version}. If you only changed your mind about doing it, Drop keeps it visible as not wanted.`, '/api/requirement/delete') }, 'Delete') : null)));
}

const LEVEL = { critical: ['fail', 'Critical'], warning: ['warn', 'Warning'] };
function hazardList(r, z) {
  return h('div', { class: 'col', style: { gap: '6px' } },
    z.rec.map((x) => hazardCard(x, x.req === r.id)),
    z.det.map((d) => h('div', { class: 'hz ' + d.level },
      h('div', { class: 'row' }, chip(...LEVEL[d.level]), h('span', { class: 'grow' }, `Shares ${d.files.join(', ')} with ${d.reqs.find((x) => x !== r.id)}`, d.ordered ? ' (ordered by depends_on)' : ' — nothing orders them')),
      h('div', { class: 'small muted' }, 'Detected by the script; not analyzed yet. In your Claude session say ', h('code', null, `Forge: analyze hazards ${r.version}`), '.'))),
    z.dep.map((d) => h('div', { class: 'hz ' + d.level }, h('div', { class: 'row' }, chip(...LEVEL[d.level]), h('span', null, `${d.req} ${d.summary}`)),
      h('div', { class: 'small muted' }, 'Fix it by editing depends_on.'))));
}

function hazardCard(x, own) {
  const key = `${x.req}#${x.index}`;
  const changing = UI.hzEditing.has(key);
  const canEdit = own && reqEditable(D().requirements[x.req] || {});
  const input = h('input', { class: 'input', placeholder: 'What you decided: applied the fix, or why the risk is acceptable…', value: x.resolution || '' });
  const save = async () => { if (await api('/api/hazard/resolve', { id: x.req, index: x.index, resolution: input.value }, input.value.trim() ? 'Hazard resolved' : 'Hazard reopened')) { UI.hzEditing.delete(key); render(); } };
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') save(); });
  return h('div', { class: 'hz ' + x.level + (x.resolution ? ' done' : '') },
    h('div', { class: 'row' }, chip(...LEVEL[x.level] || ['warn', x.level]), h('span', { class: 'grow' }, x.summary),
      (x.with || []).length ? h('span', { class: 'small muted' }, 'with ', [x.req, ...x.with].join(', ')) : null),
    (x.files || []).length ? h('div', { class: 'small' }, h('span', { class: 'muted' }, 'Files: '), h('span', { class: 'mono' }, x.files.join(', '))) : null,
    x.fix ? h('div', { class: 'small' }, h('span', { class: 'muted' }, 'Claude suggests: '), x.fix) : null,
    x.resolution && !changing ? h('div', { class: 'row' }, h('div', { class: 'resolved small grow' }, '✓ ', x.resolution),
      canEdit ? h('button', { class: 'btn sm ghost', onclick: () => { UI.hzEditing.add(key); render(); } }, 'Change') : null)
      : canEdit ? h('div', { class: 'row resolution' }, input,
        changing ? h('button', { class: 'btn sm ghost', onclick: () => { UI.hzEditing.delete(key); render(); } }, 'Cancel') : null,
        h('button', { class: 'btn sm', title: changing ? 'Save it empty to reopen the hazard' : null, onclick: save }, changing ? 'Save' : 'Resolve'))
      : own ? h('div', { class: 'small muted' }, ic('lock'), ` ${x.req} is locked.`)
        : h('div', { class: 'small muted' }, `Resolve it on ${x.req}.`));
}

// ---------------------------------------------------------------- dependency map
function viewHazardMap(all, hz) {
  const reqs = all.filter((r) => r.status !== 'dropped')
    .sort((a, b) => groupOf(a).localeCompare(groupOf(b)) || a.id.localeCompare(b.id));
  const globs = Object.keys(hz.files).sort();
  const pre = (g) => g.split(/[*?[]/)[0];
  const overlaps = (a, b) => { const pa = pre(a), pb = pre(b); return pa.startsWith(pb) || pb.startsWith(pa); };
  const items = [
    ...hz.recorded.map((x) => ({ level: x.level, reqs: [x.req, ...(x.with || [])], files: x.files || [], text: x.summary, fix: x.fix, state: x.resolution ? 'resolved' : 'open', x })),
    ...hz.detected.filter((d) => !d.analyzed).map((d) => ({ level: d.level, reqs: d.reqs, files: d.files, text: d.ordered ? 'Same files; depends_on orders them' : 'Same files, nothing orders them: parallel agents would collide', state: 'not analyzed' })),
    ...hz.dependencies.map((d) => ({ level: d.level, reqs: [d.req], files: [], text: d.summary, state: 'open' })),
  ].sort((a, b) => (a.state === 'resolved') - (b.state === 'resolved') || (b.level === 'critical') - (a.level === 'critical'));
  const cmd = `Forge: analyze hazards ${UI.version}`;

  return h('div', { class: 'col', style: { gap: '14px' } },
    h('div', { class: 'tiles', style: { marginTop: 0 } },
      h('div', { class: 'tile' }, h('div', { class: 'k' }, 'Critical open'), h('div', { class: 'v', style: { color: hz.open_critical ? 'var(--bad-ink)' : '' } }, hz.open_critical), h('div', { class: 's' }, 'Block approval and freezing')),
      h('div', { class: 'tile' }, h('div', { class: 'k' }, 'Warnings open'), h('div', { class: 'v' }, hz.open_warning), h('div', { class: 's' }, 'Worth a look; don’t block')),
      h('div', { class: 'tile' }, h('div', { class: 'k' }, 'Not analyzed'), h('div', { class: 'v', style: { color: hz.unanalyzed ? 'var(--warn-ink)' : '' } }, hz.unanalyzed), h('div', { class: 's' }, 'Overlaps the script found')),
      h('div', { class: 'tile' }, h('div', { class: 'k' }, 'Ask Claude'), h('code', { class: 'cmd', style: { margin: '8px 0 6px' } }, cmd),
        h('button', { class: 'btn sm', onclick: () => { navigator.clipboard?.writeText(cmd); toast('Copied — paste it in your Claude session'); } }, 'Copy'))),

    h('div', { class: 'card', style: { padding: 0 } },
      h('div', { style: { padding: '14px 16px 4px' } }, h('h2', null, 'Hazards'), h('div', { class: 'small muted' }, 'Critical first. Claude suggests fixes; you resolve them on the requirement.')),
      items.length ? h('table', { class: 't' },
        h('tr', null, h('th', null, 'Level'), h('th', null, 'Requirements'), h('th', null, 'Files'), h('th', null, 'What and suggested fix'), h('th', null, 'State')),
        items.map((it) => h('tr', { style: { opacity: it.state === 'resolved' ? 0.6 : 1 } },
          h('td', null, chip(...LEVEL[it.level] || ['warn', it.level])),
          h('td', { class: 'nowrap' }, it.reqs.join(' + ')),
          h('td', { class: 'mono small' }, it.files.join(', ') || '—'),
          h('td', null, h('div', null, it.text), it.fix ? h('div', { class: 'small ink2' }, 'Fix: ', it.fix) : null),
          h('td', null, it.state === 'resolved' ? chip('pass', 'resolved') : it.state === 'not analyzed' ? chip('idle', 'not analyzed') : chip(it.level === 'critical' ? 'fail' : 'warn', 'open')))))
        : h('div', { class: 'empty', style: { margin: '8px 16px 16px' } }, 'No hazards: no two requirements expect to change the same files.')),

    h('div', { class: 'card' },
      h('div', { class: 'section-title', style: { marginTop: 0 } }, h('h2', { class: 'grow' }, 'Who touches which files'),
        h('span', { class: 'small muted' }, '● expects to change · rows in colour are shared')),
      globs.length ? h('div', { style: { overflowX: 'auto' } }, h('table', { class: 't matrix' },
        h('tr', null, h('th', null, 'Files'), reqs.map((r) => h('th', { class: 'c', title: r.title }, h('div', null, r.id), h('div', { class: 'small muted' }, groupOf(r))))),
        globs.map((g) => {
          const users = reqs.filter((r) => (r.touches || []).some((t) => overlaps(t, g)));
          const ds = hz.detected.filter((d) => d.files.some((f) => overlaps(f, g)));
          const lvl = users.length < 2 ? '' : ds.some((d) => d.level === 'critical') ? 'critical' : 'warning';
          return h('tr', { class: lvl ? 'shared ' + lvl : '' },
            h('td', { class: 'mono small nowrap' }, g, lvl ? h('span', { class: 'i', style: { marginLeft: '6px' } }, lvl === 'critical' ? '✕' : '!') : null),
            reqs.map((r) => h('td', { class: 'c' }, (r.touches || []).includes(g) ? '●' : (r.touches || []).some((t) => overlaps(t, g)) ? '◐' : '')));
        })))
        : h('div', { class: 'small muted' }, 'No requirement lists expected files yet. Add them in Edit → Expected files.'),
      hz.missing_touches.length ? h('div', { class: 'small', style: { marginTop: '8px', color: 'var(--warn-ink)' } }, `! No expected files on ${hz.missing_touches.join(', ')}: overlaps can’t be checked.`) : null),

    h('div', { class: 'card' },
      h('h2', null, 'Dependencies and build groups'),
      h('div', { class: 'subhead' }, 'depends_on'),
      reqs.some((r) => (r.depends_on || []).length) ? h('div', { class: 'col', style: { gap: '4px' } },
        reqs.filter((r) => (r.depends_on || []).length).map((r) => h('div', { class: 'small' }, r.depends_on.join(', '), h('span', { class: 'muted' }, '  →  '), r.id, h('span', { class: 'muted' }, ` ${r.title}`))))
        : h('div', { class: 'small muted' }, 'No requirement depends on another.'),
      h('div', { class: 'subhead' }, 'Share files — candidates for one agent'),
      hz.clusters.length ? h('div', { class: 'row wrap' }, hz.clusters.map((c) => h('span', { class: 'chip outline' }, c.join(' + '))))
        : h('div', { class: 'small muted' }, 'None: each requirement can go to its own agent.')));
}

const NOTE_ICON = { question: ['?', 'var(--accent)'], risk: ['!', 'var(--warn-ink)'], suggestion: ['✦', 'var(--ink-2)'] };
const noteKey = (r, i) => `${r.id}#${i}`;
// an answer typed but not saved yet (it survives redraws, so saving one note never wipes another)
function unsavedNotes(r) {
  return (r.review || []).map((n, i) => [n, i]).filter(([n, i]) => {
    const d = UI.reviewDraft[noteKey(r, i)];
    return d != null && d.trim() !== (n.resolution || '').trim();
  });
}

async function saveAnswer(r, n, i) {
  const key = noteKey(r, i);
  const ok = await api('/api/review/resolve', { id: r.id, index: i, note: n.note, resolution: UI.reviewDraft[key] ?? n.resolution ?? '' }, 'Answer saved');
  if (ok) { delete UI.reviewDraft[key]; UI.reviewEditing.delete(key); render(); }
  return ok;
}

function reviewSection(r) {
  const unsaved = unsavedNotes(r);
  return [h('div', { class: 'section-title', style: { margin: '16px 0 6px' } },
    h('h3', { class: 'grow' }, 'Peer review'),
    unsaved.length ? h('span', { class: 'small', style: { color: 'var(--warn-ink)' } }, `${unsaved.length} unsaved`) : null,
    unsaved.length > 1 ? h('button', { class: 'btn sm primary', onclick: async () => {
      for (const [n, i] of unsaved) if (!await saveAnswer(r, n, i)) return;
    } }, 'Save all answers') : null),
  r.review.map((n, i) => reviewNote(r, n, i))];
}

function reviewNote(r, n, i) {
  const [icon, color] = NOTE_ICON[n.kind] || ['•', 'var(--muted)'];
  const key = noteKey(r, i);
  const draft = UI.reviewDraft[key];
  const dirty = draft != null && draft.trim() !== (n.resolution || '').trim();
  const input = h('input', { class: 'input', placeholder: 'Your answer…', value: draft ?? n.resolution ?? '',
    oninput: (e) => { UI.reviewDraft[key] = e.target.value; } });
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') saveAnswer(r, n, i); });
  const editing = !n.resolution || dirty || UI.reviewEditing.has(key);
  return h('div', { class: 'note', 'data-note': key },
    h('span', { style: { color, fontWeight: 700, textAlign: 'center' }, title: n.kind }, icon),
    h('div', null,
      h('div', null, h('span', { class: 'small muted' }, n.kind + ' · '), n.note),
      editing
        ? h('div', { class: 'row resolution' }, input,
          n.resolution ? h('button', { class: 'btn sm ghost', onclick: () => { delete UI.reviewDraft[key]; UI.reviewEditing.delete(key); render(); } }, 'Cancel') : null,
          h('button', { class: 'btn sm' + (dirty ? ' primary' : ''), onclick: () => saveAnswer(r, n, i) }, 'Save'))
        : h('div', { class: 'row resolution' }, h('span', { class: 'resolved grow' }, '✓ ', n.resolution),
          h('button', { class: 'btn sm ghost', onclick: () => { UI.reviewEditing.add(key); render(); $(`[data-note="${key}"] input`)?.focus(); } }, 'Change'))));
}

function editRequirement(r) {
  const isNew = !r;
  r = r || { title: '', description: '', priority: 'must', acceptance: [], touches: [], group: UI.lastGroup || '' };
  const title = h('input', { class: 'input', value: r.title, maxlength: 80, placeholder: 'One line, in your words' });
  const desc = h('textarea', { class: 'input', rows: 3, value: (r.description || '').trim(), placeholder: 'What it does and why. Short paragraphs or bullets.' });
  const prio = h('select', { class: 'input' }, ['must', 'should', 'could'].map((p) => h('option', { value: p, selected: p === r.priority }, p)));
  const groups = [...new Set(Object.values(D().requirements).map((x) => x.group).filter(Boolean))].sort();
  const group = h('input', { class: 'input', value: r.group || '', maxlength: 30, list: 'grouplist', placeholder: 'e.g. Search' });
  const touches = h('input', { class: 'input mono', value: (r.touches || []).join(', '), placeholder: 'src/search/**, src/api/client.*' });
  const others = reqsOf(UI.version).filter((x) => x.id !== r.id && x.status !== 'dropped');
  const deps = new Set(r.depends_on || []);
  const depBox = h('div', { class: 'row wrap' }, others.length ? others.map((x) => h('label', { class: 'chip outline', style: { cursor: 'pointer' }, title: x.title },
    h('input', { type: 'checkbox', checked: deps.has(x.id), onchange: (e) => { e.target.checked ? deps.add(x.id) : deps.delete(x.id); } }), x.id))
    : h('span', { class: 'small muted' }, 'No other requirements in this version.'));
  const mh = r.model_hint || {};
  const hModel = h('select', { class: 'input' }, h('option', { value: '' }, '— none —'), MODELS.map((m) => h('option', { value: m, selected: m === mh.model }, m)));
  const hEffort = h('select', { class: 'input' }, h('option', { value: '' }, 'any effort'), EFFORTS.map((m) => h('option', { value: m, selected: m === mh.effort }, m)));
  const hReason = h('input', { class: 'input', value: mh.reason || '', placeholder: 'Why this model (shown when an agent uses another)' });
  const critBox = h('div', { class: 'col' });
  const addCrit = (c = { text: '', check: 'test' }, after) => {
    const t = h('input', { class: 'input', value: c.text, placeholder: 'Observable result, e.g. “shows City not found”  (Enter adds another)' });
    const k = h('select', { class: 'input', style: { width: '110px' } }, ['test', 'manual', 'review'].map((x) => h('option', { value: x, selected: x === c.check }, x)));
    const row = h('div', { class: 'row crit' }, t, k, h('button', { class: 'btn sm ghost', onclick: () => row.remove(), title: 'Remove' }, '✕'));
    row._get = () => ({ id: c.id, text: t.value, check: k.value });
    if (c.id) row.prepend(h('span', { class: 'mono small muted nolink', style: { width: '74px' } }, c.id));
    // Enter adds the next criterion; Backspace on an empty one removes it
    t.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.ctrlKey && !e.metaKey) { e.preventDefault(); addCrit({ text: '', check: k.value }, row).focus(); }
      if (e.key === 'Backspace' && !t.value && critBox.children.length > 1) { e.preventDefault(); const prev = row.previousElementSibling || row.nextElementSibling; row.remove(); prev?.querySelector('input')?.focus(); }
    });
    if (after) after.after(row); else critBox.append(row);
    return t;
  };
  (r.acceptance || []).forEach((c) => addCrit(c));
  if (isNew) addCrit();
  const save = async (close) => {
    const body = { id: isNew ? undefined : r.id, version: UI.version, title: title.value, description: desc.value, priority: prio.value,
      group: group.value, depends_on: [...deps],
      model_hint: hModel.value ? { model: hModel.value, effort: hEffort.value || undefined, reason: hReason.value } : null,
      touches: touches.value.split(',').map((x) => x.trim()).filter(Boolean),
      acceptance: [...critBox.querySelectorAll('.crit')].map((x) => x._get()) };
    const res = await api('/api/requirement', body, (d) => `${d.id} saved`);
    if (res) { UI.lastGroup = group.value; UI.open.add(res.id); close(); render(); }
  };
  modal(isNew ? `New requirement in ${UI.version}` : `Edit ${r.id}`, [
    h('datalist', { id: 'grouplist' }, groups.map((g) => h('option', { value: g }))),
    h('label', { class: 'field' }, 'Title', title, counted(title, 60)),
    h('label', { class: 'field' }, 'Description', desc),
    h('div', { class: 'row' }, h('label', { class: 'field grow' }, 'Priority', prio), h('label', { class: 'field', style: { flex: 2 } }, 'Group', group)),
    h('div', { class: 'field' }, h('span', { class: 'small ink2' }, 'Acceptance criteria'), critBox,
      h('div', null, h('button', { class: 'btn sm ghost', onclick: () => addCrit().focus() }, '+ Criterion'), h('span', { class: 'small muted' }, '  Enter in a criterion adds the next one'))),
    h('label', { class: 'field' }, h('span', null, 'Expected files ', h('span', { class: 'hint' }, '(globs, comma separated — used to find hazards)')), touches),
    h('div', { class: 'field' }, h('span', { class: 'small ink2' }, 'Depends on ', h('span', { class: 'hint' }, '(builds after these)')), depBox),
    h('div', { class: 'field' }, h('span', { class: 'small ink2' }, 'Suggested model ', h('span', { class: 'hint' }, '(pre-flight warns when its agent uses another)')),
      h('div', { class: 'row' }, h('div', { style: { width: '130px' } }, hModel), h('div', { style: { width: '130px' } }, hEffort), h('div', { class: 'grow' }, hReason))),
    !isNew && (r.review || []).length ? h('div', { class: 'small muted' }, 'Editing keeps the review notes and hazards; Claude may add new ones when it reviews again.') : null,
  ], (close) => [
    h('span', { class: 'small muted grow' }, 'Ctrl+Enter saves · Esc closes'),
    h('button', { class: 'btn', onclick: close }, 'Cancel'),
    h('button', { class: 'btn primary', 'data-primary': '', onclick: () => save(close) }, isNew ? 'Create' : 'Save'),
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
    open.length ? [h('div', { class: 'section-title' }, h('h2', null, 'Waiting for you'), chip('warn', String(open.length))), open.map((x) => decisionCard(x))] : null,
    h('div', { class: 'section-title' }, h('h2', null, 'Decided')),
    rest.length ? h('div', { class: 'card', style: { padding: 0 } }, h('table', { class: 't' },
      h('tr', null, h('th', null, 'ID'), h('th', null, 'Question'), h('th', null, 'Chosen'), h('th', null, 'Why (your words)'), h('th', null, 'Stage'), h('th', null, 'Date')),
      rest.map((x) => h('tr', { class: 'click', 'data-id': x.id, onclick: () => { const close = modal(`${x.id} · ${x.title}`, decisionCard(x, true, () => close())); } },
        h('td', { class: 'mono nolink' }, x.id), h('td', null, x.title, ' ', discChip(x.id)),
        h('td', null, h('b', null, x.chosen), ' ', x.options?.find((o) => o.key === x.chosen)?.name || ''),
        h('td', { class: 'ink2' }, x.rationale || ''), h('td', null, h('span', { class: 'chip outline' }, x.stage)), h('td', { class: 'muted small' }, x.date)))))
      : h('div', { class: 'empty' }, 'No decisions recorded yet.'));
}

function decisionCard(x, readOnly, closeModal) {
  const decided = x.status !== 'open';
  const prev = (x.history || []).at(-1);
  const reopen = async () => {
    closeModal?.();
    if (await api('/api/decision/reopen', { id: x.id }, `${x.id} is open again`)) {
      UI.decPick[x.id] = x.chosen; UI.decWhy[x.id] = x.rationale || ''; UI.focus = x.id; render();
    }
  };
  const del = () => { closeModal?.(); confirmDelete(x.id, `Removes the decision “${x.title}”` + (decided ? ' and your choice. To pick another option instead, use Change my choice.' : '.'), '/api/decision/delete'); };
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
  return h('div', { class: 'card dec', 'data-id': x.id },
    h('div', { class: 'row' }, h('span', { class: 'mono muted nolink' }, x.id), h('h2', { class: 'grow' }, x.title), h('span', { class: 'chip outline' }, x.stage),
      decided ? chip('pass', 'decided') : chip('warn', 'open'),
      h('button', { class: 'btn sm ghost danger', onclick: del }, 'Delete')),
    x.context ? h('div', { class: 'context' }, x.context.trim()) : null,
    h('table', { class: 't opts' },
      h('tr', null, h('th', null, ''), h('th', null, 'Option'), h('th', null, 'Pros'), h('th', null, 'Cons'), h('th', null, 'Effort')), rows),
    x.recommendation && D().config.peer?.recommend ? h('div', { class: 'small ink2', style: { marginTop: '8px' } }, `Claude would pick ${x.recommendation.key}: ${x.recommendation.reason}`) : null,
    !decided && prev ? h('div', { class: 'small dec-prev' }, h('span', { class: 'muted' }, `Before (reopened ${prev.reopened}): `), h('b', null, prev.chosen), ' — ', prev.rationale) : null,
    decided ? h('div', { class: 'row', style: { marginTop: '10px' } },
      h('div', { class: 'small grow' }, h('span', { class: 'muted' }, 'Your reason: '), x.rationale),
      h('button', { class: 'btn sm', title: 'Reopen it; your current choice and reason stay in its history', onclick: reopen }, 'Change my choice'))
      : readOnly ? null : h('div', { class: 'col', style: { marginTop: '12px' } }, why,
        h('div', { class: 'row' }, h('span', { class: 'grow small muted' }, pick ? `Choosing ${pick}` : 'Pick an option above'),
          h('button', { class: 'btn primary', disabled: !pick, onclick: () => api('/api/decision/choose', { id: x.id, key: pick, rationale: why.value }, `${x.id} decided`) }, 'Decide'))),
    discussionPanel(x.id, readOnly));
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
        const row = h('tr', { class: 'click', 'data-id': f.id, onclick: () => { UI.flagOpen = UI.flagOpen === f.id ? null : f.id; render(); } },
          h('td', { class: 'mono nolink' }, f.id), h('td', null, chip(FLAG_STATE[f.status] || 'idle', f.status),
            f.severity === 'dispute' ? [' ', chip('warn', f.status === 'open' ? 'Needs you' : 'dispute')] : null),
          h('td', null, h('div', { class: 'mono' }, f.criterion), h('div', { class: 'small muted' }, reqTitle(f.criterion))),
          h('td', null, f.summary), h('td', { class: 'mono' }, f.agent || ''),
          h('td', null, runs.map((r, i) => [i ? ' ' : null, r])),
          h('td', { class: 'small muted' }, rel(f.opened_ts)));
        if (UI.flagOpen !== f.id) return [row];
        return [row, h('tr', null, h('td', { colspan: 7, style: { background: 'var(--sunken)' } },
          f.severity === 'dispute' && f.status === 'open' ? disputeBox(f) : null,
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

// A checker thinks a locked test doesn't match its criterion. Only the user can move the goal posts.
function disputeBox(f) {
  const why = h('input', { class: 'input', placeholder: 'Your reason (required to reopen; the test writer gets these words)', value: UI.disputeWhy?.[f.id] || '',
    oninput: (e) => { (UI.disputeWhy = UI.disputeWhy || {})[f.id] = e.target.value; } });
  const crit = criteriaOf(D().requirements[f.criterion?.split('.')[0]]?.version || UI.version).find((c) => c.id === f.criterion);
  return h('div', { class: 'card', style: { margin: '0 0 12px', borderColor: 'var(--warn)' } },
    h('div', { class: 'subhead', style: { marginTop: 0 } }, 'Is the test right?'),
    h('div', { class: 'small' }, h('span', { class: 'muted' }, 'Criterion: '), h('b', { class: 'mono' }, f.criterion), ' ', crit?.text || ''),
    f.test ? h('div', { class: 'small' }, h('span', { class: 'muted' }, 'Test: '), h('span', { class: 'mono' }, f.test)) : null,
    h('div', { class: 'small' }, h('span', { class: 'muted' }, `${f.validator} says: `), f.summary),
    h('div', { class: 'small muted', style: { margin: '8px 0' } }, 'Until you decide, the builder isn’t sent after this criterion.'),
    why,
    h('div', { class: 'row', style: { marginTop: '8px' } },
      h('button', { class: 'btn sm', onclick: () => api('/api/tests/uphold', { flag: f.id, reason: why.value }, 'Upheld: the builder must meet this test') }, 'The test is right'),
      h('button', { class: 'btn sm primary', onclick: () => api('/api/tests/reopen', { flag: f.id, reason: why.value }, (r) => `${r.agent}'s tests reopened`) }, `Reopen ${f.agent}'s tests`),
      h('span', { class: 'small muted grow' }, 'Then tell Claude to continue the run.')));
}

// ---------------------------------------------------------------- discussions
// A thread per requirement or decision, kept in .forge/discussions/<ID>.jsonl.
// Claude answers in the user's session ("Forge: answer discussions"), or instantly
// from here when a logged-in `claude` command is available.
function threadOf(id) { return D().discussions?.[id] || []; }
function waitingOn(id) {
  const t = threadOf(id); const last = t[t.length - 1];
  return !!last && last.by === 'user' && last.kind !== 'settled';
}

function discChip(id) {
  const t = threadOf(id);
  if (!t.length) return null;
  const busy = D().asking?.[id]?.since;
  if (busy) return chip('active', 'Claude answering', 'pulse');
  return waitingOn(id) ? chip('warn', `${t.length} · Claude to answer`)
    : h('span', { class: 'chip outline', title: 'Discussion messages' }, '❝ ', `${t.length}`);
}

// minimal, safe markdown: paragraphs, bullets, **bold**, `code` — built as DOM, never innerHTML
function md(text) {
  const inline = (s) => s.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((part) =>
    part.startsWith('**') && part.endsWith('**') && part.length > 4 ? h('b', null, part.slice(2, -2))
      : part.startsWith('`') && part.endsWith('`') && part.length > 2 ? h('code', null, part.slice(1, -1)) : part);
  const out = []; let list = null;
  for (const raw of String(text).split('\n')) {
    const line = raw.trimEnd();
    const m = line.match(/^\s*(?:[-*•]|\d+\.)\s+(.*)$/);
    if (m) { if (!list) { list = h('ul'); out.push(list); } list.append(h('li', null, inline(m[1]))); continue; }
    list = null;
    if (!line.trim()) continue;
    const hd = line.match(/^#{1,4}\s+(.*)$/);
    out.push(hd ? h('div', { class: 'mdh' }, inline(hd[1])) : h('p', null, inline(line)));
  }
  return out;
}

function discussionPanel(id, readOnly) {
  const d = D(); const t = threadOf(id); const ask = d.asking?.[id]; const cli = d.discuss?.cli;
  const busy = !!ask?.since; const waiting = waitingOn(id);
  const expanded = UI.discOpen.has(id);
  const last = t[t.length - 1];
  const toggle = () => { expanded ? UI.discOpen.delete(id) : UI.discOpen.add(id); render(); };
  const title = h('div', { class: 'section-title disc-head' + (expanded ? ' open' : ''), style: { margin: '16px 0 6px' }, onclick: toggle,
    title: expanded ? 'Collapse' : 'Expand' },
    h('span', { class: 'chev' }, '▸'),
    h('h3', null, 'Discussion with Claude'),
    t.length ? h('span', { class: 'small muted' }, `${t.length} message${t.length === 1 ? '' : 's'}`) : null,
    waiting ? chip('warn', 'Waiting for Claude') : busy ? chip('active', 'Claude is answering', 'pulse')
      : last?.kind === 'settled' ? chip('pass', 'Concluded') : null,
    UI.discDraft[id] ? h('span', { class: 'small', style: { color: 'var(--warn-ink)' } }, 'unsent draft') : null,
    h('span', { class: 'grow' }),
    !expanded && last ? h('span', { class: 'small muted' }, `last ${rel(last.ts)}`) : null);
  if (!expanded) {
    return h('div', null, title, t.length ? null
      : h('div', { class: 'small muted', style: { marginLeft: '20px' } }, readOnly ? 'No discussion.' : 'Challenge it, ask why, explore alternatives. The thread stays with ' + id + '.'));
  }
  const msgs = h('div', { class: 'thread' }, t.map((m) => h('div', { class: `msg ${m.by}` + (m.kind === 'settled' ? ' settled' : '') },
    h('div', { class: 'mh' },
      h('b', null, m.by === 'user' ? 'You' : 'Claude'),
      m.kind === 'settled' ? chip('pass', 'Conclusion') : null,
      m.model ? h('span', { class: 'muted' }, m.model) : null,
      h('span', { class: 'grow' }),
      m.tokens ? h('span', { class: 'muted' }, `${tok(m.tokens)} tok`) : null,
      h('span', { class: 'muted', title: new Date(m.ts).toLocaleString() }, rel(m.ts)),
      !readOnly && m === last && m.by === 'user' && !busy ? h('button', { class: 'btn sm ghost withdraw', title: 'Take it back (Claude has not answered it)',
        onclick: () => api('/api/discuss/withdraw', { id }, m.kind === 'settled' ? 'Conclusion withdrawn' : 'Message withdrawn') }, 'Withdraw') : null),
    h('div', { class: 'mt' }, m.by === 'claude' ? md(m.text) : m.text))));

  const status = busy ? h('div', { class: 'row small', style: { color: 'var(--accent)' } }, chip('active', `Claude (${ask.model}) is answering`, 'pulse'), h('span', { 'data-since': ask.since }))
    : ask?.error ? h('div', { class: 'row small' }, chip('fail', 'No answer'), h('span', { class: 'ink2' }, ask.error))
    : waiting ? h('div', { class: 'waiting small' },
      h('span', null, chip('warn', 'Waiting for Claude'), ' In your Claude session, say ', h('code', null, 'Forge: answer discussions'), '.'),
      h('button', { class: 'btn sm ghost', onclick: () => { navigator.clipboard?.writeText('Forge: answer discussions'); toast('Copied'); } }, 'Copy'),
      cli ? h('button', { class: 'btn sm', onclick: () => api('/api/discuss/ask', { id }, (r) => `Asked Claude (${r.model})`) }, `Ask now (${d.discuss.model})`) : null)
    : null;

  if (readOnly) return h('div', null, title, t.length ? msgs : h('div', { class: 'small muted' }, 'No discussion.'), status);

  const box = h('textarea', { class: 'input', rows: 2, value: UI.discDraft[id] || '',
    placeholder: t.length ? 'Reply…' : 'What do you want to question or explore?',
    oninput: (e) => { UI.discDraft[id] = e.target.value; } });
  const send = async (settle, askNow) => {
    if (!box.value.trim()) { toast('Write something first', true); return; }
    const ok = await api('/api/discuss', { id, text: box.value, settle }, settle ? 'Conclusion recorded' : 'Sent');
    if (!ok) return;
    UI.discDraft[id] = '';
    if (askNow) await api('/api/discuss/ask', { id }, (r) => `Asked Claude (${r.model})`);
    render();
  };
  box.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) send(false, cli); });
  return h('div', null, title, t.length ? msgs : null, status,
    h('div', { class: 'composer' }, box,
      h('div', { class: 'row' },
        h('span', { class: 'grow small muted' }, cli ? 'Ctrl+Enter sends and asks Claude' : 'Claude answers in your session'),
        h('button', { class: 'btn sm ghost', disabled: busy, title: 'Record what you concluded. Claude will propose the edits it implies; you approve them.', onclick: () => send(true) }, 'Record conclusion'),
        cli ? h('button', { class: 'btn sm', disabled: busy, onclick: () => send(false, false) }, 'Send') : null,
        h('button', { class: 'btn sm primary', disabled: busy, onclick: () => send(false, cli) }, cli ? `Send & ask (${d.discuss.model})` : 'Send'))));
}

// ---------------------------------------------------------------- token budget
function budgetCard() {
  const u = vstatus().usage || { runs: [], total: 0, discussion_tokens: 0 };
  const b = u.budget; const pct = b ? u.total / b : null;
  const st = pct == null ? null : pct >= 1 ? 'fail' : pct >= 0.8 ? 'warn' : 'pass';
  const stLabel = { pass: 'within budget', warn: `${Math.round(pct * 100)}% used`, fail: 'over budget' }[st];
  const rows = [...u.runs];
  if (u.discussion_tokens) rows.push({ id: null, tokens: u.discussion_tokens, label: `Discussions · ${u.discussion_replies} repl${u.discussion_replies === 1 ? 'y' : 'ies'}` });
  const max = Math.max(1, ...rows.map((r) => r.tokens || 0));
  let cum = 0;
  return h('div', { class: 'card budget' },
    h('div', { class: 'row', style: { alignItems: 'flex-start' } },
      h('div', { class: 'grow' },
        h('div', { class: 'k' }, `Tokens spent on ${UI.version}`),
        h('div', { class: 'row', style: { alignItems: 'baseline', gap: '10px' } },
          h('div', { class: 'v' }, tok(u.total)),
          b ? h('span', { class: 'muted' }, `of ${tok(b)} budget`) : h('span', { class: 'muted small' }, 'no budget set'),
          st ? chip(st, stLabel) : null)),
      h('button', { class: 'btn sm', onclick: () => editBudget(b) }, b ? 'Change budget' : 'Set budget')),
    b ? h('div', { class: 'meter', title: `${u.total.toLocaleString()} of ${b.toLocaleString()} tokens` },
      h('div', { class: `fill ${st}`, style: { width: `${Math.min(100, pct * 100)}%` } })) : null,
    rows.length ? h('div', { class: 'brows' },
      h('div', { class: 'brow head' }, h('span', null, 'Run'), h('span', null, 'Result'), h('span', null, 'Tokens per run'), h('span', { class: 'num' }, 'Run'), h('span', { class: 'num' }, 'Total')),
      rows.map((r) => {
        cum += r.tokens || 0;
        const models = Object.entries(r.by_model || {}).map(([k, v]) => `${k} ${tok(v)}`).join(' · ');
        return h('div', { class: 'brow', title: models ? `${r.id}: ${models}` : '' },
          h('span', { class: r.id ? 'mono' : 'small ink2' }, r.id || r.label),
          h('span', null, r.id ? chip(RUN_STATE[r.result] || 'idle', r.result, r.result === 'running' ? 'pulse' : '') : null),
          h('div', { class: 'track' }, h('div', { class: 'fill' + (r.id ? '' : ' alt'), style: { width: `${((r.tokens || 0) / max) * 100}%` } })),
          h('span', { class: 'num' }, tok(r.tokens)),
          h('span', { class: 'num muted' }, tok(cum)));
      }))
      : h('div', { class: 'small muted', style: { marginTop: '8px' } }, 'No tokens spent yet. Runs and Claude’s replies in discussions count here.'));
}

function editBudget(cur) {
  const input = h('input', { class: 'input', type: 'number', min: 0, step: 50000, value: cur || '', placeholder: 'e.g. 500000' });
  const hint = h('div', { class: 'small muted' });
  const upd = () => { hint.textContent = input.value ? `${tok(+input.value)} tokens for everything ${UI.version} still needs` : 'Blank removes the budget.'; };
  input.addEventListener('input', upd); upd();
  modal(`Token budget for ${UI.version}`, [
    h('p', null, 'A ceiling for the whole version: every run plus Claude’s replies in discussions. The board warns at 80%. A single run is still limited by its pipeline’s own budget.'),
    h('label', { class: 'field' }, 'Max tokens', input), hint,
  ], (close) => [h('button', { class: 'btn', onclick: close }, 'Cancel'),
    h('button', { class: 'btn primary', onclick: async () => { if (await api('/api/version/budget', { id: UI.version, max_tokens: input.value ? +input.value : null }, 'Budget saved')) { close(); render(); } } }, 'Save')]);
}
