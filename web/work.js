'use strict';
// Models and effort, workflows, parallel changes, the three notes and their short guide.

const NO_CHOICE = { choices: [{ id: '', name: '', efforts: [] }], default: ['', ''], listed: [] };
const offer = id => member(id).choice || NO_CHOICE;
const modelName = (id, model) => offer(id).choices.find(c => c.id === model)?.name || model || T.ownModel;
const effortName = e => e ? T.effortNames[e] || e : T.ownEffort;
// What an assistant would use now: the choice made for this task, or its default if that choice doesn't exist any more.
function pair(id, model, effort) {
  const { choices, default: usual } = offer(id), row = choices.find(c => c.id === model);
  if (model === undefined || !row) return usual;
  return [model, effort && row.efforts.includes(effort) ? effort : model === usual[0] && effort === undefined ? usual[1] : ''];
}
// Two menus, for a model and for its effort. They only appear when there is something to choose.
function modelMenus(id, now, change, disabled, where = '') {
  const { choices } = offer(id), [model, effort] = now, row = choices.find(c => c.id === model) || choices[0], name = member(id).name;
  return [choices.length > 1 && el('select', { id: where + 'model-' + id, disabled, 'aria-label': `${T.model} · ${name}`, title: name+' · '+modelName(id, model), onchange: e => change(e.target.value, '') }, options(choices.map(c => [c.id, c.id ? c.name : T.ownModel]), model)),
    row.efforts.length > 0 && el('select', { id: where + 'effort-' + id, disabled, 'aria-label': `${T.effort} · ${name}`, title: `${T.effort} · ${name}`, onchange: e => change(row.id, e.target.value) }, options([['', T.ownEffort], ...row.efforts.map(e => [e, effortName(e)])], effort))].filter(Boolean);
}

// One dialog for everything here
const sheet = $('#sheet');
function openSheet(title, body, wide) {
  sheet.className = wide ? 'wide' : ''; $('#sheetTitle').textContent = title; $('#sheetBody').replaceChildren(...[body].flat().filter(Boolean));
  if (!sheet.open) sheet.showModal(); $('#sheetBody').scrollTop = 0;
}
const closeSheet = () => sheet.open && sheet.close();
$('#sheetClose').onclick = closeSheet;
let pressed = null; sheet.onpointerdown = e => { pressed = e.target; }; // Selecting text and letting go outside must not close it.
sheet.onclick = e => { if (e.target === sheet && pressed === sheet) closeSheet(); };

// The user's own workflow
const mayEdit = id => member(id).connected && member(id).can_edit;
function sampleSteps(texts) {
  const all = ready().map(m => m.id), editor = all.find(mayEdit) || all[0], other = all.find(x => x !== editor) || editor, third = all.find(x => x !== editor && x !== other) || other;
  const who = texts === T.samples[0][1] ? [other, editor, third] : [editor, other, editor];
  return texts.map((task, i) => ({ who: who[i], task, edit: false })); // Only the user allows changes to files.
}
const stepsReady = f => f.steps?.length > 0 && f.steps.every(s => s.task.trim() && member(s.who).connected);
let flows = [];
async function editFlow() {
  const f = form(); flows = await api('flows');
  const fixedFolder = !!open && !f.folder.trim();
  const list = el('div', { class: 'flow' }), name = el('input', { type: 'text', maxlength: '40', placeholder: T.flowName, 'aria-label': T.flowName }), files = el('p', { class: 'small', hidden: true }, T.flowFolder);
  const drop = el('button', { type: 'button', hidden: true, onclick: act(async () => { flows = await api('flows/delete', { name: name.value }); name.value = ''; draw(); }) }, T.removeFlow);
  const load = el('select', { 'aria-label': T.startFrom, onchange: e => { const [kind, i] = e.target.value.split('-'), row = kind === 'own' && flows[i]; if (!kind) return; f.editFolder = f.folder.trim(); f.steps = row ? row.steps.map(s => ({ ...s, edit:false })) : sampleSteps(T.samples[i][1]); name.value = row ? row.name : ''; draw(); } });
  const swap = (i, j) => { [f.steps[i], f.steps[j]] = [f.steps[j], f.steps[i]]; draw(); };
  const card = (s, i) => el('section', { class: 'flowStep' }, el('div', { class: 'row' }, el('b', {}, T.step(i + 1)),
    el('select', { 'aria-label': `${T.step(i + 1)}: ${T.members}`, onchange: e => { s.who = e.target.value; delete s.model; delete s.effort; s.edit = false; draw(); } }, options([...(member(s.who).connected ? [] : [[s.who, `${member(s.who).name} (${T.locked})`]]), ...ready().map(m => [m.id, m.name])], s.who)),
    modelControls(s.who, pair(s.who, s.model, s.effort), (m, e) => { s.model = m; s.effort = e; draw(); }, false,
      act(async () => {
        const pending = requestModels(s.who, true);
        draw();
        await pending;
        if (sheet.open && list.isConnected && form() === f) draw();
      }), 'flow'+i+'-'),
    el('span', { class: 'push row tight' }, el('button', { type: 'button', class: 'icon', disabled: !i, title: T.up, 'aria-label': `${T.up}: ${T.step(i + 1)}`, onclick: () => swap(i, i - 1) }, '↑'), el('button', { type: 'button', class: 'icon', disabled: i === f.steps.length - 1, title: T.down, 'aria-label': `${T.down}: ${T.step(i + 1)}`, onclick: () => swap(i, i + 1) }, '↓'),
      el('button', { type: 'button', class: 'icon', disabled: f.steps.length < 2, title: T.remove, 'aria-label': `${T.remove}: ${T.step(i + 1)}`, onclick: () => { f.steps.splice(i, 1); draw(); } }, icon('x')))),
    el('textarea', { rows: '2', maxlength: '4000', placeholder: T.stepText, 'aria-label': `${T.step(i + 1)}: ${T.stepText}`, value: s.task, oninput: e => { s.task = e.target.value; } }),
    i>0 && el('label',{class:'check'},el('input',{type:'checkbox',checked:s.previous!==false,onchange:e=>{s.previous=e.target.checked;}}),T.previous),
    el('label', { class: 'check' }, el('input', { type: 'checkbox', checked: s.edit, disabled: fixedFolder || !mayEdit(s.who), onchange: e => { s.edit = e.target.checked; f.editFolder = f.folder.trim(); draw(); } }), T.mayEdit, !mayEdit(s.who) && el('small', {}, T.cantEdit(member(s.who).name))));
  function draw() {
    list.replaceChildren(...f.steps.map(card)); files.hidden = !f.steps.some(s => s.edit) || !!f.folder.trim(); drop.hidden = !flows.some(x => x.name === name.value.trim());
    load.replaceChildren(...options([['', T.startFrom]], ''), el('optgroup', { label: T.samplesName }, options(T.samples.map((s, i) => ['sample-' + i, s[0]]), '')), ...(flows.length ? [el('optgroup', { label: T.savedFlows }, options(flows.map((x, i) => ['own-' + i, x.name]), ''))] : []));
    refresh();
  }
  name.oninput = () => { drop.hidden = !flows.some(x => x.name === name.value.trim()); };
  draw();
  openSheet(T.editFlow, [el('div', { class: 'row top' }, load, el('button', { type: 'button', onclick: () => { if (f.steps.length > 9) return toast(T.flowFull); f.steps.push({ who: f.steps.at(-1)?.who || ready()[0].id, task: '', edit: false }); draw(); list.lastElementChild.querySelector('textarea').focus(); } }, T.addStep)), fixedFolder && el('p',{class:'small'},T.newWithFolder), list, files,
    el('div', { class: 'row foot' }, name, el('button', { type: 'button', onclick: act(async () => { flows = await api('flows', { name: name.value, steps: f.steps }); draw(); toast(T.saved); }) }, T.save), drop, el('button', { type: 'button', class: 'primary push', onclick: () => { if (f.steps.some(s => !s.task.trim())) return toast(T.flowEmpty); closeSheet(); if (!files.hidden && !open) { $('#folderRow').hidden = false; $('#folder').focus(); } } }, T.okay))], true);
}

// What parallel work changed. Nothing is in the project until the user puts it there.
function diffView(text) {
  if (text === null) return el('p', { class: 'small' }, T.noDiff);
  return el('pre', { class: 'diff', tabindex: '0' }, text.split('\n').map(l => l.startsWith('\\ ') ? el('span', { class: 'at' }, T.endings) : el('span', { class: l[0] === '+' ? 'plus' : l[0] === '-' ? 'minus' : l.startsWith('@@') ? 'at' : null }, l + '\n')));
}
async function reviewChanges(id) {
  let pack = await api(`tasks/${id}/changes`); const picks = Object.create(null), body = el('div', { class: 'files' }), go = el('button', { type: 'button', class: 'primary push' });
  const pieces=Object.create(null), diagnostics=el('section'), script=el('input',{type:'text',value:pack.required||''});
  const validation=()=>({id:pack.id,picks,pieces});
  const versionName=v=>v==='@auto'?T.autoMerge:v==='@parts'?T.assemble:member(v).name;
  const hint = el('p', {class:'small'}), pathField = el('label',{},el('span',{},T.testPath),script);
  const check = el('button', {type:'button', class:'chip'}, T.validate);
  const selection = () => ({...validation(), script:script.value.trim(), confirm:!!script.value.trim()});
  let verified='', busy=false;
  const report=(result, previous=false)=>{
    if(!result)return;
    diagnostics.replaceChildren(el('p',{},(previous ? T.previousCheck+' · ' : '')+T.checkedFiles+' · '+result.checked+' · '+(result.issues.length?T.testFail:T.testOk)),
      ...result.issues.map(r=>el('pre',{class:'error'},r.name+(r.line?' · '+r.line:'')+'\n'+r.error)));
    if(result.issues.length) {
      const people=ready().filter(m=>m.can_edit), target=el('select',{},options(people.map(m=>[m.id,m.name]),people[0]?.id));
      if(people.length)diagnostics.append(target,chipBtn(T.rework,async()=>{
        if(!confirm([T.grantAgain,T.toCopy,member(target.value).name,pack.folder].join('\n'))) return;
        await operation(id,'rework',{...validation(),member:target.value,confirm:true});closeSheet();await reload();
      }));
    }
  };
  async function verify(){
    const path=script.value.trim();
    if(path && !confirm(T.runWarning+'\n'+pack.folder+'\n'+path)) return false;
    const payload=selection(), before=JSON.stringify(payload);
    invalidate();
    const result=await operation(id,'validate',payload);
    if (before !== JSON.stringify(selection())) return false;
    report(result);
    if(result.issues.length) return false;
    verified=before;
    return true;
  }
  const usable = r => !r.used && r.versions.some(v => v.kind !== 'deleted');
  for (const r of pack.files) if (pack.approved && usable(r) && !r.collide && !r.unseen && !r.versions[0].failed) picks[r.name] = r.versions[0].who;
  const count = () => {
    const n = Object.keys(picks).length;
    go.textContent = T.use(n);
    check.disabled = go.disabled = busy || !n;
  };
  function invalidate() {
    verified = '';
    diagnostics.replaceChildren();
    count();
  }
  script.oninput = invalidate;
  const runOnce = fn => async () => {
    if (busy || !Object.keys(picks).length) return;
    busy = true;
    count();
    try { await fn(); }
    catch (error) { invalidate(); reportProblem(error); }
    finally { busy = false; count(); }
  };
  check.onclick = runOnce(verify);
  const fileRow = r => {
    let who = r.used || picks[r.name] || r.versions[0].who; const area = el('div'), kinds = { added: T.added, edited: T.edited, deleted: T.deleted };
    const show = () => {
      if(who==='@parts' && r.conflicts?.length && !r.used) {
        pieces[r.name] ||= [];
        area.replaceChildren(...r.conflicts.map((part,i)=>{
          const names=Object.keys(part);
          const seq=[...names.map(n=>[n]),names,[...names].reverse()];
          const select=el('select',{onchange:e=>{pieces[r.name][i]=e.target.value?e.target.value.split(','):[];invalidate();}},
            options([['','—'],...seq.map(a=>[a.join(','),a.map(versionName).join(' → ')])],pieces[r.name][i]?.join(',')||''));
          return el('div',{},el('h3',{},'#'+(i+1)),select,...names.map(n=>el('div',{},el('b',{},versionName(n)),el('pre',{class:'diff'},part[n]))));
        }));
        return;
      }
      const v = r.versions.find(x => x.who === who); area.replaceChildren(v.kind === 'deleted' ? el('p', { class: 'small' }, T.deleteSelf) : diffView(v.diff)); };
    const choice = usable(r) && el('select', { 'aria-label': r.name, onchange: e => { if (e.target.value) { who = picks[r.name] = e.target.value; show(); } else delete picks[r.name]; invalidate(); } }, options([['', T.skipFile], ...(r.conflicts?.length?[['@parts',T.assemble]]:[]),...r.versions.filter(v => v.kind !== 'deleted' && v.who!=='@parts').map(v => [v.who, versionName(v.who)])], picks[r.name] || ''));
    show();
    return el('details', { class: 'file' }, el('summary', {}, el('code', {}, r.name), el('span', { class: 'tag' }, kinds[r.versions[0].kind]), r.collide && !r.used && el('span', { class: 'tag warn' }, T.collide), r.unseen && !r.used && el('span', { class: 'tag warn' }, T.unseen), r.versions.some(v => v.failed) && el('span', { class: 'tag warn' }, T.unfinished), r.used && el('span', { class: 'tag ok' }, `${T.inProject} · ${versionName(r.used)}`), choice && el('span', { class: 'push' }, choice)),
      r.versions.length > 1 && el('div', { class: 'row tight' }, r.versions.map(v => el('button', { type: 'button', class: 'chip', onclick: () => { who = v.who; show(); } }, `${versionName(v.who)} · ${kinds[v.kind]}`))), area);
  };
  function draw() {
    const used = pack.files.filter(r => r.used).length;
    hint.textContent = used ? T.usedNow(used) : T.changesHint;
    pathField.hidden = check.hidden = go.hidden = !pack.files.some(usable);
    body.replaceChildren(...pack.files.map(fileRow));
    count();
  }
  go.onclick = runOnce(async () => {
    const n = Object.keys(picks).length;
    if (pack.report !== undefined && verified !== JSON.stringify(selection()) && !await verify()) return;
    pack = await api('tasks/'+id+'/use', validation());
    for (const k in picks) delete picks[k];
    for (const k in pieces) delete pieces[k];
    invalidate();
    draw();
    toast(T.usedNow(n));
    await reload();
  });
  draw();
  report(pack.report, true);
  openSheet(T.changesHead, [hint, !pack.approved && el('p', { class: 'warnline' }, T.notApproved), body, pathField,check,diagnostics, pack.left.length > 0 && el('p', { class: 'small' }, T.leftOut(pack.left.slice(0, 12).join(T.comma))), el('div', { class: 'row foot' }, el('small', {}, pack.folder), go)], true);
}

// The three notes
const NOTES = { facts: 'list', card: 'relay', memo: 'brain' };
async function openNote(kind) {
  const task = kind === 'memo' ? '' : open?.id, what = el('p', { class: 'small' }, T[kind + 'What']), why = el('button', { type: 'button', class: 'link', onclick: guide }, T.guideOpen);
  if (kind !== 'memo' && !task) return openSheet(T[kind], [what, el('p', {}, T.notesLater), why]);
  let note = kind === 'memo' ? await api('memory') : (await api(`tasks/${task}/notes`))[kind];
  let from = null; // The older version that is being restored
  const box = el('div', { class: 'note-edit' }), size = el('small'), old = el('div');
  function fill(value) {
    const area = (v, label, rows) => el('textarea', { rows, value: v, 'aria-label': label, oninput: measure });
    if (kind === 'facts') box.replaceChildren(...Object.entries(T.sections).map(([k, label]) => { const a = area(value[k] || '', label, '2'); a.dataset.section = k; return el('label', {}, el('span', {}, label), a); }));
    else box.replaceChildren(...[kind === 'memo' && el('label', { class: 'check' }, el('input', { type: 'checkbox', checked: value.on }), T.memoOn), area(kind === 'memo' ? value.text : value, T[kind], '9')].filter(Boolean));
    measure();
  }
  const texts = () => [...box.querySelectorAll('textarea')], read = () => kind === 'facts' ? Object.fromEntries(texts().map(a => [a.dataset.section, a.value])) : kind === 'memo' ? { on: box.querySelector('input').checked, text: texts()[0].value } : texts()[0].value;
  function measure() { const n = texts().reduce((s, a) => s + a.value.trim().length, 0); size.textContent = `${n.toLocaleString()} / ${note.limit.toLocaleString()}`; size.className = n > note.limit ? 'error' : ''; }
  const name = who => who === 'user' ? T.you : member(who).name, preview = v => typeof v === 'string' ? v : 'text' in v ? v.text : Object.entries(v).filter(([, t]) => t).map(([k, t]) => `${T.sections[k]}\n${t}`).join('\n\n');
  const line = el('small'), show = () => { line.textContent = note.id ? T.writtenBy(name(note.who), when(note.at)) : T.never; old.replaceChildren(...(note.versions.length > 1 ? [el('details', {}, el('summary', {}, `${T.versions} (${note.versions.length - 1})`), el('div', {}, note.versions.slice(1).map(v => el('section', { class: 'version' }, el('div', { class: 'row top' }, el('small', {}, T.writtenBy(name(v.who), when(v.at))), el('button', { type: 'button', onclick: () => { fill(v.value); from = v.id; } }, T.restore)), el('p', { class: 'pre small' }, preview(v.value))))))] : [])); };
  fill(note.value); show();
  openSheet(T[kind], [what, line, kind==='card' && importCard(task,value=>{from=null;fill(value);}), box, el('div', { class: 'row' }, size, el('button', { type: 'button', class: 'primary push', onclick: act(async () => {
    const body = { value: read(), after: note.id, ...(from ? { from } : {}) }; note = kind === 'memo' ? await api('memory', body) : await api(`tasks/${task}/notes`, { ...body, kind }); from = null; fill(note.value); show(); toast(T.saved); shown = ''; tick();
  }) }, T.save)), el('p', { class: 'small' }, kind === 'card' ? `${T.emptyCard} ${T.noKeys}` : T.noKeys), old, why]);
}
function guide() {
  memory.set('guide', '1');
  openSheet(T.guideTitle, [el('p', {}, T.guideIntro), el('div', { class: 'trio' }, Object.entries(NOTES).map(([k, i]) => el('section', {}, el('i', {}, icon(i)), el('h3', {}, T[k]), el('small', {}, T[k + 'Sub']), el('p', {}, T[k + 'What']), el('small', { class: 'by' }, T.guideWho[k])))),
    el('h3', {}, T.guideAlso), el('p', {}, T.guideAlsoText), el('h3', {}, T.guideWhy), el('p', {}, T.guideReasons), el('h3', {}, T.guideLimit), el('p', {}, T.guideLimitText),
    el('div', { class: 'row' }, el('button', { type: 'button', class: 'primary push', onclick: closeSheet }, T.guideOk))], true);
}
function drawNotes() {
  const at = where(), box = $('#notes'); box.hidden = !['', 'task'].includes(at) || !ready().length; if (box.hidden) return;
  const have = { facts: open?.notes?.facts, card: open?.notes?.card, memo: state.memory }, sign = JSON.stringify([have, lang]); if (box.dataset.sign === sign) return; box.dataset.sign = sign;
  box.replaceChildren(...Object.entries(NOTES).map(([k, i]) => el('button', { type: 'button', class: have[k] ? 'full' : '', title: `${T[k]} · ${T[k + 'Sub']}`, 'aria-label': `${T[k]}, ${T[k + 'Sub']}`, onclick: act(() => openNote(k)) }, el('i', {}, icon(i)), el('span', {}, el('b', {}, T[k]), el('small', {}, T[k + 'Sub'])))));
  if (!memory.get('guide') && !sheet.open) guide(); // Once, right after the hub is unlocked
}
