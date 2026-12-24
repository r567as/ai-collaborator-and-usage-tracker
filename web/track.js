'use strict';
// Models and usage, and the page that tracks where every allowance goes.

const reload = () => { shown = ''; return tick(); };
const num = v => (+v.toFixed(Math.abs(v) < 1 ? 2 : 1)).toLocaleString(LOCALE[lang]), money = v => Math.abs(v) > 0 && Math.abs(v) < .01 ? (v < 0 ? '> -0.01' : '< 0.01') : v.toLocaleString(LOCALE[lang], { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const dur = s => { const m = Math.max(0, Math.round(s / 60)); return T.dur(Math.floor(m / 1440), Math.floor(m / 60) % 24, m % 60); };
const clockTime = t => new Date(t * 1000).toLocaleTimeString(LOCALE[lang], { hour: 'numeric', minute: '2-digit', timeZone: memory.get('zone') || undefined }), tight = () => lang === 'zh' || lang === 'ja';
const stampOf = t => typeof t === 'number' ? t : new Date(t).getTime() / 1000;
const MOOD = { fine: '👍', watch: '😟', danger: '😱', critical: '💀', empty: '⛔' };
const walletBadge = rows => rows?.some(r=>r.kind==='amount' && r.state!=='gone' && r.value>0) &&
  el('span',{class:'mood'},T.hasBalance);
const badge = mood => mood && el('span', { class: 'mood ' + mood }, el('span', { 'aria-hidden': 'true' }, MOOD[mood] + ' '), T.moods[mood]);
const button = (name, text, run, cls = '') => el('button', { type: 'button', class: cls, onclick: act(async e => { const label = e.currentTarget.lastElementChild; label.textContent = T.syncing; try { await run(); } finally { label.textContent = text; } }) }, icon(name), el('span', {}, text));

// Which model everyone uses, and what is left
async function syncModels(kind) {
  if (!state.members.some(m => (m.kind === 'api') === (kind === 'api') && m.choice?.can_ask)) return toast(kind === 'api' ? T.noApi : T.noCli);
  const rows = Object.entries(await api('models/refresh', { kind })), bad = rows.filter(([, r]) => r.error);
  await reload(); toast(bad.length ? bad.map(([id, r]) => `${member(id).name}: ${say(r.error)}`).join('\n') : T.syncedAll(rows.length));
}
const refreshUsage = async () => { await api('quota/refresh', {}); await reload(); toast(T.readDone); };
function reasonFor(q) { return { unsupported: q.reason, skipped: T.usageSkipped, missing: T.usageMissing, locked: T.usageLocked }[q.state]; }
const expandedModels = new Set();
// Keep the original names as chart, history and export keys. Group only the display rows.
function quotaGroups(q) {
  if(q?.rows.some(r=>r.old))q={...q,rows:q.rows.filter(r=>!r.old)}; // Values in an earlier unit are only for the charts and the table.
  if(!q?.rows.length) return [q];
  const groups=new Map();
  for(const r of q.rows) {
    const match=r.kind==='percent' && /^(.+?)\s*[:·]\s*(\d+ (?:hours?|days?))$/.exec(r.name);
    const family=match ? match[1].trim() : '';
    if(!groups.has(family)) groups.set(family,[]);
    const list=groups.get(family);
    if(!match) { list.push(r); continue; }
    // A change of separator can leave a second, older reading for the same window.
    const item={...r,name:match[2]}, index=list.findIndex(x=>x.name===item.name);
    if(index<0)list.push(item);
    else if((item.at||0)>=(list[index].at||0))list[index]=item;
  }
  if(groups.size===1 && groups.has(''))return [q];
  // The second Antigravity pool has its own reset times and warnings.
  const priority=name=>!name ? 0 : name==='Claude & GPT' ? 2 : 1;
  return [...groups].sort(([a],[b])=>priority(a)-priority(b)).map(([family,rows])=>{
    const levels=Object.keys(MOOD);
    const percent=rows.filter(r=>r.kind==='percent' && r.state!=='gone').reduce((worst,r)=>
      levels.indexOf(r.mood)>levels.indexOf(worst)?r.mood:worst,null);
    const moods={percent,amount:rows.some(r=>r.kind==='amount') && q.moods?.amount};
    return {...q,family,rows,moods,mood:levels.indexOf(moods.amount)>levels.indexOf(percent)?moods.amount:percent};
  });
}
function quotaLine(r) {
  const label = el('span',{class:'limitName'},say(r.name));
  if (r.state === 'gone') return r.kind === 'percent' && el('div',{class:'quotaLine omitted'},label,el('small',{},r.empty?T.goneEmpty:T.goneLimit));
  if (r.kind !== 'percent') return el('div',{class:'quotaLine cash'},label,el('b',{},money(r.value)+' '+r.unit));
  const date = r.resets_at && new Date(stampOf(r.resets_at)*1000);
  const reset = date && date.toLocaleString(LOCALE[lang],{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23',
    timeZone:memory.get('zone') || undefined});
  return el('div',{class:'quotaLine'},label,el('b',{},num(r.value)+'%'),meter(r),
    el('small',{title:reset?resets(r):T.noReset},reset?reset+' '+T.resetsShort:'—'));
}
function apiRoute(m) {
  const route=m.route;
  if(!route)return null;
  const current=route.active?'codex':'direct';
  const select=el('select',{'aria-label':m.name+' · '+T.apiRoute,disabled:m.disabled,
    onchange:act(async e=>{
      const field=e.currentTarget;
      try {
        await api('models/choose',{member:m.id,route:field.value});
        confirmed.clear(); warned.clear();
        await reload();
        toast(T.saved);
      } catch(error) { field.value=current; throw error; }
    })},options([['direct',T.apiDirect],['codex',T.apiCodex]],current));
  select.querySelector('option[value="codex"]').disabled=!route.ready;
  const test=el('button',{type:'button',disabled:m.disabled||!route.direct||state.checking,
    onclick:act(async e=>{
      const b=e.currentTarget, label=b.textContent;
      try { b.textContent=T.checking; await testCodex(m,route.ready); }
      finally { b.textContent=label; }
    })},route.ready?T.checkEdit:T.checkCodex);
  return [el('div',{class:'modelChoices'},el('span',{class:'small'},T.apiRoute),select,!route.edit&&test),
    !route.ready && el('small',{},T.routeTip)];
}
function usageControls(m,c) {
  const id=m.id, busy=loadingModels.has(id), opened=expandedModels.has(id);
  const menus = modelMenus(id,c.default,(model,effort)=>act(async()=>{
    await api('models/choose',{member:id,model,effort});
    await reload(); toast(T.saved);
  })(),!m.connected,'usual-');
  const picked=c.choices.map(x=>x.id);
  const pick=c.listed.length>1 && el('details',{},el('summary',{},T.pickModels),el('div',{class:'picks'},c.listed.map(x=>
    el('label',{class:'check'},el('input',{type:'checkbox',checked:picked.includes(x.id),disabled:!m.connected||m.models.includes(x.id),onchange:act(async e=>{
      const boxes=[...e.currentTarget.closest('.picks').querySelectorAll('input')];
      await api('models/choose',{member:id,picked:c.listed.filter((_,i)=>boxes[i].checked).map(y=>y.id)});
      await reload();
    })}),x.name))));
  const status=el('small',{},busy?T.syncing:c.asked?T.listAt(c.listed.length,when(c.asked)):T.listNever);
  const sync=c.can_ask && el('button',{type:'button',disabled:busy,onclick:act(async()=>{
    status.textContent=T.syncing; await requestModels(id,true);
  })},T.fetchModels);
  const prefs=el('div',{class:'modelPrefs',id:'prefs-'+id,hidden:!opened},
    apiRoute(m),
    el('div',{class:'modelChoices'},menus.length?menus:el('span',{class:'small'},modelName(id,c.default[0])),sync),
    menus.length>0 && el('small',{},T.autoSaveModels), c.can_ask?status:!menus.length&&el('small',{},T.modelFixed),
    c.problem&&el('p',{class:'error'},say(c.problem)),pick);
  const toggle=el('button',{type:'button',class:'defaultsBtn','aria-label':m.name+' · '+T.modelDefaults,
    'aria-controls':prefs.id,'aria-expanded':String(opened),onclick:()=>{
      prefs.hidden=!prefs.hidden;
      toggle.setAttribute('aria-expanded',String(!prefs.hidden));
      if(prefs.hidden)expandedModels.delete(id);
      else {
        expandedModels.add(id);
        if(c.can_ask && !c.asked && c.choices.length<2) {
          status.textContent=T.syncing;sync.disabled=true;
          requestModels(id).finally(()=>{sync.disabled=false;status.textContent=T.listNever;});
        }
      }
    }},T.modelDefaults);
  return {prefs,toggle};
}
function modelCard(m,q,extra=false) {
  const id=m.id, c=offer(id), {prefs,toggle}=extra?{}:usageControls(m,c);
  const title=q?.family ? m.name+' · '+q.family : m.name;
  const totals=q?.totals;
  const counts=totals && [num(totals.replies)+' '+(lang==='en' && totals.replies===1?'reply':T.replyTotals),
    totals.tokens!=null && (totals.measured===totals.replies?'':num(totals.measured)+'/'+num(totals.replies)+' · ≥')+num(totals.tokens)+' tokens'].filter(Boolean).join(' · ');
  const active=q?.rows.filter(r=>r.state!=='gone'||r.kind==='percent')||[];
  const summary=extra?T.planPart:[m.route?.active&&'Codex',modelName(id,c.default[0]),c.default[1]&&effortName(c.default[1]),counts].filter(Boolean).join(' · ');
  return el('section',{class:'card edge modelCard'+(m.connected?'':' off'),'data-member':id},
    el('div',{class:'memberHeading'},face(m),el('h2',{title},title),
      !extra && [toggle,el('span',{class:'tag'},m.kind==='api'?T.apiShort:T.cliShort),toggleMember(m)]),
    el('div',{class:'usageSummary'},el('small',{},summary),
      formIssue(id)||(q?.old?el('span',{class:'mood watch'},T.stale):q && (badge(q.mood)||walletBadge(q.rows)))),
    state.changes?.pending[id] && el('p',{class:'small'},T.formOld),
    !extra && prefs,
    q && (reasonFor(q)?el('p',{class:'small'},reasonFor(q)):[
      q.error&&el('p',{class:'error'},say(q.error)),active.length>0&&el('div',{class:'quotaLines'},active.map(quotaLine)),
      !active.length&&!q.error&&el('p',{class:'small'},T.usageNone)]));
}
function meter(r) { const i = el('i', { class: r.mood || '' }); i.style.width = r.value + '%'; return el('div', { class: 'bar', role: 'img', 'aria-label': `${say(r.name)}: ${num(r.value)}% ${T.left}` }, i); }
const resets = r => T.resetsIn(when(r.resets_at), T.inTime(dur(stampOf(r.resets_at) - Date.now() / 1000)));
async function usage() {
  const data = await api('quota?'+accountQuery().slice(1)), {members}=data, rows = new Map(members.map(q => [q.id, q]));
  return el('div', { class: 'page broad' }, el('div', { class: 'row tools' }, button('sync', T.syncCli, () => syncModels('cli')), button('key', T.syncApi, () => syncModels('api')), button('clock', T.refreshUsage, refreshUsage),chipBtn(T.performance,showPerformance), el('button', { type: 'button', class: 'soft', onclick: () => go('track') }, icon('trend'), el('span', {}, T.trends))),
    accountsPanel(data),el('p', { class: 'small' }, T.modelsHint), state.members.length ? el('div', { class: 'usageGrid' }, [...state.members].sort((x, y) => y.connected - x.connected).flatMap(m =>
      quotaGroups(rows.get(m.id)).map((group,i) => {
        const c=modelCard(m,group,i>0);
        if (m.color) c.style.setProperty('--fg',m.color);
        return c;
      }))) : el('p', { class: 'lead' }, T.usageEmpty));
}

// The range on the tracking page
const DAY = 86400;
let range = { kind: 'today', days: 14, from: '', to: '' };
function pickRange() { try { const old = JSON.parse(memory.get('range')); if (old && T.ranges[old.kind]) range = { ...range, ...old }; } catch { /* today */ } }
pickRange();
function span() {
  const now = Date.now() / 1000, d = new Date(), day = n => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n).getTime() / 1000; // The calendar's own days, also when the clocks change
  if (range.kind === 'today') return [day(0), now + 1];
  if (range.kind === 'yesterday') return [day(-1), day(0)];
  if (range.kind === 'span') return [new Date(range.from).getTime() / 1000, new Date(range.to).getTime() / 1000];
  return [now - (range.kind === 'days' ? range.days : +range.kind) * DAY, now + 1];
}
const trackSign = () => JSON.stringify([range, state.usage, state.changes?.pending, state.members.map(m => m.id + m.name + m.connected), Math.floor(Date.now() / 60000)]);
function setRange(change) {
  const old = range; range = { ...range, ...change }; const [a, b] = span();
  if (!(b > a && b - a <= 366 * DAY + 3601)) { range = old; return toast(T.rangeBad); }
  memory.set('range', JSON.stringify(range)); return reload();
}
const localInput = t => { const d = new Date(t * 1000); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };
const realTime = v => v && localInput(new Date(v).getTime() / 1000); // A time that the clocks skip becomes the one that is really used.
let asking = ''; // The kind of range whose fields are open
function rangeBar() {
  const extra = el('div', { class: 'row tight extra' }), tabs = Object.entries(T.ranges).sort((a, b) => ORDER.indexOf(a[0]) - ORDER.indexOf(b[0])).map(([k, name]) => el('button', { type: 'button', 'aria-pressed': String((asking || range.kind) === k), onclick: () => { if (k !== 'span' && k !== 'days') { asking = ''; return setRange({ kind: k }); } asking = k; for (const b of tabs) b.setAttribute('aria-pressed', String(b.textContent === name)); fields(); } }, name));
  function fields() {
    const k = asking || range.kind, [a, b] = span();
    if (k === 'span') { const from = el('input', { type: 'datetime-local', 'aria-label': T.from, value: range.from || localInput(a) }), to = el('input', { type: 'datetime-local', 'aria-label': T.to, value: range.to || localInput(b) }); extra.replaceChildren(from, '–', to, el('button', { type: 'button', onclick: () => { asking = ''; return setRange({ kind: 'span', from: realTime(from.value), to: realTime(to.value) }); } }, T.apply)); }
    else if (k === 'days') { const n = el('input', { type: 'number', min: '1', max: '366', 'aria-label': T.daysBack, value: range.days }), done = () => { const v = Math.round(+n.value); if (!(v >= 1 && v <= 366)) return toast(T.rangeBad); asking = ''; return setRange({ kind: 'days', days: v }); }; n.onkeydown = e => { if (e.key === 'Enter') done(); }; extra.replaceChildren(n, el('button', { type: 'button', onclick: done }, T.apply)); }
    else extra.replaceChildren();
  }
  fields();
  return el('div', { class: 'row' }, el('div', { class: 'tabs', role: 'group', 'aria-label': T.rangeName }, tabs), extra);
}
const ORDER = ['today', 'yesterday', '7', '30', 'span', 'days'];
const rangeName = () => range.kind === 'days' ? T.ranges[7].replace('7', range.days) : range.kind === 'span' ? T.ranges.span : T.ranges[range.kind];

const NS = 'http://www.w3.org/2000/svg', svg = (tag, props) => { const n = document.createElementNS(NS, tag); for (const k in props) n.setAttribute(k, props[k]); return n; };

// The cards
const stat = (label, value) => el('div', { class: 'stat' }, el('small', {}, label), el('b', {}, value));
const isLong = r => !r.length || r.length >= DAY, usedText = u => u ? num(u.used) + '%' : '—';
const colon = () => tight() ? '：' : ': ', alarming = mood => ['danger', 'critical', 'empty'].includes(mood);
// The usage page has the bars. This one shows what was used and when it runs out.
function limitRow(r, live, main) {
  if (r.state === 'gone') return el('div', { class: 'window' }, el('div', { class: 'row top' }, el('b', {}, say(r.name)), !r.empty && el('span', { class: 'big' }, '∞')), el('small', {}, r.empty ? T.goneEmpty : T.goneLimit));
  const due = r.resets_at && stampOf(r.resets_at), over = due && r.runs_out && r.runs_out < due, used = T.usedRange(rangeName()) + colon() + usedText(r.used);
  return el('div', { class: 'window' }, el('div', { class: 'row top' }, el('b', {}, say(r.name)), el('span', { class: 'big' + (live && alarming(r.mood) ? ' low' : '') }, num(r.value) + '%')),
    live && el('small', {}, r.resets_at ? resets(r) : T.noReset),
    live && r.runs_out && el('small', { class: over ? 'strong' : '' }, over ? MOOD[r.mood] + ' ' : '', [T.runsAt(when(r.runs_out)), due && (over ? T.early(dur(due - r.runs_out)) : T.late), r.rough && T.rough].filter(Boolean).join(' · ')),
    r !== main && el('small', {}, isLong(r) ? `${used} · ${T.period}${colon()}${num(r.period)}%` : used),
    live && range.kind !== 'today' && isLong(r) && r.today && el('small', {}, T.todayUsed(num(r.today.used) + '%', clockTime(r.at))));
}
const balanceRow = (r, live) => el('div', { class: 'window' }, el('div', { class: 'row top' }, el('b', {}, say(r.name)), el('span', { class: 'big' }, money(r.value), el('small', {}, ' ' + r.unit))),
  live && el('small', { class: 'strong' }, r.days_left ? T.daysLeft(num(r.days_left)) : T.noUse),
  r.used && [el('div', { class: 'stats' }, stat(T.spentSeen, money(r.used.used)), stat(T.addedSeen, money(r.used.added))), r.net !== null && el('small', {}, T.net + colon() + money(r.net))]);
function trackCards(q, data) {
  const m = member(q.id), cards = [['percent', T.planPart], ['amount', T.walletPart]].map(([kind, title]) => {
    const rows = q.rows.filter(r => r.kind === kind && (kind!=='amount' || r.state!=='gone')); if (!rows.length) return null;
    const mood = data.live && q.moods?.[kind], seen = Math.max(...rows.map(r => r.at || 0)), plan = kind === 'percent';
    const main = plan && rows.find(r => r.state !== 'gone' && isLong(r));
    // The time of the last reading is at the top of the page. A card repeats it only if its own is older.
    const notes = [seen > 0 && (!data.live || data.last - seen > 120) && T.lastRead(when(seen)), rows.some(r => r.used?.partial) && T.partialShort].filter(Boolean).join(' · ');
    return el('section', { class: 'card edge' + (alarming(mood) ? ' alarm' : '') }, el('div', { class: 'row' }, face(m), el('div', {}, el('h2', {}, q.family ? m.name+' · '+q.family : m.name), el('small', {}, title)), el('span', { class: 'push' }, data.live && formIssue(q.id) || (q.old && data.live ? el('span', { class: 'mood watch' }, '⏳ ' + T.stale) : badge(mood) || data.live && walletBadge(rows)))), data.live && state.changes?.pending[q.id] && el('small', {}, T.formOld), q.error && data.live && el('p', { class: 'error' }, say(q.error)),
      main && rows.length > 1 && el('small', { class: 'part' }, T.limitOf(say(main.name))),
      main && el('div', { class: 'stats' }, stat(T.usedRange(rangeName()), usedText(main.used)), stat(T.period, num(main.period) + '%')),
      notes && el('small', { title: T.partial }, notes),
      plan && el('small', { class: 'part' }, data.live ? T.leftNow : T.leftEnd),
      rows.map(r => plan ? limitRow(r, data.live, main) : balanceRow(r, data.live)));
  }).filter(Boolean);
  if (!cards.length) cards.push(el('section', { class: 'card edge off' }, el('div', { class: 'row' }, face(m), el('h2', {}, m.name), data.live && el('span', { class: 'push' }, formIssue(q.id))), q.error && el('p', { class: 'error' }, say(q.error)), el('p', { class: 'small' }, reasonFor(q) || (q.error ? '' : T.noReadings))));
  for (const c of cards) if (m.color) c.style.setProperty('--fg', m.color);
  return cards;
}
const seriesName = key => { const i = key.indexOf('/'); return `${member(key.slice(0, i)).name} · ${say(key.slice(i + 1))}`; };
function trackTable(rows, members) {
  const kinds = new Map(members.flatMap(q => q.rows.map(r => [`${q.id}/${r.name}`, r]))), names = [...kinds.keys()].filter(k => rows.some(r => k in r.values)), text = (k, v) => kinds.get(k).kind === 'percent' ? num(v) + '%' : money(v);
  if (!rows.length) return el('p', { class: 'small' }, T.noReadings);
  return el('div', { class: 'sheet', tabindex: '0' }, el('table', {}, el('thead', {}, el('tr', {}, el('th', {}, T.time), el('th', {}, T.status), names.map(k => el('th', {}, seriesName(k))))),
    el('tbody', {}, rows.map(r => { const bad = Object.entries(r.errors); return el('tr', {}, el('td', {}, when(r.at)), el('td', { class: bad.length ? 'error' : '', title: bad.map(([id, e]) => `${member(id).name}: ${say(e)}`).join('\n') }, bad.length ? T.failedFor(bad.map(([id]) => member(id).name).join(T.comma)) : T.sources[r.source] || '—'),
      names.map(k => { const v = r.values[k]; return el('td', {}, v ? [text(k, v[0]), v[1] ? el('small', {}, ` ${v[1] > 0 ? '+' : '−'}${text(k, Math.abs(v[1]))}`) : null] : '—'); })); }))));
}
async function saveCsv() {
  const [a, b] = span(), { csv } = await api(`quota.csv?from=${a}&to=${b}${accountQuery()}`), url = URL.createObjectURL(new Blob(['\ufeff' + csv], { type: 'text/csv' })), link = el('a', { href: url, download: `usage-${localInput(a).slice(0, 10)}.csv` });
  document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 10000);
}
async function track() {
  const [a, b] = span(), data = await api(`quota?from=${a}&to=${b}${accountQuery()}`), set = data.settings, cover = data.coverage, percent = v => num(v * 100), next = data.next;
  const change = name => act(async e => { if(name==='quota_minutes' && (!e.currentTarget.value || !e.currentTarget.checkValidity())) { if(e.currentTarget.value)e.currentTarget.reportValidity();return; } await api('quota/settings', { [name]: name === 'quota_auto' ? e.currentTarget.checked : +e.currentTarget.value }); document.activeElement?.blur(); await reload(); });
  const pick = (name, values, text) => el('select', { onchange: change(name) }, options([...new Set([...values, set[name]])].sort((x, y) => x - y).map(v => [v, text(v)]), set[name]));
  const charts = data.members.flatMap(q => q.rows.filter(r => r.points?.some(Boolean) && (r.state !== 'gone' || r.old)).map(r => [q, r]));
  const word = next && (next.source === 'reset' ? T.beforeReset(next.who.map(id => member(id).name).join(T.comma)) : next.source === 'retry' ? T.retry : '');
  return el('div', { class: 'page broad track' }, el('div', { class: 'row trackHead' }, rangeBar(),
      el('button',{type:'button',class:'backUsage push',onclick:()=>go('usage')},icon('chevron'),T.backUsage)),
    accountsPanel(data),
    el('section', { class: 'card pulse' }, el('div', { class: 'row' }, el('label', { class: 'check switch' }, el('input', { type: 'checkbox', role: 'switch', checked: set.quota_auto, onchange: change('quota_auto') }), set.quota_auto ? T.autoOn : T.autoOff),
      el('small', {}, [data.last ? T.lastRead(T.ago(dur(Math.max(60, data.now - data.last)))) : T.neverRead, data.live && T.nextRead(next ? clockTime(next.at) : '—'), word].filter(Boolean).join(' · ')),
      el('small', { title: T.coverageWhy }, T.coverageText(dur(cover.open), percent(cover.share), cover.count, cover.failed, percent(cover.count ? cover.failed / cover.count : 0))),
      el('span', { class: 'push' }, button('sync', T.refreshUsage, refreshUsage, 'soft')),
      el('details', {}, el('summary', {}, T.trackSet), el('div', { class: 'fields' }, el('label', {}, el('span', {}, T.every), el('input',{type:'number',min:5,max:240,step:1,value:set.quota_minutes,onchange:change('quota_minutes')})), el('label', {}, el('span', {}, T.lowAt), pick('quota_low', [5, 10, 20, 30, 50], v => v + '%')), el('label', {}, el('span', {}, T.basis), pick('quota_basis', [0, 24, 72], v => T.basisNames[v] || dur(v * 3600))))))),
    data.members.length ? el('div', { class: 'cards' }, [...data.members].sort((x, y) => !x.rows.length - !y.rows.length).flatMap(q => quotaGroups(q).flatMap(group=>trackCards(group,data)))) : el('p', { class: 'lead' }, T.usageEmpty),
    charts.length > 0 && overview(data,charts),
    el('section', { class: 'card' }, el('div', { class: 'row top' }, el('h2', {}, T.tableHead), el('button', { type: 'button', onclick: act(saveCsv) }, T.csv)), pagedTable(data)));
}

const viewing={}, accountQuery=()=> '&accounts='+encodeURIComponent(JSON.stringify(viewing));
function accountsPanel(data) {
  if(!data.accounts)return null;
  const {known,active,pending}=data.accounts, panel=el('div',{class:'accounts'});
  for(const [who,labels] of Object.entries(known)) {
    const select=el('select',{onchange:e=>{viewing[who]=e.target.value;reload();}},
      options(labels.map(l=>[l,(l||T.firstAccount)+(l===(active[who]||'')?' ●':'')]),viewing[who]??active[who]??''));
    panel.append(el('label',{},member(who).name+' · '+T.account+' ',select));
  }
  for(const [who,item] of Object.entries(pending)) {
    if(!state.members.some(m=>m.id===who))continue;
    panel.append(el('div',{class:'card usageChange'},el('div',{},el('b',{},accountName(who,data.accounts)+' · '+T.changeTodo),changeLines(item)),
      chipBtn(T.changeAnswer,()=>usageQuestion(who,data.accounts),'primary')));
  }
  return panel.children.length?panel:null;
}
// What happened to the usage? The hub holds new readings back until the user has answered.
const accountName=(who,all)=>member(who).name+(all.known[who]?.length>1?' · '+(all.active[who]||T.firstAccount):'');
// The names or units of a member's usage have changed, so its card shows the values from before.
const formIssue=who=>state.changes?.pending[who]?.form&&el('button',{type:'button',class:'mood danger',title:T.changeAnswer,onclick:()=>usageQuestion(who,state.changes)},'⚠ '+T.formIssue);
function changeLines(item,name=say) {
  const amount=r=>num(r.value)+(r.kind==='percent'?'%':' '+(r.unit||''));
  const alike=item.why.some(w=>w.kind==='limits'&&w.before.some(a=>w.after.some(b=>say(a)===say(b)))), names=x=>alike?x:name(x); // Two names can read the same in the user's language.
  const text=w=>w.kind==='plan'?T.planFrom(w.before,w.after):w.kind==='window'?(w.on?T.limitNew:T.limitGone)(name(w.name)):
    w.kind==='limits'?T.limitsNew(w.before.map(names).join(T.comma),w.after.map(names).join(T.comma)):
    w.kind==='unit'?name(w.name)+' · '+w.units.map((u,i)=>num([w.before,w.after][i])+(u?' '+u:'%')).join(' → '):
    w.unit?name(w.name)+' · '+num(w.before)+' → '+num(w.after)+' '+w.unit:
    name(w.name)+' · '+num(w.before)+'% → '+num(w.after)+'%'+(w.kind==='moved'?' · '+T.dueMoved(when(w.due),when(w.reset)):w.kind==='jump'&&w.due?' · '+T.dueWas(when(w.due)):'');
  return el('ul',{class:'changes'},(item.why.length?item.why.map(text):item.rows.map(r=>name(r.name)+' · '+amount(r))).map(x=>el('li',{},x)));
}
let usageAsk=null, claimed=null, prompting=false;
function usageQuestion(who,all) {
  let answered=false,close; const item=all.pending[who], name=el('input',{type:'text',maxlength:'40',placeholder:T.accountHint,'aria-label':T.accountHint});
  const send=(reason,account)=>act(async()=>{
    try { await api('quota/account',{member:who,at:item.at,reason,account}); } catch(e) { if(e.status!==409)throw e; answered=true; close(); await reload(); throw e; } // What was typed stays, unless the question is already answered.
    answered=true; close(); delete viewing[who];
    const read=reason==='form'?await api('quota/refresh',{member:who}).catch(e=>({error:e.message})):{};
    await reload(); if(read.error)toast(say(read.error)); // It has to work again before anyone relies on it.
  });
  const choice=(text,fn)=>el('button',{type:'button',onclick:fn},text), now=all.active[who]||'';
  const targets=el('div',{class:'targets',hidden:true},(all.known[who]||['']).filter(x=>x!==now).map(x=>choice(x||T.firstAccount,send('switch',x))),
    el('div',{class:'row'},name,chipBtn(T.newAccount,async()=>{ if(!name.value.trim())return name.focus(); await send('switch',name.value.trim())(); })),el('small',{},T.accountNote));
  const other=el('button',{type:'button','aria-expanded':'false',onclick:()=>{targets.hidden=!targets.hidden;other.setAttribute('aria-expanded',String(!targets.hidden));}});
  // A balance has no reset and no plan. Older entries don't say what changed.
  const form=item.why.some(w=>['limits','unit'].includes(w.kind)), rest=item.why.filter(w=>!['limits','unit'].includes(w.kind)), money=rest.length?rest.every(w=>w.unit):!form&&item.rows.length>0&&item.rows.every(r=>r.kind==='amount');
  const less=money&&rest.length>0&&rest.every(w=>w.after<w.before), more=money&&!less||rest.some(w=>w.unit&&w.after>w.before);
  const reasons=[...(form?[['form',T.becauseForm]]:[]),...(form&&!rest.length||money?[]:[['reset',T.becauseReset]]),...(money?[]:[['plan',T.becausePlan]]),...(more?[['topup',T.becauseTopup]]:[]),...(less?[['normal',T.becauseSpent]]:[])];
  other.textContent=(reasons.length+1)+'　'+T.becauseSwitch;
  close=openAlone((form?T.formAsk:money?T.balanceAsk:T.changeAsk)(accountName(who,all)),[el('p',{class:'small'},when(item.at)+' · '+T.changeHeld),changeLines(item),
    form&&el('div',{class:'formHelp'},el('p',{},T.formHelp),el('button',{type:'button',class:'primary',onclick:e=>copy(T.formPrompt(state.folder,`${member(who).name} (id: ${who})`,[...changeLines(item,x=>x).children].map(x=>x.textContent).join('; ')))(e)},T.formCopy)),
    el('div',{class:'choices'},reasons.map(([k,text],i)=>choice((i+1)+'　'+text,send(k))),other,targets),
    el('div',{class:'row'},!less&&el('button',{type:'button',class:'link',onclick:send('normal')},form?T.formFine:T.becauseNormal),el('button',{type:'button',class:'link push',onclick:closeSheet},T.changeLater)),
    item.more>0&&el('p',{class:'small'},T.changeMore(item.more)+(item.form&&!form?' · ⚠ '+T.formIssue:''))],
    // Left for later. It has been seen, so it doesn't open by itself again.
    ()=>{ usageAsk=null; if(!answered&&all.pending[who]?.at===item.at)api('quota/prompt',{member:who,at:item.at}).catch(()=>{}); },
    ()=>{ usageAsk=null; claimed={member:who,at:item.at}; });
  usageAsk={who,at:item.at,close,writing:()=>name.value.trim()};
}
// It asks by itself like the news about models, and never at the same time. Whichever comes second waits until the first is closed.
async function askUsage() {
  if(!state.changes)return;
  const now=who=>state.changes.pending[who]?.at;
  if(usageAsk&&now(usageAsk.who)!==usageAsk.at&&!usageAsk.writing())usageAsk.close(); // Answered in another window
  if(usageAsk||!quiet())return;
  if(prompting)return; // Two looks at the same time would each use up a question.
  // Only the window in front asks. Nobody may be looking at another one.
  if(!claimed&&state.changes.ask&&document.hasFocus?.()!==false){prompting=true;try{const found=await api('quota/prompt',{});if(found.member){claimed=found;if(found.changes)state.changes=found.changes;}}finally{prompting=false;}}
  if(!claimed||!quiet())return; // Something else may have opened in the meantime.
  const {member:who,at}=claimed;claimed=null;
  if(now(who)===at)usageQuestion(who,state.changes);
}
let showReading=()=>{}, quotaFilter=0, cumulative=false;
const hiddenLines=new Set();
function chartPoints(row,cashDown,table,id) {
  if(cashDown && table?.length) {
    const exact=new Map();
    let decline=0;
    for(let i=table.length-1;i>=0;i--) {
      const r=table[i], value=r.values[id];
      if(!value)continue;
      if(value[2]!==0)decline+=Math.max(0,-(value[1]||0)); // 0: part of it is from before the range.
      exact.set(r.at,decline);
    }
    return row.points.map(p=>p && [p[0],exact.get(p[0])||0]);
  }
  let last=null,used=0;
  return row.points.map(p=>{
    if(!p)return null;
    if(last!=null)used+=Math.max(0,last-p[1]);
    last=p[1];return [p[0],cashDown?used:p[1]];
  });
}
let dailyOverview=false;
function dayBars(series,unit,data) {
  const days=[...new Set(series.flatMap(s=>Object.keys(s.row.days||{})))].sort();
  if(!days.length)return el('p',{},T.noReadings);
  const max=Math.max(.0001,...series.flatMap(s=>Object.values(s.row.days||{})));
  const graph=svg('svg',{viewBox:'0 0 1000 200',preserveAspectRatio:'none'});
  const detail=el('small',{class:'chartDetail'}),width=1000/days.length,step=width*.86/series.length;
  for(const tick of [0,.25,.5,.75,1])graph.append(svg('line',{class:'rule',x1:0,x2:1000,y1:194-188*tick,y2:194-188*tick}));
  days.forEach((date,i)=>series.forEach((s,j)=>{
    const amount=s.row.days?.[date];
    if(amount==null)return;
    const height=188*amount/max;
    const bar=svg('rect',{x:width*(i+.07)+step*(j+.05),y:194-height,width:step*.9,height:Math.max(height,1),fill:s.color});
    const label=[s.label,date,num(amount)+' '+unit].join(' · ');
    const title=svg('title',{});title.textContent=label;bar.append(title);
    bar.onpointerenter=()=>{detail.textContent=label;};
    bar.onclick=()=>{
      const reading=data.table.find(r=>r.values[s.id] && localInput(r.at).slice(0,10)===date);
      if(reading)showReading(reading.at);
    };
    graph.append(bar);
  }));
  return el('div',{},el('div',{class:'chart overview byDay'},graph),
    el('div',{class:'ends small'},el('span',{},days[0]),el('span',{},'0 – '+num(max)+' '+unit),el('span',{},days.length>1?days.at(-1):'')),detail);
}
function overview(data,charts) {
  const box=el('div',{class:'overviewGroup'}), palette=['#168779','#5777ea','#de772b','#a35bd2','#cf4773','#679444'];
  const places={}, colors=new Map(charts.map(([q,r])=>{const u=r.kind==='percent'?'%':r.unit;places[u]=(places[u]??-1)+1;return [r,palette[places[u]%palette.length]];}));
  function draw() {
    const groups=new Map();
    for(const [member,row] of charts) {
      const unit=row.kind==='percent'?'%':row.unit;
      if(unit==='%' && quotaFilter && row.length!==quotaFilter) continue;
      if(!groups.has(unit))groups.set(unit,[]);
      groups.get(unit).push({member,row,label:member.name+' · '+say(row.name),id:member.id+'/'+row.name});
    }
    box.replaceChildren();
    for(const [unit,rows] of groups) {
      const cash=unit!=='%',series=rows.map(r=>({...r,color:colors.get(r.row),points:chartPoints(r.row,cash&&cumulative,data.table,r.id)}));
      const visible=series.filter(s=>!hiddenLines.has(s.id));
      const max=cash?visible.reduce((a,s)=>Math.max(a,...s.points.filter(Boolean).map(p=>p[1])),0)||1:100;
      const area=svg('svg',{viewBox:'0 0 1000 200',preserveAspectRatio:'none'}), graph=el('div',{class:'chart overview'},area);
      const x=t=>Math.max(0,(t-data.since)/Math.max(1,data.until-data.since)*1000),y=v=>194-v/max*188;
      const legend=el('div',{class:'tools'},series.map(s=>{
        const tag=chipBtn(s.label,()=>{if(hiddenLines.has(s.id))hiddenLines.delete(s.id);else hiddenLines.add(s.id);draw();});
        tag.style.setProperty('--mark',s.color);tag.classList.add('legend');tag.setAttribute('aria-pressed',String(!hiddenLines.has(s.id)));return tag;
      }));
      if(dailyOverview) {
        box.append(el('h3',{},T.daily+' · '+unit), legend, dayBars(visible,unit,data));
        continue;
      }
      for(const tick of [0,.25,.5,.75,1]) area.append(svg('line',{class:'rule',x1:0,x2:1000,y1:y(tick*max),y2:y(tick*max)}));
      for(const s of visible){
        let d='',on=false;
        for(const p of s.points) {
          if(!p){on=false;continue;}
          d+=on?'H'+x(p[0])+'V'+y(p[1]):'M'+x(p[0])+' '+y(p[1])+'h.1';on=true;
        }
        area.append(svg('path',{d,stroke:s.color,fill:'none','stroke-width':2,'vector-effect':'non-scaling-stroke'}));
        const points=s.points.filter(p=>p && p[0]>=data.since);
        for(let i=0;i<points.length;i++) {
          if(i!==points.length-1 && i%Math.ceil(points.length/100))continue;
          const [at,v]=points[i],dot=svg('circle',{cx:x(at),cy:y(v),r:points.length<30?3:2,fill:s.color});
          dot.onclick=e=>{e.stopPropagation();showReading(at);};
          area.append(dot);
        }
      }
      const events=(data.events||[]).filter(e=>!e.member||visible.some(s=>s.member.id===e.member&&(!e.name||s.row.name===e.name)));
      for(const e of events) {
        const line=svg('line',{x1:x(e.at),x2:x(e.at),y1:0,y2:200,stroke:({reset:'#168779',suspected:'#dc8b28',failed:'#c34c44',off:'#9d70c6'})[e.reason]||'#879491','stroke-dasharray':e.reason==='reset'?'0':'5 5','stroke-width':2});
        const title=svg('title',{});title.textContent=T[e.reason+'Mark']+' · '+when(e.at);line.append(title);area.append(line);
      }
      const detail=el('small',{class:'chartDetail'});
      function nearest(e) {
        const rect=area.getBoundingClientRect(), pos=(e.clientX-rect.left)/rect.width*1000,level=(e.clientY-rect.top)/rect.height*200;
        let best=null,score=Infinity;
        for(const s of visible) for(const p of s.points) if(p) {
          const delta=Math.abs(x(p[0])-pos)+Math.abs(y(p[1])-level)*.35;
          if(delta<score){score=delta;best={s,p};}
        }
        return best;
      }
      graph.onpointermove=e=>{const hit=nearest(e);if(hit)detail.textContent=[hit.s.label,when(hit.p[0]),num(hit.p[1])+' '+unit].join(' · ');};
      graph.onclick=e=>{const hit=nearest(e);if(hit)showReading(hit.p[0]);};
      box.append(el('h3',{},cash?(cumulative?T.decline:T.cash)+' · '+unit:T.overview+' · %'),legend,graph,
        el('div',{class:'ends small'},el('span',{},when(data.since)),el('span',{},'0 – '+num(max)+' '+unit),el('span',{},when(data.until))),detail,
        el('div',{class:'tools'},[...new Set(events.map(e=>e.reason))].map(reason=>chipBtn(T[reason+'Mark']+' × '+events.filter(e=>e.reason===reason).length,()=>{
          const matches=events.filter(e=>e.reason===reason);openSheet(T[reason+'Mark'],matches.map(e=>chipBtn((e.member?member(e.member).name+' · ':'')+when(e.at),()=>{closeSheet();showReading(e.at);})));
        }))));
    }
    if(!groups.size)box.append(el('p',{},T.noReadings));
    else if(!dailyOverview)box.append(el('small',{},T.gapNote));
  }
  const filters=el('select',{onchange:e=>{quotaFilter=+e.target.value;draw();}},options([[0,T.allWindows],[7*DAY,T.weeklyOnly],[18000,T.shortOnly]],quotaFilter));
  const balances=el('select',{onchange:e=>{cumulative=e.target.value==='1';draw();}},options([['0',T.cash],['1',T.decline]],+cumulative));
  const mode=chipBtn(dailyOverview?T.trend:T.daily,()=>{
    dailyOverview=!dailyOverview;
    balances.hidden=dailyOverview;
    mode.textContent=dailyOverview?T.trend:T.daily;
    draw();
  });
  balances.hidden=dailyOverview;
  draw();
  return el('section',{class:'card'},el('div',{class:'row'},filters,charts.some(([,r])=>r.kind!=='percent')&&balances,mode),box);
}
function pagedTable(data) {
  const body=el('div'),hide=el('input',{type:'checkbox'}),more=chipBtn(T.loadMore,()=>{count+=75;draw();});
  let count=75;
  function draw() {
    const rows=data.table.filter(r=>!hide.checked||Object.keys(r.errors).length||Object.values(r.values).some(v=>v[1]!==0));
    body.replaceChildren(trackTable(rows.slice(0,count),data.members));more.hidden=rows.length<=count;
  }
  hide.onchange=()=>{count=75;draw();};
  showReading=at=>{
    if(!data.table.length)return;
    hide.checked=false;
    const i=data.table.reduce((best,r,j)=>Math.abs(r.at-at)<Math.abs(data.table[best].at-at)?j:best,0);
    count=Math.max(count,i+1);draw();
    const row=body.querySelectorAll('tbody tr')[i];
    row?.classList.add('activeReading');row?.scrollIntoView({block:'center'});
  };
  draw();return el('div',{},el('label',{class:'check'},hide,T.hideSame),body,more);
}
