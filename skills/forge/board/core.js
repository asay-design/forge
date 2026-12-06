/* Forge board — core: state, polling, API, shell, shared widgets. */
'use strict';

const $ = (s, r = document) => r.querySelector(s);

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  let value;
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === 'value') value = v;
      else if (k === 'class') el.className = v;
      else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
      else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else if (k === 'html') el.innerHTML = v;
      else if (k in el && k !== 'list' && typeof v !== 'string') el[k] = v;
      else el.setAttribute(k, v === true ? '' : v);
    }
  }
  const add = (c) => {
    if (c == null || c === false) return;
    if (Array.isArray(c)) c.forEach(add);
    else el.appendChild(c instanceof Node ? c : document.createTextNode(String(c)));
  };
  kids.forEach(add);
  if (value !== undefined) el.value = value;
  return el;
}

const S = { data: null, etag: null, ok: true, lastOk: 0 };
const UI = {
  view: (location.hash.slice(1) || 'overview'),
  version: null,
  open: new Set(),          // expanded requirement ids
  reqFilter: 'all', reqSearch: '', reqMode: 'list', reqCursor: null, groupClosed: new Set(), lastGroup: '',
  decPick: {}, decWhy: {},
  flagFilter: 'open', flagSearch: '', flagOpen: null,
  run: null, runDetail: null, runDetailTag: null,
  pendingRender: false, dragging: false,
  focus: null,
  scrolls: {},              // scroll position per data-scroll-key
  discDraft: {},            // unsent discussion text per entity
  discOpen: new Set(),      // discussions the user expanded (collapsed by default)
  reviewDraft: {},          // unsaved answers to review notes, per "REQ-001#0"; survive redraws
  reviewEditing: new Set(), // answered notes the user is changing
  navMini: localStorage.getItem('forge.navMini') === '1', // main menu folded to its icons
  runsListHidden: localStorage.getItem('forge.runsList') === 'hidden',
  hzEditing: new Set(),     // resolved hazards the user is changing, per "REQ-001#0"
};

const VIEWS = [
  ['overview', 'Overview', 'overview'],
  ['requirements', 'Requirements', 'list'],
  ['decisions', 'Decisions', 'fork'],
  ['pipeline', 'Pipeline', 'pipeline'],
  ['runs', 'Runs', 'play'],
  ['flags', 'Flags', 'flag'],
];

// line icons drawn in the page's own ink (24×24, stroked with currentColor)
const ICONS_SVG = {
  overview: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3"/>',
  list: '<path d="M9 6h11M9 12h11M9 18h11"/><path d="M4.5 6h.01M4.5 12h.01M4.5 18h.01" stroke-width="3"/>',
  fork: '<path d="M12 21v-6M12 15 6.5 9.5M12 15l5.5-5.5"/><path d="M5 13V8h5M19 13V8h-5"/>',
  pipeline: '<rect x="2.5" y="9" width="6" height="6" rx="1.5"/><rect x="15.5" y="3" width="6" height="6" rx="1.5"/><rect x="15.5" y="15" width="6" height="6" rx="1.5"/><path d="M8.5 12H11a1.5 1.5 0 0 0 1.5-1.5v-3A1.5 1.5 0 0 1 14 6h1.5M11 12a1.5 1.5 0 0 1 1.5 1.5v3A1.5 1.5 0 0 0 14 18h1.5"/>',
  play: '<path d="M7.5 5.5v13l11-6.5z"/>',
  flag: '<path d="M5.5 21V4M5.5 4.5h11l-2.5 4 2.5 4h-11"/>',
  lock: '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8.5 10.5V7.5a3.5 3.5 0 0 1 7 0v3"/>',
  unlock: '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8.5 10.5V7.5a3.5 3.5 0 0 1 6.6-1.6"/>',
  collapse: '<path d="M11 17l-5-5 5-5M18 17l-5-5 5-5"/>',
  expand: '<path d="M13 17l5-5-5-5M6 17l5-5-5-5"/>',
};
function ic(name, cls) {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('class', 'ic' + (cls ? ' ' + cls : ''));
  s.setAttribute('aria-hidden', 'true');
  s.innerHTML = ICONS_SVG[name] || '';
  return s;
}
// a side panel's fold button: « hides it, » shows it (mirrored for panels on the right)
function foldBtn(collapsed, onRight, onclick, what) {
  return h('button', { class: 'btn sm ghost fold', title: (collapsed ? 'Show ' : 'Hide ') + what, onclick: (e) => { e.stopPropagation(); onclick(); } },
    ic(collapsed !== !!onRight ? 'expand' : 'collapse'));
}

// ---------------------------------------------------------------- data
async function poll() {
  try {
    const r = await fetch('/api/state' + (S.etag ? '?since=' + S.etag : ''));
    S.ok = true; S.lastOk = Date.now();
    if (r.status === 304) { renderLive(); await refreshRunDetail(); return; }
    const d = await r.json();
    S.data = d; S.etag = d.etag;
    if (!UI.version) UI.version = localStorage.getItem('forge.version');
    if (!UI.version || !d.versions[UI.version]) UI.version = d.config.current_version;
    await refreshRunDetail(true);
    requestRender();
  } catch (e) {
    S.ok = false; renderLive();
  }
}

async function api(path, body, okMsg) {
  try {
    const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
    const d = await r.json();
    if (!r.ok) { toast(d.error || 'Something went wrong', true); return null; }
    if (okMsg) toast(typeof okMsg === 'function' ? okMsg(d) : okMsg, false, d.undo ? { label: 'Undo', fn: () => undoLast(d.undo.id) } : null);
    S.etag = null;
    await poll();
    // the user acted: show the result now, even if the cursor is still in a field
    if (document.activeElement && $('#main').contains(document.activeElement)) document.activeElement.blur();
    if (!document.querySelector('.modal-back')) render();
    return d;
  } catch (e) {
    toast('The board server is not reachable', true);
    return null;
  }
}

// Undo the newest board change (or the one with this id, if it is still the newest).
function undoLast(id) {
  const top = D().undo?.[0];
  if (!top) { toast('Nothing to undo', true); return; }
  if (UI.view === 'pipeline' && P.dirty) { toast('Save or discard your pipeline changes first', true); return; }
  document.querySelectorAll('.toast.act').forEach((t) => t.remove());
  return api('/api/undo', { id: id || top.id }, (r) => `Undone: ${r.undone}`);
}

async function getText(url) {
  const r = await fetch(url);
  return r.ok ? r.text() : '(not available)';
}

// ---------------------------------------------------------------- helpers
const D = () => S.data;
const version = () => D().versions[UI.version] || {};
const vstatus = () => D().status[UI.version] || {};
const reqsOf = (vid) => (D().versions[vid]?.requirements || []).map((id) => D().requirements[id]).filter(Boolean);
const criteriaOf = (vid) => reqsOf(vid).flatMap((r) => (r.acceptance || []).map((c) => ({ ...c, req: r })));
const openFlags = () => D().flags.filter((f) => f.status === 'open');

const ICONS = { pass: '✓', fail: '✕', warn: '!', active: '●', idle: '○' };
function chip(state, label, extra) {
  return h('span', { class: `chip ${state} ${extra || ''}` }, h('span', { class: 'i' }, ICONS[state] || ''), label);
}
const REQ_STATE = { draft: 'idle', reviewed: 'warn', approved: 'idle', building: 'active', passing: 'pass', failing: 'fail', dropped: 'idle' };
const VER_STATE = { planning: 'idle', frozen: 'idle', implementing: 'active', validating: 'warn', released: 'pass', abandoned: 'idle' };
const RUN_STATE = { running: 'active', pass: 'pass', fail: 'fail', budget: 'fail', aborted: 'warn' };
const FLAG_STATE = { open: 'fail', resolved: 'pass', wontfix: 'idle' };

function rel(ts) {
  if (!ts) return '';
  const t = new Date(ts.length === 10 ? ts + 'T00:00:00' : ts).getTime();
  const s = Math.round((Date.now() - t) / 1000);
  if (isNaN(s)) return ts;
  if (s < 0) return new Date(t).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  if (s < 86400 * 7) return `${Math.round(s / 86400)} d ago`;
  return new Date(t).toLocaleDateString();
}
const clock = (ts) => ts ? new Date(ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '';
const dur = (s) => s == null ? '–' : s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, '0')}s`;
const tok = (t) => t == null ? '–' : t >= 1000 ? `${Math.round(t / 1000)}k` : String(t);
const lines = (s) => String(s || '').split('\n').map((x) => x.trim()).filter(Boolean);

function toast(msg, err, action) {
  const t = h('div', { class: 'toast' + (err ? ' err' : '') + (action ? ' act' : '') }, msg,
    action ? h('button', { class: 'btn sm', onclick: () => { t.remove(); action.fn(); } }, action.label) : null);
  $('#toasts').appendChild(t);
  setTimeout(() => t.remove(), err ? 6000 : action ? 8000 : 2800);
}

function modal(title, body, actions) {
  const close = () => back.remove();
  const back = h('div', { class: 'modal-back', onclick: (e) => { if (e.target === back) close(); } },
    h('div', { class: 'modal', role: 'dialog' },
      h('div', { class: 'mh' }, h('h2', { class: 'grow' }, title), h('button', { class: 'btn ghost sm', onclick: close }, 'Close')),
      h('div', { class: 'mb' }, body),
      actions ? h('div', { class: 'mf' }, actions(close)) : null));
  document.body.appendChild(back);
  linkify(back);
  const first = back.querySelector('input, textarea, select');
  if (first) first.focus();
  return close;
}

function counted(input, max) {
  const c = h('div', { class: 'counter' });
  const upd = () => { c.textContent = `${input.value.length}/${max}`; c.classList.toggle('over', input.value.length > max); };
  input.addEventListener('input', upd); upd();
  return c;
}

// ---------------------------------------------------------------- shell
function boot() {
  const app = $('#app');
  app.className = 'app';
  app.append(
    h('header', { class: 'top', id: 'top' }),
    h('nav', { class: 'nav', id: 'nav' }),
    h('main', { id: 'main' }, h('div', { class: 'empty' }, 'Loading the ledger…')));
  window.addEventListener('hashchange', () => { UI.view = location.hash.slice(1) || 'overview'; render(); });
  // capture phase: an ID link inside a clickable row opens the ID, not the row
  document.addEventListener('click', (e) => {
    const a = e.target.closest?.('a.idlink');
    if (!a) return;
    e.preventDefault(); e.stopPropagation();
    document.querySelector('.modal-back')?.remove();
    goto(a.dataset.goto);
  }, true);
  document.addEventListener('keydown', onKey);
  document.addEventListener('focusout', () => setTimeout(() => { if (UI.pendingRender && !editing()) render(); }, 0));
  poll();
  setInterval(poll, 1500);
  setInterval(renderLive, 1000);
}

function editing() {
  const a = document.activeElement;
  return a && $('#main')?.contains(a) && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName);
}

function requestRender() {
  if (editing() || UI.dragging || document.querySelector('.modal-back')) { UI.pendingRender = true; renderTop(); renderNav(); return; }
  render();
}

function render() {
  if (!S.data) return;
  UI.pendingRender = false;
  renderTop(); renderNav();
  const main = $('#main');
  const scroll = main.scrollTop;
  // inner scroll areas (the pipeline canvas, logs) keep their position across redraws and view changes
  main.querySelectorAll('[data-scroll-key]').forEach((el) => { UI.scrolls[el.dataset.scrollKey] = [el.scrollLeft, el.scrollTop]; });
  main.className = UI.view === 'pipeline' ? 'full' : '';
  main.replaceChildren();
  const fn = { overview: viewOverview, requirements: viewRequirements, decisions: viewDecisions,
    pipeline: viewPipeline, runs: viewRuns, flags: viewFlags }[UI.view] || viewOverview;
  main.append(fn());
  main.scrollTop = scroll;
  main.querySelectorAll('[data-scroll-key]').forEach((el) => { const v = UI.scrolls[el.dataset.scrollKey]; if (v) [el.scrollLeft, el.scrollTop] = v; });
  linkify(main); linkify($('#top'));
  fillSince(document);
  if (UI.focus) {
    const el = main.querySelector(`[data-id="${UI.focus}"]`);
    if (el) { UI.focus = null; el.scrollIntoView({ block: 'center' }); el.classList.add('flash'); }
  }
}

// ---------------------------------------------------------------- links between entities
const ID_RE = /\b(RUN-\d{4}|FLAG-\d{3,}|REQ-\d{3}(?:\.[a-z])?|DEC-\d{3}|PIPE-V\d+(?:-\d+)?|V-\d{2})\b/g;
const NO_LINK = 'a, button, input, textarea, select, option, pre, code, .block, .nolink, .chip.req, .modal .mh';

function linkify(root) {
  if (!root || !S.data) return;
  const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (n) => (ID_RE.lastIndex = 0, ID_RE.test(n.nodeValue) && !n.parentElement.closest(NO_LINK)
      ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT) });
  const nodes = []; while (walk.nextNode()) nodes.push(walk.currentNode);
  for (const n of nodes) {
    const frag = document.createDocumentFragment(); let last = 0; const txt = n.nodeValue;
    txt.replace(ID_RE, (m, id, at) => {
      frag.append(txt.slice(last, at));
      frag.append(exists(id) ? h('a', { class: 'idlink', href: '#', 'data-goto': id, title: `Open ${id}` }, id) : id);
      last = at + m.length;
    });
    frag.append(txt.slice(last));
    n.replaceWith(frag);
  }
}

function exists(id) {
  const d = D(); const base = id.split('.')[0];
  if (id.startsWith('RUN-')) return d.runs.some((r) => r.id === id);
  if (id.startsWith('FLAG-')) return d.flags.some((f) => f.id === id);
  if (id.startsWith('REQ-')) return !!d.requirements[base];
  if (id.startsWith('DEC-')) return !!d.decisions[id];
  if (id.startsWith('PIPE-')) return !!d.pipelines[id];
  return !!d.versions[id];
}

function versionOfDecision(id) {
  return Object.values(D().versions).find((v) => (v.decisions || []).includes(id))?.id;
}

// Open any entity by id, switching to its version first.
function goto(id) {
  const d = D(); let view, ver, focus = id;
  if (id.startsWith('RUN-')) {
    const r = d.runs.find((x) => x.id === id); ver = r?.version; view = 'runs';
    UI.run = id; UI.runDetail = null;
  } else if (id.startsWith('FLAG-')) {
    const f = d.flags.find((x) => x.id === id); view = 'flags';
    ver = d.requirements[(f?.criterion || '').split('.')[0]]?.version;
    UI.flagFilter = f?.status === 'open' ? 'open' : 'all'; UI.flagSearch = ''; UI.flagOpen = id;
  } else if (id.startsWith('REQ-')) {
    focus = id.split('.')[0]; ver = d.requirements[focus]?.version; view = 'requirements';
    UI.open.add(focus); UI.reqFilter = 'all'; UI.reqSearch = '';
  } else if (id.startsWith('DEC-')) {
    view = 'decisions'; ver = versionOfDecision(id);
  } else if (id.startsWith('PIPE-')) {
    view = 'pipeline'; ver = d.pipelines[id]?.doc.version;
  } else { view = 'overview'; ver = id; focus = null; }
  if (ver && ver !== UI.version && d.versions[ver]) { UI.version = ver; localStorage.setItem('forge.version', ver); }
  if (view === 'pipeline' && P.id !== id) {
    if (P.dirty && !confirm('Discard unsaved pipeline changes?')) return;
    loadDraft(id);
  }
  UI.focus = focus;
  if ((location.hash.slice(1) || 'overview') === view) { render(); if (view === 'runs') refreshRunDetail(true).then(render); }
  else location.hash = view;
}

function renderLive() {
  const el = $('#live');
  if (!el) return;
  el.classList.toggle('off', !S.ok);
  el.lastChild.textContent = S.ok ? `Live · ${Math.max(0, Math.round((Date.now() - S.lastOk) / 1000))}s` : 'Server offline';
  fillSince(document);
}

// running timers: filled when drawn, then every second, so a redraw never leaves them blank
function fillSince(root) {
  root.querySelectorAll('[data-since]').forEach((n) => {
    const s = Math.round((Date.now() - new Date(n.dataset.since).getTime()) / 1000);
    n.textContent = dur(Math.max(0, s));
  });
}

function renderTop() {
  const d = D(); const v = version(); const st = vstatus();
  const sel = h('select', { class: 'input', style: { width: 'auto' }, onchange: (e) => { UI.version = e.target.value; localStorage.setItem('forge.version', UI.version); UI.run = null; render(); } },
    Object.values(d.versions).map((x) => h('option', { value: x.id, selected: x.id === UI.version },
      `${x.id} · ${x.name || 'unnamed'}${x.id === d.config.current_version ? '  (current)' : ''}`)));
  $('#top').replaceChildren(...[
    h('div', { class: 'brand' }, h('div', { class: 'logo' }, 'F'), h('div', null, d.config.project, h('small', null, 'Forge board'))),
    sel,
    chip(VER_STATE[v.status] || 'idle', v.status || '–'),
    st.stage != null ? h('span', { class: 'chip outline' }, `Stage ${st.stage} · ${st.stage_name}`) : null,
    UI.version !== d.config.current_version
      ? h('button', { class: 'btn sm', onclick: () => api('/api/version/current', { id: UI.version }, `${UI.version} is now the current version`) }, 'Make current')
      : null,
    h('div', { class: 'spacer' }),
    d.undo?.length ? h('button', { class: 'btn sm ghost', title: `Undo “${d.undo[0].label}” (${rel(d.undo[0].ts)}) · u or Ctrl+Z`
      + (d.undo.length > 1 ? `\nThen: ${d.undo.slice(1).map((x) => x.label).join(' · ')}` : ''), onclick: () => undoLast() },
      '↶ Undo ', h('span', { class: 'ink2 nolink' }, d.undo[0].label)) : null,
    d.demo ? h('span', { class: 'chip warn' }, 'Demo mode') : null,
    h('div', { class: 'live', id: 'live' }, h('span', { class: 'dot' }), h('span', null, 'Live'))].filter(Boolean));
  renderLive();
}

function renderNav() {
  const d = D();
  const counts = {
    requirements: [reqsOf(UI.version).length],
    decisions: [d.status[UI.version]?.open_decisions.length || 0, 'bad'],
    runs: [d.runs.filter((r) => r.version === UI.version).length],
    flags: [openFlags().length, 'bad'],
  };
  const mini = UI.navMini;
  $('#app').classList.toggle('nav-mini', mini);
  const fold = () => { UI.navMini = !UI.navMini; localStorage.setItem('forge.navMini', UI.navMini ? '1' : '0'); render(); };
  $('#nav').replaceChildren(...[
    ...VIEWS.map(([id, label, icon]) => {
      const [n, kind] = counts[id] || [];
      return h('button', { class: UI.view === id ? 'on' : '', title: mini ? label + (n ? ` (${n})` : '') : null, onclick: () => { location.hash = id; } },
        ic(icon, 'nav-ic'), mini ? null : label,
        n != null && (n > 0 || !kind) ? h('span', { class: 'count' + (kind && n ? ' ' + kind : '') }, n) : null);
    }),
    h('div', { class: 'grow' }),
    mini ? (d.ledger_check.errors.length ? h('div', { class: 'foot', title: `${d.ledger_check.errors.length} ledger error(s)` }, chip('fail', String(d.ledger_check.errors.length))) : null)
    : h('div', { class: 'foot' },
      d.ledger_check.errors.length
        ? h('div', null, chip('fail', `${d.ledger_check.errors.length} ledger error(s)`))
        : h('div', null, chip('pass', 'Ledger valid')),
      h('div', { style: { marginTop: '6px' } }, `schema ${d.config.schema}`),
      h('div', { style: { marginTop: '6px', cursor: 'pointer' }, onclick: showKeys }, h('span', { class: 'kbd' }, '?'), ' shortcuts')),
    h('div', { class: 'nav-fold' }, foldBtn(mini, false, fold, 'the menu labels'))].filter(Boolean));
}


// ---------------------------------------------------------------- keyboard
const KEYS = [
  ['Anywhere', [
    ['?', 'Show these shortcuts'],
    ['g then o · r · d · p · u · f', 'Go to Overview · Requirements · Decisions · Pipeline · Runs · Flags'],
    ['[  ]', 'Previous / next version'],
    ['/', 'Search in the current view'],
    ['n', 'New requirement'],
    ['Esc', 'Close the dialog · leave a field · clear the selection'],
    ['Ctrl+Enter', 'In a dialog: save · in a discussion: send'],
    ['u  Ctrl+Z', 'Undo the last change you made on the board'],
  ]],
  ['Requirements', [
    ['j  k', 'Move down / up'],
    ['Enter  o', 'Open or close the selected requirement'],
    ['e', 'Edit it'], ['a', 'Approve it'], ['c', 'Write in its discussion'],
    ['m', 'Switch between list and dependency map'],
    ['Enter (in a criterion)', 'Add the next criterion · Backspace on an empty one removes it'],
  ]],
  ['Pipeline', [
    ['a  v  t', 'Add a builder / a checker / a test writer'],
    ['Mouse wheel  +  -', 'Zoom in / out (0 back to 100%, f fits every block)'],
    ['Ctrl+S', 'Save the pipeline'],
    ['Delete', 'Delete the selected block'],
  ]],
];

function showKeys() {
  modal('Keyboard shortcuts', KEYS.map(([title, rows]) => [h('div', { class: 'subhead' }, title),
    h('table', { class: 'keys' }, rows.map(([k, what]) => h('tr', null, h('td', null, k.split(/\s{2,}| (?=then)|(?<=then) /).map((x) => x === 'then' || x === '·' ? ` ${x} ` : h('span', { class: 'kbd' }, x))), h('td', { class: 'ink2' }, what))))]));
}

let gPending = 0;
function onKey(e) {
  if (!S.data) return;
  const tag = document.activeElement?.tagName;
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(tag) || document.activeElement?.isContentEditable;
  const dlg = document.querySelector('.modal-back');
  const mod = e.ctrlKey || e.metaKey;

  if (e.key === 'Escape') {
    if (dlg) { dlg.remove(); e.preventDefault(); return; }
    if (typing) { document.activeElement.blur(); return; }
    if (UI.view === 'pipeline' && P.sel) { P.sel = null; render(); }
    return;
  }
  if (mod && e.key === 'Enter' && dlg) { (dlg.querySelector('[data-primary]') || dlg.querySelector('.mf .btn.primary'))?.click(); e.preventDefault(); return; }
  if (mod && (e.key === 's' || e.key === 'S') && UI.view === 'pipeline') { e.preventDefault(); if (P.dirty) savePipeline(); return; }
  if (mod && !e.shiftKey && (e.key === 'z' || e.key === 'Z') && !typing && !dlg) { e.preventDefault(); undoLast(); return; }
  if (typing || dlg || mod || e.altKey) return;

  const k = e.key;
  if (gPending && Date.now() - gPending < 1200) {
    gPending = 0;
    const to = { o: 'overview', r: 'requirements', d: 'decisions', p: 'pipeline', u: 'runs', f: 'flags' }[k];
    if (to) { location.hash = to; e.preventDefault(); }
    return;
  }
  if (k === 'g') { gPending = Date.now(); return; }
  if (k === '?') { showKeys(); return; }
  if (k === 'u') { undoLast(); return; }
  if (k === '/') { const i = $('#main input.input[placeholder^="Search"]'); if (i) { e.preventDefault(); i.focus(); i.select(); } return; }
  if (k === '[' || k === ']') {
    const ids = Object.keys(D().versions).sort(); const i = ids.indexOf(UI.version) + (k === ']' ? 1 : -1);
    if (ids[i]) { UI.version = ids[i]; localStorage.setItem('forge.version', ids[i]); UI.run = null; render(); toast(`${ids[i]} · ${D().versions[ids[i]].name || ''}`); }
    return;
  }
  if (k === 'n') {
    if (version().status !== 'planning') { toast(`${UI.version} is ${version().status}: new requirements go to a version in planning`, true); return; }
    if (UI.view !== 'requirements') location.hash = 'requirements';
    e.preventDefault(); editRequirement(); return;
  }
  if (UI.view === 'requirements') return reqKey(e, k);
  if (UI.view === 'pipeline' && P.doc) {
    const kind = { a: 'agent', v: 'validator', t: 'tests' }[k];
    if (kind) { addBlock(kind); render(); }
    if (k === '+' || k === '=') zoomBy(1.2);
    if (k === '-') zoomBy(1 / 1.2);
    if (k === '0') zoomTo(1);
    if (k === 'f') zoomFit();
    if (k === 'Delete' && P.sel) { if (confirm(`Delete ${P.sel}?`)) removeBlock(P.sel); }
  }
}

function reqKey(e, k) {
  if (k === 'm') { UI.reqMode = UI.reqMode === 'map' ? 'list' : 'map'; render(); return; }
  if (UI.reqMode !== 'list') return;
  const ids = [...document.querySelectorAll('#reqlist .req[data-id]')].map((x) => x.dataset.id);
  if (!ids.length) return;
  const cur = ids.indexOf(UI.reqCursor);
  const r = D().requirements[UI.reqCursor];
  if (k === 'j' || k === 'k' || k === 'ArrowDown' || k === 'ArrowUp') {
    e.preventDefault();
    const next = ids[Math.max(0, Math.min(ids.length - 1, cur < 0 ? 0 : cur + (k === 'j' || k === 'ArrowDown' ? 1 : -1)))];
    UI.reqCursor = next; render();
    document.querySelector(`.req[data-id="${next}"]`)?.scrollIntoView({ block: 'nearest' });
    return;
  }
  if (!r) return;
  if (k === 'Enter' || k === 'o') { UI.open.has(r.id) ? UI.open.delete(r.id) : UI.open.add(r.id); render(); }
  else if (k === 'e' && reqEditable(r)) { e.preventDefault(); editRequirement(r); }
  else if (k === 'e') toast(`${r.version} is ${D().versions[r.version]?.status}: its requirements are locked`, true);
  else if (k === 'a' && ['draft', 'reviewed'].includes(r.status)) api('/api/requirement/status', { id: r.id, status: 'approved' }, `${r.id} approved`);
  else if (k === 'c') {
    e.preventDefault();
    UI.open.add(r.id); UI.discOpen.add(r.id); render();
    document.querySelector(`.req[data-id="${r.id}"] .composer textarea`)?.focus();
  }
}
