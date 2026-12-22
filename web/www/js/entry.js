// Runde erfassen (mehrere Spieler, Entwurf bleibt bei Neuladen erhalten) ---
const entry = Object.assign({ course: null, group: null, players: [], scores: {}, date: '', note: '', kind: 'training' },
  JSON.parse(localStorage.getItem('minigolfEntry') || '{}'));
const saveEntry = () => localStorage.setItem('minigolfEntry', JSON.stringify(entry));
const entryCourse = () => courses.find(c => c.id === entry.course);
const scoreOf = pid => entry.scores[pid] || [];
const hasScores = pid => scoreOf(pid).some(Boolean);
const KIND_LABEL = { training: 'Training', turnier: 'Turnier' };
function renderKind() {
  $('kindSel').querySelectorAll('button').forEach(b => { const on = b.dataset.kind === entry.kind; b.classList.toggle('on', on); b.setAttribute('aria-checked', on); });
}
$('kindSel').addEventListener('click', e => {
  const b = e.target.closest('[data-kind]'); if (!b) return;
  e.preventDefault(); entry.kind = b.dataset.kind;
  if (entry.kind !== 'turnier') entry.tournament = null;
  renderEntry();
});
// --- Turnier beim Erfassen ---
const entryTour = () => entry.kind === 'turnier' && entry.tournament ? tournaments.find(t => t.id === entry.tournament.id) : null;
const tourDone = (t, pid, n) => t.done.includes(`${pid}:${n}`);
const tourNeed = (t, pid) => t.player_rounds?.[pid] || t.round_count;   // Rundenzahl dieses Teilnehmers
const roundComplete = (t, n) => t.player_ids.every(pid => tourNeed(t, pid) < n || tourDone(t, pid, n));
const tourComplete = t => t.entered >= t.required;
function selectTourRound(t, n) {
  if (n == null) n = Array.from({ length: t.round_count }, (_, i) => i + 1).find(r => !roundComplete(t, r));
  if (n == null) return false;
  entry.tournament = { id: t.id, round: n }; entry.group = t.group_id;
  entry.players = t.enter_ids.filter(pid => tourNeed(t, pid) >= n && !tourDone(t, pid, n));
  for (const k of Object.keys(entry.scores)) if (!entry.players.includes(+k)) delete entry.scores[k];
  if (entry.course !== t.course_id) { entry.course = t.course_id; entry.scores = {}; delete entry.hole; $('course').value = t.course_id; }
  // Datum: schon in dieser Runde verwendet > heute (falls im Zeitraum) > Turnierbeginn
  const used = t.round_dates?.[n], today = iso(new Date());
  entry.date = $('date').value = used || (today >= t.played_on && today <= tourEnd(t) ? today : t.played_on);
  return true;
}
function renderTourRow() {
  const isT = entry.kind === 'turnier';
  $('tourRow').classList.toggle('hidden', !isT);
  if (tournamentsLoaded && entry.tournament && !entryTour()) entry.tournament = null;   // Turnier gelöscht
  const t = entryTour();
  const list = tournaments.filter(x => x.enter_ids.length && !tourComplete(x) || x.id === t?.id);
  $('tourSel').innerHTML = '<option value="">Ohne Turnier (einzelne Turnierrunde)</option>' +
    list.map(x => `<option value="${x.id}">${esc(x.name)} · ${tourSpan(x)} · ${esc(x.course)}</option>`).join('');
  $('tourSel').value = t ? t.id : '';
  $('tourRoundWrap').classList.toggle('hidden', !t);
  $('course').disabled = !!t; $('scanOpen').disabled = !courses.length;
  $('date').min = t ? t.played_on : ''; $('date').max = t ? tourEnd(t) : '';
  if (t) {
    $('tourRound').innerHTML = Array.from({ length: t.round_count }, (_, i) =>
      `<option value="${i + 1}">Runde ${i + 1}${roundComplete(t, i + 1) ? ' (vollständig)' : ''}</option>`).join('');
    $('tourRound').value = entry.tournament.round;
  }
}
$('tourSel').addEventListener('change', () => {
  const t = tournaments.find(x => x.id == $('tourSel').value);
  if (entry.players.some(hasScores) && !confirm('Die eingetragenen Schläge werden verworfen. Fortfahren?')) return renderTourRow();
  entry.scores = {}; delete entry.hole;
  if (!t) entry.tournament = null;
  else if (!selectTourRound(t)) { entry.tournament = null; msg('Dieses Turnier ist bereits vollständig erfasst.'); }
  renderEntry();
});
$('tourRound').addEventListener('change', () => {
  const t = entryTour(); if (!t) return;
  selectTourRound(t, +$('tourRound').value); renderEntry();
});

// --- Gruppe: Was hier eingetragen wird, sehen alle Mitglieder; ein Turnier bringt seine Gruppe mit ---
const entryGroup = () => { const t = entryTour(); return t ? t.group_id : entry.group; };
const entryChoice = () => enterable(entryGroup());
function setEntryGroup(gid) {       // kleine Gruppen: alle Mitglieder sind schon ausgewählt
  entry.group = gid || null;
  const ids = enterable(entry.group).map(p => p.id), begun = entry.players.filter(id => ids.includes(id) && hasScores(id));
  entry.players = begun.length ? begun : entry.group && ids.length <= 6 ? ids : ids.filter(id => id === me.player_id);
  for (const k of Object.keys(entry.scores)) if (!entry.players.includes(+k)) delete entry.scores[k];
}
$('entryGroup').addEventListener('change', () => {
  const gid = +$('entryGroup').value || null, ids = enterable(gid).map(p => p.id);
  if (entry.players.some(id => hasScores(id) && !ids.includes(id)) && !confirm('Die Schläge der Spieler, die nicht dazugehören, werden verworfen. Fortfahren?')) return renderEntryGroup();
  setEntryGroup(gid); renderEntry();
});
function renderEntryGroup() {
  if (sharingLoaded && entry.group && !sharing.groups.some(g => g.id === entry.group)) entry.group = null;     // ausgetreten oder aufgelöst
  const gid = entryGroup();
  $('entryGroupRow').classList.toggle('hidden', !sharing.groups.length);
  $('entryGroup').innerHTML = groupOptions(); $('entryGroup').value = gid || ''; $('entryGroup').disabled = !!entryTour();
  $('entryGroupHint').textContent = gid ? 'Alle Mitglieder sehen diese Runde.' : 'Nur du siehst diese Runde.';
}

const entryEmpty = c => !entryChoice().length ? 'Mit diesem Konto ist kein Spieler verknüpft.' + (isAdmin() ? '<br><button type="button" style="margin-top:10px" data-mkplayer>Mit diesem Konto spielen</button>' : ' Ein Admin kann das unter „Benutzer“ ändern.')
  : !c ? 'Bitte eine Anlage wählen.' : 'Bitte mindestens einen Spieler auswählen.';
function renderEntry() {
  renderKind();
  renderTourRow();
  renderEntryGroup();
  const t = entryTour(), tr = t && entry.tournament.round;
  if (t) entry.players = entry.players.filter(pid => t.enter_ids.includes(pid) && tourNeed(t, pid) >= tr && !tourDone(t, pid, tr));
  const own = entryChoice();
  if (allPlayers.length && (sharingLoaded || !entry.group)) entry.players = entry.players.filter(id => own.some(p => p.id === id));
  const g = sharing.groups.find(x => x.id === entryGroup()), choice = t ? own.filter(p => t.enter_ids.includes(p.id)) : own;
  if (!t && !g && own.length === 1) entry.players = [own[0].id];        // nur ich selbst: nichts auszuwählen
  $('pickBox').classList.toggle('hidden', !g && choice.length < 2);
  $('courseMore').classList.toggle('hidden', !!t);
  const fixed = p => t && (tourNeed(t, p.id) < tr ? `spielt nur ${tourNeed(t, p.id)}` : tourDone(t, p.id, tr) ? 'erfasst' : '');
  const open = choice.filter(p => !fixed(p));                          // Mitglieder ohne Spieler stehen zur Erklärung mit dabei
  $('pickHint').textContent = open.length ? `${entry.players.length} von ${open.length}` : '';
  $('pickAll').classList.toggle('hidden', open.length < 3);
  $('playerPick').innerHTML = choice.map(p => whoRow(p, entry.players.includes(p.id), fixed(p))).join('') +
    (g && !t ? g.members.filter(m => !m.player_id).map(m => whoRow(m, false, 'Konto ohne Spieler')).join('') : '');
  const c = entryCourse(), ps = entryPlayers();   // feste Reihenfolge der Spielerliste
  if (!c || !ps.length) {
    $('scoreT').innerHTML = `<tr><td class="empty" style="position:static;white-space:normal;max-width:none">${entryEmpty(c)}</td></tr>`;
    renderPad(); saveEntry(); return;
  }
  const rows = Array.from({ length: c.holes }, (_, h) =>
    `<tr><td><b>${h + 1}</b>${c.hole_names?.[h] ? `<span class="hn">${esc(c.hole_names[h])}</span>` : ''}</td>` +
    ps.map(p => { const v = scoreOf(p.id)[h] || '';
      return `<td><input type="text" inputmode="numeric" pattern="[1-7]" autocomplete="off" enterkeyhint="next" data-pid="${p.id}" data-h="${h}" value="${v}"
               class="${v === 1 ? 'ace' : ''}" aria-label="${esc(p.name)}, Bahn ${h + 1}"></td>`; }).join('') + '</tr>').join('');
  $('scoreT').innerHTML = `<thead><tr><th>Bahn<span class="sum">Gesamt</span></th>${ps.map(p =>
      `<th title="${esc(p.name)}"><span class="pn">${esc(p.name)}</span><span class="total" data-total="${p.id}"></span></th>`).join('')}</tr></thead>
    <tbody>${rows}</tbody>`;
  updateTotals(); renderPad(); saveEntry(); fitScore();
}
// PC: Zeilenhöhe so wählen, dass alle Bahnen ohne Scrollen ins Fenster passen
const wideMQ = matchMedia('(min-width: 900px)');
function fitScore() {
  const t = $('scoreT'), box = t.parentElement;
  if (mobileMode || !wideMQ.matches || !box.offsetParent) { t.style.removeProperty('--rowh'); box.style.maxHeight = ''; return; }
  const rows = t.tBodies[0]?.rows.length || 0; if (!rows) return;
  const avail = innerHeight - (box.getBoundingClientRect().top + scrollY) - 16, head = t.tHead?.offsetHeight || 0;
  t.style.setProperty('--rowh', Math.max(22, Math.min(42, Math.floor((avail - head - 2) / rows) - 1)) + 'px');
  box.style.maxHeight = Math.max(avail, 320) + 'px';   // sehr kleines Fenster: Tabelle scrollt notfalls in sich
}
addEventListener('resize', () => { clearTimeout(fitScore.t); fitScore.t = setTimeout(fitScore, 100); });
function updateTotals() {
  document.querySelectorAll('#scoreT [data-total]').forEach(el => {
    const s = scoreOf(+el.dataset.total), n = s.filter(Boolean).length;
    el.textContent = s.reduce((a, b) => a + (b || 0), 0);
    el.title = `${n} von ${entryCourse()?.holes ?? 0} Bahnen`;
  });
}
// Runde auf einer bestimmten Anlage beginnen (Knöpfe mit data-play)
document.addEventListener('click', e => {
  const id = +e.target.closest('[data-play]')?.dataset.play; if (!id) return;
  if ((id !== entry.course || entry.tournament) && entry.players.some(hasScores)) {
    if (!confirm('Unter „Runde erfassen“ sind noch nicht gespeicherte Schläge. Verwerfen?')) return;
    entry.scores = {}; delete entry.hole;
  }
  if (entry.tournament) { entry.tournament = null; entry.kind = 'training'; }
  if (entry.group && !entry.players.some(hasScores)) setEntryGroup(null);
  if (id !== entry.course) { entry.course = id; entry.scores = {}; delete entry.hole; }
  $('course').value = id; renderEntry(); showTab('entry');
});
// Admin-Konto ohne Spieler: auf Wunsch einen anlegen
document.addEventListener('click', async e => {
  if (!e.target.closest('[data-mkplayer]')) return;
  try { await put('users/' + me.id, { player_id: 'new' }); me = await api('me'); await loadPlayers(); entry.players = [me.player_id]; renderEntry(); await reload(); }
  catch (err) { gmsg(err.message); msg(err.message, false); }
});
function clearEntry(keepPlayers = true) {
  entry.scores = {}; delete entry.hole; entry.note = ''; $('note').value = '';
  entry.date = $('date').value = iso(new Date());
  if (!keepPlayers) entry.players = [];
  renderEntry();
}

// --- Handy-Modus: pro Gerät gespeichert, größere Tasten, Eingabe Bahn für Bahn ---
let mobileMode = localStorage.getItem('minigolfMobile') === '1', padTimer = null, wakeLock = null;
function applyMode() {
  document.body.classList.toggle('mobile', mobileMode);
  $('inputSel').querySelectorAll('button').forEach(b => { const on = (b.dataset.input === 'mobile') === mobileMode; b.classList.toggle('on', on); b.setAttribute('aria-checked', on); });
  wake();
}
function setMode(on) {
  mobileMode = on; localStorage.setItem('minigolfMobile', on ? '1' : '0');
  applyMode(); renderEntry();
  if (!on) focusEntry();
}
$('inputSel').addEventListener('click', e => {
  const b = e.target.closest('[data-input]'); if (b) setMode(b.dataset.input === 'mobile');
});
// Bildschirm im Erfassen-Tab nicht abschalten lassen (sofern der Browser es unterstützt)
async function wake() {
  const want = mobileMode && !document.hidden && !document.querySelector('.tab[data-tab="entry"]').classList.contains('hidden');
  try {
    if (want && !wakeLock && navigator.wakeLock) {
      wakeLock = await navigator.wakeLock.request('screen');
      wakeLock.addEventListener('release', () => { wakeLock = null; });
    } else if (!want && wakeLock) { const w = wakeLock; wakeLock = null; await w.release(); }
  } catch { wakeLock = null; }
}
document.addEventListener('visibilitychange', wake);
const entryPlayers = () => entryChoice().filter(p => entry.players.includes(p.id));
const holeFull = (h, ps) => ps.every(p => scoreOf(p.id)[h]);
function renderPad() {
  const box = $('padBox'); if (!mobileMode) { box.innerHTML = ''; return; }
  const c = entryCourse(), ps = entryPlayers();
  if (!c || !ps.length) { box.innerHTML = `<div class="empty padempty">${entryEmpty(c)}</div>`; return; }
  const all = Array.from({ length: c.holes }, (_, i) => i);
  if (!(entry.hole >= 0 && entry.hole < c.holes)) entry.hole = all.find(i => !holeFull(i, ps)) ?? 0;
  const h = entry.hole, next = ps.find(p => !scoreOf(p.id)[h])?.id;
  const strip = all.map(i => { const n = ps.filter(p => scoreOf(p.id)[i]).length;
    return `<button type="button" data-hole="${i}" class="${i === h ? 'cur ' : ''}${n === ps.length ? 'full' : n ? 'part' : ''}" aria-label="Bahn ${i + 1}">${i + 1}</button>`; }).join('');
  const cards = ps.map(p => { const s = scoreOf(p.id), v = s[h] || 0, tot = s.reduce((a, b) => a + (b || 0), 0), cnt = s.filter(Boolean).length;
    return `<div class="padp${p.id === next ? ' next' : ''}${v ? ' set' : ''}" data-pid="${p.id}">
      <div class="padph"><span class="pn">${esc(p.name)}</span><span class="pt">${tot}<small> · ${cnt}/${c.holes} Bahnen</small></span></div>
      <div class="keys" role="group" aria-label="${esc(p.name)}, Bahn ${h + 1}">${[1, 2, 3, 4, 5, 6, 7].map(k =>
        `<button type="button" data-k="${k}" class="${k === v ? 'on' : ''}${k === 1 ? ' one' : ''}" aria-pressed="${k === v}">${k}</button>`).join('')}</div></div>`; }).join('');
  const done = all.every(i => holeFull(i, ps));
  box.innerHTML = `<div class="padnav"><button type="button" class="ghost" data-step="-1" ${h ? '' : 'disabled'}>Zurück</button>
      <div class="padhole"><b>Bahn ${h + 1}</b><span>von ${c.holes}</span>${c.hole_names?.[h] ? `<em>${esc(c.hole_names[h])}</em>` : ''}</div>
      <button type="button" class="ghost" data-step="1" ${h < c.holes - 1 ? '' : 'disabled'}>Weiter</button></div>
    <div class="padstrip">${strip}</div>${done ? '<div class="paddone">Alle Bahnen erfasst – Runde jetzt speichern.</div>' : ''}<div class="padcards">${cards}</div>`;
  const st = box.querySelector('.padstrip'), cur = st.querySelector('.cur');
  st.scrollLeft = cur.offsetLeft - (st.clientWidth - cur.offsetWidth) / 2;
}
function padGo(h) {
  const c = entryCourse(); if (!c) return;
  clearTimeout(padTimer);
  entry.hole = Math.min(Math.max(h, 0), c.holes - 1); saveEntry(); renderPad();
  const r = $('padBox').getBoundingClientRect();
  if (r.top < 0) scrollBy({ top: r.top - 10, behavior: 'smooth' });
}
$('padBox').addEventListener('click', e => {
  const c = entryCourse(); if (!c) return;
  const stp = e.target.closest('[data-step]'), hb = e.target.closest('[data-hole]'), kb = e.target.closest('[data-k]');
  if (stp) return padGo(entry.hole + +stp.dataset.step);
  if (hb) return padGo(+hb.dataset.hole);
  if (!kb) return;
  const ps = entryPlayers(), pid = +kb.closest('[data-pid]').dataset.pid, h = entry.hole, k = +kb.dataset.k;
  const was = holeFull(h, ps), s = (entry.scores[pid] ||= Array(c.holes).fill(0));
  s[h] = s[h] === k ? 0 : k;                       // gleiche Taste erneut: Eintrag löschen
  const inp = $('scoreT').querySelector(`input[data-pid="${pid}"][data-h="${h}"]`);
  if (inp) { inp.value = s[h] || ''; inp.classList.toggle('ace', s[h] === 1); }
  updateTotals(); saveEntry(); renderPad();
  if (!was && holeFull(h, ps) && h < c.holes - 1) {   // Bahn komplett: kurz zeigen, dann zur nächsten
    clearTimeout(padTimer);
    padTimer = setTimeout(() => { if (entry.hole === h && holeFull(h, entryPlayers())) padGo(h + 1); }, 450);
  }
});
// Wischen nach links/rechts wechselt die Bahn
let swipe = null;
$('padBox').addEventListener('touchstart', e => {
  swipe = e.target.closest('.padstrip') || e.touches.length > 1 ? null : { x: e.touches[0].clientX, y: e.touches[0].clientY };
}, { passive: true });
$('padBox').addEventListener('touchend', e => {
  if (!swipe) return;
  const dx = e.changedTouches[0].clientX - swipe.x, dy = e.changedTouches[0].clientY - swipe.y; swipe = null;
  if (Math.abs(dx) > 60 && Math.abs(dy) < 40) padGo(entry.hole + (dx < 0 ? 1 : -1));
}, { passive: true });

$('course').addEventListener('change', buildHoles);
$('playerPick').addEventListener('click', e => {
  const b = e.target.closest('[data-pid]'); if (!b) return;
  const id = +b.dataset.pid, i = entry.players.indexOf(id);
  if (i >= 0) {
    if (hasScores(id) && !confirm('Für diesen Spieler sind bereits Schläge eingetragen. Trotzdem entfernen?')) return;
    entry.players.splice(i, 1); delete entry.scores[id];
  } else entry.players.push(id);
  renderEntry();
});
$('pickAll').addEventListener('click', e => {
  const all = e.target.closest('[data-pickall]')?.dataset.pickall; if (all == null) return;
  if (!all && entry.players.some(hasScores) && !confirm('Die eingetragenen Schläge werden verworfen. Fortfahren?')) return;
  if (!all) entry.scores = {};
  entry.players = all ? [...$('playerPick').querySelectorAll('[data-pid]')].map(b => +b.dataset.pid) : [];
  renderEntry();
});
// --- Tabelleneingabe (PC): Felder liegen zeilenweise im DOM, n Spieler je Zeile ---
const cells = () => [...$('scoreT').querySelectorAll('tbody input')];
const coarsePointer = matchMedia('(pointer: coarse)');
let lastCell = null;
function setCell(t, v) {
  const pid = +t.dataset.pid, c = entryCourse();
  (entry.scores[pid] ||= Array(c.holes).fill(0))[+t.dataset.h] = v;
  t.value = v || ''; t.classList.toggle('ace', v === 1);
}
function goCell(el) { if (el) { el.focus({ preventScroll: true }); keepVisible(el); } }
// nächstes/vorheriges Feld: immer nach unten, also erst die ganze Runde eines Spielers, dann der nächste
const colCells = () => { const ins = cells(), n = entryPlayers().length; return Array.from({ length: n }, (_, c) => ins.filter((_, i) => i % n === c)).flat(); };
function stepCell(t, d) {
  const ins = cells(), n = entryPlayers().length, rows = ins.length / n, i = ins.indexOf(t);
  let r = Math.floor(i / n) + d, c = i % n;
  if (r >= rows) { r = 0; c++; } else if (r < 0) { r = rows - 1; c--; }
  return c >= 0 && c < n ? ins[r * n + c] : null;
}
// nach einer Eingabe: nächstes Feld; am Ende erstes leeres Feld, sonst „Runde speichern“
function advance(t) {
  let nx = stepCell(t, 1);
  while (nx && nx.value) nx = stepCell(nx, 1);          // nächstes leeres Feld in Eingabereihenfolge
  const empty = nx || colCells().find(x => !x.value);
  if (empty) goCell(empty); else { $('save').focus(); msg('Alle Bahnen erfasst – Enter speichert die Runde.', true); }
}
function focusEntry(scroll = false, resume = false) {
  if (mobileMode || coarsePointer.matches) return;
  const el = (resume && lastCell?.isConnected && lastCell) || colCells().find(x => !x.value) || cells()[0];
  if (el) { el.focus({ preventScroll: true }); if (scroll) keepVisible(el); }
}
$('scoreT').addEventListener('keydown', e => {
  const t = e.target; if (!t.dataset?.pid || e.altKey || e.metaKey || e.ctrlKey) return;
  const ins = cells(), n = entryPlayers().length, i = ins.indexOf(t), col = i % n;
  const done = () => { updateTotals(); saveEntry(); };
  if (/^[1-7]$/.test(e.key)) { e.preventDefault(); setCell(t, +e.key); done(); if ($('msg').classList.contains('err')) msg('', true); return advance(t); }
  switch (e.key) {
    case 'ArrowRight': e.preventDefault(); return goCell(ins[i + 1] || null);
    case 'ArrowLeft':  e.preventDefault(); return goCell(ins[i - 1] || null);
    case 'ArrowDown':  e.preventDefault(); return goCell(ins[i + n] || null);
    case 'ArrowUp':    e.preventDefault(); return goCell(ins[i - n] || null);
    case 'Home':       e.preventDefault(); return goCell(ins[col]);
    case 'End':        e.preventDefault(); return goCell(ins[ins.length - n + col]);
    case 'Enter':      e.preventDefault(); return t.value || e.shiftKey ? goCell(stepCell(t, e.shiftKey ? -1 : 1)) : advance(t);
    case 'Delete':     e.preventDefault(); setCell(t, 0); return done();
    case 'Backspace': {
      e.preventDefault();
      if (t.value) { setCell(t, 0); return done(); }
      const pv = stepCell(t, -1); if (pv) { setCell(pv, 0); done(); goCell(pv); }
      return;
    }
  }
  if (e.key.length === 1) e.preventDefault();   // andere Zeichen (0, 8, 9, Buchstaben) ignorieren
});
// Fallback für Bildschirmtastaturen (dort kommt die Ziffer nur als input-Ereignis an)
$('scoreT').addEventListener('input', e => {
  const t = e.target; if (!t.dataset.pid) return;
  const d = parseInt(t.value.slice(-1)), v = d >= 1 && d <= 7 ? d : 0;   // eine Ziffer 1–7 je Bahn
  setCell(t, v); updateTotals(); saveEntry();
  if (v) advance(t);
});
// Einfügen: Zahlenfolge füllt die Spalte des Spielers ab dem Feld; Tabelle (Tabulator/Semikolon) füllt mehrere Spieler
$('scoreT').addEventListener('paste', e => {
  const t = e.target; if (!t.dataset?.pid) return;
  e.preventDefault();
  const text = (e.clipboardData || window.clipboardData).getData('text') || '';
  const ins = cells(), n = entryPlayers().length, holes = ins.length / n, i = ins.indexOf(t);
  const r0 = Math.floor(i / n), c0 = i % n;
  let grid = text.trim().split(/\r?\n/).filter(l => l.trim()).map(l => l.split(/[\t;]/).map(x => x.trim()).filter(Boolean));
  if (!(grid.length > 1 && grid.some(l => l.length > 1))) grid = (text.match(/\d/g) || []).map(x => [x]);  // eine Spalte
  else if (grid.length <= n - c0 && grid[0].length > n - c0) grid = grid[0].map((_, h) => grid.map(l => l[h]));      // Spieler als Zeilen
  const bad = grid.flat().filter(x => x != null && !/^[1-7]$/.test(x));
  if (bad.length || !grid.length) return msg(bad.length ? `Einfügen abgebrochen: ungültige Werte (${[...new Set(bad)].slice(0, 5).join(', ')}) – erlaubt sind 1 bis 7.` : 'Keine Zahlen zum Einfügen gefunden.');
  let set = 0, cut = 0, last = t;
  grid.forEach((line, dr) => line.forEach((x, dc) => {
    const r = r0 + dr, c = c0 + dc;
    if (x == null) return;
    if (r >= holes || c >= n) return void cut++;
    last = ins[r * n + c]; setCell(last, +x); set++;
  }));
  updateTotals(); saveEntry();
  msg(`${set} ${set === 1 ? 'Wert' : 'Werte'} eingefügt${cut ? `, ${cut} überzählige ignoriert` : ''}.`, !cut);
  advance(last);
});
// Strg+Enter / Strg+S speichert im Erfassen-Tab
document.addEventListener('keydown', e => {
  if (!(e.ctrlKey || e.metaKey) || !(e.key === 'Enter' || e.key === 's' || e.key === 'S')) return;
  if (document.querySelector('.tab[data-tab="entry"]').classList.contains('hidden') || document.querySelector('dialog[open]')) return;
  e.preventDefault(); $('save').click();
});
// Feld oberhalb der Tastatur und unterhalb des fixierten Tabellenkopfs halten
function keepVisible(el) {
  const vv = window.visualViewport, r = el.getBoundingClientRect();
  const top = ($('scoreT').querySelector('thead')?.getBoundingClientRect().bottom ?? 0) + 8;
  const bottom = (vv ? vv.offsetTop + vv.height : innerHeight) - 12;
  if (r.bottom > bottom) scrollBy({ top: r.bottom - bottom + r.height, behavior: 'smooth' });
  else if (r.top < top) scrollBy({ top: r.top - top - 8, behavior: 'smooth' });
}
$('scoreT').addEventListener('focusout', () => setTimeout(() => {
  if (!$('scoreT').contains(document.activeElement)) document.body.classList.remove('typing');
}, 50));
$('scoreT').addEventListener('focusin', e => {
  if (e.target.matches('input')) document.body.classList.add('typing');
  $('scoreT').querySelectorAll('tr.cur, th.curp').forEach(r => r.classList.remove('cur', 'curp'));
  const tr = e.target.closest('tbody tr'); if (!tr) return;
  tr.classList.add('cur'); e.target.select?.(); lastCell = e.target;
  const col = [...tr.children].indexOf(e.target.closest('td'));
  $('scoreT').querySelector('thead tr')?.children[col]?.classList.add('curp');
});
$('scoreT').addEventListener('focusout', () => setTimeout(() => {
  if (!$('scoreT').contains(document.activeElement)) $('scoreT').querySelectorAll('tr.cur, th.curp').forEach(r => r.classList.remove('cur', 'curp'));
}, 50));
$('date').addEventListener('change', () => { entry.date = $('date').value; saveEntry(); });
$('note').addEventListener('input', () => { entry.note = $('note').value; saveEntry(); });
$('clearEntry').addEventListener('click', () => {
  if (entry.players.some(hasScores) && !confirm('Alle eingetragenen Schläge verwerfen?')) return;
  clearEntry(); msg('', true);
});
$('save').addEventListener('click', async () => {
  const c = entryCourse();
  if (!c || !entry.players.length) return msg('Bitte Anlage und mindestens einen Spieler wählen.');
  const name = id => allPlayers.find(p => p.id === id)?.name;
  const open = () => entry.players.filter(id => scoreOf(id).length !== c.holes || scoreOf(id).some(v => !v));
  // Für jemanden steht gar nichts da, alle anderen sind fertig: Wer nicht mitgespielt hat, bleibt draußen
  const idle = open(), names = idle.map(name).join(' und ');
  if (idle.length && idle.length < entry.players.length && !idle.some(hasScores) &&
      confirm(`Für ${names} ist nichts eingetragen. Runde ohne ${names} speichern?`)) {
    entry.players = entry.players.filter(id => !idle.includes(id)); renderEntry();
  }
  const missing = open();
  if (missing.length) return msg('Noch nicht alle Bahnen ausgefüllt: ' + missing.map(name).join(', '));
  $('save').disabled = true;
  try {
    const t = entryTour(), group = sharing.groups.find(g => g.id === entryGroup());
    const saved = await saveRounds('rounds', {
      course_id: c.id, played_on: $('date').value, note: $('note').value, kind: entry.kind,
      ...(t ? { tournament_id: t.id, tournament_round: entry.tournament.round } : { group_id: entry.group }),
      players: entry.players.map(id => ({ player_id: id, strokes: scoreOf(id) })) });
    if (!saved) return msg('Nicht gespeichert. Die Runde gab es schon, deine Eingabe steht noch hier.');
    let text = (t ? `${t.name}, Runde ${entry.tournament.round}` : KIND_LABEL[entry.kind]) + (group ? ` in „${group.name}“` : '') + ' gespeichert: ' +
      entry.players.map(id => `${name(id)} ${scoreOf(id).reduce((a, b) => a + b, 0)}`).join(', ');
    clearEntry();
    if (t) {
      await loadTournaments();
      const nt = tournaments.find(x => x.id === t.id);
      if (nt && selectTourRound(nt, roundComplete(nt, entry.tournament.round) ? null : entry.tournament.round)) {
        if (entry.tournament.round !== +$('tourRound').value) text += ` · weiter mit Runde ${entry.tournament.round}`;
      } else { entry.tournament = null; text += ` · Turnier vollständig erfasst`; }
      renderEntry();
    }
    msg(text, true);
    focusEntry(true);
    reload();
  } catch (e) { msg(e.message); }
  finally { $('save').disabled = false; }
});
