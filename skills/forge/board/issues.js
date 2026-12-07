/* Forge board v2 — Issues: every problem you reported while trying a build, across iterations, and where each one stands. */
'use strict';

const ISS_LABEL = { open: 'needs a fix', planned: 'fix planned', unconfirmed: 'confirm it is gone', fixed: 'fixed', wontfix: 'closed' };
const ISS_CHIP = { open: 'warn', unconfirmed: 'warn', planned: 'idle', fixed: 'pass', wontfix: 'idle' };
function issueChip(x) { return chip(ISS_CHIP[x.status] || 'idle', ISS_LABEL[x.status] || x.status); }

function viewIssues() {
  const d = D(); const f = UI.issFilter;
  let all = Object.values(d.issues);
  if (f.scope === 'version') all = all.filter((x) => x.version === UI.version);
  const waiting = all.filter((x) => ['open', 'unconfirmed'].includes(x.status));
  const groups = { waiting: (x) => ['open', 'unconfirmed'].includes(x.status), planned: (x) => x.status === 'planned',
    fixed: (x) => x.status === 'fixed', wontfix: (x) => x.status === 'wontfix', all: () => true };
  const status = f.status === 'auto' ? (waiting.length ? 'waiting' : 'all') : f.status;
  const shown = all.filter(groups[status]).sort((a, b) => b.id.localeCompare(a.id));
  const n = (k) => all.filter(groups[k]).length;
  const sel = UI.issSel && d.issues[UI.issSel];
  const table = shown.length ? h('table', { class: 't' },
    h('thead', null, h('tr', null, ['ID', 'Problem', 'Found in', 'Fix', 'State'].map((x) => h('th', null, x)))),
    h('tbody', null, shown.map((x) => h('tr', { class: 'click' + (UI.issSel === x.id ? ' sel' : ''), onclick: () => { UI.issSel = x.id; render(); } },
      h('td', { class: 'mono nowrap' }, x.id), h('td', null, h('div', { class: 'clamp2' }, x.text)),
      h('td', { class: 'mono small nowrap' }, x.iteration || ''),
      h('td', { class: 'mono small nowrap' }, [x.fixed_by, ...(x.attempts || []).map((a) => a.iteration)].filter(Boolean).reverse().join(' ← ') || '–'),
      h('td', { class: 'nowrap' }, issueChip(x))))))
    : h('div', { class: 'empty' }, status === 'waiting' ? 'Nothing waits for you here.' : 'No issues match.');
  return h('div', { class: 'col gap' },
    h('div', { class: 'toolbar' }, h('h1', null, 'Issues'),
      hint('Problems you report when you try a build. Each one gets a fix iteration; when that fix is accepted you confirm the problem is gone, or say it still happens and it waits for another fix with what was tried.'),
      h('div', { class: 'grow' }),
      h('div', { class: 'seg' }, [['version', `Version ${versionOf(UI.version).label || ''}`], ['all', 'All versions']].map(([v, l]) =>
        h('button', { class: f.scope === v ? 'on' : '', onclick: () => { f.scope = v; render(); } }, l)))),
    h('div', { class: 'seg big' }, [['waiting', `Waiting for you${waiting.length ? ' · ' + waiting.length : ''}`], ['planned', `Being fixed · ${n('planned')}`],
      ['fixed', `Fixed · ${n('fixed')}`], ['wontfix', `Closed · ${n('wontfix')}`], ['all', `All · ${n('all')}`]].map(([v, l]) =>
      h('button', { class: (status === v ? 'on' : '') + (v === 'waiting' && waiting.length ? ' pend' : ''), onclick: () => { f.status = v; render(); } }, l))),
    sel ? h('div', { class: 'split' }, h('div', { class: 'list-pane wide' }, table),
      h('div', { class: 'detail-pane' }, h('div', { class: 'row' }, h('div', { class: 'grow' }),
        h('button', { class: 'btn sm ghost', title: 'Close', onclick: () => { UI.issSel = null; render(); } }, '×')), issueDetail(sel)))
      : table);
}

function issueDetail(x) {
  const d = D();
  const it = (id) => d.iterations[id];
  const steps = [h('div', { class: 'tl-i' }, h('b', null, x.date || ''), ` reported while trying ${x.iteration}`)];
  (x.attempts || []).forEach((a) => steps.push(h('div', { class: 'tl-i bad' }, h('b', null, a.date), ` ${a.iteration || 'a fix'} (${it(a.iteration)?.title || ''}) did not fix it: `, h('i', null, a.still))));
  if (x.fixed_by) steps.push(h('div', { class: 'tl-i' + (x.status === 'fixed' ? ' good' : '') }, `Fix: ${x.fixed_by} · `, stepChip(it(x.fixed_by) || { step: 'spec' })));
  if (x.confirmed) steps.push(h('div', { class: 'tl-i good' }, h('b', null, x.confirmed.date), ' you saw it gone'));
  if (x.closed) steps.push(h('div', { class: 'tl-i' }, h('b', null, x.closed.date), ` closed: ${x.closed.reason}`));
  return h('div', { class: 'col gap' },
    h('div', { class: 'row' }, h('h2', { class: 'grow' }, x.id), issueChip(x), askBtn(x.id)),
    h('div', { class: 'quote' }, x.text),
    h('div', { class: 'tl' }, steps),
    issueActions(x));
}

function issueActions(x) {
  const btn = (label, fn, primary) => h('button', { class: 'btn sm' + (primary ? ' primary' : ''), onclick: fn }, label);
  if (x.status === 'open') return h('div', { class: 'row wrap' }, btn('Plan a fix', () => planFix(x), true), btn('Not a problem…', () => closeIssueDialog(x)));
  if (x.status === 'unconfirmed') return h('div', { class: 'row wrap' },
    h('span', { class: 'small muted grow' }, `${x.fixed_by} was accepted. Is the problem gone in your project?`),
    btn('Still happens…', () => reopenIssueDialog(x)), btn('It is gone', () => api('/api/issue/confirm', { id: x.id }, `${x.id} fixed`), true));
  if (x.status === 'planned') return h('div', { class: 'row' }, btn(`Open ${x.fixed_by}`, () => goto(x.fixed_by)));
  return h('div', { class: 'row' }, h('div', { class: 'grow' }), btn('Still happens…', () => reopenIssueDialog(x)));
}

function planFix(x) {
  const tried = (x.attempts || []).length ? ` (already tried: ${x.attempts.map((a) => a.iteration).join(', ')})` : '';
  return api('/api/it/new', { description: `Fix: ${x.text}${tried}`, title: `Fix ${x.id}`, fix: [x.id] }, 'Fix iteration created; Claude is drafting it');
}

function closeIssueDialog(x) {
  const r = h('input', { class: 'input', placeholder: 'Why it will not be fixed' });
  modal(`Close ${x.id}?`, [h('p', null, 'It stays in the record with your reason. Nothing is deleted.'), r],
    (close) => [h('button', { class: 'btn primary', onclick: async () => { if (await api('/api/issue/close', { id: x.id, reason: r.value }, 'Closed')) close(); } }, 'Close it')]);
}

function reopenIssueDialog(x) {
  const t = h('textarea', { class: 'input', rows: 3, placeholder: 'What still happens, in your words' });
  modal(`${x.id} still happens`, [h('p', { class: 'small' }, `It opens again. ${x.fixed_by || 'The last fix'} stays in its history, so the next fix's draft knows what was already tried.`), t],
    (close) => [h('button', { class: 'btn primary', onclick: async () => { if (!t.value.trim()) return toast('Say what still happens', true);
      if (await api('/api/issue/reopen', { id: x.id, text: t.value }, `${x.id} open again`)) close(); } }, 'Reopen')]);
}

// the issues an iteration found or fixes, for its page in Plan
function iterationIssues(it) {
  const d = D();
  const found = (it.issues || []).map((i) => d.issues[i]).filter(Boolean);
  const fixes = (it.fixes || []).map((i) => d.issues[i]).filter(Boolean);
  if (!found.length && !fixes.length) return null;
  const row = (x) => h('div', { class: 'iss-row click', onclick: () => goto(x.id) }, h('span', { class: 'mono small' }, x.id),
    h('span', { class: 'grow clamp1' }, x.text), issueChip(x));
  const waiting = [...found, ...fixes].filter((x) => ['open', 'unconfirmed'].includes(x.status)).length;
  return section(`it-iss:${it.id}`, 'Issues', [
    fixes.length ? h('div', null, h('div', { class: 'subhead' }, 'This iteration fixes'), fixes.map(row)) : null,
    found.length ? h('div', null, h('div', { class: 'subhead' }, 'Found while trying it'), found.map(row)) : null],
  { open: waiting > 0, badge: waiting ? chip('warn', `${waiting} waiting`) : `${found.length + fixes.length}` });
}
