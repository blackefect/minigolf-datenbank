// --- Filter ---
function periodRange(p) {
  const now = new Date(), y = now.getFullYear(), back = days => iso(new Date(now - days * 864e5));
  switch (p) {
    case 'year': return [`${y}-01-01`, ''];
    case 'lastyear': return [`${y - 1}-01-01`, `${y - 1}-12-31`];
    case '12m': return [iso(new Date(y - 1, now.getMonth(), now.getDate() + 1)), ''];
    case '90d': return [back(89), ''];
    case '30d': return [back(29), ''];
    case 'custom': return [$('fFrom').value, $('fTo').value];
    default: return ['', ''];
  }
}
function filterQuery() {
  const [from, to] = periodRange($('fPeriod').value);
  const p = new URLSearchParams();
  const fp = $('fPlayer').value;
  if (fp) p.set('player', fp === 'mine' ? allPlayers.filter(isMine).map(x => x.id).join(',') || '0' : fp);
  if ($('fCourse').value) p.set('course', $('fCourse').value);
  if (from) p.set('from', from);
  if (to) p.set('to', to);
  if ($('fKind').value) p.set('kind', $('fKind').value);
  p.set('group', $('fGroup').value);
  return p;
}
const FILTER_IDS = ['fPlayer', 'fCourse', 'fKind', 'fPeriod', 'fFrom', 'fTo', 'fGroup'];
function saveFilters() { localStorage.setItem('minigolfFilter', JSON.stringify(Object.fromEntries(FILTER_IDS.map(id => [id, $(id).value])))); }
function restoreFilters() {
  try { const f = JSON.parse(localStorage.getItem('minigolfFilter') || '{}');
        FILTER_IDS.forEach(id => { if (f[id] != null) $(id).value = f[id]; }); } catch {}
  toggleCustom();
}
function toggleCustom() { document.querySelectorAll('.custom').forEach(el => el.classList.toggle('hidden', $('fPeriod').value !== 'custom')); }

FILTER_IDS.filter(id => id !== 'fCourse').forEach(id => $(id).addEventListener('change', () => { toggleCustom(); saveFilters(); reload(); }));
$('fReset').addEventListener('click', () => {
  $('fPlayer').value = $('fCourse').value = $('fFrom').value = $('fTo').value = '';
  setCourseSel([]); renderCoursePicker();
  $('fPeriod').value = 'all'; $('fGroup').value = 'month'; $('fKind').value = '';
  toggleCustom(); saveFilters(); reload();
});

$('fToggle').addEventListener('click', () => $('filterBar').classList.toggle('open'));
function filterSummary() {
  const t = id => $(id).value ? $(id).selectedOptions[0].textContent : '';
  const parts = [t('fPlayer'), $('fCourse').value ? courseSelLabel() : '', t('fKind'), $('fPeriod').value !== 'all' ? t('fPeriod') : ''].filter(Boolean);
  $('fSummary').textContent = parts.length ? parts.join(' · ') : 'keine';
}
const filterActive = () => ['fPlayer', 'fCourse', 'fKind'].some(id => $(id).value) || $('fPeriod').value !== 'all';
