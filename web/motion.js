'use strict';
// Movement from the original AI Collaborator: the round table, the relay track, the sliding choice and the theme that opens from the click.
const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
const SVG = 'http://www.w3.org/2000/svg';
const shape = (tag, props) => { const n = document.createElementNS(SVG, tag); for (const k in props) n.setAttribute(k, props[k]); return n; };

// Theme: the new colors open out from the place that was clicked.
function turnTheme(value, at) {
  const root = document.documentElement;
  const apply = () => { root.dataset.turning = ''; root.dataset.theme = value; void root.offsetHeight; delete root.dataset.turning; drawThemeIcon(); };
  if (!at || still() || !document.startViewTransition) return apply();
  // A key press has no position, so the circle starts from the button itself.
  const r = at.currentTarget.getBoundingClientRect(), x = at.clientX || r.left + r.width / 2, y = at.clientY || r.top + r.height / 2;
  const far = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
  document.startViewTransition(apply).ready.then(() => root.animate(
    { clipPath: [`circle(0 at ${x}px ${y}px)`, `circle(${far}px at ${x}px ${y}px)`] },
    { duration: 500, easing: 'cubic-bezier(.3,0,.2,1)', pseudoElement: '::view-transition-new(root)' })).catch(() => {});
}
function drawThemeIcon() {
  const night = document.documentElement.dataset.theme === 'dark', s = shape('svg', { viewBox: '0 0 24 24', width: 19, height: 19, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.8, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' });
  s.append(shape('path', { d: night ? 'M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4' : 'M20.5 14.3A8.7 8.7 0 1 1 9.7 3.5a7 7 0 0 0 10.8 10.8Z' }));
  document.querySelector('#theme').replaceChildren(s);
}

// The highlight slides from the last choice to the new one.
function moveSlide(box) {
  const slide = box.querySelector('.slide'), on = box.querySelector('[aria-pressed=true],[aria-current=page]');
  if (!on?.offsetWidth) return;
  Object.assign(slide.style, { width: on.offsetWidth + 'px', height: on.offsetHeight + 'px', transform: `translate(${on.offsetLeft}px,${on.offsetTop}px)` });
  if (!slide.classList.contains('ready')) requestAnimationFrame(() => slide.classList.add('ready')); // The first position is set without moving.
}

// The round table: who takes part, and who hands over to whom. Seats sit on a 760 by 250 canvas.
function formation(mode, names, rounds) {
  const at = {}, wires = []; let you = null;
  const row = (y, arch = 0) => names.forEach((a, i) => { const t = names.length === 1 ? 0 : i / (names.length - 1) * 2 - 1; at[a] = [380 + t * Math.min(300, 95 * (names.length - 1)), y + arch * t * t]; });
  if (mode === 'solo') { you = [250, 115]; at[names[0]] = [510, 115]; wires.push(['', names[0], ''], [names[0], '', 'late']); }
  else if (mode === 'review') { at[names[0]] = [230, 115]; at[names[1]] = [530, 115]; wires.push([names[0], names[1], ''], [names[1], names[0], 'late']); }
  else if (mode === 'parallel') { at[names[0]] = [380, 34]; names.slice(1).forEach((a, i, all) => { at[a] = [380 + (all.length === 1 ? 0 : i / (all.length - 1) * 2 - 1) * 95 * (all.length - 1), 150]; wires.push([names[0], a, ''], [a, names[0], 'late']); }); }
  else if (mode === 'custom') { row(95); names.slice(1).forEach((a, i) => wires.push([names[i], a, ['', 'late', 'later'][i % 3]])); }
  else if (mode === 'compare') { you = [380, 34]; row(150); names.forEach(a => wires.push(['', a, ''])); }
  else { row(62, 62); names.slice(1).forEach((a, i) => wires.push([names[i], a, ['', 'late', 'later'][i % 3]])); if (rounds > 1) wires.push([names.at(-1), names[0], 'later']); }
  return { at, wires, you };
}
function table(people, words, choose) {
  const box = el('div', { class: 'orbit arriving' }), wiresBox = shape('svg', { class: 'wires', 'aria-hidden': 'true' }), me = el('span', { class: 'seat you' }, el('span', {}, words.you));
  const seats = new Map(people.map(m => { const b = el('button', { class: 'seat', type: 'button', onclick: () => choose(m.id) }, el('span', { 'aria-hidden': 'true' }, initials(m.name)), el('small', {}, m.name)); if (m.color) b.style.setProperty('--fg', m.color); return [m.id, b]; }));
  box.append(wiresBox, me, ...seats.values());
  let last = '', now = null;
  const draw = () => {
    const w = box.clientWidth, h = box.clientHeight;
    if (!w || !now) return;
    const { mode, names, rounds } = now, { at, wires, you } = formation(mode, names, rounds), small = w < 560, bench = people.map(m => m.id).filter(id => !at[id]);
    const room = bench.length ? h - (small ? 86 : 104) : h; // The names stay above those who wait below.
    const spot = ([x, y]) => [x * w / 760, Math.min(y / 250 * h, room)], size = small ? .74 : 1, gap = Math.min(small ? 58 : 88, (w - 20) / Math.max(1, bench.length));
    const place = (n, x, y, scale) => { n.style.transform = `translate(${x - 30}px,${y - 30}px) scale(${scale})`; };
    for (const [id, n] of seats) {
      const i = bench.indexOf(id), open = ['compare', 'discuss', 'parallel'].includes(mode), leave = i < 0 && open && names.length > 2, act = mode !== 'custom' && (i >= 0 || leave);
      n.classList.toggle('bench', i >= 0); n.disabled = !act; n.tabIndex = act ? 0 : -1;
      n.title = i < 0 ? leave ? words.leave : '' : mode === 'custom' ? '' : open ? words.join : words.lead;
      if (i < 0) place(n, ...spot(at[id]), size); else place(n, w / 2 + (i - (bench.length - 1) / 2) * gap, h - 32, small ? .46 : .52);
    }
    me.classList.toggle('out', !you); if (you) place(me, ...spot(you), size);
    wiresBox.setAttribute('viewBox', `0 0 ${w} ${h}`);
    wiresBox.replaceChildren(...wires.flatMap(([a, b, late]) => {
      const [x1, y1] = spot(at[a] || you), [x2, y2] = spot(at[b] || you), len = Math.hypot(x2 - x1, y2 - y1) || 1;
      const bend = wires.some(r => r[0] === b && r[1] === a) ? Math.min(34, len / 6) : len > 400 ? -60 : 14;
      const d = `M${x1} ${y1}Q${(x1 + x2) / 2 + (y2 - y1) / len * bend} ${(y1 + y2) / 2 - (x2 - x1) / len * bend} ${x2} ${y2}`, spark = shape('path', { class: 'spark ' + late, pathLength: 100, d });
      spark.style.setProperty('--fg', people.find(m => m.id === a)?.color || 'var(--brand)');
      return [shape('path', { class: 'wire', d }), spark];
    }));
    const sign = JSON.stringify([Object.keys(at), wires]);
    if (last && last !== sign && !still()) wiresBox.animate([{ opacity: 0 }, { opacity: 0, offset: .4 }, { opacity: 1 }], 500);
    last = sign;
  };
  new ResizeObserver(draw).observe(box);
  setTimeout(() => box.classList.remove('arriving'), 60); // Seats start in place. Only later changes move them.
  return { box, set(value) { now = value; draw(); } };
}

// The relay: every step of this round, and where it stands.
function relaySteps(t) {
  const turn = Math.max(...t.messages.map(m => m.turn)), rows = t.messages.filter(m => m.turn === turn && m.who !== 'user');
  const steps = rows.map(m => ({ who: m.who, role: m.role, state: { done: 'done', running: 'now' }[m.status] || 'bad', activity:t.activity?.[m.id] })), { mode, members, rounds, summary } = t.setup;
  if (t.status !== 'running') return steps;
  // Quoted replies run separately from the conversation's usual workflow.
  const layout = t.layouts?.[turn];
  if (layout?.mode === 'direct') {
    const request = t.messages.find(m => m.turn === turn && m.who === 'user');
    for (const who of layout.members) if (!rows.some(m => (m.info?.replaces || m.who) === who))
      steps.push({who, role:request?.info?.action === 'reply' ? 'answer' : 'review', state:'wait'});
    return steps;
  }
  if (mode === 'compare') {
    for (const who of members) if(!t.setup.dropped?.includes(who) && !rows.some(m=>(m.info?.replaces||m.who)===who)) steps.push({who,role:'answer',state:'wait'});
  }
  if (mode === 'review' && !t.setup.draft_only && rows.at(-1)?.role === 'answer') steps.push({ who: members[1], role: 'review', state: 'wait' });
  if (mode === 'discuss' && !rows.some(m=>m.info?.early)) for (let i = rows.filter(m => m.role === 'answer').length; i < members.length * rounds; i++) steps.push({ who: members[i % members.length], role: 'answer', state: 'wait' });
  if (mode === 'parallel' && steps[0]?.state !== 'bad') {
    const step = rows.at(-1)?.info?.step;
    const batch = rows.filter(m => m.info?.step === step);
    if (!batch.some(m => m.role === 'review')) {
      for (const who of members.slice(1)) if (!batch.some(m => m.role === 'answer' && (m.info?.replaces || m.who) === who))
        steps.push({ who, role: 'answer', state: 'wait' });
      steps.push({ who: members[0], role: 'review', state: 'wait' });
    }
  }
  if (mode === 'custom') for (const s of t.setup.steps.slice(rows.length)) steps.push({ who: s.who, role: 'step', state: 'wait' });
  if (summary && ['compare', 'discuss'].includes(mode) && !rows.some(m => m.role === 'summary')) steps.push({ who: summary, role: 'summary', state: 'wait' });
  return steps;
}
let relayFor = '', relayTimer = 0;
function relay(t, words) {
  const box = document.querySelector('#relay'), list = box.firstElementChild, steps = t ? relaySteps(t) : [], show = steps.length > 1 && t.status === 'running';
  if (!show) {
    if (!t || relayFor !== t.id || box.hidden || still()) { clearTimeout(relayTimer); relayTimer = 0; box.hidden = true; relayFor = ''; return; }
    if (!relayTimer) relayTimer = setTimeout(() => { box.classList.add('away'); relayTimer = setTimeout(() => { relayTimer = 0; box.hidden = true; }, 400); }, 1800); // The last leg turns green first.
  } else { clearTimeout(relayTimer); relayTimer = 0; box.classList.remove('away'); box.hidden = false; }
  if (relayFor !== t.id) list.replaceChildren();
  relayFor = t.id;
  steps.forEach((s, i) => {
    const m = member(s.who); let leg = list.children[i];
    if (!leg || leg.dataset.who !== s.who) { const fresh = el('li', { 'data-who': s.who }, face(m), el('b', {}, m.name), el('span')); if (m.color) fresh.style.setProperty('--fg', m.color); if (leg) leg.replaceWith(fresh); else list.append(fresh); leg = fresh; }
    leg.className = 'leg ' + s.state; leg.lastElementChild.textContent = s.state==='wait'?T.queued:s.activity ? T[s.activity.state] : words[s.role];
  });
  while (list.children.length > steps.length) list.lastElementChild.remove();
  box.classList.toggle('dense', steps.length > 6);
  const at = list.querySelector('.now,.bad');
  if (at) list.scrollTo({ left: at.offsetLeft - list.clientWidth / 2 + at.offsetWidth / 2, behavior: still() ? 'auto' : 'smooth' });
}
