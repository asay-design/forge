/* Forge board v2 — the project's one chat. Every "Ask" button opens it with that element as context. */
'use strict';

function renderChat(soft) {
  const pane = $('#chat');
  if (!pane) return;
  if (!UI.chatOpen) { setKids(pane); return; }
  if (soft && pane.contains(document.activeElement) && !UI.chatPending) {  // the user is typing: only refresh the messages
    const msgs = pane.querySelector('.chat-msgs');
    if (msgs) msgs.replaceWith(chatMessages());
    return;
  }
  const d = D();
  const open = d.consultations || [];
  const cur = open.find((c) => c.id === UI.chatConsult) || null;
  if (!cur && UI.chatConsult) UI.chatConsult = null;
  const ref = cur ? cur.ref : UI.chatRef;
  const busy = jobOf(`chat:${cur ? cur.id : 'new'}`);
  const box = h('textarea', { class: 'input', rows: 3, placeholder: cur ? 'Follow-up, or say what to change' : 'Ask how or why something works, or plan what comes next', value: UI.chatDraft });
  box.addEventListener('input', () => { UI.chatDraft = box.value; });
  box.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) send(); });
  const send = async () => {
    const text = UI.chatDraft.trim();
    if (!text) return;
    UI.chatDraft = '';
    if (!cur) { UI.chatPending = true; UI.chatKnown = new Set(open.map((c) => c.id)); }
    UI.chatSending = { text, consult: cur?.id || null, turns: cur ? cur.turns.length : 0 };  // shown at once, before the answer
    document.activeElement?.blur();
    renderChat();
    const r = await api('/api/chat/ask', { text, ref: cur ? undefined : ref || undefined, consult: cur?.id });
    if (!r) { UI.chatDraft = text; UI.chatPending = false; UI.chatSending = null; renderChat(); }
  };
  // a new consultation appears in the state when its first answer arrives: follow it
  if (!cur && UI.chatPending && !busy) {
    const fresh = open.find((c) => !(UI.chatKnown || new Set()).has(c.id));
    if (fresh) { UI.chatConsult = fresh.id; UI.chatPending = false; UI.chatSending = null; return renderChat(); }
  }
  setKids(pane,
    h('div', { class: 'chat-head' }, h('div', { class: 'row' }, h('h3', { class: 'grow' }, 'Questions for Claude'),
      h('button', { class: 'btn sm ghost', title: 'Hide', onclick: () => { UI.chatOpen = false; store.set('chatOpen', '0'); render(); } }, '×')),
    h('div', { class: 'muted small' }, 'Answered on demand from the project record. Changes it proposes wait for your Apply; what it teaches goes to Knowledge; only a summary of the conversation is kept.'),
    open.length > 1 || (open.length && !cur) ? h('select', { class: 'input mt', onchange: (e) => { UI.chatConsult = e.target.value || null; UI.chatRef = null; renderChat(); } },
      h('option', { value: '' }, 'New question'), open.map((c) => h('option', { value: c.id, selected: cur && c.id === cur.id }, `${c.ref || 'project'} · ${c.turns[0]?.q.slice(0, 40)}`))) : null),
    h('div', { class: 'ctx' }, 'About: ', ref ? h('b', null, ref) : 'the project', !cur && ref ? h('button', { class: 'btn sm ghost', onclick: () => { UI.chatRef = null; renderChat(); } }, 'clear') : null),
    chatMessages(),
    d.cli?.logged_in === false ? h('div', { class: 'chip warn wrapchip' }, 'The claude command is not logged in. Run claude /login once in a terminal.') : null,
    h('div', { class: 'chat-input' }, box,
      h('div', { class: 'row' }, busy && !busy.error ? h('span', { class: 'chip active pulse' }, 'Claude is answering…') : busy?.error ? h('span', { class: 'chip fail' }, busy.error.slice(0, 120)) : null,
        h('div', { class: 'grow' }),
        cur ? h('button', { class: 'btn sm', title: 'Keep only the summary in the record', onclick: () => closeConsult(cur) }, 'Close and keep summary') : null,
        h('button', { class: 'btn sm primary', onclick: send, disabled: !!(busy && !busy.error) }, 'Ask'))));
  linkify(pane);
}

function sendingBubble(cur) {
  const x = UI.chatSending;
  if (!x || (x.consult || null) !== (cur?.id || null)) return null;
  if (cur && cur.turns.length > x.turns) { UI.chatSending = null; return null; }
  const job = jobOf(`chat:${cur ? cur.id : 'new'}`);
  if (job?.error) return [h('div', { class: 'msg user' }, x.text), h('div', { class: 'chip fail wrapchip' }, job.error.slice(0, 200))];
  return [h('div', { class: 'msg user pending' }, x.text), h('div', { class: 'msg claude pending' }, h('span', { class: 'pulse' }, 'Claude is answering…'))];
}

function chatMessages() {
  const cur = (D().consultations || []).find((c) => c.id === UI.chatConsult);
  if (!cur && UI.chatSending && !UI.chatSending.consult) return h('div', { class: 'chat-msgs' }, sendingBubble(null));
  if (!cur) return h('div', { class: 'chat-msgs empty-msgs' }, h('div', { class: 'muted small' },
    'Use the Ask buttons next to requirements, decisions, agents and blocks, or write here: a question, or what you want in the next version.'));
  return h('div', { class: 'chat-msgs' }, cur.turns.map((t, ti) => [h('div', { class: 'msg user' }, t.q), h('div', { class: 'msg claude' }, md(t.a)),
      t.knowledge?.length ? h('div', { class: 'kn-added' }, h('span', { class: 'muted small' }, 'Added to Knowledge: '),
        t.knowledge.map((k) => h('a', { href: '#', class: 'small', onclick: (e) => { e.preventDefault(); UI.knSel = k; location.hash = 'knowledge'; } },
          `${k} ${D().knowledge?.[k]?.title || ''}`))) : null,
      t.actions?.length ? actionCards(cur, t, ti) : null]),
    sendingBubble(cur),
    h('div', { class: 'summary-box' }, h('div', { class: 'muted small' }, 'Summary that will be kept'), cur.summary || '–',
      h('div', { class: 'muted small' }, `${usd(costOf(cur.usage, cur.model))} so far · ${tok(totalTok(cur.usage))} tokens`)));
}

const ACTION_LABEL = { new_version: 'New version', new_iteration: 'New iteration', edit_requirement: 'Edit requirement',
  reopen_decision: 'Reopen decision', withdraw_decision: 'Withdraw decision', set_budget: 'Budget', resume_run: 'Continue the build', drop_iteration: 'Drop iteration' };

function actionText(a) {
  const p = a.params || {};
  switch (a.type) {
    case 'new_version': return [h('b', null, `${p.label} · ${p.name || ''}`), p.goal ? h('div', { class: 'small muted' }, p.goal) : null];
    case 'new_iteration': return [h('b', null, p.title), p.fixes?.length ? h('span', { class: 'small muted' }, ` fixes ${p.fixes.join(', ')}`) : null,
      h('div', { class: 'small' }, p.description)];
    case 'edit_requirement': return [h('b', null, p.id), p.title ? ` · ${p.title}` : '', p.description ? h('div', { class: 'small' }, p.description) : null,
      (p.acceptance || []).length ? h('ul', { class: 'small' }, p.acceptance.map((c) => h('li', null, `${c.text} (${c.check || 'test'})`))) : null];
    case 'reopen_decision': case 'withdraw_decision': return [h('b', null, p.id), h('div', { class: 'small' }, p.reason || '')];
    case 'set_budget': return h('b', null, Object.entries(p).map(([k, v]) => `${k.replace('usd_', '').replace(/_/g, ' ')} ${usd(+v)}`).join(' · '));
    case 'resume_run': return h('b', null, p.run);
    case 'drop_iteration': return [h('b', null, p.id), h('div', { class: 'small' }, p.reason || '')];
    default: return JSON.stringify(p);
  }
}

function actionCards(cur, t, ti) {
  const busy = UI.applying === `${cur.id}:${ti}`;
  const open = t.actions.map((a, i) => [a, i]).filter(([a]) => a.status === 'proposed');
  const apply = async (i) => api('/api/chat/apply', { consult: cur.id, turn: ti, index: i }, (r) => `Applied: ${r.result || ACTION_LABEL[r.type]}`);
  return h('div', { class: 'acts' },
    h('div', { class: 'row' }, h('span', { class: 'small muted grow' }, open.length ? 'Proposed changes (nothing happens until you apply them)' : 'Proposed changes'),
      open.length > 1 ? h('button', { class: 'btn sm primary', disabled: busy, onclick: async () => {
        UI.applying = `${cur.id}:${ti}`; for (const [, i] of open) { if (!(await apply(i))) break; } UI.applying = null; } }, `Apply all ${open.length}`) : null),
    t.actions.map((a, i) => h('div', { class: `act st-${a.status}` },
      h('div', { class: 'row' }, h('span', { class: 'chip ' + (a.status === 'applied' ? 'pass' : a.status === 'discarded' ? 'idle' : 'active') }, ACTION_LABEL[a.type] || a.type),
        h('div', { class: 'grow' }),
        a.status === 'proposed' ? [h('button', { class: 'btn sm ghost', onclick: () => api('/api/chat/discard', { consult: cur.id, turn: ti, index: i }) }, 'Discard'),
          h('button', { class: 'btn sm primary', onclick: () => apply(i) }, 'Apply')]
          : h('span', { class: 'small muted' }, a.status === 'applied' ? `applied${a.result ? ' · ' + a.result : ''}` : 'discarded')),
      h('div', { class: 'act-body' }, actionText(a)),
      a.why ? h('div', { class: 'small muted' }, a.why) : null)));
}

function closeConsult(cur) {
  const sum = h('textarea', { class: 'input', rows: 3, value: cur.summary || '' });
  modal('Keep this summary?', [h('p', { class: 'muted' }, 'The conversation is discarded; this summary stays in the record, linked to what it was about.'), sum],
    (close) => [h('button', { class: 'btn primary', onclick: async () => {
      const r = await api('/api/chat/close', { consult: cur.id, summary: sum.value }, (x) => `${x.note} recorded`);
      if (r) { UI.chatConsult = null; UI.chatRef = null; close(); } } }, 'Keep it')]);
}
