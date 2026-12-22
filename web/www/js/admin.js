// Verwaltung (Admin): Benutzer, Registrierungen, Einstellungen, E-Mail
let users = [], loose = [];      // loose: Spieler ohne Konto
const day = t => t ? fmtDate(String(t).slice(0, 10)) : '–';
const stamp = t => new Date(t).toLocaleString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' });

// --- Benutzer ---
async function loadUsers() {
  let regs;
  try { [users, regs, loose] = await Promise.all([api('users'), api('registrations'), api('players/unlinked')]); } catch (e) { return msg(e.message, false, 'userMsg'); }
  $('userCount').textContent = users.length + (users.length === 1 ? ' Konto' : ' Konten');
  $('userTable').innerHTML = table(['Name', 'Anmeldung mit', 'Rolle', '#Runden', 'Angelegt', 'Zuletzt angemeldet', ''], users.map(u =>
    `<tr><td><b>${esc(u.name)}</b>${u.id === me.id ? '<span class="tag gold">Du</span>' : ''}${u.active ? '' : '<span class="tag">gesperrt</span>'}</td><td>${u.email ? esc(u.email) : `${esc(u.username)}<span class="tag">Benutzername</span>`}</td>
     <td>${u.role_name}</td><td class="num">${u.player_id ? u.rounds : '<span class="muted">kein Spieler</span>'}</td><td>${day(u.created)}</td><td>${day(u.last_login)}</td>
     <td class="act"><button type="button" data-uedit="${u.id}">Bearbeiten</button>${u.id === me.id ? '' : `<button type="button" class="danger" data-udel="${u.id}">Löschen</button>`}</td></tr>`));
  showRegCount(regs); $('regBox').classList.toggle('hidden', !regs.length);
  $('regTable').innerHTML = table(['Name', 'Anmeldung mit', 'Registriert', 'Gültig bis', ''], regs.map(r =>
    `<tr><td><b>${esc(r.name)}</b></td><td>${r.email ? esc(r.email) : `${esc(r.username)}<span class="tag">Benutzername</span>`}</td><td>${stamp(r.created)}</td><td>${stamp(r.expires)}</td>
     <td class="act"><button type="button" data-rok="${r.id}">Freischalten</button><button type="button" class="danger" data-rno="${r.id}">Verwerfen</button></td></tr>`));
  $('looseBox').classList.toggle('hidden', !loose.length);
  $('looseTable').innerHTML = table(['Name', '#Runden', '#Turniere', ''], loose.map(p => `<tr><td><b>${esc(p.name)}</b></td><td class="num">${p.rounds}</td><td class="num">${p.tournaments}</td>
     <td class="act"><button type="button" data-ladd="${p.id}">Konto anlegen</button><button type="button" class="danger" data-ldel="${p.id}">Löschen</button></td></tr>`));
}
// Wartende Registrierungen ohne E-Mail-Adresse als Zahl in der Navigation
function showRegCount(regs) { const n = regs.filter(r => !r.email).length; $('regCount').textContent = n; $('regCount').classList.toggle('hidden', !n); }
const countRegistrations = () => api('registrations').then(showRegCount).catch(() => {});
$('looseTable').addEventListener('click', async e => {
  const { ladd, ldel } = e.target.dataset, p = loose.find(x => x.id == (ladd || ldel)); if (!p) return;
  $('userMsg').textContent = '';
  if (ladd) return openUser(null, p);
  if (!confirm(`„${p.name}“ endgültig löschen?${p.rounds ? ` ${p.rounds} Runden gehen verloren, auch in Turnierranglisten.` : ''}`)) return;
  try { await del(`players/unlinked/${p.id}?force=1`); await loadUsers(); reload(); msg(`„${p.name}“ gelöscht.`, true, 'userMsg'); } catch (err) { msg(err.message, false, 'userMsg'); }
});
$('regTable').addEventListener('click', async e => {
  const { rok, rno } = e.target.dataset; if (!rok && !rno) return;
  if (rno && !confirm('Registrierung verwerfen?')) return;
  try { if (rok) { const r = await post(`registrations/${rok}/approve`); msg(`${r.name} ist freigeschaltet.`, true, 'userMsg'); } else await del('registrations/' + rno); }
  catch (err) { msg(err.message, false, 'userMsg'); }
  loadUsers();
});
// u: vorhandenes Konto, p: Spieler ohne Konto, dessen Ergebnisse das neue Konto bekommt
let userMode = 'mail';
function setUserMode(mode, u) {
  userMode = mode;
  const byName = mode === 'name', self = u?.id === me.id;
  $('uMode').querySelectorAll('button').forEach(b => { b.classList.toggle('on', b.dataset.mode === mode); b.setAttribute('aria-checked', b.dataset.mode === mode); });
  $('uMailRow').classList.toggle('hidden', !u && byName); $('uNameRow').classList.toggle('hidden', !byName);
  $('uEmail').required = !byName; $('uUsername').required = byName; $('uPw').required = byName && !u;
  $('uPwWrap').classList.toggle('hidden', self);
  $('uEmailHint').textContent = u && byName ? 'Leer lassen, wenn es keine gibt' : '';
  $('uPwLabel').textContent = u ? 'Neues Passwort (leer: unverändert)' : 'Startpasswort, mindestens 8 Zeichen';
  $('uRole').querySelector('[value=admin]').disabled = byName && u?.role !== 'admin';
  if ($('uRole').selectedOptions[0]?.disabled) $('uRole').value = 'member';
  if (!u) $('uSave').textContent = byName ? 'Konto anlegen' : 'Einladung senden';
  $('uHint').textContent = u ? '' : byName ? 'Gib Benutzername und Startpasswort selbst weiter. Das Passwort lässt sich nach der Anmeldung unter „Mein Konto“ ändern.'
    : 'Die Person bekommt eine E-Mail und legt ihr Passwort selbst fest.';
}
$('uMode').addEventListener('click', e => { const b = e.target.closest('[data-mode]'); if (b) setUserMode(b.dataset.mode); });
async function openUser(u, p) {
  $('userDlg').dataset.id = u ? u.id : '';
  $('userDlgTitle').textContent = u ? `${u.name} bearbeiten` : 'Benutzer anlegen';
  $('uName').value = u?.name || p?.name || ''; $('uEmail').value = u?.email || ''; $('uPw').value = ''; $('uRole').value = u?.role || 'member';
  $('uUsername').value = u?.username || (p ? norm(p.name).replace(/ß/g, 'ss').replace(/[^a-z0-9._-]+/g, '.').slice(0, 32) : '');
  $('uPlayer').innerHTML = `<option value="">${u && !u.player_id ? 'Kein Spieler' : 'Keine'}</option>${u && !u.player_id ? '<option value="new">Neuer Spieler</option>' : ''}` +
    loose.map(x => `<option value="${x.id}">${esc(x.name)} (${x.rounds} ${x.rounds === 1 ? 'Runde' : 'Runden'})</option>`).join('');
  $('uPlayer').value = p?.id || '';
  $('uPlayerRow').classList.toggle('hidden', !loose.length && !(u && !u.player_id));
  if (!u) await loadSharing();
  $('uGroup').innerHTML = '<option value="">Keine Gruppe</option>' + sharing.groups.map(g => `<option value="${g.id}">${esc(g.name)}</option>`).join('');
  $('uGroupRow').classList.toggle('hidden', !!u || !sharing.groups.length);
  $('uModeRow').classList.toggle('hidden', !!u);
  $('uActiveRow').classList.toggle('hidden', !u || u.id === me.id); $('uActive').checked = u ? u.active : true;
  if (u) $('uSave').textContent = 'Speichern';
  setUserMode(u ? (u.email ? 'mail' : 'name') : p ? 'name' : 'mail', u);
  openDlg('userDlg', 'uName');
}
$('openUser').addEventListener('click', () => { $('userMsg').textContent = ''; openUser(null); });
$('userTable').addEventListener('click', e => {
  const { uedit, udel } = e.target.dataset, u = users.find(x => x.id == (uedit || udel)); if (!u) return;
  $('userMsg').textContent = '';
  if (uedit) return openUser(u);
  $('userDelDlg').dataset.id = u.id;
  $('userDelText').textContent = `Soll das Konto von ${u.name} gelöscht werden? Es enthält ${u.rounds} ${u.rounds === 1 ? 'Runde' : 'Runden'}.`;
  $('userDelForm').reset(); openDlg('userDelDlg');
});
$('userDelForm').addEventListener('submit', async e => {
  e.preventDefault();
  const keep = new FormData(e.target).get('udel') === 'keep';
  try { const r = await del(`users/${$('userDelDlg').dataset.id}${keep ? '?keep=1' : ''}`); $('userDelDlg').close(); await loadUsers(); msg(`Konto von ${r.name} gelöscht.`, true, 'userMsg'); await loadPlayers(); reload(); }
  catch (err) { msg(err.message, false, 'userDelMsg'); }
});
$('userForm').addEventListener('submit', async e => {
  e.preventDefault();
  const id = $('userDlg').dataset.id, u = users.find(x => x.id == id), pid = $('uPlayer').value, byName = userMode === 'name';
  const body = { name: $('uName').value, role: $('uRole').value };
  if (!byName || (u && $('uEmail').value)) body.email = $('uEmail').value;
  else if (!u || $('uUsername').value.trim().toLowerCase() !== u.username) body.username = $('uUsername').value;
  if (byName && $('uPw').value) body.password = $('uPw').value;
  if (pid) body.player_id = pid;
  if (u && u.player_id && pid && !confirm(`Die Ergebnisse von „${loose.find(x => x.id == pid).name}“ gehören danach zu ${u.name}. Das lässt sich nicht rückgängig machen. Fortfahren?`)) return;
  try {
    let r = {};
    if (u) {
      if (id != me.id) body.active = $('uActive').checked;
      await put('users/' + id, body);
    } else r = await post('users', { ...body, group_id: $('uGroup').value || null });
    $('userDlg').close();
    if (id == me.id) { me = await api('me'); applyUser(); }
    await Promise.all([loadUsers(), loadPlayers()]); reload();
    if (r.mail_error) return msg(`Konto angelegt, aber die Einladung ging nicht raus: ${r.mail_error}. Über „Passwort vergessen“ lässt sie sich nachholen.`, false, 'userMsg');
    msg(u ? 'Änderungen gespeichert.' : body.email ? `Einladung an ${body.email} gesendet.` : `Konto für ${r.name} angelegt.`, true, 'userMsg');
  } catch (err) { msg(err.message, false, 'userDlgMsg'); }
});

// --- Einstellungen ---
let settings = null;
const setFields = () => [...$('settingsForm').querySelectorAll('[data-set]')];
async function loadSettings() {
  try { fillSettings(await api('settings')); } catch (e) { return msg(e.message, false, 'setMsg'); }
  $('setMsg').textContent = ''; if (!$('mailTo').value) $('mailTo').value = me.email || '';
  loadMail();
}
function fillSettings(s) {
  settings = s;
  for (const f of setFields()) f.type === 'checkbox' ? f.checked = s[f.dataset.set] : f.value = s[f.dataset.set] ?? '';
  $('smtpPwHint').textContent = s.smtp_password_set ? 'Gespeichert; leer lassen, um es zu behalten' : '';
  $('testSmtp').classList.toggle('hidden', !s.test_smtp);
  showColors();
}
function showColors() {
  $('settingsForm').querySelectorAll('[type=color]').forEach(i => { i.nextElementSibling.textContent = i.value;
    document.documentElement.style.setProperty(i.dataset.set === 'color_primary' ? '--primary' : '--accent', i.value); });   // sofort sichtbar
}
$('settingsForm').addEventListener('input', e => { if (e.target.type === 'color') showColors(); });
$('resetColors').addEventListener('click', () => { for (const [k, v] of Object.entries(settings.defaults)) $('settingsForm').querySelector(`[data-set="${k}"]`).value = v; showColors(); });
$('settingsForm').addEventListener('submit', async e => {
  e.preventDefault();
  const body = Object.fromEntries(setFields().map(f => [f.dataset.set, f.type === 'checkbox' ? f.checked : f.value]));
  if (!body.smtp_user) body.smtp_password = null;                 // ohne Benutzername kein gespeichertes Passwort
  if (body.registration_enabled && !settings.registration_enabled && settings.test_smtp && body.smtp_host === settings.smtp_host &&
      !confirm('Der Testserver stellt keine E-Mails zu. Neue Benutzer musst du deshalb selbst unter „Benutzer“ freischalten. Registrierung trotzdem erlauben?')) return;
  try { fillSettings(await put('settings', body)); applyConfig(await api('config')); applyUser(); msg('Einstellungen gespeichert.', true, 'setMsg'); loadMail(); }
  catch (err) { msg(err.message, false, 'setMsg'); }
});

// --- E-Mail prüfen ---
async function loadMail() {
  const log = await api('mail/log').catch(() => []);
  $('mailLog').innerHTML = table(['Zeit', 'Empfänger', 'Betreff', 'Ergebnis'], log.map(m =>
    `<tr><td class="nowrap">${stamp(m.created)}</td><td>${esc(m.recipient)}</td><td>${esc(m.subject)}</td><td>${m.error ? `<span class="bad">${esc(m.error)}</span>` : 'Angenommen'}</td></tr>`), 'Noch keine E-Mails versendet.');
  $('inboxBox').classList.toggle('hidden', !settings.test_smtp);
  if (!settings.test_smtp) return;
  const link = t => esc(t).replace(/https?:\/\/[^\s<]+/g, u => `<a href="${u}" target="_blank" rel="noopener">${u}</a>`);
  try {
    const inbox = await api('mail/inbox');
    $('inbox').innerHTML = inbox.map(m => `<details class="mail"><summary><b>${esc(m.subject)}</b><span>an ${esc(m.to)}, ${stamp(m.created)}</span></summary><pre>${link(m.text)}</pre></details>`).join('') || '<p class="empty">Noch keine Nachrichten.</p>';
  } catch (e) { $('inbox').innerHTML = `<p class="bad">${esc(e.message)}</p>`; }
}
$('mailTestForm').addEventListener('submit', async e => {
  e.preventDefault(); msg('Wird gesendet …', true, 'mailMsg');
  try { const r = await post('mail/test', { to: $('mailTo').value }); msg(r.test_smtp ? 'Vom Testserver angenommen. Die Nachricht steht unten und wird nicht zugestellt.' : 'Der Server hat die Nachricht angenommen. Prüfe jetzt das Postfach.', true, 'mailMsg'); }
  catch (err) { msg(err.message, false, 'mailMsg'); }
  loadMail();
});
