// Mein Konto
function renderAccount() {
  $('acName').value = me.name; $('pwUser').value = me.email || me.username || '';
  $('acEmail').textContent = me.email ? `Du meldest dich mit ${me.email} an.` : `Du meldest dich mit dem Benutzernamen „${me.username}“ an. Ein vergessenes Passwort kann ohne E-Mail-Adresse nur ein Admin zurücksetzen. Hinterlegst du eine, meldest du dich künftig damit an.`;
  $('acPlayer').textContent = me.player ? 'So erscheinst du in Ergebnissen, Turnieren und Gruppen.' : 'Mit diesem Konto ist kein Spieler verknüpft.';
  ['profileMsg', 'emailMsg', 'pwMsg', 'delMeMsg'].forEach(id => { $(id).textContent = ''; });
}
function accountForm(form, out, fn) {
  $(form).addEventListener('submit', async e => {
    e.preventDefault();
    try { const text = await fn(); $(form).querySelectorAll('[type=password]').forEach(i => { i.value = ''; }); if (text) msg(text, true, out); }
    catch (err) { msg(err.message, false, out); }
  });
}
accountForm('profileForm', 'profileMsg', async () => { me = await put('me', { name: $('acName').value }); applyUser(); await loadPlayers(); reload(); return 'Name gespeichert.'; });
accountForm('emailForm', 'emailMsg', async () => {
  const r = await put('me/email', { email: $('acNewEmail').value, password: $('acEmailPw').value });
  $('acNewEmail').value = '';
  return `Wir haben einen Link an ${r.email} geschickt. Die Adresse gilt, sobald du ihn öffnest.`;
});
accountForm('pwForm', 'pwMsg', async () => { await put('me/password', { old_password: $('pwOld').value, new_password: $('pwNew').value }); return 'Passwort geändert.'; });
accountForm('delMeForm', 'delMeMsg', async () => {
  if (!confirm('Konto mit allen eigenen Ergebnissen endgültig löschen?')) return '';
  await post('me/delete', { password: $('delMePw').value });
  localStorage.clear(); location.hash = ''; location.reload();
});
