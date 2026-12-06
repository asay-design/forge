/* Forge board — pipeline canvas: agents, validators, wiring, inspector, live overlay. */
'use strict';

const BW = 232, PORT_Y = 25;
const MODELS = ['haiku', 'sonnet', 'opus', 'fable'];
const EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max'];
const P = { id: null, doc: null, layout: null, dirty: false, sel: null, forVersion: null,
  zoom: +localStorage.getItem('forge.zoom') || 1,
  hide: JSON.parse(localStorage.getItem('forge.pipePanels') || '{}') }; // {left, right}: collapsed side panels
const ZMIN = 0.3, ZMAX = 2;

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

const isWriter = (b) => b?.role === 'tests';
const writers = () => P.doc.agents.filter(isWriter);
const builders = () => P.doc.agents.filter((a) => !isWriter(a));

function autoPlace() {
  P.doc.agents.forEach((a, i) => { P.layout[a.id] = P.layout[a.id] || (isWriter(a) ? { x: 880, y: 60 + i * 230 } : { x: 80, y: 60 + i * 230 }); });
  P.doc.validators.forEach((v, i) => {
    if (P.layout[v.id]) return;
    const fed = P.layout[(v.feeds || [])[0]];
    P.layout[v.id] = fed ? { x: fed.x + 400, y: fed.y } : { x: 480, y: 60 + i * 240 };
  });
}

// kind: 'agent' (builder) · 'tests' (test writer, an agent with role: tests) · 'validator' (checker)
function addBlock(kind) {
  const cfg = D().config.defaults || {};
  const isVal = kind === 'validator';
  const list = isVal ? P.doc.validators : P.doc.agents;
  const prefix = isVal ? 'VAL-' : 'AG-';
  const n = 1 + Math.max(0, ...list.map((b) => +b.id.split('-')[1] || 0));
  const id = prefix + n;
  const def = cfg[isVal ? 'validator' : 'agent'] || {};
  const b = kind === 'agent'
    ? { id, name: `Builder ${n}`, role: 'build', model: def.model || 'sonnet', effort: def.effort || 'medium', requirements: [], owns: [], isolation: 'worktree' }
    : kind === 'tests'
      ? { id, name: `Test writer ${n}`, role: 'tests', model: def.model || 'sonnet', effort: def.effort || 'medium', requirements: [], owns: ['tests/**'], isolation: 'worktree' }
      : { id, name: `Checker ${n}`, kind: 'unit', model: def.model || 'haiku', effort: def.effort || 'low', checks: [], command: '', tests: [], tests_by: [], feeds: [] };
  list.push(b);
  const ys = Object.values(P.layout).filter((p) => p.x === ({ agent: 80, tests: 880, validator: 480 }[kind])).map((p) => p.y);
  P.layout[id] = { x: { agent: 80, tests: 880, validator: 480 }[kind], y: ys.length ? Math.max(...ys) + 230 : 60 };
  // a new checker next to a single test writer uses its tests
  if (isVal && writers().length === 1) b.tests_by = [writers()[0].id];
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
  const wr = new Set((pipe.agents || []).filter(isWriter).map((a) => a.id));
  for (const a of pipe.agents || []) out[a.id] = { loops: [], max: maxOf(a) };
  const tok = {}; // block id -> tokens reported per execution (null when not reported)
  for (const e of detail.events) {
    if (e.kind === 'agent_finished') (tok[e.agent] = tok[e.agent] || []).push(e.tokens ?? null);
    if (e.kind === 'validator_result') (tok[e.validator] = tok[e.validator] || []).push(e.tokens ?? null);
  }
  for (const e of detail.events) {
    if (e.kind === 'agent_started' && out[e.agent]) { cur[e.agent] = e.loop; out[e.agent].loops[e.loop - 1] = 'active'; out[e.agent].phase = wr.has(e.agent) ? 'writing tests' : 'building'; }
    if (e.kind === 'agent_finished' && out[e.agent]) { out[e.agent].phase = wr.has(e.agent) ? 'waiting to lock' : 'validating'; }
    if (e.kind === 'tests_locked' && out[e.agent]) { out[e.agent].loops[e.loop ? e.loop - 1 : out[e.agent].loops.length - 1] = 'pass'; out[e.agent].locked = () => [ic('lock'), ` locked v${e.version} · ${e.files} file(s)`]; }
    if (e.kind === 'tests_reopened' && out[e.agent]) { out[e.agent].locked = () => [ic('unlock'), ' reopened by you']; }
    if (e.kind === 'validator_started') { out[e.validator] = { state: 'active', label: 'running…' }; }
    if (e.kind === 'validator_result') {
      const a = feeds[e.validator]; const failed = (e.failed || []).length; const disp = (e.disputed || []).length;
      out[e.validator] = e.void ? { state: 'fail', label: 'void: locked tests changed' }
        : { state: failed ? 'fail' : disp ? 'warn' : 'pass', label: `${(e.passed || []).length} passed · ${failed} failed` + (disp ? ` · ${disp} disputed` : '') };
      if (out[a] && cur[a]) { out[a].loops[cur[a] - 1] = failed ? 'fail' : 'pass'; out[a].phase = failed ? 'failed' : 'passed'; }
    }
  }
  const running = detail.meta.result === 'running';
  for (const a of pipe.agents || []) {
    const s = out[a.id]; const last = s.loops[s.loops.length - 1];
    if (wr.has(a.id)) {
      s.state = !s.loops.length ? 'idle' : last === 'active' ? (running ? 'active' : 'idle') : 'pass';
      s.label = !s.loops.length ? 'not run' : s.state === 'active' ? s.phase : s.locked || 'written, not locked';
      if (typeof s.label === 'function') s.label = s.label();
      continue;
    }
    s.state = !s.loops.length ? 'idle' : last === 'active' ? 'active' : last;
    if (!running && s.state === 'active') s.state = 'idle';
    s.label = !s.loops.length ? 'not run' : s.state === 'active' ? `loop ${s.loops.length} · ${s.phase}` : `${s.loops.length}/${s.max} loops · ${s.state === 'pass' ? 'passing' : 'failing'}`;
  }
  const total = Object.values(tok).flat().reduce((n, t) => n + (t || 0), 0);
  for (const [id, ts] of Object.entries(tok)) {
    if (!out[id]) continue;
    const known = ts.filter((t) => t != null);
    out[id].cost = { each: ts, tokens: known.length ? known.reduce((n, t) => n + t, 0) : null, missing: ts.length - known.length, total };
  }
  out._tokens = total;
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
  return h('div', { class: 'pipe', style: { gridTemplateColumns: `${P.hide.left ? 34 : 220}px minmax(360px, 1fr) ${P.hide.right ? 34 : 320}px` } },
    P.hide.left ? strip('left', 'Requirements') : palette(),
    h('div', { class: 'center' }, pipeBar(pids, detail, states._tokens), canvas(states, detail)),
    P.hide.right ? strip('right', P.sel ? `Inspector · ${P.sel}` : 'Inspector') : inspector());
}

function togglePanel(side) {
  P.hide[side] = !P.hide[side];
  localStorage.setItem('forge.pipePanels', JSON.stringify(P.hide));
  render();
}
const panelBtn = (side) => foldBtn(!!P.hide[side], side === 'right', () => togglePanel(side), side === 'left' ? 'the requirements' : 'the inspector');
function strip(side, label) {
  return h('aside', { class: 'side strip ' + side, title: `Show ${label.split(' ·')[0].toLowerCase()}`, onclick: () => togglePanel(side) },
    panelBtn(side), h('div', { class: 'vlabel' }, label));
}

function pipeBar(pids, detail, runTokens) {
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
    h('button', { class: 'btn sm', title: 'a', onclick: () => { addBlock('agent'); render(); } }, '+ Builder'),
    h('button', { class: 'btn sm', title: 'v', onclick: () => { addBlock('validator'); render(); } }, '+ Checker'),
    h('button', { class: 'btn sm', title: 't', onclick: () => { addBlock('tests'); render(); } }, '+ Test writer'),
    h('div', { class: 'grow' }),
    detail ? h('span', { class: 'small muted' }, `Showing ${detail.meta.id} on the blocks`,
      runTokens ? h('span', { class: 'ink2' }, ` · ${tok(runTokens)} tokens`) : null) : null,
    h('div', { class: 'zoom' },
      h('button', { class: 'btn sm ghost', title: 'Zoom out (−, or the mouse wheel)', onclick: () => zoomBy(1 / 1.2) }, '−'),
      h('button', { class: 'btn sm ghost zl', id: 'zoomlbl', title: 'Back to 100% (0)', onclick: () => zoomTo(1) }, `${Math.round(P.zoom * 100)}%`),
      h('button', { class: 'btn sm ghost', title: 'Zoom in (+, or the mouse wheel)', onclick: () => zoomBy(1.2) }, '+'),
      h('button', { class: 'btn sm ghost', title: 'Fit every block in view (f)', onclick: zoomFit }, 'Fit')),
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
  builders().forEach((a) => (a.requirements || []).forEach((r) => { owner[r] = a.id; }));
  const unassigned = reqs.filter((r) => !owner[r.id]);
  const groups = {};
  reqs.forEach((r) => (groups[groupOf(r)] = groups[groupOf(r)] || []).push(r));
  const names = Object.keys(groups).sort((a, b) => (a === 'Ungrouped') - (b === 'Ungrouped') || a.localeCompare(b));
  const clusters = hzOf(UI.version).clusters;
  const reqChip = (r) => h('div', {
    class: 'chip req' + (owner[r.id] ? ' assigned' : ''), draggable: true, title: r.title,
    ondragstart: (e) => { e.dataTransfer.setData('text/req', JSON.stringify([r.id])); e.dataTransfer.effectAllowed = 'move'; },
    style: { display: 'flex', whiteSpace: 'normal', padding: '6px 8px', borderRadius: '8px', lineHeight: '1.3' } },
  h('div', { class: 'grow' }, h('div', { class: 'row', style: { gap: '4px', flexWrap: 'wrap' } }, r.id, owner[r.id] ? h('span', { class: 'muted' }, `→ ${owner[r.id]}`) : null,
    h('span', { class: 'grow' }), hintChip(r, P.doc.agents.find((a) => a.id === owner[r.id])?.model), hazardChip(r.id)),
  h('div', { style: { fontFamily: 'system-ui', fontSize: '12px', color: 'var(--ink-2)' } }, r.title)));
  return h('aside', { class: 'side' },
    h('div', { class: 'row panel-head' }, h('h3', { class: 'grow' }, 'Requirements'), panelBtn('left')),
    h('p', { class: 'small muted', style: { margin: '4px 0 10px' } }, 'Drag onto a builder to assign. Drag a group name to assign the whole group.'),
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
      h('li', null, h('b', null, 'Test writer'), ' turns the criteria into tests before anything is built. Forge then locks them.'),
      h('li', null, h('b', null, 'Builder'), ' writes the code. It can’t change the locked tests.'),
      h('li', null, h('b', null, 'Checker'), ' runs the locked tests on a builder’s work and sends flags back. If a test looks wrong, it asks you instead.'),
      h('li', null, 'Wire them by dragging from a block’s dot: test writer → checker → builder.'),
      h('li', null, 'Mouse wheel zooms; drag empty space to move around. The « » buttons hide the side panels.'),
      h('li', null, 'Keys: a builder · v checker · t test writer · + − zoom · f fit · Ctrl+S save · Del delete · ? all keys')));
}

// ---------------------------------------------------------------- canvas
function canvas(states, detail) {
  const isBg = (t) => t === wrap || t === sizer || t === cv || t.tagName === 'svg';
  const wrap = h('div', { class: 'canvas-wrap', title: 'Drag empty space to move around · mouse wheel to zoom', 'data-scroll-key': 'canvas:' + (P.id || 'new') });
  // the canvas is always a screen larger than the furthest block, so there is room to grow
  const pts = Object.values(P.layout);
  const W = Math.max(1600, ...pts.map((p) => p.x + BW + 800)), H = Math.max(1000, ...pts.map((p) => p.y + 700));
  const cv = h('div', { class: 'canvas', 'data-w': W, 'data-h': H, style: { width: W + 'px', height: H + 'px' } });
  // the sizer has the zoomed size, so the scrollbars match what you see
  const sizer = h('div', { class: 'canvas-sizer' }, cv);
  applyZoom(sizer);
  wrap.addEventListener('wheel', (e) => {
    e.preventDefault();
    const dy = e.deltaMode === 1 ? e.deltaY * 33 : e.deltaMode === 2 ? e.deltaY * 400 : e.deltaY;
    const r = wrap.getBoundingClientRect();
    zoomAt(wrap, P.zoom * Math.exp(-dy * 0.0015), e.clientX - r.left, e.clientY - r.top);
  }, { passive: false });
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
  wrap.append(sizer);
  queueMicrotask(() => { if (cv.isConnected) settle(cv); draw(); }); // once render() has attached the view (rAF waits while the tab is hidden)
  return wrap;
}

// ---------------------------------------------------------------- zoom
function applyZoom(sizer) {
  const cv = sizer.firstChild;
  sizer.style.width = cv.dataset.w * P.zoom + 'px'; sizer.style.height = cv.dataset.h * P.zoom + 'px';
  cv.style.transform = `scale(${P.zoom})`;
  const l = document.getElementById('zoomlbl'); if (l) l.textContent = `${Math.round(P.zoom * 100)}%`;
}
// zoom keeping the canvas point under (mx, my) — the cursor, or the middle of the view — where it is
function zoomAt(wrap, z, mx, my) {
  z = Math.min(ZMAX, Math.max(ZMIN, Math.round(z * 100) / 100));
  const old = P.zoom; if (z === old) return;
  const cx = (wrap.scrollLeft + mx) / old, cy = (wrap.scrollTop + my) / old;
  P.zoom = z; localStorage.setItem('forge.zoom', z);
  applyZoom(wrap.firstChild);
  wrap.scrollLeft = cx * z - mx; wrap.scrollTop = cy * z - my;
}
function zoomTo(z) { const w = $('.canvas-wrap'); if (w) zoomAt(w, z, w.clientWidth / 2, w.clientHeight / 2); }
function zoomBy(f) { zoomTo(P.zoom * f); }
function zoomFit() {
  const w = $('.canvas-wrap'); const bs = [...(w?.querySelectorAll('.block') || [])];
  if (!bs.length) return;
  const x0 = Math.min(...bs.map((b) => b.offsetLeft)) - 30, y0 = Math.min(...bs.map((b) => b.offsetTop)) - 30;
  const x1 = Math.max(...bs.map((b) => b.offsetLeft + b.offsetWidth)) + 30, y1 = Math.max(...bs.map((b) => b.offsetTop + b.offsetHeight)) + 30;
  const z = Math.min(ZMAX, Math.max(ZMIN, Math.floor(Math.min(w.clientWidth / (x1 - x0), w.clientHeight / (y1 - y0), 1) * 100) / 100));
  P.zoom = z; localStorage.setItem('forge.zoom', z);
  applyZoom(w.firstChild);
  w.scrollLeft = x0 * z; w.scrollTop = y0 * z;
}

function costEl(c, kind) {
  const n = c.each.length; const what = kind === 'validator' ? `check${n === 1 ? '' : 's'}` : `loop${n === 1 ? '' : 's'}`;
  const pct = c.tokens && c.total ? Math.round(c.tokens / c.total * 100) : null;
  const per = c.each.map((t, i) => `${kind === 'validator' ? 'Check' : 'Loop'} ${i + 1}: ${t == null ? 'not reported' : t.toLocaleString() + ' tokens'}`).join('\n');
  return h('div', { class: 'cost', title: per + (c.missing ? `\n${c.missing} not reported: the real cost is higher` : '') },
    h('span', { class: 'tk' }, c.tokens == null ? '– tokens' : `${tok(c.tokens)} tokens`),
    h('span', { class: 'muted' }, ` · ${n} ${what}` + (pct != null ? ` · ${pct}% of the run` : '') + (c.missing && c.tokens != null ? ' · some not reported' : '')));
}

// blocks size themselves to their content; edges need their real width
const bw = (id) => P.size?.[id]?.w || BW;
function portXY(id) {
  const p = P.layout[id]; const ag = P.doc.agents.find((a) => a.id === id);
  return ag && !isWriter(ag) ? [p.x + bw(id), p.y + PORT_Y] : [p.x, p.y + PORT_Y];
}

// measure every block, then push down any block that a taller one above now covers
function settle(cv) {
  P.size = {};
  const els = [...cv.querySelectorAll('.block')];
  for (const el of els) P.size[el.dataset.block] = { w: el.offsetWidth, h: el.offsetHeight, el };
  const ids = Object.keys(P.size).filter((id) => P.layout[id]).sort((a, b) => P.layout[a].y - P.layout[b].y || P.layout[a].x - P.layout[b].x);
  const placed = [];
  for (const id of ids) {
    const p = P.layout[id], s = P.size[id];
    let moved = true;
    while (moved) {
      moved = false;
      for (const q of placed) {
        const o = P.layout[q], t = P.size[q];
        if (p.x < o.x + t.w + 16 && o.x < p.x + s.w + 16 && p.y < o.y + t.h + 24 && o.y < p.y + s.h + 24) {
          p.y = Math.ceil((o.y + t.h + 30) / 10) * 10; moved = true;
        }
      }
    }
    s.el.style.top = p.y + 'px';
    placed.push(id);
  }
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
  // test writer → checker: the locked tests it runs
  for (const v of P.doc.validators) for (const w of v.tests_by || []) {
    const pw = P.layout[w]; const pv = P.layout[v.id];
    if (!pw || !pv) continue;
    const [x1, y1, x2, y2] = [pv.x + bw(v.id), pv.y + PORT_Y + 20, pw.x, pw.y + PORT_Y];
    const path = document.createElementNS(ns, 'path');
    path.setAttribute('d', curve(x1, y1, x2, y2)); path.setAttribute('class', 'e tests');
    svg.append(path);
    const t = document.createElementNS(ns, 'text');
    const mx = (x1 + x2) / 2 + 8, my = (y1 + y2) / 2 - 8;
    t.setAttribute('x', mx); t.setAttribute('y', my); t.setAttribute('text-anchor', 'middle'); t.setAttribute('class', 'e');
    t.textContent = 'locked tests';
    svg.append(t);
    const lk = ic('lock', 'e'); lk.setAttribute('width', 11); lk.setAttribute('height', 11);
    lk.setAttribute('x', mx - (t.getComputedTextLength() || 60) / 2 - 14); lk.setAttribute('y', my - 9.5);
    svg.append(lk);
  }
}

function writerCriteria(w) {
  const users = P.doc.validators.filter((v) => (v.tests_by || []).includes(w.id));
  const byTest = new Set(criteriaOf(UI.version).filter((c) => c.check === 'test').map((c) => c.id));
  return { users, ids: [...new Set(users.flatMap((v) => v.checks || []).filter((c) => byTest.has(c)))] };
}

function blockEl(b, kind, st, draw, svg) {
  const pos = P.layout[b.id];
  const writer = kind === 'agent' && isWriter(b);
  const el = h('div', { class: `block ${kind}` + (writer ? ' tests' : '') + (P.sel === b.id ? ' sel' : ''), 'data-block': b.id, style: { left: pos.x + 'px', top: pos.y + 'px' },
    onclick: (e) => { e.stopPropagation(); if (P.sel !== b.id) { P.sel = b.id; render(); } } });
  const head = h('div', { class: 'bh' }, h('span', { class: 'kind' }, writer ? 'TESTS' : kind === 'agent' ? 'BUILD' : 'CHECK'),
    h('span', { class: 'mono muted' }, b.id), h('span', { class: 'bname grow' }, b.name));
  const wc = writer ? writerCriteria(b) : null;
  const note = (b.instructions || (b.directives || []).length) ? h('span', { class: 'chip outline', title: 'Extra instructions: ' + (b.instructions || (b.directives || []).join(' · ')) }, '✎ instructions') : null;
  const body = h('div', { class: 'bb' },
    h('div', { class: 'row' }, h('span', { class: 'chip outline' }, `${b.model} · ${b.effort}`),
      kind === 'validator' ? h('span', { class: 'chip outline' }, b.kind) : h('span', { class: 'small muted' }, b.isolation === 'shared' ? 'shared checkout' : 'own worktree'), note),
    writer ? h('div', { class: 'small ink2' }, wc.ids.length ? `Writes tests for ${wc.ids.length} criteria` : h('span', { style: { color: 'var(--warn-ink)' } }, 'Wire it to a checker'),
      wc.users.length ? ` · run by ${wc.users.map((v) => v.id).join(', ')}` : '', h('div', { class: 'mono muted' }, (b.owns || []).join(' '))) :
    kind === 'agent'
      ? h('div', { class: 'reqs-in' }, (b.requirements || []).length
        ? b.requirements.map((r) => { const mh = D().requirements[r]?.model_hint; const off = mh?.model && mh.model !== b.model;
          return h('span', { class: 'chip req' + (off ? ' off' : ''), title: (D().requirements[r]?.title || '') + (off ? ` — suggests ${mh.model}${mh.reason ? ': ' + mh.reason : ''}` : '') }, off ? '! ' : null, r,
          h('span', { class: 'x', title: 'Unassign', onclick: (e) => { e.stopPropagation(); b.requirements = b.requirements.filter((x) => x !== r); touch(); render(); } }, '×')); })
        : h('span', { class: 'placeholder' }, 'Drop requirements here'))
      : h('div', { class: 'small ink2' }, `${(b.checks || []).length} criteria`, (b.feeds || [])[0] ? ` · checks ${(b.feeds || [])[0]}` : h('span', { style: { color: 'var(--warn-ink)' } }, ' · not connected'),
        (b.tests_by || []).length ? h('div', { class: 'small muted' }, ic('lock'), ` tests by ${b.tests_by.join(', ')}`) : null));
  el.append(head, body);
  if (st) {
    if (kind === 'agent') {
      const loops = h('div', { class: 'loops' }, Array.from({ length: st.max }, (_, i) => h('span', { class: st.loops[i] || '' })));
      el.append(h('div', { class: `state ${st.state}` + (st.state === 'active' ? ' pulse' : '') }, h('span', { class: 'grow' }, st.label), loops));
    } else {
      el.append(h('div', { class: `state ${st.state}` }, st.label));
    }
    if (st.cost) el.append(costEl(st.cost, kind));
  }
  const port = h('div', { class: 'port', title: writer ? 'Drag to the checker that runs these tests' : kind === 'agent' ? 'Drag to the checker that judges this builder' : 'Drag to the builder it checks, or to the test writer whose tests it runs' });
  el.append(port);

  // drag to move
  head.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const sx = e.clientX, sy = e.clientY, ox = pos.x, oy = pos.y;
    UI.dragging = true; let moved = false;
    const mv = (ev) => {
      pos.x = Math.max(0, Math.round((ox + (ev.clientX - sx) / P.zoom) / 10) * 10);
      pos.y = Math.max(0, Math.round((oy + (ev.clientY - sy) / P.zoom) / 10) * 10);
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
      const x = (ev.clientX - box.left) / P.zoom, y = (ev.clientY - box.top) / P.zoom;
      tmp.setAttribute('d', kind === 'agent' ? curve(x0, y0, x, y) : curve(x, y, x0, y0));
    };
    const up = (ev) => {
      window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up);
      tmp.remove(); UI.dragging = false;
      const target = document.elementFromPoint(ev.clientX, ev.clientY)?.closest('.block');
      if (!target || target === el) return;
      const tid = target.dataset.block;
      const agentId = kind === 'agent' ? b.id : tid;
      const valId = kind === 'validator' ? b.id : tid;
      const val = P.doc.validators.find((x) => x.id === valId); const ag = P.doc.agents.find((x) => x.id === agentId);
      if (!val || !ag) { toast('Connect a checker to a builder or a test writer', true); return; }
      if (isWriter(ag)) {
        if (val.kind === 'review') { toast('A review checker reads the diff; it has no tests to take', true); return; }
        val.tests_by = [ag.id]; touch(); render();
        toast(`${val.id} now runs the tests ${ag.id} writes`);
        return;
      }
      val.feeds = [ag.id]; touch(); render();
      toast(`${val.id} now checks ${ag.id}`);
    };
    window.addEventListener('pointermove', mv); window.addEventListener('pointerup', up);
  });

  // drop requirements on agents
  if (kind === 'agent' && !writer) {
    el.addEventListener('dragover', (e) => { if ([...e.dataTransfer.types].includes('text/req')) { e.preventDefault(); el.classList.add('drop'); } });
    el.addEventListener('dragleave', () => el.classList.remove('drop'));
    el.addEventListener('drop', (e) => {
      e.preventDefault(); el.classList.remove('drop');
      const raw = e.dataTransfer.getData('text/req'); if (!raw) return;
      let ids; try { ids = JSON.parse(raw); } catch { ids = [raw]; }
      builders().forEach((a) => { a.requirements = (a.requirements || []).filter((x) => !ids.includes(x)); });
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
    h('div', { class: 'row panel-head' }, panelBtn('right'), h('span', { class: 'grow small muted' }, b ? 'Selected block' : 'Pipeline')),
    b ? (isWriter(b) ? writerForm(b) : P.doc.agents.includes(b) ? agentForm(b) : validatorForm(b)) : pipelineForm(),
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
  const review = bind(d, 'tests_review', h('select', { class: 'input' },
    [['user', 'I review them, then they lock'], ['auto', 'Lock them as soon as they’re written']].map(([v, l]) => h('option', { value: v, selected: (d.tests_review || 'user') === v }, l))));
  const nB = builders().length, nW = writers().length, nV = d.validators.length;
  return h('div', null,
    h('h3', null, P.id || 'New pipeline'), h('div', { class: 'small muted', style: { margin: '2px 0 14px' } }, `${nB} builder(s) · ${nW} test writer(s) · ${nV} checker(s) · ${UI.version}`),
    field('Max loops per agent', loops, 'build → check cycles before stopping'),
    field('Max tokens per run', toks, 'blank = project default'),
    nW ? field('New tests', review, 'before builders start') : null,
    h('div', { class: 'small muted', style: { marginTop: '10px' } }, 'When the budget runs out, the run stops and reports to you.'),
    h('div', { class: 'small', style: { marginTop: '14px' } }, 'Select a block to edit it.'));
}

// extra instructions: free text the block's prompt carries word for word
function instructionsField(b, placeholder) {
  const ta = h('textarea', { class: 'input', rows: 4, maxlength: 1500, placeholder,
    value: b.instructions ?? (b.directives || []).join('\n') });
  ta.addEventListener('input', () => { b.instructions = ta.value; delete b.directives; touch(); updateDirty(); });
  return [field('Extra instructions', ta, 'added word for word to its prompt'), counted(ta, 1500)];
}

function agentForm(b) {
  const name = bind(b, 'name', h('input', { class: 'input', value: b.name, maxlength: 40 }));
  const model = bind(b, 'model', sel(MODELS, b.model));
  const effort = bind(b, 'effort', sel(EFFORTS, b.effort));
  const iso = bind(b, 'isolation', sel(['worktree', 'shared'], b.isolation || 'worktree'));
  const owns = bind(b, 'owns', h('textarea', { class: 'input mono', rows: 3, value: (b.owns || []).join('\n'), placeholder: 'src/search/**' }), toLines);
  const ml = bind(b, 'max_loops', h('input', { class: 'input', type: 'number', min: 1, max: 20, value: b.max_loops ?? '', placeholder: 'pipeline default' }), (x) => x ? +x : undefined);
  return h('div', null,
    h('div', { class: 'row' }, h('span', { class: 'kind mono', style: { fontWeight: 700 } }, b.id), h('h3', { class: 'grow' }, 'Builder')),
    field('Name', name), counted(name, 30),
    h('div', { class: 'row' }, h('div', { class: 'grow' }, field('Model', model)), h('div', { class: 'grow' }, field('Effort', effort))),
    h('div', { class: 'small muted', style: { margin: '-4px 0 8px' } }, MODEL_HINT[b.model] || ''),
    hintAdvice(b),
    field('Requirements', h('div', { class: 'row wrap' }, (b.requirements || []).length ? b.requirements.map((r) => h('span', { class: 'chip req' }, r,
      h('span', { class: 'x', onclick: () => { b.requirements = b.requirements.filter((x) => x !== r); touch(); render(); } }, '×'))) : h('span', { class: 'small muted' }, 'Drag requirements onto the block'))),
    field('Files it may change', owns, 'one glob per line'),
    field('Isolation', iso, b.isolation === 'shared' ? 'works in your checkout' : 'own git worktree and branch'),
    field('Max loops', ml),
    instructionsField(b, 'e.g. Comment every fetch call. No new dependencies.'),
    h('button', { class: 'btn sm ghost danger', style: { marginTop: '12px' }, onclick: () => removeBlock(b.id) }, 'Delete builder'));
}

function writerForm(b) {
  const name = bind(b, 'name', h('input', { class: 'input', value: b.name, maxlength: 40 }));
  const model = bind(b, 'model', sel(MODELS, b.model));
  const effort = bind(b, 'effort', sel(EFFORTS, b.effort));
  const iso = bind(b, 'isolation', sel(['worktree', 'shared'], b.isolation || 'worktree'));
  const owns = bind(b, 'owns', h('textarea', { class: 'input mono', rows: 2, value: (b.owns || []).join('\n'), placeholder: 'tests/**' }), toLines);
  const ml = bind(b, 'max_loops', h('input', { class: 'input', type: 'number', min: 1, max: 20, value: b.max_loops ?? '', placeholder: 'pipeline default' }), (x) => x ? +x : undefined);
  const { users, ids } = writerCriteria(b);
  const crit = Object.fromEntries(criteriaOf(UI.version).map((c) => [c.id, c]));
  return h('div', null,
    h('div', { class: 'row' }, h('span', { class: 'kind mono', style: { fontWeight: 700 } }, b.id), h('h3', { class: 'grow' }, 'Test writer')),
    h('div', { class: 'small ink2', style: { margin: '2px 0 10px' } }, 'Runs first. Turns the criteria into tests without seeing any implementation. Forge then locks them: builders can’t change them, and only you can reopen them.'),
    field('Name', name), counted(name, 30),
    h('div', { class: 'row' }, h('div', { class: 'grow' }, field('Model', model)), h('div', { class: 'grow' }, field('Effort', effort))),
    h('div', { class: 'small muted', style: { margin: '-4px 0 8px' } }, MODEL_HINT[b.model] || ''),
    field('Test files it writes', owns, 'locked once written; no builder may own them'),
    h('div', { class: 'field' },
      h('div', { class: 'fold-head' + (P.critOpen ? ' open' : ''), onclick: () => { P.critOpen = !P.critOpen; render(); } },
        h('span', { class: 'chev' }, '▸'), h('span', { class: 'grow' }, 'Writes tests for'),
        h('span', { class: 'muted' }, ids.length ? `${ids.length} criteria` + (users.length ? ` · from ${users.map((v) => v.id).join(', ')}` : '') : 'none yet')),
      P.critOpen ? (ids.length
        ? h('div', { class: 'crit-ids', title: 'Click one to open its requirement' }, ids.map((c) => h('span', { title: crit[c]?.text || '' }, c)))
        : h('span', { class: 'small muted' }, 'The criteria of the checkers wired to it. Drag from its dot to a checker.')) : null),
    field('Isolation', iso, b.isolation === 'shared' ? 'works in your checkout' : 'own git worktree and branch'),
    field('Max loops', ml, 'a new loop happens only when you reopen the tests'),
    instructionsField(b, 'e.g. Use pytest. One file per requirement. No network calls in tests.'),
    h('button', { class: 'btn sm ghost danger', style: { marginTop: '12px' }, onclick: () => removeBlock(b.id) }, 'Delete test writer'));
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
    builders().map((a) => h('option', { value: a.id, selected: (b.feeds || [])[0] === a.id }, `${a.id} · ${a.name}`)));
  const by = h('select', { class: 'input', onchange: (e) => { b.tests_by = e.target.value ? [e.target.value] : []; touch(); render(); } },
    h('option', { value: '' }, '— tests already exist (you reviewed them) —'),
    writers().map((a) => h('option', { value: a.id, selected: (b.tests_by || [])[0] === a.id }, `${a.id} · ${a.name}`)));
  const lockedBy = writers().find((w) => (b.tests_by || []).includes(w.id));
  const crits = criteriaOf(UI.version);
  const fed = P.doc.agents.find((a) => a.id === (b.feeds || [])[0]);
  const fill = () => {
    const mine = crits.filter((c) => (fed.requirements || []).includes(c.req.id) && (b.kind === 'review' ? c.check === 'review' : c.check === 'test')).map((c) => c.id);
    b.checks = [...new Set([...(b.checks || []), ...mine])]; touch(); render();
  };
  return h('div', null,
    h('div', { class: 'row' }, h('span', { class: 'mono', style: { fontWeight: 700 } }, b.id), h('h3', { class: 'grow' }, 'Checker')),
    h('div', { class: 'small ink2', style: { margin: '2px 0 10px' } }, 'Runs the tests on a builder’s work and never changes them. If a test doesn’t match its criterion, it asks you instead of failing the builder.'),
    field('Name', name), counted(name, 30),
    field('Checks the work of', feeds),
    b.kind !== 'review' ? field('Runs tests written by', by, lockedBy ? `locked: ${(lockedBy.owns || []).join(' ')}` : '') : null,
    h('div', { class: 'row' }, h('div', { class: 'grow' }, field('Kind', kind)), h('div', { class: 'grow' }, field('Model', model)), h('div', { class: 'grow' }, field('Effort', effort))),
    b.kind !== 'review' ? field('Command', cmd, 'runs in the agent’s worktree') : h('div', { class: 'small muted' }, 'A review validator reads the diff against the criteria — no command.'),
    field(lockedBy ? 'Other test files' : 'Test files', tests, 'builders can’t edit these'),
    h('div', { class: 'field' }, h('div', { class: 'row' }, h('span', { class: 'grow small ink2' }, `Criteria checked (${(b.checks || []).length})`),
      fed ? h('button', { class: 'btn sm ghost', onclick: fill, title: `Add the ${b.kind === 'review' ? 'review' : 'test'} criteria of ${fed.id}'s requirements` }, `+ from ${fed.id}`) : null),
    h('div', { class: 'checks' }, crits.length ? crits.map((c) => h('label', null,
      h('input', { type: 'checkbox', checked: (b.checks || []).includes(c.id), onchange: (e) => {
        b.checks = e.target.checked ? [...(b.checks || []), c.id] : (b.checks || []).filter((x) => x !== c.id); touch(); render(); } }),
      h('span', null, h('span', { class: 'mono' }, c.id), ' ', h('span', { class: 'ink2' }, c.text), ' ', h('span', { class: 'chip outline', style: { lineHeight: '16px' } }, c.check))))
      : h('span', { class: 'small muted' }, 'No criteria in this version.'))),
    instructionsField(b, 'e.g. Use no more than 3 API calls when testing this. Raise a flag if validation isn’t done by then.'),
    h('button', { class: 'btn sm ghost danger', style: { marginTop: '12px' }, onclick: () => removeBlock(b.id) }, 'Delete checker'));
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
  P.doc.validators.forEach((v) => { v.feeds = (v.feeds || []).filter((x) => x !== id); v.tests_by = (v.tests_by || []).filter((x) => x !== id); });
  delete P.layout[id];
  P.sel = null; touch(); render();
}
