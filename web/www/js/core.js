// Grundlagen: API, Meldungen, Formatierung, Seitenwechsel
const $ = id => document.getElementById(id);
let courses = [], allPlayers = [], folders = [], me = null, tournaments = [];
const isAdmin = () => me?.role === 'admin', canEdit = () => me && me.role !== 'guest';

async function api(path, opts = {}) {
  const res = await fetch('/api/' + path, {
    headers: { 'Content-Type': 'application/json' }, ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && path !== 'login') showAuth('login');
  if (!res.ok) throw Object.assign(new Error(data.error || 'Der Server antwortet nicht. Bitte gleich noch einmal versuchen.'), { status: res.status, duplicates: data.duplicates });
  return data;
}
const post = (path, body) => api(path, { method: 'POST', body }), put = (path, body) => api(path, { method: 'PUT', body }), del = path => api(path, { method: 'DELETE' });

// Runden speichern; meldet der Server gleiche Runden, wird nachgefragt. null: nicht gespeichert
async function saveRounds(path, body) {
  try { return await post(path, body); }
  catch (e) {
    if (!e.duplicates) throw e;
    return await askDuplicates(e.duplicates) ? post(path, { ...body, allow_duplicate: true }) : null;
  }
}
function askDuplicates(list) {
  const one = list.length === 1, d = $('dupDlg');
  $('dupTitle').textContent = one ? 'Diese Runde gibt es schon' : 'Diese Runden gibt es schon';
  $('dupList').innerHTML = list.map(r => `<div class="item"><div><b>${esc(r.player)}: ${r.total} Schläge</b><span>${fmtDate(r.played_on)}, ${esc(r.course)}, ${KIND_LABEL[r.kind]}</span><span>${r.same_holes ? 'Jede Bahn ist gleich.' : 'Gleiches Gesamtergebnis, einzelne Bahnen unterscheiden sich.'}</span></div></div>`).join('');
  $('dupAsk').textContent = one ? 'Möchtest du trotzdem eine weitere Runde speichern?' : 'Möchtest du trotzdem weitere Runden speichern?';
  $('dupYes').textContent = one ? 'Weitere Runde speichern' : 'Weitere Runden speichern';
  d.returnValue = ''; d.showModal();
  return new Promise(done => d.addEventListener('close', () => done(d.returnValue === 'yes'), { once: true }));
}

function msg(text, ok, id = 'msg') { const m = $(id); m.textContent = text; m.className = 'msg ' + (ok ? 'ok' : 'err'); }
const gmsg = text => { $('gmsg').textContent = text || ''; };
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const norm = t => String(t || '').toLocaleLowerCase('de').normalize('NFD').replace(/[\u0300-\u036f]/g, '');
const icon = name => `<svg class="ic" aria-hidden="true"><use href="#i-${name}"/></svg>`;
function openDlg(id, focusId) {
  const d = $(id); d.querySelectorAll('.msg').forEach(m => { m.textContent = ''; }); d.showModal(); $(focusId)?.focus();
}
document.querySelectorAll('dialog [data-close]').forEach(b => b.addEventListener('click', () => b.closest('dialog').close()));

// --- Formatierung ---
const nRounds = n => `${n} ${n == 1 ? 'Runde' : 'Runden'}`;
const num = (v, d = 0) => v == null ? '–' : Number(v).toLocaleString('de-DE', { minimumFractionDigits: d, maximumFractionDigits: d });
const pct = v => v == null ? '–' : num(v, 1) + ' %';
const fmtDate = d => d ? new Date(d + 'T00:00').toLocaleDateString('de-DE') : '–';
const fmtShort = d => new Date(d + 'T00:00').toLocaleDateString('de-DE', { day: 'numeric', month: 'numeric' });
const tourEnd = t => t.end_on || t.played_on;
const tourSpan = t => t.end_on ? `${t.played_on.slice(0, 4) === t.end_on.slice(0, 4) ? fmtShort(t.played_on) : fmtDate(t.played_on)} – ${fmtDate(t.end_on)}` : fmtDate(t.played_on);
const iso = d => new Date(d.getTime() - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10);
const table = (head, rows, empty = 'Keine Daten im gewählten Zeitraum.') =>
  rows.length ? '<tr>' + head.map(h => h.startsWith('#') ? `<th class="num">${h.slice(1)}</th>` : `<th>${h}</th>`).join('') + '</tr>' + rows.join('')
              : `<tr><td class="empty">${empty}</td></tr>`;
const strokeLine = s => s.map(x => x === 1 ? `<b>${x}</b>` : x).join(' ');
const courseName = (name, loc) => esc(name) + (loc && loc !== name ? `<span class="tag">${esc(loc)}</span>` : '');
const GROUP_LABEL = { month: 'Monat', quarter: 'Quartal', year: 'Jahr' };
function periodLabel(p, g) {
  const d = new Date(p + 'T00:00');
  if (g === 'year') return d.getFullYear();
  if (g === 'quarter') return `Q${Math.floor(d.getMonth() / 3) + 1} ${d.getFullYear()}`;
  return d.toLocaleDateString('de-DE', { month: 'long', year: 'numeric' });
}

const tbl = (...a) => `<table>${table(...a)}</table>`;
const kindTag = k => `<span class="kind ${k}">${KIND_LABEL[k]}</span>`;
const tilesHtml = items => '<div class="tiles">' + items.map(([v, l, d]) =>
  `<div class="tile"><div class="v">${v}</div><div class="l">${l}</div>${d ? `<div class="d">${d}</div>` : ''}</div>`).join('') + '</div>';

// --- Seiten ---
const TABS = { overview: 'Übersicht', rounds: 'Runden', entry: 'Runde erfassen', tournaments: 'Turniere', timeline: 'Verlauf',
               courses: 'Anlagen', sharing: 'Gruppen', account: 'Mein Konto', users: 'Benutzer', settings: 'Einstellungen' };
const NO_FILTER = ['entry', 'tournaments', 'sharing', 'account', 'users', 'settings'];
const currentTab = () => location.hash.slice(1);
function showFilters() {           // eine geöffnete Gruppe oder Person lässt sich ebenfalls filtern
  const page = document.body.dataset.page;
  $('filterBar').classList.toggle('hidden', NO_FILTER.includes(page) && !(page === 'sharing' && (groupSel || playerSel)));
}
function showTab(name) {
  if (!TABS[name] || (name === 'entry' && !canEdit()) || (['users', 'settings'].includes(name) && !isAdmin())) name = 'overview';
  const changed = document.body.dataset.page !== name;
  document.body.dataset.page = name;
  document.querySelectorAll('.tab').forEach(t => t.classList.toggle('hidden', t.dataset.tab !== name));
  document.querySelectorAll('[data-nav]').forEach(b => { const on = b.dataset.nav === name; b.classList.toggle('on', on); on ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current'); });
  $('moreBtn').classList.toggle('on', !['overview', 'rounds', 'entry', 'tournaments'].includes(name));
  $('pageTitle').textContent = TABS[name];
  showFilters();
  closeMore();
  ({ users: loadUsers, settings: loadSettings, sharing: loadSharing, account: renderAccount })[name]?.();
  hideTip(); setTimeout(redrawCharts);
  if (name === 'entry') setTimeout(() => { fitScore(); focusEntry(); });
  if (currentTab() !== name) history.replaceState(null, '', '#' + name);
  if (changed) scrollTo(0, 0);
  wake();
}
document.addEventListener('click', e => { const b = e.target.closest('[data-nav]'); if (b) { e.preventDefault(); showTab(b.dataset.nav); } });
window.addEventListener('hashchange', () => { if (!openLink() && me) showTab(currentTab()); });
function closeMore() { $('rail').classList.remove('open'); $('moreBtn').setAttribute('aria-expanded', 'false'); }
$('moreBtn').addEventListener('click', () => { const on = $('rail').classList.toggle('open'); $('moreBtn').setAttribute('aria-expanded', on); });
$('railShade').addEventListener('click', closeMore);
