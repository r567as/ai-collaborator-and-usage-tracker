// Runs the page's own scripts in a small simulated page. test_hub.py starts it when Node.js is installed.
//     node tests/page_checks.cjs
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = name => fs.readFileSync(path.join(__dirname, '..', name), 'utf8');
let issues = 0, count = 0;
function check(name, good, evidence) {
  count++;
  if (!good) issues++;
  console.log(good ? 'PASS ' : 'ISSUE', name, JSON.stringify(evidence));
}

class Element {
  constructor(tag) {
    this.tag = tag;
    this.style = { setProperty(name, value) { this[name] = value; } };
    this.dataset = {};
    this.children = [];
    this.text = this.value = '';
    this.hidden = this.disabled = this.isConnected = false;
    this.offsetWidth = 0;
    const classes = new Set();
    this.classList = {
      add: x => classes.add(x), remove: x => classes.delete(x), contains: x => classes.has(x),
      toggle: (x, on) => on ? classes.add(x) : classes.delete(x)
    };
  }
  set className(v) { v.split(' ').forEach(this.classList.add); }
  set textContent(v) { this.text = v; this.children = []; }
  get textContent() { return this.text + this.children.map(x => x.textContent ?? x).join(''); }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.text = ''; this.children = nodes; }
  get firstElementChild() { return this.children[0]; }
  get lastElementChild() { return this.children.at(-1); }
  setAttribute(k, v) {
    (this.attributes ||= {})[k] = v;
    if (k === 'id') this.id = v;
    if (k.startsWith('data-')) this.dataset[k.slice(5)] = String(v);
  }
  removeAttribute() {}
  querySelector() { return null; }
  querySelectorAll() { return []; }
  contains() { return false; }
  focus() {}
}

const taskId = '123456789abc';
const setup = { mode: 'solo', members: ['a'], folder: 'project', edit: true, rounds: 1, models: {}, summary: '' };
function page() {
  const nodes = new Map(), calls = [];
  const select = s => {
    if (!nodes.has(s)) nodes.set(s, new Element(s));
    return nodes.get(s);
  };
  for (const id of ['#help', '#folderButton', '#relay', '#rowMenu', '#flowButton']) select(id).append(new Element('child'));
  const document = {
    hidden: true, querySelector: select, querySelectorAll: () => [],
    documentElement: new Element('html'), body: new Element('body'),
    createElement: t => new Element(t), createElementNS: (_, t) => new Element(t),
    getElementById: k => select('#' + k), addEventListener() {}
  };
  const transport = { reply: async () => ({id: taskId}) };
  const sandbox = {
    document, Intl, Blob, URL, crypto:require('node:crypto'), navigator: { language: 'en' }, location: { hash: '' },
    matchMedia: () => ({ matches: false }), setTimeout() {}, clearTimeout() {}, setInterval() {},
    addEventListener() {}, ResizeObserver: class { observe() {} },
    fetch: async (url, init) => {
      const body = init.body ? JSON.parse(init.body) : undefined;
      if (body || url !== '/api/page') calls.push({ url, body }); // Every page starts by reading what it remembers.
      const data = await transport.reply(url, body);
      return { ok: true, json: async () => data };
    }
  };
  vm.createContext(sandbox);
  const run = source => vm.runInContext(source, sandbox);
  for (const file of ['web/text.js', 'web/said.js', 'web/motion.js', 'web/app.js', 'web/work.js', 'web/track.js', 'web/actions.js', 'web/start.js']) {
    vm.runInContext(read(file), sandbox, { filename: file });
  }
  run("confirmation = async () => true");
  run("state = { unlocked:true, channels:[], running:[], usage:0, problems:[], members:['A','B','C'].map(n => ({ id:n.toLowerCase(), name:n, models:[], kind:n==='C'?'api':'cli', can_edit:n!=='C', connected:true })) }");
  const go = async id => { sandbox.location.hash = '#' + id; await run('draw()'); };
  function restore(row) {
    sandbox.row = row;
    run("open=row; location.hash='#'+row.id; delete forms[row.id]; refresh()");
  }
  const form = () => JSON.parse(run('JSON.stringify(form())'));
  run("memory.set('guide', '1'); $('#text').value='example'; refresh()");
  return { run, go, form, restore, calls, select, transport };
}

function languages() {
  const { run } = page();
  const keys = run('Object.keys(TEXT.en).join()');
  for(const language of ['en','zh','ko','ja']) {
    const sample=run("T=TEXT."+language+"; limitRow({name:'7 days',value:21,length:604800,period:79,resets_at:'2026-12-28T00:00:00Z',runs_out:1798000000,mood:'critical'},true).textContent");
    check('Usage forecast and early discussion label in '+language,!!sample && run("typeof T.endDiscussionEarly==='string' && typeof T.early==='function'"),sample);
  }
  for (const l of ['zh', 'ko', 'ja']) check('Same entries in ' + l, run(`Object.keys(TEXT.${l}).join()`) === keys, l);
  check('Every message has three translations', run('SAID.every(r => r.length === 4 && r.slice(1).every(x => typeof x === "string" && x))'), run('SAID.length'));
  check('No part of a message gets lost', run('SAID.every(r => (r[0].source.match(/(?<!\\\\)\\((?!\\?:)/g) || []).length === new Set(r[1].match(/\\$\\d/g)).size && r.slice(2).every(x => new Set(x.match(/\\$\\d/g)).size === new Set(r[1].match(/\\$\\d/g)).size))'), 'counts');
  run("lang = 'zh'; T = TEXT.zh");
  run("state={members:[{id:'a',name:'A',connected:true}]}; window7={name:'7 days',kind:'percent',value:9,length:604800,period:91,used:{used:3,partial:true},at:1000,mood:'danger'}; window5={name:'5 hours',kind:'percent',value:80,length:18000,period:20,used:{used:20},at:1000,mood:'fine'}");
  const card=run("trackCards({id:'a',rows:[window5,window7],moods:{percent:'danger'}},{live:true,last:1000,now:1000})[0]"), words=card.textContent;
  check('A tracking card shows use and what is left, without the bars of the usage page', words.includes('7 天额度') && words.includes('91%') && words.includes('9%') && words.includes('部分消耗没有记录到') && !card.querySelector('.bar') && card.classList.contains('alarm'), words);
  check('A card gives its last reading only if it is older than the page', !words.includes('最后成功抓取') && run("trackCards({id:'a',rows:[window7]},{live:true,last:9000,now:9000})[0].textContent").includes('最后成功抓取'), words);
  check('Times on the tracking page follow the chosen time zone', run("memory.set('zone','UTC');const u=clockTime(1000);memory.set('zone','Asia/Tokyo');const j=clockTime(1000);memory.set('zone','');u==='0:16'&&j==='9:16'||u+' '+j")===true, run("clockTime(1000)"));
  const pools=run("quotaGroups({rows:[{name:'Claude & GPT · 5 hours',kind:'percent',at:2,mood:'fine'}, {name:'Gemini: 7 days',kind:'percent',mood:'critical'}, {name:'Claude & GPT: 7 days',kind:'percent',mood:'watch'}, {name:'Claude & GPT: 5 hours',kind:'percent',at:1,state:'gone'}]})");
  check('Independent quota cards use the correct warnings and keep newer readings', pools.length===2 && pools[0].family==='Gemini' && pools[0].mood==='critical' && pools[1].mood==='watch' && pools[1].rows.length===2 && pools[1].rows[0].at===2,JSON.stringify(pools));
  for(const name of ['Claude & GPT','Claude and GPT'])check('Gemini comes before '+name,run(`quotaGroups({rows:[{name:'${name}: 7 days',kind:'percent'},{name:'Gemini: 7 days',kind:'percent'}]}).map(g=>g.family)[0]`)==='Gemini',name);
  check('Localized quota labels and currency',run("say('Claude & GPT · 5 hours')==='Claude & GPT · 5 小时' && say('Balance (CNY)')==='余额（CNY）' && say('7 days')==='7 天'"),'labels');
  run("lang = 'ja'; T = TEXT.ja");
  check('A message is translated and its details stay', run("say('Codex stopped with exit code 1\\nmore <b>text</b>')") === 'Codex は終了コード 1 で停止しました\nmore <b>text</b>', run("say('Codex stopped with exit code 1')"));
  check('Unknown messages stay as they are', run("say('Something new')") === 'Something new', 'ok');
  for (const [system, want] of [['ko-KR', 'ko'], ['ja', 'ja'], ['zh-TW', 'zh'], ['fr-FR', 'en'], ['en-GB', 'en']]) check('Computer language ' + system, run(`navigator.language = '${system}'; pickLang()`) === want, want);
}

async function notices() {
  const { run, calls, transport } = page();
  const kinds = ['done', 'needs_you', 'failed', 'quota_low'], chat = { name: 'chat', on: true, title: false, events: ['failed'] };
  transport.reply = async url => url.startsWith('/api/state') ? run('state') : [];
  run(`state.popup = ${JSON.stringify({ on: false, events: kinds, title: false, problem: null })}; state.channels = [${JSON.stringify(chat)}]; location.hash = '#connections'; draw = async () => {}`);
  check('A switch that is off hides its choices', run("noticeRow(state.popup, 'popup', {}, 'x', 'y').length") === 1 && run("noticeRow(state.channels[0], 'notify', { name: 'chat' }, 'x', 'y').length") === 3, 'rows');
  await run("noticeRow({ ...state.popup, on: true }, 'popup', {}, 'x', 'y')[1].firstElementChild.firstElementChild.onchange({ target: { checked: false } })");
  await run("noticeRow(state.channels[0], 'notify', { name: 'chat' }, 'x', 'y')[1].firstElementChild.firstElementChild.onchange({ target: { checked: true } })");
  const failed = run("noticeRow({ ...state.channels[0], last: { error: 'HTTP 404' } }, 'notify', { name: 'chat' }, 'x', 'y')");
  check('A chat app that failed says so', failed.length === 4 && failed[3].textContent === 'HTTP 404', failed.length);
  const sent = calls.filter(c => c.body).map(c => [c.url, JSON.stringify(c.body)]);
  check('Pop-ups and chat apps are saved separately', JSON.stringify(sent) === JSON.stringify([['/api/popup', JSON.stringify({ events: { done: false } })], ['/api/notify/set', JSON.stringify({ name: 'chat', events: { done: true } })]]), sent);
}

async function clicks() {
  const { run, calls } = page(); const at = () => run('location.hash');
  run("state.goto = { id: 1, to: 'usage' }; document.hasFocus = () => false; followClick()");
  check('A window in the background leaves a click on a pop-up alone', at() === '' && !calls.length, at());
  run("document.hasFocus = () => true; followClick()"); await null;
  check('The window in front follows it and says so', at() === 'usage' && calls.at(-1).url === '/api/looking' && calls.at(-1).body.went === 1, calls.at(-1));
  run("location.hash = ''; followClick()");
  check('It follows a click only once', at() === '', at());
}

async function usageQuestions() {
  const { run, calls, transport } = page(); const settle = async () => { for (let i = 0; i < 12; i++) await null; };
  const sent = u => calls.filter(c => c.url === u), title = () => run("document.querySelector('#sheetTitle').textContent");
  transport.reply = async url => url === '/api/quota/prompt' ? { member: 'a', at: 5 } : {};
  run("var opened=false,typing=null;const find=document.querySelector;document.querySelector=q=>q==='dialog[open]'?(opened?{}:null):find(q);Object.defineProperty(document,'activeElement',{get:()=>typing});var closing=[];sheet.addEventListener=(n,f)=>closing.push(f);sheet.removeEventListener=(n,f)=>{closing=closing.filter(x=>x!==f)};document.hasFocus=()=>true;sheet.showModal=()=>{opened=sheet.open=true};sheet.close=()=>{opened=sheet.open=false;for(const f of closing.splice(0))f()}");
  run("sheet.open=false;var why=[{kind:'jump',name:'7 days',before:20,after:90,due:9e8,reset:9e8}];state.changes={active:{},known:{},ask:true,pending:{a:{at:5,rows:[],why,count:1,more:0}}};state.news={b:{added:['new-model'],gone:[],efforts:[]}}");
  run("typing={tagName:'TEXTAREA',id:'text',value:'my draft'}"); await run('askUsage()');
  check('No question while the user is writing', !run('opened') && !sent('/api/quota/prompt').length, calls);
  run('typing=null'); await run('askUsage()'); run('modelNews()');
  check('A usage change asks by itself, with the values before and after', title().includes('What happened') && run("document.querySelector('#sheetBody').textContent").includes('20% → 90%'), title());
  check('News about models waits and is not marked as seen', run('newsAt') === null && !sent('/api/models/seen').length, title());
  run('closeSheet();state.changes.ask=false;modelNews()');
  check('It comes once the question is closed', title() === run('T.newsTitle'), title());
  run("state.changes.pending.b={at:7,rows:[],why,count:1,more:0};state.changes.ask=true"); await run('askUsage()');
  const claims = () => sent('/api/quota/prompt').filter(c => !c.body?.member), marked = () => sent('/api/quota/prompt').filter(c => c.body?.member);
  check('A question waits for the news and is not used up', title() === run('T.newsTitle') && claims().length === 1, claims());
  check('A question left for later is marked as seen', marked().length === 1 && marked()[0].body.at === 5, marked());
  transport.reply = async url => url === '/api/quota/prompt' ? { member: 'b', at: 7 } : {};
  run('closeSheet()'); await settle(); await run('askUsage()');
  check('Then it comes too', sent('/api/models/seen').length === 1 && title().startsWith('B'), title());
  run("state.folder='C:/hub';usageQuestion('b',{active:{},known:{},pending:{b:{at:8,rows:[],count:1,more:0,why:[{kind:'limits',before:['7 days'],after:['30 days']}]}}})");
  const help = run("document.querySelector('#sheetBody').textContent");
  check('Other names or units send the user to their coding AI', title().includes('form') && help.includes('AGENTS.md') && !help.includes('reset card') && help.includes('plan changed'), help);
  for (const l of ['en', 'zh', 'ko', 'ja']) check('Every kind of change has words in ' + l, run("T=TEXT." + l + ";changeLines({rows:[],why:[{kind:'plan',before:'plus',after:'pro'},{kind:'limits',before:['7 days'],after:['30 days']},{kind:'window',name:'5 hours',on:false},{kind:'unit',name:'x',before:1,after:2,units:[null,'USD']},{kind:'again',name:'7 days',before:1,after:90},{kind:'drop',name:'7 days',before:90,after:1,due:9e8}]}).textContent").search(/undefined|null|NaN/) < 0, l);
  run('T=TEXT.en');
  run("state.changes.pending.b.form=true;var week=[{name:'7 days',kind:'percent',value:80,length:604800,period:20,used:{used:3},at:1000,mood:'fine'}];var cards=()=>trackCards({id:'b',rows:week,moods:{percent:'fine'}},{live:true,last:1000,now:1000})[0].textContent+modelCard({...state.members[1]},{id:'b',state:'ready',mood:'fine',rows:week}).textContent");
  check('Both usage pages mark a member whose usage has another form', run("cards().split(T.formIssue).length") === 3 && !run('cards()').includes(run('T.moods.fine')), run('cards()'));
  run('state.changes.pending.b.form=false'); check('Other questions leave the cards as they are', !run('cards()').includes(run('T.formIssue')), run('cards()'));
  run("state.changes.pending.b.why=why;usageQuestion('b',state.changes)");
  transport.reply = async () => { throw Object.assign(Error('Choose another account'), { status: 400 }); };
  run("var link=[];const each=n=>{if(n?.onclick)link.push(n);for(const c of n?.childNodes||n?.children||[])each(c)};each(document.querySelector('#sheetBody'))");
  await run("link[0].onclick({currentTarget:link[0]})"); await settle();
  check('An answer that is refused leaves the window open', run('opened'), run('link.length'));
  transport.reply = async url => url === '/api/quota/prompt' ? { member: 'b', at: 7 } : {};
  run('delete state.changes.pending.b;state.changes.ask=false'); await run('askUsage()');
  run("state.changes.pending.a.at=9;state.changes.ask=true;claimed=null"); const asks = claims().length;
  await Promise.all([run('askUsage()'), run('askUsage()'), run('askUsage()')]);
  check('Several looks at once use up one question', claims().length === asks + 1, claims().length - asks);
  run('closeSheet();delete state.changes.pending.a;state.changes.ask=false'); await run('askUsage()');
  check('It closes once it has been answered in another window', !run('opened'), title());
  // Several windows, and answers that come late
  run("document.hasFocus=()=>false;state.changes.pending.a={at:11,rows:[],why,count:1,more:0};state.changes.ask=true"); const before = claims().length; await run('askUsage()');
  check('A window that is not in front leaves the question to the others', claims().length === before && !run('opened'), claims().length);
  run('document.hasFocus=()=>true'); transport.reply = async url => url === '/api/quota/prompt' ? { member: 'b', at: 12, changes: { active: {}, known: {}, ask: false, pending: { b: { at: 12, rows: [], why: run('why'), count: 1, more: 0 } } } } : {};
  await run('askUsage()');
  check('A question the page did not know yet is shown at once', run('opened') && title().startsWith('B'), title());
  run("openSheet('Performance','report')"); const news = sent('/api/models/seen').length; run('closeSheet()'); await run('askUsage()');
  check('A question that another window replaced comes back', title().startsWith('B') && run('opened'), title());
  run("usageAsk.writing=()=>'work';state.changes.pending={}"); await run('askUsage()');
  check('A label that is being written stays', run('opened'), title()); run('closeSheet()');
  let answer; run("state.changes.pending.b={at:13,rows:[],why,count:1,more:0};usageQuestion('b',state.changes);link=[];each(document.querySelector('#sheetBody'))");
  transport.reply = url => url === '/api/quota/account' ? new Promise(done => { answer = done; }) : Promise.resolve({});
  const late = run("link[0].onclick({currentTarget:link[0]})"); await settle(); run("closeSheet();newsAt=null;state.news={b:{added:['x'],gone:[],efforts:[]}};modelNews()"); answer({}); await settle();
  check('A late answer does not close the news', run('opened') && title() === run('T.newsTitle') && sent('/api/models/seen').length === news, title());
  run('closeSheet()'); check('The news says what was shown', sent('/api/models/seen').at(-1).body.news.b.added[0] === 'x', sent('/api/models/seen').at(-1));
  run("T=TEXT.zh"); check('Names that read the same are shown as they are', run("changeLines({rows:[],why:[{kind:'limits',before:['5 hours'],after:['5 hour']}]}).textContent").includes('5 hours → 5 hour'), run("changeLines({rows:[],why:[{kind:'limits',before:['5 hours'],after:['5 hour']}]}).textContent")); run('T=TEXT.en');
  check('Values in an earlier unit are not on the cards', run("quotaGroups({rows:[{name:'Credit',kind:'amount',value:5},{name:'Credit (USD)',kind:'amount',value:9,old:true}]})[0].rows.length") === 1, 0);
}

async function controls() {
  languages();
  await notices();
  await clicks();
  await usageQuestions();
  for (const lang of ['en', 'zh', 'ko', 'ja']) {
    const { run, select, calls } = page();
    run("lang='" + lang + "'; T=TEXT[lang]; words()");
    run("$('#mode').onchange({target:{value:'compare'}}); $('#recipients').lastElementChild.onclick()");
    run("$('#options').lastElementChild.lastElementChild.onchange({target:{value:'c'}})");
    run("$('#recipients').lastElementChild.onclick(); $('#recipients').children[2].lastElementChild.onclick()");
    const label = select('#note').textContent;
    await run('sendNow()');
    const { members, summary } = calls.at(-1).body;
    check('Conclusion recipient visible or cleared (' + lang + ')',
      !summary || members.includes(summary) || label.includes('C'), {label, members, summary});
  }
  {
    const { run, form, go, transport, calls } = page();
    transport.reply = async () => ({id:taskId,title:'Temporary task',status:'done',updated:10,setup,messages:[]});
    await go(taskId);
    await run(`$('#text').value='unsent'; $('#text').oninput({target:$('#text')});
      api=async()=>{throw Object.assign(Error('No such task'), {status:404})};
      draw().catch(()=>{})`);
    check('A deleted task closes in the other window',run("location.hash===''"),run('location.hash'));
    await go('');
    check('A deleted task never contributes its draft to a new one',
      run(`!$('#text').value && $('#send').disabled && drafts['${taskId}']==='unsent'`),form());
  }
  {
    const { run, transport, calls } = page();
    let rows = {theme:'dark',lang:'ko',side:'off'}, down = false;
    transport.reply = async (url, body) => { if (down) throw Error('down'); if (body?.set) { Object.assign(rows, body.set); return {done:true}; } return {saved:rows}; };
    run("memory.set('key','k'); memory.set('draft-','typed here'); memory.set('theme','light')");
    await run('recall()');
    check('What this window changed last wins, the rest comes from the hub',run("[memory.get('theme'),lang,memory.get('side'),memory.get('draft-')].join()")==='light,ko,off,typed here',run("lang"));
    await run('sendSaved()');
    check('The hub gets it, but never the key of a run',rows.theme==='light' && rows['draft-']==='typed here' && !('key' in rows) && run('unsent().length')===0,rows);
    down = true; run("memory.set('zone','UTC')"); await run('sendSaved()');
    check('What could not be saved is sent later',run('unsent().join()')==='zone',run('unsent()'));
    down = false; await run('sendSaved()'); delete rows['draft-'];
    await run('recall()');
    check('What the hub no longer has is gone here too',rows.zone==='UTC' && run("memory.get('draft-')")===null,rows);
    const before = calls.length; run("memory.set('zone','UTC')"); await run('sendSaved()');
    check('Nothing is sent when nothing changed',calls.length===before,calls.length-before);
  }
  {
    const { run, go, transport } = page();
    let status = 'done';
    transport.reply = async () => ({id:taskId,title:'Press',status,updated:10,setup:{...setup,mode:'solo',members:['a']},messages:[]});
    await go(taskId);
    run("var free; hold=new Promise(done=>{free=done})");
    status = 'stopped';
    const drawing = run('draw()');
    for (let i = 0; i < 20; i++) await null;
    const during = run('open.status');
    run('free()'); await drawing;
    check('The page is not redrawn while a button is held down',during==='done' && run('open.status')==='stopped',[during,run('open.status')]);
  }
  {
    const { run, form, go, transport } = page();
    let who = 'a', edit = true;
    transport.reply = async () => ({id:taskId,title:'Access',status:'done',updated:10,setup:{...setup,mode:'solo',members:[who],folder:'project',edit},messages:[]});
    await go(taskId);
    run("memory.set('access-'+open.id,'1')");
    [who, edit] = [run("state.members.find(m=>!m.can_edit)?.id") || 'none', false];
    await go(taskId);
    check('A message to someone who only reads keeps the choice for the conversation',form().allow && run("memory.get('access-'+open.id)")==='1',[who,form().allow]);
  }
  {
    const { run, form, go, transport, calls } = page();
    let edit = true;
    transport.reply = async () => ({id:taskId,title:'Access',status:'done',updated:10,setup:{...setup,mode:'solo',members:['a'],folder:'project',edit},messages:[]});
    await go(taskId);
    run("confirmed.set(open.id,'skip'); $('#text').value='next'");
    edit = false;
    await go(taskId);
    check('A second window notices read-only and forgets old approval',!form().edit && run('!confirmed.has(open.id)'),form());
    await run("$('#access').onchange({target:{value:'1'}}); sendNow()");
    check('An edit request includes the access this window saw',calls.at(-1).body?.base_edit===false,calls.at(-1).body);
  }
  {
    const { run, form, go, transport, calls, select } = page();
    run("$('#folder').oninput({target:{value:'project'}}); $('#access').onchange({target:{value:'1'}})");
    await run('sendNow()');
    transport.reply = async () => ({id:taskId, title:'Example', status:'done', updated:10, setup, messages:[]});
    await go(taskId);
    await go('');
    check('Fresh composer defaults to read-only', !form().edit, form());
    await go(taskId);
    run("state.members[0].connected=false; refresh(); $('#text').value='a follow-up'; $('#text').oninput({target:$('#text')})");
    const before = calls.length;
    if (!select('#send').disabled) await run('sendNow()');
    const body = calls.length > before ? calls.at(-1).body : null;
    check('Disconnect does not transfer edit access', !body?.edit || body.members[0] === 'a', body);
  }
  {
    const { run, transport, select } = page();
    let resolve;
    transport.reply = () => new Promise(r => { resolve = r; });
    const sending = run('sendNow()');
    await new Promise(r => setImmediate(r)); // The request is on its way.
    run("$('#text').value='new draft'; $('#text').oninput({target:$('#text')})");
    resolve({id:taskId});
    await sending;
    check('Typing during send preserves the new draft',
      select('#text').value === 'new draft' || run("drafts['']") === 'new draft',
      { current: select('#text').value, draft: run("drafts['']") ?? null });
  }
  {
    const { run, transport, select, go } = page();
    let resolve;
    transport.reply = async url => {
      if (url === '/api/quota/refresh') return new Promise(r => { resolve = r; });
      if (url.startsWith('/api/quota')) return { members: [] };
      if (url === '/api/tasks/' + taskId) return {id:taskId, title:'Example', status:'done',
        updated:10, setup, messages:[{id:1, turn:1, who:'user', role:'task', status:'done', text:'Example task'}]};
      throw Error('Unexpected call ' + url);
    };
    await go('usage');
    const button = select('#view').firstElementChild.children[0].children[2];
    const pending = button.onclick({currentTarget:button});
    await go(taskId);
    const before = select('#view').textContent;
    resolve([]);
    await pending;
    await run('draw()');
    const after = select('#view').textContent;
    check('Late usage result keeps the task on screen', after === before, {before, after, active:run('key()')});
  }
  {
    const { run } = page();
    let error;
    try { run("state.members[0].name='   '; refresh()"); } catch (e) { error = e.message; }
    check('Blank display name renders safely', !error, error ?? 'ok');
    const tree = run("markdown('Ordinary <b>sample</b> **bold**')");
    const children = tree.firstElementChild.children.map(x => x.tag || x);
    check('Simple HTML-looking sample stays text', children[0] === 'Ordinary <b>sample</b> ', children);
  }
  {
    const { run, form, restore, calls, select } = page();
    restore({ id: taskId, status: 'done', setup });
    run("put(0,'b')");
    check('The choice stays when someone else does the work', form().edit && form().members[0] === 'b', form());
    run("$('#access').onchange({target:{value:''}}); put(0,'a'); put(0,'b')");
    check('Read-only stays as well', !form().edit, form());
    run("$('#access').onchange({target:{value:'1'}})");
    check('It can be allowed', form().edit, form());
    run('drawDock()');
    check('The permission is short and its scope is in the tooltip', select('#access').children.map(o=>o.textContent).join()===run('[T.readOnly,T.allowEdit].join()') && select('#access').title===run('T.canEdit') && select('#folderButton').lastElementChild.textContent.endsWith(run('T.allowEdit')), select('#access').title);
    run("state.members[1].connected=false; refresh(); $('#text').value='x'; canSend()");
    check('Someone who dropped out blocks sending', select('#send').disabled && select('#note').textContent.includes('B') && form().members[0] === 'b', select('#note').textContent);
    run("put(0,'a'); $('#text').value='x'; canSend()");
    check('Picking someone else allows it again', !select('#send').disabled && form().edit, form());
    run("state.members[0].can_edit=false; refresh()");
    check('Someone who did not pass the file test only reads', !form().edit && form().allow, form());
    run("state.members[0].can_edit=true; $('#access').onchange({target:{value:'1'}})");
    await run('sendNow()');
    check('Allowed work is sent', calls.at(-1).body.edit === true && calls.at(-1).body.members[0] === 'a', calls.at(-1).body);
  }
}

async function second() {
  {
    const { run, form, select } = page();
    run("state.members.forEach((m, i) => { m.connected = i < 1; }); setMode('review')");
    const before = form().members.length;
    run("state.members[1].connected = true; refresh(); $('#text').value='x'; canSend()");
    check('A new form takes someone who connected later', before === 1 && form().members.length === 2 && !select('#send').disabled, form().members);
  }
  {
    const { run, restore, calls } = page();
    run("state.members[0].models = ['m1', 'm3']");
    restore({ id: taskId, status: 'done', setup: { ...setup, models: { a: 'gone' } } });
    run("$('#text').value='x'");
    await run('sendNow()');
    check('A removed model is not sent', !calls.at(-1).body.models.a, calls.at(-1).body.models);
  }
  {
    const { run } = page(); // This page has no localStorage at all.
    run("memory.set('key', 'k')");
    check('The key survives without storage', run("memory.get('key')") === 'k', 'ok');
  }
}

// Models, workflows, parallel work and the round limit
async function newer() {
  const lists = { choices: [{ id: '', name: '', efforts: ['low', 'high'] }, { id: 'big', name: 'Big', efforts: ['high'] }], default: ['big', 'high'], listed: [] };
  {
    const { run, calls } = page();
    run(`state.members[0].choice = ${JSON.stringify(lists)}; refresh()`);
    await run('sendNow()');
    check('The default model and effort are sent', calls.at(-1).body.models.a === 'big' && calls.at(-1).body.efforts.a === 'high', calls.at(-1).body);
    run("$('#text').value='x'; form().models.a = ''; form().efforts.a = 'low'; refresh()");
    await run('sendNow()');
    check('A choice for one task wins', calls.at(-1).body.models.a === '' && calls.at(-1).body.efforts.a === 'low', calls.at(-1).body);
    run("$('#text').value='x'; form().models.a = 'big'; form().efforts.a = 'low'; refresh()");
    await run('sendNow()');
    check('An effort the model lacks is not sent', calls.at(-1).body.efforts.a === '', calls.at(-1).body.efforts);
  }
  {
    const { run, calls } = page();
    run(`state.members[0].choice = ${JSON.stringify(lists)}`);
    await run("modelCard(state.members[0]); modelMenus('a', ['big', ''], (model, effort) => 0); [...function* find(n) { if (n?.id === 'usual-effort-a') yield n; for (const c of n?.children || []) yield* find(c); }(modelCard(state.members[0]))][0].onchange({ target: { value: 'high' } })");
    const sent = calls.find(c => c.url?.includes('models/choose'))?.body;
    check('A new default effort is saved with its model', sent?.model === 'big' && sent?.effort === 'high', sent || calls.at(-1));
  }
  {
    const { run, calls, form, select } = page();
    run("setMode('review'); refresh()");
    check('Step by step starts with five rounds', select('#count').textContent.includes('22'), select('#count').textContent);
    await run('sendNow()');
    check('Step by step is sent', calls.at(-1).body.milestones === true && calls.at(-1).body.rounds === 5, calls.at(-1).body);
    run("setMode('parallel'); form().folder = 'project'; $('#access').onchange({target:{value:'1'}})");
    check('An API can’t change files in parallel work', !form().edit && form().members.length === 3, form());
    run("choose('c'); $('#access').onchange({target:{value:'1'}})");
    check('Parallel work with files is allowed for workers who passed', form().edit && form().members.join() === 'a,b', form());
    run("choose('c')");
    check('A new worker has to be allowed again', !form().edit, form());
  }
  {
    const { run, calls, select, form } = page();
    run("setMode('custom'); $('#text').value = 'x'; refresh(); canSend()");
    check('An example workflow starts read-only', form().steps.length === 3 && !form().steps.some(s => s.edit) && !select('#send').disabled, form().steps);
    run("form().steps[1].edit = true; refresh()");
    check('A workflow that changes files needs a folder', select('#send').disabled, select('#note').textContent);
    const folder = name => run(`$('#folder').oninput({target:{value:'${name}'}}); $('#folder').onchange()`);
    folder('project');
    check('The page says who may change files', form().steps[1].edit && select('#note').textContent.includes('A may change files'), select('#note').textContent);
    await run('sendNow()');
    const { steps, members } = calls.at(-1).body;
    check('A workflow is sent with its steps', steps.length === 3 && steps[1].edit && steps[0].task && members.length > 0, calls.at(-1).body);
    run("setMode('custom'); form().steps[1].edit = true");
    folder('one');
    folder('two');
    check('Another folder has to be allowed again', !form().steps.some(s => s.edit), form().steps);
  }
  {
    const { run, select, restore, calls } = page();
    restore({ id: taskId, status: 'done', setup });
    run("$('#text').value='for the old task'; canSend()");
    const before = select('#send').disabled;
    run("location.hash = '#aaaaaaaaaaaa'");
    await run('submit()');
    run('canSend()');
    check('Nothing is sent while another task opens', !before && select('#send').disabled && !calls.length, calls);
  }
  {
    const { run, transport, calls } = page();
    const v = (who, more) => ({ who, kind: 'added', diff: '@@ -0,0 +1 @@\n+x', failed: false, ...more }), file = (name, more, ...versions) => ({ name, used: null, collide: false, unseen: false, versions, ...more });
    const pack = approved => ({ id: 3, folder: 'p', approved, left: [], files: [file('constructor', {}, v('a')), file('ok.txt', {}, v('a')), file('half.txt', {}, v('a', { failed: true })), file('long.txt', { unseen: true }, v('a'))] });
    transport.reply = async () => pack(true);
    // One click takes the whole round, says what is odd about it, and asks once.
    let asked = ''; run('var yes = false; confirm = text => { said = text; return yes; }; var said');
    const t = `{id:'${taskId}',status:'needs_you',messages:[{turn:1}],changes:{turn:1,files:4,used:0,rejected:0,waiting:4}}`, uses = () => calls.filter(c => c.url.endsWith('/use'));
    await run(`approveAll(${t})`); asked = run('said');
    check('Approving everything names the files and asks first', !uses().length && ['constructor', 'ok.txt', 'half.txt', run('T.unfinished'), run('T.unseen'), 'p'].every(x => asked.includes(x)), asked);
    await run(`yes = true; approveAll(${t})`);
    check('Approving everything takes every file of the round', Object.keys(uses()[0].body.picks).join() === 'constructor,ok.txt,half.txt,long.txt' && uses()[0].body.id === 3, uses());
    const card = run(`changesCard(${t})`).textContent;
    check('The card has both ways and no button that ends the task without the files', card.indexOf(run('T.changesOpen')) >= 0 && card.indexOf(run('T.approveAll')) > card.indexOf(run('T.changesOpen')) && run('T.filesDone') === undefined, card);
    check('A changed line that looks like a header is shown', run("diffView('@@ -1 +1 @@\\n--- old\\n+++ new\\n\\\\ Line endings').children.length") === 4 , run("diffView('@@ -1 +1 @@\\n--- old\\n+++ new').textContent"));
  }
  {
    const { run } = page();
    check('Dates and lengths', run("T.dur(2, 5, 0)") === '2 d 5 h' && run('dur(5400)') === '1 h 30 min', run('dur(5400)'));
    check('Two days back is a valid range', run("range = {kind:'days', days:2}; (([a, b]) => Math.round((b - a) * 1000))(span())") === 172801000, 'ok');
  }
}

async function daily() {
  {
    const {run, restore, calls} = page();
    restore({id:taskId, status:'running', setup:{...setup,mode:'review',members:['a','b'],edit:false},
      messages:[{turn:3}], pending:[{id:5,who:'b',body:[{permission:'edit',scope:'once'}]}]});
    await run("tick=async()=>{}; $('#access').onchange({target:{value:'1'}})");
    check('Changing the doer’s access never approves a reviewer’s request',
      calls.length===1 && calls[0].url.endsWith('/access') && calls[0].body.turn===3,calls);
  }
  const {run, form, select, calls, restore} = page();
  const checkCode=(name,expr)=>check(name,!!run(expr),expr);
  checkCode('Hovering over a token count shows input, cache and output', `(()=>{
    const rows=(...r)=>tokenRows(r).map(x=>x[1]).join('|'), codex={input_tokens:44543,cached_input_tokens:33559,output_tokens:147,total_tokens:44690};
    return rows(codex)==='44,543|33,559 (75%)|147' &&
      rows({input_tokens:4,cache_creation_input_tokens:14877,cache_read_input_tokens:44839,output_tokens:672,total_tokens:60392})==='59,720|44,839 (75%)|672' &&
      rows({input_tokens:200,cache_read_tokens:600,output_tokens:20,total_tokens:820})==='800|600 (75%)|20' &&
      rows({prompt_tokens:90,completion_tokens:10,total_tokens:100,prompt_cache_hit_tokens:0})==='90|0 (0%)|10' &&
      rows(codex,{input_tokens:7,output_tokens:3,total_tokens:10})==='44,550|150' && // One didn't report its cache.
      rows({reported_tokens:5})==='' && rows({})==='' && rows()==='';
  })()`);
  checkCode('A missing invocation leaves a lower bound on the message and turn', `(()=>{
    const saved=open, row={id:1,who:'a',started:1,ended:2,status:'done'};
    try {
      open={stats:{1:{tokens:{reported_tokens:100}},2:{tokens:{total_tokens:20}}}};
      return metrics(row).textContent.includes('≥100 tokens') &&
        turnStats(open,[row,{...row,id:2}]).textContent.includes('≥120 tokens') &&
        turnStats(open,[{...row,id:2}]).textContent.endsWith(' · 20 tokens') &&
        turnStats(open,[{...row,id:3}]).textContent.endsWith(T.noTokens);
    } finally {open=saved}
  })()`);
  run("var q={id:20,body:[{question:'one',options:['a','b']},{question:'two',options:[]}]}, part=(box,i)=>box.children[i].children, box=n=>questionBox({id:'t',status:'running'},n||q)");
  run("var first=box(); part(first,1)[2].children[0].onchange(); part(first,2)[1].value='text'; part(first,2)[1].oninput(); var again=box()");
  checkCode('A3 selection survives refresh',"part(again,1)[2].children[0].checked && !part(again,1)[1].children[0].checked && part(again,2)[1].value==='text'");
  checkCode('A3 answers stay with the right question',"var other=box({...q,id:21}); part(other,2)[1].value==='' && !part(other,1)[2].children[0].checked");
  run("var press=n=>n.children.at(-1).lastElementChild.onclick()");
  await run('press(again)');
  check('A chosen option is sent',calls.at(-1).body.answers.join()==='b,text',calls.at(-1));
  run("var third=box({...q,id:22}); part(third,1)[1].children[0].onchange(); part(third,1)[3].value='my own'; part(third,1)[3].oninput(); part(third,2)[1].value='x'; part(third,2)[1].oninput()");
  checkCode('Typing takes the place of the option',"!part(third,1)[1].children[0].checked");
  await run('press(third)');
  check('My own answer is sent',calls.at(-1).body.answers.join()==='my own,x',calls.at(-1));
  run("var fourth=box({...q,id:23}); part(fourth,1)[3].value='draft'; part(fourth,1)[3].oninput(); part(fourth,1)[1].children[0].onchange(); part(fourth,2)[1].value='x'; part(fourth,2)[1].oninput()");
  await run('press(fourth)');
  check('An option picked later counts and the text stays',calls.at(-1).body.answers.join()==='a,x' && run("part(fourth,1)[3].value==='draft'"),calls.at(-1));
  calls.length=0;
  checkCode('D1 model fallback', "modelName('a','')===T.ownModel && modelName('a','listed')==='listed'");
  checkCode('D2 default folder never grants editing', "memory.set('defaultFolder','demo');blank().folder==='demo' && !blank().edit");
  checkCode('D2 clear default folder', "memory.set('defaultFolder','');!blank().folder");
  checkCode('Changing modes keeps the choice and comparing only reads', "form().allow=true;setMode('review');var a=form().edit;setMode('compare');var b=form().edit;setMode('solo');a&&!b&&form().edit");
  checkCode('Back leads to the conversation shown last', "(()=>{const was=location.hash,last=memory.get('last');memory.set('last','abcdefabcdef');location.hash='#usage';$('#back').onclick();const to=location.hash.replace('#','');memory.set('last',last||'');location.hash=was;return to==='abcdefabcdef';})()");
  checkCode('A new conversation starts read-only', "form().allow=true;refresh();delete forms[''];refresh();!form().edit");
  checkCode('C2 ordinary drafts', "safeDraft('a draft') && !safeDraft('password: test') && !safeDraft('sk-abcdefghijklmnopqrstuv')");
  checkCode('Paths, commits and ids stay in a draft', "safeDraft('check src/components/conversation/MessageList.tsx') && safeDraft('see 3f42ae30a1b2c3d4e5f60718293a4b5c6d7e8f90') && safeDraft('id 123e4567-e89b-12d3-a456-426614174000') && !safeDraft('use aB3dE5fG7hI9jK1lM3nO5pQ7rS9tU1vW3xY5z')");
  checkCode('A verdict without more words shows no code word', "(()=>{const old=open;open={files:[]};const said=message({id:1,who:'a',role:'review',status:'done',text:'APPROVED',info:{}}).textContent;open=old;return !said.includes('APPROVED')})()");
  checkCode('A missing effort level is named', "(()=>{const old=lang;lang='zh';const said=say('Codex has no model called gpt-5 with the effort high');lang=old;return said==='Codex 的型号 gpt-5 没有 high 这个强度'})()");
  checkCode('Enter that confirms a word of an input method sends nothing', "(()=>{let sent=true;$('#text').onkeydown({key:'Enter',keyCode:229,isComposing:false,preventDefault(){sent=false}});return sent})()");
  checkCode('C4 Markdown', "markdown('|a|b|\\n|---|---|\\n|1|2|\\n> q\\n---\\n- [x] item').children.map(x=>x.tag).join()==='div,blockquote,hr,ul'");
  run("var tree=n=>typeof n==='string'?n:n.tag+(n.children.length?'('+n.children.filter(x=>x!=='').map(tree).join(' ')+')':n.textContent?':'+n.textContent:'')");
  const shape=text=>run('tree(markdown('+JSON.stringify(text)+'))').replace(/\s+/g,' ');
  check('A list inside a list keeps the numbers of the outer one',shape('1. a\n   - b\n   - c\n\n2. d')==='div(ol(li(a ul(li(b) li(c))) li(d)))',shape('1. a\n   - b\n   - c\n\n2. d'));
  check('A list goes back out by more than one level',shape('- a\n  - b\n    - c\n- d\n1. e')==='div(ul(li(a ul(li(b ul(li(c))))) li(d)) ol(li(e)))',shape('- a\n  - b\n    - c\n- d\n1. e'));
  check('A numbered list goes on after a code block',run("markdown('1. a\\n   ```\\n   x\\n   ```\\n2. b').children.map(n=>n.tag+(n.attributes?.start||'')).join()")==='ol,pre,ol2',shape('1. a\n   ```\n   x\n   ```\n2. b'));
  check('Emphasis is no multiplication',shape('2*3*4 and *this*')==='div(p(2*3*4 and em(this)))',shape('2*3*4 and *this*'));
  const link=text=>run("(()=>{const out=[];const go=n=>{if(typeof n==='string')return;if(n.tag==='a')out.push(n.attributes.href);n.children.forEach(go)};go(markdown("+JSON.stringify(text)+"));return out.join(' ')})()");
  check('Only web links become links',link('[a](https://e.com/x_(1)) https://e.com/y. (https://e.com/z)')==='https://e.com/x_(1) https://e.com/y https://e.com/z' && link('[a](javascript:alert(1)) [b](file:///c:/x) data:text/html,x `https://e.com` [c](/api/tasks)')==='',link('[a](https://e.com/x_(1)) https://e.com/y. (https://e.com/z)'));
  const began=Date.now(); for(const odd of ['[','*a ','`a','[a](https://e.com/(','- '])run('inline('+JSON.stringify(odd.repeat(20000))+')');
  check('Odd answers do not freeze the page',Date.now()-began<1500,Date.now()-began);
  check('A named link shows its site',/bank\.com \(evil\.com\)/.test(run("markdown('[bank.com](https://evil.com/a)').textContent")),run("markdown('[bank.com](https://evil.com/a)').textContent"));
  const parts=run("paragraphs('# T\\n\\nfirst\\n\\n---\\n\\n```\\na\\n\\nb\\n```\\n- x\\n- y')");
  check('Parts keep code whole and headings with their text',parts.length===4 && parts[0]==='# T\n\nfirst' && parts[1]==='```\na\n\nb\n```',parts);
  checkCode('A question counts only while the task runs',"asks({status:'running',pending:[1]}) && asks({status:'running',waiting:1}) && !asks({status:'running',pending:[],waiting:1}) && !asks({status:'done',waiting:1})");
  checkCode('A failed task is not a failed test',"statusName('failed')===T.taskFailed && T.taskFailed!==T.failed && statusName('done')===T.done");
  checkCode('C4 malformed table stays text', "markdown('a|b\\n---|q').children[0].tag==='p'");
  checkCode('A11 export author, role, timestamp and source', "var exported=taskMarkdown({title:'demo',setup:{members:['a']},messages:[{id:1,who:'b',started:10,role:'review',info:{reviewed:[9]},text:'result'}]});exported.includes('B') && exported.includes('review') && exported.includes('1970-01-01') && exported.includes('↩ #9')");
  checkCode('A11 export error without source', "var failedMd=taskMarkdown({title:'demo',setup:{members:['a']},messages:[{id:2,who:'a',role:'answer',started:10,error:'failed call'}]});failedMd.includes('failed call') && !failedMd.includes('↩')");
  checkCode('C5 HTML and SVG download only', "!canPreview({name:'page.html',size:5}) && !canPreview({name:'page.svg',size:5}) && canPreview({name:'log.txt',size:10})");
  checkCode('A9 no queue for dropped member', "relaySteps({setup:{mode:'compare',members:['a','b'],dropped:['b']},messages:[],status:'running'}).length===1");
  checkCode('A7 restored proposal available', "keptAnswers({setup:{members:['a','b']},messages:['a','b','b'].map((who,i)=>({who,role:'answer',status:'done',turn:i}))}).length===2");
  run(`function proposalCard(dropped) {
    const card=el('article'), body=el('div'), meta=el('div');
    card.querySelector=()=>body;
    body.querySelector=()=>meta;
    body.insertBefore=node=>body.append(node);
    replyTools({id:'compare-test',status:'done',setup:{mode:'compare',members:['a','b'],dropped}},
      {who:'a',id:18,role:'answer',status:'done',text:'sample'},card);
    return {card, tools:body.firstElementChild.children, menu:meta.lastElementChild.children};
  }
  var keptCard=proposalCard([]), greyCard=proposalCard(['a']);`);
  checkCode('A7 three proposal controls', "keptCard.tools.map(b=>b.textContent).join() === [T.continueWith,T.dropIt,T.fold].join()");
  checkCode('A7 secondary actions in settings', "keptCard.menu.map(b=>b.textContent).join() === [T.copyAnswer,T.forkHere,T.annotate,T.askAbout,T.inspect,T.saveReply].join()");
  checkCode('A7 restore replaces drop on a grey card', "greyCard.card.classList.contains('dropped') && greyCard.tools[0].disabled && greyCard.tools[1].textContent===T.restoreProposal && !greyCard.tools[1].disabled");
  checkCode('A7 preserve last proposal', "proposalCard(['b']).tools[1].disabled && !keptCard.tools[1].disabled");
  checkCode('B15 cumulative keeps unsampled decline', "chartPoints({points:[[1,7],[3,8]]},true,[{at:3,values:{a:[8,3]}},{at:2,values:{a:[5,-2]}},{at:1,values:{a:[7,null]}}],'a').at(-1)[1]===2");
  checkCode('B16 no interpolation after a gap', "chartPoints({points:[[1,3],null,[2,1]]},true)[1]===null");
  checkCode('B13 empty source list', "tasks=[{id:'x',title:'one'}];importCard('x',()=>{}).children.length===1");
  checkCode('C3 fold control created for long user message', "var card=el('article'), box=el('div');card.querySelector=()=>box;box.insertBefore=x=>box.append(x);replyTools({id:'test',status:'done'},{who:'user',id:42,status:'done',text:'x'.repeat(501)},card);box.children[0].children.length===2");
  checkCode('A long question starts folded', "card.classList.contains('folded') && box.children[0].lastElementChild.textContent===T.unfold");
  await run("box.children[0].lastElementChild.onclick()");
  checkCode('C3 fold preference saved', "!card.classList.contains('folded') && memory.get('fold-test-42')==='0'");
  await run("box.children[0].lastElementChild.onclick()");
  checkCode('C3 folding again is saved', "card.classList.contains('folded') && memory.get('fold-test-42')==='1'");
  checkCode('Forgetting a deleted task removes what the page saved for it', "memory.set('draft-test','x');memory.forget('test');memory.get('fold-test-42')===null && memory.get('draft-test')===null");
  checkCode('C3 no fold for brief user message', "box.replaceChildren();replyTools({id:'test',status:'done'},{who:'user',id:43,status:'done',text:'x'},card);box.children[0].children.length===1");
  checkCode('A brief message with a picture can be folded and starts open', "box.replaceChildren();box.querySelector=s=>s==='.results .picture'?{}:null;replyTools({id:'test',status:'done'},{who:'user',id:44,status:'done',text:'x'},card);box.querySelector=()=>null;!card.classList.contains('folded') && box.children[0].lastElementChild.textContent===T.fold");
  await run("box.children[0].lastElementChild.onclick()");
  checkCode('Folding a brief message with a picture is saved', "card.classList.contains('folded') && memory.get('fold-test-44')==='1'");
  checkCode('C6 explicit system default', "commonTheme()==='light'");
  checkCode('C2 secret replaces the prior draft', "rememberDraft('a','keep');rememberDraft('a','token: test');memory.get('draft-a')===''");
  checkCode('A7 overlap', "similar(grams('same paragraph'),grams('same paragraph!'))&&!similar(grams('different'),grams('text'))");
  checkCode('A7 selection with blank lines', "paragraphs('\\n\\na\\n\\nb').length===2 && !paragraphs('').length");
  checkCode('Image links keep a clickable label', "var imageLabels=new Map();answerText('[View original](C:/generated/demo.png)',[{id:'im',name:'demo.png',image:true}],imageLabels)==='demo.png' && imageLabels.get('im')==='View original'");
  checkCode('C5 unrelated paths stay text', "answerText('[x](file:///else.txt)',[{name:'ok.txt'}]).includes('else.txt')");
  checkCode('A link to a local file shows its name, not the path', "answerText('see [check.py](file:///C:/a/parallel/1/x/check.py#L3), [the test](C:/a/check.py) and [site](https://a.b/c)',[])==='see check.py, the test (check.py) and [site](https://a.b/c)'");
  checkCode('A request for leave has its own buttons', "var asked=leaveBox({id:'t1',status:'running',setup:{mode:'solo',folder:'C:/p'}},{id:5,turn:1,who:'one',body:[{question:'write calc.py',options:[],permission:'edit'}]});var askedText=JSON.stringify((function walk(n){return n.children?[n.textContent,...n.children.map(walk)]:String(n)})(asked));[T.leaveNo,T.allowEdit,T.stopHere,'write calc.py','C:/p'].every(x=>askedText.includes(x))");
  run("var words=n=>JSON.stringify((function walk(n){return n&&n.children?[n.textContent,...n.children.map(walk)]:String(n)})(n)), web={id:6,turn:1,who:'one',body:[{question:'read my orders',options:[],asks:'browser'}]}");
  checkCode('A request for the browser has its own buttons', "var webText=words(questionBox({id:'t1',status:'running',setup:{mode:'solo',folder:'C:/p'}},web));[T.browserYes,T.browserNo,T.browserWhat,'read my orders'].every(x=>webText.includes(x)) && ![T.allowEdit,T.leaveNo,'C:/p'].some(x=>webText.includes(x)) && !wantsLeave(web)");
  checkCode('A settled browser request says what was decided', "answerOf({...web,reply:['x'],body:[{...web.body[0],allowed:true}]})===T.leaveGiven && answerOf({...web,reply:['x'],body:[{...web.body[0],allowed:false}]})===T.browserKept && words(askedLine({...web,reply:['x'],body:[{...web.body[0],allowed:false,note:'later'}]})).includes(T.browserAsked)");
  checkCode('A sign-in names the site', "words(questionBox({id:'t1',status:'running',setup:{mode:'solo'}},{id:7,turn:1,who:'one',body:[{question:'x',options:[],login:'shop.example'}]})).includes(T.browserLogin('shop.example'))");
  checkCode('The browser is offered only when it is on and can work', "var keep=[state.browser,state.members];state.browser={on:true,missing:[],modes:['solo','discuss']};state.members=[{id:'yes',name:'Y',browser:true},{id:'no',name:'N'}];var offers=[browsable({mode:'solo',members:['yes']}),browsable({mode:'solo',members:['no']}),browsable({mode:'compare',members:['yes']}),browsable({mode:'discuss',members:['yes','no'],anonymous:true}),browsable({mode:'discuss',members:['no','yes']})].join();state.browser.on=false;offers+=browsable({mode:'solo',members:['yes']});state.browser=undefined;offers+=browsable({mode:'solo',members:['yes']});[state.browser,state.members]=keep;offers==='true,false,false,false,truefalsefalse'");
  checkCode('The browser words exist in every language', "Object.keys(TEXT.en).filter(k=>k.startsWith('browser')).length>=20 && ['zh','ko','ja'].every(l=>Object.keys(TEXT.en).filter(k=>k.startsWith('browser')).every(k=>TEXT[l][k] && String(TEXT[l][k])!==String(TEXT.en[k]) || k==='browserParts'))");
  checkCode('Common time zones come first and typing finds the rest', "var zonesNow=findZones('');zonesNow.slice(0,6).join()==='America/New_York,America/Los_Angeles,Asia/Shanghai,Asia/Tokyo,Asia/Seoul,UTC' && zonesNow.length>300 && findZones('lond')[0]==='Europe/London' && findZones('beij')[0]==='Asia/Shanghai' && findZones('\u7ebd\u7ea6')[0]==='America/New_York' && findZones('new_y')[0]==='America/New_York' && findZones('zzzz').length===0");
  checkCode('A settled question shows what was asked and said', "var line=askedLine({id:9,who:'a',message:1,body:[{question:'Which color?',options:['red','blue']}],reply:['red']}), flat=JSON.stringify((function walk(n){return n.children?[n.textContent,...n.children.map(walk)]:String(n)})(line)); flat.includes('Which color?') && flat.includes('red') && flat.includes(T.unfold) && !flat.includes(T.youSaid)");
  run("setMode('custom')"); run("setMode('solo')"); run("tick=async()=>{}"); await run("setLang('ko')");
  checkCode('Untouched example steps follow the language', "setMode('custom');form().steps[0].task===TEXT.ko.samples[0][1][0]");
  run("form().steps[0].task='my own'"); await run("setLang('en')");
  checkCode('My own steps stay as they are', "form().steps[0].task==='my own'"); run("setMode('solo');delete modeChoices[key()]");
  checkCode('The card says what the button allows', "var cards=['task','team','copy','check','once'].map(scope=>{const n=leaveBox({id:'t',status:'running',setup:{mode:'compare',folder:'demo'}},{id:1,who:'a',body:[{question:'x',options:[],permission:'edit',scope}]});return n.children[2].textContent});new Set(cards).size===5 && cards.every(x=>x.includes('demo')) && cards[2]===T.leaveCopy('demo') && leaveScope({setup:{mode:'parallel'}},{body:[{}]})==='team'");
  checkCode('Several questions share one stop button', "var many=questions({id:'t',setup:{members:['b','a']},status:'running',messages:[{turn:1}],pending:[{id:1,turn:1,who:'a',body:[{question:'x',options:[]}]},{id:2,turn:1,who:'b',body:[{question:'y',options:[]}]}]}), manyText=JSON.stringify((function walk(n){return n.children?[n.textContent,...n.children.map(walk)]:String(n)})(many[0])); many.length===1 && manyText.includes(T.manyAsk(2)) && manyText.indexOf(JSON.stringify('y'))<manyText.indexOf(JSON.stringify('x')) && manyText.split(JSON.stringify(T.stopHere)).length===manyText.split(JSON.stringify(T.manyAsk(2))).length");
  checkCode('A2 filename in link', "answerText('![x](file:///my%20image.png)',[{name:'my image.png'}])==='my image.png'");
  checkCode('B15 cumulative, excluding deposits', "chartPoints({points:[[1,9],[2,7],[3,10],[4,6]]},true).at(-1)[1]===6");
  checkCode('B15 gaps remain gaps', "chartPoints({points:[[1,9],null,[3,6]]},false)[1]===null");
  checkCode('B6 durations', "elapsed(125)==='02:05' && elapsed(-1)==='00:00'");
  checkCode('C6 follow system', "memory.set('theme','dark');followTheme().children[0].onchange({target:{checked:true}});memory.get('theme')==='' && commonTheme()==='light'");
  run("setMode('solo');mention('question@b')");
  check('C1 emails are ignored',select('#mentions').children.length===0,'no choices');
  run("mention('@B')");
  await run("$('#mentions').firstElementChild.onclick()");
  check('C1 picks member',form().members[0]==='b',form().members);
  run("setMode('compare');$('#text').value='test';confirmation=async()=>false");
  await run("sendNow()");
  check('B10 canceled',!calls.length,calls);
  run("var asked=0;confirmation=async()=>{asked++;return 'yes'}");
  await run("authorize(form(),{members:['a','b'],models:{},efforts:{}},[],'example')");
  await run("authorize(form(),{members:['a','b'],models:{},efforts:{}},[],'example')");
  checkCode('B10 same operation confirmed once','asked===1');
  checkCode('B11 retry id', "receipt('api',{text:'same'})===receipt('api',{text:'same'}) && receipt('api',{text:'other'})!==receipt('api',{text:'same'})");
  checkCode('B13 excludes current task',"tasks=[{id:'x',title:'one'},{id:'y',title:'two'}];importCard('x',()=>{}).children.length===2");
  checkCode('C3 long messages default to expanded',"!memory.get('fold-test')");
  check('Closing the window quits, so there is no quit button', !read('web/index.html').includes('id="quit"'), 'index.html');
  checkCode('A verdict is shown as a label', "var v=verdict({role:'review',status:'done',text:'**CHANGES** LAST: fix a'}); v.label===T.verdicts.changes && v.rest==='fix a'");
  checkCode('The first point of a review keeps its bullet', "verdict({role:'review',status:'done',text:'CHANGES\\n\\n- one\\n- two'}).rest==='- one\\n- two'");
  checkCode('A mixed verdict is no approval', "verdict({role:'review',status:'done',text:'APPROVED\\nCHANGES a'}).label===T.verdicts.changes");
  for(const [text,step,want] of [['APPROVED? No, fix it',0,'changes'],['APPROVED, wait, CHANGES needed',0,'changes'],['APPROVED. No CHANGES needed',0,'passed'],['COMPLETE',0,'changes'],
    ['APPROVED',2,'stepPassed'],['CONTINUE. Not COMPLETE yet',2,'stepPassed'],['COMPLETE',2,'passed']])
    checkCode('The label agrees with the hub: '+text+' '+step,"verdict({role:'review',status:'done',info:{step:"+step+"},text:"+JSON.stringify(text)+"}).label===T.verdicts."+want);
  checkCode('Deep lists cannot break the page',"!!markdown(Array.from({length:3000},(_,i)=>' '.repeat(i*2)+'- x').join('\\n'))");
  checkCode('An answer keeps its first word', "verdict({role:'answer',status:'done',text:'APPROVED by all'})===null");
  checkCode('Nothing to decide without an open review', "decision({status:'needs_you',messages:[]})===null && decision({status:'done',outcome:'changes',messages:[]})===null");
  await lowUsage();
  checkCode('A9 relay queues future steps', "relaySteps({setup:{mode:'discuss',members:['a','b'],rounds:1},status:'running',messages:[{turn:1,who:'user'}]}).every(x=>x.state==='wait')");
  checkCode('D6 daily totals together', "(()=>{const bars=dayBars([4,8].map((n,i)=>({unit:'%',row:{kind:'percent',days:{'2024-01-02':n}},label:'ab'[i]})),{},840).area.children.filter(n=>n.tag==='rect');return bars.length===2 && Math.abs(bars[1].attributes.height/bars[0].attributes.height-2)<.01 && bars[1].textContent.includes('8%');})()");
  checkCode('Balances have a row of their own, also for a member with both', "(()=>{const plan={kind:'percent',name:'7 days',length:7*DAY,value:9,period:91,at:1},cash={kind:'amount',name:'Credit',value:9,unit:'CNY',at:1,net:null},rows=cardRows({live:true,last:1,now:1,members:[{id:'a',rows:[cash]},{id:'b',rows:[plan,cash]},{id:'c',rows:[]}]}).map(r=>r.children.map(c=>!!c.wallet));return JSON.stringify(rows)==='[[false,false],[true,true]]';})()");
  checkCode('D6 no daily data', "dayBars([],{},840)===null");
  checkCode('A balance never says it will last, a limit does', "(()=>{const amount=[{kind:'amount',name:'Credit',value:9,unit:'CNY',mood:'fine'}],text=n=>n?n.textContent:'';return text(walletMood('fine',amount))===T.hasBalance && text(walletMood('danger',amount)).includes(T.moods.danger) && text(badge('fine')).includes(T.moods.fine);})()");
  checkCode('D6 readings without use are a zero', "(()=>{const plot={},made=dayBars([{unit:'%',row:{kind:'percent',days:{}},label:'a',points:[[1704200000,80],[1704210000,80]]}],{since:1704190000,until:1704220000},840,plot);return !!made && plot.find(400).rows[0][1]==='—' && !made.area.children.some(n=>n.tag==='rect');})()");
  checkCode('D6 every calendar day has its place', "(()=>{const a=new Date(2026,9,31).getTime()/1000,b=new Date(2026,10,2,9).getTime()/1000,plot={};dayBars([{unit:'%',row:{kind:'percent',days:{'2026-10-31':5}},label:'a'}],{since:a,until:b},840,plot);return ['2026-10-31','2026-11-01','2026-11-02'].every(d=>plot.place(0,d)!==null) && plot.place(0,'2026-11-03')===null;})()");
  checkCode('D6 bars stay in their day', "(()=>{const days=Object.fromEntries(Array.from({length:365},(_,i)=>[new Date(Date.UTC(2025,0,1+i)).toISOString().slice(0,10),5])),series=[1,2,3,4].map(n=>({unit:'%',row:{kind:'percent',days},label:'x'+n})),bars=dayBars(series,{},700).area.children.filter(n=>n.tag==='rect').map(n=>[+n.attributes.x,+n.attributes.width]).sort((x,y)=>x[0]-y[0]);return bars.length===1460 && bars.every((b,i)=>!i||bars[i-1][0]+bars[i-1][1]<=b[0]+.03);})()");
  checkCode('Another plan is no deposit', "(()=>{const make=events=>{const points=[[100,5],null,[200,50]],s={member:{id:'a'},row:{kind:'amount',name:'Credit',unit:'USD'},id:'a/Credit',label:'a',unit:'USD',points,parts:pieces(points)};return trendLines([s],{since:0,until:300,events},840,{}).area.children.filter(n=>n.attributes?.class==='added').length;};return make([])===1 && make([{member:'a',at:200,reason:'plan'}])===0;})()");
  checkCode('The hour that comes twice can be told apart', "(()=>{const old=memory.get('zone');memory.set('zone','America/New_York');const t=Date.UTC(2026,10,1,5,30)/1000,a=stampText(t),b=stampText(t+3600),c=stampText(t+86400);memory.set('zone',old||'');return a!==b && a.includes('GMT') && !c.includes('GMT');})()");
  checkCode('The export has the browser decision in words', "(()=>{const md=taskMarkdown({title:'d',setup:{members:['a']},messages:[{id:1,who:'a',started:10,role:'answer',text:'x'}],asked:[{message:1,body:[{question:'q',asks:'browser',allowed:true,note:'be quick'}],reply:['Yes. You may now use the shared browser for this step. The user added: be quick']}]});return !md.includes('You may now') && md.includes('be quick');})()");
  checkCode('B17 gaps are shaded, resets are lines', "(()=>{const row={kind:'percent',length:7*DAY,name:'7 days'},points=[[100,90],[200,80],null,[400,70],[500,60]],s={member:{id:'a'},row,id:'a/7 days',label:'a',unit:'%',points,parts:pieces(points)};const kids=trendLines([s],{since:0,until:500,events:[{member:'a',name:'7 days',at:400,reason:'reset'},{member:'b',at:300,reason:'reset'}]},840,{}).area.children;return kids.filter(n=>n.attributes?.class==='closed').length===1 && kids.filter(n=>n.attributes?.class==='event').length===1;})()");
  checkCode('B17 no value inside a gap', "readAt(pieces([[1,9],[2,8],null,[5,7]]),3)===null && readAt(pieces([[1,9],[3,8]]),2)[1]===9");
  checkCode('B17 table columns follow the period', "(()=>{const q=[{id:'a',rows:[{name:'5 hours',kind:'percent',length:18000},{name:'7 days',kind:'percent',length:7*DAY},{name:'Credit',kind:'amount'}]}],rows=[{values:{'a/5 hours':[1,0],'a/7 days':[2,0],'a/Credit':[3,0]}}],old=quotaFilter;quotaFilter=7*DAY;const names=tableColumns(q,rows).map(c=>c.id).join();quotaFilter=0;const every=tableColumns(q,rows).length;quotaFilter=old;return names==='a/7 days,a/Credit' && every===3;})()");
  checkCode('B16 no data', "trackTable([],[]).textContent===T.noReadings");
}
async function lowUsage() {
  const {run,transport,calls,form}=page(), soon=new Date(Date.now()+3600e3).toISOString(), past=new Date(Date.now()-3600e3).toISOString();
  const left=(name,value,resets_at=soon)=>({name,kind:'percent',value,resets_at,at:1,mood:'watch'});
  let data={settings:{quota_low:20},members:[
    {id:'a',state:'ready',rows:[left('5 hours',9),left('7 days',60),left('30 days',3,past)]},
    {id:'b',state:'ready',rows:[left('Gemini: 5 hours',5),left('Claude & GPT: 5 hours',0)]},
    {id:'c',state:'ready',moods:{amount:'empty'},rows:[{name:'Balance (USD)',kind:'amount',value:0,at:1}]}]};
  transport.reply=async url=>url.endsWith('/quota')?data:{id:taskId};
  run("var shownRows=[],answer='yes';confirmation=async(a,rows)=>{shownRows.push(rows);return answer}");
  const send=async(models='{}')=>{ run('shownRows=[]'); await run("authorize(form(),{members:form().members,models:"+models+",efforts:{}},[],'example')"); return run("shownRows.map(r=>r.map(x=>x.textContent??x).join('|')).join('#')"); };
  run("setMode('solo');put(0,'a')");
  check('Without usage readings nothing is asked',await send()==='' && !calls.some(c=>c.url.endsWith('/quota')),calls);
  run("state.members.forEach(m=>m.quota='ready')");
  let text=await send();
  check('Low usage is said before sending, limits that began again are not',/5 hours.*9%/.test(text) && !/7 days|30 days/.test(text),text);
  check('The same reminder comes once per task',await send()==='','silent');
  calls.length=0; run("warned.clear();shownRows=[];answer=false;$('#text').value='x'"); await run('sendNow()');
  check('A task for one assistant gets the reminder too',run('shownRows.length')===1 && !calls.some(c=>c.url.endsWith('/tasks')),calls);
  run("answer=false;put(0,'c')");
  check('An empty balance is said',/Balance/.test(await send()) && /Balance/.test(await send()),'again after cancelling');
  run("answer='yes';location.hash='';put(0,'a')"); await run('sendNow()');
  check('A new task remembers the reminder it was sent with',run("warned.get('"+taskId+"')?.size===1 && !warned.has('')"),run('[...warned.keys()]'));
  run("open=null;location.hash='';put(0,'b')");
  text=await send("{b:'Gemini 3 Pro'}");
  check('Only the limit of the chosen model counts',/Gemini · 5 hours.*5%/.test(text) && !/GPT/.test(text),text);
  text=await send("{b:'Claude Opus'}");
  check('A used up limit is named',/Claude & GPT · 5 hours.*used up/.test(text) && !/Gemini/.test(text),text);
  run("warned.clear();shownRows=[]");
  await run("authorize(form(),{steps:[{who:'b',model:'Gemini 3 Pro'},{who:'b',model:'Claude Opus'}]},[],'example')"); text=run("shownRows.map(r=>r.map(x=>x.textContent??x).join('|')).join('#')");
  check('One assistant with two models is told both limits',/Gemini · 5 hours/.test(text) && /Claude & GPT · 5 hours/.test(text),text);
  run("warned.clear()"); data.members[1].rows[0].value=80;
  check('With an unknown model, one low group is no reason to warn',await send("{b:''}")==='','another group has enough');
  transport.reply=async()=>{throw Error('down')};
  check('A failed reading never holds up a task',await send()==='','sent');
  transport.reply=async url=>url.endsWith('/quota')?data:{id:taskId};
  run("form().folder='project';form().allow=true;swapMember(form(),'b','a')");
  check('A swap keeps the choice',form().members[0]==='a' && form().edit && run("$('#toast').textContent===T.swapped('A')"),run("$('#toast').textContent"));
  run("state.members[1].can_edit=false;swapMember(form(),'a','b')");
  check('A swap says when the new member only reads',!form().edit && run("$('#toast').textContent===T.cantEdit('B')"),run("$('#toast').textContent"));
  run('state.members[1].can_edit=true');
  run("setMode('compare');form().members=['a','b'];form().summary='a';swapMember(form(),'a','c')");
  check('A swap keeps the others and the conclusion',form().members.join()==='c,b' && form().summary==='c',form());
  run("setMode('custom');form().steps=[{who:'a',task:'1',edit:true},{who:'b',task:'2',edit:true}];swapMember(form(),'a','c')");
  check('A swap in custom steps changes only that member',form().steps.map(s=>s.who+s.edit).join()==='cfalse,btrue',form().steps);
  const stuck="{id:'0123456789ab',status:'needs_you',setup:{members:['a'],folder:''},messages:[{turn:2,who:'user'}],stuck:[{who:'a',what:'npm test',times:10}]}";
  calls.length=0;
  await run("tick=async()=>{};confirm=()=>true;stuckCard("+stuck+").lastElementChild.lastElementChild.onclick({currentTarget:{}})");
  check('Going on continues the paused step',calls.some(c=>c.url.endsWith('/resume')),calls);
  check('Resume names the turn the user saw',calls.some(c=>c.url.endsWith('/resume') && c.body.turn===2),calls);
  const base="id:'0123456789ab',setup:{members:['a'],folder:''},messages:[{turn:1,who:'user'}]", words=(t)=>run("stuckCard({"+base+","+t+"})?.textContent||''");
  check('A missing report stops the step',words("status:'needs_you',late:[{who:'a'}],unfinished:[{slot:'a:answer:1',who:'a'}]").startsWith(run("T.lateTitle('A')")) && words("status:'needs_you',late:[{who:'a'}],unfinished:[{}]").includes(run('T.swapOther')),words("status:'needs_you',late:[{who:'a'}]"));
  check('Twelve hours ask whether to go on',words("status:'needs_you',long:true,unfinished:[]").startsWith(run('T.longTitle')) && !words("status:'needs_you',long:true,unfinished:[]").includes(run('T.swapOther')) && words("status:'done',long:true")==='',words("status:'needs_you',long:true,unfinished:[]"));
  check('Rounds of one step have a name',run("slotName('a:answer:1~3').includes(T.partTag(3)) && !slotName('a:answer:1').includes(T.partTag(1)) && slotName('a:answer:2').endsWith('2')"),run("slotName('a:answer:1~3')"));
  const msg=(t)=>run("open={id:'0123456789ab',files:[],messages:[]};message({id:3,turn:1,who:'a',role:'answer',started:1,"+t+"},{id:'0123456789ab',setup:{mode:'solo',members:['a']},messages:[],files:[],status:'done'}).textContent");
  check('A stage report is marked',msg("status:'done',text:'x',info:{more:true}").includes(run('T.stage(1)')) && msg("status:'done',text:'x',info:{part:2}").includes(run('T.partTag(2)')) && msg("status:'done',text:'x',info:{retry:2}").includes(run('T.retryTag(2)')),msg("status:'done',text:'x',info:{more:true}"));
  const writes=run("open={id:'0123456789ab',files:[],messages:[],activity:{3:{state:'working',text:'# Plan\\n\\nhalf an answer'}}};message({id:3,turn:1,who:'a',role:'answer',started:1,status:'running',text:'saved note',info:{}},{id:'0123456789ab',setup:{mode:'solo',members:['a']},messages:[],files:[],status:'running'}).textContent");
  check('A running answer shows the text so far',writes.includes('half an answer') && writes.indexOf('saved note')<writes.indexOf('half an answer') && writes.indexOf('half an answer')<writes.indexOf(run('T.working'),writes.indexOf('half an answer')),writes);
  check('The last words of a stopped step stay visible',msg("status:'stopped',text:'half a page',info:{}").includes('half a page') && msg("status:'running',text:'saved note',info:{}").includes('saved note'),msg("status:'stopped',text:'half a page',info:{}"));
  run("open=null");
  calls.length=0;
  await run("load=async()=>{};unfinishedRow({"+base+",status:'failed',unfinished:[{}]}).lastElementChild.onclick({currentTarget:{}})");
  check('A failed step can be given up',calls.some(c=>c.url.endsWith('/manage') && c.body.abandon===true && c.body.turn===1),calls);
  const given=run("unfinishedRow({"+base+",status:'stopped',abandoned:true}).textContent");
  check('Giving up can be taken back',given.includes(run('T.gaveUp')) && given.includes(run('T.undoGiveUp')) && !given.includes(run('T.resume')),given);
  check('The pause says what was repeated',run("stuckCard("+stuck+").textContent.includes('npm test')") && run("stuckCard({status:'stopped',stuck:[{}]})===null && stuckCard({status:'needs_you',stuck:[]})===null"),'card');
}
async function modeSwitches() {
  {
    const {run,transport}=page();
    const v={kind:'added',who:'a',diff:'',failed:false};
    const sample={id:5,approved:true,folder:'project',left:[],report:null,files:[{name:'ok.py',versions:[v]}]};
    transport.reply=async url => url.endsWith('/validate') ? {issues:[],checked:1} :
      url.endsWith('/use') ? {...sample,files:[{...sample.files[0],used:'a'}]} : sample;
    run('var parts;openSheet=(title,body)=>{parts=body};tick=async()=>{}');
    await run("reviewChanges('sample')");
    const checkButton=run('parts[6].lastElementChild'), result=run('parts[7]'), use=run('parts.at(-1).lastElementChild'), view=run('parts[4]');
    const press = name => { const find = n => n.textContent===run('T.'+name) && n.onclick ? n : (n.children||[]).map(find).find(Boolean); find(view).onclick(); };
    check('Nothing is approved before the user says so',use.disabled && checkButton.disabled,'ok');
    press('approveIt');
    await checkButton.onclick({currentTarget:checkButton});
    check('The selection report is visible after a check',result.textContent.includes('1'),result.textContent);
    press('rejectIt');
    check('Changing the selection clears stale results',!result.textContent && checkButton.disabled && !use.disabled && use.textContent===run('T.endReview'),use.textContent);
    press('askChange');
    check('A file can be sent back',use.textContent===run('T.sendBack(1)'),use.textContent);
    run("confirm=()=>true; reviewing.get(5).notes['ok.py']='shorter'");
    press('approveIt');
    await use.onclick({currentTarget:use});
    check('Applied changes replace the initial unchanged-project hint',run('parts[0].textContent===T.usedNow(1)') && use.disabled && use.hidden,run('parts[0].textContent'));
  }
  {
    const { run, form, select } = page();
    run("setMode('discuss'); Object.assign(form(),{rounds:4,anonymous:true,early:true,summary:'c',members:['b','a']});refresh()");
    check('An early end makes the displayed total a limit', select('#count').textContent==='Up to 9 steps', select('#count').textContent);
    run("setMode('discuss')");
    check('Clicking the current mode keeps its settings',form().rounds===4 && form().summary==='c',form());
    run("setMode('review');$('#options').children.flatMap(x=>x.children).find(x=>x.id==='draftOnly').onchange({target:{checked:true}})");
    check('A draft turns step by step off',!form().milestones && form().draft_only,form());
    check('Deferred review lists just the author',!select('#note').textContent.includes('B, A') && select('#note').textContent.includes('Goes to B') && select('#count').textContent==='1 step',select('#note').textContent);
    run("setMode('parallel'); Object.assign(form(), {milestones:true,rounds:2});refresh()");
    check('Parallel milestones show a maximum',select('#count').textContent==='Up to 5 steps',select('#count').textContent);
    run("setMode('solo');put(0,'c');setMode('discuss')");
    check('Discussion retains participants, rounds, anonymity and writer',form().members.join()==='b,a' && form().rounds===4 && form().early && form().anonymous && form().summary==='c',form());
    run("setMode('parallel')");
    check('Parallel run settings stay separate',form().milestones && form().rounds===2 && !form().anonymous && !form().draft_only && !form().edit,form());
    run("setMode('custom');form().steps[0].edit=true;form().steps[1].task='my task';setMode('review');setMode('custom')");
    check('A custom draft keeps its text and its choices',form().steps[0].edit && form().steps[1].task==='my task',form().steps);
    run("form().editFolder='project';setMode('review');form().folder='elsewhere';setMode('custom')");
    check('Custom steps ask again in another folder',!form().steps[0].edit,form().steps);
  }
  {
    const {run,restore,form,select,calls} = page();
    restore({id:taskId,status:'done',setup:{...setup,mode:'solo',members:['a'],folder:'project',edit:true}});
    run("state.members[0].can_edit=state.members[1].can_edit=true;refresh()");
    check('An opened conversation keeps folder and permission',form().edit && form().folder==='project' && select('#folder').readOnly && !select('#folderButton').hidden,form());
    run("$('#access').onchange({target:{value:''}});delete forms[open.id];refresh()");
    check('A choice that was not sent yet survives a reload',!form().edit,form());
    run("$('#access').onchange({target:{value:'1'}});setMode('compare')");
    await run("confirmation=async()=>'yes';$('#text').value='x';sendNow()");
    run("open.setup.edit=false;delete forms[open.id];refresh();if(form().mode!=='solo')setMode('solo')");
    check('Comparing sends nothing that may edit and forgets nothing',calls.at(-1).body.edit===false && form().edit,calls.at(-1).body);
    await run("var timesAsked=0;confirmation=async()=>{timesAsked++;return 'skip'};$('#text').value='x';sendNow()");
    await run("$('#text').value='y';sendNow()");
    const once=run('timesAsked');
    await run("delete forms[open.id];form().allow=true;put(0,form().members[0]==='a'?'b':'a');$('#text').value='z';sendNow()");
    check('Not asking again covers only the people already shown',once===1 && run('timesAsked')===2,[once,run('timesAsked')]);
  }
  {
    const {run,restore,form,select} = page();
    restore({id:taskId,status:'done',setup:{...setup,mode:'compare',members:['a','b','c'],dropped:['a'],edit:false}});
    run("setMode('solo'); setMode('compare')");
    check('Dropped members stay out after switching back',form().dropped.join()==='a' && select('#count').textContent==='2 steps' && !select('#note').textContent.includes('to A'),form());
    check('Comparison cannot offer an invalid edit grant',select('#access').disabled,select('#access').disabled);
    run("choose('c');form().dropped=['a','b'];refresh();canSend()");
    check('Removing the last active proposal cannot send an empty comparison',select('#send').disabled,form());
  }
  {
    const {run,calls} = page();
    await run("setMode('custom');form().folder='project';form().steps=[{who:'a',task:'one',edit:true}];refresh();var prompted=false;confirmation=async()=>{prompted=true;return false};sendNow()");
    check('One editable workflow step respects the ordinary confirmation',run('prompted') && !calls.length,calls);
  }
  {
    const {run,form,calls} = page();
    run("setMode('discuss');form().members=['a','b','c'];refresh()");
    check('A name in a discussion can be moved to another place',run("moveMember('c',0)") && form().members.join()==='c,a,b',form().members);
    check('A name cannot leave the row',!run("moveMember('c',-1)||moveMember('b',3)||moveMember('x',0)") && form().members.join()==='c,a,b',form().members);
    run("stepMember({key:'ArrowRight',shiftKey:true,preventDefault(){}},'c')");
    check('Shift with an arrow key moves a name by one',form().members.join()==='a,c,b',form().members);
    run("stepMember({key:'ArrowRight',preventDefault(){}},'c')");
    check('An arrow key alone moves nothing',form().members.join()==='a,c,b',form().members);
    await run('sendNow()');
    check('The new order is sent',calls.at(-1).body?.members.join()==='a,c,b',calls.at(-1));
  }
  {
    const {run,calls,restore,select} = page(), row={id:taskId,title:'old',status:'done',topicGuard:true,messages:[],queue:[],setup:{...setup,edit:false}};
    const sent=async(change='')=>{ calls.length=0; restore(row); run(change+";$('#text').value='next'"); await run('sendNow()'); return calls.find(c=>c.url.endsWith('/reply'))?.body; };
    check('A follow-up lets the assistant check the topic',(await sent())?.topic_guard===true,calls);
    check('What the user has placed here is not checked again',(await sent("topicChosen={id:key(),text:'next'}"))?.text==='next' && calls.every(c=>!c.body?.topic_guard) && run('topicChosen')===null,calls);
    check('Several answers side by side are not checked',(await sent("setMode('compare');form().members=['a','b']"))?.mode==='compare' && calls.every(c=>!c.body?.topic_guard),calls);
    restore({...row,topicDraft:'x'});
    check('A message that waits for a choice is offered',!select('#topicNotice').hidden && !!select('#topicNotice').textContent,select('#topicNotice').textContent);
    restore({...row,topicDraft:'x',status:'running'});
    check('It is not offered while the task runs',select('#topicNotice').hidden,'running');
  }
  {
    const {run} = page();
    run(`var work={mode:'parallel',members:['a','b','c'],milestones:true};
      var history=[['a','preflight'],['c','answer',1],['b','answer',1],['a','review',1],['b','answer',2],['c','answer',2],['a','review',2]]
        .map(([who,role,step],id)=>({who,role,info:{step},turn:1,id,status:'done',started:1,ended:2}));
      var task={id:'mixed',messages:history,status:'done',setup:{mode:'solo',members:['a']},layouts:{1:work}};
      message=m=>el('article',{},m.role+(m.info.step||''));
      function order() {return thread(task).children.filter(n=>n.tag==='article'||n.classList?.contains('beside')).map(n=>n.textContent).join('|');}
      var timeline='preflight|answer1answer1|review1|answer2answer2|review2';
    `);
    check('Each milestone has its own grid before the matching review',run('order()===timeline'),run('order()'));
    run("memory.set('stack','1')");
    check('Stacking comparisons leaves parallel grids intact',run('order()===timeline'),run('order()'));
    const queue=run("relaySteps({status:'running',setup:work,messages:history.slice(0,5)}).filter(s=>s.state==='wait').map(s=>s.who).join()");
    check('The second milestone queues its missing worker and judge',queue==='c,a',queue);
    const direct=run("relaySteps({status:'running',setup:work,layouts:{2:{mode:'direct',members:['c']}},messages:[{who:'user',turn:2,info:{action:'reply'}},{who:'c',role:'answer',turn:2,status:'running'}]})");
    check('A direct reply never queues other workers',direct.length===1 && direct[0].who==='c',direct);
  }
}
controls().then(second).then(newer).then(daily).then(modeSwitches).then(() => {
  console.log(`${count} checks, ${issues} problems`);
  if (issues) process.exitCode = 1;
}).catch(e => { console.error(e); process.exitCode = 2; });
