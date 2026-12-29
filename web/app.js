'use strict';
const $ = s => document.querySelector(s), main = $('#main'), view = $('#view'), pane = $('#scroll'), MODES = ['solo', 'review', 'compare', 'discuss', 'parallel', 'custom'];
// What the page remembers: display settings, drafts and choices for a task. The hub keeps it in local/, so a new port or browser changes nothing.
// The browser has a copy, which lets the page start in the right colors and holds what the hub hasn't got yet.
const kept = {}, cache = {
  get: k => { try { return localStorage.getItem('hub-' + k) ?? kept[k] ?? null; } catch { return kept[k] ?? null; } },
  set: (k, v) => { kept[k] = v; try { localStorage.setItem('hub-' + k, v); } catch { /* private window: it lasts until the page closes */ } },
  drop: k => { delete kept[k]; try { localStorage.removeItem('hub-' + k); } catch { /* nothing was saved */ } },
  names: () => { let own = []; try { own = Object.keys(localStorage).filter(k => k.startsWith('hub-')).map(k => k.slice(4)); } catch { /* nothing was saved */ } return [...new Set([...Object.keys(kept), ...own])]; } };
const HERE = ['key', 'unsent', 'joined']; // Only for this browser. unsent: names the hub hasn't got yet
const unsent = () => { try { return JSON.parse(cache.get('unsent')) || []; } catch { return []; } };
const memory = { get: cache.get,
  set: (k, v) => { if (cache.get(k) === v) return; cache.set(k, v); if (HERE.includes(k)) return; cache.set('unsent', JSON.stringify([...new Set([...unsent(), k])])); sendSoon(); },
  forget: id => { for (const k of cache.names()) if (k.includes(id)) cache.drop(k); cache.set('unsent', JSON.stringify(unsent().filter(k => !k.includes(id)))); } };
let sendTimer = 0, handing = false;
const sendSoon = () => { sendTimer ||= setTimeout(sendSaved, 1000); };
function parcel() { // Not everything at once, because a request has a size limit.
  const set = {}; let size = 0;
  for (const k of unsent()) { const v = cache.get(k) ?? ''; if (size && size + v.length > 100000 || Object.keys(set).length === 200) break; set[k] = v; size += v.length; }
  return set;
}
async function sendSaved() {
  clearTimeout(sendTimer); sendTimer = 0;
  if (handing) return sendSoon();
  const set = parcel(); if (!Object.keys(set).length || !cache.get('key')) return;
  handing = true;
  try { await api('page', { set }); } catch { return; } finally { handing = false; } // tick() tries again.
  cache.set('unsent', JSON.stringify(unsent().filter(k => !(k in set) || (cache.get(k) ?? '') !== set[k])));
  if (unsent().length) sendSoon();
}
// What a page that closes still has to say. The browser stops ordinary requests then.
const lastWord = (path, body) => fetch('/api/' + path, { method: 'POST', keepalive: true, headers: { 'X-AI-Hub': cache.get('key'), 'Content-Type': 'application/json' }, body: JSON.stringify(body) }).catch(() => {});
addEventListener('pagehide', () => {
  if (!cache.get('key')) return;
  const set = parcel(); if (Object.keys(set).length) lastWord('page', { set });
  if (looks) lastWord('looking', { page: pageId, n: ++looks, now: false, went }); // A task that ends now may show its pop-up.
});
let recalled = false;
async function recall() {
  let rows; try { rows = (await api('page')).saved; } catch { return; } // tick() explains it.
  if (!rows) return;
  recalled = true;
  const mine = new Set(unsent()), joined = cache.get('joined') === '1';
  // The first time, this browser hands over what it has. After that the hub decides, and what it no longer has is gone here too.
  for (const k of cache.names()) if (!HERE.includes(k) && !(k in rows) && !mine.has(k)) { if (joined) cache.drop(k); else mine.add(k); }
  for (const [k, v] of Object.entries(rows)) if (!mine.has(k)) cache.set(k, v);
  cache.set('unsent', JSON.stringify([...mine])); cache.set('joined', '1'); if (mine.size) sendSoon();
  lang = pickLang(); T = TEXT[lang]; words(); clock(); pickRange();
  const theme = memory.get('theme') || commonTheme(); if (theme !== document.documentElement.dataset.theme) turnTheme(theme);
  document.body.classList.toggle('collapsed', memory.get('side') === 'off');
}
// The computer's language if the page has it, otherwise English. A choice in the menu wins.
const systemLang = () => { const l = (navigator.language || '').slice(0, 2).toLowerCase(); return TEXT[l] ? l : 'en'; };
const pickLang = () => TEXT[memory.get('lang')] ? memory.get('lang') : systemLang();
let lang = pickLang(), T = TEXT[lang];
let state = null, tasks = [], shown = '', timer = 0;
let open = null; // The task on screen, if any

// Text always goes in as text, never as HTML, so an answer can't run code in this page.
function el(tag, props = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith('on')) node[k] = v; else if (k === 'class') node.className = v; else if (k === 'value' || k === 'checked' || k === 'disabled' || k === 'htmlFor') node[k] = v; else node.setAttribute(k, v === true ? '' : v);
  }
  node.append(...kids.flat(Infinity).filter(k => k !== null && k !== undefined && k !== false));
  return node;
}
// Keep only the latest response of each kind in this window. Never put conversations in browser storage.
const polls = new Map();
async function api(path, body) {
  let r;
  const headers = { 'X-AI-Hub': memory.get('key') || '', 'Content-Type': 'application/json' };
  const kind = path.replace(/^tasks\/[0-9a-f]{12}/, 'task'), last = !body && polls.get(kind);
  if (last && last.path === path) headers['If-None-Match'] = last.tag;
  try { r = await fetch('/api/' + path, { method: body ? 'POST' : 'GET', headers, body: body && JSON.stringify(body) }); } catch { throw Error(T.offline); }
  if (r.status === 304 && last?.path === path) return last.data;
  const data = await r.json();
  if (!r.ok) throw Object.assign(Error(say(data.error) || 'HTTP ' + r.status), { status: r.status, folderCheck:data.folderCheck });
  const tag = r.headers?.get('ETag');
  if (tag && !body) polls.set(kind, { path, tag, data });
  if (body && path.endsWith('/purge')) polls.clear();
  return data;
}
let hide;
const toast = t => { const n = $('#toast'); n.textContent = t; clearTimeout(hide);
  if (n.matches?.(':popover-open')) n.hidePopover(); n.showPopover?.(); // The top layer, so that an open dialog does not cover it
  n.classList.add('on'); hide = setTimeout(() => { n.classList.remove('on'); hide = setTimeout(() => n.hidePopover?.(), 250); }, 5000); };
const act = fn => async e => { const b = e?.currentTarget; if (b) b.disabled = true; try { await fn(e); } catch (x) { reportProblem(x); } finally { if (b) b.disabled = false; } };
const copy = text => act(async () => { await navigator.clipboard.writeText(text); toast(T.copied); });
const member = id => state.members.find(m => m.id === id) || { id, name: id, models: [] };
const statusName = s => s === 'failed' ? T.taskFailed : T[s]; // T.failed is about a connection test.
const asks = t => t.status === 'running' && !!(t.pending ? t.pending.length : t.waiting); // Running, but only until it needs your answer
const ready = () => state.members.filter(m => m.connected);
const initials = n => { const w = (n.trim() || '?').split(/\s+/), one = [...w[0]]; return /[^\x00-\x7f]/.test(one[0]) ? one[0] : w[1] ? (one[0] + w[1][0]).toUpperCase() : one[0].toUpperCase() + (one[1] || ''); };
const face = m => { const n = el('span', { class: 'face', 'aria-hidden': 'true' }, initials(m.name)); if (m.color) n.style.setProperty('--c', m.color); return n; };
const when = t => { const d = new Date(typeof t === 'number' ? t * 1000 : t), same = d.toDateString() === new Date().toDateString(); return d.toLocaleString(LOCALE[lang], memory.get('zone')?{timeZone:memory.get('zone'),month:'short',day:'numeric',hour:'numeric',minute:'2-digit'}:same ? { hour: 'numeric', minute: '2-digit' } : { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }); };

// A small, safe subset of Markdown
function inline(text) {
  return text.split(/(`[^`\n]+`|\*\*[^*\n]+\*\*|(?<![*\w])\*[^*\s](?:[^*\n]*[^*\s])?\*(?![*\w])|\[[^[\]\n]+\]\(https?:\/\/[^\s()]+(?:\([^\s()]*\)[^\s()]*)*\)|https?:\/\/[^\s<>"'`\u3000-\u303f\uff00-\uffef]+)/).flatMap(p => {
    if (/^`[^`]+`$/.test(p)) return el('code', {}, p.slice(1, -1));
    if (/^\*\*[^*]+\*\*$/.test(p)) return el('strong', {}, inline(p.slice(2, -2)));
    if (/^\*[^*]+\*$/.test(p)) return el('em', {}, inline(p.slice(1, -1)));
    const named = /^\[([^\]]+)\]\((https?:.+)\)$/.exec(p);
    if (named) return webLink(named[2], named[1]);
    if (!/^https?:/.test(p)) return p;
    const end = /[.,;:!?]*$/.exec(p)[0].length + (/\)[.,;:!?]*$/.test(p) && !p.includes('(') ? 1 : 0), url = end ? p.slice(0, -end) : p;
    return [webLink(url, url), end ? p.slice(-end) : ''];
  });
}
// Opens only after a click, and a link with its own words also says which site it leads to.
function webLink(url, text) {
  let host; try { host = new URL(url).host; } catch { return text === url ? url : `[${text}](${url})`; }
  const link = el('a', { href: url, target: '_blank', rel: 'noopener noreferrer', title: url }, text);
  return text === url || text === host ? link : el('span', {}, link, el('small', { class: 'host' }, ` (${host})`));
}
const listItem = /^(\s*)([-*•]|\d+[.)])\s+/, depthOf = s => s.replaceAll('\t', '    ').length;
// One list with the lists inside it. Returns it and the first line after it.
function listView(lines, i, level = 0) {
  const [, space, mark] = listItem.exec(lines[i]), depth = depthOf(space), first = parseInt(mark), list = el(first >= 0 ? 'ol' : 'ul', first > 1 ? { start: first } : {});
  let last;
  while (i < lines.length) {
    let j = i; while (j < lines.length && !lines[j].trim()) j++;
    const next = listItem.exec(lines[j] || '');
    if (!next) { // A line that belongs to the item above
      if (j > i || depthOf(/^\s*/.exec(lines[i])[0]) <= depth || /^\s*(```|~~~|>|\|)/.test(lines[i])) break;
      last.append(el('br'), ...inline(lines[i++].trim())); continue;
    }
    const deep = depthOf(next[1]);
    if (last && deep > depth + 1 && level < 20) { const [inner, end] = listView(lines, j, level + 1); last.append(inner); i = end; continue; }
    if (deep < depth || parseInt(next[2]) >= 0 !== first >= 0) break;
    list.append(last = el('li', {}, listText(lines[j].replace(listItem, '')))); i = j + 1;
  }
  return [list, i];
}
function markdown(text) {
  const box = el('div', { class: 'md' }), lines = text.split('\n');
  for (let i = 0; i < lines.length;) {
    const line = lines[i], fence = line.match(/^(\s*)(```+|~~~+)/), item = listItem;
    if (fence) { const code = []; i++; while (i < lines.length && !lines[i].trim().startsWith(fence[2])) code.push(lines[i].startsWith(fence[1]) ? lines[i++].slice(fence[1].length) : lines[i++]); i++; box.append(el('pre', { tabindex: '0' }, el('code', {}, code.join('\n')))); }
    else if (tableStart(lines,i)) { const [table,end]=tableView(lines,i);box.append(table);i=end; }
    else if (/^ {0,3}([-*_])(?:\s*\1){2,}\s*$/.test(line)) {box.append(el('hr'));i++;}
    else if (/^\s*>/.test(line)) { const said = []; while (i < lines.length && /^\s*>/.test(lines[i])) said.push(lines[i++].replace(/^\s*>\s?/, '')); box.append(el('blockquote', {}, said.flatMap((l, n) => n ? [el('br'), ...inline(l)] : inline(l)))); }
    else if (/^#{1,6}\s/.test(line)) { box.append(el('h3', {}, inline(line.replace(/^#+\s+/, '')))); i++; }
    else if (item.test(line)) { const [list, end] = listView(lines, i); box.append(list); i = end; }
    else if (!line.trim()) i++;
    else { const p = []; do p.push(lines[i++]); while (i < lines.length && lines[i].trim() && !/^\s*(```|~~~|#{1,6}\s)/.test(lines[i]) && !item.test(lines[i]) && !tableStart(lines,i) && !/^\s*(>|---|___|\*\*\*)/.test(lines[i])); box.append(el('p', {}, p.flatMap((l, n) => n ? [el('br'), ...inline(l)] : inline(l)))); }
  }
  return box;
}

// Icons, drawn for this page
const ICONS = {
  globe: 'M12 3a9 9 0 1 0 0 18a9 9 0 0 0 0-18M3 12h18M12 3c-5 5-5 13 0 18c5-5 5-13 0-18',
  gear:'M10.2 2h3.6l.5 2.4 1.5.7 2.1-1.3 2.3 2.3-1.3 2.1.7 1.5 2.4.5v3.6l-2.4.5-.7 1.5 1.3 2.1-2.3 2.3-2.1-1.3-1.5.7-.5 2.4h-3.6l-.5-2.4-1.5-.7-2.1 1.3-2.3-2.3 1.3-2.1-.7-1.5-2.4-.5v-3.6l2.4-.5.7-1.5-1.3-2.1 2.3-2.3 2.1 1.3 1.5-.7Z M15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0Z',
  queue:'M4 4v10a3 3 0 0 0 3 3h12m-3-3 3 3-3 3M9 6h10M9 10h6',
  guide:'M4 5v6a3 3 0 0 0 3 3h13m-4-4 4 4-4 4',
  bin:'M4 6h16M9 6V3h6v3M6 6l1 14h10l1-14M10 10v6m4-6v6',
  fork:'M3 12h5c5 0 4-7 9-7h4m-4-4 4 4-4 4M8 12c5 0 4 7 9 7h4m-4-4 4 4-4 4',
  star:'m12 3 2.8 5.8 6.4.9-4.6 4.5 1.1 6.4-5.7-3-5.7 3 1.1-6.4-4.6-4.5 6.4-.9Z',
  pin:'m9 3 12 0-3 3v6l3 3H9l3-3V6Z M15 15v6',
  chevron:'m9 5 7 7-7 7',
  plus: 'M12 5v14M5 12h14', panel: 'M6 4.500h12a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-11a2 2 0 0 1 2-2ZM9.500 4.500v15', clock: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M12 7v5l3 2', sliders: 'M4 7h8M17 7h3M4 17h3M12 17h8M17 7a2.500 2.500 0 1 1-5 0 2.500 2.500 0 0 1 5 0M12 17a2.500 2.500 0 1 1-5 0 2.500 2.500 0 0 1 5 0', search: 'M16 16l4.500 4.500M18 10.500a7.500 7.500 0 1 1-15 0 7.500 7.500 0 0 1 15 0', chat: 'M3.500 4.500h12v9.500h-7l-5 3.500ZM19 9h1.500v11l-4.500-3h-5', folder: 'M3 18V6.500A1.500 1.500 0 0 1 4.500 5H9l2 2.500h8.500A1.500 1.500 0 0 1 21 9v9a1.500 1.500 0 0 1-1.500 1.500h-15A1.500 1.500 0 0 1 3 18ZM3 10h18', bell: 'M6 16v-5a6 6 0 0 1 12 0v5l1.500 2h-15ZM10 21h4', help: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M9.500 9.700a2.500 2.500 0 1 1 3.700 2.200c-.8.400-1.200.9-1.200 1.800M12 16.800v.1', send: 'M12 19.500V5M5.500 11.500 12 5l6.500 6.500', stop: 'M7.500 7.500h9v9h-9Z', x: 'M6 6l12 12M18 6 6 18', list: 'M9 6h11M9 12h11M9 18h11M4.500 6h.1M4.500 12h.1M4.500 18h.1', relay: 'M4 8h13M13.500 4.500 17 8l-3.500 3.500M20 16H7M10.500 12.500 7 16l3.500 3.500', brain: 'M12 5.500a3 3 0 0 0-5.500 1.200A3.200 3.200 0 0 0 5 12.500 3.200 3.200 0 0 0 7.500 18 2.700 2.700 0 0 0 12 18.500Zm0 0a3 3 0 0 1 5.500 1.200A3.200 3.200 0 0 1 19 12.500 3.200 3.200 0 0 1 16.500 18 2.700 2.700 0 0 1 12 18.500', trend: 'M4 5v14h16M7.500 14.500l3.500-4 3 2.500 4.500-6', sync: 'M19.500 9A8 8 0 0 0 5.500 7L4 8.500M4 4.500v4h4M4.500 15a8 8 0 0 0 14 2l1.500-1.500M20 19.500v-4h-4', key: 'M14.500 14a4.500 4.500 0 1 0-4.200-3L4 17.300V20h3v-2h2v-2h2l1.200-1.300a4.500 4.500 0 0 0 2.300-.7ZM16 8.200v.1' };
const icon = name => { const n = shape('svg', { viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.7, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' }); n.append(shape('path', { d: ICONS[name] })); return n; };

// Connections and the lock screen
async function testCodex(m,edit) {
  const label=[m.name,m.models[0],edit?T.checkEdit:T.readOnly].join(' · ');
  if(!await confirmation(T.checkCodex,[label],T.routeCost,false))return;
  const result=(await api('check',{member:m.id,edit,codex:true}))[m.id];
  await reload();
  toast(result.passed?T.checkOk(m.name):say(result.message));
}
const checkButton = (m, edit) => el('button', { onclick: act(async e => { const b = e.currentTarget, old = b.textContent; b.textContent = T.checking; try { if(m.route?.active && m.route.direct)return await testCodex(m,edit); const r = (await api('check', { member: m.id, edit }))[m.id]; toast(r.passed ? T.checkOk(m.name) : say(r.message)); } finally { b.textContent = old; } await load(); draw(true); }) }, edit ? T.checkEdit : T.check);
const memberRow = m => el('div', { class: 'member' }, face(m),
  el('div', {}, el('b', {}, m.name), ' ', el('small', {}, m.route?.active ? T.apiCodex : m.kind === 'api' ? T.api : T.cli),
    el('div', { class: 'row' }, el('span', { class: 'tag ' + (m.connected ? 'ok' : m.error ? 'bad' : m.changed ? 'warn' : '') }, m.disabled ? T.pausedMember : m.connected ? T.connected : m.error ? T.failed : m.changed ? T.changed : T.locked), m.connected && el('span', { class: 'tag' }, m.can_edit ? T.canEdit : T.readOnly)),
    m.error && el('p', { class: 'error' }, say(m.error))),
  el('div', { class: 'row' }, toggleMember(m), !m.connected && !m.disabled && checkButton(m, false), m.connected && !m.disabled && m.edit_set_up && !m.can_edit && checkButton(m, true)));
const problems = () => state.problems.length ? el('section', { class: 'card' }, el('h2', {}, T.problems), state.problems.map(p => el('p', { class: 'error' }, p))) : null;
const people = () => el('section', { class: 'card' }, state.members.length ? state.members.map(memberRow) : el('p', { class: 'small' }, T.nothing));
function locked() {
  const prompt = T.prompt(state.folder);
  return el('div', { class: 'page' }, el('h1', {}, T.lockedTitle), el('p', { class: 'lead' }, T.lockedText),
    el('ol', { class: 'steps' }, el('li', {}, el('div', {}, T.step1)), el('li', {}, el('div', {}, T.step2, el('div', { class: 'copybox' }, el('code', {}, prompt), el('button', { class: 'primary', onclick: copy(prompt) }, T.copy)))), el('li', {}, el('div', {}, T.step3))),
    problems(), state.members.length > 0 && el('h2', {}, T.found), state.members.length > 0 && people(), state.members.length > 0 && el('p', { class: 'small' }, T.checkNote));
}
// One way to send notices: a switch, a test and, while it is on, what it tells about and what went wrong the last time.
let popupTested = false;
function noticeRow(c, path, who, label, titleLabel) {
  const set = change => act(async e => { const id = e?.currentTarget?.id; try { await api(path === 'popup' ? path : path + '/set', { ...who, ...change }); } finally {
    await load(); const now = document.activeElement?.id || id; // Turning a box off for the request takes its focus away. The user may have moved on.
    await draw(true); if (now) document.getElementById(now)?.focus({ preventScroll: true }); } });
  const box = (name, checked, text, change, extra) => el('label', { class: 'check' }, el('input', { type: 'checkbox', id: `${path}-${c.name || ''}-${name}`, checked, ...extra, onchange: e => set(change(e.target.checked))(e) }), text);
  const test = act(async () => { const r = await api(path + '/test', who); if (path === 'popup') popupTested = true; await load(); await draw(true); toast(r.sent ? path === 'popup' ? T.popupSent : T.sent : say(r.error)); });
  return [el('div', { class: 'row top' }, box('on', c.on, el('b', {}, label), on => ({ on }), { role: 'switch' }), el('button', { onclick: test }, T.sendTest)),
    c.on && el('div', { class: 'row kinds' }, Object.entries(T.noticeKinds).map(([k, text]) => box(k, c.events.includes(k), text, on => ({ events: { [k]: on } })))),
    c.on && c.titles !== false && box('title', c.title, titleLabel, title => ({ title })),
    c.on && (c.error || c.last?.error) && el('p', { class: 'error' }, say(c.error || c.last.error))].filter(Boolean);
}
// The browser with the user's sign-ins. It stays off until the user turns it on here.
function browserCard() {
  const b = state.browser, change = action => act(async () => { try { await api('browser', { action }); } finally { await load(); await draw(true); } });
  if (b.missing.length) return el('section', { class: 'card notices' }, el('p', { class: 'small' }, T.browserText), el('p', { class: 'small' }, T.browserMissing(b.missing.map(x => T.browserParts[x]).join(T.comma))),
    el('div', { class: 'copybox' }, el('code', {}, T.browserPrompt(state.folder)), el('button', { onclick: copy(T.browserPrompt(state.folder)) }, T.copy)));
  return el('section', { class: 'card notices' }, el('label', { class: 'check' }, el('input', { type: 'checkbox', id: 'browserOn', role: 'switch', checked: b.on, onchange: e => change(e.target.checked ? 'on' : 'off')(e) }), el('b', {}, T.browserOn)),
    el('p', { class: 'small' }, T.browserText), b.on && el('p', { class: 'small' }, T.browserRisk),
    el('div', { class: 'row kinds' }, b.on && chipBtn(T.browserOpen, () => api('browser', { action: 'open' })),
      chipBtn(T.browserClear, async () => { if (!confirm(T.browserClearAsk)) return; await api('browser', { action: 'clear' }); toast(T.browserCleared); })));
}
function connections() {
  if (!state.unlocked) return locked();
  return el('div', { class: 'page' }, problems(), people(), state.members.some(m => !m.connected) && el('p', { class: 'small' }, T.checkNote), 
    state.popup && el('h2', {}, T.popups), state.popup && el('section', { class: 'card notices' }, state.popup.problem ? el('p', { class: 'small' }, say(state.popup.problem)) : [
      ...noticeRow(state.popup, 'popup', {}, T.popupOn, T.popupTitle), el('p', { class: 'small' }, T.popupNote), (state.popup.on || popupTested) && el('p', { class: 'small' }, T.popupHelp[state.popup.system])]),
    el('h2', {}, T.chatApps), el('section', { class: 'card notices' }, state.channels.map(c => el('div', { class: 'notices' }, noticeRow(c, 'notify', { name: c.name }, c.name, T.chatTitle))), el('p', { class: 'small' }, state.channels.length ? T.chatMore : T.noNotices)),
    state.browser && el('h2', {}, T.browser), state.browser && browserCard(),
    el('h2', {}, T.look), el('section', { class: 'card' }, followTheme()));
}

// The setup of each conversation: who takes part and how. '' is the new one.
const forms = {}, drafts = {};
const blank = (...members) => ({ mode: 'solo', members, models: {}, efforts: {}, folder: memory.get('defaultFolder') || '', edit: false, rounds: 0, summary: '', milestones: false, steps: [] });
const editors = f => f.mode === 'parallel' ? f.members.slice(1) : f.members.slice(0, 1); // Who may change files if the user allows it
const key = () => open?.id || '';
const form = () => forms[key()] ||= open ? { ...open.setup, browser: undefined, baseEdit: !!open.setup.edit, members: [...open.setup.members], models: { ...open.setup.models }, efforts: { ...open.setup.efforts }, steps: (open.setup.steps || []).map(s => ({ ...s })), allow: memory.get('access-' + open.id) ? memory.get('access-' + open.id) === '1' : open.setup.mode !== 'custom' && !!open.setup.edit, editFolder: open.setup.folder } : blank();
const several = f => f.mode === 'compare' || f.mode === 'discuss';
const rounds = f => f.mode === 'review' && !f.milestones ? Math.min(3, f.rounds || 3) : f.rounds || (f.milestones ? 5 : 1), seats = { compare: 6, discuss: 6, parallel: 4 };
// The shared browser is given for one message. In the other ways of working several assistants work at once, and there is only one browser.
const browsable = f => !!state.browser?.on && state.browser.modes.includes(f.mode) && !(f.mode === 'discuss' && f.anonymous) && everyone(f).some(id => member(id).browser);
const short = f => f.mode === 'custom' ? !f.steps.length : f.mode !== 'solo' && f.members.length < 2;
const draftFirst = f => f.mode === 'review' && !f.milestones && !!f.draft_only;
const steps = f => ({ solo: 1, review: draftFirst(f) ? 1 : f.milestones ? rounds(f) * 4 + 2 : rounds(f) * 2, compare: f.members.filter(n=>!f.dropped?.includes(n)).length + !!f.summary, discuss: f.members.length * rounds(f) + !!f.summary, parallel: 1 + f.members.length * (f.milestones ? rounds(f) : 1), custom: f.steps.length })[f.mode];
const stepLabel = f => T.steps(steps(f), f.mode === 'review' && !draftFirst(f) || f.mode === 'parallel' && f.milestones || f.mode === 'discuss' && f.early);
const writer = f => several(f) && f.summary && !f.members.includes(f.summary) ? [f.summary] : []; // Writes the conclusion without taking part.
const everyone = f => f.mode === 'custom' ? [...new Set(f.steps.map(s => s.who))] : [...f.members, ...writer(f)];
const recipients = f => draftFirst(f) ? f.members.slice(0, 1) : everyone(f).filter(id => !(f.mode === 'compare' && f.dropped?.includes(id)));
const names = f => [...recipients(f).filter(id => !writer(f).includes(id)).map(id => member(id).name), ...writer(f).map(id => `${member(id).name} (${T.summaryRole})`)].join(T.comma);
const gone = f => everyone(f).filter(id => !member(id).connected && !(f.mode==="compare" && f.dropped?.includes(id)));
const noFolder = f => f.mode === 'custom' && f.steps.some(s => s.edit) && !f.folder.trim();
const blocked = f => (f.mode === 'compare' && !f.members.some(id => !f.dropped?.includes(id))) || (f.mode === 'custom' ? !stepsReady(f) || noFolder(f) : !f.members.length) || short(f) || gone(f).length > 0;
// Picks people only for a new form or a new way of working. Someone who drops out later is never replaced silently.
function fill(f) {
  const all = ready().map(m => m.id), add = n => { for (const id of all) if (f.members.length < n && !f.members.includes(id)) f.members.push(id); };
  if (f.mode === 'custom') { if (!f.steps.length) f.steps = sampleSteps(T.samples[0][1]); return; }
  f.members = f.members.filter(id => all.includes(id));
  if (f.mode === 'solo') { add(1); f.members.length = 1; }
  else if (f.mode === 'review') { add(2); f.members = f.members.slice(0, 2); }
  else if (f.members.length < 2) add(3); else f.members.length = Math.min(f.members.length, seats[f.mode]);
}
function settle(f) {
  if (!f.members.length || !open && f.mode !== 'solo' && f.members.length < 2 && !gone(f).length) fill(f); // Someone may have connected since.
  for (const id in f.models) if (member(id).connected && !offer(id).choices.some(c => c.id === f.models[id])) { delete f.models[id]; delete f.efforts[id]; }
  // The choice (allow) stays with the conversation. What applies now (edit) also depends on the way of working and on who does the work.
  f.edit = !!f.allow && !several(f) && f.mode !== 'custom' && (f.mode !== 'parallel' || !!f.folder.trim()) && editors(f).length > 0 && editors(f).every(id => member(id).can_edit);
  f.workspace = f.edit && !f.folder.trim();
}
function put(i, id) { const f = form(), j = f.members.indexOf(id); if (j >= 0) f.members[j] = f.members[i]; f.members[i] = id; f.tuned = id; refresh(); }
function choose(id) { // A seat was clicked.
  const f = form(), i = f.members.indexOf(id);
  if (f.mode === 'custom') return;
  if (!several(f) && f.mode !== 'parallel') return put(0, id);
  if (i < 0 && f.members.length < seats[f.mode]) f.members.push(id); else if (i >= 0 && (f.members.length > 2 || !member(id).connected)) { f.members.splice(i, 1); if (f.summary === id) f.summary = ''; }
  refresh();
}
// In a discussion the order of the names is the order of speaking. Drag a name, or press Shift with an arrow key.
function moveMember(id, to) {
  const f = form(), from = f.members.indexOf(id);
  if (from < 0 || to < 0 || to >= f.members.length || to === from) return false;
  f.members.splice(to, 0, ...f.members.splice(from, 1));
  return true;
}
let dragging = false;
function dragMember(e, id) {
  const chip = e.currentTarget, box = chip.parentElement, where0 = key();
  if (e.button || dragging || e.target.closest('.leaveMember')) return;
  const others = [...box.querySelectorAll('.recipient')].filter(c => c !== chip), start = chip.getBoundingClientRect();
  // offsetLeft and offsetTop ignore the movement on screen, so names that are still sliding don't confuse the count.
  const left = start.left - chip.offsetLeft, top = start.top - chip.offsetTop, dx = e.clientX - start.left, dy = e.clientY - start.top, first = [...box.children].indexOf(chip);
  let to = first, moved = false;
  const move = ev => {
    if (ev.pointerId !== e.pointerId) return;
    if (!moved) {
      if (Math.hypot(ev.clientX - e.clientX, ev.clientY - e.clientY) < 6) return;
      moved = dragging = true; chip.setPointerCapture(e.pointerId); chip.classList.add('dragging'); box.classList.add('sorting');
    }
    const x = ev.clientX - left, y = ev.clientY - top;
    const at = others.filter(c => c.offsetTop + c.offsetHeight < y || c.offsetTop <= y && c.offsetLeft + c.offsetWidth / 2 < x).length;
    if (at !== to) {
      const before = others.map(c => [c.offsetLeft, c.offsetTop]);
      if (at < others.length) others[at].before(chip); else others.at(-1).after(chip);
      to = at;
      if (!still()) others.forEach((c, i) => { const [a, b] = before[i]; if (a !== c.offsetLeft || b !== c.offsetTop) c.animate([{ transform: `translate(${a - c.offsetLeft}px,${b - c.offsetTop}px)` }, { transform: 'none' }], { duration: 160, easing: 'ease-out' }); });
    }
    chip.style.transform = `translate(${x - dx - chip.offsetLeft}px,${y - dy - chip.offsetTop}px)`;
  };
  const end = ev => {
    if (ev.pointerId !== undefined && ev.pointerId !== e.pointerId || ev.type === 'keydown' && ev.key !== 'Escape') return;
    for (const n of ['pointermove', 'pointerup', 'pointercancel']) removeEventListener(n, move), removeEventListener(n, end);
    removeEventListener('keydown', end, true);
    if (!moved) return;
    if (ev.type === 'keydown') { ev.preventDefault(); ev.stopPropagation(); }
    dragging = false; dockSign = ''; // The names are drawn again in the order that counts.
    const swallow = c => { c.stopPropagation(); c.preventDefault(); }; // Letting go isn't a click on the name.
    addEventListener('click', swallow, true); setTimeout(() => removeEventListener('click', swallow, true));
    if (ev.type === 'pointerup' && key() === where0) moveMember(id, to);
    refresh();
  };
  addEventListener('pointermove', move); addEventListener('pointerup', end); addEventListener('pointercancel', end); addEventListener('keydown', end, true);
}
function stepMember(e, id) {
  const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
  if (!by || !e.shiftKey || e.ctrlKey || e.altKey || e.metaKey) return;
  e.preventDefault();
  if (moveMember(id, form().members.indexOf(id) + by)) { refresh(); $('#tune-' + id)?.focus(); }
}
// Keep unsent choices with their own mode and conversation.
const modeChoices = {};
function setMode(m) {
  const f = form();
  if (f.mode === m) return;
  const saved = modeChoices[key()] ||= {};
  const { members, tuned, rounds, summary, milestones, anonymous, early, draft_only } = f;
  saved[f.mode] = { members:[...members], tuned, rounds, summary, milestones, anonymous, early, draft_only };
  if (f.mode === 'custom') saved.custom.steps = f.steps.map(s => ({...s}));
  const fresh = { members:members.filter(id => !f.dropped?.includes(id)), rounds:0, summary:'', milestones:m === 'review', anonymous:false, early:false, draft_only:false };
  Object.assign(f, saved[m] || fresh, { mode:m });
  if (m === 'custom' && f.editFolder && f.editFolder !== f.folder.trim()) for (const s of f.steps || []) s.edit = false; // Its steps were allowed in another folder.
  f.dropped = m === 'compare' && open?.setup.mode === 'compare' ? [...(open.setup.dropped || [])] : [];
  if (f.dropped.includes(f.summary)) f.summary = '';
  optionsOpen = false;
  if (!saved[m]) fill(f);
  refresh();
}

// The first page. It stays in place, so a change moves the seats instead of drawing them again.
let board = null;
function welcome() {
  const seats = table(ready(), { you: T.you, join: T.join, leave: T.leave, lead: T.lead }, choose), heading = el('h1', { id: 'heading' }), sub = el('p', { id: 'sub' });
  const modes = el('div', { id: 'ideas', role: 'group', 'aria-label': T.way }, MODES.map(m => el('button', { type: 'button', 'data-mode': m, onclick: () => setMode(m) }, T[m])), el('span', { class: 'slide', 'aria-hidden': 'true' }));
  new ResizeObserver(() => moveSlide(modes)).observe(modes);
  board = { seats, heading, sub, modes };
  return el('div', { id: 'welcome' }, seats.box, heading, sub, modes);
}
function drawBoard() {
  const f = form(), few = short(f), [a, b] = f.members.map(id => member(id).name);
  board.seats.box.classList.toggle('empty', few); if (!few) board.seats.set({ mode: draftFirst(f) ? 'solo' : f.mode, names: recipients(f).filter(id => !writer(f).includes(id)), rounds: rounds(f) });
  board.heading.textContent = few ? T[f.mode] : { solo: T.chatWith(a), review: draftFirst(f) ? T.chatWith(a) : T.reviewHead(a, b), compare: T.compare, discuss: T.discussHead, parallel: T.parallel, custom: T.custom }[f.mode];
  board.sub.textContent = few ? T.needTwo : f.mode === 'solo' || draftFirst(f) ? T.onlyTo(a) : f.mode === 'review' && f.milestones ? T.reviewSteps(rounds(f)) : T[f.mode + 'Hint'];
  for (const b of board.modes.querySelectorAll('button')) b.setAttribute('aria-pressed', String(b.dataset.mode === f.mode));
  moveSlide(board.modes);
}

// The message box, the same on the first page and in a task
let dockSign = '', optionsOpen = false;
const options = (list, value) => list.map(([v, t]) => el('option', { value: v, selected: String(v) === String(value) }, t));
// Model discovery shares one server slot. Switching members never applies a late result to a different one.
const loadingModels = new Set();
let modelQueue = Promise.resolve();
function tune(id, retry = false) {
  form().tuned = id;
  requestModels(id, retry);
  refresh();
}
function requestModels(id, retry = false) {
  const c = offer(id);
  if (c.can_ask && !loadingModels.has(id) && (retry || !c.asked && c.choices.length < 2)) {
    loadingModels.add(id);
    modelQueue = modelQueue.then(async () => {
      try {
        const result = await api('models/refresh', { member: id });
        if (result[id]?.error) toast(member(id).name + ' · ' + say(result[id].error));
      } catch (error) {
        reportProblem(error);
      } finally {
        loadingModels.delete(id);
        await tick();
      }
    });
  }
  return modelQueue;
}
function dockModels(f, team, running) {
  if (!team.length) return [];
  const id = f.tuned;
  const owner = team.length > 1 && el('select', { id: 'tuned', title: member(id).name, disabled: running, 'aria-label': T.members + ' · ' + T.model,
    onchange: e => tune(e.target.value) }, options(team.map(who => [who, member(who).name]), id));
  return [owner, ...modelControls(id, pair(id, f.models[id], f.efforts[id]), (model, effort) => {
    f.models[id] = model; f.efforts[id] = effort; refresh();
  }, running, () => tune(id, true))].filter(Boolean);
}
function modelControls(id, now, change, running, fetchModels, prefix = '') {
  const c = offer(id), busy = loadingModels.has(id);
  const menus = modelMenus(id, now, change, running, prefix);
  if (c.choices.length === 1) {
    const only = c.choices[0];
    menus.unshift(el('select', { id: prefix + 'model-' + id, title: only.id ? only.name : T.ownModel, disabled: true, 'aria-label': T.model + ' · ' + member(id).name },
      options([[only.id, only.id ? only.name : T.ownModel]], only.id)));
  }
  const load = c.can_ask && !running && (busy || c.problem || c.choices.length < 2 && !c.asked) &&
    el('button', { type: 'button', class: 'chip soft', disabled: busy, title: member(id).name + ' · ' + T.fetchModels,
      onclick: fetchModels }, busy ? T.syncing : T.fetchModels);
  return [...menus, load].filter(Boolean);
}
function drawDock() {
  if (dragging) return; // A name is being moved. The names are drawn again when it is let go.
  const f = form(), all = ready(), running = open?.status === 'running', few = short(f), folder = f.folder.trim();
  const team = f.mode === 'custom' ? [] : everyone(f).filter(id => member(id).connected && !(f.mode === 'compare' && f.dropped?.includes(id)));
  if (!team.includes(f.tuned)) f.tuned = team[0];
  const sign = JSON.stringify([key(), f, all, running, !!open && asks(open), open?.queue, open?.messages?.at(-1)?.turn, optionsOpen, lang, loadingModels.has(f.tuned), state.browser]); if (sign === dockSign) return; dockSign = sign;
  const focus = document.activeElement?.id;
  const person = (i, role) => { const m = member(f.members[i]), solo = f.mode === 'solo', s = el('select', { id: 'person' + i, title: m.name, 'aria-label': solo ? T.members : role, disabled: running, onchange: e => put(i, e.target.value) }, options([...(m.connected ? [] : [[m.id, `${m.name} (${T.locked})`]]), ...all.map(x => [x.id, x.name])], m.id)); return el('span', { class: 'chip pick' }, face(m), !solo && el('small', {}, role), s); };
  const chip = id => {
    const m = member(id), active = id === f.tuned, canTune = team.includes(id), sortable = f.mode === 'discuss' && !running;
    const label = f.mode === 'compare' && f.dropped?.includes(id) ? m.name + ' · ' + T.dropped : m.connected ? m.name : m.name + ' (' + T.locked + ')';
    const title = m.name + ' · ' + T.model + ' · ' + modelName(id, pair(id, f.models[id], f.efforts[id])[0]) + (sortable ? '\n' + T.dragOrder : '');
    return el('span', { class: 'chip recipient' + (active ? ' selected' : '') + (sortable ? ' sortable' : ''), onpointerdown: sortable && (e => dragMember(e, id)), onkeydown: sortable && (e => stepMember(e, id)) },
      el('button', { id: 'tune-' + id, type: 'button', class: 'tuneMember', disabled: running || !canTune,
        'aria-pressed': String(active), 'aria-controls': 'models', title: canTune ? title : label, onclick: () => tune(id) }, face(m), label),
      (f.members.length > 2 || !m.connected) && !running && el('button', { type: 'button', class: 'leaveMember', 'aria-label': T.leave + ' · ' + m.name, onclick: () => choose(id) }, '×'));
  };
  const rest = all.filter(m => !f.members.includes(m.id));
  $('#recipients').replaceChildren(...(f.mode === 'custom' ? f.steps.map((s, i) => el('span', { class: 'chip', title: s.task }, face(member(s.who)), el('small', {}, String(i + 1)), member(s.who).connected ? member(s.who).name : `${member(s.who).name} (${T.locked})`)) : few ? [el('span', { class: 'chip' }, T.needTwo)] : several(f) ? f.members.map(chip) : f.members.map((_, i) => person(i, f.mode === 'parallel' ? i ? T.worker(i) : T.judge : i ? T.reviewer : T.doer))),
    ...(f.mode === 'parallel' && !few && !running ? [rest.length > 0 && f.members.length < 4 && el('button', { type: 'button', class: 'chip', onclick: () => choose(rest[0].id) }, T.addWorker), f.members.length > 2 && el('button', { type: 'button', class: 'chip', onclick: () => choose(f.members.at(-1)) }, T.lessWorker)].filter(Boolean) : []),
    ...(several(f) && rest.length && f.members.length < 6 && !running ? [el('span', { class: 'chip pick' }, el('select', { id: 'addPerson', 'aria-label': T.join, onchange: e => choose(e.target.value) }, options([['', T.add], ...rest.map(m => [m.id, m.name])], '')))] : []),
    ...(['review', 'compare', 'discuss', 'parallel'].includes(f.mode) && !few ? [el('button', { id: 'optionsButton', type: 'button', class: 'chip soft', 'aria-expanded': String(optionsOpen), 'aria-controls': 'options', onclick: () => { optionsOpen = !optionsOpen; refresh(); } }, icon('sliders'), T[f.mode + 'Set'])] : []));
  $('#options').hidden = !optionsOpen || !['review', 'compare', 'discuss', 'parallel'].includes(f.mode) || few;
  $('#options').replaceChildren(...[['review','parallel'].includes(f.mode) && el('label', { class: 'check' }, el('input', { type: 'checkbox', id: 'milestones', checked: f.milestones, disabled: running, onchange: e => { f.milestones = e.target.checked; f.rounds = 0; f.draft_only = false; refresh(); } }), T.milestones),
    f.milestones ? el('label', {}, el('span', {}, T.limit), el('input', { id: 'limit', type: 'number', min: '1', max: '100', value: rounds(f), disabled: running, onchange: e => { f.rounds = Math.max(1, Math.min(100, Math.round(+e.target.value) || 5)); refresh(); } })) : !['compare','parallel'].includes(f.mode) && el('label', {}, el('span', {}, f.mode === 'review' ? T.reviewRounds : T.rounds), el('select', { id: 'rounds', disabled: running || draftFirst(f), onchange: e => { f.rounds = +e.target.value; refresh(); } }, options((f.mode==='discuss'?[1,2,3,4,5,6,7,8,9,10]:[1,2,3]).map(n => [n, n]), rounds(f)))),
    f.mode==='discuss' && choiceFlag(T.endDiscussionEarly,f,'early',running),
    f.mode==='discuss' && choiceFlag(T.anonymous,f,'anonymous',running),
    f.mode==='discuss' && f.anonymous && el('p',{class:'small'},T.anonHint),
    f.mode==='review' && el('label', { class: 'check' }, el('input', { type: 'checkbox', id: 'draftOnly', checked: draftFirst(f), disabled: running, onchange: e => { f.draft_only = e.target.checked; if (f.draft_only && f.milestones) { f.milestones = false; f.rounds = 0; } refresh(); } }), T.draftOnly), // A draft has no rounds, so it turns step by step off.
    several(f) && el('label', {}, el('span', {}, T.summary), el('select', { id: 'summary', disabled: running, onchange: e => { f.summary = e.target.value; refresh(); } }, options([['', T.none], ...(f.summary && !member(f.summary).connected ? [[f.summary, `${member(f.summary).name} (${T.locked})`]] : []), ...all.filter(m=>!f.dropped?.includes(m.id)).map(m => [m.id, m.name])], f.summary))),
    f.milestones && el('p', { class: 'small' }, T.milestonesNote)].filter(Boolean));
  $('#mode').replaceChildren(...options(MODES.map(m => [m, T[m]]), f.mode)); $('#mode').disabled = running;
  const b = $('#folderButton'); b.lastElementChild.textContent = [folder ? folder.split(/[\\/]/).filter(Boolean).at(-1) || folder : open ? T.space : T.folderShort, f.mode !== 'custom' && (f.edit ? T.allowEdit : T.readOnly)].filter(Boolean).join(' · ');
  b.title = [folder || (open ? T.space : T.folderHint), f.edit && T.canEdit].filter(Boolean).join(' · '); b.classList.toggle('editing', f.edit);
  b.setAttribute('aria-expanded', String(!$('#folderRow').hidden));
  // The folder belongs to the whole conversation. Its permission can change at any time.
  for (const id of ['#browse', '#defaultHere']) $(id).hidden = !!open;
  $('#forgetFolder').hidden = !!open || !memory.get('defaultFolder'); $('#folder').readOnly = !!open; $('#folder').hidden = !!open && !folder;
  $('#folderRow label').textContent = open && !folder ? T.space : T.folder;
  if ($('#folder').value !== f.folder) $('#folder').value = f.folder;
  $('#access').replaceChildren(...options([['', T.readOnly], ['1', T.allowEdit]], f.edit ? '1' : '')); const fixedFolder = f.mode === 'parallel' && !!open && !folder;
  $('#access').disabled = running && !switchable(open) || several(f) || fixedFolder;
  $('#access').title = several(f) ? T.editNoGroup : fixedFolder ? T.newWithFolder : !f.edit ? '' : folder ? T.canEdit : T.spaceEdit; $('#access').hidden = f.mode === 'custom';
  const surf = browsable(f) && !!f.browser, globe = $('#browser');
  globe.hidden = !browsable(f); globe.textContent = (surf ? '✓ ' : '') + T.browser; globe.title = T.browserTip; globe.setAttribute('aria-pressed', String(surf)); $('#browserSign').hidden = !surf;
  $('#flowButton').hidden = f.mode !== 'custom'; $('#flowButton').disabled = running; $('#flowButton').lastElementChild.textContent = T.editFlow;
  $('#text').placeholder = running ? T.queuePlaceholder : f.mode === 'parallel' ? T.parallelText : T.placeholder;
  $('#models').replaceChildren(...dockModels(f, team, running));
  $('#count').textContent = running || few ? '' : stepLabel(f);
  const stopButton = $('#stopTurn');
  stopButton.hidden = !running;
  stopButton.title = open?.queue?.length ? T.queueStop : T.stop;
  stopButton.setAttribute('aria-label', stopButton.title);
  stopButton.replaceChildren(icon('stop'));
  $('#send').replaceChildren(icon('send')); $('#send').title = running ? T.queueSend : T.send; $('#send').setAttribute('aria-label', $('#send').title);
  $('#note').textContent = (gone(f).length ? T.goneNote(gone(f).map(id => member(id).name).join(T.comma)) : f.mode === 'custom' ? noFolder(f) ? T.flowFolder : stepsReady(f) ? T.sentTo(names(f)) + (f.steps.some(s => s.edit) ? ' · ' + T.flowEdits([...new Set(f.steps.filter(s => s.edit).map(s => member(s.who).name))].join(T.comma)) : '') : T.flowEmpty : few ? T.needTwo : T.sentTo(names(f))) + ' · ' + (f.mode === 'parallel' ? T.parallelNote : T.keys);
  if (running) $('#note').textContent = asks(open) ? T.answerHint : T.queueHint;
  drawOutbox(open); drawFiles(); drawComments();
  if (focus && $('#dock').contains(document.getElementById(focus))) document.getElementById(focus).focus();
  canSend();
}
// Between two tasks the form still belongs to the old one, so nothing can be sent.
const settled = () => (dockFor === null || dockFor === where() + key()) && (where() === 'task' ? location.hash.slice(1) === key() : where() === '' && !open);
const canSend = () => { const f = form(); $('#send').disabled = sending || !settled() || !$('#text').value.trim() || blocked(f); };
function refresh() {
  if (!ready().length) { $('#dock').hidden = true; return; }
  settle(form()); if (board?.heading.isConnected) drawBoard();
  drawDock(); drawMembers(); drawTitle(); drawTopic();
}
async function sendNow() {
  const queue = open?.status === 'running', turn = open?.messages?.at(-1)?.turn;
  const f = form(), at = key(), text = $('#text').value, used = everyone(f).map(id => [id, pair(id, f.models[id], f.efforts[id])]), models = Object.fromEntries(used.map(([id, p]) => [id, p[0]])), efforts = Object.fromEntries(used.map(([id, p]) => [id, p[1]]));
  const body = { text, anonymous:f.mode==='discuss' && !!f.anonymous,early:f.mode==='discuss' && !!f.early,draft_only:draftFirst(f), workspace:!!f.workspace, mode: f.mode, members: everyone(f).filter(id => !writer(f).includes(id)), models, efforts, edit: f.edit, rounds: rounds(f), summary: several(f) ? f.summary : '', milestones: ['review','parallel'].includes(f.mode) && f.milestones,
    ...(f.mode === 'custom' ? { steps: f.steps.map(s => { const [model, effort] = pair(s.who, s.model, s.effort); return { who: s.who, task: s.task, previous:s.previous!==false, edit: !!s.edit, model, effort }; }) } : {}) };
  if (f.browser && browsable(f)) body.browser = true;
  const items = basket().slice(), folder=f.folder.trim();
  if (at) Object.assign(body, { turn, base_edit: !!open.setup.edit });
  if (commentsHere().length) body.quotes=commentsHere();
  if (checksTopic(f, at, text)) body.topic_guard = true;
  if (!await authorize(f,body,items,at) || key()!==at || !settled())return;
  if (items.length) {
    body.attachments = await upload(items);
    if(key()!==at || !settled() || f.folder.trim()!==folder || items.length!==basket().length || items.some((item,i)=>item!==basket()[i]))return;
  }
  const path = at ? 'tasks/'+at+(queue ? '/queue' : '/reply') : 'tasks';
  const r = await dispatch(path, at ? body : {...body, folder});
  f.browser = undefined; // Each message needs its own yes.
  topicChosen = null;
  delete baskets[at]; delete comments[at]; drawFiles(); drawComments();
  if (drafts[at] === undefined || drafts[at] === text) { delete drafts[at]; rememberDraft(at,""); } // Keep what was typed since.
  memory.set('access-' + (at || r.id), !f.allow === !f.edit ? '' : f.allow ? '1' : '0'); // The task itself keeps only what applied to this turn.
  if (!at) {
    if (modeChoices['']) modeChoices[r.id] = modeChoices[''];
    if (confirmed.has('')) confirmed.set(r.id,confirmed.get(''));
    confirmed.delete('');
    if (warned.has('')) warned.set(r.id,warned.get(''));
    warned.delete('');
    delete forms[''];
    delete modeChoices[''];
  }
  if (key() !== at) return;
  if ($('#text').value === text) $('#text').value = '';
  canSend();
  if (at) {
    optionsOpen = false;
    if (!queue) shown = ''; // Bring the new reply into view even after reading earlier messages.
    await tick();
  } else if (where() === '') location.hash = r.id;
}
let sending = false;
const submit = async () => { if (sending || $('#send').disabled || !settled()) return; sending = true; $('#send').disabled = true; $('#send').classList.add('busy'); try { await sendNow(); } catch (x) { reportProblem(x); } finally { sending = false; $('#send').classList.remove('busy'); canSend(); } };
$('#stopTurn').onclick = act(async () => {
  if (!settled() || open?.status !== 'running') return;
  await api('tasks/'+open.id+'/stop', {turn:open.messages.at(-1)?.turn});
  await tick();
});
$('#send').onclick = submit;
$('#text').oninput = e => { drafts[key()] = e.target.value; rememberDraft(key(),e.target.value); mention(e.target.value); canSend(); };
$('#text').onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); submit(); } }; // 229: Safari confirms a word of an input method
$('#mode').onchange = e => setMode(e.target.value);
$('#flowButton').onclick = act(() => editFlow());
$('#browser').onclick = () => { const f = form(); f.browser = !f.browser; refresh(); };
$('#folderButton').onclick = () => { const r = $('#folderRow'); r.hidden = !r.hidden; $('#folderButton').setAttribute('aria-expanded', String(!r.hidden)); if (!r.hidden) { $(open ? '#access' : '#folder').focus(); r.scrollIntoView?.({block:'end'}); } };
$('#folder').oninput = e => { form().folder = e.target.value; refresh(); };
$('#folder').onchange = () => { // Leave to change files was given for one folder.
  const f = form(), now = f.folder.trim(); if (f.mode !== 'custom' || !f.steps.some(s => s.edit)) return;
  if (f.editFolder && f.editFolder !== now) { for (const s of f.steps) s.edit = false; toast(T.askAgain); refresh(); }
  f.editFolder = now;
};
// While a turn runs or waits to go on, the access can still change. It counts from the next step on.
const switchable = t => ['solo','review'].includes(t.setup.mode) && t.layouts?.[t.messages.at(-1)?.turn]?.mode !== 'direct';
$('#access').onchange = async e => {
  const f = form(), no = editors(f).find(id => !member(id).can_edit), why = !e.target.value ? '' : several(f) ? T.editNoGroup : no ? T.cantEdit(member(no).name) : !f.folder.trim() && f.mode==='parallel' ? T.editFolder : '';
  f.allow = !!e.target.value && !why; e.target.value = f.allow ? '1' : '';
  if (open) memory.set('access-' + open.id, f.allow ? '1' : '0');
  if (why) toast(why); if (why === T.editFolder && !open) { $('#folderRow').hidden = false; $('#folder').focus(); }
  refresh();
  const t = open, ask = t?.pending?.find(wantsLeave), unfinished = t && (t.status === 'running' || t.pending?.length || t.unfinished?.length);
  if (why || !unfinished || !switchable(t) || f.mode !== t.setup.mode || f.members.join() !== t.setup.members.join()) return;
  const edit = f.allow;
  try {
    if (ask && edit && leaveScope(t, ask) === 'task') { if (!await giveLeave(t, ask, true)) { f.allow = !edit; memory.set('access-' + t.id, edit ? '0' : '1'); refresh(); } return; }
    await operation(t.id, 'access', { edit, turn: t.messages.at(-1)?.turn }); showAccess(t, edit); toast(edit ? T.accessOn : T.accessOff); await tick();
  } catch (error) { f.allow = !edit; memory.set('access-' + t.id, edit ? '0' : '1'); refresh(); reportProblem(error); }
};

// One task
let seen = 0;
const ROLES = () => ({ answer: T.answer, review: T.reviewRole, summary: T.summaryRole, preflight: T.preflight, step: T.stepRole });
function message(m, t=open) {
  const compared = isProposal(t,m);
  const mine = m.who === 'user', who = mine ? { name: T.you } : member(m.who), role = ROLES()[m.role], info = m.info || {}, used = [open.stats?.[m.id]?.model || modelName(m.who, info.model), info.effort && effortName(info.effort)].filter(Boolean).join(' · ');
  const rows = (open.files || []).filter(x => x.message === m.id), labels=new Map(), result = verdict(m);
  const card = el('article', { class: 'msg' + (mine ? ' me' : '') + (m.id > seen ? ' fresh' : '') }, !mine && face(who), el('div', { class: 'body' },
    !mine && el('div', { class: 'meta' }, el('b', {}, who.name), role && el('span', { class: 'tag' }, info.step ? `${m.role === 'step' ? T.step(info.step) : T.round(info.step) + ' · ' + role}` : role), result && el('span', { class: 'tag ' + result.look }, result.label), (info.more || info.part) && el('span', { class: 'tag' }, info.more ? T.stage(info.part || 1) : T.partTag(info.part)), info.retry && el('span', { class: 'tag' }, T.retryTag(info.retry)), used && el('small', {}, used), el('small', {}, when(m.started)), metrics(m), !compared && m.status === 'done' && el('button', { class: 'chip push', onclick: copy(m.text), 'aria-label': T.copyAnswer }, T.copy)),
    (open.asked || []).filter(q => q.message === m.id).map(askedLine), m.status !== 'done' && m.text && [m.status !== 'running' && el('small', {}, T.lastWords), markdown(m.text)],
    m.status === 'running' && el('div', { class: 'live', 'data-live': m.id }, liveText(open.activity?.[m.id]?.text)),
    m.status === 'running' ? el('div', { class: 'row' }, el('span', { class: 'dot running' }), el('span', { class: 'shimmer', 'data-doing': m.id }, T[open.activity?.[m.id]?.state] || T.working)) : m.status === 'done' ? markdown(answerText(result ? result.rest : m.text,rows,labels)) : el('p', { class: 'error' }, say(m.error) || T[m.status]), fileList(open.id, m.id, rows)));
  if (who.color) card.style.setProperty('--fg', who.color);
  replyTools(t,m,card,compared); linkAssets(card,open,rows,labels);
  if(mine && m.status==='done' && t.status!=='running') {
    card.querySelector('.tools')?.prepend(el('button',{type:'button',class:'chip forkHere',title:T.forkHint,
      'aria-label':T.forkHere,onclick:act(()=>forkHere(t,m))},icon('fork')));
  }
  return card;
}
const liveText = text => text ? markdown(text) : '';
// Between two full updates, only the text that is being written changes. A selection in it is left alone.
const picking = () => { const s = getSelection(); return !!s && !s.isCollapsed && s.rangeCount > 0 && view.contains(s.anchorNode); };
async function writing() {
  const id = open?.id;
  if (document.hidden || where() !== 'task' || open?.status !== 'running') return;
  const now = await api('tasks/' + id + '/live');
  if (open?.id !== id || where() !== 'task' || picking()) return;
  const tall = pane.scrollHeight, low = tall - pane.scrollTop - pane.clientHeight < 80, old = open.activity || {};
  open.activity = Object.fromEntries(Object.entries(now).map(([id, row]) => [id, { ...row, text: row.text || old[id]?.text }]));
  for (const box of view.querySelectorAll('[data-live]')) {
    const text = now[box.dataset.live]?.text;
    if (text && text !== old[box.dataset.live]?.text) box.replaceChildren(liveText(text));
  }
  pulse(open);
  if (low && pane.scrollHeight !== tall) pane.scrollTop = pane.scrollHeight;
}
// A running task changes every second, but only in its clocks and in what each assistant is doing. The rest of the conversation stays as it is.
let pulseSign = '';
function pulse(t) {
  const swap = (n, fresh) => { if (n.textContent !== fresh.textContent) n.replaceWith(fresh); };
  for (const n of view.querySelectorAll('[data-clock]')) { const m = t.messages.find(m => m.id === +n.dataset.clock); if (m) swap(n, metrics(m)); }
  for (const n of view.querySelectorAll('[data-total]')) swap(n, turnStats(t, t.messages.filter(m => m.turn === +n.dataset.total)));
  const doing = JSON.stringify(Object.entries(t.activity).map(([id, a]) => [id, a.state])); if (doing === pulseSign) return; pulseSign = doing;
  for (const n of view.querySelectorAll('[data-doing]')) n.textContent = T[t.activity[n.dataset.doing]?.state] || T.working;
  relay(t, ROLES());
}
function thread(t) {
  const flat=memory.get('stack')==='1';
  const parts = [el('div',{class:'tools taskTools'},favoriteButton(t),chipBtn(T.exportMd,()=>exportTask(open?.id===t.id?open:t)),
    t.files?.some(f=>!['deleted','oversize'].includes(f.kind)) && chipBtn(T.downloadZip,download(t.id,'zip','task-'+t.id+'.zip')))];
  let broad = false;
  const groups = new Map();
  for(const m of t.messages) { if(!groups.has(m.turn)) groups.set(m.turn,[]); groups.get(m.turn).push(m); }
  const latest = [...groups.keys()].reverse().find(turn => t.layouts?.[turn]?.mode !== 'direct');
  let boundary=0;
  for(const [turn,rows] of groups) {
    // A change to the composer only affects the next turn. Each previous one keeps its own seats.
    const layout = t.layouts?.[turn] || t.setup;
    const setup = {...t.setup,...layout};
    if(turn===latest && layout.mode==='compare' && t.setup.mode==='compare') setup.dropped=t.setup.dropped||[];
    if(!['compare','direct'].includes(setup.mode))boundary=turn;
    const round = {...t,setup,scopeTurn:turn,boundary,archived:turn!==latest};
    const compare=setup.mode==='compare', parallel=setup.mode==='parallel';
    const members=parallel?setup.members.slice(1):setup.members;
    const candidates=rows.filter(m=>m.role==='answer' && !m.info?.source && members.includes(m.info?.replaces||m.who));
    // A milestone's review belongs between its own workers and the next milestone.
    const batches = new Map();
    if (parallel || compare && !flat) for (const m of candidates) {
      const step = parallel ? m.info?.step || 0 : 0;
      if (!batches.has(step)) batches.set(step, []);
      batches.get(step).push(m);
    }
    const render = m => message(m,round);
    for(const m of rows) {
      if(m===candidates[0] && compare) parts.push(comparison(round));
      const batch = batches.get(parallel ? m.info?.step || 0 : 0);
      if(batch?.includes(m)) {
        if(m!==batch[0]) continue;
        broad=true;
        const grid=el('div',{class:'beside fixed','data-turn':turn});
        const occupied = members.filter(id=>batch.some(x=>(x.info?.replaces||x.who)===id)
          || setup.dropped?.includes(id) || (turn===latest && t.status==='running'));
        grid.style.setProperty('--columns',occupied.length);
        for(const id of occupied) {
          const replies=batch.filter(x=>(x.info?.replaces||x.who)===id);
          const dropped=setup.dropped?.includes(id);
          grid.append(el('div',{class:'column'},replies.length?replies.map(render):[
            el('small',{},member(id).name+' · '+(dropped?T.dropped:T.queued)),
            dropped && t.status!=='running' && chipBtn(T.restoreProposal,()=>manageTask(round,{member:id,drop:false,turn}))]));
        }
        parts.push(grid);
      } else parts.push(render(m));
    }
    parts.push(turnStats(t,rows));
  }
  for (const r of t.status === 'running' && t.retry || []) parts.push(el('p', { class: 'small', role: 'status' }, T.retryAt(member(r.who).name, r.n, r.most, new Date(r.at * 1000).toLocaleTimeString(lang, { hour: '2-digit', minute: '2-digit', second: '2-digit' }))));
  parts.push(...questions(t));
  const loop = stuckCard(t);
  if (!loop && !t.pending?.length && (['stopped','failed'].includes(t.status) || (t.status==='needs_you' && t.unfinished?.length))) parts.push(unfinishedRow(t));
  const decide = loop || decision(t);
  seen = Math.max(seen, ...t.messages.map(m => m.id));
  return el('div', { id: 'messages', class: broad ? 'broad' : '' }, parts, changesCard(t), decide, t.note && !decide && !(t.changes?.waiting && /^(\d+ changed files? (is|are) ready|Check the revised files)/.test(t.note)) && !t.messages.some(m => m.error?.startsWith(t.note)) && el('p', { class: t.status === 'failed' ? 'error' : 'small' }, say(t.note)));
}

// Page
const where = () => { const h = location.hash.slice(1); return /^[0-9a-f]{12}$/.test(h) ? 'task' : h === 'usage' || h === 'track' ? h : h === 'connections' || !state?.unlocked ? 'connections' : ''; };
function drawMembers() {
  const on = ['', 'task'].includes(where()) ? recipients(form()) : [];
  $('#members').replaceChildren(...state.members.map(m => el('button', { type: 'button', class: on.includes(m.id) ? 'selected' : '', title: m.connected ? T.chatWith(m.name) : T.locked, onclick: () => {
    if (!m.connected) { location.hash = 'connections'; return; }
    if (where() === '') return setMode('solo'), put(0, m.id);
    open = null; delete modeChoices['']; forms[''] = blank(m.id); location.hash = '';
  } }, face(m), el('span', { class: m.name.length > 8 ? 'long' : '' }, m.name), el('span', { class: 'status' + (m.connected ? ' on' : ''), role: 'img', 'aria-label': m.connected ? T.connected : T.locked }), el('small', { class: m.kind === 'api' ? 'metered' : '' }, m.kind === 'api' ? T.apiShort : T.cliShort))));
  if (!state.members.length) $('#members').append(el('p', { class: 'small' }, T.nothing));
}
function drawTitle() {
  const at = where(), f = form(), title = at === 'task' ? open?.title || '' : at === 'usage' ? T.modelsUsage : at === 'track' ? T.track : at === 'connections' ? state.unlocked ? T.settings : T.lockedShort : f.mode === 'solo' ? T.direct(member(f.members[0]).name) : T.newChat;
  $('#title').textContent = title; $('#title').title = title; document.title = `${title} · ${T.brand}`;
  $('#status').hidden = at !== 'task' || !open; if (open) { const s = asks(open) ? 'needs_you' : open.status; $('#status').textContent = asks(open) ? T.waiting : statusName(s); $('#status').className = 'tag ' + ({ done: 'ok', failed: 'bad', needs_you: 'warn' }[s] || ''); }
}
let historySign = '', favoritesOnly=false, revealFork='';
function favoriteButton(t,menu=false) {
  const title=t.favorite?T.unfavorite:T.favorite;
  return el('button',{type:'button',class:'chip favorite',title,'aria-pressed':String(!!t.favorite),onclick:act(async()=>{
    if(menu)$('#rowMenu').hidePopover();
    await manageTask(t,{favorite:!t.favorite});
  })},!menu&&icon('star'),title);
}
function historyTree(rows,flat) {
  const byId=new Map(rows.map(t=>[t.id,t])),children=new Map(),roots=new Set();
  // The most recently used or pinned member determines the position of its whole family.
  for(const t of rows) {
    const parent=!flat && byId.get(t.parent);
    if(parent) {
      if(!children.has(parent))children.set(parent,[]);
      children.get(parent).push(t);
    }
    let root=t;
    if(!flat)for(let n=0;byId.has(root.parent)&&n<rows.length;n++)root=byId.get(root.parent);
    roots.add(root);
  }
  const result=[],seen=new Set(),stack=[...roots].reverse().map(t=>[t,0]);
  while(stack.length) {
    const [t,depth]=stack.pop();
    if(seen.has(t))continue;
    seen.add(t);
    const group=children.get(t)||[],collapsed=memory.get('collapse-'+t.id)==='1';
    result.push({t,depth,branch:!!group.length,collapsed});
    if(!collapsed)for(let i=group.length-1;i>=0;i--)stack.push([group[i],depth+1]);
  }
  return result;
}
function drawHistory() {
  const q = $('#search').hidden ? '' : $('#search').value.trim().toLowerCase(), here = location.hash.slice(1);
  const rows=tasks.filter(t=>(!favoritesOnly||t.favorite)&&(t.hit||t.title.toLowerCase().includes(q)));
  const reveal=!!revealFork && revealFork===here && rows.some(t=>t.id===here);
  if(reveal) {
    const parents=new Map(rows.map(r=>[r.id,r.parent]));
    for(let id=parents.get(here),n=0;id&&n<rows.length;id=parents.get(id),n++)memory.set('collapse-'+id,'0');
    revealFork='';historySign='';
  }
  const sign = JSON.stringify([rows, here, lang, favoritesOnly, q]); if (sign === historySign) return; historySign = sign;
  $('#favorites').setAttribute('aria-pressed',String(favoritesOnly));
  const items=historyTree(rows,!!q||favoritesOnly).map(({t,depth,branch,collapsed})=>{
    const label=collapsed?T.expandForks:T.collapseForks;
    const row=el('div',{class:'chatRow'+(t.id===here?' current':''),'data-task':t.id},
      el('button',{type:'button',class:'chatOpen','aria-current':t.id===here?'page':null,title:t.title,
        onclick:()=>t.hit?jumpTo(t.id,t.hit):go(t.id)},
        el('i',{class:t.favorite?'savedChat':'','aria-label':t.favorite?T.favorites:null},icon(t.favorite?'star':'chat')),
        el('span',{},t.title),!!t.pinned&&el('i',{class:'pin',title:T.pin},icon('pin')),
        t.status!=='done'&&el('span',{class:'dot '+(asks(t)?'needs_you':t.status),role:'img','aria-label':asks(t)?T.waiting:statusName(t.status)})),
      branch&&el('button',{type:'button',class:'branchToggle',title:label,'aria-label':label+' · '+t.title,
        'aria-expanded':String(!collapsed),onclick:()=>{
          memory.set('collapse-'+t.id,collapsed?'0':'1');historySign='';drawHistory();
          $('#history [data-task="'+t.id+'"] .branchToggle')?.focus({preventScroll:true});
        }},icon('chevron')),
      el('button',{type:'button',class:'more','aria-label':T.more+' · '+t.title,onclick:e=>rowMenu(t,e.currentTarget)},'⋯'));
    row.style.setProperty('--indent',Math.min(depth,4)*20+'px');
    return row;
  });
  $('#history').replaceChildren(...(items.length?items:[el('p',{},q?T.noMatch:favoritesOnly?T.noFavorites:T.noTasks)]));
  if(reveal)$('#history .current')?.scrollIntoView({block:'nearest'});
}
$('#favorites').onclick=act(async()=>{favoritesOnly=!favoritesOnly;await tick();});
function rowMenu(t, at) {
  const box = $('#rowMenu'), r = at.getBoundingClientRect(), b = el('button', { type: 'button', class: 'danger' }, T.remove);
  b.onclick = act(async () => { box.hidePopover(); if (!confirm(T.removeAsk)) return; await api(`tasks/${t.id}/delete`, {}); delete forms[t.id]; delete modeChoices[t.id]; if (location.hash.slice(1) === t.id) location.hash = ''; await tick(); });
  box.replaceChildren(chipBtn(T.rename,async()=>{
    box.hidePopover();
    const field=el('input',{value:t.title,maxlength:100});
    openSheet(T.rename,[field,chipBtn(T.save,async()=>{await manageTask(t,{title:field.value}); closeSheet();},'primary')]); field.focus();
  }),chipBtn(t.pinned?T.unpin:T.pin,async()=>{box.hidePopover();await manageTask(t,{pinned:!t.pinned});}),
  favoriteButton(t,true),chipBtn(T.exportMd,async()=>{box.hidePopover();exportTask(await api('tasks/'+t.id));}),b); // Last, so that a quick click doesn't land on it.
  box.showPopover(); box.style.left = Math.min(r.left, innerWidth - box.offsetWidth - 8) + 'px'; box.style.top = Math.min(r.bottom + 4, innerHeight - box.offsetHeight - 8) + 'px';
}
function words() { // Everything that changes only with the language
  document.documentElement.lang = lang === 'zh' ? 'zh-CN' : lang;
  for (const n of document.querySelectorAll('[data-t]')) n.textContent = T[n.dataset.t];
  for (const n of document.querySelectorAll('[data-label]')) { n.setAttribute('aria-label', T[n.dataset.label]); n.title = T[n.dataset.label]; }
  for (const n of document.querySelectorAll('[data-name]')) n.setAttribute('aria-label', T[n.dataset.name]);
  $('#relay').setAttribute('aria-label', T.relay); $('#lang').textContent = LANGUAGES[lang][1]; $('#lang').title = T.language; $('#lang').setAttribute('aria-label', `${T.language}: ${LANGUAGES[lang][0]}`);
  $('#search').placeholder = T.searchHint; $('#search').setAttribute('aria-label', T.search); $('#folder').placeholder = T.folderHint; $('#text').placeholder = T.placeholder; $('#text').setAttribute('aria-label', T.placeholder);
  $('#mode').setAttribute('aria-label', T.way); $('#access').setAttribute('aria-label', T.access);
  $('#help').lastElementChild.replaceChildren(el('dl', {}, MODES.map(m => [el('dt', {}, T[m]), el('dd', {}, m === 'review' ? T.reviewSteps(5) : T[m + 'Hint'])])), ...T.helpText.map(t => el('p', {}, t)), el('button', { type: 'button', class: 'link', onclick: () => { $('#help').close(); guide(); } }, T.guideOpen));
}
function clock() {
  const chosen=memory.get('zone');
  if(chosen){
    const format=new Intl.DateTimeFormat('sv-SE',{timeZone:chosen,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit'});
    $('#zone').textContent=zoneLabel(chosen);$('#now').textContent=format.format(new Date());return;
  }
  const d = new Date(), two = n => String(n).padStart(2, '0'), off = -d.getTimezoneOffset(), zone = new Intl.DateTimeFormat('en-US', { timeZoneName: 'short' }).formatToParts(d).find(p => p.type === 'timeZoneName').value;
  const utc = `UTC${off < 0 ? '−' : '+'}${two(Math.floor(Math.abs(off) / 60))}:${two(Math.abs(off) % 60)}`;
  $('#zone').textContent = /^(GMT|UTC)[+-]/.test(zone) ? utc : `${zone} · ${utc}`; $('#now').textContent = `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}`;
}
// Pop-ups about tasks wait while a page is in front. The hub hears it at once, not only with the next look at the state.
const pageId = Math.random().toString(36).slice(2) + Date.now().toString(36); let looks = 0, went = 0;
const inFront = (now = !!document.hasFocus?.()) => { if (now || looks) return api('looking', { page: pageId, n: ++looks, now, went }).catch(() => {}); };
// A click on a pop-up. Only the page in front follows it.
function followClick() {
  const g = state.goto; if (!g || g.id === went || !document.hasFocus?.()) return;
  went = g.id; inFront(true);
  if ($('#help').open) $('#help').close();
  if (!takenOver && !sheet.unsaved?.()) closeSheet(); // It belongs to another task. One with unsaved text stays, and so does a question from the hub.
  if (location.hash.slice(1) !== g.to) location.hash = g.to;
}
async function load() { const q = $('#search').hidden ? '' : $('#search').value.trim(); [state, tasks] = await Promise.all([api('state'), api('tasks' + (favoritesOnly ? '?favorite=1'+(q?'&q='+encodeURIComponent(q):'') : q?'?q='+encodeURIComponent(q):''))]); }
let drawing = 0, dockFor = null, firstVisit=true;
// A page that refreshes by itself must not take a menu or a field away while it is in use.
const busyHere = () => ['SELECT', 'INPUT', 'TEXTAREA'].includes(document.activeElement?.tagName) && view.contains(document.activeElement);
// A folded message still shows three lines. One that isn't longer than that needs no button. All sizes are read in one go.
function foldCheck() {
  const cards = [...view.querySelectorAll('.msg')].filter(c => c.querySelector('.foldControl'));
  for (const c of cards) c.classList.add('folded');
  const more = cards.map(c => { const text = c.querySelector('.md'); return !!c.querySelector('.results') || !!text && text.scrollHeight > text.clientHeight + 1; });
  cards.forEach((c, i) => { c.classList.toggle('folded', !!c.dataset.fold && more[i]); c.querySelector('.foldControl').hidden = !more[i]; });
}
let folding = 0; addEventListener('resize', () => { clearTimeout(folding); folding = setTimeout(foldCheck, 200); });
// A redraw between pressing a button and letting go would swallow the click, so it waits.
let hold = null, letGo = null;
const released = () => setTimeout(() => { letGo?.(); hold = letGo = null; });
addEventListener('pointerdown', () => { hold ||= new Promise(done => { letGo = done; setTimeout(done, 5000); }); }, true);
for (const name of ['pointerup', 'pointercancel', 'dragend']) addEventListener(name, released, true);
addEventListener('blur', e => { if (e.target === window) released(); });
// Mark the chosen conversation in the list at once. If it takes a moment to load, say so instead of leaving the last one there.
let slow = 0;
function opening() {
  const here = location.hash.slice(1); clearTimeout(slow);
  if (where() !== 'task' || !state?.members || shown.startsWith(here)) return;
  drawHistory();
  slow = setTimeout(() => {
    if (location.hash.slice(1) !== here || shown.startsWith(here) || hold) return;
    shown = 'opening'; open = null; $('#dock').hidden = $('#notes').hidden = true; $('#title').textContent = tasks.find(t => t.id === here)?.title || ''; $('#status').hidden = true;
    view.replaceChildren(el('div', { class: 'opening', role: 'status' }, el('span', { class: 'dot running' }), T.opening));
  }, 300);
}
let goingBack = '';
async function draw(force) {
  const mine = ++drawing, at = where(), here = location.hash.slice(1);
  let node, sign, next = null, redrawn = false, scrollAfterLayout; if (relayFor !== here) relay();
  if (at === 'task') {
    try { next = await api('tasks/' + here); }
    catch (error) {
      if (mine !== drawing || location.hash.slice(1) !== here) return;
      if (error.status !== 404) throw error;
      // Another window removed this task. Leave its draft with it in case it is restored.
      polls.clear(); confirmed.delete(here); delete forms[here]; delete modeChoices[here];
      if (goingBack !== here) toast(error.message); goingBack = ''; go(''); return;
    }
    if (mine !== drawing) return;
    const { messages, queue, notes, title, pinned, updated, ...rest } = next; // The last five have places of their own.
    sign = here + JSON.stringify([rest, messages.map(m => [m.id, m.status, m.role, m.who, m.text?.length, m.error, m.info])]);
  }
  else sign = at === 'usage' ? 'usage'.padEnd(12) + JSON.stringify([state.usage, state.changes?.pending, state.members.map(m => [m.name, m.choice, m.connected, m.route, m.disabled, state.checking])]) : at === 'track' ? 'track'.padEnd(12) + trackSign() : at ? 'c' + JSON.stringify([state.members, state.problems, state.channels.map(({ last, ...c }) => [c, last?.error]), state.popup, popupTested, state.browser]) : 'new' + ready().map(m => m.id);
  if (hold) { await hold; if (mine !== drawing) return; }
  if (next && forms[here]) {
    const f = forms[here];
    // Turned off in another window. A message to someone who can't edit is read-only too, but the choice for the conversation stays.
    if (f.baseEdit && !next.setup.edit && ['solo','review'].includes(next.setup.mode) && editors(next.setup).every(id => member(id).can_edit)) {
      confirmed.delete(here);
      showAccess(next, false);
    }
    f.baseEdit = !!next.setup.edit;
  }
  const before = open?.id === next?.id && open?.activity || {}; // writing() keeps it up to date.
  open = next && { ...next, activity: Object.fromEntries(next.messages.filter(m => m.status === 'running' && before[m.id]).map(m => [m.id, before[m.id]])) };
  if(at==='task'||at==='')memory.set('last',open?.id||'');
  if ((sign !== shown || force) && !(shown.slice(0, 12) === sign.slice(0, 12) && (busyHere() || next?.status === 'running' && !next.pending?.length && picking()) && !force)) {
    // Measure before the activity bar appears. Scroll after the composer has its new height.
    const low = pane.scrollHeight - pane.scrollTop - pane.clientHeight < 80;
    if (at === 'task') { if (!shown.startsWith(here)) seen = Math.max(0, ...next.messages.map(m => m.id)); relay(open, ROLES()); node = thread(open); }
    else node = at === 'usage' ? await usage() : at === 'track' ? await track() : at ? connections() : welcome();
    if (hold) await hold;
    if (mine !== drawing) return;
    if (!force && shown.slice(0, 12) === sign.slice(0, 12) && busyHere()) return; // Someone began to write while it was loading. The next look draws it.
    const old = shown; shown = sign; view.replaceChildren(node); redrawn = true;
    if (old.slice(0, 12) !== sign.slice(0, 12)) {
      const lastTurn = next?.messages.at(-1)?.turn;
      const latest = at==='task' && (next.layouts?.[lastTurn]?.mode || next.setup.mode)==='compare' &&
        next.status!=='running' && !next.pending?.length && node.querySelector('.beside[data-turn="'+lastTurn+'"]');
      scrollAfterLayout = () => { pane.scrollTop = latest ? Math.max(0,latest.offsetTop-pane.offsetTop-52) : at==='task' ? pane.scrollHeight : 0; };
    } else if (low && at === 'task') scrollAfterLayout = () => { pane.scrollTop = pane.scrollHeight; };
  }
  if (redrawn) pulseSign = '';
  $('#dock').hidden = !['', 'task'].includes(at) || !ready().length;
  if (dockFor !== at + key()) { dockFor = at + key(); $('#text').value = drafts[key()] ?? memory.get('draft-'+key()) ?? ''; mention($('#text').value); $('#folderRow').hidden = true; optionsOpen = false; dockSign = ''; }
  if (!$('#dock').hidden) refresh(); else { drawMembers(); drawTitle(); }
  drawHistory(); drawNotes(); tasksBar(); if (redrawn) foldCheck(); scrollAfterLayout?.();
  if (jumpPending && key()===jumpPending.task) { const p=jumpPending; jumpPending=null; if(document.getElementById('reply-'+p.id))jumpTo(p.task,p.id); } $('#new').disabled = !state.unlocked; $('#bell').classList.toggle('on', !!state.popup?.on || state.channels.some(c => c.on));
  const tab = at === 'task' ? '' : at === 'track' ? 'usage' : at;
  for (const b of document.querySelectorAll('[data-go]')) b.dataset.go === tab ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current');
  const todo = state.members.some(m => state.changes?.pending[m.id]); $('#usageTodo').hidden = !todo; $('#usageTodo').textContent = todo ? T.todo : ''; $('#usageTodo').title = todo ? T.changeTodo : '';
  $('#back').hidden = ['', 'task'].includes(at) || !state.unlocked;
}
// Without the key of this run the page can't show anything.
function noKey() { shown = 'nokey'; $('#dock').hidden = true; view.replaceChildren(el('div', { class: 'page' }, el('div', { class: 'card' }, el('h2', {}, T.noKey), el('p', {}, T.noKeyHow)))); }
async function enter() {
  const code = /^#open=([\w-]+)$/.exec(location.hash)?.[1]; if (!code) return;
  history.replaceState(null, '', '/');
  try { memory.set('key', (await api('open', { ticket: code })).key); } catch { return; /* tick() explains it */ }
  await recall();
}
// Whether a window may open by itself: nothing else is open and nobody is typing.
const quiet = () => !document.querySelector('dialog[open]') && !(['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName) && (document.activeElement.value || document.activeElement.id !== 'text'));
// What is new in the model lists
let newsAt = null, askedOn = '';
function modelNews() {
  const news = Object.entries(state.news || {}); if (!news.length || newsAt || !quiet()) return;
  newsAt = news.map(([id]) => id);
  const list = rows => rows.slice(0, 8).join(T.comma) + (rows.length > 8 ? ' ' + T.andMore(rows.length - 8) : '');
  openAlone(T.newsTitle, [...news.map(([id, n]) => el('section', { class: 'newsItem' }, el('b', {}, member(id).name),
    n.added.length > 0 && el('p', {}, T.newsAdded(list(n.added))), n.gone.length > 0 && el('p', {}, T.newsGone(list(n.gone))),
    n.efforts.length > 0 && el('p', {}, T.newsEfforts(list(n.efforts.map(x => x.name)))),
    n.usual && el('p', { class: 'warnline' }, T.newsUsual(n.usual, modelName(id, pair(id)[0]))))),
    el('div', { class: 'row' }, chipBtn(T.newsPick, () => { closeSheet(); go('usage'); }, 'push'), chipBtn(T.newsOk, closeSheet, 'primary'))],
    () => { const members = newsAt; state.news = {}; api('models/seen', { members, news: Object.fromEntries(news) }).catch(() => {}).finally(() => { newsAt = null; }); }, () => { newsAt = null; });
}
// The first time the page is open on a day, the hub reads the model lists. It sends no message to a model.
function dailyModels() {
  const today = new Date().toDateString(); if (askedOn === today || !state.unlocked) return;
  askedOn = today; api('models/daily', {}).catch(() => {});
}
async function tick() {
  clearTimeout(timer); let wait = 4000, ok = true;
  try { if (!document.hidden) { opening(); await load();
    if(firstVisit){
      firstVisit=false;
      const recent=memory.get('last');
      if(!location.hash && !memory.get('draft-') && recent && tasks.some(t=>t.id===recent))location.hash=recent;
    }
    inFront(); followClick();
    if (unsent().length) sendSoon();
    await draw(); await askUsage().catch(() => {}); dailyModels(); modelNews(); if (state.running.length) wait = 1200; } }
  catch (e) { ok = false; if (e.status === 401) noKey(); else if ($('#local').classList.contains('on')) toast(e.message); }
  if (!document.hidden) { $('#local').textContent = ok ? T.online : T.offlineShort; $('#local').classList.toggle('on', ok); }
  clearTimeout(timer); timer = setTimeout(tick, wait);
}
(function keepWriting() { writing().catch(() => {}).finally(() => setTimeout(keepWriting, 400)); })();
for (const n of document.querySelectorAll('[data-i]')) n.append(icon(n.dataset.i));
turnTheme(memory.get('theme') || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'));
$('#theme').onclick = e => { const v = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'; memory.set('theme', v); turnTheme(v, e); const auto = $('#followTheme'); if (auto) auto.checked = false; };
// The card under the pointer lights up in its assistant's color.
view.onpointermove = e => { const c = e.target.closest('.beside .msg'); if (!c) return; const r = c.getBoundingClientRect(); c.style.setProperty('--x', e.clientX - r.left + 'px'); c.style.setProperty('--y', e.clientY - r.top + 'px'); };
async function setLang(choice) {
  const before = T.samples;
  memory.set('lang', choice); lang = pickLang(); T = TEXT[lang]; words(); clearTimeout(timer);
  // Example steps that nobody changed come along. The user's own words stay.
  for (const f of [...Object.values(forms), ...Object.values(modeChoices).map(x => x.custom || {})]) { const i = before.findIndex(x => x[1].length === f.steps?.length && x[1].every((text, n) => text === f.steps[n].task)); if (i >= 0) f.steps.forEach((s, n) => { s.task = T.samples[i][1][n]; }); }
  shown = ''; await tick();
}
$('#lang').onclick = e => {
  const box = $('#langMenu'), chosen = TEXT[memory.get('lang')] ? memory.get('lang') : 'auto', r = e.currentTarget.getBoundingClientRect();
  box.replaceChildren(...[['auto', `${T.system} · ${LANGUAGES[systemLang()][0]}`], ...Object.entries(LANGUAGES).map(([k, v]) => [k, v[0]])].map(([k, name]) =>
    el('button', { type: 'button', lang: k === 'auto' ? null : k === 'zh' ? 'zh-CN' : k, 'aria-pressed': String(k === chosen), onclick: act(async () => { box.hidePopover(); await setLang(k); $('#lang').focus(); }) }, name)));
  box.showPopover(); box.style.left = Math.max(8, Math.min(r.right - box.offsetWidth, innerWidth - box.offsetWidth - 8)) + 'px'; box.style.top = r.bottom + 6 + 'px';
};
addEventListener('languagechange', () => { if (pickLang() !== lang) setLang('auto'); });
const small = () => matchMedia('(max-width: 820px)').matches, side = on => document.body.classList.toggle('open', on);
if (memory.get('side') === 'off') document.body.classList.add('collapsed');
for (const b of document.querySelectorAll('[data-act=side]')) b.onclick = () => { if (small()) side(); else memory.set('side', document.body.classList.toggle('collapsed') ? 'off' : 'on'); };
const go = to => { side(false); if (location.hash.slice(1) === to) tick(); else location.hash = to; };
$('#new').onclick = () => { delete forms['']; delete modeChoices['']; go(''); };
for (const b of document.querySelectorAll('[data-go]')) b.onclick = () => go(b.dataset.go);
// The conversation shown last, or a new one. Nobody needs a message if it was deleted in the meantime.
$('#back').onclick = () => { goingBack = memory.get('last') || ''; go(goingBack); };
$('#bell').onclick = () => go('connections');
$('#helpButton').onclick = () => $('#help').showModal(); $('#help button').onclick = () => $('#help').close();
$('#help').onclick = e => { if (e.target === $('#help')) $('#help').close(); };
$('#find').onclick = e => { const s = $('#search'); s.hidden = !s.hidden; e.currentTarget.setAttribute('aria-expanded', String(!s.hidden)); if (!s.hidden) s.focus(); drawHistory(); if (s.value) tick(); };
let searching = 0; $('#search').oninput = () => { drawHistory(); clearTimeout(searching); searching = setTimeout(tick, 250); };
addEventListener('hashchange', () => { if (state?.members) canSend(); side(false); $('#rowMenu').hidePopover(); enter().then(tick); main.focus({ preventScroll: true }); });
addEventListener('keydown', e => { if (e.key === 'Escape') side(false); });
addEventListener('blur', () => inFront(false)); addEventListener('focus', () => { inFront(true); tick(); });
document.addEventListener('visibilitychange', () => { if (document.hidden) inFront(false); else tick(); });
