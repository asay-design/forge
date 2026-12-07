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
  const box = h('textarea', { class: 'input', rows: 3, placeholder: cur ? 'Follow-up question' : 'Ask about how or why something was built', value: UI.chatDraft });
  box.addEventListener('input', () => { UI.chatDraft = box.value; });
  box.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) send(); });
  const send = async () => {
    const text = UI.chatDraft.trim();
    if (!text) return;
    UI.chatDraft = '';
    if (!cur) { UI.chatPending = true; UI.chatKnown = new Set(open.map((c) => c.id)); }
    document.activeElement?.blur();
    const r = await api('/api/chat/ask', { text, ref: cur ? undefined : ref || undefined, consult: cur?.id });
    if (!r) { UI.chatDraft = text; UI.chatPending = false; renderChat(); }
  };
  // a new consultation appears in the state when its first answer arrives: follow it
  if (!cur && UI.chatPending && !busy) {
    const fresh = open.find((c) => !(UI.chatKnown || new Set()).has(c.id));
    if (fresh) { UI.chatConsult = fresh.id; UI.chatPending = false; return renderChat(); }
  }
  setKids(pane,
    h('div', { class: 'chat-head' }, h('div', { class: 'row' }, h('h3', { class: 'grow' }, 'Questions for Claude'),
      h('button', { class: 'btn sm ghost', title: 'Hide', onclick: () => { UI.chatOpen = false; store.set('chatOpen', '0'); render(); } }, '×')),
    h('div', { class: 'muted small' }, 'Answered on demand from the project record; only a summary is kept when you close it.'),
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

function chatMessages() {
  const cur = (D().consultations || []).find((c) => c.id === UI.chatConsult);
  if (!cur) return h('div', { class: 'chat-msgs empty-msgs' }, h('div', { class: 'muted small' }, 'Use the Ask buttons next to requirements, decisions, agents and blocks to ask about them.'));
  return h('div', { class: 'chat-msgs' }, cur.turns.map((t) => [h('div', { class: 'msg user' }, t.q), h('div', { class: 'msg claude' }, md(t.a))]),
    h('div', { class: 'summary-box' }, h('div', { class: 'muted small' }, 'Summary that will be kept'), cur.summary || '–',
      h('div', { class: 'muted small' }, `${tok(totalTok(cur.usage))} tokens so far`)));
}

function closeConsult(cur) {
  const sum = h('textarea', { class: 'input', rows: 3, value: cur.summary || '' });
  modal('Keep this summary?', [h('p', { class: 'muted' }, 'The conversation is discarded; this summary stays in the record, linked to what it was about.'), sum],
    (close) => [h('button', { class: 'btn primary', onclick: async () => {
      const r = await api('/api/chat/close', { consult: cur.id, summary: sum.value }, (x) => `${x.note} recorded`);
      if (r) { UI.chatConsult = null; UI.chatRef = null; close(); } } }, 'Keep it')]);
}
