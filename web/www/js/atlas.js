// Anlagen aus dem Minigolf-Atlas suchen und in die gemeinsame Liste übernehmen.
// Knöpfe mit data-atlas öffnen die Suche; der Wert ist das Auswahlfeld, das die Anlage bekommt (leer: Seite „Anlagen“).
let atlasFor = '', atlasSeq = 0;
document.addEventListener('click', e => {
  const b = e.target.closest('[data-atlas]'); if (!b) return;
  atlasFor = b.dataset.atlas; $('atlasQ').value = ''; $('atlasHoles').value = 18; $('courseMsg').textContent = '';
  openDlg('atlasDlg', 'atlasQ'); atlasSearch();
});
$('atlasQ').addEventListener('input', () => { clearTimeout(atlasSearch.t); atlasSearch.t = setTimeout(atlasSearch, 200); });

async function atlasSearch() {
  const seq = ++atlasSeq, text = $('atlasQ').value.trim(), words = norm(text).split(/\s+/).filter(Boolean);
  let r;
  try { r = await api('atlas?q=' + encodeURIComponent(text)); } catch (e) { return msg(e.message, false, 'atlasMsg'); }
  if (seq !== atlasSeq) return;
  const listed = words.length ? courses.filter(c => words.every(w => norm(`${c.name} ${c.location || ''}`).includes(w))) : [];
  const hits = r.hits.filter(h => !listed.some(c => c.id === h.course_id));
  $('atlasHits').innerHTML = (listed.length ? '<h3>Schon in der Liste</h3>' + listed.map(c =>
      `<div class="item"><div><b>${esc(c.name)}</b><span>${[c.location && esc(c.location), c.holes + ' Bahnen'].filter(Boolean).join(', ')}</span></div><button type="button" data-acid="${c.id}">${atlasFor ? 'Auswählen' : 'Anzeigen'}</button></div>`).join('') : '') +
    (hits.length ? '<h3>Im Minigolf-Atlas</h3>' + hits.map(h =>
      `<div class="item"><div><b>${esc(h.town)}</b><span>${esc(h.address)}</span><span>${esc(h.system)}${h.approved ? '<span class="tag gold">Turnieranlage</span>' : ''}${h.club ? '<span class="tag">Verein</span>' : ''}</span></div><button type="button" class="ghost" data-akey="${esc(h.key)}">Hinzufügen</button></div>`).join('') : '');
  msg(r.loading ? 'Der Minigolf-Atlas wird gerade geladen. Versuche es in einer Minute noch einmal.'
    : !words.length ? '' : !listed.length && !hits.length ? 'Keine Anlage gefunden. Versuche es nur mit dem Ort oder der Postleitzahl.'
    : r.total > r.hits.length ? `${r.total} Treffer im Atlas, die ersten ${r.hits.length} werden gezeigt.` : '', !r.loading && r.total > 0, 'atlasMsg');
  $('atlasSource').innerHTML = `Quelle: <a href="${esc(r.source)}" target="_blank" rel="noopener">Minigolf-Atlas des Deutschen Minigolfsport Verbandes</a>${r.fetched ? `, Stand ${fmtDate(r.fetched.slice(0, 10))}` : ''}, ohne Gewähr. Er nennt keine Bahnzahl; ändere die 18, wenn die Anlage weniger Bahnen hat.`;
}
$('atlasHits').addEventListener('click', async e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.dataset.acid) { $('atlasDlg').close(); return chooseCourse(+b.dataset.acid); }
  b.disabled = true;
  try { const c = await post('atlas', { key: b.dataset.akey, holes: +$('atlasHoles').value }); $('atlasDlg').close(); await chooseCourse(c.id); }
  catch (err) { b.disabled = false; msg(err.message, false, 'atlasMsg'); }
});
// Anlage dort auswählen, wo die Suche geöffnet wurde
async function chooseCourse(id) {
  if (!courses.some(c => c.id === id)) { await loadCourses(); loadData(); }
  if (!atlasFor) { showCourse(id); return; }
  if (atlasFor === 'tCourse') $('tCourse').innerHTML = $('course').innerHTML;
  if (atlasFor === 'impTCourse') impFillCourses(id);
  $(atlasFor).value = id; $(atlasFor).dispatchEvent(new Event('change', { bubbles: true }));
}
