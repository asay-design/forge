/* Forge board v2 — How it works: the documented blocks, now or as of a closed version. */
'use strict';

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
  return h('div', { class: 'col gap' },
    h('div', { class: 'toolbar' }, h('h1', null, 'How it works'),
      h('select', { class: 'input', style: { width: 'auto' }, onchange: (e) => { UI.docTag = e.target.value; UI.docBlock = null; render(); } },
        h('option', { value: '', selected: !tag }, 'Now'), d.tags.map((t) => h('option', { value: t, selected: tag === t }, `As of ${t}`))),
      h('div', { class: 'grow' }), askBtn(null, 'Ask about the project')),
    blocks.length ? h('div', { class: 'dag-wrap' }, blockMap(docs, sel)) : h('div', { class: 'empty' },
      'Nothing documented yet. Each iteration ends with a technical review that explains what was built and adds it here.'),
    sel ? blockDoc(sel, tag, snap) : null);
}

function blockMap(docs, sel) {
  const g = { nodes: docs.blocks.map((b) => ({ id: b.id, label: b.name })), edges: docs.edges || [] };
  const el = flowDiagram(g);
  el.querySelectorAll('rect.fn').forEach((r, i) => {
    const b = docs.blocks[i];
    r.classList.add('click');
    if (sel && b.id === sel.id) r.classList.add('on');
    r.addEventListener('click', () => { UI.docBlock = b.id; render(); });
  });
  return el;
}

function blockDoc(b, tag, snap) {
  const d = D();
  const key = (tag || 'now') + ':' + b.id;
  UI.docText = UI.docText || {};
  if (UI.docText[key] == null) {
    UI.docText[key] = '';
    getText(`/api/doc/${b.id}` + (tag ? `?tag=${encodeURIComponent(tag)}` : '')).then((t) => { UI.docText[key] = t || '(no document)'; render(); });
  }
  const decs = (b.decisions || []).map((x) => (snap?.decisions || d.decisions)[x]).filter(Boolean);
  const notes = Object.values(snap?.notes || d.notes).filter((n) => n.ref === 'docs:' + b.id || (b.iterations || []).includes(n.iteration));
  return h('div', { class: 'grid2' },
    h('div', { class: 'card' }, h('div', { class: 'row' }, h('h2', { class: 'grow' }, b.name), tag ? null : askBtn('docs:' + b.id)),
      h('p', { class: 'ink2' }, b.summary), md(UI.docText[key])),
    h('div', { class: 'card' },
      h('div', { class: 'subhead' }, 'Files'), h('div', { class: 'files' }, (b.files || []).map((f) => h('div', null, f))),
      h('div', { class: 'subhead' }, 'Built in'), h('div', null, (b.iterations || []).map((i) => h('div', null, `${i} · ${(snap?.iterations || d.iterations)[i]?.title || ''}`))),
      decs.length ? h('div', null, h('div', { class: 'subhead' }, 'Why it is this way'), decs.map((x) => h('div', { class: 'small' }, `${x.id} · ${x.title}: `,
        h('b', null, (x.options || []).find((o) => o.key === x.chosen)?.name || x.chosen || 'open'), x.rationale ? ` · ${x.rationale}` : ''))) : null,
      notes.length ? h('div', null, h('div', { class: 'subhead' }, 'Consultations'), notes.map((n) => h('div', { class: 'small click', onclick: () => showNote(n.id) }, `${n.id} · ${n.summary}`))) : null));
}
