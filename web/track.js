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
// Balances get no "enough". Whether a sum of money is enough depends on what the user has in mind.
const walletMood = (mood, rows) => mood === 'fine' ? walletBadge(rows) : badge(mood) || walletBadge(rows);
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
  const priority=name=>!name ? 0 : /^Claude (&|and) GPT$/.test(name) ? 2 : 1;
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
      formIssue(id)||(q?.old?el('span',{class:'mood watch'},T.stale):q && (q.moods?.percent?badge(q.mood):walletMood(q.mood,q.rows)))),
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
  if (r.state === 'gone') return el('div', { class: 'window limit' }, el('div', { class: 'row top' }, el('b', {}, say(r.name)), !r.empty && el('span', { class: 'big' }, '∞')), el('small', {}, r.empty ? T.goneEmpty : T.goneLimit));
  const due = r.resets_at && stampOf(r.resets_at), over = due && r.runs_out && r.runs_out < due, used = T.usedRange(rangeName()) + colon() + usedText(r.used);
  return el('div', { class: 'window limit' }, el('div', { class: 'row top' }, el('b', {}, say(r.name)), el('span', { class: 'big' + (live && alarming(r.mood) ? ' low' : '') }, num(r.value) + '%')),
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
    const card = el('section', { class: 'card edge' + (alarming(mood) ? ' alarm' : '') }, el('div', { class: 'row' }, face(m), el('div', {}, el('h2', {}, q.family ? m.name+' · '+q.family : m.name), el('small', {}, title)), el('span', { class: 'push' }, data.live && formIssue(q.id) || (q.old && data.live ? el('span', { class: 'mood watch' }, '⏳ ' + T.stale) : plan ? badge(mood) : data.live && walletMood(mood, rows)))), data.live && state.changes?.pending[q.id] && el('small', {}, T.formOld), q.error && data.live && el('p', { class: 'error' }, say(q.error)),
      main && el('small', { class: 'part' }, T.limitOf(say(main.name))), // Also on a card with one limit, so the cards next to each other line up.
      main && el('div', { class: 'stats' }, stat(T.usedRange(rangeName()), usedText(main.used)), stat(T.period, num(main.period) + '%')),
      (notes || main) && el('small', { class: 'gapLine', title: notes ? T.partial : '' }, notes), // Its line stays free, so the cards next to each other line up.
      plan && el('small', { class: 'part' }, data.live ? T.leftNow : T.leftEnd),
      rows.map(r => plan ? limitRow(r, data.live, main) : balanceRow(r, data.live)));
    card.wallet = !plan;
    return card;
  }).filter(Boolean);
  if (!cards.length) cards.push(el('section', { class: 'card edge off' }, el('div', { class: 'row' }, face(m), el('h2', {}, m.name), data.live && el('span', { class: 'push' }, formIssue(q.id))), q.error && el('p', { class: 'error' }, say(q.error)), el('p', { class: 'small' }, reasonFor(q) || (q.error ? '' : T.noReadings))));
  for (const c of cards) if (m.color) c.style.setProperty('--fg', m.color);
  return cards;
}
// Plans first. Balances have less to show, so they get a row of their own.
function cardRows(data) {
  const cards = [...data.members].sort((x, y) => !x.rows.length - !y.rows.length).flatMap(q => quotaGroups(q).flatMap(group => trackCards(group, data)));
  return [cards.filter(c => !c.wallet), cards.filter(c => c.wallet)].filter(x => x.length).map(x => el('div', { class: 'cards' }, x));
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
  if (!charts.some(([, r]) => r.kind === 'percent')) quotaFilter = 0; // Without a chart nobody could change what the table shows.
  const word = next && (next.source === 'reset' ? T.beforeReset(next.who.map(id => member(id).name).join(T.comma)) : next.source === 'retry' ? T.retry : '');
  return el('div', { class: 'page broad track' }, el('div', { class: 'row trackHead' }, rangeBar(),
      el('button',{type:'button',class:'backUsage push',onclick:()=>go('usage')},icon('chevron'),T.backUsage)),
    accountsPanel(data),
    el('section', { class: 'card pulse' }, el('div', { class: 'row' }, el('label', { class: 'check switch' }, el('input', { type: 'checkbox', role: 'switch', checked: set.quota_auto, onchange: change('quota_auto') }), set.quota_auto ? T.autoOn : T.autoOff),
      el('small', {}, [data.last ? T.lastRead(T.ago(dur(Math.max(60, data.now - data.last)))) : T.neverRead, data.live && T.nextRead(next ? clockTime(next.at) : '—'), word].filter(Boolean).join(' · ')),
      el('small', { title: T.coverageWhy }, T.coverageText(dur(cover.open), percent(cover.share), cover.count, cover.failed, percent(cover.count ? cover.failed / cover.count : 0))),
      el('span', { class: 'push' }, button('sync', T.refreshUsage, refreshUsage, 'soft')),
      el('details', {}, el('summary', {}, T.trackSet), el('div', { class: 'fields' }, el('label', {}, el('span', {}, T.every), el('input',{type:'number',min:5,max:240,step:1,value:set.quota_minutes,onchange:change('quota_minutes')})), el('label', {}, el('span', {}, T.lowAt), pick('quota_low', [5, 10, 20, 30, 50], v => v + '%')), el('label', {}, el('span', {}, T.basis), pick('quota_basis', [0, 24, 72], v => T.basisNames[v] || dur(v * 3600))))))),
    data.members.length ? cardRows(data) : el('p', { class: 'lead' }, T.usageEmpty),
    charts.length > 0 && overview(data,charts),
    readingsCard(data));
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
  const form=item.why.some(w=>['limits','unit'].includes(w.kind)), rest=item.why.filter(w=>!['limits','unit'].includes(w.kind));
  const reasons=[...(form?[['form',T.becauseForm]]:[]),...(form&&!rest.length?[]:[['reset',T.becauseReset]]),['plan',T.becausePlan]];
  other.textContent=(reasons.length+1)+'　'+T.becauseSwitch;
  close=openAlone((form?T.formAsk:T.changeAsk)(accountName(who,all)),[el('p',{class:'small'},when(item.at)+' · '+T.changeHeld),changeLines(item),
    form&&el('div',{class:'formHelp'},el('p',{},T.formHelp),el('button',{type:'button',class:'primary',onclick:e=>copy(T.formPrompt(state.folder,`${member(who).name} (id: ${who})`,[...changeLines(item,x=>x).children].map(x=>x.textContent).join('; ')))(e)},T.formCopy)),
    el('div',{class:'choices'},reasons.map(([k,text],i)=>choice((i+1)+'　'+text,send(k))),other,targets),
    el('div',{class:'row'},el('button',{type:'button',class:'link',onclick:send('normal')},form?T.formFine:T.becauseNormal),el('button',{type:'button',class:'link push',onclick:closeSheet},T.changeLater)),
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
// The charts and the table below them. One look for all of them: a color for each assistant, a dash for short limits.
let showReading=()=>{}, drawTable=()=>{}, quotaFilter=7*DAY, cumulative=false, dailyOverview=false;
const hiddenLines=new Set(), plots=new Set();
const PALETTE=['#168779','#5777ea','#de772b','#a35bd2','#cf4773','#679444'];
const FRAME={h:356,l:52,r:20,t:22,b:31};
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
// Limits of one assistant share its color. A second pool, such as the other models of Antigravity, gets a lighter one.
function lineColors(charts) {
  const seen=new Map(), order=new Map(), colors=new Map();
  for(const [q,r] of charts) {
    if(!order.has(q.id))order.set(q.id,order.size);
    const key=q.id+'/'+r.kind+'/'+(r.length||r.unit||''), nth=seen.get(key)||0; seen.set(key,nth+1);
    const base=`color-mix(in srgb,${member(q.id).color||PALETTE[order.get(q.id)%PALETTE.length]} var(--chart-keep),#fff)`;
    colors.set(r,nth?`color-mix(in srgb,${base} ${Math.max(35,60-nth*12)}%,var(--chart-far))`:base);
  }
  return colors;
}
const barColor=s=>dailyOverview&&!quotaFilter&&s.unit==='%'&&s.row.length&&s.row.length<7*DAY?`color-mix(in srgb,${s.color} 50%,var(--card))`:s.color; // Short limits are lighter, as they have no dash here
const dashOf=s=>s.row.kind!=='percent'||!s.row.length||s.row.length>=7*DAY?'':s.row.length===18000?'6 4':'1.5 4';
function pieces(points) { // The parts of a line between two gaps
  const out=[[]];
  for(const p of points) if(p)out.at(-1).push(p); else if(out.at(-1).length)out.push([]);
  return out.filter(x=>x.length);
}
function readAt(parts,t) { // The value that was known at a moment, or nothing inside a gap
  for(const part of parts) if(part[0][0]<=t && t<=part.at(-1)[0]) return part.findLast(p=>p[0]<=t);
  return null;
}
function closedTimes(series) { // Where no visible line goes on
  const spans=series.flatMap(s=>s.parts.map(p=>[p[0][0],p.at(-1)[0]])).sort((a,b)=>a[0]-b[0]), out=[];
  let end=null;
  for(const [a,b] of spans) { if(end!=null && a>end)out.push([end,a]); end=Math.max(end??b,b); }
  return out;
}
const textAt=(x,y,anchor,words,cls='')=>{const n=svg('text',{x:x.toFixed(1),y:y.toFixed(1),'text-anchor':anchor,class:cls});n.textContent=words;return n;};
const dayName=date=>new Date(date+'T12:00').toLocaleDateString(LOCALE[lang],{month:'numeric',day:'numeric'});
const axisTime=(t,span)=>[span>DAY*1.1&&new Date(t*1000).toLocaleDateString(LOCALE[lang],{month:'numeric',day:'numeric',timeZone:memory.get('zone')||undefined}),span<=5*DAY&&clockTime(t)].filter(Boolean).join(' ');
function tidyTop(max) { // Four round steps above the highest bar
  const target=Math.max(max*1.05/4,1e-4), unit=10**Math.floor(Math.log10(target));
  return 4*unit*[1,2,2.5,5,10].find(n=>n*unit>=target*.999999);
}
// Percent has one scale. Balances keep their own units: the most common one on the left, the others on the right, without conversion.
function scales(series,daily) {
  if(series.every(s=>s.unit==='%'))return [{units:['%'],min:0,max:daily?tidyTop(Math.max(0,...series.flatMap(s=>Object.values(s.row.days||{})))):100}];
  const count=new Map(); for(const s of series)count.set(s.unit,(count.get(s.unit)||0)+1);
  const units=[...count.keys()].sort((a,b)=>count.get(b)-count.get(a)||(a<b?-1:1));
  return [units.slice(0,1),units.slice(1)].filter(x=>x.length).map(group=>{
    const mine=series.filter(s=>group.includes(s.unit));
    if(daily)return {units:group,min:0,max:tidyTop(Math.max(0,...mine.flatMap(s=>Object.values(s.row.days||{}))))};
    const values=mine.flatMap(s=>s.points.filter(Boolean).map(p=>p[1]));
    let min=Math.min(...values), max=Math.max(...values);
    if(cumulative)return {units:group,min:0,max:tidyTop(max)};
    const room=Math.max((max-min)*.13,Math.abs(max+min)/2*.005,.005);
    return {units:group,min:min-room,max:max+room};
  });
}
function axisText(v,step,unit) {
  const digits=Math.min(4,Math.max(0,Math.ceil(-Math.log10(step)+.3)));
  return v.toLocaleString(LOCALE[lang],{maximumFractionDigits:unit==='%'?Math.min(digits,2):digits,minimumFractionDigits:unit==='%'?0:digits})+(unit==='%'?'%':'');
}
const amountText=(v,unit)=>unit==='%'?num(v)+'%':money(v)+' '+unit;
function frame(axes,width) {
  const box={...FRAME,r:axes.length>1?66:FRAME.r,w:width,l:axes[0].units[0]==='%'?FRAME.l:66}; box.pw=Math.max(80,width-box.l-box.r); box.ph=box.h-box.t-box.b;
  const area=svg('svg',{viewBox:`0 0 ${width} ${box.h}`,width,height:box.h,role:'img'}), y={};
  axes.forEach((a,side)=>{
    const place=v=>box.t+(1-(v-a.min)/(a.max-a.min))*box.ph, step=(a.max-a.min)/4, x=side?box.l+box.pw+8:box.l-8;
    for(const u of a.units)y[u]=place;
    if(a.units[0]!=='%')area.append(textAt(side?width:0,11,side?'end':'start',a.units.join(' / '),'unit'));
    for(let i=0;i<5;i++) {
      const v=a.min+step*i;
      if(!side)area.append(svg('line',{class:'rule',x1:box.l,x2:box.l+box.pw,y1:place(v).toFixed(1),y2:place(v).toFixed(1)}));
      area.append(textAt(x,place(v)+3.5,side?'start':'end',axisText(v,step,a.units[0])));
    }
  });
  return {box,area,y,floor:box.t+box.ph};
}
// The line under the pointer, on both charts at once, and the values at that moment.
function follow(area,box,wrap,plot) {
  const line=svg('line',{class:'cross',y1:box.t,y2:box.t+box.ph,visibility:'hidden'}), tip=el('div',{class:'plotTip',hidden:true});
  area.append(line); wrap.replaceChildren(area,tip);
  plot.cross=x=>{if(x==null)line.setAttribute('visibility','hidden');else{line.setAttribute('x1',x.toFixed(1));line.setAttribute('x2',x.toFixed(1));line.setAttribute('visibility','visible');}};
  plot.off=()=>{plot.cross(null);tip.hidden=true;};
  const clear=()=>{for(const p of plots)p.off();};
  const spot=e=>{const r=area.getBoundingClientRect(),x=(e.clientX-r.left)*box.w/r.width;return x<box.l||x>box.l+box.pw?null:plot.find(x);};
  wrap.onpointermove=e=>{
    const hit=spot(e); if(!hit)return clear();
    for(const p of plots)if(p!==plot)p.off();
    markAt(hit.at,hit.day);
    tip.replaceChildren(el('b',{},hit.title),...hit.rows.map(([s,words,note])=>el('div',{class:'tipRow'},swatch(s,true),el('span',{},s.label),el('b',{},words),note&&el('small',{},note))));
    tip.hidden=false;
    const r=wrap.getBoundingClientRect(),x=e.clientX-r.left,left=x+16+tip.offsetWidth>r.width-6?x-16-tip.offsetWidth:x+16;
    tip.style.left=Math.max(6,left)+'px';tip.style.top=Math.max(6,Math.min(e.clientY-r.top-18,r.height-tip.offsetHeight-8))+'px';
  };
  wrap.onpointerleave=clear;
  wrap.onclick=e=>{const hit=spot(e);if(hit?.reading)showReading(hit.reading);};
}
function markAt(at,day) { for(const p of plots)p.cross?.(at==null?null:p.place(at,day)); }
function swatch(s,dot) {
  const n=svg('svg',{class:'swatch',viewBox:dot?'0 0 8 8':'0 0 23 8',width:dot?8:23,height:8,'aria-hidden':'true'});
  n.append(dot?svg('circle',{cx:4,cy:4,r:3.5,fill:barColor(s)}):dailyOverview?svg('rect',{x:5,y:-1,width:13,height:10,rx:2,fill:barColor(s)})
    :svg('path',{d:'M1 4H22',stroke:s.color,fill:'none','stroke-width':2.3,'stroke-linecap':'round','stroke-dasharray':dashOf(s)||'none'}));
  return n;
}
function trendLines(series,data,width,plot) {
  const axes=scales(series), {box,area,y,floor}=frame(axes,width), plan=axes[0].units[0]==='%';
  const x=t=>box.l+Math.max(0,Math.min(1,(t-data.since)/Math.max(1,data.until-data.since)))*box.pw;
  for(let i=0;i<5;i++) {
    const t=data.since+(data.until-data.since)*i/4;
    area.append(svg('line',{class:'tick',x1:x(t).toFixed(1),x2:x(t).toFixed(1),y1:floor,y2:floor+4}),textAt(x(t),floor+18,i===0?'start':i===4?'end':'middle',axisTime(t,data.until-data.since)));
  }
  const rings=[];
  for(const [a,b] of closedTimes(series)) {
    const from=x(a),size=x(b)-from; if(size<1)continue;
    const failed=(data.events||[]).some(e=>e.reason==='failed'&&e.at>=a&&e.at<=b);
    const part=svg('rect',{class:'closed'+(failed?' failed':''),x:from.toFixed(1),y:box.t,width:size.toFixed(1),height:box.ph}),title=svg('title',{});
    title.textContent=T[failed?'failedMark':'closedMark'];part.append(title);area.append(part);
  }
  for(const e of data.events||[]) {
    const s=series.find(s=>s.member.id===e.member&&(!e.name||s.row.name===e.name));
    if(!s||['closed','failed','off'].includes(e.reason)||e.at<data.since)continue;
    const quiet=e.reason==='reset',line=svg('line',{class:'event'+(quiet?'':' '+(e.reason==='suspected'?'maybe':'other')),x1:x(e.at).toFixed(1),x2:x(e.at).toFixed(1),y1:box.t,y2:floor,...quiet&&{stroke:s.color}}),title=svg('title',{});
    title.textContent=T[e.reason+'Mark']+' · '+when(e.at);line.append(title);area.append(line);
    const p=e.reason==='suspected'&&s.parts.flat().find(p=>p[0]===e.at);
    if(p)rings.push(svg('circle',{class:'ring',cx:x(p[0]).toFixed(1),cy:y[s.unit](p[1]).toFixed(1),r:3.6})); // Says which line it belongs to
  }
  for(const s of series) {
    const spot=p=>[x(p[0]).toFixed(1),y[s.unit](p[1]).toFixed(1)];
    let d='';
    for(const part of s.parts)part.forEach((p,i)=>{const [px,py]=spot(p);d+=i?(plan?`H${px}V${py}`:`L${px} ${py}`):`M${px} ${py}h.1`;});
    area.append(svg('path',{d,stroke:s.color,fill:'none','stroke-width':2.25,'stroke-linejoin':'round','stroke-linecap':'round','stroke-dasharray':dashOf(s)||'none'}));
    if(plan||cumulative)continue;
    const points=s.parts.flat().filter(p=>p[0]>=data.since);
    if(points.length<=200)for(const p of points){const [cx,cy]=spot(p);area.append(svg('circle',{class:'reading',cx,cy,r:2.25,stroke:s.color}));}
    points.forEach((p,i)=>{ // A deposit
      if(!i||!(p[1]-points[i-1][1]>1e-9))return;
      if((data.events||[]).some(e=>e.reason==='plan'&&e.member===s.member.id&&e.at>points[i-1][0]&&e.at<=p[0]))return; // Another plan starts with another balance.
      const [px,py]=spot(p),mark=svg('path',{class:'added',d:`M${px} ${(py-9).toFixed(1)}l5.2 8h-10.400z`,fill:s.color}),title=svg('title',{});
      title.textContent='+'+amountText(p[1]-points[i-1][1],s.unit);mark.append(title);area.append(mark);
    });
  }
  area.append(...rings);
  const times=[...new Set(series.flatMap(s=>s.parts.flat().map(p=>p[0])).filter(t=>t>=data.since))];
  plot.place=t=>x(t);
  plot.find=px=>{
    if(!times.length)return null;
    const t=data.since+(px-box.l)/box.pw*(data.until-data.since), at=times.reduce((a,b)=>Math.abs(b-t)<Math.abs(a-t)?b:a);
    return {at,reading:at,day:localInput(at).slice(0,10),title:when(at),rows:series.map(s=>{const p=readAt(s.parts,at);return [s,p?amountText(p[1],s.unit):'—'];})};
  };
  return {area,box};
}
function dayBars(series,data,width,plot={}) {
  const read=series.flatMap(s=>(s.points||[]).filter(p=>p&&p[0]>=(data.since||0)).map(p=>localInput(p[0]).slice(0,10)));
  const days=[...series.flatMap(s=>Object.keys(s.row.days||{})),...read]; // A day with readings and no use is a zero, not a gap.
  if(!days.length)return null;
  if(data.since)for(const d=new Date(data.since*1000);d/1000<data.until;d.setDate(d.getDate()+1),d.setHours(0,0,0,0))days.push(localInput(d/1000).slice(0,10));
  const all=[...new Set(days)].sort(), axes=scales(series,true), {box,area,y,floor}=frame(axes,width);
  const slot=box.pw/all.length, bar=Math.min(13,slot*.72/series.length), space=series.length>1?Math.min(2,bar*.16):0;
  const labels=new Set([0,.25,.5,.75,1].map(n=>Math.round(n*(all.length-1))));
  all.forEach((date,i)=>{
    let left=box.l+i*slot+(slot-bar*series.length-space*(series.length-1))/2;
    for(const s of series) {
      const amount=s.row.days?.[date], top=amount>0&&y[s.unit](amount);
      if(amount>0) {
        const one=svg('rect',{x:left.toFixed(2),y:Math.min(top,floor-.5).toFixed(1),width:bar.toFixed(2),height:Math.max(.5,floor-top).toFixed(1),rx:Math.min(2,bar/3).toFixed(1),fill:barColor(s)}),title=svg('title',{});
        title.textContent=[s.label,date,amountText(amount,s.unit)].join(' · ');one.append(title);area.append(one);
      }
      left+=bar+space;
    }
    if(labels.has(i))area.append(textAt(box.l+(i+.5)*slot,floor+18,'middle',dayName(date)));
  });
  plot.place=(t,day)=>{const i=all.indexOf(day||localInput(t).slice(0,10));return i<0?null:box.l+(i+.5)*slot;};
  plot.find=px=>{
    const day=all[Math.max(0,Math.min(all.length-1,Math.floor((px-box.l)/slot)))], reading=data.table?.find(r=>localInput(r.at).slice(0,10)===day&&series.some(s=>r.values[s.id]));
    return {at:0,day,reading:reading?.at,title:dayName(day),rows:series.map(s=>[s,s.row.days?.[day]>0?amountText(s.row.days[day],s.unit):'—'])};
  };
  return {area,box};
}
const choice=(items,value,pick,off)=>el('div',{class:'tabs',role:'group'},items.map(([v,name])=>el('button',{type:'button','aria-pressed':String(v===value),disabled:!!off,onclick:()=>pick(v)},name)));
const inFilter=row=>row.kind!=='percent'||!quotaFilter||row.length===quotaFilter;
function overview(data,charts) {
  const colors=lineColors(charts), box=el('div',{class:'plots'}), windows=[7*DAY,18000].filter(n=>charts.some(([,r])=>r.kind==='percent'&&r.length===n));
  if(quotaFilter&&!windows.includes(quotaFilter))quotaFilter=windows[0]||0;
  // A currency in which nothing ever moved from zero only takes up room.
  const used=new Set(charts.filter(([,r])=>r.kind!=='percent'&&r.points.some(p=>p&&p[1])).map(([,r])=>r.unit));
  function panel(plan) {
    const rows=charts.filter(([,r])=>(r.kind==='percent')===plan&&(plan?inFilter(r):!used.size||used.has(r.unit)));
    if(!charts.some(([,r])=>(r.kind==='percent')===plan))return null;
    const series=rows.map(([q,row])=>{
      const m=member(q.id),id=q.id+'/'+row.name,points=chartPoints(row,!plan&&cumulative,data.table,id);
      return {member:{...q,name:m.name},row,id,label:m.name+' · '+say(row.name),unit:plan?'%':row.unit,color:colors.get(row),points,parts:pieces(points)};
    });
    // The period is already chosen above, and a single balance needs no name.
    if(!plan||quotaFilter)for(const s of series) {
      const rest=plan?s.row.name.replace(/\s*[:·]?\s*\d+ (?:hours?|days?)$/,''):series.filter(o=>o.member.id===s.member.id).length>1?s.row.name:'';
      s.label=[s.member.name,rest&&say(rest)].filter(Boolean).join(' · ');
    }
    const visible=series.filter(s=>!hiddenLines.has(s.id)&&s.parts.length), wrap=el('div',{class:'plot'}), plot={off(){}};
    plots.add(plot);
    let width=0;
    function paint(w) {
      if(w===width)return; width=w;
      const made=visible.length?(dailyOverview?dayBars:trendLines)(visible,data,w,plot):null;
      if(made)follow(made.area,made.box,wrap,plot);else wrap.replaceChildren(el('div',{class:'noPlot'},T.noReadings));
    }
    paint(840);
    if(typeof ResizeObserver==='function')new ResizeObserver(([e])=>{const w=Math.floor(e.contentRect.width);if(w)paint(Math.max(300,w));}).observe(wrap);
    const events=dailyOverview?[]:(data.events||[]).filter(e=>e.member?visible.some(s=>s.member.id===e.member&&(!e.name||s.row.name===e.name)):plan);
    return el('section',{class:'card plotCard'},
      el('div',{class:'plotHead'},el('h2',{},plan?T.planPart:T.walletPart),el('div',{class:'row'},
        plan?windows.length>0&&choice([...windows.map(n=>[n,n===18000?T.shortOnly:T.weeklyOnly]),[0,T.allWindows]],quotaFilter,v=>{quotaFilter=v;draw();drawTable();})
          :choice([[false,T.cash],[true,T.decline]],cumulative,v=>{cumulative=v;draw();},dailyOverview),
        choice([[false,T.trend],[true,T.daily]],dailyOverview,v=>{dailyOverview=v;draw();}))),
      el('div',{class:'legendRow'},series.map(s=>el('button',{type:'button',class:'legendItem','aria-pressed':String(!hiddenLines.has(s.id)),onclick:()=>{if(!hiddenLines.delete(s.id))hiddenLines.add(s.id);draw();}},swatch(s),s.label))),
      wrap,
      events.length>0&&el('div',{class:'marks'},[...new Set(events.map(e=>e.reason))].map(reason=>chipBtn(T[reason+'Mark']+' × '+events.filter(e=>e.reason===reason).length,()=>{
        const matches=events.filter(e=>e.reason===reason);openSheet(T[reason+'Mark'],el('div',{class:'listing'},matches.map(e=>chipBtn((e.member?member(e.member).name+' · ':'')+when(e.at),()=>{closeSheet();showReading(e.at);}))));
      }))),
      plan&&!dailyOverview&&el('small',{},T.gapNote));
  }
  function draw() { plots.clear(); box.replaceChildren(...[panel(true),panel(false)].filter(Boolean)); }
  draw();
  return box;
}

// Every reading. The columns follow the period that the chart shows. The CSV always has all of them.
const tablePlace={hide:false,top:0,left:0,count:75};
const stampText=t=>{
  const text=(at,more)=>new Date(at*1000).toLocaleString(LOCALE[lang],{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false,timeZone:memory.get('zone')||undefined,...more}), plain=text(t);
  return plain===text(t-3600)||plain===text(t+3600)?text(t,{timeZoneName:'shortOffset'}):plain; // The hour that comes twice when the clocks go back
};
function tableColumns(members,rows) {
  const all=members.flatMap(q=>q.rows.filter(inFilter).map(r=>({id:q.id+'/'+r.name,who:q.id,row:r}))).filter(c=>rows.some(r=>c.id in r.values));
  return [...all.filter(c=>c.row.kind==='percent'),...all.filter(c=>c.row.kind!=='percent')];
}
function readState(r) {
  const bad=Object.entries(r.errors);
  if(!bad.length)return el('span',{class:'readState'},T.readOk);
  const some=Object.keys(r.values).length>0;
  return el('details',{class:'readState '+(some?'part':'none')},el('summary',{},some?T.readPart:T.readNone),el('div',{},bad.map(([id,e])=>el('p',{},member(id).name+' · '+say(e)))));
}
function readingRow(r,columns,marks) {
  const line=el('tr',{},el('td',{class:'at'},stampText(r.at)),el('td',{},T.sources[r.source]||'—'),el('td',{},readState(r)),columns.map(c=>{
    const v=r.values[c.id], text=x=>c.row.kind==='percent'?num(x)+'%':money(x);
    if(!v)return el('td',{class:'none',title:r.errors[c.who]?say(r.errors[c.who]):''},'—');
    const word=marks.get(c.who+'@'+r.at), diff=v[1];
    return el('td',{},el('b',{},text(v[0])),word?el('small',{},T[word+'Mark']):diff?el('small',{class:diff<0?'down':'up'},(diff<0?'↓':'↑')+text(Math.abs(diff))):null);
  }));
  line.onpointerenter=()=>markAt(r.at);line.onpointerleave=()=>markAt(null);
  return line;
}
function trackTable(rows,columns,marks=new Map()) {
  if(!rows.length)return el('p',{class:'noPlot'},T.noReadings);
  return el('table',{class:'readings'},el('thead',{},el('tr',{},el('th',{class:'at'},T.time),el('th',{},T.readSource),el('th',{},T.readState),
    columns.map(c=>el('th',{},member(c.who).name,el('small',{},say(c.row.name)))))),el('tbody',{},rows.map(r=>readingRow(r,columns,marks))));
}
function readingsCard(data) {
  const box=el('div',{class:'readingBox',tabindex:'0'}), hide=el('input',{type:'checkbox',checked:tablePlace.hide});
  const marks=new Map((data.events||[]).filter(e=>e.member&&!e.name&&['plan','switch','normal','reset'].includes(e.reason)).map(e=>[e.member+'@'+e.at,e.reason]));
  let rows=[], columns=[];
  drawTable=()=>{
    columns=tableColumns(data.members,data.table);
    rows=data.table.filter(r=>!hide.checked||Object.keys(r.errors).length||columns.some(c=>r.values[c.id]&&r.values[c.id][1]!==0));
    box.replaceChildren(trackTable(rows.slice(0,tablePlace.count),columns,marks));
  };
  hide.onchange=()=>{tablePlace.hide=hide.checked;tablePlace.count=75;tablePlace.top=0;drawTable();box.scrollTop=0;};
  box.onscroll=()=>{
    tablePlace.top=box.scrollTop;tablePlace.left=box.scrollLeft;
    if(tablePlace.count>=rows.length||box.scrollTop+box.clientHeight<box.scrollHeight-200)return;
    box.querySelector('tbody').append(...rows.slice(tablePlace.count,tablePlace.count+75).map(r=>readingRow(r,columns,marks)));tablePlace.count+=75;
  };
  showReading=at=>{
    if(!data.table.length)return;
    hide.checked=tablePlace.hide=false;
    const i=data.table.reduce((best,r,j)=>Math.abs(r.at-at)<Math.abs(data.table[best].at-at)?j:best,0);
    tablePlace.count=Math.max(tablePlace.count,i+20);drawTable();
    const row=box.querySelectorAll('tbody tr')[i];
    row?.classList.add('activeReading');row?.scrollIntoView({block:'center'});
  };
  drawTable();
  if(tablePlace.top||tablePlace.left)requestAnimationFrame(()=>box.scrollTo(tablePlace.left,tablePlace.top));
  return el('section',{class:'card plotCard'},el('div',{class:'plotHead'},el('h2',{},T.tableHead),el('div',{class:'row'},el('label',{class:'check'},hide,T.hideSame),el('button',{type:'button',onclick:act(saveCsv)},T.csv))),box);
}
