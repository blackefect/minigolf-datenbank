// Teilen: Freigaben an Personen und Gruppen
let sharing = { given: [], received: [], groups: [] };
async function loadSharing() {
  try { sharing = await api('sharing'); } catch (e) { return msg(e.message, false, 'shareMsg'); }
  $('shareIn').classList.toggle('hidden', !sharing.received.length);
  $('receivedList').innerHTML = sharing.received.map(s => `<div class="item"><div><b>${esc(s.player)}</b><span>${s.active ? `Freigabe von ${esc(s.from)}` : `${esc(s.from)}${s.from_email ? ` (${esc(s.from_email)})` : ''} möchte dir diese Ergebnisse zeigen`}${s.can_enter ? ', du darfst Runden erfassen' : ''}</span></div>
    <div class="acts">${s.active ? '' : `<button type="button" data-sact="accept" data-id="${s.id}">Annehmen</button>`}<button type="button" class="ghost" data-sact="drop" data-id="${s.id}">${s.active ? 'Nicht mehr anzeigen' : 'Ablehnen'}</button></div></div>`).join('');
  $('givenList').innerHTML = sharing.given.map(s => `<div class="item"><div><b>${esc(s.player)}</b><span>${s.group_id ? `für die Gruppe ${esc(s.group)}` : `für ${esc(s.email)}${s.active ? '' : ', noch nicht angenommen'}`}</span></div>
    <div class="acts"><label class="check"><input type="checkbox" data-enter="${s.id}" ${s.can_enter ? 'checked' : ''}><span>darf Runden erfassen</span></label><button type="button" class="ghost" data-sact="revoke" data-id="${s.id}">Zurückziehen</button></div></div>`).join('')
    || '<p class="empty">Du teilst derzeit nichts.</p>';
  $('groupList').innerHTML = sharing.groups.map(g => {
    const mine = sharing.given.some(s => s.group_id === g.id);
    return `<div class="group" data-gid="${g.id}"><div class="grouphead"><h3>${esc(g.name)}</h3><div class="acts">
        ${mine ? '' : '<button type="button" class="need-member" data-gact="share">Ergebnisse teilen</button>'}
        ${g.is_owner ? '<button type="button" class="ghost" data-gact="rename">Umbenennen</button><button type="button" class="ghost" data-gact="delete">Auflösen</button>' : '<button type="button" class="ghost" data-gact="leave">Austreten</button>'}</div></div>
      <ul class="members">${g.members.map(m => `<li><span class="avatar">${esc(m.name.slice(0, 1).toUpperCase())}</span><span><b>${esc(m.name)}${m.is_me ? ' (du)' : ''}</b><small>${m.players.length ? 'teilt ' + m.players.map(esc).join(', ') : 'teilt noch nichts'}</small></span>
        ${g.is_owner && !m.is_me ? `<button type="button" class="del" data-gact="kick" data-uid="${m.user_id}" data-name="${esc(m.name)}">Entfernen</button>` : ''}</li>`).join('')}</ul>
      <form class="invite need-member"><label>Per E-Mail einladen<input type="email" required placeholder="name@beispiel.de"></label><button type="submit" class="ghost">Einladen</button>
        <button type="button" class="ghost" data-gact="copy">Einladungslink kopieren</button>${g.is_owner ? '<button type="button" class="del" data-gact="renew">Link erneuern</button>' : ''}</form></div>`;
  }).join('') || '<p class="empty">Du bist in keiner Gruppe. Gründe eine und lade deine Mitspieler ein.</p>';
}
// nach Änderungen: Freigaben wirken sich auf Spieler, Runden und Statistik aus
async function sharingChanged(text) {
  await loadSharing(); msg(text, true, 'shareMsg');
  await Promise.all([loadPlayers(), loadTournaments()]); reload();
}
const shareTry = fn => async e => { try { await fn(e); } catch (err) { msg(err.message, false, 'shareMsg'); } };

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

// --- Dialog „Ergebnisse teilen“ ---
let shareMode = 'person';
function setShareMode(m) {
  shareMode = m;
  $('shMode').querySelectorAll('button').forEach(b => { b.classList.toggle('on', b.dataset.mode === m); b.setAttribute('aria-checked', b.dataset.mode === m); });
  $('shPerson').classList.toggle('hidden', m !== 'person'); $('shGroupRow').classList.toggle('hidden', m !== 'group');
  $('shEmail').required = m === 'person'; $('shGroup').required = m === 'group';
}
$('shMode').addEventListener('click', e => { const b = e.target.closest('[data-mode]'); if (b) setShareMode(b.dataset.mode); });
async function openShare(pid, gid) {
  if (!sharing.groups.length) await loadSharing();
  $('shPlayer').innerHTML = allPlayers.filter(isMine).map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join('');
  $('shPlayer').value = pid || me.player_id || $('shPlayer').options[0]?.value;
  $('shGroup').innerHTML = sharing.groups.map(g => `<option value="${g.id}">${esc(g.name)}</option>`).join('') || '<option value="">Noch keine Gruppe</option>';
  if (gid) $('shGroup').value = gid;
  $('shEmail').value = ''; $('shEnter').checked = false;
  setShareMode(gid ? 'group' : 'person');
  openDlg('shareDlg', gid ? 'shPlayer' : 'shEmail');
}
$('openShareBtn').addEventListener('click', () => openShare());
$('shareForm').addEventListener('submit', async e => {
  e.preventDefault();
  const person = shareMode === 'person', email = $('shEmail').value.trim();
  try {
    await post('shares', { player_id: +$('shPlayer').value, can_enter: $('shEnter').checked, ...(person ? { email } : { group_id: +$('shGroup').value }) });
    $('shareDlg').close(); showTab('sharing'); await loadSharing();
    msg(person ? `Einladung an ${email} erstellt. Die Person sieht die Ergebnisse, sobald sie die Freigabe annimmt.` : 'Mit der Gruppe geteilt.', true, 'shareMsg');
  } catch (err) { msg(err.message, false, 'shareDlgMsg'); }
});

// --- Gruppen ---
$('openGroup').addEventListener('click', () => { $('groupDlg').dataset.id = ''; $('groupDlgTitle').textContent = 'Gruppe gründen'; $('grName').value = ''; openDlg('groupDlg', 'grName'); });
$('groupForm').addEventListener('submit', async e => {
  e.preventDefault();
  const id = $('groupDlg').dataset.id, body = { name: $('grName').value };
  try { const g = await (id ? put('groups/' + id, body) : post('groups', body)); $('groupDlg').close(); await loadSharing();
        msg(id ? 'Gruppe umbenannt.' : `Gruppe „${g.name}“ gegründet. Lade jetzt deine Mitspieler ein.`, true, 'shareMsg'); }
  catch (err) { msg(err.message, false, 'groupDlgMsg'); }
});
const groupOf = el => sharing.groups.find(g => g.id == el.closest('[data-gid]').dataset.gid);
$('groupList').addEventListener('submit', shareTry(async e => {
  e.preventDefault();
  const r = await post(`groups/${groupOf(e.target).id}/invite`, { email: e.target.querySelector('input').value });
  e.target.reset(); msg(`Einladung an ${r.email} gesendet.`, true, 'shareMsg');
}));
$('groupList').addEventListener('click', shareTry(async e => {
  const b = e.target.closest('[data-gact]'); if (!b) return;
  const g = groupOf(b), a = b.dataset.gact;
  if (a === 'share') return openShare(null, g.id);
  if (a === 'rename') { $('groupDlg').dataset.id = g.id; $('groupDlgTitle').textContent = 'Gruppe umbenennen'; $('grName').value = g.name; return openDlg('groupDlg', 'grName'); }
  if (a === 'copy') {
    const url = `${location.origin}/#join=${g.invite_code}`;
    try { await navigator.clipboard.writeText(url); return msg('Einladungslink kopiert. Wer ihn öffnet, kann der Gruppe beitreten.', true, 'shareMsg'); }
    catch { return void prompt('Einladungslink:', url); }        // ohne https gibt es keinen Zugriff auf die Zwischenablage
  }
  if (a === 'renew' && confirm('Neuen Einladungslink erzeugen? Der bisherige funktioniert dann nicht mehr.')) { await post(`groups/${g.id}/code`); await loadSharing(); return msg('Neuer Einladungslink erzeugt.', true, 'shareMsg'); }
  if (a === 'delete' && confirm(`Gruppe „${g.name}“ auflösen? Alle Freigaben an die Gruppe enden damit.`)) { await del('groups/' + g.id); return sharingChanged('Gruppe aufgelöst.'); }
  if (a === 'leave' && confirm(`Aus „${g.name}“ austreten?`)) { await del(`groups/${g.id}/members/${me.id}`); return sharingChanged('Du bist ausgetreten.'); }
  if (a === 'kick' && confirm(`${b.dataset.name} aus der Gruppe entfernen?`)) { await del(`groups/${g.id}/members/${b.dataset.uid}`); return sharingChanged(`${b.dataset.name} wurde entfernt.`); }
}));
async function offerJoin() {
  const code = pendingJoin; pendingJoin = null; sessionStorage.removeItem('minigolfJoin');
  try { const g = await api('groups/preview?code=' + encodeURIComponent(code)); $('joinDlg').dataset.code = code; $('joinName').textContent = g.name; openDlg('joinDlg'); }
  catch (err) { showTab('sharing'); msg(err.message, false, 'shareMsg'); }
}
$('joinForm').addEventListener('submit', async e => {
  e.preventDefault();
  try {
    const g = await post('groups/join', { code: $('joinDlg').dataset.code });
    if ($('joinShare').checked && me.player_id && canEdit()) await post('shares', { player_id: me.player_id, group_id: g.id });
    $('joinDlg').close(); showTab('sharing'); await sharingChanged(`Du bist jetzt in der Gruppe „${g.name}“.`);
  } catch (err) { msg(err.message, false, 'joinMsg'); }
});
