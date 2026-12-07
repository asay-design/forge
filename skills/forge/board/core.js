/* Forge board v2 — core: state, polling, API, shell, shared widgets. */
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
      else if (k in el && typeof v !== 'string') el[k] = v;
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

// replaceChildren that skips empty slots (null, false, undefined) and flattens arrays
function setKids(el, ...kids) {
  el.replaceChildren(...kids.flat(Infinity).filter((k) => k != null && k !== false));
}

const store = {
  get: (k, d) => { try { const v = localStorage.getItem('forge2.' + k); return v == null ? d : v; } catch (e) { return d; } },
  set: (k, v) => { try { localStorage.setItem('forge2.' + k, v); } catch (e) { /* private window */ } },
};

const S = { data: null, etag: null, ok: true };
const UI = {
  view: location.hash.slice(1) || 'status',
  version: null,
  depth: store.get('depth', null),       // the viewer's override; null = the profile's level
  it: null,                              // iteration selected in Plan / Pipeline
  run: null,                             // run shown in Pipeline (null: the iteration's latest)
  block: null,                           // block selected in Pipeline
  docBlock: null, docTag: '',            // How it works
  decSel: null, decFilter: { kind: 'all', status: 'auto', iteration: 'all' },
  issSel: null, issFilter: { status: 'auto', scope: 'version' },
  howMode: null, howFind: '',
  verSel: null, compareWith: '',
  chatOpen: store.get('chatOpen', window.innerWidth > 1100 ? '1' : '0') === '1', chatRef: null, chatConsult: null, chatDraft: '',
  drafts: {},                            // unsent text per field key
  runDetail: {}, runTag: {},
  pendingRender: false,
};

const VIEWS = [
  ['status', 'Status', 'status'],
  ['plan', 'Plan', 'list'],
  ['pipeline', 'Pipeline', 'pipeline'],
  ['how', 'How it works', 'gear'],
  ['decisions', 'Decisions', 'fork'],
  ['issues', 'Issues', 'bug'],
  ['knowledge', 'Knowledge', 'book'],
  ['versions', 'Versions', 'tag'],
];
const ICONS_SVG = {
  book: '<path d="M5 4.5h9.5a2.5 2.5 0 0 1 2.5 2.5v12.5H7.5A2.5 2.5 0 0 1 5 17V4.5z"/><path d="M5 17a2.5 2.5 0 0 1 2.5-2.5H17"/>',
  status: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  list: '<path d="M9 6h11M9 12h11M9 18h11"/><path d="M4.5 6h.01M4.5 12h.01M4.5 18h.01" stroke-width="3"/>',
  pipeline: '<rect x="2.5" y="9" width="6" height="6" rx="1.5"/><rect x="15.5" y="3" width="6" height="6" rx="1.5"/><rect x="15.5" y="15" width="6" height="6" rx="1.5"/><path d="M8.5 12H11a1.5 1.5 0 0 0 1.5-1.5v-3A1.5 1.5 0 0 1 14 6h1.5M11 12a1.5 1.5 0 0 1 1.5 1.5v3A1.5 1.5 0 0 0 14 18h1.5"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M12 2.8v2.4M12 18.8v2.4M2.8 12h2.4M18.8 12h2.4M5.5 5.5l1.7 1.7M16.8 16.8l1.7 1.7M5.5 18.5l1.7-1.7M16.8 7.2l1.7-1.7"/><circle cx="12" cy="12" r="6.5"/>',
  bug: '<rect x="7.5" y="8" width="9" height="12" rx="4.5"/><path d="M9.5 8V6.5a2.5 2.5 0 0 1 5 0V8M12 11v9M7.5 13H4M20 13h-3.5M7.5 17.5 4.5 19.5M16.5 17.5l3 2M7.8 10 5 8M16.2 10 19 8"/>',
  chev: '<path d="M9 6l6 6-6 6"/>',
  info: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5M12 8h.01" stroke-width="2.2"/>',
  blocks: '<rect x="3" y="4" width="7" height="6" rx="1.5"/><rect x="14" y="4" width="7" height="6" rx="1.5"/><rect x="8.5" y="14" width="7" height="6" rx="1.5"/><path d="M6.5 10v2h11v-2M12 12v2"/>',
  fork: '<path d="M12 21v-6M12 15 6.5 9.5M12 15l5.5-5.5"/><path d="M5 13V8h5M19 13V8h-5"/>',
  tag: '<path d="M3.5 12.5V4.5h8l9 9-8 8z"/><circle cx="8" cy="9" r="1.5"/>',
  chat: '<path d="M4 5.5h16v10H9l-5 4z"/>',
};
function ic(name, cls) {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('class', 'ic' + (cls ? ' ' + cls : ''));
  s.setAttribute('aria-hidden', 'true');
  s.innerHTML = ICONS_SVG[name] || '';
  return s;
}

// ---------------------------------------------------------------- data
async function poll() {
  try {
    const r = await fetch('/api/state' + (S.etag ? '?since=' + S.etag : ''));
    S.ok = true;
    if (r.status === 304) { renderLive(); await refreshRunDetails(); return; }
    const d = await r.json();
    S.data = d; S.etag = d.etag;
    if (!UI.version || !d.versions[UI.version]) UI.version = d.config.current_version;
    await refreshRunDetails(true);
    requestRender();
  } catch (e) { S.ok = false; renderLive(); }
}

async function api(path, body, okMsg) {
  try {
    const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
    const d = await r.json();
    if (!r.ok) { UI.lastError = d.error || ''; toast(d.error || 'Something went wrong', true); return null; }
    if (okMsg) toast(typeof okMsg === 'function' ? okMsg(d) : okMsg);
    S.etag = null;
    await poll();
    render();
    return d;
  } catch (e) { toast('The board server is not reachable', true); return null; }
}

async function getText(url) { const r = await fetch(url); return r.ok ? r.text() : null; }
async function getJson(url) { const r = await fetch(url); return r.ok ? r.json() : null; }

// run details (events, reports) for the runs the open view shows; fetched only when the ledger changed
async function refreshRunDetails(force) {
  const wanted = wantedRuns();
  for (const run of wanted) {
    if (!force && UI.runTag[run] === S.etag) continue;
    const d = await getJson('/api/run/' + run);
    if (d) { UI.runDetail[run] = d; UI.runTag[run] = S.etag; }
  }
  if (wanted.length && UI.view === 'pipeline' && !editing()) render();
}
function wantedRuns() {
  if (!S.data) return [];
  const it = currentIt();
  const out = [];
  if (it && it.runs && it.runs.length) out.push(it.runs[it.runs.length - 1]);
  if (UI.run && it?.runs?.includes(UI.run) && !out.includes(UI.run)) out.push(UI.run);
  return out;
}

// ---------------------------------------------------------------- helpers
const D = () => S.data;
const versionOf = (vid) => D().versions[vid] || {};
const itsOf = (vid) => (versionOf(vid).iterations || []).map((i) => D().iterations[i]).filter(Boolean);
function currentIt() {
  if (!S.data) return null;
  const its = itsOf(UI.version);
  if (UI.it && D().iterations[UI.it]) return D().iterations[UI.it];
  return its.find((x) => !['done', 'dropped'].includes(x.step)) || its[its.length - 1] || null;
}
const DEPTHS = ['basic', 'intermediate', 'expert'];
const depth = () => UI.depth || D().depth || 'intermediate';
const deep = (level) => DEPTHS.indexOf(depth()) >= DEPTHS.indexOf(level);

const ICONS = { pass: '✓', fail: '✕', warn: '!', active: '●', idle: '○' };
function chip(state, label, extra) {
  return h('span', { class: `chip ${state} ${extra || ''}` }, ICONS[state] ? h('span', { class: 'i' }, ICONS[state]) : null, label);
}
const STEP_STATE = { spec: 'idle', design: 'warn', build: 'active', validate: 'warn', review: 'active', done: 'pass', dropped: 'idle' };
const STEP_LABEL = { spec: 'Specification', design: 'Design', build: 'Build', validate: 'Validation', review: 'Technical review', done: 'Done', dropped: 'Dropped' };
const STEPS = ['spec', 'design', 'build', 'validate', 'review', 'done'];
const RUN_STATE = { running: 'active', waiting: 'warn', stopped: 'warn', pass: 'pass', fail: 'fail' };

/* One colour rule everywhere: red = an error, yellow = waiting for you, blue = running now, green = done. */
function itState(it) {
  if (!it) return 'idle';
  if (it.step === 'done') return 'done';
  if (it.step === 'dropped') return 'idle';
  const d = D();
  const jobs = Object.entries(d.jobs || {}).filter(([k]) => k.endsWith(':' + it.id));
  if (jobs.some(([, j]) => j.error)) return 'err';
  if (jobs.length) return 'run';
  const run = (d.runs || []).filter((r) => r.iteration === it.id).at(-1);
  if (it.step === 'build' && run) {
    if (run.state === 'running') return 'run';
    if (run.state === 'fail') return 'err';
  }
  return 'you';  // spec, design, validate, review, a build not started or waiting: the next move is yours
}
const IT_CHIP = { run: 'active', you: 'warn', err: 'fail', done: 'pass', idle: 'idle' };
function stepChip(it) { return chip(IT_CHIP[itState(it)], STEP_LABEL[it.step] + (itState(it) === 'run' ? ' · running' : '')); }

function navMarks(d) {
  const its = Object.values(d.iterations).filter((x) => x.version === d.config.current_version);
  const st = its.map(itState);
  const runs = d.runs || [];
  const live = runs.filter((r) => r.state === 'running').length + Object.values(d.jobs || {}).filter((j) => !j.error).length;
  const errs = d.ledger_check.errors.length + st.filter((x) => x === 'err').length;
  const waitingRuns = runs.filter((r) => r.state === 'waiting' || r.state === 'stopped').length;
  const mk = (n, cls, title) => (n ? { n, cls, title } : null);
  return {
    status: [mk(errs, 'bad', 'errors'), mk(d.status.actions.length, 'you', 'waiting for you'), mk(live ? '●' : 0, 'run', 'running')],
    plan: [mk(st.filter((x) => x === 'err').length, 'bad', 'failed'), mk(st.filter((x) => x === 'you').length, 'you', 'iterations waiting for you'),
      mk(st.filter((x) => x === 'run').length ? '●' : 0, 'run', 'running')],
    pipeline: [mk(runs.filter((r) => r.state === 'fail' && st[its.findIndex((i) => i.id === r.iteration)] === 'err').length, 'bad', 'failed builds'),
      mk(waitingRuns, 'you', 'builds waiting for you'), mk(runs.some((r) => r.state === 'running') ? '●' : 0, 'run', 'building now')],
    decisions: [mk(Object.values(d.decisions).filter((x) => x.status === 'open').length, 'you', 'waiting for your decision')],
    issues: [mk(Object.values(d.issues).filter((x) => ['open', 'unconfirmed'].includes(x.status)).length, 'you', 'waiting for you: plan a fix or confirm it is gone')],
    knowledge: [mk(Object.values(d.knowledge || {}).filter((k) => k.version === d.config.current_version).length, 'soft', 'taught in this version')],
  };
}
const KIND_LABEL = { user: 'yours', implementation: 'implementation', warning: 'warning' };

function rel(ts) {
  if (!ts) return '';
  const t = new Date(ts.length === 10 ? ts + 'T00:00:00' : ts).getTime();
  const s = Math.round((Date.now() - t) / 1000);
  if (isNaN(s)) return ts;
  if (s < 60) return `${Math.max(0, s)}s ago`;
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(t).toLocaleDateString();
}
const clock = (ts) => ts ? new Date(ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '';
const tok = (t) => t == null ? '–' : t >= 1000 ? `${Math.round(t / 1000)}k` : String(t);
// Dollars at the API's list prices (the server sends them). With a subscription nothing is charged.
const priceOf = (model) => { const pr = D()?.pricing || {}; const m = String(model || '').toLowerCase();
  const fam = Object.keys(pr).find((f) => m.includes(f)) || Object.keys(pr).find((f) => (D().config.models?.[model] || '').includes(f)) || 'sonnet';
  return pr[fam] || { input: 2, output: 10, cache_read: 0.1, cache_write: 2.5 }; };
const costOf = (u, model) => { if (!u) return 0; const p = priceOf(model);
  return ((u.input || 0) * p.input + (u.output || 0) * p.output + (u.cache_read || 0) * p.cache_read + (u.cache_write || 0) * p.cache_write) / 1e6; };
const usd = (x) => x == null ? '–' : x > 0 && x < 0.01 ? '<$0.01' : `$${x >= 100 ? x.toFixed(0) : x.toFixed(2)}`;
const API_NOTE = 'What these tokens would cost at the API list prices. With your subscription nothing is charged; dollars make models comparable (Opus tokens cost more than Haiku ones).';
const totalTok = (u) => u ? (u.input || 0) + (u.output || 0) + (u.cache_read || 0) + (u.cache_write || 0) : 0;

function toast(msg, err) {
  const t = h('div', { class: 'toast' + (err ? ' err' : '') }, msg);
  $('#toasts').appendChild(t);
  setTimeout(() => t.remove(), err ? 7000 : 3000);
}

function modal(title, body, actions) {
  const close = () => back.remove();
  const back = h('div', { class: 'modal-back', onclick: (e) => { if (e.target === back) close(); } },
    h('div', { class: 'modal', role: 'dialog', 'aria-label': title },
      h('div', { class: 'mh' }, h('h2', { class: 'grow' }, title), h('button', { class: 'btn ghost sm', onclick: close }, 'Close')),
      h('div', { class: 'mb' }, body),
      actions ? h('div', { class: 'mf' }, actions(close)) : null));
  document.body.appendChild(back);
  linkify(back);
  back.querySelector('input, textarea, select')?.focus();
  return close;
}

// a text field whose content survives redraws
function draftField(key, attrs) {
  const el = h(attrs?.rows ? 'textarea' : 'input', { class: 'input', ...attrs, value: UI.drafts[key] || '' });
  el.addEventListener('input', () => { UI.drafts[key] = el.value; });
  return el;
}
const takeDraft = (key) => { const v = (UI.drafts[key] || '').trim(); delete UI.drafts[key]; return v; };

// tiny Markdown: headings, lists, code, bold, italics, paragraphs (text is escaped first)
function md(src) {
  const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const inline = (s) => esc(s).replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
    .replace(/(^|[^*])\*([^*]+)\*/g, '$1<i>$2</i>');
  const out = []; let list = null; let code = null;
  for (const line of String(src || '').split('\n')) {
    if (line.startsWith('```')) { if (code) { out.push('<pre class="code">' + esc(code.join('\n')) + '</pre>'); code = null; } else code = []; continue; }
    if (code) { code.push(line); continue; }
    const m = line.match(/^\s*[-*]\s+(.*)/) || line.match(/^\s*\d+\.\s+(.*)/);
    if (m) { if (!list) { list = []; } list.push('<li>' + inline(m[1]) + '</li>'); continue; }
    if (list) { out.push('<ul>' + list.join('') + '</ul>'); list = null; }
    const hd = line.match(/^(#{1,4})\s+(.*)/);
    if (hd) out.push(`<div class="mdh">${inline(hd[2])}</div>`);
    else if (line.trim()) out.push('<p>' + inline(line) + '</p>');
  }
  if (list) out.push('<ul>' + list.join('') + '</ul>');
  if (code) out.push('<pre class="code">' + esc(code.join('\n')) + '</pre>');
  return h('div', { class: 'md', html: out.join('') });
}

// ---------------------------------------------------------------- shell
function boot() {
  const app = $('#app');
  app.className = 'app2' + (UI.chatOpen ? ' chat-on' : '');
  app.append(h('header', { class: 'top', id: 'top' }), h('nav', { class: 'nav', id: 'nav' }),
    h('main', { id: 'main' }, h('div', { class: 'empty' }, 'Loading the ledger…')), h('aside', { class: 'chatpane', id: 'chat' }));
  window.addEventListener('hashchange', () => { UI.view = location.hash.slice(1) || 'status'; render(); });
  document.addEventListener('click', (e) => {
    const a = e.target.closest?.('a.idlink');
    if (!a) return;
    e.preventDefault(); e.stopPropagation();
    document.querySelector('.modal-back')?.remove();
    goto(a.dataset.goto);
  }, true);
  // A redraw between pressing and releasing a button replaces the button, and the click is lost
  // (it happened to the chat's Ask while a build was updating the page): hold redraws while a pointer is down.
  document.addEventListener('pointerdown', () => { S.pressing = true; }, true);
  const release = () => setTimeout(() => { S.pressing = false; if (UI.pendingRender && !editing()) render(); }, 0);
  document.addEventListener('pointerup', release, true);
  document.addEventListener('pointercancel', release, true);
  document.addEventListener('focusout', () => setTimeout(() => { if (UI.pendingRender && !editing() && !S.pressing) render(); }, 0));
  poll();
  setInterval(poll, 1500);
  setInterval(renderLive, 1000);
}

function editing() {
  const a = document.activeElement;
  return a && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) && (a.closest('#main') || a.closest('#chat'));
}
function requestRender() {
  if (S.pressing) { UI.pendingRender = true; return; }
  if (editing() || document.querySelector('.modal-back')) { UI.pendingRender = true; renderTop(); renderNav(); renderChat(true); return; }
  render();
}

function render() {
  if (!S.data) return;
  UI.pendingRender = false;
  $('#app').className = 'app2' + (UI.chatOpen ? ' chat-on' : '');
  renderTop(); renderNav();
  const main = $('#main');
  const scroll = main.scrollTop;
  main.replaceChildren();
  const fn = { status: viewStatus, plan: viewPlan, pipeline: viewPipeline, how: viewHow, decisions: viewDecisions, knowledge: viewKnowledge,
    versions: viewVersions, issues: viewIssues }[UI.view] || viewStatus;
  try { main.append(fn()); } catch (e) { main.append(h('div', { class: 'empty' }, 'This view failed to draw: ' + e.message)); console.error(e); }
  main.scrollTop = scroll;
  renderChat();
  linkify(main);
}

function renderTop() {
  const d = D(); const top = $('#top');
  const v = versionOf(UI.version);
  const li = d.cli?.logged_in;
  setKids(top, 
    h('div', { class: 'brand' }, h('div', { class: 'logo' }, 'F'), h('div', null, d.config.project || 'Forge', h('small', null, d.kit ? `kit ${d.kit.name} ${d.kit.version}` : 'no kit yet'))),
    h('select', { class: 'input vsel', title: 'Version', onchange: (e) => { UI.version = e.target.value; UI.it = null; render(); } },
      Object.values(d.versions).map((x) => h('option', { value: x.id, selected: x.id === UI.version }, `${x.label || x.id} · ${x.name || x.goal || ''}`.slice(0, 40)))),
    chip(v.status === 'closed' ? 'pass' : v.status === 'active' ? 'active' : 'idle', v.status || ''),
    h('div', { class: 'spacer' }),
    li === false ? h('span', { class: 'chip warn', title: 'Drafts, explanations and the chat need it. In a terminal: claude /login' }, 'claude is not logged in') : null,
    h('div', { class: 'seg', title: 'How much detail the board shows' }, DEPTHS.map((x) => h('button', {
      class: depth() === x ? 'on' : '', onclick: () => { UI.depth = x === d.depth ? null : x; store.set('depth', UI.depth || ''); render(); },
    }, x[0].toUpperCase() + x.slice(1)))),
    h('div', { class: 'live' + (S.ok ? '' : ' off'), id: 'live' }, h('span', { class: 'dot' }), S.ok ? 'Live' : 'Offline'),
    h('button', { class: 'btn sm ghost', title: 'Show or hide the chat', onclick: () => { UI.chatOpen = !UI.chatOpen; store.set('chatOpen', UI.chatOpen ? '1' : '0'); render(); } }, ic('chat'), 'Chat'));
}

function renderNav() {
  const d = D(); const nav = $('#nav');
  const marks = navMarks(d);
  setKids(nav, ...VIEWS.map(([id, label, icon]) => h('button', { class: UI.view === id ? 'on' : '', onclick: () => { location.hash = id; } },
    ic(icon, 'nav-ic'), label, h('span', { class: 'marks' }, (marks[id] || []).filter(Boolean).map((m) => h('span', { class: 'count ' + m.cls, title: m.title }, m.n))))),
  h('div', { class: 'grow' }),
  h('div', { class: 'foot' + (d.ledger_check.errors.length ? ' bad-ink' : '') }, 'Ledger ' + (d.ledger_check.errors.length ? `has ${d.ledger_check.errors.length} problem(s)` : 'OK')));
}

function renderLive() {
  const el = $('#live');
  if (el) { el.className = 'live' + (S.ok ? '' : ' off'); el.lastChild.textContent = S.ok ? 'Live' : 'Offline'; }
  document.querySelectorAll('[data-since]').forEach((x) => { x.textContent = rel(x.dataset.since); });
}

// ---------------------------------------------------------------- links between entities
const ID_RE = /\b(RUN-\d{4}|REQ-\d{3}(?:\.[a-z])?|DEC-\d{3}|IT-\d{3}|ISS-\d{3}|NC-\d{3}|KN-\d{3}|V-\d{2})\b/g;
const NO_LINK = 'a, button, input, textarea, select, option, pre, code, .nolink, svg';
function linkify(root) {
  if (!root || !S.data) return;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const hits = [];
  while (walker.nextNode()) {
    const n = walker.currentNode;
    if (n.parentElement.closest(NO_LINK)) continue;
    ID_RE.lastIndex = 0;
    if (ID_RE.test(n.nodeValue)) hits.push(n);
  }
  for (const n of hits) {
    const frag = document.createDocumentFragment();
    let last = 0; const s = n.nodeValue; ID_RE.lastIndex = 0; let m;
    while ((m = ID_RE.exec(s))) {
      frag.append(s.slice(last, m.index));
      frag.append(exists(m[1]) ? h('a', { class: 'idlink', href: '#', 'data-goto': m[1] }, m[1]) : m[1]);
      last = m.index + m[1].length;
    }
    frag.append(s.slice(last));
    n.replaceWith(frag);
  }
}
function exists(id) {
  const d = D(); const base = id.split('.')[0];
  return !!(d.requirements[base] || d.decisions[id] || d.iterations[id] || d.issues[id] || d.notes[id] || d.versions[id] || d.knowledge?.[id]
    || d.runs.some((r) => r.id === id));
}
function goto(id) {
  const d = D(); const base = id.split('.')[0];
  if (d.decisions[id]) { UI.decSel = id; location.hash = 'decisions'; }
  else if (d.iterations[id]) { UI.it = id; UI.version = d.iterations[id].version; location.hash = 'plan'; }
  else if (d.requirements[base]) { UI.it = d.requirements[base].iteration; UI.version = d.requirements[base].version; location.hash = 'plan'; }
  else if (d.versions[id]) { UI.verSel = id; location.hash = 'versions'; }
  else if (d.issues[id]) { UI.issSel = id; UI.issFilter.status = 'all'; location.hash = 'issues'; }
  else if (d.notes[id]) { showNote(id); return; }
  else if (d.knowledge?.[id]) { UI.knSel = id; location.hash = 'knowledge'; }
  else if (id.startsWith('RUN-')) { const r = d.runs.find((x) => x.id === id); if (r) { UI.it = r.iteration; UI.version = d.iterations[r.iteration]?.version || UI.version; UI.run = id; UI.block = null; location.hash = 'pipeline'; } }
  render();
}

// A panel that folds: its header stays, the body opens on click. Open or closed is remembered per key
// (the default applies until the viewer toggles it). `body` may be a function, drawn only when open.
UI.open = (() => { try { return JSON.parse(store.get('open', '{}')); } catch (e) { return {}; } })();
function section(key, title, body, o = {}) {
  const isOpen = key in UI.open ? UI.open[key] : o.open !== false;
  const toggle = () => { UI.open[key] = !isOpen; store.set('open', JSON.stringify(UI.open)); render(); };
  return h('section', { class: 'sec' + (isOpen ? ' open' : '') + (o.cls ? ' ' + o.cls : '') },
    h('div', { class: 'sec-h', onclick: (e) => { if (!e.target.closest('button, a, select, input')) toggle(); } },
      h('button', { class: 'sec-t', 'aria-expanded': String(isOpen), onclick: toggle }, ic('chev', 'chev'), h('span', null, title)),
      o.badge != null && o.badge !== false ? h('span', { class: 'sec-b' }, o.badge) : null,
      !isOpen && o.peek ? h('span', { class: 'sec-peek' }, o.peek) : null,
      h('div', { class: 'grow' }), o.actions || null),
    isOpen ? h('div', { class: 'sec-body' }, typeof body === 'function' ? body() : body) : null);
}
// a short explanation kept out of the way: hover or tap the (i)
function hint(text) { return h('span', { class: 'hint', title: text, tabindex: 0, 'aria-label': text }, ic('info')); }

// "Ask Claude about this": opens the chat with this element as the context
function askBtn(ref, label) {
  return h('button', { class: 'btn sm ghost ask', title: 'Ask Claude about this in the chat', onclick: () => {
    UI.chatOpen = true; store.set('chatOpen', '1'); UI.chatRef = ref; UI.chatConsult = null; render();
    $('#chat textarea')?.focus();
  } }, ic('chat'), label || 'Ask');
}

function showNote(id) {
  const n = D().notes[id];
  const sum = h('textarea', { class: 'input', rows: 3, value: n.summary });
  modal(`${id} · consultation`, [
    h('div', { class: 'muted small' }, `${n.date} · about ${n.ref || 'the project'} · ${n.turns || 1} question(s) · ${usd(costOf(n.usage, n.model))} · ${tok(totalTok(n.usage))} tokens`),
    h('div', null, h('b', null, 'Question: '), n.question),
    h('label', { class: 'field' }, 'Summary kept in the record', sum),
    n.effect && n.effect !== 'none' ? h('div', null, h('b', null, 'Effect: '), n.effect) : null,
  ], (close) => [h('button', { class: 'btn primary', onclick: async () => { if (await api('/api/note/edit', { id, summary: sum.value }, 'Summary saved')) close(); } }, 'Save summary')]);
}

function jobOf(key) { return D().jobs[key]; }
function jobChip(key, label) {
  const j = jobOf(key);
  if (!j) return null;
  if (j.error) return h('span', { class: 'row' }, chip('fail', j.error.slice(0, 160)), h('button', { class: 'btn sm ghost', onclick: () => api('/api/job/clear', { key }) }, 'Dismiss'));
  return h('span', { class: 'chip active pulse' }, `${label || j.kind}… `, h('span', { 'data-since': j.started }, rel(j.started)));
}
