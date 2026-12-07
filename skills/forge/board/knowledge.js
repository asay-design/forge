/* Forge board v2 — Knowledge: what the chat explained, kept by version so it can be found again later. */
'use strict';

function viewKnowledge() {
  const d = D();
  const all = Object.values(d.knowledge || {});
  const ver = UI.knVersion === undefined ? UI.version : UI.knVersion;  // '' = every version
  const q = (UI.knQuery || '').toLowerCase();
  let items = all.filter((k) => !ver || k.version === ver);
  if (UI.knTopic) items = items.filter((k) => (k.topic || 'general') === UI.knTopic);
  if (q) items = items.filter((k) => `${k.title} ${k.body} ${k.topic}`.toLowerCase().includes(q));
  const topics = [...new Set(all.filter((k) => !ver || k.version === ver).map((k) => k.topic || 'general'))].sort();
  const sel = UI.knSel && d.knowledge?.[UI.knSel];
  const search = h('input', { class: 'input', placeholder: 'Search', value: UI.knQuery || '', style: { maxWidth: '240px' } });
  search.addEventListener('input', () => { UI.knQuery = search.value; clearTimeout(UI.knT); UI.knT = setTimeout(() => { render(); const el = $('#kn-search'); el?.focus(); el?.setSelectionRange(99, 99); }, 250); });
  search.id = 'kn-search';
  return h('div', { class: 'col gap' },
    h('div', { class: 'toolbar' }, h('h1', null, 'Knowledge'),
      h('select', { class: 'input', style: { width: 'auto' }, onchange: (e) => { UI.knVersion = e.target.value; UI.knTopic = null; render(); } },
        h('option', { value: '', selected: !ver }, 'Every version'),
        Object.values(d.versions).map((v) => h('option', { value: v.id, selected: ver === v.id }, `Taught in ${v.label} · ${v.name || ''}`))),
      h('div', { class: 'grow' }), search),
    h('p', { class: 'muted small' }, 'When the chat explains something you did not know, it is kept here, dated and linked to the version and the question that led to it. You can correct or remove any entry.'),
    topics.length > 1 ? h('div', { class: 'row wrap' }, h('button', { class: 'chip click' + (!UI.knTopic ? ' active' : ''), onclick: () => { UI.knTopic = null; render(); } }, 'All topics'),
      topics.map((t) => h('button', { class: 'chip click' + (UI.knTopic === t ? ' active' : ''), onclick: () => { UI.knTopic = t; render(); } }, t))) : null,
    items.length ? h('div', { class: sel ? 'split' : '' },
      h('div', { class: sel ? 'list-pane wide' : 'kn-grid' }, items.slice().reverse().map((k) => knCard(k, !!sel))),
      sel ? h('div', { class: 'detail-pane' }, knDetail(sel)) : null)
      : h('div', { class: 'empty' }, all.length ? 'Nothing matches.' : 'Nothing yet. Ask the chat about anything you would like explained, for example where the map data comes from.'));
}

function knCard(k, compact) {
  const v = D().versions[k.version];
  return h('div', { class: 'card kn click' + (UI.knSel === k.id ? ' sel' : ''), onclick: () => { UI.knSel = k.id; render(); } },
    h('div', { class: 'row' }, h('span', { class: 'mono small' }, k.id), h('span', { class: 'chip idle' }, k.topic || 'general'), h('div', { class: 'grow' }),
      h('span', { class: 'small muted' }, `${v?.label || ''} · ${k.date || ''}`)),
    h('h3', null, k.title),
    compact ? null : h('div', { class: 'kn-body clamp' }, md(k.body)));
}

function knDetail(k) {
  const d = D(); const v = d.versions[k.version];
  return h('div', { class: 'col gap' },
    h('div', { class: 'row' }, h('span', { class: 'mono' }, k.id), h('span', { class: 'chip idle' }, k.topic || 'general'), h('div', { class: 'grow' }),
      h('button', { class: 'btn sm', onclick: () => editKnowledge(k) }, 'Edit'),
      h('button', { class: 'btn sm ghost', title: 'Close', onclick: () => { UI.knSel = null; render(); } }, '×')),
    h('h2', null, k.title),
    h('div', { class: 'kn-body' }, md(k.body)),
    h('div', { class: 'small muted' }, `Taught in ${v?.label || k.version} on ${k.date}`, k.edited ? ` · edited ${k.edited}` : '',
      k.iteration ? ` · during ${k.iteration}` : '', k.note ? ` · from consultation ${k.note}` : ''),
    k.question ? h('div', { class: 'small' }, h('span', { class: 'muted' }, 'You asked: '), k.question) : null,
    k.history?.length ? h('details', null, h('summary', { class: 'small muted' }, `${k.history.length} earlier wording(s)`),
      k.history.map((x) => h('div', { class: 'small kn-old' }, h('b', null, x.title), md(x.body)))) : null,
    askBtn(k.id, 'Ask more about this'));
}

function editKnowledge(k) {
  const title = h('input', { class: 'input', value: k.title });
  const topic = h('input', { class: 'input', value: k.topic || '' });
  const body = h('textarea', { class: 'input', rows: 10, value: k.body });
  modal(`Edit ${k.id}`, [h('label', { class: 'small muted' }, 'Title'), title, h('label', { class: 'small muted' }, 'Topic'), topic,
    h('label', { class: 'small muted' }, 'Explanation (Markdown)'), body],
  (close) => [h('button', { class: 'btn ghost', onclick: async () => { if (await api('/api/knowledge/delete', { id: k.id }, `${k.id} removed`)) { UI.knSel = null; close(); } } }, 'Remove'),
    h('button', { class: 'btn primary', onclick: async () => { if (await api('/api/knowledge/edit', { id: k.id, title: title.value, topic: topic.value, body: body.value }, 'Saved')) close(); } }, 'Save')]);
}
