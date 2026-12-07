/* Forge board v2 — How it works: the documented blocks, now or as of a closed version.
   It has to stay readable with many blocks: blocks are listed by area (searchable, folding), and the map shows either
   the selected block with its neighbours, the areas and what flows between them, or everything. */
'use strict';

const blockGroup = (b) => b.group || ((b.files || [])[0]?.includes('/') ? b.files[0].split('/').slice(0, -1).join('/') + '/' : 'Project root');

function viewHow() {
  const d = D();
  const tag = UI.docTag;
  const snap = tag ? UI.docSnap?.[tag] : null;
  if (tag && !snap) {
    getJson('/api/at/' + tag).then((x) => { UI.docSnap = { ...(UI.docSnap || {}), [tag]: x || { docs: { blocks: [], edges: [] } } }; render(); });
    return h('div', { class: 'empty' }, `Loading how it worked in ${tag}…`);
  }
  const docs = snap ? snap.docs : d.docs;
  const blocks = docs.blocks || [];
  const sel = blocks.find((b) => b.id === UI.docBlock) || blocks[0];
  const head = h('div', { class: 'toolbar' }, h('h1', null, 'How it works'),
    h('select', { class: 'input', style: { width: 'auto' }, onchange: (e) => { UI.docTag = e.target.value; UI.docBlock = null; render(); } },
      h('option', { value: '', selected: !tag }, 'Now'), d.tags.map((t) => h('option', { value: t, selected: tag === t }, `As of ${t}`))),
    h('span', { class: 'muted small' }, `${blocks.length} block(s)`),
    h('div', { class: 'grow' }), askBtn(null, 'Ask about the project'));
  if (!blocks.length) return h('div', { class: 'col gap' }, head, h('div', { class: 'empty' },
    'Nothing documented yet. Each iteration ends with a technical review that adds what it built here.'));
  return h('div', { class: 'col gap' }, head,
    h('div', { class: 'split how' }, blockList(blocks, sel), h('div', { class: 'detail-pane col gap' }, mapSection(docs, sel), blockDoc(sel, tag, snap))));
}

function blockList(blocks, sel) {
  const groups = {};
  blocks.forEach((b) => (groups[blockGroup(b)] = groups[blockGroup(b)] || []).push(b));
  const find = h('input', { class: 'input', type: 'search', placeholder: 'Find a block or file', value: UI.howFind });
  const items = [];
  const list = h('div', { class: 'col' }, Object.entries(groups).sort(([a], [b]) => a.localeCompare(b)).map(([g, bs]) =>
    section('how-g:' + g, g, () => bs.map((b) => {
      const el = h('div', { class: 'li tight' + (sel && b.id === sel.id ? ' on' : ''), onclick: () => { UI.docBlock = b.id; render(); } },
        h('div', null, b.name), h('div', { class: 'small muted clamp1' }, b.summary));
      el.dataset.find = `${b.name} ${b.summary} ${(b.files || []).join(' ')}`.toLowerCase();
      items.push(el);
      return el;
    }), { open: Object.keys(groups).length <= 4 || bs.includes(sel), badge: bs.length, cls: 'sub' })));
  const filter = () => {  // in place: a redraw would take the focus away from the box
    UI.howFind = find.value; const q = find.value.trim().toLowerCase();
    items.forEach((el) => { el.style.display = !q || el.dataset.find.includes(q) ? '' : 'none'; });
  };
  find.addEventListener('input', filter);
  setTimeout(filter, 0);
  return h('div', { class: 'list-pane' }, find, list);
}

function mapSection(docs, sel) {
  const blocks = docs.blocks; const edges = docs.edges || [];
  const big = blocks.length > 10;
  const groups = [...new Set(blocks.map(blockGroup))];
  const mode = UI.howMode || (big ? 'around' : 'all');
  const seg = h('div', { class: 'seg' }, [['around', 'Around this block'], groups.length > 1 ? ['areas', `Areas · ${groups.length}`] : null, ['all', 'Everything']]
    .filter(Boolean).map(([v, l]) => h('button', { class: mode === v ? 'on' : '', onclick: () => { UI.howMode = v; render(); } }, l)));
  const pick = (id) => { UI.docBlock = id; render(); };
  return section('how-map', 'Map', () => {
    if (mode === 'areas' && groups.length > 1) {
      const of = Object.fromEntries(blocks.map((b) => [b.id, blockGroup(b)]));
      const links = {};
      edges.forEach((e) => { const a = of[e.from], b = of[e.to]; if (a && b && a !== b) { const k = a + '\u0000' + b; links[k] = (links[k] || 0) + 1; } });
      const g = { nodes: groups.map((x) => ({ id: x, label: `${x} (${blocks.filter((b) => blockGroup(b) === x).length})` })),
        edges: Object.entries(links).map(([k, n]) => { const [from, to] = k.split('\u0000'); return { from, to, label: `${n} link(s)` }; }) };
      return [flowDiagram(g, { selected: sel && blockGroup(sel), onNode: (x) => { UI.open['how-g:' + x] = true; UI.howMode = 'around';
        UI.docBlock = blocks.find((b) => blockGroup(b) === x)?.id; render(); } }), h('div', { class: 'small muted' }, 'Click an area to see its blocks.')];
    }
    if (mode === 'around' && sel) {
      const near = edges.filter((e) => e.from === sel.id || e.to === sel.id);
      const ids = new Set([sel.id, ...near.map((e) => e.from), ...near.map((e) => e.to)]);
      const g = { nodes: blocks.filter((b) => ids.has(b.id)).map((b) => ({ id: b.id, label: b.name })), edges: near };
      return [flowDiagram(g, { selected: sel.id, onNode: pick }),
        near.length ? null : h('div', { class: 'small muted' }, 'No recorded links to other blocks.')];
    }
    return flowDiagram({ nodes: blocks.map((b) => ({ id: b.id, label: b.name })), edges }, { selected: sel?.id, onNode: pick });
  }, { actions: seg });
}

function blockDoc(b, tag, snap) {
  if (!b) return null;
  const d = D();
  const key = (tag || 'now') + ':' + b.id;
  UI.docText = UI.docText || {};
  if (UI.docText[key] == null) {
    UI.docText[key] = '';
    getText(`/api/doc/${b.id}` + (tag ? `?tag=${encodeURIComponent(tag)}` : '')).then((t) => { UI.docText[key] = t || '(no document)'; render(); });
  }
  const decs = (b.decisions || []).map((x) => (snap?.decisions || d.decisions)[x]).filter(Boolean);
  const notes = Object.values(snap?.notes || d.notes).filter((n) => n.ref === 'docs:' + b.id || (b.iterations || []).includes(n.iteration));
  const its = snap?.iterations || d.iterations;
  return h('div', { class: 'card col' },
    h('div', { class: 'row' }, h('h2', { class: 'grow' }, b.name), h('span', { class: 'chip idle' }, blockGroup(b)), tag ? null : askBtn('docs:' + b.id)),
    h('p', { class: 'ink2 nomargin' }, b.summary),
    section('how-doc', 'Explanation', () => md(UI.docText[key]), { cls: 'sub' }),
    section('how-files', 'Files', () => h('div', { class: 'files' }, (b.files || []).map((f) => h('div', null, f))), { open: false, cls: 'sub', badge: (b.files || []).length }),
    section('how-built', 'Built in', () => (b.iterations || []).map((i) => h('div', { class: 'small' }, `${i} · ${its[i]?.title || ''}`)),
      { open: false, cls: 'sub', badge: (b.iterations || []).length }),
    decs.length ? section('how-why', 'Why it is this way', () => decs.map((x) => h('div', { class: 'small dec-line' }, `${x.id} · ${x.title}: `,
      h('b', null, (x.options || []).find((o) => o.key === x.chosen)?.name || x.chosen || 'open'))), { open: false, cls: 'sub', badge: decs.length }) : null,
    notes.length ? section('how-notes', 'Consultations', () => notes.map((n) => h('div', { class: 'small click', onclick: () => showNote(n.id) }, `${n.id} · ${n.summary}`)),
      { open: false, cls: 'sub', badge: notes.length }) : null);
}
