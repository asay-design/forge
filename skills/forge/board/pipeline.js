/* Forge board — pipeline canvas: agents, validators, wiring, inspector, live overlay. */
'use strict';

const BW = 232, PORT_Y = 25;
const MODELS = ['haiku', 'sonnet', 'opus', 'fable'];
const EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max'];
const P = { id: null, doc: null, layout: null, dirty: false, sel: null, forVersion: null };

function pipelinesOf(vid) {
  return Object.entries(D().pipelines).filter(([, p]) => p.doc.version === vid).map(([id]) => id).sort();
}

function loadDraft(pid) {
  const src = D().pipelines[pid];
  P.id = pid; P.forVersion = UI.version; P.dirty = false; P.sel = null;
  P.doc = JSON.parse(JSON.stringify(src.doc));
  P.doc.agents = P.doc.agents || []; P.doc.validators = P.doc.validators || [];
  P.layout = JSON.parse(JSON.stringify(src.layout || {}));
  autoPlace();
}

function newDraft() {
  const cfg = D().config;
  P.id = null; P.forVersion = UI.version; P.dirty = true; P.sel = null;
  P.doc = { id: null, version: UI.version, agents: [], validators: [], budget: { max_loops: cfg.budget?.max_loops || 3 }, on_budget_exhausted: 'stop_and_report' };
  P.layout = {};
  addBlock('agent'); addBlock('validator');
  const a = P.doc.agents[0]; const v = P.doc.validators[0];
  v.feeds = [a.id];
  P.layout[v.id] = { x: P.layout[a.id].x + 400, y: P.layout[a.id].y };
  P.sel = null;
}

function autoPlace() {
  P.doc.agents.forEach((a, i) => { P.layout[a.id] = P.layout[a.id] || { x: 80, y: 60 + i * 230 }; });
  P.doc.validators.forEach((v, i) => {
    if (P.layout[v.id]) return;
    const fed = P.layout[(v.feeds || [])[0]];
    P.layout[v.id] = fed ? { x: fed.x + 400, y: fed.y } : { x: 480, y: 60 + i * 240 };
  });
}

function addBlock(kind) {
  const cfg = D().config.defaults || {};
  const list = kind === 'agent' ? P.doc.agents : P.doc.validators;
  const prefix = kind === 'agent' ? 'AG-' : 'VAL-';
  const n = 1 + Math.max(0, ...list.map((b) => +b.id.split('-')[1] || 0));
  const id = prefix + n;
  const def = cfg[kind] || {};
  const b = kind === 'agent'
    ? { id, name: `Agent ${n}`, role: 'build', model: def.model || 'sonnet', effort: def.effort || 'medium', requirements: [], owns: [], isolation: 'worktree' }
    : { id, name: `Validator ${n}`, kind: 'e2e', model: def.model || 'haiku', effort: def.effort || 'low', checks: [], command: '', tests: [], feeds: [] };
  list.push(b);
  const ys = Object.values(P.layout).map((p) => p.y);
  P.layout[id] = { x: kind === 'agent' ? 80 : 480, y: ys.length ? Math.max(...ys) + 230 : 60 };
  P.sel = id; P.dirty = true;
  return b;
}

function block(id) { return P.doc.agents.find((b) => b.id === id) || P.doc.validators.find((b) => b.id === id); }
function touch() { P.dirty = true; }

// ---------------------------------------------------------------- live overlay
function overlayRun() {
  if (!P.id) return null;
  const run = D().runs.find((r) => r.pipeline === P.id);
  return run || null;
}

function blockStates(detail) {
  // agent id -> { loops: [state...], max, state, label } ; validator id -> { state, label }
  if (!detail) return {};
  const pipe = detail.pipeline; const out = {};
  const maxOf = (a) => a.max_loops || pipe.budget?.max_loops || D().config.budget?.max_loops || 3;
  const feeds = {}; (pipe.validators || []).forEach((v) => { feeds[v.id] = (v.feeds || [])[0]; });
  const cur = {};
  for (const a of pipe.agents || []) out[a.id] = { loops: [], max: maxOf(a) };
  for (const e of detail.events) {
    if (e.kind === 'agent_started' && out[e.agent]) { cur[e.agent] = e.loop; out[e.agent].loops[e.loop - 1] = 'active'; out[e.agent].phase = 'building'; }
    if (e.kind === 'agent_finished' && out[e.agent]) { out[e.agent].phase = 'validating'; }
    if (e.kind === 'validator_started') { out[e.validator] = { state: 'active', label: 'running…' }; }
    if (e.kind === 'validator_result') {
      const a = feeds[e.validator]; const failed = (e.failed || []).length;
      out[e.validator] = { state: failed ? 'fail' : 'pass', label: `${(e.passed || []).length} passed · ${failed} failed` };
      if (out[a] && cur[a]) { out[a].loops[cur[a] - 1] = failed ? 'fail' : 'pass'; out[a].phase = failed ? 'failed' : 'passed'; }
    }
  }
  const running = detail.meta.result === 'running';
  for (const a of pipe.agents || []) {
    const s = out[a.id]; const last = s.loops[s.loops.length - 1];
    s.state = !s.loops.length ? 'idle' : last === 'active' ? 'active' : last;
    if (!running && s.state === 'active') s.state = 'idle';
    s.label = !s.loops.length ? 'not run' : s.state === 'active' ? `loop ${s.loops.length} · ${s.phase}` : `${s.loops.length}/${s.max} loops · ${s.state === 'pass' ? 'passing' : 'failing'}`;
  }
  return out;
}

// ---------------------------------------------------------------- view
function viewPipeline() {
  const v = version();
  const pids = pipelinesOf(UI.version);
  if (P.forVersion !== UI.version || (!P.dirty && P.id && !D().pipelines[P.id])) { P.doc = null; }
  if (!P.doc) {
    const want = v.pipeline && D().pipelines[v.pipeline] ? v.pipeline : pids[pids.length - 1];
    if (want) loadDraft(want);
  } else if (!P.dirty && P.id && D().pipelines[P.id]) {
    const keep = P.sel;
    loadDraft(P.id); // pick up changes made outside the board (e.g. by Claude)
    P.sel = keep && block(keep) ? keep : null;
  }
  if (!P.doc) {
    return h('div', { style: { padding: '24px' } }, h('div', { class: 'empty' },
      h('h2', null, `${UI.version} has no pipeline yet`),
      h('p', null, v.status === 'planning' ? 'Freeze the version first: the pipeline builds a fixed set of requirements.' : 'Place agents, assign requirements to them, and connect validators that check their work.'),
      h('button', { class: 'btn primary', onclick: () => { newDraft(); render(); } }, 'Create pipeline')));
  }
  const detail = UI.runDetail && UI.runDetail.meta.pipeline === P.id && !P.dirty ? UI.runDetail : null;
  const states = blockStates(detail);
  return h('div', { class: 'pipe' }, palette(), h('div', { class: 'center' }, pipeBar(pids, detail), canvas(states, detail)), inspector());
}

function pipeBar(pids, detail) {
  const used = P.id ? D().pipelines[P.id]?.used_by || [] : [];
  const sel = h('select', { class: 'input', style: { width: 'auto' }, onchange: (e) => {
    if (P.dirty && !confirm('Discard unsaved changes?')) { e.target.value = P.id || ''; return; }
    loadDraft(e.target.value); render(); } },
  pids.map((id) => h('option', { value: id, selected: id === P.id }, `${id}${id === version().pipeline ? ' (active)' : ''}`)),
  !P.id ? h('option', { value: '', selected: true }, 'New pipeline (unsaved)') : null);
  const run = overlayRun();
  return h('div', { class: 'bar' },
    sel,
    used.length ? h('span', { class: 'chip outline', title: 'Saving creates a new revision so these runs keep pointing at what they ran' }, `used by ${used.length} run(s)`) : null,
    h('button', { class: 'btn sm', onclick: () => { addBlock('agent'); render(); } }, '+ Agent'),
    h('button', { class: 'btn sm', onclick: () => { addBlock('validator'); render(); } }, '+ Validator'),
    h('div', { class: 'grow' }),
    detail ? h('span', { class: 'small muted' }, `Showing ${detail.meta.id} on the blocks`) : null,
    P.dirty ? h('span', { class: 'dirty' }, '● unsaved') : null,
    P.dirty && P.id ? h('button', { class: 'btn sm ghost', onclick: () => { loadDraft(P.id); render(); } }, 'Discard') : null,
    h('button', { class: 'btn sm' + (P.dirty ? ' primary' : ''), disabled: !P.dirty, onclick: savePipeline }, used.length && P.dirty ? 'Save as revision' : 'Save'),
    h('button', { class: 'btn sm', disabled: P.dirty || !P.id || run?.result === 'running', onclick: startRun }, '▶ Start run'));
}

async function savePipeline() {
  const res = await api('/api/pipeline', { doc: P.doc, layout: P.layout },
    (d) => d.revised_from ? `Saved as ${d.id} (${d.revised_from} was used by a run)` : `${d.id} saved`);
  if (res) { P.dirty = false; P.id = res.id; loadDraft(res.id); render(); }
}

function startRun() {
  const chk = D().pipelines[P.id]?.check || { errors: [] };
  const demo = D().demo;
  modal(`Start a run of ${P.id}`, [
    chk.errors.length ? h('div', { class: 'card', style: { borderColor: 'var(--bad)' } }, chip('fail', `${chk.errors.length} pre-flight error(s)`), h('p', null, 'Fix them before running.')) : null,
    h('p', null, 'Runs are orchestrated by Claude in your session, so it can spawn the agents with the models and effort you chose. Paste this to Claude:'),
    h('code', { class: 'cmd' }, `Forge: run ${P.id}`),
    h('p', { class: 'small muted' }, 'The board updates live while it runs — every loop, validator result and flag.'),
    demo ? h('div', { class: 'card' }, h('b', null, 'Demo mode'), h('p', { class: 'small' }, 'Simulate a run with made-up results — no model is called. Useful to see how the board tracks a run.')) : null,
  ], (close) => [
    h('button', { class: 'btn', onclick: () => { navigator.clipboard?.writeText(`Forge: run ${P.id}`); toast('Copied'); } }, 'Copy'),
    demo ? h('button', { class: 'btn primary', disabled: chk.errors.length > 0, onclick: async () => {
      const r = await api('/api/demo/simulate', { pipeline: P.id }, `Simulating ${P.id}…`);
      if (r) { close(); setTimeout(() => { UI.run = null; poll(); }, 1500); }
    } }, 'Simulate run') : null,
  ]);
}

// ---------------------------------------------------------------- palette (left)
function palette() {
  const reqs = reqsOf(UI.version).filter((r) => r.status !== 'dropped');
  const owner = {};
  P.doc.agents.forEach((a) => (a.requirements || []).forEach((r) => { owner[r] = a.id; }));
  const unassigned = reqs.filter((r) => !owner[r.id]);
  const groups = {};
  reqs.forEach((r) => (groups[groupOf(r)] = groups[groupOf(r)] || []).push(r));
  const names = Object.keys(groups).sort((a, b) => (a === 'Ungrouped') - (b === 'Ungrouped') || a.localeCompare(b));
  const clusters = hzOf(UI.version).clusters;
  const reqChip = (r) => h('div', {
    class: 'chip req' + (owner[r.id] ? ' assigned' : ''), draggable: true, title: r.title,
    ondragstart: (e) => { e.dataTransfer.setData('text/req', JSON.stringify([r.id])); e.dataTransfer.effectAllowed = 'move'; },
    style: { display: 'flex', whiteSpace: 'normal', padding: '6px 8px', borderRadius: '8px', lineHeight: '1.3' } },
  h('div', { class: 'grow' }, h('div', { class: 'row', style: { gap: '4px' } }, r.id, owner[r.id] ? h('span', { class: 'muted' }, `→ ${owner[r.id]}`) : null,
    h('span', { class: 'grow' }), hintChip(r, P.doc.agents.find((a) => a.id === owner[r.id])?.model), hazardChip(r.id)),
  h('div', { style: { fontFamily: 'system-ui', fontSize: '12px', color: 'var(--ink-2)' } }, r.title)));
  return h('aside', { class: 'side' },
    h('h3', null, 'Requirements'),
    h('p', { class: 'small muted', style: { margin: '4px 0 10px' } }, 'Drag onto an agent to assign. Drag a group name to assign the whole group.'),
    reqs.length ? names.map((g) => h('div', { class: 'pgroup' },
      names.length > 1 || g !== 'Ungrouped' ? h('div', { class: 'pghead', draggable: true, title: `Drag to assign all of ${g}`,
        ondragstart: (e) => { e.dataTransfer.setData('text/req', JSON.stringify(groups[g].map((r) => r.id))); e.dataTransfer.effectAllowed = 'move'; } },
      '⠿ ', g, h('span', { class: 'muted' }, ` ${groups[g].length}`)) : null,
      h('div', { class: 'col' }, groups[g].map(reqChip))))
      : h('div', { class: 'muted small' }, 'No requirements in this version.'),
    unassigned.length ? h('div', { class: 'small', style: { marginTop: '12px', color: 'var(--warn-ink)' } }, `${unassigned.length} not assigned`) : null,
    clusters.length ? h('div', { class: 'small', style: { marginTop: '12px' } }, h('div', { class: 'muted' }, 'Share files, better in one agent:'),
      clusters.map((c) => h('div', { class: 'mono' }, c.join(' + ')))) : null,
    h('h3', { style: { marginTop: '22px' } }, 'How it works'),
    h('ul', { class: 'small ink2', style: { paddingLeft: '16px', margin: '6px 0' } },
      h('li', null, 'Agents build. Validators run tests and send flags back.'),
      h('li', null, 'Drag from a block’s dot to another block to connect a validator to the agent it checks.'),
      h('li', null, 'Click a block to edit model, effort, files and checks.'),
      h('li', null, 'Keys: a agent · v validator · Ctrl+S save · Del delete · ? all keys')));
}

// ---------------------------------------------------------------- canvas
function canvas(states, detail) {
  const isBg = (t) => t === wrap || t === cv || t.tagName === 'svg';
  const wrap = h('div', { class: 'canvas-wrap', title: 'Drag empty space to move around', 'data-scroll-key': 'canvas:' + (P.id || 'new') });
  // the canvas is always a screen larger than the furthest block, so there is room to grow
  const pts = Object.values(P.layout);
  const cv = h('div', { class: 'canvas', style: {
    width: Math.max(1600, ...pts.map((p) => p.x + BW + 800)) + 'px',
    height: Math.max(1000, ...pts.map((p) => p.y + 700)) + 'px' } });
  // drag empty space to pan; a click without moving clears the selection
  wrap.addEventListener('pointerdown', (e) => {
    if (e.button !== 0 || !isBg(e.target)) return;
    const sx = e.clientX, sy = e.clientY, ox = wrap.scrollLeft, oy = wrap.scrollTop; let moved = false;
    const mv = (ev) => {
      if (!moved && Math.abs(ev.clientX - sx) + Math.abs(ev.clientY - sy) < 4) return;
      moved = true; UI.dragging = true; wrap.classList.add('panning');
      wrap.scrollLeft = ox - (ev.clientX - sx); wrap.scrollTop = oy - (ev.clientY - sy);
    };
    const up = () => {
      window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up);
      wrap.classList.remove('panning'); UI.dragging = false;
      if (!moved && P.sel) { P.sel = null; render(); }
    };
    window.addEventListener('pointermove', mv); window.addEventListener('pointerup', up);
  });
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'edges');
  cv.append(svg);
  const running = detail?.meta.result === 'running';
  const draw = () => drawEdges(svg, states, running);
  for (const a of P.doc.agents) cv.append(blockEl(a, 'agent', states[a.id], draw, svg));
  for (const v of P.doc.validators) cv.append(blockEl(v, 'validator', states[v.id], draw, svg));
  wrap.append(cv);
  queueMicrotask(draw); // once render() has attached the view (rAF waits while the tab is hidden)
  return wrap;
}

function portXY(id) {
  const p = P.layout[id]; const isAgent = !!P.doc.agents.find((a) => a.id === id);
  return isAgent ? [p.x + BW, p.y + PORT_Y] : [p.x, p.y + PORT_Y];
}

function curve(x1, y1, x2, y2) {
  const dx = Math.max(60, Math.abs(x2 - x1) / 2);
  return `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}`;
}

function drawEdges(svg, states, running) {
  const ns = 'http://www.w3.org/2000/svg';
  if (!P.doc || !svg.isConnected) return; // the view changed before this frame ran
  svg.querySelectorAll('.e').forEach((n) => n.remove());
  for (const v of P.doc.validators) for (const a of v.feeds || []) {
    if (!P.layout[a] || !P.layout[v.id]) continue;
    const [x1, y1] = portXY(a); const [x2, y2] = portXY(v.id);
    const st = states[a]?.state;
    const path = document.createElementNS(ns, 'path');
    path.setAttribute('d', curve(x1, y1, x2, y2));
    path.setAttribute('class', 'e' + (running && st === 'active' ? ' live' : st === 'fail' ? ' fail' : ''));
    svg.append(path);
    const t = document.createElementNS(ns, 'text');
    t.setAttribute('x', (x1 + x2) / 2); t.setAttribute('y', (y1 + y2) / 2 - 8); t.setAttribute('text-anchor', 'middle'); t.setAttribute('class', 'e');
    t.textContent = 'flags ↩';
    svg.append(t);
  }
}

function blockEl(b, kind, st, draw, svg) {
  const pos = P.layout[b.id];
  const el = h('div', { class: `block ${kind}` + (P.sel === b.id ? ' sel' : ''), style: { left: pos.x + 'px', top: pos.y + 'px' },
    onclick: (e) => { e.stopPropagation(); if (P.sel !== b.id) { P.sel = b.id; render(); } } });
  const head = h('div', { class: 'bh' }, h('span', { class: 'kind' }, kind === 'agent' ? (b.role === 'tests' ? 'TESTS' : 'AGENT') : 'CHECK'),
    h('span', { class: 'mono muted' }, b.id), h('span', { class: 'bname grow' }, b.name));
  const body = h('div', { class: 'bb' },
    h('div', { class: 'row' }, h('span', { class: 'chip outline' }, `${b.model} · ${b.effort}`),
      kind === 'validator' ? h('span', { class: 'chip outline' }, b.kind) : h('span', { class: 'small muted' }, b.isolation === 'shared' ? 'shared checkout' : 'own worktree')),
    kind === 'agent'
      ? h('div', { class: 'reqs-in' }, (b.requirements || []).length
        ? b.requirements.map((r) => { const mh = D().requirements[r]?.model_hint; const off = mh?.model && mh.model !== b.model;
          return h('span', { class: 'chip req' + (off ? ' off' : ''), title: (D().requirements[r]?.title || '') + (off ? ` — suggests ${mh.model}${mh.reason ? ': ' + mh.reason : ''}` : '') }, off ? '! ' : null, r,
          h('span', { class: 'x', title: 'Unassign', onclick: (e) => { e.stopPropagation(); b.requirements = b.requirements.filter((x) => x !== r); touch(); render(); } }, '×')); })
        : h('span', { class: 'placeholder' }, 'Drop requirements here'))
      : h('div', { class: 'small ink2' }, `${(b.checks || []).length} criteria`, (b.feeds || [])[0] ? ` · checks ${(b.feeds || [])[0]}` : h('span', { style: { color: 'var(--warn-ink)' } }, ' · not connected')));
  el.append(head, body);
  if (st) {
    if (kind === 'agent') {
      const loops = h('div', { class: 'loops' }, Array.from({ length: st.max }, (_, i) => h('span', { class: st.loops[i] || '' })));
      el.append(h('div', { class: `state ${st.state}` + (st.state === 'active' ? ' pulse' : '') }, h('span', { class: 'grow' }, st.label), loops));
    } else {
      el.append(h('div', { class: `state ${st.state}` }, st.label));
    }
  }
  const port = h('div', { class: 'port', title: kind === 'agent' ? 'Drag to a validator' : 'Drag to the agent this validator checks' });
  el.append(port);

  // drag to move
  head.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const sx = e.clientX, sy = e.clientY, ox = pos.x, oy = pos.y;
    UI.dragging = true; let moved = false;
    const mv = (ev) => {
      pos.x = Math.max(0, Math.round((ox + ev.clientX - sx) / 10) * 10);
      pos.y = Math.max(0, Math.round((oy + ev.clientY - sy) / 10) * 10);
      el.style.left = pos.x + 'px'; el.style.top = pos.y + 'px'; moved = true; draw();
    };
    const up = () => {
      window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up);
      UI.dragging = false;
      if (moved) { touch(); P.sel = b.id; render(); }
    };
    window.addEventListener('pointermove', mv); window.addEventListener('pointerup', up);
  });

  // drag from port to connect
  port.addEventListener('pointerdown', (e) => {
    e.preventDefault(); e.stopPropagation();
    UI.dragging = true;
    const ns = 'http://www.w3.org/2000/svg';
    const tmp = document.createElementNS(ns, 'path'); tmp.setAttribute('class', 'drag'); svg.append(tmp);
    const [x0, y0] = portXY(b.id);
    const box = svg.getBoundingClientRect();
    const mv = (ev) => {
      const x = ev.clientX - box.left, y = ev.clientY - box.top;
      tmp.setAttribute('d', kind === 'agent' ? curve(x0, y0, x, y) : curve(x, y, x0, y0));
    };
    const up = (ev) => {
      window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up);
      tmp.remove(); UI.dragging = false;
      const target = document.elementFromPoint(ev.clientX, ev.clientY)?.closest('.block');
      if (!target || target === el) return;
      const tid = target.querySelector('.mono').textContent;
      const agentId = kind === 'agent' ? b.id : tid;
      const valId = kind === 'validator' ? b.id : tid;
      const val = P.doc.validators.find((x) => x.id === valId); const ag = P.doc.agents.find((x) => x.id === agentId);
      if (!val || !ag) { toast('Connect a validator to an agent', true); return; }
      val.feeds = [ag.id]; touch(); render();
      toast(`${val.id} now checks ${ag.id}`);
    };
    window.addEventListener('pointermove', mv); window.addEventListener('pointerup', up);
  });

  // drop requirements on agents
  if (kind === 'agent') {
    el.addEventListener('dragover', (e) => { if ([...e.dataTransfer.types].includes('text/req')) { e.preventDefault(); el.classList.add('drop'); } });
    el.addEventListener('dragleave', () => el.classList.remove('drop'));
    el.addEventListener('drop', (e) => {
      e.preventDefault(); el.classList.remove('drop');
      const raw = e.dataTransfer.getData('text/req'); if (!raw) return;
      let ids; try { ids = JSON.parse(raw); } catch { ids = [raw]; }
      P.doc.agents.forEach((a) => { a.requirements = (a.requirements || []).filter((x) => !ids.includes(x)); });
      b.requirements = [...(b.requirements || []), ...ids];
      touch(); P.sel = b.id; render();
      if (ids.length > 1) toast(`${ids.length} requirements assigned to ${b.id}`);
    });
  }
  return el;
}

// ---------------------------------------------------------------- inspector (right)
function field(label, input, hint) {
  return h('label', { class: 'field' }, h('span', null, label, hint ? h('span', { class: 'hint' }, ' ' + hint) : null), input);
}
function bind(obj, key, el, transform) {
  el.addEventListener('input', () => { obj[key] = transform ? transform(el.value) : el.value; touch(); updateDirty(); });
  el.addEventListener('change', () => {
    obj[key] = transform ? transform(el.value) : el.value; touch();
    // redraw only once focus has left the inspector, so tabbing between fields keeps working
    setTimeout(() => { if (editing()) UI.pendingRender = true; else render(); }, 0);
  });
  return el;
}
function updateDirty() {
  // while typing, only refresh the toolbar so the input keeps focus
  const bar = document.querySelector('.pipe .bar');
  if (bar && !bar.querySelector('.dirty')) bar.replaceWith(pipeBar(pipelinesOf(UI.version), null));
}
const sel = (opts, cur) => h('select', { class: 'input' }, opts.map((o) => h('option', { value: o, selected: o === cur }, o)));
const toLines = (s) => s.split('\n').map((x) => x.trim()).filter(Boolean);

function inspector() {
  const b = P.sel && block(P.sel);
  const chk = P.id ? D().pipelines[P.id]?.check : null;
  return h('aside', { class: 'side right inspector' },
    b ? (P.doc.agents.includes(b) ? agentForm(b) : validatorForm(b)) : pipelineForm(),
    h('div', { class: 'section-title', style: { marginTop: '22px' } }, h('h3', { class: 'grow' }, 'Pre-flight checks')),
    P.dirty ? h('div', { class: 'small muted' }, 'Save to re-run the checks on your changes.') : null,
    chk ? h('div', { class: 'preflight' },
      h('div', { class: 'row', style: { marginBottom: '6px' } }, chip(chk.errors.length ? 'fail' : 'pass', `${chk.errors.length} errors`), chip(chk.warnings.length ? 'warn' : 'pass', `${chk.warnings.length} warnings`)),
      chk.errors.map((m) => h('div', { class: 'gate' }, h('span', { class: 'i', style: { color: 'var(--bad-ink)' } }, '✕'), m)),
      chk.warnings.map((m) => h('div', { class: 'gate' }, h('span', { class: 'i', style: { color: 'var(--warn-ink)' } }, '!'), m)),
      chk.passed.map((m) => h('div', { class: 'gate' }, h('span', { class: 'i', style: { color: 'var(--good-ink)' } }, '✓'), m)))
      : h('div', { class: 'small muted' }, 'Not saved yet.'));
}

function pipelineForm() {
  const d = P.doc; d.budget = d.budget || {};
  const loops = h('input', { class: 'input', type: 'number', min: 1, max: 20, value: d.budget.max_loops ?? '' });
  const toks = h('input', { class: 'input', type: 'number', min: 0, step: 10000, value: d.budget.max_tokens ?? '' });
  bind(d.budget, 'max_loops', loops, (x) => x ? +x : undefined);
  bind(d.budget, 'max_tokens', toks, (x) => x ? +x : undefined);
  const nA = d.agents.length, nV = d.validators.length;
  return h('div', null,
    h('h3', null, P.id || 'New pipeline'), h('div', { class: 'small muted', style: { margin: '2px 0 14px' } }, `${nA} agent(s) · ${nV} validator(s) · ${UI.version}`),
    field('Max loops per agent', loops, 'build → check cycles before stopping'),
    field('Max tokens per run', toks, 'blank = project default'),
    h('div', { class: 'small muted', style: { marginTop: '10px' } }, 'When the budget runs out, the run stops and reports to you.'),
    h('div', { class: 'small', style: { marginTop: '14px' } }, 'Select a block to edit it.'));
}

function agentForm(b) {
  const name = bind(b, 'name', h('input', { class: 'input', value: b.name, maxlength: 40 }));
  const role = bind(b, 'role', sel(['build', 'tests'], b.role || 'build'));
  const model = bind(b, 'model', sel(MODELS, b.model));
  const effort = bind(b, 'effort', sel(EFFORTS, b.effort));
  const iso = bind(b, 'isolation', sel(['worktree', 'shared'], b.isolation || 'worktree'));
  const owns = bind(b, 'owns', h('textarea', { class: 'input mono', rows: 3, value: (b.owns || []).join('\n'), placeholder: 'src/search/**' }), toLines);
  const dirs = bind(b, 'directives', h('textarea', { class: 'input', rows: 3, value: (b.directives || []).join('\n'), placeholder: 'One instruction per line' }), toLines);
  const ml = bind(b, 'max_loops', h('input', { class: 'input', type: 'number', min: 1, max: 20, value: b.max_loops ?? '', placeholder: 'pipeline default' }), (x) => x ? +x : undefined);
  return h('div', null,
    h('div', { class: 'row' }, h('span', { class: 'kind mono', style: { fontWeight: 700 } }, b.id), h('h3', { class: 'grow' }, 'Agent')),
    field('Name', name), counted(name, 30),
    h('div', { class: 'row' }, h('div', { class: 'grow' }, field('Model', model)), h('div', { class: 'grow' }, field('Effort', effort))),
    h('div', { class: 'small muted', style: { margin: '-4px 0 8px' } }, MODEL_HINT[b.model] || ''),
    hintAdvice(b),
    field('Role', role, b.role === 'tests' ? 'writes the tests validators run' : 'builds requirements'),
    field('Requirements', h('div', { class: 'row wrap' }, (b.requirements || []).length ? b.requirements.map((r) => h('span', { class: 'chip req' }, r,
      h('span', { class: 'x', onclick: () => { b.requirements = b.requirements.filter((x) => x !== r); touch(); render(); } }, '×'))) : h('span', { class: 'small muted' }, 'Drag requirements onto the block'))),
    field('Files it may change', owns, 'one glob per line'),
    field('Isolation', iso, b.isolation === 'shared' ? 'works in your checkout' : 'own git worktree and branch'),
    field('Max loops', ml),
    field('Your directives', dirs),
    h('button', { class: 'btn sm ghost danger', style: { marginTop: '12px' }, onclick: () => removeBlock(b.id) }, 'Delete agent'));
}

const MODEL_HINT = {
  haiku: 'Fast and cheap — mechanical work, running tests.',
  sonnet: 'Balanced — normal feature code.',
  opus: 'Strongest reasoning — tricky logic, architecture.',
  fable: 'Latest generation — highest capability, highest cost.',
};

function validatorForm(b) {
  const name = bind(b, 'name', h('input', { class: 'input', value: b.name, maxlength: 40 }));
  const kind = bind(b, 'kind', sel(['unit', 'integration', 'e2e', 'lint', 'review'], b.kind));
  const model = bind(b, 'model', sel(MODELS, b.model));
  const effort = bind(b, 'effort', sel(EFFORTS, b.effort));
  const cmd = bind(b, 'command', h('input', { class: 'input mono', value: b.command || '', placeholder: 'npx playwright test tests/search' }));
  const tests = bind(b, 'tests', h('textarea', { class: 'input mono', rows: 2, value: (b.tests || []).join('\n'), placeholder: 'tests/search/**' }), toLines);
  const feeds = h('select', { class: 'input', onchange: (e) => { b.feeds = e.target.value ? [e.target.value] : []; touch(); render(); } },
    h('option', { value: '' }, '— not connected —'),
    P.doc.agents.map((a) => h('option', { value: a.id, selected: (b.feeds || [])[0] === a.id }, `${a.id} · ${a.name}`)));
  const crits = criteriaOf(UI.version);
  const fed = P.doc.agents.find((a) => a.id === (b.feeds || [])[0]);
  const fill = () => {
    const mine = crits.filter((c) => (fed.requirements || []).includes(c.req.id) && (b.kind === 'review' ? c.check === 'review' : c.check === 'test')).map((c) => c.id);
    b.checks = [...new Set([...(b.checks || []), ...mine])]; touch(); render();
  };
  return h('div', null,
    h('div', { class: 'row' }, h('span', { class: 'mono', style: { fontWeight: 700 } }, b.id), h('h3', { class: 'grow' }, 'Validator')),
    field('Name', name), counted(name, 30),
    field('Checks the work of', feeds),
    h('div', { class: 'row' }, h('div', { class: 'grow' }, field('Kind', kind)), h('div', { class: 'grow' }, field('Model', model)), h('div', { class: 'grow' }, field('Effort', effort))),
    b.kind !== 'review' ? field('Command', cmd, 'runs in the agent’s worktree') : h('div', { class: 'small muted' }, 'A review validator reads the diff against the criteria — no command.'),
    field('Test files', tests, 'builders can’t edit these'),
    h('div', { class: 'field' }, h('div', { class: 'row' }, h('span', { class: 'grow small ink2' }, `Criteria checked (${(b.checks || []).length})`),
      fed ? h('button', { class: 'btn sm ghost', onclick: fill, title: `Add the ${b.kind === 'review' ? 'review' : 'test'} criteria of ${fed.id}'s requirements` }, `+ from ${fed.id}`) : null),
    h('div', { class: 'checks' }, crits.length ? crits.map((c) => h('label', null,
      h('input', { type: 'checkbox', checked: (b.checks || []).includes(c.id), onchange: (e) => {
        b.checks = e.target.checked ? [...(b.checks || []), c.id] : (b.checks || []).filter((x) => x !== c.id); touch(); render(); } }),
      h('span', null, h('span', { class: 'mono' }, c.id), ' ', h('span', { class: 'ink2' }, c.text), ' ', h('span', { class: 'chip outline', style: { lineHeight: '16px' } }, c.check))))
      : h('span', { class: 'small muted' }, 'No criteria in this version.'))),
    h('button', { class: 'btn sm ghost danger', style: { marginTop: '12px' }, onclick: () => removeBlock(b.id) }, 'Delete validator'));
}

function hintAdvice(b) {
  const hints = (b.requirements || []).map((r) => [r, D().requirements[r]?.model_hint]).filter(([, mh]) => mh?.model);
  if (!hints.length) return null;
  const off = hints.filter(([, mh]) => mh.model !== b.model);
  return h('div', { class: 'card', style: { padding: '8px 10px', margin: '0 0 10px', borderColor: off.length ? 'var(--warn)' : 'var(--line)' } },
    h('div', { class: 'small ink2', style: { marginBottom: '4px' } }, off.length ? '! Its requirements suggest another model' : '✓ Matches what its requirements suggest'),
    hints.map(([r, mh]) => h('div', { class: 'row small' }, h('span', { class: 'mono' }, r), h('b', null, mh.model + (mh.effort ? ' · ' + mh.effort : '')),
      h('span', { class: 'grow muted', style: { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }, title: mh.reason || '' }, mh.reason || ''),
      mh.model !== b.model ? h('button', { class: 'btn sm ghost', onclick: () => { b.model = mh.model; if (mh.effort) b.effort = mh.effort; touch(); render(); } }, `Use ${mh.model}`) : null)));
}

function removeBlock(id) {
  P.doc.agents = P.doc.agents.filter((b) => b.id !== id);
  P.doc.validators = P.doc.validators.filter((b) => b.id !== id);
  P.doc.validators.forEach((v) => { v.feeds = (v.feeds || []).filter((x) => x !== id); });
  delete P.layout[id];
  P.sel = null; touch(); render();
}
