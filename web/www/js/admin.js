// Verwaltung (Admin): Benutzer, Registrierungen, Einstellungen, E-Mail
let users = [];
const day = t => t ? fmtDate(String(t).slice(0, 10)) : '–';
const stamp = t => new Date(t).toLocaleString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' });

// --- Benutzer ---
async function loadUsers() {
  let regs;
  try { [users, regs] = await Promise.all([api('users'), api('registrations')]); } catch (e) { return msg(e.message, false, 'userMsg'); }
  $('userCount').textContent = users.length + (users.length === 1 ? ' Konto' : ' Konten');
  $('userTable').innerHTML = table(['Name', 'E-Mail-Adresse', 'Rolle', 'Spieler', '#Runden', 'Angelegt', 'Zuletzt angemeldet', ''], users.map(u =>
    `<tr><td><b>${esc(u.name)}</b>${u.id === me.id ? '<span class="tag gold">Du</span>' : ''}${u.active ? '' : '<span class="tag">gesperrt</span>'}</td><td>${u.email ? esc(u.email) : `<span class="muted">fehlt, meldet sich als „${esc(u.username)}“ an</span>`}</td>
     <td>${u.role_name}</td><td>${u.player ? esc(u.player) : '–'}</td><td class="num">${u.rounds}</td><td>${day(u.created)}</td><td>${day(u.last_login)}</td>
     <td class="act"><button type="button" data-uedit="${u.id}">Bearbeiten</button>${u.id === me.id ? '' : `<button type="button" class="danger" data-udel="${u.id}">Löschen</button>`}</td></tr>`));
  $('regBox').classList.toggle('hidden', !regs.length);
  $('regTable').innerHTML = table(['Name', 'E-Mail-Adresse', 'Registriert', 'Gültig bis', ''], regs.map(r =>
    `<tr><td><b>${esc(r.name)}</b></td><td>${esc(r.email)}</td><td>${stamp(r.created)}</td><td>${stamp(r.expires)}</td>
     <td class="act"><button type="button" data-rok="${r.id}">Freischalten</button><button type="button" class="danger" data-rno="${r.id}">Verwerfen</button></td></tr>`));
}
$('regTable').addEventListener('click', async e => {
  const { rok, rno } = e.target.dataset; if (!rok && !rno) return;
  try { if (rok) { const r = await post(`registrations/${rok}/approve`); msg(`${r.email} ist freigeschaltet.`, true, 'userMsg'); } else await del('registrations/' + rno); }
  catch (err) { msg(err.message, false, 'userMsg'); }
  loadUsers();
});
function openUser(u) {
  $('userDlg').dataset.id = u ? u.id : '';
  $('userDlgTitle').textContent = u ? `${u.name} bearbeiten` : 'Benutzer einladen';
  $('uName').value = u?.name || ''; $('uEmail').value = u?.email || ''; $('uEmail').required = !u; $('uRole').value = u?.role || 'member';
  const taken = new Set(users.filter(x => x.player_id && x.id !== u?.id).map(x => x.player_id));
  const free = allPlayers.filter(p => p.access === 'managed' && !taken.has(p.id));
  $('uPlayer').innerHTML = (u?.player_id ? `<option value="${u.player_id}">${esc(u.player)}</option>` : `<option value="">${u ? 'Kein Spieler' : 'Neuer Spieler mit diesem Namen'}</option>`) +
    free.map(p => `<option value="${p.id}">${esc(p.name)} (${p.rounds} Runden)</option>`).join('');
  $('uPlayer').value = u?.player_id || '';
  $('uHint').textContent = 'Übergibst du einen von dir verwalteten Spieler, gehören seine Ergebnisse künftig diesem Konto. Runden, die du erfasst hast, siehst du weiterhin.';
  $('uActiveRow').classList.toggle('hidden', !u || u.id === me.id); $('uActive').checked = u ? u.active : true;
  $('uSave').textContent = u ? 'Speichern' : 'Einladung senden';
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
  try { const r = await del(`users/${$('userDelDlg').dataset.id}${keep ? '?keep=1' : ''}`); $('userDelDlg').close(); await loadUsers(); msg(`Konto von ${r.name} gelöscht.`, true, 'userMsg'); if (keep) { await loadPlayers(); reload(); } }
  catch (err) { msg(err.message, false, 'userDelMsg'); }
});
$('userForm').addEventListener('submit', async e => {
  e.preventDefault();
  const id = $('userDlg').dataset.id, pid = $('uPlayer').value;
  const body = { name: $('uName').value, email: $('uEmail').value, role: $('uRole').value };
  try {
    if (id) {
      const u = users.find(x => x.id == id);
      if (+pid !== (u.player_id || 0)) body.player_id = pid || null;
      if (id != me.id) body.active = $('uActive').checked;
      await put('users/' + id, body);
    } else {
      const r = await post('users', { ...body, player_id: pid || null });
      if (r.mail_error) { $('userDlg').close(); await loadUsers(); return msg(`Konto angelegt, aber die Einladung ging nicht raus: ${r.mail_error}. Über „Passwort vergessen“ lässt sie sich nachholen.`, false, 'userMsg'); }
    }
    $('userDlg').close();
    if (id == me.id) { me = await api('me'); applyUser(); }
    await Promise.all([loadUsers(), loadPlayers()]); reload();
    msg(id ? 'Änderungen gespeichert.' : `Einladung an ${body.email} gesendet.`, true, 'userMsg');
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
  $('useTestSmtp').classList.toggle('hidden', s.test_smtp);
  showColors();
}
function showColors() {
  $('settingsForm').querySelectorAll('[type=color]').forEach(i => { i.nextElementSibling.textContent = i.value;
    document.documentElement.style.setProperty(i.dataset.set === 'color_primary' ? '--primary' : '--accent', i.value); });   // sofort sichtbar
}
$('settingsForm').addEventListener('input', e => { if (e.target.type === 'color') showColors(); });
$('resetColors').addEventListener('click', () => { for (const [k, v] of Object.entries(settings.defaults)) $('settingsForm').querySelector(`[data-set="${k}"]`).value = v; showColors(); });
$('useTestSmtp').addEventListener('click', () => { for (const [k, v] of Object.entries(settings.test_smtp_defaults)) $('settingsForm').querySelector(`[data-set="${k}"]`).value = v; msg('Testserver eingetragen. Zum Übernehmen speichern.', true, 'setMsg'); });
$('settingsForm').addEventListener('submit', async e => {
  e.preventDefault();
  const body = Object.fromEntries(setFields().map(f => [f.dataset.set, f.type === 'checkbox' ? f.checked : f.value]));
  if (!body.smtp_user) body.smtp_password = null;                 // ohne Benutzername kein gespeichertes Passwort
  if (body.registration_enabled && !settings.registration_enabled && body.smtp_host === settings.test_smtp_defaults.smtp_host &&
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
