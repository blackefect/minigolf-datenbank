// Ordner verwalten
function renderFolderList() {
  $('folderList').innerHTML = folders.length ? folders.map(f => `<div class="row" data-fid="${f.id}">
      <input value="${esc(f.name)}" maxlength="60" aria-label="Ordnername">
      <span class="muted" style="white-space:nowrap">${f.courses} ${f.courses == 1 ? 'Anlage' : 'Anlagen'}</span>
      <button type="button" class="ghost" data-act="save">Umbenennen</button><button type="button" class="del" data-act="del">Löschen</button></div>`).join('')
    : '<div class="empty">Noch keine Ordner angelegt.</div>';
}
async function foldersChanged() { await loadFolders(); renderFolderList(); await loadCourses($('course').value); await loadData(); }
$('openFolders').addEventListener('click', () => { $('courseMsg').textContent = ''; renderFolderList(); openDlg('folderDlg', 'newFolderName'); });
$('folderForm').addEventListener('submit', async e => {
  e.preventDefault();
  const name = $('newFolderName').value.trim(); if (!name) return;
  try { await api('folders', { method: 'POST', body: { name } }); $('newFolderName').value = '';
        await foldersChanged(); msg(`Ordner „${name}“ angelegt.`, true, 'folderDlgMsg'); } catch (err) { msg(err.message, false, 'folderDlgMsg'); }
});
$('folderList').addEventListener('click', async e => {
  const b = e.target.closest('[data-act]'); if (!b) return;
  const r = b.closest('[data-fid]'), f = folders.find(f => f.id == r.dataset.fid);
  try {
    if (b.dataset.act === 'save') {
      await api(`folders/${f.id}`, { method: 'PUT', body: { name: r.querySelector('input').value } });
      await foldersChanged(); msg('Ordner umbenannt.', true, 'folderDlgMsg');
    } else if (confirm(`Ordner „${f.name}“ löschen?${f.courses ? ` Die ${f.courses} Anlage(n) darin bleiben erhalten und sind danach ohne Ordner.` : ''}`)) {
      await api(`folders/${f.id}`, { method: 'DELETE' });
      await foldersChanged(); msg(`Ordner „${f.name}“ gelöscht.`, true, 'folderDlgMsg');
    }
  } catch (err) { msg(err.message, false, 'folderDlgMsg'); }
});
