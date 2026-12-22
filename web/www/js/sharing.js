// Gruppen (gebündelte Ergebnisse, gegenseitig erfassen) und Freigaben an einzelne Personen
let sharing = { given: [], received: [], groups: [] };
let groupSel = null, groupSeq = 0, groupAll = false;
async function loadSharing() {
  try { sharing = await api('sharing'); } catch (e) { return msg(e.message, false, 'shareMsg'); }
  // inzwischen beigetretene Mitglieder auch beim Erfassen und unter „Spieler“ anbieten
  if (sharing.groups.some(g => g.members.some(m => m.player_id && !allPlayers.some(p => p.id === m.player_id)))) await loadPlayers();
  renderGroupList();
  $('shareIn').classList.toggle('hidden', !sharing.received.length);
  $('receivedList').innerHTML = sharing.received.map(s => `<div class="item"><div><b>${esc(s.from)}</b><span>${s.active ? 'Die Ergebnisse findest du unter „Spieler“' : `${esc(s.from_login)} möchte dir die eigenen Ergebnisse zeigen`}${s.can_enter ? ', du darfst auch Runden eintragen' : ''}</span></div>
    <div class="acts">${s.active ? '' : `<button type="button" data-sact="accept" data-id="${s.id}">Annehmen</button>`}<button type="button" class="ghost" data-sact="drop" data-id="${s.id}">${s.active ? 'Nicht mehr anzeigen' : 'Ablehnen'}</button></div></div>`).join('');
  $('givenList').innerHTML = sharing.given.map(s => `<div class="item"><div><b>${esc(s.to)}</b><span>${s.active ? 'sieht deine Ergebnisse' : 'hat noch nicht angenommen'}</span></div>
    <div class="acts"><label class="check"><input type="checkbox" data-enter="${s.id}" ${s.can_enter ? 'checked' : ''}><span>darf Runden für mich eintragen</span></label><button type="button" class="ghost" data-sact="revoke" data-id="${s.id}">Zurückziehen</button></div></div>`).join('');
  if (groupSel) await showGroup(groupSel, true);
}
// nach Änderungen: Gruppen und Freigaben wirken sich auf Spieler, Turniere und Statistik aus
async function sharingChanged(text) {
  await loadSharing(); msg(text, true, 'shareMsg');
  await Promise.all([loadPlayers(), loadTournaments()]); reload();
}
const shareTry = fn => async e => { try { await fn(e); } catch (err) { msg(err.message, false, 'shareMsg'); } };

// --- Gruppen ---
function renderGroupList() {
  $('groupList').innerHTML = sharing.groups.map(g => `<button type="button" class="item grouprow${g.id === groupSel ? ' sel' : ''}" data-gid="${g.id}"><span><b>${esc(g.name)}</b><span>${g.members.map(m => esc(m.name)).join(', ')}</span></span><span class="go">${g.id === groupSel ? 'Geöffnet' : 'Öffnen'}</span></button>`).join('')
    || '<p class="empty">Du bist noch in keiner Gruppe. Gründe eine und lade deine Mitspieler ein.</p>';
}
$('groupList').addEventListener('click', e => { const b = e.target.closest('[data-gid]'); if (b) { $('shareMsg').textContent = ''; groupAll = false; showGroup(+b.dataset.gid); } });
function closeGroup() { groupSel = null; $('groupView').classList.add('hidden'); showFilters(); renderGroupList(); }

// Ergebnisse aller Mitglieder gebündelt; die Filter oben gelten auch hier
async function showGroup(id, quiet) {
  const g = sharing.groups.find(x => x.id === id); if (!g) return closeGroup();
  groupSel = id; showFilters(); renderGroupList();
  const seq = ++groupSeq, qs = detailQuery('team', id);
  let st, rs;
  try { [st, rs] = await Promise.all([api('stats?' + qs), api('rounds?' + qs)]); } catch (e) { return msg(e.message, false, 'shareMsg'); }
  if (seq !== groupSeq || groupSel !== id) return;
  const s = st.summary, by = Object.fromEntries(st.players.map(p => [p.player_id, p]));
  const typed = $('groupView').querySelector('.invite input')?.value || '';
  const board = g.members.map(m => ({ m, p: by[m.player_id] })).sort((a, b) => !a.p - !b.p || (a.p ? a.p.avg_hole - b.p.avg_hole : 0) || a.m.name.localeCompare(b.m.name, 'de'));
  const shown = groupAll ? rs.length : 10;
  $('groupView').innerHTML = `<h2>${esc(g.name)}</h2>
    <div class="meta">${g.members.length} ${g.members.length === 1 ? 'Mitglied' : 'Mitglieder'}${periodNote('team')}</div>
    <div class="tour-actions">
      <button type="button" class="need-member" data-gact="enter">Runde eintragen</button>
      ${g.is_owner ? '<button type="button" class="ghost" data-gact="rename">Umbenennen</button><button type="button" class="ghost" data-gact="delete">Auflösen</button>' : '<button type="button" class="ghost" data-gact="leave">Austreten</button>'}
      <button type="button" class="ghost" data-gact="close">Schließen</button>
    </div>` +
    tilesHtml([[num(s.rounds), 'Runden', `${num(s.holes)} Bahnen gespielt`], [num(s.rounds_tr), 'Training', s.rounds_tr ? `Ø ${num(s.avg_hole_tr, 2)} je Bahn` : ''],
      [num(s.rounds_tu), 'Turnier', s.rounds_tu ? `Ø ${num(s.avg_hole_tu, 2)} je Bahn` : ''], [num(s.aces), 'Asse', s.rounds ? 'Ass-Quote ' + pct(s.ace_rate) : '']]) +
    `<h3>Mitglieder im Vergleich</h3><div class="scroll"><table class="pick">${table(['Mitglied', '#Runden', '#Schnitt/Bahn', '#Training Ø/Bahn', '#Turnier Ø/Bahn', '#Asse', '#Ass-Quote', 'Zuletzt', ''], board.map(({ m, p }) =>
      `<tr ${p ? `data-gpid="${m.player_id}"` : ''}><td>${esc(m.name)}${m.is_me ? '<span class="tag gold">Du</span>' : ''}${m.is_owner ? '<span class="tag">Leitung</span>' : ''}</td>` +
      (p ? `<td class="num">${p.rounds}</td><td class="num"><b>${num(p.avg_hole, 2)}</b></td>${kindCell(p.avg_hole_tr, p.rounds_tr)}${kindCell(p.avg_hole_tu, p.rounds_tu, 'tu')}<td class="num">${p.aces}</td><td class="num">${pct(p.ace_rate)}</td><td>${fmtDate(p.last)}</td>`
         : `<td colspan="7" class="muted">${m.player_id ? 'keine Runden in dieser Auswahl' : 'spielt nicht mit'}</td>`) +
      `<td class="act">${g.is_owner && !m.is_me ? `<button type="button" class="danger" data-gact="kick" data-uid="${m.user_id}" data-name="${esc(m.name)}">Entfernen</button>` : ''}</td></tr>`))}</table></div>
    <div class="vchart" id="gvRounds" style="margin-top:16px"></div>
    <h3>Rekorde der Gruppe</h3><div class="scroll">${recordsTable(st.course_records, true)}</div>
    <h3>Letzte Runden</h3><div class="scroll">${recentTable(rs, 'both', shown)}</div>
    ${rs.length > shown ? `<button type="button" class="linkbtn" data-gact="all">Alle ${rs.length} Runden anzeigen</button>` : ''}
    <h3>Mitspieler einladen</h3>
    <form class="invite need-member"><label>E-Mail-Adresse<input type="email" required placeholder="name@beispiel.de" value="${esc(typed)}"></label><button type="submit" class="ghost">Einladen</button>
      <button type="button" class="ghost" data-gact="copy">Einladungslink kopieren</button>${g.is_owner ? '<button type="button" class="del" data-gact="renew">Link erneuern</button>' : ''}</form>
    <p class="hint">Wer keine E-Mail-Adresse angeben möchte, registriert sich mit einem Benutzernamen und öffnet dann den Einladungslink.</p>`;
  $('groupView').classList.remove('hidden');
  if (st.timeline.length) mountChart($('gvRounds'), roundsChartSpec(st, { sub: `je ${GROUP_LABEL[st.group]}`, height: 170 }));
  if (!quiet) $('groupView').scrollIntoView({ behavior: 'smooth', block: 'start' });
}
// Runde für die Gruppe: Mitglieder sind schon ausgewählt (große Gruppen nur ich selbst)
function enterForGroup(g) {
  if (entry.players.some(hasScores) && !confirm('Unter „Runde erfassen“ sind noch nicht gespeicherte Schläge. Verwerfen?')) return;
  const ids = g.members.map(m => m.player_id).filter(id => enterable().some(p => p.id === id));
  entry.scores = {}; delete entry.hole; entry.tournament = null;
  entry.players = ids.length <= 6 ? ids : ids.filter(id => id === me.player_id);
  renderEntry(); showTab('entry');
}
$('groupView').addEventListener('submit', shareTry(async e => {
  e.preventDefault();
  const r = await post(`groups/${groupSel}/invite`, { email: e.target.querySelector('input').value });
  e.target.reset(); msg(`Einladung an ${r.email} gesendet.`, true, 'shareMsg'); scrollTo({ top: 0, behavior: 'smooth' });
}));
$('groupView').addEventListener('click', shareTry(async e => {
  const b = e.target.closest('[data-gact]'), g = sharing.groups.find(x => x.id === groupSel);
  if (!b) {
    const row = e.target.closest('[data-gpid]');
    if (row) { showTab('players'); await showPlayer(+row.dataset.gpid); }
    return;
  }
  const a = b.dataset.gact;
  if (a === 'close') return closeGroup();
  if (a === 'enter') return enterForGroup(g);
  if (a === 'all') { groupAll = true; return showGroup(g.id, true); }
  if (a === 'rename') { $('groupDlg').dataset.id = g.id; $('groupDlgTitle').textContent = 'Gruppe umbenennen'; $('grName').value = g.name; return openDlg('groupDlg', 'grName'); }
  if (a === 'copy') {
    const url = `${location.origin}/#join=${g.invite_code}`;
    try { await navigator.clipboard.writeText(url); b.textContent = 'Link kopiert'; return; }
    catch { return void prompt('Einladungslink:', url); }        // ohne https gibt es keinen Zugriff auf die Zwischenablage
  }
  if (a === 'renew' && confirm('Neuen Einladungslink erzeugen? Der bisherige funktioniert dann nicht mehr.')) { await post(`groups/${g.id}/code`); await loadSharing(); return msg('Neuer Einladungslink erzeugt.', true, 'shareMsg'); }
  if (a === 'delete' && confirm(`Gruppe „${g.name}“ auflösen? Die Ergebnisse bleiben bei den einzelnen Spielern.`)) { await del('groups/' + g.id); closeGroup(); return sharingChanged('Gruppe aufgelöst.'); }
  if (a === 'leave' && confirm(`Aus „${g.name}“ austreten?`)) { await del(`groups/${g.id}/members/${me.id}`); closeGroup(); return sharingChanged('Du bist ausgetreten.'); }
  if (a === 'kick' && confirm(`${b.dataset.name} aus der Gruppe entfernen?`)) { await del(`groups/${g.id}/members/${b.dataset.uid}`); return sharingChanged(`${b.dataset.name} wurde entfernt.`); }
}));
$('openGroup').addEventListener('click', () => { $('groupDlg').dataset.id = ''; $('groupDlgTitle').textContent = 'Gruppe gründen'; $('grName').value = ''; openDlg('groupDlg', 'grName'); });
$('groupForm').addEventListener('submit', async e => {
  e.preventDefault();
  const id = $('groupDlg').dataset.id, body = { name: $('grName').value };
  try {
    const g = await (id ? put('groups/' + id, body) : post('groups', body));
    $('groupDlg').close(); groupSel = g.id; await loadSharing();
    msg(id ? 'Gruppe umbenannt.' : `Gruppe „${g.name}“ gegründet. Lade jetzt deine Mitspieler ein.`, true, 'shareMsg');
  } catch (err) { msg(err.message, false, 'groupDlgMsg'); }
});
async function offerJoin() {
  const code = pendingJoin; pendingJoin = null; sessionStorage.removeItem('minigolfJoin');
  try { const g = await api('groups/preview?code=' + encodeURIComponent(code)); $('joinDlg').dataset.code = code; $('joinName').textContent = g.name; openDlg('joinDlg'); }
  catch (err) { showTab('sharing'); msg(err.message, false, 'shareMsg'); }
}
$('joinForm').addEventListener('submit', async e => {
  e.preventDefault();
  try {
    const g = await post('groups/join', { code: $('joinDlg').dataset.code });
    $('joinDlg').close(); groupSel = g.id; showTab('sharing'); await sharingChanged(`Du bist jetzt in der Gruppe „${g.name}“.`);
  } catch (err) { msg(err.message, false, 'joinMsg'); }
});

// --- Einzelne Personen ---
$('receivedList').addEventListener('click', shareTry(async e => {
  const b = e.target.closest('[data-sact]'); if (!b) return;
  if (b.dataset.sact === 'accept') { await post(`shares/${b.dataset.id}/accept`); return sharingChanged('Freigabe angenommen.'); }
  await del('shares/' + b.dataset.id); await sharingChanged('Freigabe entfernt.');
}));
$('givenList').addEventListener('click', shareTry(async e => {
  const b = e.target.closest('[data-sact="revoke"]'); if (!b) return;
  await del('shares/' + b.dataset.id); await loadSharing(); msg('Freigabe zurückgezogen.', true, 'shareMsg');
}));
$('givenList').addEventListener('change', shareTry(async e => {
  if (e.target.dataset.enter) { await put('shares/' + e.target.dataset.enter, { can_enter: e.target.checked }); msg('Gespeichert.', true, 'shareMsg'); }
}));
$('shareForm').addEventListener('submit', shareTry(async e => {
  e.preventDefault();
  const r = await post('shares', { to: $('shTo').value, can_enter: $('shEnter').checked });
  e.target.reset(); await loadSharing();
  msg(`Einladung an ${r.to} erstellt. Die Ergebnisse sind dort sichtbar, sobald die Freigabe angenommen ist.`, true, 'shareMsg');
}));
