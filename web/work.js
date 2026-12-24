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
// Text that isn't saved yet must survive a stray click. unsaved says whether there is some. Windows that keep their text themselves pass keeps.
const typed = () => sheet.typed, keeps = () => false;
sheet.oninput = e => { if (e.target.tagName === 'TEXTAREA') sheet.typed = true; };
let sheetTurn = 0, takenOver = null; // Which window it is, and what a window that opened by itself does when another takes its place
function openSheet(title, body, wide, unsaved = typed) {
  const before = takenOver; takenOver = null; if (sheet.open) before?.(); sheetTurn++;
  sheet.unsaved = unsaved; sheet.typed = false;
  sheet.className = wide ? 'wide' : ''; $('#sheetTitle').textContent = title; $('#sheetBody').replaceChildren(...[body].flat().filter(Boolean));
  if (!sheet.open) sheet.showModal(); $('#sheetBody').scrollTop = 0;
}
const closeSheet = () => sheet.open && sheet.close();
// A window that opens by itself. after() runs once it is closed, again() if something the user asked for earlier takes its place.
// Returns a way to close this window and no other, for an answer that comes late.
function openAlone(title, body, after, again) {
  openSheet(title, body); const turn = sheetTurn;
  sheet.addEventListener('close', after, { once: true });
  takenOver = () => { sheet.removeEventListener('close', after); again(); };
  return () => { if (sheetTurn === turn) closeSheet(); };
}
const mayLeave = () => !sheet.unsaved?.() || confirm(T.unsavedAsk);
const leaveSheet = () => { if (mayLeave()) closeSheet(); };
$('#sheetClose').onclick = leaveSheet;
sheet.onkeydown = e => { if (e.key === 'Escape' && !e.defaultPrevented && sheet.unsaved?.()) { e.preventDefault(); leaveSheet(); } };
let pressed = null; sheet.onpointerdown = e => { pressed = e.target; }; // Selecting text and letting go outside must not close it.
sheet.onclick = e => { if (e.target === sheet && pressed === sheet) leaveSheet(); };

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
  const drop = el('button', { type: 'button', hidden: true, onclick: act(async () => { if (!confirm(T.dropAsk(name.value))) return; flows = await api('flows/delete', { name: name.value }); name.value = ''; draw(); }) }, T.removeFlow);
  const load = el('select', { 'aria-label': T.startFrom, onchange: e => { const [kind, i] = e.target.value.split('-'), row = kind === 'own' && flows[i]; if (!kind) return; if (written() && !confirm(T.replaceAsk)) return draw(); f.editFolder = f.folder.trim(); f.steps = row ? row.steps.map(s => ({ ...s, edit:false })) : sampleSteps(T.samples[i][1]); name.value = row ? row.name : ''; draw(); } });
  const same = steps => steps.length === f.steps.length && steps.every((x, i) => (x.task ?? x).trim() === f.steps[i].task.trim()); // Text that is a sample or saved can be loaded again.
  const written = () => f.steps.some(s => s.task.trim()) && !flows.some(x => same(x.steps)) && !T.samples.some(x => same(x[1]));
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
      el('button', { type: 'button', class: 'icon', disabled: f.steps.length < 2, title: T.remove, 'aria-label': `${T.remove}: ${T.step(i + 1)}`, onclick: () => { if (s.task.trim() && !confirm(T.dropAsk(s.task))) return; f.steps.splice(i, 1); draw(); } }, icon('x')))),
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
    el('div', { class: 'row foot' }, name, el('button', { type: 'button', onclick: act(async () => { flows = await api('flows', { name: name.value, steps: f.steps }); draw(); toast(T.saved); }) }, T.save), drop, el('button', { type: 'button', class: 'primary push', onclick: () => { if (f.steps.some(s => !s.task.trim())) return toast(T.flowEmpty); closeSheet(); if (!files.hidden && !open) { $('#folderRow').hidden = false; $('#folder').focus(); } } }, T.okay))], true, keeps);
}

// What parallel work changed. Nothing is in the project until the user puts it there.
function diffView(text) {
  if (text === null) return el('p', { class: 'small' }, T.noDiff);
  return el('pre', { class: 'diff', tabindex: '0' }, text.split('\n').map(l => l.startsWith('\\ ') ? el('span', { class: 'at' }, T.endings) : el('span', { class: l[0] === '+' ? 'plus' : l[0] === '-' ? 'minus' : l.startsWith('@@') ? 'at' : null }, l + '\n')));
}
const canUse = r => !r.used && r.versions.some(v => v.kind !== 'deleted');
const inOrder = pack => Object.assign(pack, { files: [...pack.files].sort((a, b) => canUse(b) + !!b.used - canUse(a) - !!a.used || a.name.localeCompare(b.name)) }); // What can't be decided here comes last.
const versionName = v => v === '@auto' ? T.autoMerge : v === '@parts' ? T.assemble : member(v).name;
// What the user decided so far, for each set of changes. Closing the window must not lose it.
const reviewing = new Map();
function reviewOf(pack) {
  if (!reviewing.has(pack.id)) {
    const marks = Object.create(null);
    for (const r of pack.files) if (canUse(r) && (r.kept || r.rejected)) marks[r.name] = r.rejected ? 'no' : 'yes';
    reviewing.set(pack.id, { marks, who: Object.create(null), notes: Object.create(null), pieces: Object.create(null), at: '' });
  }
  return reviewing.get(pack.id);
}
const versionOf = (mine, r) => mine.who[r.name] || (r.versions.find(v => v.kind !== 'deleted') || r.versions[0]).who;
// Takes everything of this round. Only changes that clash need a choice first.
async function approveAll(t) {
  const pack = await api(`tasks/${t.id}/changes`), mine = reviewOf(pack), files = pack.files.filter(r => canUse(r) && !r.rejected);
  const clash = files.filter(r => r.collide && mine.marks[r.name] !== 'yes'), gone = pack.files.filter(r => !r.used && !canUse(r)).map(r => r.name);
  if (clash.length) { mine.at = clash[0].name; await reviewChanges(t.id); return toast(pack.several ? T.oneEach : T.pickFirst(clash.length)); }
  const tell = gone.length ? `${gone.join('\n')}\n${T.deleteSelf}` : '';
  if (!files.length) { if (confirm(tell)) { await operation(t.id, 'accept'); await reload(); } return; }
  const picks = Object.create(null), lines = files.map(r => {
    const v = r.versions.find(x => x.who === (picks[r.name] = versionOf(mine, r)));
    return [r.name, r.versions.length > 1 && versionName(picks[r.name]), v?.failed && T.unfinished, r.unseen && T.unseen].filter(Boolean).join(' · ');
  });
  if (!confirm([pack.approved === false && T.notApproved, T.approveAllAsk(files.length, lines.join('\n'), pack.folder), tell].filter(Boolean).join('\n\n'))) return;
  try { await api(`tasks/${t.id}/use`, { id: pack.id, picks, pieces: mine.pieces }); }
  catch (error) { await reviewChanges(t.id); throw error; }  // For example a syntax error. The window shows it.
  reviewing.delete(pack.id);
  toast(T.usedNow(files.length)); await reload();
}
// One file after the other: approve it, turn it down, or say what should change.
async function reviewChanges(id) {
  let pack = inOrder(await api(`tasks/${id}/changes`)), mine = reviewOf(pack), verified = '', busy = false;
  const { marks, notes, pieces } = mine, locked = open?.id === id && open.status === 'running', people = ready().filter(m => m.can_edit);
  const go = el('button', { type: 'button', class: 'primary push' }), hint = el('p', { class: 'small' }), tabs = el('div', { class: 'row tight fileTabs' }), wholes = el('div', { class: 'row tight' }), view = el('section', { class: 'file' }), diagnostics = el('section');
  const script = el('input', { type: 'text', value: pack.required || '', placeholder: T.testPath, 'aria-label': T.testPath, title: T.testPath }), check = el('button', { type: 'button' }, T.validate), testRow = el('div', { class: 'row testRow' }, script, check);
  const fixer = el('select', { 'aria-label': T.whoFixes }), sending = el('div', { class: 'row' }, el('label', { class: 'row tight' }, el('span', {}, T.whoFixes), fixer), el('small', {}, T.sendBackNote));
  const usable = () => pack.files.filter(canUse), marked = mark => usable().filter(r => marks[r.name] === mark).map(r => r.name);
  const undecided = () => usable().filter(r => !marks[r.name]), pickOf = names => Object.assign(Object.create(null), Object.fromEntries(names.map(n => [n, versionOf(mine, pack.files.find(r => r.name === n))])));
  const following = () => { const list = undecided(), at = pack.files.findIndex(r => r.name === mine.at); return list.find(r => pack.files.indexOf(r) > at) || list[0]; };
  const partsReady = r => versionOf(mine, r) !== '@parts' || r.conflicts.every((_, i) => pieces[r.name]?.[i]?.length);
  const validation = () => ({ id: pack.id, picks: pickOf(marked('yes')), pieces });
  const selection = () => ({ ...validation(), script: script.value.trim(), confirm: !!script.value.trim() });
  const report = (result, previous = false) => {
    if (!result || previous && !result.checked && !result.issues.length) return;
    diagnostics.replaceChildren(el('p', {}, (previous ? T.previousCheck + ' · ' : '') + T.checkedFiles + ' · ' + result.checked + ' · ' + (result.issues.length ? T.testFail : T.testOk)),
      ...result.issues.map(r => el('pre', { class: 'error' }, r.name + (r.line ? ' · ' + r.line : '') + '\n' + r.error)));
    if (result.issues.length && people.length) {
      const target = el('select', {}, options(people.map(m => [m.id, m.name]), people[0].id));
      diagnostics.append(target, chipBtn(T.rework, async () => {
        if (!confirm([T.grantAgain, T.toCopy, member(target.value).name, pack.folder].join('\n'))) return;
        await operation(id, 'rework', { ...validation(), rejected: marked('no'), member: target.value, confirm: true }); closeSheet(); await reload();
      }));
    }
  };
  async function verify() {
    const path = script.value.trim();
    if (path && !confirm(T.runWarning + '\n' + pack.folder + '\n' + path)) return false;
    const payload = selection(), before = JSON.stringify(payload);
    invalidate();
    const result = await operation(id, 'validate', payload);
    if (before !== JSON.stringify(selection())) return false;
    report(result);
    if (result.issues.length) return false;
    verified = before;
    return true;
  }
  function count() {
    const yes = marked('yes').length, no = marked('no').filter(n => !pack.files.find(r => r.name === n).rejected).length, fix = marked('fix').length;
    go.textContent = fix ? T.sendBack(fix) : yes ? T.use(yes) : T.endReview;
    go.disabled = busy || !(yes || no || fix); go.hidden = locked || !usable().length;
    check.disabled = busy || !yes; testRow.hidden = locked || !yes || fix > 0; sending.hidden = locked || !fix;
  }
  function invalidate() { verified = ''; diagnostics.replaceChildren(); count(); }
  script.oninput = invalidate;
  const runOnce = fn => async () => {
    if (busy) return;
    busy = true; count();
    try { await fn(); } catch (error) { invalidate(); reportProblem(error); } finally { busy = false; count(); }
  };
  check.onclick = runOnce(verify);
  function decide(r, mark) {
    marks[r.name] = mark;
    if (mark === 'fix' && !marked('fix').some(n => n !== r.name)) { const by = versionOf(mine, r); fixer.value = mine.by = people.some(m => m.id === by) ? by : people[0].id; }
    const next = mark !== 'fix' && following();
    if (next) mine.at = next.name;
    invalidate(); draw();
    if (mark === 'fix') view.querySelector('.changeNote')?.focus();
  }
  // Several answers to one question: take everything from one assistant, because parts of two solutions rarely fit.
  const authors = () => [...new Set(usable().flatMap(r => r.versions.filter(v => v.kind !== 'deleted').map(v => v.who)))].filter(who => !who.startsWith('@'));
  function takeWhole(who) {
    for (const r of usable()) { const has = r.versions.some(v => v.who === who && v.kind !== 'deleted'); if (has) mine.who[r.name] = who; marks[r.name] = has ? 'yes' : 'no'; }
    invalidate(); draw();
  }
  function passages(r) {
    pieces[r.name] ||= [];
    return r.conflicts.map((part, i) => {
      const names = Object.keys(part), seq = [...names.map(n => [n]), names, [...names].reverse()];
      return el('div', {}, el('h3', {}, '#' + (i + 1)), el('select', { onchange: e => { pieces[r.name][i] = e.target.value ? e.target.value.split(',') : []; invalidate(); draw(); } },
        options([['', '—'], ...seq.map(a => [a.join(','), a.map(versionName).join(' → ')])], pieces[r.name][i]?.join(',') || '')), ...names.map(n => el('div', {}, el('b', {}, versionName(n)), el('pre', { class: 'diff' }, part[n]))));
    });
  }
  function fileView(r) {
    const who = r.used || versionOf(mine, r), v = r.versions.find(x => x.who === who), kinds = { added: T.added, edited: T.edited, deleted: T.deleted }, mark = marks[r.name];
    const button = (name, label, title, style = '') => el('button', { type: 'button', class: style, title, 'aria-pressed': String(mark === name), onclick: () => decide(r, name) }, label);
    const yes = button('yes', r.versions.length > 1 ? T.approveBy(versionName(who)) : T.approveIt, '', 'primary push');
    yes.disabled = v?.kind === 'deleted' || !partsReady(r);
    return [el('div', { class: 'row' }, el('code', {}, r.name), el('span', { class: 'tag' }, kinds[r.versions[0].kind]), r.used ? el('span', { class: 'tag ok' }, T.inProject) : [r.collide && r.versions.length > 1 && el('span', { class: 'tag warn' }, pack.several ? T.oneEach : T.collide), r.unseen && el('span', { class: 'tag warn' }, T.unseen), v?.failed && el('span', { class: 'tag warn' }, T.unfinished)],
        r.versions.length > 1 && !r.used ? el('select', { class: 'push', 'aria-label': r.name, onchange: e => { mine.who[r.name] = e.target.value; if (marks[r.name] === 'yes') delete marks[r.name]; invalidate(); draw(); } },
          options([...(r.conflicts?.length ? [['@parts', T.assemble]] : []), ...r.versions.filter(x => x.who !== '@parts').map(x => [x.who, versionName(x.who)])], who)) : el('small', { class: 'push' }, versionName(who))),
      ...(who === '@parts' && r.conflicts?.length && !r.used ? passages(r) : [v.kind === 'deleted' ? el('p', { class: 'small' }, T.deleteSelf) : diffView(v.diff)]),
      canUse(r) && !locked && mark === 'fix' && el('textarea', { class: 'changeNote', rows: '2', maxlength: '4000', placeholder: T.changeNote, 'aria-label': T.changeNote, value: notes[r.name] || '', oninput: e => { notes[r.name] = e.target.value; } }),
      canUse(r) && !locked && el('div', { class: 'row decideFile' }, button('no', T.rejectIt, T.rejectTip), people.length > 0 && button('fix', T.askChange, ''),
        mark === 'fix' && undecided().length > 0 && el('button', { type: 'button', class: 'link', onclick: () => { mine.at = following().name; draw(); } }, T.nextFile), yes)].flat().filter(Boolean);
  }
  function draw() {
    const used = pack.files.filter(r => r.used).length, now = pack.files.find(r => r.name === mine.at) || undecided()[0] || pack.files[0], signs = { yes: '✓ ', no: '✕ ', fix: '✎ ' }, words = { yes: T.approveIt, no: T.rejectIt, fix: T.askChange };
    mine.at = now?.name || '';
    hint.textContent = used ? T.usedNow(used) : pack.several ? T.severalHint : T.changesHint;
    wholes.replaceChildren(...(pack.several && !locked && usable().length ? authors().map(who => el('button', { type: 'button', onclick: () => takeWhole(who) }, T.wholeOf(versionName(who)))) : []));
    tabs.replaceChildren(...pack.files.map(r => { const mark = r.used ? 'yes' : marks[r.name];
      return el('button', { type: 'button', class: 'chip ' + (mark || ''), 'aria-pressed': String(r === now), title: r.used ? T.inProject : words[mark] || '', onclick: () => { mine.at = r.name; draw(); } }, (signs[mark] || '') + r.name); }));
    tabs.hidden = pack.files.length < 2;
    view.replaceChildren(...(now ? fileView(now) : []));
    count();
  }
  go.onclick = runOnce(async () => {
    const yes = marked('yes'), no = marked('no'), fix = marked('fix'), empty = fix.find(n => !notes[n]?.trim());
    if (empty) { mine.at = empty; draw(); view.querySelector('.changeNote')?.focus(); return toast(T.changeNote); }
    if (fix.length) {
      if (!confirm([T.sendBack(fix.length), fix.join('\n'), member(fixer.value).name, T.sendBackNote].join('\n\n'))) return;
      const along = usable().filter(r => !marks[r.name] && !r.collide).map(r => r.name); // The helper sees the files that aren't decided yet, too.
      await operation(id, 'rework', { id: pack.id, picks: pickOf([...yes, ...fix, ...along]), pieces, notes: Object.fromEntries(fix.map(n => [n, notes[n].trim()])), approved: yes, rejected: no, member: fixer.value, confirm: true });
      reviewing.delete(pack.id); closeSheet(); return reload();
    }
    if (yes.length && pack.report !== undefined && verified !== JSON.stringify(selection()) && !await verify()) return;
    pack = inOrder(await api('tasks/' + id + '/use', { ...validation(), rejected: no }));
    for (const n of yes) delete marks[n];
    invalidate(); mine.at = ''; draw();
    toast(yes.length ? T.usedNow(yes.length) : T.turnedDown(no.length));
    if (!undecided().length) closeSheet();
    await reload();
  });
  fixer.replaceChildren(...options(people.map(m => [m.id, m.name]), mine.by || people[0]?.id));
  fixer.onchange = () => { mine.by = fixer.value; };
  draw(); report(pack.report, true);
  openSheet(T.changesHead, [hint, wholes, pack.approved === false && el('p', { class: 'warnline' }, T.notApproved), tabs, view, sending, testRow, diagnostics, pack.left.length > 0 && el('p', { class: 'small' }, T.leftOut(pack.left.slice(0, 12).join(T.comma))), el('div', { class: 'row foot' }, el('small', {}, pack.folder), go)], true, keeps);
}

// The three notes
const NOTES = { facts: 'list', card: 'relay', memo: 'brain' };
async function openNote(kind) {
  const task = kind === 'memo' ? '' : open?.id, what = el('p', { class: 'small' }, T[kind + 'What']), why = el('button', { type: 'button', class: 'link', onclick: () => { if (mayLeave()) guide(); } }, T.guideOpen);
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
  const line = el('small'), show = () => { line.textContent = note.id ? T.writtenBy(name(note.who), when(note.at)) : T.never; old.replaceChildren(...(note.versions.length > 1 ? [el('details', {}, el('summary', {}, `${T.versions} (${note.versions.length - 1})`), el('div', {}, note.versions.slice(1).map(v => el('section', { class: 'version' }, el('div', { class: 'row top' }, el('small', {}, T.writtenBy(name(v.who), when(v.at))), el('button', { type: 'button', onclick: () => { if (now() !== start && !confirm(T.unsavedAsk)) return; fill(v.value); from = v.id; } }, T.restore)), el('p', { class: 'pre small' }, preview(v.value))))))] : [])); };
  fill(note.value); show();
  const now = () => JSON.stringify(read()); let start = now();
  openSheet(T[kind], [what, line, kind==='card' && importCard(task,value=>{from=null;fill(value);}), box, el('div', { class: 'row' }, size, el('button', { type: 'button', class: 'primary push', onclick: act(async () => {
    const body = { value: read(), after: note.id, ...(from ? { from } : {}) }; note = kind === 'memo' ? await api('memory', body) : await api(`tasks/${task}/notes`, { ...body, kind }); from = null; fill(note.value); start = now(); show(); toast(T.saved); shown = ''; tick();
  }) }, T.save)), el('p', { class: 'small' }, kind === 'card' ? `${T.emptyCard} ${T.noKeys}` : T.noKeys), old, why], false, () => now() !== start);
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
  box.replaceChildren(...Object.entries(NOTES).map(([k, i]) => el('button', { type: 'button', class: have[k] ? 'full' : '', title: `${T[k]} · ${T[k + 'Sub']}`, 'aria-label': `${T[k]}, ${T[k + 'Sub']}`, onclick: act(() => openNote(k)) }, el('i', {}, icon(i)), el('b', {}, T[k]))));
  if (!memory.get('guide') && !sheet.open) guide(); // Once, right after the hub is unlocked
}
