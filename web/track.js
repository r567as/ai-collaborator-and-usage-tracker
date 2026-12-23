'use strict';
// Models and usage, and the page that tracks where every allowance goes.

const reload = () => { shown = ''; return tick(); };
const num = v => (+v.toFixed(Math.abs(v) < 1 ? 2 : 1)).toLocaleString(LOCALE[lang]), money = v => Math.abs(v) > 0 && Math.abs(v) < .01 ? (v < 0 ? '> -0.01' : '< 0.01') : v.toLocaleString(LOCALE[lang], { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const dur = s => { const m = Math.max(0, Math.round(s / 60)); return T.dur(Math.floor(m / 1440), Math.floor(m / 60) % 24, m % 60); };
const clockTime = t => new Date(t * 1000).toLocaleTimeString(LOCALE[lang], { hour: 'numeric', minute: '2-digit' }), tight = () => lang === 'zh' || lang === 'ja';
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
    totals.measured>0 && (totals.measured===totals.replies?'':num(totals.measured)+'/'+num(totals.replies)+' · ')+num(totals.tokens)+' tokens'].filter(Boolean).join(' · ');
  const active=q?.rows.filter(r=>r.state!=='gone'||r.kind==='percent')||[];
  const summary=extra?T.planPart:[m.route?.active&&'Codex',modelName(id,c.default[0]),c.default[1]&&effortName(c.default[1]),counts].filter(Boolean).join(' · ');
  return el('section',{class:'card edge modelCard'+(m.connected?'':' off'),'data-member':id},
    el('div',{class:'memberHeading'},face(m),el('h2',{title},title),
      !extra && [toggle,el('span',{class:'tag'},m.kind==='api'?T.apiShort:T.cliShort),toggleMember(m)]),
    el('div',{class:'usageSummary'},el('small',{},summary),
      q?.old?el('span',{class:'mood watch'},T.stale):q && (badge(q.mood)||walletBadge(q.rows))),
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
let range = { kind: 'today', days: 14, from: '', to: '' }, chartMode = 'trend';
try { const old = JSON.parse(memory.get('range')); if (old && T.ranges[old.kind]) range = { ...range, ...old }; } catch { /* today */ }
function span() {
  const now = Date.now() / 1000, d = new Date(), day = n => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n).getTime() / 1000; // The calendar's own days, also when the clocks change
  if (range.kind === 'today') return [day(0), now + 1];
  if (range.kind === 'yesterday') return [day(-1), day(0)];
  if (range.kind === 'span') return [new Date(range.from).getTime() / 1000, new Date(range.to).getTime() / 1000];
  return [now - (range.kind === 'days' ? range.days : +range.kind) * DAY, now + 1];
}
const trackSign = () => JSON.stringify([range, chartMode, state.usage, state.members.map(m => m.id + m.connected), Math.floor(Date.now() / 60000)]);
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

// One small chart for each limit or balance
const NS = 'http://www.w3.org/2000/svg', svg = (tag, props) => { const n = document.createElementNS(NS, tag); for (const k in props) n.setAttribute(k, props[k]); return n; };
function frame(row, note, draw) {
  const box = el('div', { class: 'chart' }), s = svg('svg', { viewBox: '0 0 1000 100', preserveAspectRatio: 'none', role: 'img', 'aria-label': `${say(row.name)}: ${note}` }), tip = el('div', { class: 'tip', hidden: true });
  box.append(s, tip); draw(box, s, (x, text) => { tip.hidden = text === null; if (text !== null) { tip.textContent = text; tip.style.left = Math.min(86, Math.max(14, x / 10)) + '%'; } });
  return box;
}
function lineChart(row, since, until) {
  const pts = row.points.filter(Boolean), percent = row.kind === 'percent', values = pts.map(p => p[1]), low = percent ? 0 : Math.min(...values), high = percent ? 100 : Math.max(...values), flat = high === low;
  const from = Math.max(since, Math.min(pts[0][0], until)), wide = Math.max(1, until - from), x = t => Math.max(0, Math.min(1000, (t - from) / wide * 1000)), y = v => flat ? 50 : 100 - (v - low) / (high - low) * 100, text = v => percent ? num(v) + '%' : `${money(v)} ${row.unit}`;
  const box = frame(row, text(row.value), (box, s, tip) => {
    for (const v of [0, 50, 100]) s.append(svg('line', { class: 'rule', x1: 0, x2: 1000, y1: v, y2: v }));
    let d = '', on = false; // A step line: between two readings the value isn't known. A gap stays empty.
    for (const p of row.points) { if (!p) { on = false; continue; } d += on ? `H${x(p[0]).toFixed(1)}V${y(p[1]).toFixed(1)}` : `M${x(p[0]).toFixed(1)} ${y(p[1]).toFixed(1)}h.1`; on = true; }
    s.append(svg('path', { class: 'line', d }));
    const cross = svg('line', { class: 'cross', y1: 0, y2: 100, visibility: 'hidden' }); s.append(cross);
    box.onpointermove = e => { const r = s.getBoundingClientRect(), at = from + (e.clientX - r.left) / r.width * wide; let p = pts[0]; for (const q of pts) if (q[0] <= at) p = q; cross.setAttribute('x1', x(p[0])); cross.setAttribute('x2', x(p[0])); cross.setAttribute('visibility', 'visible'); tip(x(p[0]), `${text(p[1])} · ${when(p[0])}`); };
    box.onclick = e => {const r=s.getBoundingClientRect();showReading(from+(e.clientX-r.left)/r.width*wide);};
    box.onpointerleave = () => { cross.setAttribute('visibility', 'hidden'); tip(0, null); };
  });
  box.append(el('div', { class: 'ends small' }, el('span', {}, when(from)), el('span', {}, percent ? '0–100%' : flat ? text(low) : `${money(low)}–${text(high)}`), el('span', {}, when(until))));
  return box;
}
function dayChart(row, since, until) {
  const days = [], two = n => String(n).padStart(2, '0'); for (let d = new Date(since * 1000), i = 0; d.getTime() / 1000 < until && i < 367; i++, d = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1)) days.push([d, row.days[`${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`] || 0]);
  const top = Math.max(...days.map(d => d[1]), .0001), w = 1000 / days.length, text = v => row.kind === 'percent' ? num(v) + '%' : `${money(v)} ${row.unit}`, name = d => d.toLocaleDateString(LOCALE[lang], { month: 'short', day: 'numeric' });
  const box = frame(row, T.daily, (box, s, tip) => {
    s.append(svg('line', { class: 'rule', x1: 0, x2: 1000, y1: 100, y2: 100 }));
    days.forEach(([, v], i) => { const h = v / top * 96; if (v) s.append(svg('rect', { class: 'column', x: i * w + w * .12, width: Math.min(w * .76, 60), y: 100 - h, height: h })); });
    box.onpointermove = e => { const r = s.getBoundingClientRect(), i = Math.max(0, Math.min(days.length - 1, Math.floor((e.clientX - r.left) / r.width * days.length))); tip(i * w + w / 2, `${name(days[i][0])} · ${text(days[i][1])}`); };
    box.onpointerleave = () => tip(0, null);
  });
  box.append(el('div', { class: 'ends small' }, el('span', {}, name(days[0][0])), el('span', {}, `0–${text(top)}`), el('span', {}, name(days.at(-1)[0]))));
  return box;
}

// The cards
const stat = (label, value) => el('div', { class: 'stat' }, el('small', {}, label), el('b', {}, value));
function limitRow(r, live, now) {
  if (r.state === 'gone') return el('div', { class: 'window' }, el('div', { class: 'row top' }, el('b', {}, say(r.name)), !r.empty && el('span', { class: 'big' }, '∞')), el('small', {}, r.empty ? T.goneEmpty : T.goneLimit));
  const long = !r.length || r.length >= DAY, used = u => u ? num(u.used) + '%' : '—', due = r.resets_at && stampOf(r.resets_at), over = due && r.runs_out && r.runs_out < due;
  return el('div', { class: 'window' }, el('div', { class: 'row top' }, el('b', {}, say(r.name)), el('span', {}, el('span', { class: 'big' }, num(r.value) + '%'), el('small', {}, ' ' + (live ? T.leftNow : T.leftEnd)))), meter(r),
    live && el('small', {}, r.resets_at ? resets(r) : T.noReset),
    live && r.runs_out && el('small', { class: over ? 'strong' : '' }, over ? MOOD[r.mood] + ' ' : '', [T.runsAt(when(r.runs_out)), due && (over ? T.early(dur(due - r.runs_out)) : T.late), r.rough && T.rough].filter(Boolean).join(' · ')),
    long ? el('div', { class: 'stats' }, stat(T.usedRange(rangeName()), used(r.used)), stat(T.period, num(r.period) + '%')) : el('small', {}, `${T.usedRange(rangeName())}${tight() ? '：' : ': '}${used(r.used)}`),
    live && range.kind !== 'today' && r.today && el('small', {}, T.todayUsed(num(r.today.used) + '%', clockTime(r.at))));
}
const balanceRow = (r, live) => el('div', { class: 'window' }, el('div', { class: 'row top' }, el('b', {}, say(r.name)), el('span', { class: 'big' }, money(r.value))), el('small', {}, T.balanceNow(r.unit)), live && el('small', { class: 'strong' }, r.days_left ? T.daysLeft(num(r.days_left)) : T.noUse),
  r.used && el('div', { class: 'stats three' }, stat(T.spentSeen, money(r.used.used)), stat(T.addedSeen, money(r.used.added)), stat(T.net, r.net === null ? '—' : money(r.net))));
function trackCards(q, data) {
  const m = member(q.id), cards = [['percent', T.planPart, limitRow], ['amount', T.walletPart, balanceRow]].map(([kind, title, draw]) => {
    const rows = q.rows.filter(r => r.kind === kind && (kind!=='amount' || r.state!=='gone')); if (!rows.length) return null;
    const mood = data.live && q.moods?.[kind], seen = Math.max(...rows.map(r => r.at || 0));
    return el('section', { class: 'card edge' }, el('div', { class: 'row' }, face(m), el('div', {}, el('h2', {}, q.family ? m.name+' · '+q.family : m.name), el('small', {}, title)), el('span', { class: 'push' }, q.old && data.live ? el('span', { class: 'mood watch' }, '⏳ ' + T.stale) : badge(mood) || data.live && walletBadge(rows))), q.error && data.live && el('p', { class: 'error' }, say(q.error)),
      rows.map(r => draw(r, data.live, data.now)), seen > 0 && el('small', { class: 'foot-note' }, `${T.lastRead(when(seen))} · ${T.onlySeen}`, rows.some(r => r.used?.partial) && (tight() ? '' : ' ') + T.partial));
  }).filter(Boolean);
  if (!cards.length) cards.push(el('section', { class: 'card edge off' }, el('div', { class: 'row' }, face(m), el('h2', {}, m.name)), q.error && el('p', { class: 'error' }, say(q.error)), el('p', { class: 'small' }, reasonFor(q) || (q.error ? '' : T.noReadings))));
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
  const pick = (name, values, text) => el('select', { 'aria-label': name, onchange: change(name) }, options([...new Set([...values, set[name]])].sort((x, y) => x - y).map(v => [v, text(v)]), set[name]));
  const charts = data.members.flatMap(q => q.rows.filter(r => r.points?.some(Boolean) && r.state !== 'gone').map(r => [q, r]));
  const word = next && (next.source === 'reset' ? T.beforeReset(next.who.map(id => member(id).name).join(T.comma)) : next.source === 'retry' ? T.retry : '');
  return el('div', { class: 'page broad track' }, el('div', { class: 'row top' },
    el('div',{},el('h1',{},T.track),el('p',{class:'small'},T.trackSub)),
    el('div',{class:'trackNav push'},
      el('span',{class:'tag'},T.zoneChip(Intl.DateTimeFormat().resolvedOptions().timeZone)),
      el('button',{type:'button',class:'backUsage',onclick:()=>go('usage')},icon('chevron'),T.backUsage))),
    rangeBar(),accountsPanel(data),
    el('section', { class: 'card pulse' }, el('div', { class: 'row' }, el('label', { class: 'check switch' }, el('input', { type: 'checkbox', role: 'switch', checked: set.quota_auto, onchange: change('quota_auto') }), set.quota_auto ? T.autoOn : T.autoOff),
      el('small', {}, [data.last ? T.lastRead(T.ago(dur(Math.max(60, data.now - data.last)))) : T.neverRead, data.live && T.nextRead(next ? clockTime(next.at) : '—'), word].filter(Boolean).join(' · ')), el('span', { class: 'push' }, button('sync', T.readNow, refreshUsage, 'soft'))),
      el('div', { class: 'row' }, el('b', { class: 'small' }, T.coverage), el('small', {}, T.coverageText(dur(cover.open), percent(cover.share), cover.count, cover.failed, percent(cover.count ? cover.failed / cover.count : 0))), el('small', {}, T.coverageWhy)),
      el('details', {}, el('summary', {}, T.trackSet), el('div', { class: 'fields' }, el('label', {}, el('span', {}, T.every), el('input',{type:'number',min:5,max:240,step:1,value:set.quota_minutes,onchange:change('quota_minutes')})), el('label', {}, el('span', {}, T.lowAt), pick('quota_low', [5, 10, 20, 30, 50], v => v + '%')), el('label', {}, el('span', {}, T.basis), pick('quota_basis', [0, 24, 72], v => T.basisNames[v] || dur(v * 3600)))))),
    data.members.length ? el('div', { class: 'cards' }, [...data.members].sort((x, y) => !x.rows.length - !y.rows.length).flatMap(q => quotaGroups(q).flatMap(group=>trackCards(group,data)))) : el('p', { class: 'lead' }, T.usageEmpty),
    charts.length > 0 && overview(data,charts),
    charts.length > 0 && el('section', { class: 'card' }, el('div', { class: 'row top' }, el('h2', {}, T.chartsHead), el('div', { class: 'tabs' }, [['trend', T.trend], ['daily', T.daily]].map(([k, n]) => el('button', { type: 'button', 'aria-pressed': String(chartMode === k), onclick: () => { chartMode = k; return reload(); } }, n)))),
      el('div', { class: 'charts' }, charts.map(([q, r]) => { const c = el('figure', {}, el('figcaption', {}, el('span', { class: 'key' }), `${q.name} · ${say(r.name)}`), chartMode === 'daily' ? dayChart(r, a, Math.min(b, data.now)) : lineChart(r, a, Math.min(b, data.now))); if (member(q.id).color) c.style.setProperty('--fg', member(q.id).color); return c; })), chartMode === 'trend' && el('small', {}, T.gapNote)),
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
    const choice=el('select',{},options(['reset','plan','switch','normal'].map(x=>[x,T[x+'Mark']]),'normal'));
    const labels=known[who]||[''], account=el('select',{},options([['@',T.newAccount],...labels.filter(x=>x!==(active[who]||'')).map(x=>[x,x||T.firstAccount])],'@'));
    const name=el('input',{maxlength:40,placeholder:T.accountHint});
    choice.onchange=account.onchange=()=>{account.hidden=choice.value!=='switch';name.hidden=account.hidden||account.value!=='@';};
    choice.onchange();
    panel.append(el('div',{class:'card'},el('b',{},member(who).name+' · '+T.pendingReading+' ('+item.count+')'),
      el('p',{},when(item.at)+' · '+item.rows.map(r=>say(r.name)+' '+num(r.value)+(r.unit||'%')).join(T.comma)),
      el('div',{class:'tools'},T.cause,choice,account,name,chipBtn(T.save,async()=>{
        if(!name.hidden && !name.value.trim())return name.focus();
        await api('quota/account',{member:who,at:item.at,reason:choice.value,account:account.value==='@'?name.value.trim():account.value});
        delete viewing[who];await reload();
      },'primary'))));
  }
  return panel.children.length?panel:null;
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
      decline+=Math.max(0,-(value[1]||0));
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
      const cash=unit!=='%',series=rows.map((r,i)=>({...r,color:palette[i%palette.length],points:chartPoints(r.row,cash&&cumulative,data.table,r.id)}));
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
