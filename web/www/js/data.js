// Stammdaten: Spieler, Anlagen, Ordner und die Mehrfachauswahl der Anlagen im Filter
async function loadPlayers() {
  allPlayers = await api('players');
  entry.players = entry.players.filter(id => allPlayers.some(p => p.id === id));
  renderEntry();
  fillPlayerFilter();
  renderPlayerTable();
}
const enterable = () => allPlayers.filter(p => p.can_enter);          // für diese Spieler darf ich Runden erfassen
const isMine = p => p.access === 'own' || p.access === 'managed';
function playerTag(p) {
  if (p.access === 'own') return '<span class="tag gold">Du</span>';
  if (p.access === 'shared') return `<span class="tag">geteilt${p.owner && p.owner !== p.name ? ' von ' + esc(p.owner) : ''}</span>`;
  return p.access === 'recorded' ? '<span class="tag">von dir erfasst</span>' : '';
}
function renderPlayerTable() {
  const n = v => v || '–', fp = +$('fPlayer').value, list = fp ? allPlayers.filter(p => p.id === fp) : allPlayers;
  $('playerCount').textContent = fp ? `1 von ${allPlayers.length} (Filter)` : allPlayers.length ? allPlayers.length + ' Spieler' : '';
  $('playerTable').innerHTML = table(['Spieler', '#Runden', '#Turniere', ''], list.map(p =>
    `<tr data-pid="${p.id}" class="${p.id === playerSel ? 'sel' : ''}"><td>${esc(p.name)}${playerTag(p)}</td><td class="num">${n(p.rounds)}</td><td class="num">${n(p.tournaments)}</td>
     <td class="act">${p.can_edit ? `<button type="button" data-pedit="${p.id}">Bearbeiten</button>${p.access === 'own' ? '' : `<button type="button" class="danger" data-pdel="${p.id}">Löschen</button>`}` : ''}</td></tr>`),
    'Noch keine Spieler angelegt.');
}
function fillPlayerFilter() {
  const sel = $('fPlayer'), cur = sel.value || JSON.parse(localStorage.getItem('minigolfFilter') || '{}').fPlayer || '';
  const opt = p => `<option value="${p.id}">${esc(p.name)}</option>`, mine = allPlayers.filter(isMine), others = allPlayers.filter(p => !isMine(p));
  sel.innerHTML = '<option value="">Alle Spieler</option>' + (others.length
    ? `<option value="mine">Nur meine Spieler</option><optgroup label="Meine Spieler">${mine.map(opt).join('')}</optgroup><optgroup label="Mit mir geteilt">${others.map(opt).join('')}</optgroup>`
    : mine.map(opt).join(''));
  sel.value = [...sel.options].some(o => o.value === String(cur)) ? cur : '';
}
async function loadCourses(selectId) {
  courses = await api('courses');
  const opt = c => `<option value="${c.id}">${esc(c.name)}${c.location ? ' (' + esc(c.location) + ')' : ''} · ${c.holes} Bahnen</option>`;
  $('course').innerHTML = courses.length
    ? folderGroups().map(([f, cs]) => f ? `<optgroup label="${esc(f.name)}">${cs.map(opt).join('')}</optgroup>` : cs.map(opt).join('')).join('')
    : '<option value="">Noch keine Anlage vorhanden</option>';
  if (selectId) $('course').value = selectId;
  else if (courses.some(c => c.id == entry.course)) $('course').value = entry.course;
  setCourseSel(selCourses());   // nicht mehr vorhandene Anlagen aus der Auswahl entfernen
  renderCoursePicker();
  buildHoles();
}
// Ordner: [ [ordner|null, anlagen[]], ... ] – Ordner alphabetisch, Anlagen ohne Ordner zuletzt
async function loadFolders() {
  folders = await api('folders');
  const opts = '<option value="">Kein Ordner</option>' + folders.map(f => `<option value="${f.id}">${esc(f.name)}</option>`).join('');
  document.querySelectorAll('.folderSel').forEach(sel => { const v = sel.value; sel.innerHTML = opts; sel.value = folders.some(f => f.id == v) ? v : ''; });
}
function folderGroups(list = courses) {
  const g = folders.map(f => [f, list.filter(c => c.folder_id === f.id)]).filter(([, cs]) => cs.length);
  const rest = list.filter(c => !folders.some(f => f.id === c.folder_id));
  return rest.length ? [...g, [null, rest]] : g;
}

// --- Mehrfachauswahl Anlagen im Filter (Wert: kommagetrennte IDs, leer = alle) ---
const selCourses = () => $('fCourse').value.split(',').filter(Boolean).map(Number);
function setCourseSel(ids) {
  const valid = [...new Set(ids)].filter(id => courses.some(c => c.id === id));
  $('fCourse').value = valid.length && valid.length < courses.length ? valid.join(',') : '';
  $('fCourseBtn').textContent = courseSelLabel();
}
function courseSelLabel() {
  const ids = selCourses();
  if (!ids.length) return 'Alle Anlagen';
  const full = folders.filter(f => { const cs = courses.filter(c => c.folder_id === f.id); return cs.length && cs.every(c => ids.includes(c.id)); });
  const inFull = c => full.some(f => f.id === c.folder_id);
  const parts = [...full.map(f => 'Ordner ' + f.name), ...courses.filter(c => ids.includes(c.id) && !inFull(c)).map(c => c.name)];
  return parts.length <= 2 ? parts.join(', ') : `${ids.length} Anlagen`;
}
function renderCoursePicker() {
  const ids = selCourses(), all = !ids.length;
  const words = norm($('fCourseSearch').value).split(/\s+/).filter(Boolean);
  const hit = (c, f) => words.every(w => norm(`${c.name} ${c.location || ''} ${f ? f.name : ''}`).includes(w));
  const on = c => all || ids.includes(c.id);
  const html = folderGroups().map(([f, cs]) => {
    const shown = cs.filter(c => hit(c, f));
    if (!shown.length) return '';
    const n = cs.filter(on).length;
    const head = f ? `<label class="fold"><input type="checkbox" data-folder="${f.id}" ${n === cs.length ? 'checked' : ''} ${n && n < cs.length ? 'data-mixed="1"' : ''}>${esc(f.name)}<span class="muted">${cs.length}</span></label>` : (folders.length ? '<label class="fold" style="cursor:default">Ohne Ordner</label>' : '');
    return head + shown.map(c => `<label class="${f ? 'sub' : ''}"><input type="checkbox" data-cid="${c.id}" ${on(c) ? 'checked' : ''}>${esc(c.name)}${c.location ? ` <span class="muted">${esc(c.location)}</span>` : ''}</label>`).join('');
  }).join('');
  $('fCourseList').innerHTML = html || '<div class="empty" style="padding:6px 4px">Keine Anlage gefunden.</div>';
  $('fCourseList').querySelectorAll('[data-mixed]').forEach(i => i.indeterminate = true);
}
function courseFilterChanged() { saveFilters(); renderCoursePicker(); reload(); }
$('fCourseBtn').addEventListener('click', e => {
  e.preventDefault();
  const open = $('fCoursePop').classList.toggle('hidden') === false;
  if (open) { $('fCourseSearch').value = ''; renderCoursePicker(); if (matchMedia('(min-width: 641px)').matches) $('fCourseSearch').focus(); }
});
$('fCourseSearch').addEventListener('input', renderCoursePicker);
$('fCourseAll').addEventListener('click', () => { setCourseSel([]); courseFilterChanged(); });
$('fCourseDone').addEventListener('click', () => $('fCoursePop').classList.add('hidden'));
$('fCourseList').addEventListener('change', e => {
  const t = e.target, cur = selCourses().length ? selCourses() : courses.map(c => c.id);
  let ids;
  if (t.dataset.folder) {
    const fc = courses.filter(c => c.folder_id == t.dataset.folder).map(c => c.id);
    ids = t.checked ? [...cur, ...fc] : cur.filter(id => !fc.includes(id));
  } else {
    const id = +t.dataset.cid;
    ids = t.checked ? [...cur, id] : cur.filter(x => x !== id);
  }
  if (!ids.length) { msg('Mindestens eine Anlage muss ausgewählt bleiben.', false, 'gmsg'); return renderCoursePicker(); }
  gmsg(''); setCourseSel(ids); courseFilterChanged();
});
document.addEventListener('click', e => { if (!$('fCourseBox').contains(e.target)) $('fCoursePop').classList.add('hidden'); });

function buildHoles(e) {
  const id = +$('course').value || null;
  if (id !== entry.course) {
    if (e && entry.players.some(hasScores) && !confirm('Beim Wechsel der Anlage werden die eingetragenen Schläge verworfen. Fortfahren?'))
      return void ($('course').value = entry.course);
    entry.course = id; entry.scores = {}; delete entry.hole;
  }
  renderEntry();
}
const holeLabel = (c, n) => c?.hole_names?.[n - 1] ? `${n} · ${c.hole_names[n - 1]}` : String(n);
function nameInputs(box, count, names = []) {
  const old = [...$(box).querySelectorAll('input')].map(i => i.value);
  $(box).innerHTML = Array.from({ length: count }, (_, i) =>
    `<label><span>Bahn ${i + 1}</span><input maxlength="60" placeholder="Name (optional)" value="${esc(names[i] ?? old[i] ?? '')}"></label>`).join('');
}
const namesOf = box => [...$(box).querySelectorAll('input')].map(i => i.value.trim());
