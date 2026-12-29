'use strict';
// Use the same key for bytes as for JSON. Decode raster images on a canvas to keep the page's CSP.
const chipBtn = (label, fn, style = 'chip') => el('button', { type:'button', class:style, onclick:act(fn) }, label);
const operation = (task, name, data = {}) => (['act','answer','resume','rework','access'].includes(name)?dispatch:api)('tasks/' + task + '/' + name, data);
async function binary(url, file) {
  const r = await fetch('/api/' + url, {method:file ? 'POST':'GET', headers:{'X-AI-Hub':memory.get('key') || ''}, body:file});
  if (!r.ok) throw Error(say((await r.json()).error) || T.noFile);
  return file ? r.json() : r.blob();
}
function saveBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  el('a', {download:name.split('/').at(-1), href:url}).click();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}
const download = (task, id, name) => async () => saveBlob(await binary('tasks/' + task + '/files/' + id), name);
function preview(load, title, full = false, enlarge) {
  const canvas = el('canvas', {class:full ? 'fullImage':'thumb', 'aria-label':title});
  async function paint() {
    try {
      const image = await createImageBitmap(await load());
      const scale = Math.min(1, (full ? 4096 : 800) / Math.max(image.height,image.width));
      canvas.width = image.width * scale; canvas.height = image.height * scale;
      canvas.getContext('2d').drawImage(image,0,0,canvas.width,canvas.height);
      image.close();
    } catch { canvas.replaceWith(el('small', {}, T.noFile)); }
  }
  if (typeof IntersectionObserver === 'function') {
    const observer = new IntersectionObserver(entries => {
      if (entries.some(x => x.isIntersecting)) { observer.disconnect(); paint(); }
    });
    observer.observe(canvas);
  } else paint();
  return full ? canvas : chipBtn(canvas, enlarge || (() => openSheet(title, preview(load,title,true), true)),'picture');
}
const baskets = {};
const basket = () => baskets[key()] ||= [];
function drawOutbox(task) {
  const box = $('#outbox'), rows = task?.queue || [];
  box.hidden = !rows.length;
  const stopping = rows.some(r => r.sending), running = task?.status === 'running';
  const turn = task?.messages?.at(-1)?.turn;
  const change = (item, action) => act(async () => {
    if (key() !== task.id || !settled()) return;
    try {
      await dispatch('tasks/'+task.id+'/queue', {action,item,turn});
      if (action === 'send' && key() === task.id) shown = '';
    } finally { await tick(); }
  });
  box.replaceChildren(...rows.map(row => {
    const label = row.text + (row.files ? ' · '+T.attach+' × '+row.files : '') + (row.browser ? ' · '+T.browser : '');
    const menu = el('div',{class:'proposalMenu queueMenu',popover:'auto'});
    const option = (title,fn) => el('button',{type:'button',class:'proposalItem',onclick:()=>{
      menu.hidePopover();
      return fn();
    }},title);
    if (running) menu.append(option(T.queueNow,change(row.id,'send')));
    menu.append(option(T.copy,copy(row.text)));
    const more = el('button',{type:'button',class:'icon queueMore',title:T.queueMore,'aria-label':T.queueMore,
      disabled:stopping,onclick:()=>{
        if (menu.matches(':popover-open')) return menu.hidePopover();
        menu.showPopover({source:more});
        const r=more.getBoundingClientRect();
        menu.style.left=Math.max(8,r.right-menu.offsetWidth)+'px';
        menu.style.top=(r.top>menu.offsetHeight+12 ? r.top-menu.offsetHeight-5 : r.bottom+5)+'px';
        menu.firstElementChild.focus({preventScroll:true});
      }},'⋯');
    const guide = running && !row.issue;
    const tip = el('span',{class:'queueTip',popover:'manual',role:'tooltip'},T.queueTip);
    const hideTip = () => { if (tip.matches(':popover-open')) tip.hidePopover(); };
    const showTip = e => {
      if (!guide || stopping || tip.matches(':popover-open')) return;
      const r = e.currentTarget.getBoundingClientRect();
      tip.showPopover();
      tip.style.left = Math.max(8, Math.min(innerWidth-tip.offsetWidth-8, r.left+(r.width-tip.offsetWidth)/2))+'px';
      tip.style.top = Math.max(8, r.top-tip.offsetHeight-5)+'px';
    };
    return el('div', {class:'queuedMessage'},
      icon('queue'),
      el('span', {class:'queuedText',title:label},label),
      el('button', {type:'button',class:'queueGuide',disabled:stopping,
        title:guide ? '' : running ? T.queueInterrupt : T.send,
        onmouseenter:showTip,onmouseleave:hideTip,onfocus:showTip,onblur:hideTip,onpointerdown:hideTip,
        onclick:change(row.id,guide?'guide':'send')},icon('guide'),
        row.sending ? T.queueStopping : guide ? (row.priority ? T.queueNext : T.queueGuide) : running ? T.queueNow : T.send),
      el('button', {type:'button',class:'icon queueDelete',disabled:stopping,title:T.queueCancel,
        'aria-label':T.queueCancel,onclick:e=>confirm(T.dropAsk(label)) && change(row.id,'cancel')(e)},icon('bin')),
      more, menu, tip,
      row.issue && el('small',{class:row.issue==='paused'?'':'error'},row.issue==='paused'?T.queuePaused:say(row.issue)));
  }));
}
function drawFiles() {
  const items = basket(), div = $('#uploads');
  $('#attach').title = T.fileLimit; $('#attach').textContent = '＋ ' + T.attach;
  $('#attach').disabled = false;
  div.hidden = !items.length;
  div.replaceChildren(...items.map(item => el('div', {class:'fileChip'},
    /^image\/(png|jpe?g|gif|webp)$/.test(item.file.type) && preview(() => item.file, item.file.name),
    el('span', {}, item.file.name), chipBtn('×', async () => {
      if (item.id) await api('discard', {id:item.id});
      items.splice(items.indexOf(item),1); drawFiles();
    }))), el('small', {}, T.fileNote));
}
function addFiles(list) {
  const rows = [...list], items = basket();
  if (sending || $('#dock').hidden) return;
  if (items.length + rows.length > 6 || rows.some(x => x.size > 200 * 1024 ** 2)) return toast(T.fileLimit);
  items.push(...rows.map(file => ({file}))); drawFiles();
}
async function upload(items) {
  for (const item of items) if (!item.id) item.id = (await binary('upload?name=' + encodeURIComponent(item.file.name), item.file)).id;
  return items.map(x => x.id);
}
$('#attach').onclick = () => $('#filePicker').click();
$('#filePicker').onchange = e => { addFiles(e.target.files); e.target.value = ''; };
document.addEventListener('dragover', e => { if (e.dataTransfer.types.includes('Files')) e.preventDefault(); });
document.addEventListener('drop', e => { if (e.dataTransfer.files.length) { e.preventDefault(); addFiles(e.dataTransfer.files); } });
document.addEventListener('paste', e => { if (!sheet.open && e.clipboardData.files.length) { e.preventDefault(); addFiles(e.clipboardData.files); } });
function fileList(task, message, rows) {
  if (!rows.length) return null;
  const available = rows.filter(f => !['deleted','oversize'].includes(f.kind));
  return el('section', {class:'results'}, el('details', {}, el('summary', {}, T.fileChanges + ' · ' + rows.length),
    rows.map(f => el('div', {class:'small'}, T[f.kind] + ' · ' + f.name))),
    available.map(f => el('div', {class:'result'}, !!f.image && preview(() => binary('tasks/' + task + '/files/' + f.id), f.name, false, () => filePanel(task,f)),
      el('div',{class:'tools'},chipBtn('↓ ' + f.name, download(task,f.id,f.name)),chipBtn(canPreview(f)?T.preview:T.fileLocation,()=>filePanel(task,f))))),
    available.length > 0 && chipBtn(T.downloadZip, download(task,'zip?message=' + message,'files.zip')));
}
function answerText(text, rows, labels=new Map()) {
  return text.replace(/!?\[([^\]\n]*)\]\s*\(\s*<?([^>\n]+?)>?\s*\)/g, (whole,label,path) => {
    let pathText; try { pathText = decodeURIComponent(path); } catch { return whole; }
    const file = rows.find(f => pathText.replaceAll('\\','/').split('/').at(-1) === f.name.split('/').at(-1));
    if (file?.image && label && label!==file.name) labels.set(file.id,label);
    if(file || !/^(file:|[a-z]:[\\/])/i.test(pathText)) return file ? file.name : whole;
    const name=pathText.split(/[\\/]/).at(-1).replace(/#.*/,''); // Nobody needs the long path of a file that isn't saved here.
    return !label || label.includes(name) ? label || name : label+' ('+name+')';
  });
}

function elapsed(seconds) {
  const n = Math.max(0,Math.floor(seconds));
  return [Math.floor(n/60),n%60].map(x => String(x).padStart(2,'0')).join(':');
}
function tokenLabel(reports) {
  const known = reports.map(r => r?.total_tokens ?? r?.reported_tokens).filter(n => n != null);
  if (!known.length) return T.noTokens;
  const prefix = reports.every(r => r?.total_tokens != null) ? '' : '≥';
  return prefix + known.reduce((sum, n) => sum + n, 0).toLocaleString() + ' tokens';
}
// Input, its cached part and output, summed over the replies. A count that one of them didn't report is left out.
function tokenRows(reports) {
  const sum = (...names) => { const all = reports.map(r => names.map(n => r?.[n]).find(n => n != null)); return all.length && all.every(n => n != null) ? all.reduce((a, b) => a + b, 0) : null; };
  const total = sum('total_tokens'), output = sum('output_tokens', 'completion_tokens'), input = total - output;
  const cached = sum('cached_input_tokens', 'cache_read_input_tokens', 'cache_read_tokens', 'prompt_cache_hit_tokens');
  if (total === null || output === null || input < 0) return [];
  return [[T.tokensIn, input.toLocaleString()],
    cached !== null && cached <= input && [T.tokensCached, cached.toLocaleString() + (input ? ` (${Math.round(cached / input * 100)}%)` : '')],
    [T.tokensOut, output.toLocaleString()]].filter(Boolean);
}
let tokenTip = null, tokenAt = null;
function hideTokens() { tokenAt?.removeAttribute('aria-describedby'); tokenAt = null; if (tokenTip?.matches?.(':popover-open')) tokenTip.hidePopover(); }
function showTokens(node, rows) {
  if (!tokenTip) {
    tokenTip = el('div', { id: 'tokenTip', popover: 'manual', role: 'tooltip' }); document.body.append(tokenTip);
    addEventListener('scroll', hideTokens, true); addEventListener('keydown', e => { if (e.key === 'Escape') hideTokens(); });
    addEventListener('pointermove', () => { if (tokenAt && !tokenAt.isConnected) hideTokens(); }); // The page was drawn again.
  }
  hideTokens(); tokenAt = node; node.setAttribute('aria-describedby', 'tokenTip');
  tokenTip.replaceChildren(...rows.flatMap(([name, value]) => [el('span', {}, name), el('b', {}, value)]));
  tokenTip.showPopover?.();
  const r = node.getBoundingClientRect(), high = tokenTip.offsetHeight + 6;
  tokenTip.style.left = Math.max(8, Math.min(innerWidth - tokenTip.offsetWidth - 8, r.left + (r.width - tokenTip.offsetWidth) / 2)) + 'px';
  tokenTip.style.top = (r.top > high + 8 ? r.top - high : r.bottom + 6) + 'px';
}
function tokenText(reports) {
  const rows = tokenRows(reports); if (!rows.length) return tokenLabel(reports);
  const node = el('span', { class: 'tokens', tabindex: 0, onpointermove: () => tokenAt === node || showTokens(node, rows), onpointerleave: hideTokens, onfocus: () => showTokens(node, rows), onblur: hideTokens }, tokenLabel(reports));
  return node;
}
const dotted = parts => parts.filter(Boolean).flatMap((x, n) => n ? [' · ', x] : [x]);
function metrics(m) {
  const a = open.activity?.[m.id], stats = open.stats?.[m.id] || {}, tokens = stats.tokens || {};
  const seconds = (m.ended || Date.now()/1000) - m.started - (stats.waited || 0);
  return el('small', { 'data-clock': m.status === 'running' ? m.id : null },
    dotted([elapsed(seconds), m.status !== 'running' && tokenText([tokens]),
     a && T[a.state], a?.state==='tool' && say(a.tool), a?.idle && T.stuck, a?.loop && T.loop, m.info?.early && T.earlyDone]));
}
function turnStats(t,rows) {
  const first = rows[0], end = rows.some(m=>!m.ended) ? Date.now()/1000 : Math.max(...rows.map(m=>m.ended));
  const reports = rows.filter(m=>m.who!=='user').map(m=>t.stats?.[m.id]?.tokens);
  return el('small',{class:'turnTotal','data-total':rows.some(m=>!m.ended)?first.turn:null},dotted([T.turnTotal,elapsed(end-first.started),tokenText(reports)]));
}
const answering = new Map(), unfolded = new Set();
const stopHere = t => chipBtn(T.stopHere,async()=>{await api('tasks/'+t.id+'/stop',{turn:t.messages.at(-1)?.turn}); shown=''; await tick();},'');
// Several assistants can ask at the same time. Their questions stand side by side, like their answers, with one button to stop.
function questions(t) {
  const seats=t.setup?.members||[], all=[...t.pending||[]].sort((a,b)=>seats.indexOf(a.who)-seats.indexOf(b.who)); // The same order as their answers
  if(all.length<2) return all.map(q=>questionBox(t,q));
  return [el('section',{class:'asks'},el('div',{class:'row top'},el('b',{},T.manyAsk(all.length)),t.status!=='stopped' && stopHere(t)),
    el('p',{class:'small'},T.manyAskNote),el('div',{class:'beside'},all.map(q=>questionBox(t,q,false))))];
}
// What an assistant asked and what the user said stays in the conversation as one line that opens.
const answerOf = q => !q.reply ? T.notAnswered : asksBrowser(q) ? (q.body[0].allowed?T.leaveGiven:T.browserKept) : wantsLeave(q) ? (q.body[0].granted?T.leaveGiven:T.leaveKept) : q.reply.join(T.comma);
function askedLine(q) {
  const leave=wantsLeave(q)||asksBrowser(q), more=el('span',{class:'askedMore'},unfolded.has(q.id)?T.fold:T.unfold);
  const parts=q.body.map((f,i)=>{
    const said=leave?[answerOf(q),q.body[0].note].filter(Boolean).join(' · '):q.reply?.[i], picked=f.options.includes(said);
    return el('div',{class:'askedItem'},el('p',{},f.question),f.options.map(v=>el('div',{class:'option'+(v===said?' on':'')},v===said?'✓ ':'',v)),
      !picked && el('div',{class:'option on'},said?(leave?'':T.youSaid)+said:T.notAnswered));
  });
  return el('details',{class:'asked',open:unfolded.has(q.id),ontoggle:e=>{const on=e.target.open;unfolded[on?'add':'delete'](q.id);more.textContent=on?T.fold:T.unfold;}},
    el('summary',{},el('span',{class:'askedText'},(asksBrowser(q)?T.browserAsked:leave?T.leaveAsked:T.askedYou)+q.body[0].question),el('span',{class:'askedReply'},answerOf(q)),more),...parts);
}
const wantsLeave = q => q.body[0]?.permission==='edit', asksBrowser = q => q.body[0]?.asks==='browser';
// What the button allows (scope in core/turns.py). task and team stay for the conversation. The others count for one assistant and one message.
const LEAVE = { task:'leaveWhat', team:'leaveTeam', copy:'leaveCopy', check:'leaveCheck', once:'leaveOnce' };
const leaveScope = (t,q) => q.body[0].scope || (t.setup.mode==='parallel'?'team':'task');
// After the user allowed or stopped changes, the setting next to the folder says the same, and so does the next message.
function showAccess(t,edit) {
  memory.set('access-'+t.id,edit?'1':'0');
  if(t.setup.mode==='custom') delete forms[t.id]; else if(forms[t.id]) forms[t.id].allow=edit;
}
async function giveLeave(t,q,grant,words='') {
  const again=t.status!=='running' && t.grant && t.pending.length===1; // The work goes on after a pause, also for those who had leave before.
  if(again && !confirm([T.grantAgain,names(t.setup),t.setup.folder].filter(Boolean).join('\n'))) return false;
  await operation(t.id,'answer',{id:q.id,answers:[words],grant,confirm:!!again}); answering.delete(q.id);
  if(grant && wantsLeave(q) && ['task','team'].includes(leaveScope(t,q))) showAccess(t,true);
  shown=''; await tick(); return true;
}
// An assistant asks for leave to change files, or for the shared browser. Only these buttons give it, never a typed answer.
function leaveBox(t,q,alone=true) {
  const kept=answering.get(q.id)||[{pick:-1,text:''}];
  const box=el('textarea',{rows:1,maxlength:2000,'aria-label':T.leaveWords,placeholder:T.leaveWords,oninput:e=>{kept[0].text=e.target.value;answering.set(q.id,kept);}});
  box.value=kept[0].text;
  const decide=grant=>()=>giveLeave(t,q,grant,box.value), web=asksBrowser(q);
  return el('div',{class:'card question'},el('b',{},(web?T.browserAsk:T.leaveTitle)(member(q.who).name)),el('p',{},q.body[0].question),
    el('small',{},web?T.browserWhat:T[LEAVE[leaveScope(t,q)]](t.setup.folder||T.space)),box,
    el('div',{class:'row'},alone && t.status!=='stopped' && stopHere(t),
      chipBtn(web?T.browserNo:T.leaveNo,decide(false),'push'),chipBtn(web?T.browserYes:T.allowEdit,decide(true),'primary')));
}
function questionBox(t,q,alone=true) {
  if(wantsLeave(q)||asksBrowser(q)) return leaveBox(t,q,alone);
  // One of the options or the user's own words. The last one touched counts, and the other stays on screen.
  const kept=answering.get(q.id)||q.body.map(()=>({pick:-1,text:''}));
  const value=i=>kept[i].pick>=0 ? q.body[i].options[kept[i].pick] : kept[i].text;
  const fields=q.body.map((f,i)=>{
    const box=el('textarea',{rows:f.options.length?1:2,maxlength:4000,'aria-label':f.question,placeholder:f.options.length?T.orType:T.typeAnswer});
    const picks=f.options.map((v,n)=>el('input',{type:'radio',name:'q'+q.id+'-'+i,onchange:()=>choose(n)}));
    const choose=n=>{ kept[i].pick=n; kept[i].text=box.value; answering.set(q.id,kept); show(); };
    const show=()=>{ picks.forEach((p,n)=>{p.checked=n===kept[i].pick;}); box.classList.toggle('unused',kept[i].pick>=0); };
    box.value=kept[i].text; box.oninput=()=>choose(-1); show();
    return {box,view:el(picks.length?'fieldset':'label',{},el(picks.length?'legend':'span',{},f.question),f.login && el('div',{class:'signIn'},chipBtn(T.browserLogin(f.login),()=>api('browser/login',{task:t.id,id:q.id,index:i})),el('small',{},T.browserLoginNote)),
      picks.map((p,n)=>el('label',{class:'check'},p,f.options[n])),box)};
  });
  return el('div',{class:'card question'},el('b',{},member(q.who).name+' · '+T.waiting),
    fields.map(f=>f.view),el('small',{},T.noGrant),
    el('div',{class:'row'},alone && t.status!=='stopped' && stopHere(t),chipBtn(alone?T.respond:T.respondOne,async()=>{
      const answers=q.body.map((f,i)=>value(i)), empty=answers.findIndex(v=>!v.trim());
      if(empty>=0) return fields[empty].box.focus();
      const again=t.status!=='running' && (t.grant??t.setup.edit) && t.pending.length===1;
      if(again && !confirm(T.grantAgain+'\n'+names(t.setup)+'\n'+t.setup.folder)) return;
      await operation(t.id,'answer',{id:q.id,answers,confirm:!!again}); answering.delete(q.id); shown=''; await tick();
    },'primary push')));
}
const slotName = slot => { const [who, role, at='1'] = slot.split(':'), [n, part] = at.split('~'); return [member(who).name, ROLES()[role] || role, n > 1 && n, part && T.partTag(part)].filter(Boolean).join(' · '); };
// A step went in circles or gave no report, or the working time is used up. What was done so far is still there.
function stuckCard(t) {
  const late=t.late||[], stuck=t.stuck||[], long=!!t.long, all=[...stuck,...late].map(s=>member(s.who).name).join(T.comma);
  if(t.status!=='needs_you' || !long && !all)return null;
  const again=async()=>{
    if((t.grant??t.setup.edit) && !confirm([T.grantAgain,t.setup.folder,names(t.setup)].join('\n')))return;
    await operation(t.id,'resume',{turn:t.messages.at(-1)?.turn,replace:{},confirm:!!(t.grant??t.setup.edit)}); await tick();
  };
  return el('section',{class:'card decide'},el('b',{},long?T.longTitle:stuck.length?T.stuckTitle(all):T.lateTitle(all)),
    stuck.map(s=>el('p',{},T.stuckWhat(s.times),' ',el('code',{},s.what))),el('p',{},long?T.longText:stuck.length?T.stuckText:T.lateText),
    el('div',{class:'row'},chipBtn(T.stopHere,async()=>{await api('tasks/'+t.id+'/stop',{turn:t.messages.at(-1)?.turn});await tick();},''),
      ready().length>1 && t.unfinished?.length!==0 && chipBtn(T.swapOther,()=>recovery(t),''),chipBtn(T.goOn,again,'primary')));
}
// Going on isn't the only way. Giving up only puts the step aside, so it can be taken back.
function unfinishedRow(t) {
  const abandon=value=>async()=>{await api('tasks/'+t.id+'/manage',{abandon:value,turn:t.messages.at(-1)?.turn});await load();await tick();};
  return el('div',{class:'row unfinished'},t.abandoned ? [el('span',{class:'small'},T.gaveUp),chipBtn(T.undoGiveUp,abandon(false),'')]
    : [chipBtn(T.resume,()=>recovery(t)),chipBtn(T.giveUp,abandon(true))]);
}
async function recovery(t) {
  const low=await lowLimits();
  const swaps = (t.unfinished || []).map(r=>{
    const choices=ready().filter(m=>m.id!==r.who), mark=m=>m.name+(low(m.id,pair(m.id)[0]).length?' · '+T.lowToo:'');
    return {r,field:el('select',{},options([['',mark(member(r.who))],...choices.map(m=>[m.id,mark(m)])],''))};
  });
  openSheet(T.resume,[el('p',{},T.replaceWho),...swaps.map(({r,field})=>el('label',{},el('span',{},slotName(r.slot)),field)),chipBtn(T.resume,async()=>{
    const replace=Object.fromEntries(swaps.filter(x=>x.field.value).map(x=>[x.r.slot,x.field.value]));
    if((t.grant??t.setup.edit) && !confirm([T.grantAgain,t.setup.folder,names(t.setup),...Object.values(replace).map(id=>member(id).name)].join('\n'))) return;
    await operation(t.id,'resume',{turn:t.messages.at(-1)?.turn,replace,confirm:!!(t.grant??t.setup.edit)});closeSheet(); await tick();
  },'primary')]);
}
// The first word of a review is for the hub. People see a label in their own language. Same rules as grade() in core/engine.py.
const VERDICT = /^[\s*_#]*(APPROVED|COMPLETE|CONTINUE|CHANGES|BLOCKED|READY|STOP)\b(?:[\s*_#:,.-]+LAST\b)?[*_]*[ \t]*[:,.-]*\s*/i;
function verdict(m) {
  if (m.status !== 'done' || !['review', 'preflight'].includes(m.role)) return null;
  const found = VERDICT.exec(m.text); if (!found) return null;
  const others = (m.text.match(/^[ \t*_#]*(APPROVED|COMPLETE|CONTINUE|CHANGES|BLOCKED|READY|STOP)\b/gm) || []).map(x => x.replace(/[^A-Z]/g, ''));
  let word = found[1].toUpperCase();
  const line = m.text.trim().split('\n')[0], steps = !!m.info?.step;  // The same rules as grade() in core/engine.py
  const doubt = /^[\s*_#]*[A-Za-z]+[\s*_]*[?\uff1f]/.test(line) || (word === 'READY' ? /(?<!\b(?:[Nn]o|not|without) )\bSTOP\b/ : /(?<!\b(?:[Nn]o|not|without) )\b(CHANGES|BLOCKED)\b/).test(line);
  if (word === 'READY') { if (doubt || others.includes('STOP')) word = 'STOP'; }
  else if (!['BLOCKED', 'STOP'].includes(word) && (doubt || others.some(x => x !== word) || !steps && word !== 'APPROVED')) word = 'CHANGES';
  if (steps && word === 'APPROVED') word = 'CONTINUE';  // It passes the step, not the whole task.
  const kind = { APPROVED: 'passed', COMPLETE: 'passed', CONTINUE: 'stepPassed', CHANGES: 'changes', BLOCKED: 'blocked', READY: 'ready', STOP: 'halted' }[word];
  return { label: T.verdicts[kind], look: { changes: 'warn', halted: 'warn', blocked: 'bad' }[kind] || 'ok', rest: m.text.slice(found[0].length) };
}
// The review has used up its fixes. The user takes the result or has it fixed again.
function decision(t) {
  if (t.status !== 'needs_you' || !t.outcome) return null;
  const report = t.messages.filter(m => m.role === 'review' && m.status === 'done').at(-1), files = t.changes?.turn === report?.turn && t.changes?.waiting;
  return el('section', { class: 'card decide ' + t.outcome }, el('b', {}, T.decideTitle[t.outcome]), el('p', {}, T.decideText),
    el('div', { class: 'row' }, report && chipBtn(T.readReport, () => jumpTo(t.id, report.id), ''),
      !files && chipBtn(T.takeIt, async () => { await operation(t.id, 'accept'); await tick(); }, ''),
      chipBtn(T.fixMore, () => {
        const field = $('#text'); field.value = [T.fixMoreText, field.value.trim()].filter(Boolean).join('\n\n');
        field.oninput({ target: field }); return submit();
      }, 'primary')), el('small', {}, T.decideSwap));
}
// What the round changed. The files can be approved one by one or all at once, and nothing here throws work away.
function changesCard(t) {
  const pack = t.changes; if (!pack) return null;
  const only = t.status === 'needs_you' && !pack.waiting && !pack.rejected && pack.used < pack.files && !t.outcome && !t.pending?.length && !stuckCard(t) && pack.turn === t.messages.at(-1)?.turn; // Only deletions are left.
  const todo = t.status !== 'running' && (pack.waiting > 0 || only);
  return el('div', { class: 'card row' }, el('b', {}, T.changesHead), pack.waiting > 0 && el('span', { class: 'tag warn' }, T.toReview(pack.waiting)), pack.used > 0 && el('span', { class: 'tag ok' }, T.usedNow(pack.used)), pack.rejected > 0 && el('span', { class: 'tag' }, T.turnedDown(pack.rejected)),
    el('div', { class: 'row push' }, el('button', { type: 'button', onclick: act(() => reviewChanges(t.id)) }, todo ? T.changesOpen : T.changesSeen), todo && el('button', { type: 'button', class: 'primary approveAll', onclick: act(() => approveAll(t)) }, T.approveAll)));
}
function tasksBar() {
  const others = (state.jobs || []).filter(t=>t.id!==key());
  $('#jobs').hidden=!others.length;
  $('#jobs').textContent = '● ' + others.length;
  $('#jobs').title=T.otherJobs;
  $('#jobs').onclick=()=>openSheet(T.otherJobs,el('div',{class:'listing'},others.map(t=>chipBtn(t.title+' · '+(t.waiting?T.waiting:statusName(t.status)),()=>{closeSheet();go(t.id);}))));
}

const comments = {};
const commentsHere = () => comments[key()] ||= [];
const doneAnswers = t => t.messages.filter(m=>m.status==='done' && m.role==='answer' && !m.info?.source);
const keptAnswers = t => {
  const eligible = m => !t.scopeTurn || (m.turn>t.boundary && m.turn<=t.scopeTurn && (!t.layouts?.[m.turn]||t.layouts[m.turn].mode==='compare'));
  const latest = new Map(doneAnswers(t).filter(eligible).map(m=>[m.info?.replaces||m.who,m]));
  return t.setup.members.filter(id=>!t.setup.dropped?.includes(id)).map(id=>latest.get(id)).filter(Boolean);
};
function selectedQuote(card) {
  const selection = getSelection(), scope = card.querySelector('.md');
  if (!selection?.rangeCount || !scope?.contains(selection.anchorNode) || !scope.contains(selection.focusNode)) return '';
  return selection.toString().trim();
}
function markText(m,card,text=selectedQuote(card)) {
  if (text.length>12000) return toast(T.selectQuote);
  const source = !text && el('textarea',{class:'quoteSource',rows:6,readonly:true,value:m.text,'aria-label':T.selectInReply});
  const list=commentsHere();
  if (list.length>=8) return toast(T.quoteMax);
  const field=el('textarea',{rows:4,maxlength:2000,placeholder:T.comment});
  openSheet(T.annotate,[source?el('p',{},T.selectInReply):el('blockquote',{},text),source,field,chipBtn(T.save,()=>{
    const quote=source?source.value.slice(source.selectionStart,source.selectionEnd).trim():text;
    if(!quote || quote.length>12000) {toast(T.selectQuote);return source.focus();}
    if (!field.value.trim()) return field.focus();
    list.push({id:m.id,text:quote,note:field.value.trim()});closeSheet(); drawComments();
  },'primary')]);(source||field).focus();
}
function drawComments() {
  const list=commentsHere();
  $('#comments').replaceChildren(...list.map((c,i)=>chipBtn(c.text.slice(0,35)+' · '+c.note.slice(0,50)+' ×',()=>{if(!confirm(T.dropAsk(c.note)))return;list.splice(i,1);drawComments();})));
}
function jumpTo(task,id) {
  const target=document.getElementById('reply-'+id);
  if (key()===task && target) {
    side(false);
    if(target.classList.contains('folded'))target.querySelector('.foldControl')?.click();
    target.scrollIntoView({block:'center'});
    target.animate?.([{outline:'3px solid var(--brand)'},{outline:'3px solid transparent'}],{duration:1600});
  } else { jumpPending={task,id}; go(task); }
}
let jumpPending=null;
async function taskAction(t,payload) {
  if(t.scopeTurn && ['mutual','synthesize','pick'].includes(payload.action))payload.turn=t.scopeTurn;
  const result=await operation(t.id,'act',payload);
  closeSheet();
  if (result.id!==t.id) go(result.id);
  else {shown='';await tick();}
}
function choosePeople(t,m,action,quotes=[]) {
  if(t.status==='running'||t.pending?.length) {
    return openSheet(action==='reply'?T.askAbout:T.inspect,[el('p',{},T.finishFirst),
      m && t.status!=='running' && chipBtn(T.forkHere,async()=>{closeSheet();await forkHere(t,m);},'primary')]);
  }
  const peer=action==='mutual', synth=action==='synthesize', reply=action==='reply', now=action==='existing';
  const available=ready().filter(x=>reply||synth||x.id!==m?.who);
  const fallback=available.find(x=>x.id===m?.who) || available[0];
  const inputs=available.map(x=>el('input',{type:reply?'checkbox':'radio',name:'target',value:x.id,checked:x===fallback}));
  const field=el('textarea',{rows:4,maxlength:12000,placeholder:T.askText,value:reply?'':synth?T.synthText:peer?T.mutualText:T.inspectText});
  const title=reply?T.askAbout:now?T.reviewNow:peer?T.mutual:synth?T.synthesize:T.inspect;
  const fixed=peer?keptAnswers(t).map(r=>r.who):now?[t.setup.members[1]]:null;
  const label=id=>[member(id).name, modelName(id,t.setup.models[id]), effortName(t.setup.efforts[id]),member(id).kind==="api" && T.meterNote].filter(Boolean).join(" · ");
  const detail=el("small");
  const update=()=>{
    const count=now?2:fixed?.length??inputs.filter(input=>input.checked).length;
    detail.textContent=[T.steps(count,now),synth?T.space:t.setup.folder||T.space,now&&t.setup.edit?T.canEdit+" · "+label(m.who):T.readOnly].join(" · ");
  };
  inputs.forEach(input=>input.onchange=update);
  update();
  openSheet(title,[m && el('blockquote',{class:'clip',tabindex:'0'},el('b',{},member(m.who).name),markdown(m.text)),
    el('p',{},T.recipientsLabel),fixed ? el('b',{},fixed.map(label).join(T.comma)) :
    el('div',{class:'listing'},available.map((x,i)=>el('label',{class:'check'},inputs[i],label(x.id)))),
    detail,field,
    chipBtn(T.send,async()=>{
      const targets=fixed||inputs.filter(x=>x.checked).map(x=>x.value);
      if(!targets.length||!field.value.trim()) return field.focus();
      if(now && t.setup.edit && !confirm([T.grantAgain,member(m.who).name,t.setup.folder].join('\n')))return;
      await taskAction(t,{action,targets,source:m?.id,text:field.value,quotes,confirm:now && t.setup.edit});
      if (synth && quotes.length) {delete comments[t.id];drawComments();}
    },'primary')]);if(reply)field.focus();
}
function pickOne(t,m) {
  const field=el('textarea',{rows:3,maxlength:500,placeholder:T.reasonPick});
  openSheet(T.continueWith,[el('blockquote',{},m.text.slice(0,300)),field,chipBtn(T.newWith,()=>taskAction(t,{action:'pick',source:m.id,reason:field.value}),'primary')]);
}
async function forkHere(t,m) {
  const result=await operation(t.id,'act',{action:'fork',source:m.id});
  favoritesOnly=false;
  $('#search').hidden=true;$('#search').value='';
  $('#find').setAttribute('aria-expanded','false');
  revealFork=result.id;
  go(result.id);
}
async function manageTask(t,body) {
  await operation(t.id,'manage',body);
  if ('drop' in body) {
    if(!t.archived && forms[t.id]?.mode==='compare') {
      const f=forms[t.id], dropped=new Set(f.dropped||[]);
      if(body.drop)dropped.add(body.member);else dropped.delete(body.member);
      f.dropped=[...dropped]; if(dropped.has(f.summary))f.summary='';
    }
    // A wide comparison may have been scrolled to a proposal on the right.
    const positions=[...view.querySelectorAll('.beside')].map(grid=>grid.scrollLeft);
    await tick();
    if(key()===t.id) view.querySelectorAll('.beside').forEach((grid,i)=>{grid.scrollLeft=positions[i]||0;});
    return;
  }
  shown='';await tick();
}
function isProposal(t,m) {
  return m.role==='answer' && t.setup.mode==='compare' && !m.info?.source && t.setup.members.includes(m.info?.replaces||m.who);
}
function proposalSettings(t,m,card,compared) {
  const title=compared?T.proposalSettings:T.replySettings;
  const id='proposal-menu-'+m.id;
  const menu=el('div',{id,popover:'auto',class:'proposalMenu',role:'group','aria-label':title});
  let quote='';
  const gear=el('button',{type:'button',class:'icon proposalSettings',title,
    'aria-label':title+' · '+member(m.who).name,popovertarget:id,
    onpointerdown:()=>{quote=selectedQuote(card);},
    onclick:e=>{
      e.preventDefault();
      if(menu.matches(':popover-open'))return menu.hidePopover();
      if(!e.detail)quote=selectedQuote(card);
      const r=gear.getBoundingClientRect();
      menu.showPopover({source:gear});
      const h=menu.offsetHeight, y=r.bottom+5+h<=innerHeight-8?r.bottom+5:r.top-h-5;
      menu.style.left=Math.max(8,Math.min(r.right-menu.offsetWidth,innerWidth-menu.offsetWidth-8))+'px';
      menu.style.top=Math.max(8,Math.min(y,innerHeight-h-8))+'px';
      menu.firstElementChild.focus({preventScroll:true});
    }},icon('gear'));
  const item=(label,action)=>chipBtn(label,()=>{menu.hidePopover();return action();},'proposalItem');
  if(compared)menu.append(item(T.copyAnswer,copy(m.text)));
  if(t.status!=='running')menu.append(item(T.forkHere,()=>forkHere(t,m)));
  menu.append(item(T.annotate,()=>markText(m,card,quote)),item(T.askAbout,()=>choosePeople(t,m,'reply')),
    item(T.inspect,()=>choosePeople(t,m,'review')));
  menu.append(item(T.saveReply,()=>saveBlob(new Blob([m.text]),'reply-'+m.id+'.md')));
  return [gear,menu];
}
function replyTools(t,m,card,compared=isProposal(t,m)) {
  card.id='reply-'+m.id;
  const mine=m.who==='user', tools=el('div',{class:'tools'}), body=card.querySelector('.body');
  if(!body) return;
  const info=m.info||{}, readyNow=t.status!=='running' && !t.pending?.length;
  if(!mine && m.status==='done') {
    card.classList.add('withSettings');
    body.querySelector('.meta').append(...proposalSettings(t,m,card,compared));
  }
  if(info.source) {
    const origin=t.messages.find(r=>r.id===info.source);
    const author=origin?' · '+member(origin.who).name:'';
    tools.append(chipBtn('↩ '+T.original+' #'+info.source+author,()=>jumpTo(t.id,info.source)));
    if(mine && origin)tools.append(el('blockquote',{class:'quoted'},origin.text.slice(0,280)+(origin.text.length>280?'…':'')));
  }
  if(info.reviewed)for(const id of info.reviewed)tools.append(chipBtn('↩ '+T.original+' #'+id,()=>jumpTo(t.id,id)));
  if(info.targets) tools.append(el('small',{},T.recipientsLabel+' '+info.targets.map(x=>member(x).name).join(T.comma)));
  if(m.status==='done') {
    if(mine) tools.append(chipBtn(T.copy,copy(m.text)));
    else if(compared) {
      const seat=info.replaces||m.who, dropped=!!t.setup.dropped?.includes(seat);
      card.classList.add('proposal');
      card.classList.toggle('dropped',dropped);
      if(readyNow) {
        const pick=chipBtn(T.continueWith,()=>pickOne(t,m));
        pick.disabled=dropped;
        const toggle=chipBtn(dropped?T.restoreProposal:T.dropIt,()=>manageTask(t,{drop:!dropped,member:seat,turn:m.turn}));
        toggle.classList.add('proposalToggle');
        if(!dropped && t.setup.members.length-(t.setup.dropped?.length||0)<=1) {
          toggle.disabled=true;toggle.title=say('Keep at least one proposal');
        }
        tools.append(pick,toggle);
      }
    } else {
      if(readyNow) {
        if(!t.archived && draftFirst(t.setup) && m.who===t.setup.members[0] && m.role==='answer' &&
          m===doneAnswers(t).at(-1) && !t.messages.some(r=>r.role==='review' && r.status==='done' && r.info?.source===m.id))
          tools.append(chipBtn(T.reviewNow,()=>choosePeople(t,m,'existing')));
      }
    }
    const long=m.text.length>90 || m.text.split('\n').length>3;
    if(!mine || long || body.querySelector('.results .picture')) { // foldCheck() hides the button when nothing would be hidden.
      const id='fold-'+t.id+'-'+m.id;
      const folded=mine && long ? memory.get(id)!=='0' : memory.get(id)==='1'; // Long questions start folded. A short one with pictures doesn't.
      const set=on=>{card.classList.toggle('folded',on);card.dataset.fold=on?'1':'';};
      set(folded);
      const fold=chipBtn(folded?T.unfold:T.fold,()=>{
        const on=!card.dataset.fold;set(on);memory.set(id,on?'1':'0');fold.textContent=on?T.unfold:T.fold;
      });fold.classList.add('foldControl');
      (mine || compared ? tools : body.querySelector('.meta')).append(fold);
    }
  }
  body.insertBefore(tools,body.querySelector(':scope>:is(.md,.live)')||body.querySelector(':scope>.results'));
}
// Parts to pick from. A code block stays whole and a heading goes with what follows it.
function paragraphs(text) {
  const parts=[]; let part=[], fence='';
  const end=()=>{ const s=part.join('\n').trim(); if(/[\p{L}\p{N}]/u.test(s))parts.push(s); part=[]; };
  for(const line of text.split('\n')) {
    const mark=/^\s*(```|~~~)/.exec(line)?.[1], title=part.some(s=>s.trim()) && part.every(s=>!s.trim() || /^#{1,6}\s/.test(s));
    if(!fence && !title && (!line.trim() || /^[-*] /.test(line)))end();
    if(mark)fence=fence?(mark===fence?'':fence):mark;
    part.push(line);
  }
  end();
  return parts;
}
function grams(text) {
  const clean=text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu,'');
  return new Set(Array.from({length:Math.max(1,clean.length-2)},(_,i)=>clean.slice(i,i+3)));
}
function similar(a,b) {
  let n=0;for(const s of a) if(b.has(s)) n++;
  return 2*n/(a.size+b.size)>.72;
}
function passages(t) {
  const rows = keptAnswers(t), selected=[];
  const nodes = rows.flatMap(m=>[el('h3',{},member(m.who).name),...paragraphs(m.text).map(text=>{
    const on=el('input',{type:'checkbox','aria-label':text.slice(0,60)}); selected.push({on,text,id:m.id});
    return el('div',{class:'pickPart',onclick:e=>{ if(e.target!==on && !e.target.closest('a'))on.checked=!on.checked; }},on,markdown(text));
  })]);
  const notes=commentsHere().filter(c=>rows.some(m=>m.id===c.id));
  openSheet(T.passages,[...nodes,...notes.map(c=>el('blockquote',{},c.text+' · '+c.note)),chipBtn(T.combine,()=>{
    const quotes=[...selected.filter(x=>x.on.checked).map(({text,id})=>({text,id})),...notes];
    if(quotes.length)choosePeople(t,null,'synthesize',quotes);
  },'primary')],true);
}
function comparison(t) {
  const flat=memory.get('stack')==='1', rows=keptAnswers(t);
  const bar=el('div',{class:'tools compareTools'},chipBtn(flat?T.horizontal:T.vertical,async()=>{
    memory.set('stack',flat?'0':'1'); await draw(true);
  }),chipBtn(T.unique,()=>{
    const blocks=rows.flatMap(m=>[...document.querySelectorAll('#reply-'+m.id+' .md :is(p,li,h3)')].map(node=>({node,id:m.id,set:grams(node.textContent)})));
    const on=!blocks.some(b=>b.node.classList.contains('unique'));
    for(const a of blocks) a.node.classList.toggle('unique',on && !blocks.some(b=>a.id!==b.id&&similar(a.set,b.set)));
  }));
  if(rows.length && t.status!=='running' && !t.pending?.length) {
    if(rows.length>1)bar.append(chipBtn(T.mutual,()=>choosePeople(t,null,'mutual')));
    bar.append(chipBtn(T.synthesize,()=>choosePeople(t,null,'synthesize')),chipBtn(T.passages,()=>passages(t)));
  }
  return bar;
}
function taskMarkdown(t) {
  const ids=new Set([...t.setup.members,...t.messages.filter(m=>m.who!=='user').map(m=>m.who)]);
  const md=['# '+t.title, [...ids].map(id=>member(id).name).join(T.comma)];
  for(const m of t.messages) {
    const subjects=m.info?.source?[m.info.source]:m.info?.reviewed||[];
    const subject=subjects.map(n=>' ↩ #'+n).join('');
    const name=m.who==='user'?T.you:member(m.who).name;
    md.push('## #'+m.id+' · '+name+' · '+(ROLES()[m.role]||T.you)+' · '+new Date(m.started*1000).toISOString()+subject,m.text||m.error||statusName(m.status),
      ...(t.asked||[]).filter(q=>q.message===m.id).flatMap(q=>q.body.map((f,i)=>'> '+f.question.replaceAll('\n',' ')+'\n>\n> → '+(wantsLeave(q)||asksBrowser(q)?[answerOf(q),f.note].filter(Boolean).join(' · '):q.reply?.[i]||T.notAnswered).replaceAll('\n',' '))));
  }
  return md.join('\n\n');
}
function exportTask(t) {
  saveBlob(new Blob([taskMarkdown(t)],{type:'text/markdown'}),'task-'+t.id+'.md');
}

async function openTrash() {
  const items=await api('trash'), left=t=>Math.max(1,Math.ceil((t.until-Date.now()/1000)/86400));
  openSheet(T.trash,[el('p',{class:'small'},T.trashNote),items.length?el('div',{class:'trashList'},items.map(t=>el('div',{class:'row'},
    el('div',{},el('b',{title:t.title},t.title),el('small',{},T.trashLeft(left(t)))),
    el('button',{type:'button',onclick:act(async()=>{await operation(t.id,'restore');closeSheet();go(t.id);await tick();})},T.bringBack),
    el('button',{type:'button',class:'danger',onclick:act(async()=>{
      if(!confirm(T.purgeAsk(t.title)))return;
      await operation(t.id,'purge');memory.forget(t.id);toast(T.purged);await openTrash();
    })},T.purge)))):el('p',{},T.trashEmpty)]);
}
$('#trash').onclick=act(openTrash);

const confirmed = new Map(), requests = new Map(), warned = new Map(); // By conversation
// What is left, asked for just before something is sent. A slow or failed answer never holds up the task.
async function lowLimits() {
  const none=()=>[];
  if(!state.members.some(m=>m.quota==='ready'))return none;
  let data;
  try { data=await Promise.race([api('quota'),new Promise((_,no)=>setTimeout(no,2000))]); } catch { return none; }
  return (who,model)=>{
    const q=data?.members?.find(q=>q.id===who);
    if(q?.state!=='ready' || !q.rows?.length)return [];
    // Readings on hold are newer, whoever they belong to. Those with other names may be wrong.
    const held=state.changes?.pending[who];
    if(held?.now && !held.form)q.rows=q.rows.map(r=>({...r,...held.now.find(x=>x.name===r.name)}));
    const wanted=/claude|gpt/i.test(model=modelName(who,model)) ? /claude|gpt/i : /gemini/i.test(model) ? /gemini/i : null;
    const found=quotaGroups(q).filter(g=>!g.family || !wanted || wanted.test(g.family)).map(g=>{
      const rows=g.rows.filter(r=>r.state!=='gone' && r.kind==='percent' && r.value<=data.settings.quota_low
        && !(r.resets_at && stampOf(r.resets_at)<Date.now()/1000)); // Reset since the last reading
      const cash=g.rows.filter(r=>r.kind==='amount' && r.state!=='gone'), empty=cash.every(r=>r.value<=0) && cash[0];
      const name=r=>[g.family,say(r.name)].filter(Boolean).join(' · ');
      return [...rows.map(r=>({key:[who,g.family,r.name,r.resets_at].join('|'),
        text:[r.value>0?T.lowLeft(name(r),num(r.value)):T.lowEmpty(name(r)),r.resets_at && resets(r),q.old && T.lastRead(T.ago(dur(Date.now()/1000-q.old)))].filter(Boolean).join(' · ')})),
        ...(empty?[{key:[who,empty.name].join('|'),text:T.lowEmpty(say(empty.name))}]:[])];
    });
    // The program picks the model itself, so one group with little left may not matter.
    return !wanted && found.some(rows=>!rows.length) ? [] : found.flat();
  };
}
// The user looks at the new setup, with its file access, before sending.
function swapMember(f,old,who) {
  const asks=f.mode==='custom' && f.steps.some(s=>s.edit && s.who===old);
  if(f.mode==='custom')for(const s of f.steps) { if(s.who===old) { Object.assign(s,{who,edit:false}); delete s.model; delete s.effort; } }
  else f.members=f.members.map(id=>id===old?who:id);
  if(f.summary===old)f.summary=who;
  closeSheet(); refresh();
  toast(asks ? T.swappedAsk(member(who).name) : f.allow && !several(f) && f.mode!=='custom' && !f.edit ? T.cantEdit(member(who).name) : T.swapped(member(who).name));
}
function lowRow(f,who,rows,low) {
  const others=ready().filter(m=>!everyone(f).includes(m.id));
  return el('div',{class:'warnline low'},el('span',{},rows.map(r=>r.text).join('\n')),
    others.length>0 && el('select',{'aria-label':T.swapFor(member(who).name),onchange:e=>swapMember(f,who,e.target.value)},
      options([['',T.swapHere],...others.map(m=>[m.id,m.name+(low(m.id,pair(m.id)[0]).length?' · '+T.lowToo:'')])],'')));
}
function confirmation(action, rows, details, remember=true) {
  return new Promise(resolve=>{
    const check=el('input',{type:'checkbox'});
    let yes=false;
    sheet.addEventListener('close',()=>resolve(yes && (check.checked?'skip':'yes')),{once:true});
    openSheet(action,[...rows.map(r=>typeof r==='string'?el('p',{},r):r),el('p',{class:'small pre'},details),
      remember && el('label',{class:'check'},check,T.skipHere),
      el('div',{class:'row'},chipBtn(T.close,closeSheet),chipBtn(T.send,()=>{yes=true;closeSheet();},'primary push'))]);
  });
}
async function authorize(f,body,items,at) {
  const people=body.steps||recipients(f).map(who=>({
    who,model:body.models[who],effort:body.efforts[who],edit:body.edit && editors(f).includes(who)
  }));
  const changes=people.some(s=>s.edit), metered=people.some(s=>member(s.who).kind==='api');
  const low=await lowLimits(), short=new Map();
  for(const s of people)for(const r of low(s.who,s.model)) { // One assistant can use two models with limits of their own.
    const rows=short.get(s.who)||short.set(s.who,[]).get(s.who); if(!rows.some(x=>x.key===r.key))rows.push(r);
  }
  const news=[...short.values()].flat().map(r=>r.key).filter(k=>!warned.get(at)?.has(k));
  if(!news.length && !changes && !metered && !items.length && steps(f)<2)return true;
  const lines=people.flatMap((s,i)=>[[member(s.who).name,member(s.who).route?.active?'Codex':'',modelName(s.who,s.model),effortName(s.effort),s.edit?T.canEdit:T.readOnly].filter(Boolean).join(' · '),
    short.has(s.who) && people.findIndex(x=>x.who===s.who)===i && lowRow(f,s.who,short.get(s.who),low)].filter(Boolean));
  const detail=[T[f.mode],stepLabel(f),f.mode==='review'&&!draftFirst(f)&&rounds(f)>1&&T.seriousExtra(f.milestones),f.folder||T.space,f.mode==='parallel'&&T.toCopy,metered&&T.meterNote,...items.map(i=>i.file.name)].filter(Boolean).join('\n');
  const signature=JSON.stringify([people,detail,items.map(i=>i.file.size),f.anonymous,f.early]);
  // "Don't ask again" holds for these people with this access. Someone new who may change files is always shown first.
  const skip='skip'+JSON.stringify([people.filter(s=>s.edit).map(s=>s.who).sort(),f.folder.trim()]);
  if(!news.length && (confirmed.get(at)===signature||confirmed.get(at)===skip||!changes&&confirmed.get(at)?.startsWith('skip')))return true;
  const answer=await confirmation(T.confirmSend,lines,detail);
  if(answer){confirmed.set(at,answer==='skip'?skip:signature);warned.set(at,new Set([...warned.get(at)||[],...news]));}
  return !!answer;
}
function receipt(path,body) {
  const hash=JSON.stringify(body);
  if(requests.get(path)?.hash!==hash)requests.set(path,{hash,id:crypto.randomUUID()});
  return requests.get(path).id;
}
async function dispatch(path,body) {
  const id=receipt(path,body), request={...body,request_id:id};
  for (;;) {
    try {
      const value=await api(path,request);
      if(requests.get(path)?.id===id)requests.delete(path);
      return value;
    } catch(error) {
      const report=error.folderCheck;
      if(!report?.challenge || request.folder_approval===report.challenge)throw error;
      if(!await reviewFolders(report) || requests.get(path)?.id!==id) {
        if(requests.get(path)?.id===id)requests.delete(path);
        throw Object.assign(error,{cancelled:true});
      }
      request.folder_approval=report.challenge;
    }
  }
}
// Use a separate dialog so cancelling returns to the original form, including unsent answers.
function reviewFolders(data) {
  return new Promise(resolve=>{
    const rows=data.problems.map(p=>el('li',{},
      el('code',{},p.path), el('div',{class:'small'},[p.account,T[p.reason],p.inheritance==='protected'?T.checkProtected:p.inheritance==='manual'?T.checkManual:''].filter(Boolean).join(' · '))));
    const cancel=el('button',{type:'button',class:'chip',autofocus:true,onclick:()=>box.close()},data.challenge?T.checkCancel:T.close);
    const proceed=data.challenge && el('button',{type:'button',class:'primary',onclick:()=>box.close('continue')},T.checkContinue);
    const box=el('dialog',{class:'folderReview','aria-labelledby':'folderTitle'},
      el('header',{},el('b',{id:'folderTitle'},T.checkStopped)),
      el('div',{},el('p',{},data.challenge?T.checkChoice:T.checkAdvice),el('p',{class:'pre'},data.root),
        el('ul',{class:'accessProblems'},rows)),
      el('footer',{},cancel,proceed));
    box.onclose=()=>{box.remove();resolve(box.returnValue==='continue');};
    document.body.append(box);box.showModal();
  });
}
function reportProblem(error) {
  if(error.cancelled)return;
  if(error.folderCheck)return reviewFolders({...error.folderCheck,challenge:null});
  toast(error.message);
}
function choiceFlag(title,f,field,busy) {
  return el('label',{class:'check'},el('input',{type:'checkbox',checked:!!f[field],disabled:busy,onchange:e=>{f[field]=e.target.checked;refresh();}}),title);
}
$('#browse').onclick=act(async()=>{
  const at=key(), result=await api('folder',{});
  if(result.folder && key()===at && !open) {
    $('#folder').value=result.folder;$('#folder').oninput({target:$('#folder')});$('#folder').onchange();
  }
});
function toggleMember(m) {
  return chipBtn(m.disabled?T.enable:T.disable,async()=>{
    await api('enable',{member:m.id,enabled:!!m.disabled});await reload();
  });
}
async function showPerformance() {
  const report=await api('performance'), rate=(n,k)=>Math.round(n/k*100)+'% ('+n+'/'+k+')', sample=n=>n<5?el('small',{class:'warnline'},T.smallSample):null;
  openSheet(T.performance,[
    ...Object.entries(report.members).map(([id,x])=>el('div',{class:'card'},el('b',{},member(id).name),
      el('p',{},[T.completion+' '+rate(x.done,x.n),T.avgTime+' '+elapsed(x.seconds/x.n),T.timeouts+' '+x.timeouts].join(' · ')),sample(x.n))),
    ...report.pairs.map(x=>el('div',{class:'card'},el('b',{},member(x.lead).name+' → '+member(x.reviewer).name),
      el('p',{},T.firstPass+' '+rate(x.passed,x.n)),sample(x.n))),!Object.keys(report.members).length&&el('p',{},T.noMatch)
  ]);
}
function importCard(task,fill) {
  const pick=el('select',{},options([['',T.importCard],...tasks.filter(x=>x.id!==task).map(x=>[x.id,x.title])],''));
  pick.onchange=act(async()=>{
    if(!pick.value)return;
    const {card}=await api('tasks/'+pick.value+'/notes');
    if(!card.value)return toast(T.noCard);
    fill(card.value);
  });return pick;
}

// Drafts are per task. Never put a File or an apparent credential in storage.
function safeDraft(text) {
  return !/(?:\b(?:sk[-_]|gh[pousr]_|github_pat_|xox[baprs]-|AIza|AKIA)\S{6,}|(?:password|passwd|token|secret|api[-_ ]?key|密码|密钥|口令|令牌)\s*[:=：]\s*\S|bearer\s+\S+|-----BEGIN [^-]*PRIVATE KEY)/i.test(text)
    && !(text.match(/[A-Za-z0-9+_=-]{36,}/g) || []).some(x => /[a-z]/.test(x) && /[A-Z]/.test(x) && /\d/.test(x)); // Paths, commits and ids are fine.
}
function rememberDraft(at,text) {memory.set('draft-'+at,safeDraft(text)?text:'');}
function mention(text) {
  const match=text.match(/(?:^|\s)@([^\s@]*)$/), list=$('#mentions');
  list.replaceChildren();
  if(!match || open?.status==='running')return;
  for(const m of ready().filter(m=>(m.name+' '+m.id).toLowerCase().includes(match[1].toLowerCase()))) {
    list.append(chipBtn(m.name,()=>{
      const f=form();
      if(f.mode==='custom'||f.mode==='solo') {setMode('solo');put(0,m.id);}
      else if(!f.members.includes(m.id)) {
        if(f.mode==='review'||f.members.length>=seats[f.mode])put(0,m.id);else choose(m.id);
      } else if(f.dropped?.includes(m.id)) return toast(T.dropped);
      const field=$('#text');field.value=text.slice(0,-match[1].length-1);
      field.oninput({target:field});field.focus();
    }));
  }
}
function commonTheme() {return matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';}
const followTheme = () => el('label', { class: 'check' }, el('input', { type: 'checkbox', id: 'followTheme', checked: !memory.get('theme'), onchange: e => {
  const now = document.documentElement.dataset.theme;
  memory.set('theme', e.target.checked ? '' : now);
  if (e.target.checked && commonTheme() !== now) turnTheme(commonTheme(), e);
} }), T.themeAuto);
matchMedia('(prefers-color-scheme: dark)').addEventListener?.('change',()=>{if(!memory.get('theme'))turnTheme(commonTheme());});
function cells(line) {
  return line.trim().replace(/^\||\|$/g,'').split(/(?<!\\)\|/).map(s=>s.trim().replaceAll('\\|','|'));
}
function tableStart(lines,i) {
  return lines[i]?.includes('|') && lines[i+1]?.includes('|') && cells(lines[i+1]).every(s=>/^:?-{3,}:?$/.test(s));
}
function tableView(lines,i) {
  const tr=(line,tag)=>el('tr',{},cells(line).map(c=>el(tag,{},inline(c))));
  const head=tr(lines[i],'th'),rows=[];i+=2;
  while(lines[i]?.includes('|'))rows.push(tr(lines[i++],'td'));
  return [el('div',{class:'sheet'},el('table',{},el('thead',{},head),el('tbody',{},rows))),i];
}
function listText(text) {
  const found=/^\[([ xX])\]\s+/.exec(text);
  return found ? [el('input',{type:'checkbox',disabled:true,checked:found[1]!==' '}),' ',inline(text.slice(found[0].length))] : inline(text);
}
const canPreview=f=>!!f.image||(/\.(txt|md|csv|tsv|json|log|py|js|css|yaml|yml|toml|srt|sql)$/i.test(f.name)&&f.size<=1024*1024);
async function filePanel(task,f) {
  const {path}=await operation(task,'file',{id:f.id});
  const load=()=>binary('tasks/'+task+'/files/'+f.id);
  const text=/\.(txt|md|csv|tsv|json|log|py|js|css|yaml|yml|toml|srt|sql)$/i.test(f.name) && f.size<=1024*1024;
  openSheet(f.name,[f.image?preview(load,f.name,true):text?el('pre',{class:'diff'},await (await load()).text()):null,
    el('small',{class:'pre'},path),el('div',{class:'tools'},chipBtn(T.pathCopy,copy(path)),chipBtn(T.showFile,()=>operation(task,'file',{id:f.id,show:true})),chipBtn('↓ '+f.name,download(task,f.id,f.name),'primary'))],true);
}
function linkAssets(card,t,files,labels) {
  const md=card.querySelector('.md');
  if(!md||!files.length)return;
  const walker=document.createTreeWalker(md,NodeFilter.SHOW_TEXT),nodes=[];
  while(walker.nextNode()) nodes.push(walker.currentNode);
  for(const node of nodes) {
    if(node.parentElement.closest('pre,button,a'))continue;
    const value=node.textContent;
    const parts=[];
    let offset=0;
    while(offset<value.length) {
      let next=null,pos=value.length;
      for(const file of files) {
        if(['deleted','oversize'].includes(file.kind)||!file.name)continue;
        const at=value.indexOf(file.name,offset);
        if(at>=0 && (at<pos || at===pos && file.name.length>next.name.length)){pos=at;next=file;}
      }
      if(!next)break;
      const file=next;
      parts.push(value.slice(offset,pos),chipBtn(labels.get(file.id)||file.name,()=>filePanel(t.id,file),'link'));
      offset=pos+file.name.length;
    }
    if(parts.length)node.replaceWith(...parts,value.slice(offset));
  }
}

// The zones people here use most come first. The rest are found by typing a city, a country or its zone name.
const TOP_ZONES=['America/New_York','America/Los_Angeles','Asia/Shanghai','Asia/Tokyo','Asia/Seoul'];
const cityOf=id=>T.cities[TOP_ZONES.indexOf(id)] || id.split('/').slice(1).join(' · ').replaceAll('_',' ') || id;
const zonePart=(id,style,where=LOCALE[lang])=>new Intl.DateTimeFormat(where,{timeZone:id,timeZoneName:style}).formatToParts(new Date()).find(p=>p.type==='timeZoneName')?.value||'';
const zoneOffset=id=>zonePart(id,'shortOffset','en-US').replace('GMT','UTC').replace('-','−')||'UTC';
const zoneLabel=id=>id==='UTC'?id:cityOf(id)+' · '+zoneOffset(id);
let zoneWords=null; // Built once per language: what can be typed to find a zone
function findZones(text) {
  if(zoneWords?.lang!==lang) {
    const all=[...new Set([...TOP_ZONES,'UTC',...Intl.supportedValuesOf?.('timeZone')||[]])];
    zoneWords={lang,rows:all.map((id,at)=>{
      const top=TOP_ZONES.indexOf(id), extra=top<0?[]:['en','zh','ko','ja'].map(l=>TEXT[l].cities[top]).concat(['new york nyc est edt niuyue','la pst pdt luoshanji san francisco','beijing peking china cst','tokyo japan jst dongjing riben','seoul korea kst shouer hanguo'][top]);
      let named=''; try { named=zonePart(id,'long')+' '+zonePart(id,'long','en-US'); } catch { /* An unknown zone is still found by its id. */ }
      const words=[id.replaceAll('_',' '),...extra,named].join(' ').toLowerCase();
      return {id,at,words,starts:words.split(/[\s/]+/)};
    })};
  }
  const want=text.trim().toLowerCase().replaceAll('_',' '); if(!want) return zoneWords.rows.map(r=>r.id);
  const rank=r=>r.words.includes(want) ? (r.starts.some(w=>w.startsWith(want.split(' ')[0]))?0:1) : 2;
  return zoneWords.rows.map(r=>[rank(r),r.at,r.id]).filter(r=>r[0]<2).sort((a,b)=>a[0]-b[0]||a[1]-b[1]).map(r=>r[2]);
}
$('#zoneChoice').onclick=()=>{
  const now=memory.get('zone')||'', list=el('div',{class:'zones',role:'listbox','aria-label':T.timeZone});
  const choose=id=>async()=>{memory.set('zone',id);clock();closeSheet();await draw(true);};
  const row=(id,name,note)=>el('button',{type:'button',role:'option','aria-selected':String(id===now),onclick:act(choose(id))},el('span',{},name),el('small',{},note));
  const show=()=>{
    const found=findZones(field.value), some=found.slice(0,60);
    list.replaceChildren(...[!field.value.trim() && row('',T.systemZone,''),...some.map(id=>row(id,id==='UTC'?id:cityOf(id),id==='UTC'?'':zoneOffset(id)+' · '+id.split('/')[0].replaceAll('_',' '))),
      !found.length && el('p',{class:'small'},T.noMatch),found.length>some.length && el('p',{class:'small'},T.typeMore(found.length-some.length))].filter(Boolean));
  };
  const field=el('input',{type:'search',maxlength:40,placeholder:T.zoneSearch,'aria-label':T.zoneSearch,oninput:show,onkeydown:e=>{
    if(e.key==='Enter' && field.value.trim() && !e.isComposing && e.keyCode!==229) { e.preventDefault(); list.querySelector('button')?.click(); }
    if(e.key==='ArrowDown') { e.preventDefault(); list.querySelector('button')?.focus(); }
  }});
  list.onkeydown=e=>{ const to=e.key==='ArrowDown'?'nextElementSibling':e.key==='ArrowUp'?'previousElementSibling':''; if(to) { e.preventDefault(); const n=document.activeElement[to]; n?.tagName==='BUTTON'?n.focus():to[0]==='p' && field.focus(); } };
  openSheet(T.timeZone,[el('p',{class:'small'},T.zoneNote),field,list]); show(); field.focus();
};
$('#defaultHere').onclick=()=>{
  if(!form().folder.trim())return $('#folder').focus();
  memory.set('defaultFolder',form().folder.trim());$('#forgetFolder').hidden=false;toast(T.saved);
};
$('#forgetFolder').onclick=()=>{
  memory.set('defaultFolder','');$('#forgetFolder').hidden=true;
  $('#folder').value='';$('#folder').oninput({target:$('#folder')});$('#folder').onchange();
};

// A follow-up may turn out to be about something else. The assistant that answers says so, see core/topics.py, and the user picks where the message goes.
let topicChosen = null, topicOffered = null, topicOpen = false; // topicChosen: the text whose place the user has just picked
const checksTopic = (f, at, text) => !!at && !!open?.topicGuard && !commentsHere().length && ['solo', 'review'].includes(f.mode) && !(topicChosen?.id === at && topicChosen.text === text);
const occupied = id => !!(drafts[id] || memory.get('draft-' + id) || baskets[id]?.length || comments[id]?.length);

// The message waits on the server until a choice is made. Escape, another page or a new window lose neither it nor a newer draft.
function drawTopic() {
  const pending = open?.topicDraft, notice = $('#topicNotice');
  notice.hidden = !pending || open.status === 'running';
  if (notice.hidden) return;
  notice.textContent = T.topicResume; notice.onclick = act(placeMessage);
  if (pending !== topicOffered && !topicOpen) setTimeout(() => {
    if (pending === open?.topicDraft && pending !== topicOffered && !topicOpen && !sending && settled() && !occupied(key()) && !document.hidden && !document.querySelector('dialog[open]')) notice.click();
  }, 0);
}

// Resolves to 'new', 'here', 'cancel', a task from the list, or null.
function pickPlace(found, direct) {
  return new Promise(resolve => {
    const source = key(), choices = el('div', { class: 'topicPlaces' });
    let chosen = null;
    const close = value => () => { chosen = value; box.close(); };
    const option = (symbol, title, detail, pick, props = {}) => el('button', { type: 'button', class: 'topicOption', onclick: pick, ...props }, icon(symbol), el('span', {}, el('b', { title }, title), el('small', {}, detail)));
    const other = option('chat', T.topicOther, T.topicMove, act(list), { 'data-topic': 'other' });
    async function list() {
      const rows = (await operation(source, 'topic', { list: true })).tasks;
      if (!box.open || key() !== source) return;
      const names = el('div', { class: 'topicPlaces' }), search = el('input', { type: 'search', placeholder: T.searchHint, 'aria-label': T.searchHint });
      search.oninput = () => {
        const words = search.value.trim().normalize('NFKC').toLowerCase(), match = rows.filter(t => t.title.normalize('NFKC').toLowerCase().includes(words));
        names.replaceChildren(...match.length ? match.map(t => option('chat', t.title, occupied(t.id) ? T.topicOccupied : [when(t.updated), statusName(t.status)].join(' · '), close(t), { 'data-topic': t.id, disabled: occupied(t.id) })) : [el('small', {}, T.noMatch)]);
      };
      search.oninput();
      choices.replaceChildren(el('div', { class: 'row topicSearch' }, search, el('button', { type: 'button', class: 'chip', 'data-topic': 'back', onclick: () => { start(); other.focus(); } }, T.topicBack)), names);
      search.focus();
    }
    const start = () => choices.replaceChildren(
      option('plus', direct ? T.topicSendNew : T.newChat, occupied('') ? T.topicOccupied : direct ? T.topicApart : T.topicReview, close('new'), { 'data-topic': 'new', disabled: occupied('') }), other);
    if (!found.redacted) start();
    const line = found.text.trim().split('\n', 1)[0].slice(0, 100);
    const box = el('dialog', { class: 'folderReview topicChoice', 'aria-labelledby': 'topicTitle', 'aria-describedby': 'topicWhy' },
      el('header', {}, el('b', { id: 'topicTitle' }, T.topicTitle)),
      el('div', {}, el('p', { id: 'topicWhy' }, found.redacted ? T.topicMasked : T.topicWhy),
        el('dl', {}, el('dt', {}, T.topicHere), el('dd', { title: open.title }, open.title), el('dt', {}, T.topicMessage), el('dd', { title: line }, line)),
        found.files.length > 0 && el('small', {}, found.files.map(f => f.name).join(' · ')), choices),
      el('footer', {}, el('button', { type: 'button', class: 'chip', autofocus: true, 'data-topic': 'cancel', onclick: close('cancel') }, T.topicEdit),
        !found.redacted && el('button', { type: 'button', class: 'chip', 'data-topic': 'here', onclick: close('here') }, T.topicStay)));
    const leave = () => box.close();
    addEventListener('hashchange', leave);
    box.onclose = () => { removeEventListener('hashchange', leave); box.remove(); resolve(chosen); };
    document.body.append(box); box.showModal();
  });
}

async function placeMessage() {
  const from = key(), item = open?.topicDraft;
  if (!item || topicOpen || sending || !settled() || open.status === 'running') return;
  if (occupied(from)) return toast(T.topicBusy);
  topicOpen = true; topicOffered = item;
  const setup = JSON.stringify(form()), turn = open.messages.at(-1)?.turn;
  const same = () => key() === from && settled() && open?.topicDraft === item && open.status !== 'running' && !sending && !occupied(from) && open.messages.at(-1)?.turn === turn && JSON.stringify(form()) === setup;
  try {
    const found = await operation(from, 'topic', { item });
    if (!same()) return toast(T.topicChanged);
    // A new task starts without file access, folder or browser. If this one had them, the user looks at it first.
    const f = form(), direct = f.mode === 'solo' && !f.edit && !f.browser && !open.setup.browser && f.folder === (memory.get('defaultFolder') || '');
    const choice = await pickPlace(found, direct);
    if (!choice) return;
    const to = choice === 'new' ? '' : choice.id || from;
    if (choice.id) {
      let target; try { target = await api('tasks/' + to); } catch { return toast(T.topicGone); }
      if (target.title !== choice.title) return toast(T.topicChanged);
    }
    if (!same()) return toast(T.topicChanged);
    if (occupied(to)) return toast(T.topicOccupied);
    const files = found.files.map(({ id, name, size }) => ({ id, file: { name, size, type: '' } }));
    $('#dock').inert = true; // Only one window gets the message. Nothing is sent if this fails.
    try { await operation(from, 'topic', { item, take: true }); } finally { $('#dock').inert = false; }
    const ready = same() && !occupied(to);
    if (key() === from) { open.topicDraft = null; $('#topicNotice').hidden = true; }
    if (ready && to !== from) return await moveMessage(from, to, found.text, files, direct);
    drafts[from] = found.text; rememberDraft(from, found.text); baskets[from] = files;
    if (key() === from && settled()) { $('#text').value = found.text; drawFiles(); canSend(); $('#text').focus(); }
    if (!ready) return toast(T.topicChanged);
    if (found.redacted) return toast(T.topicMasked);
    if (choice === 'here') { confirmed.delete(from); topicChosen = { id: from, text: found.text }; await submit(); }
  } finally { topicOpen = false; }
}

async function moveMessage(from, to, text, files, direct) {
  if (!to) {
    const f = form();
    forms[''] = f.mode === 'solo' ? { ...blank(...f.members), models: { ...f.models }, efforts: { ...f.efforts } } : blank();
    delete modeChoices['']; confirmed.delete(''); warned.delete('');
  }
  drafts[to] = text; rememberDraft(to, text); baskets[to] = files;
  topicChosen = to ? { id: to, text } : null;
  go(to);
  if (!to && direct) {
    await draw();
    if (settled() && !key() && $('#text').value === text && !blocked(form())) return submit();
  }
  toast(T.topicMoved);
}
