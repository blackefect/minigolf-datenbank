// Anmeldung, Registrierung, Links aus E-Mails und die öffentlichen Einstellungen (Titel, Farben)
let cfg = JSON.parse(localStorage.getItem('minigolfConfig') || 'null');
let linkToken = null, pendingJoin = sessionStorage.getItem('minigolfJoin');
const mayAddCourse = () => isAdmin() || (canEdit() && cfg?.members_add_courses);

function applyConfig(c) {
  cfg = c; localStorage.setItem('minigolfConfig', JSON.stringify(c));
  document.title = c.title;
  document.querySelector('meta[name="apple-mobile-web-app-title"]').content = c.short_title;
  document.querySelector('meta[name="theme-color"]').content = c.color_primary;
  document.documentElement.style.setProperty('--primary', c.color_primary);
  document.documentElement.style.setProperty('--accent', c.color_accent);
  for (const k of ['title', 'subtitle', 'welcome']) document.querySelectorAll('.cfg-' + k).forEach(el => { el.textContent = c[k]; });
  document.querySelectorAll('.need-reg').forEach(el => el.classList.toggle('hidden', !c.registration_enabled));
  document.querySelectorAll('.cfg-legal').forEach(el => el.replaceChildren(...[['Impressum', c.imprint_url], ['Datenschutz', c.privacy_url]].filter(x => x[1])
    .map(([t, u]) => Object.assign(document.createElement('a'), { textContent: t, href: u, target: '_blank', rel: 'noopener' }))));
}

function showAuth(name) {
  me = null; document.body.className = 'signedout';
  document.querySelectorAll('dialog[open]').forEach(d => d.close());
  if (name === 'register' && !cfg?.registration_enabled) name = 'login';
  $('auth').classList.remove('hidden');
  document.querySelectorAll('[data-auth]').forEach(f => f.classList.toggle('hidden', f.dataset.auth !== name));
  const f = document.querySelector(`[data-auth="${name}"]`);
  if (f.reset) { f.querySelectorAll('[type=password]').forEach(i => { i.value = ''; }); f.querySelector('.msg').textContent = ''; }
  setTimeout(() => f.querySelector('input')?.focus(), 50);
}
function authDone(title, text) { $('doneTitle').textContent = title; $('doneText').textContent = text; showAuth('done'); }

const AUTH = {
  login: d => post('login', d),
  register: async d => {
    const r = await post('register', d);
    authDone('Fast geschafft', r.username ? `Ein Admin schaltet dein Konto noch frei. Danach meldest du dich mit dem Benutzernamen „${r.username}“ an.`
      : `Wir haben eine Nachricht an ${r.email} geschickt. Öffne den Link darin, um dein Konto freizuschalten.`);
  },
  forgot: async d => { await post('password/forgot', d); authDone('Nachricht unterwegs', `Falls es zu ${d.email} ein Konto gibt, bekommst du gleich eine E-Mail mit einem Link.`); },
  password: d => post('password/reset', { ...d, token: linkToken }),
  confirm: d => post('register/confirm', { ...d, token: linkToken }),
};
$('auth').addEventListener('submit', async e => {
  e.preventDefault();
  const f = e.target, out = f.querySelector('.msg'), btn = f.querySelector('[type=submit]');
  btn.disabled = true; out.textContent = '';
  try {
    const user = await AUTH[f.dataset.auth](Object.fromEntries(new FormData(f)));
    if (user) { f.reset(); await enter(user); }
  } catch (err) { out.textContent = err.message; out.className = 'msg err'; }
  finally { btn.disabled = false; }
});
$('auth').addEventListener('click', e => { const a = e.target.closest('[data-goto]'); if (a) { e.preventDefault(); showAuth(a.dataset.goto); } });

// Registrierung mit E-Mail-Adresse oder nur mit Benutzername
function setRegMode(mode) {
  const f = document.querySelector('[data-auth=register]');
  $('regMode').querySelectorAll('button').forEach(b => { b.classList.toggle('on', b.dataset.mode === mode); b.setAttribute('aria-checked', b.dataset.mode === mode); });
  for (const [name, on] of [['email', mode === 'mail'], ['username', mode === 'name']]) {
    f[name].closest('label').classList.toggle('hidden', !on); f[name].required = on; if (!on) f[name].value = '';
  }
  $('regHint').classList.toggle('hidden', mode === 'mail');
}
$('regMode').addEventListener('click', e => { const b = e.target.closest('[data-mode]'); if (b) setRegMode(b.dataset.mode); });
setRegMode('mail');

// Links aus E-Mails: #confirm=…, #password=…, #email=…, #join=…; der Token verschwindet sofort aus der Adresszeile
function openLink() {
  const m = location.hash.match(/^#(confirm|password|email|join)=([\w-]+)$/);
  if (!m) return false;
  history.replaceState(null, '', '#' + (m[1] === 'join' ? 'sharing' : 'overview'));
  linkToken = m[2];
  if (m[1] === 'join') {
    pendingJoin = m[2]; sessionStorage.setItem('minigolfJoin', m[2]);
    if (me) { showTab('sharing'); offerJoin(); }
    return !!me;
  }
  if (m[1] === 'email') {
    post('email/confirm', { token: linkToken }).then(r => authDone('Adresse bestätigt', `Ab jetzt meldest du dich mit ${r.email} an.`))
      .catch(err => authDone('Das hat nicht geklappt', err.message));
  } else showAuth(m[1]);
  return true;
}

const LOCAL_KEYS = ['minigolfEntry', 'minigolfFilter', 'minigolfFolds'];
const forgetLocal = () => LOCAL_KEYS.forEach(k => localStorage.removeItem(k));
async function enter(user) {
  // anderes Konto auf demselben Gerät (z. B. nach abgelaufener Sitzung): nichts vom vorherigen übernehmen
  const last = localStorage.getItem('minigolfUser');
  localStorage.setItem('minigolfUser', user.id);
  if (last && last !== String(user.id)) { forgetLocal(); return location.reload(); }
  me = user;
  $('auth').classList.add('hidden');
  applyUser();
  showTab(currentTab());
  await loadFolders();
  await Promise.all([loadPlayers().then(loadSharing), loadCourses(), loadTournaments()]);
  // eigenen Spieler beim Erfassen vorauswählen
  if (me.player_id && !entry.players.length && enterable().some(p => p.id === me.player_id)) entry.players.push(me.player_id);
  renderEntry();
  await loadData();
  if (isAdmin()) countRegistrations();
  if (pendingJoin) offerJoin();
}
function applyUser() {
  document.body.classList.remove('signedout', 'role-admin', 'role-member', 'role-guest');
  document.body.classList.add('role-' + me.role);
  $('whoName').textContent = me.name; $('whoRole').textContent = me.role_name;
  const initials = me.name.split(/\s+/).map(w => w[0]).slice(0, 2).join('').toUpperCase();
  document.querySelectorAll('.avatar').forEach(a => { a.textContent = initials; });
  document.querySelectorAll('.need-courses').forEach(b => b.classList.toggle('hidden', !mayAddCourse()));
  applyMode();
}
$('logout').addEventListener('click', async () => {
  try { await post('logout'); } catch {}
  forgetLocal();
  location.hash = ''; location.reload();
});
