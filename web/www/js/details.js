// Detailansichten und Dialoge für Anlagen und Spieler
function recordsTable(recs, withCourse) {
  return tbl([...(withCourse ? ['Anlage'] : []), 'Art', '#Schläge', 'Spieler', 'Datum', '#Asse', 'Bahnergebnisse'], recs.flatMap(r =>
    r.holders.map((h, i) => `<tr class="rrow" data-rid="${h.id}">${withCourse ? `<td>${i ? '' : courseName(r.course, r.location)}</td>` : ''}<td>${i ? '' : kindTag(r.kind)}</td>
      <td class="num rec">${i ? '' : `<b>${r.total}</b>`}</td><td>${esc(h.player)}</td><td>${fmtDate(h.played_on)}</td><td class="num">${h.aces}</td>
      <td class="strokes">${strokeLine(h.strokes)}</td></tr>`)), 'Keine Runden im gewählten Zeitraum.');
}
function holeStatsHtml(holes) {
  const byCourse = {};
  holes.forEach(h => (byCourse[h.course_id] ??= { name: h.course, holes: [] }).holes.push(h));
  const many = Object.keys(byCourse).length > 1;
  return Object.values(byCourse).map(c => {
    const avgs = c.holes.map(h => h.avg), lo = Math.min(...avgs), hi = Math.max(...avgs);
    const cls = h => lo === hi ? '' : h.avg === lo ? ' class="easy"' : h.avg === hi ? ' class="hard"' : '';
    const row = (label, f) => `<tr><td>${label}</td>` + c.holes.map(h => `<td${cls(h)}>${f(h)}</td>`).join('') + '</tr>';
    return (many ? `<h3>${esc(c.name)}</h3>` : '') + `<p class="muted" style="margin:0 0 6px">${c.holes[0].plays} Runden</p><div class="scroll"><table class="holes-t">` +
      `<tr><th>Bahn</th>${c.holes.map(h => `<th${cls(h)}${h.hole_name ? ` title="${esc(h.hole_name)}"` : ''}>${h.hole}${h.hole_name ? `<span class="hn">${esc(h.hole_name)}</span>` : ''}</th>`).join('')}</tr>` +
      row('Schnitt', h => `<b>${num(h.avg, 2)}</b>`) + row('Beste', h => h.best) + row('Schlechteste', h => h.worst) +
      row('Asse', h => h.aces) + row('Ass-Quote', h => num(h.ace_rate, 0) + ' %') + '</table></div>';
  }).join('') || '<p class="empty">Keine Daten im gewählten Zeitraum.</p>';
}
const recentTable = (rs, col) => tbl(['Datum', col === 'player' ? 'Spieler' : 'Anlage', '#Gesamt', '#Asse', 'Bahnergebnisse'], rs.slice(0, 10).map(r =>
  `<tr class="rrow" data-rid="${r.id}"><td style="white-space:nowrap">${fmtDate(r.played_on)}<span class="kind ${r.kind}">${KIND_LABEL[r.kind]}</span></td>
   <td>${col === 'player' ? esc(r.player) : courseName(r.course, r.location)}</td><td class="num"><b>${r.total}</b></td><td class="num">${r.aces}</td>
   <td class="strokes">${strokeLine(r.strokes)}</td></tr>`), 'Keine Runden im gewählten Zeitraum.');
function detailQuery(key, id) {   // alle Filter oben gelten; nur Anlage bzw. Spieler ist genau dieser Eintrag
  const p = filterQuery(); p.set(key, id); return p.toString();
}
// aktive Filter als Hinweis; key = der Filter, den die Detailansicht selbst festlegt
const periodNote = key => {
  const t = [key !== 'player' && $('fPlayer').value ? $('fPlayer').selectedOptions[0].textContent : '',
             key !== 'course' && $('fCourse').value ? courseSelLabel() : '',
             $('fKind').value ? $('fKind').selectedOptions[0].textContent : '',
             $('fPeriod').value !== 'all' ? $('fPeriod').selectedOptions[0].textContent : ''].filter(Boolean);
  return t.length ? ` · <b>Filter: ${esc(t.join(', '))}</b>` : ''; };

let courseSel = null, playerSel = null, courseSeq = 0, playerSeq = 0;
async function showCourse(id, quiet) {
  const c = courses.find(x => x.id === id); if (!c) return closeCourse();
  courseSel = id; renderCourseTable();
  const seq = ++courseSeq, qs = detailQuery('course', id);
  let st, rs;
  try { [st, rs] = await Promise.all([api('stats?' + qs), api('rounds?' + qs)]); } catch (e) { return msg(e.message, false, 'courseMsg'); }
  if (seq !== courseSeq || courseSel !== id) return;
  const s = st.courses[0] || {}, f = folders.find(x => x.id === c.folder_id);
  const rec = k => st.course_records.find(r => r.kind === k);
  const recLabel = ($('fPlayer').value ? 'Bestes Ergebnis ' : 'Rekord ');
  const recTile = k => rec(k) ? [rl(rec(k).holders[0]?.id, rec(k).total), recLabel + KIND_LABEL[k], rec(k).holders.map(h => rl(h.id, esc(h.player))).join(', ')] : ['–', recLabel + KIND_LABEL[k], ''];
  $('courseView').innerHTML = `<h2>${esc(c.name)}</h2>
    <div class="meta">${[c.location && esc(c.location), f && 'Ordner ' + esc(f.name), c.holes + ' Bahnen'].filter(Boolean).join(' · ')}${periodNote('course')}</div>
    <div class="tour-actions">
      ${c.can_edit ? '<button type="button" class="ghost" data-cact="edit">Bearbeiten</button><button type="button" class="ghost" data-cact="delete">Löschen</button>' : ''}
      <button type="button" class="ghost" data-cact="close">Schließen</button>
    </div>` +
    tilesHtml([[num(s.rounds || 0), 'Runden', s.players ? `${s.players} Spieler` : ''], recTile('training'), recTile('turnier'),
      [s.rounds_tr ? num(s.average_tr, 1) : '–', 'Schnitt Training', s.rounds_tr ? `${s.rounds_tr} Runden` : ''],
      [s.rounds_tu ? num(s.average_tu, 1) : '–', 'Schnitt Turnier', s.rounds_tu ? `${s.rounds_tu} Runden` : ''],
      [num(s.avg_hole, 2), 'Schnitt je Bahn', ''], [num(s.aces || 0), 'Asse', s.rounds ? 'Ass-Quote ' + pct(s.ace_rate) : '']]) +
    `<div class="vchart" id="cvChart" style="margin-top:16px"></div>
     <div class="vchart" id="cvRounds" style="margin-top:10px"></div>
     <h3>${$('fPlayer').value ? 'Bestes Ergebnis' : 'Platzrekorde'}</h3><div class="scroll">${recordsTable(st.course_records, false)}</div>
     <h3>Ergebnisse je Spieler</h3><div class="scroll">${tbl(['Spieler', '#Runden', '#Beste', '#Schnitt', '#Schlechteste', '#Asse', 'Zuletzt'], st.player_course.map(x =>
       `<tr><td>${esc(x.player)}</td><td class="num">${x.rounds}</td><td class="num"><b>${rl(x.best_id, x.best)}</b></td><td class="num">${num(x.average, 1)}</td><td class="num">${rl(x.worst_id, x.worst)}</td><td class="num">${x.aces}</td><td>${fmtDate(x.last)}</td></tr>`))}</div>
     <h3>Bahnstatistik</h3><div class="legend"><span><i class="easy"></i>Leichteste Bahn (niedrigster Schnitt)</span><span><i class="hard"></i>Schwerste Bahn</span></div>${holeStatsHtml(st.holes)}
     <h3>Letzte Runden</h3><div class="scroll">${recentTable(rs, 'player')}</div>`;
  $('courseView').classList.remove('hidden');
  roundChart($('cvChart'), rs, 'course');
  if (st.timeline.length) mountChart($('cvRounds'), roundsChartSpec(st, { sub: `je ${GROUP_LABEL[st.group]}`, height: 170 }));
  if (!quiet) $('courseView').scrollIntoView({ behavior: 'smooth', block: 'start' });
}
function closeCourse() { courseSel = null; $('courseView').classList.add('hidden'); renderCourseTable(); }
$('courseView').addEventListener('click', e => {
  const b = e.target.closest('[data-cact]'); if (!b) return;
  if (b.dataset.cact === 'close') closeCourse();
  if (b.dataset.cact === 'edit') openEditCourse(courseSel);
  if (b.dataset.cact === 'delete') openDeleteCourse(courseSel);
});

async function showPlayer(id, quiet) {
  const p = allPlayers.find(x => x.id === id); if (!p) return closePlayer();
  playerSel = id; renderPlayerTable();
  const seq = ++playerSeq, qs = detailQuery('player', id);
  let st, rs;
  try { [st, rs] = await Promise.all([api('stats?' + qs), api('rounds?' + qs)]); } catch (e) { return msg(e.message, false, 'playerMsg'); }
  if (seq !== playerSeq || playerSel !== id) return;
  const s = st.players[0] || {};
  const best = {};   // beste Bahn(en) je Anlage, bei Gleichstand alle
  st.best_holes.forEach(b => (best[b.course_id] ??= { ...b, list: [] }).list.push(b));
  $('playerView').innerHTML = `<h2>${esc(p.name)}</h2>
    <div class="meta">${[p.access === 'own' && 'Dein Spieler', p.access === 'managed' && 'Von dir verwaltet', p.access === 'shared' && 'Mit dir geteilt', p.tournaments && `${p.tournaments} Turniere`].filter(Boolean).join(' · ')}${periodNote('player')}</div>
    <div class="tour-actions">
      ${p.can_edit ? `<button type="button" class="ghost" data-pact="share">Teilen</button><button type="button" class="ghost" data-pact="edit">Bearbeiten</button>${p.access === 'own' ? '' : '<button type="button" class="ghost" data-pact="delete">Löschen</button>'}` : ''}
      <button type="button" class="ghost" data-pact="close">Schließen</button>
    </div>` +
    tilesHtml([[num(s.rounds || 0), 'Runden', s.holes ? `${num(s.holes)} Bahnen` : ''], [num(s.avg_hole, 2), 'Schnitt je Bahn', ''],
      [s.rounds_tr ? num(s.avg_hole_tr, 2) : '–', 'Training Ø/Bahn', s.rounds_tr ? `${s.rounds_tr} Runden` : ''],
      [s.rounds_tu ? num(s.avg_hole_tu, 2) : '–', 'Turnier Ø/Bahn', s.rounds_tu ? `${s.rounds_tu} Runden` : ''],
      [num(s.aces || 0), 'Asse', s.rounds ? 'Ass-Quote ' + pct(s.ace_rate) : ''], [s.max_aces_round ?? '–', 'Max. Asse je Runde', '']]) +
    `<div class="vchart" id="pvChart" style="margin-top:16px"></div>
     <div class="vchart" id="pvRounds" style="margin-top:10px"></div>
     <h3>Ergebnisse je Anlage</h3><div class="scroll">${tbl(['Anlage', '#Runden', '#Beste', '#Schnitt', '#Schlechteste', '#Asse', 'Zuletzt'], st.player_course.map(x =>
       `<tr><td>${courseName(x.course, x.location)}</td><td class="num">${x.rounds}</td><td class="num"><b>${rl(x.best_id, x.best)}</b></td><td class="num">${num(x.average, 1)}</td><td class="num">${rl(x.worst_id, x.worst)}</td><td class="num">${x.aces}</td><td>${fmtDate(x.last)}</td></tr>`))}</div>
     <div class="grid2">
       <div><h3>Beste Bahn je Anlage</h3><div class="scroll">${tbl(['Anlage', 'Bahn', '#Schnitt', '#Asse', '#Gespielt'], Object.values(best).map(b =>
         `<tr><td>${esc(b.course)}</td><td>${b.list.map(x => `<b>${x.hole}</b>${x.hole_name ? ' ' + esc(x.hole_name) : ''}`).join(', ')}</td><td class="num">${num(b.avg, 2)}</td><td class="num">${b.aces}</td><td class="num">${b.plays}</td></tr>`))}</div></div>
       <div><h3>Meiste Asse in einer Runde</h3><div class="scroll">${tbl(['Anlage', '#Asse', '#Gesamt', 'Datum'], st.most_aces_rounds.map(r =>
         `<tr class="rrow" data-rid="${r.id}"><td>${esc(r.course)}</td><td class="num"><b>${r.aces}</b></td><td class="num">${r.total}</td><td>${fmtDate(r.played_on)}</td></tr>`), 'Keine Asse im gewählten Zeitraum.')}</div></div>
     </div>
     <h3>Letzte Runden</h3><div class="scroll">${recentTable(rs, 'course')}</div>`;
  $('playerView').classList.remove('hidden');
  roundChart($('pvChart'), rs, 'player');
  if (st.timeline.length) mountChart($('pvRounds'), roundsChartSpec(st, { sub: `je ${GROUP_LABEL[st.group]}`, height: 170 }));
  if (!quiet) $('playerView').scrollIntoView({ behavior: 'smooth', block: 'start' });
}
function closePlayer() { playerSel = null; $('playerView').classList.add('hidden'); renderPlayerTable(); }
$('playerView').addEventListener('click', e => {
  const b = e.target.closest('[data-pact]'); if (!b) return;
  if (b.dataset.pact === 'close') return closePlayer();
  if (b.dataset.pact === 'share') return openShare(playerSel);
  const btn = document.querySelector(`#playerTable [data-p${b.dataset.pact === 'edit' ? 'edit' : 'del'}="${playerSel}"]`);
  if (btn) btn.click();
});

$('openPlayer').addEventListener('click', () => { $('playerMsg').textContent = ''; $('playerDlg').dataset.from = ''; openDlg('playerDlg', 'newPlayer'); });
$('openCourse').addEventListener('click', () => {
  $('courseMsg').textContent = ''; nameInputs('newNames', +$('newHoles').value || 0); openDlg('courseDlg', 'newCourse');
});
$('newHoles').addEventListener('input', () => nameInputs('newNames', Math.min(36, Math.max(0, +$('newHoles').value || 0))));
function openEditCourse(id) {
  const c = courses.find(c => c.id == id);
  if (!c) return;
  $('courseMsg').textContent = '';
  $('editDlg').dataset.id = c.id;
  $('editName').value = c.name; $('editLocation').value = c.location || ''; $('editHoles').value = c.holes; $('editFolder').value = c.folder_id || '';
  $('editHoles').disabled = c.rounds > 0;
  $('editHint').textContent = c.rounds > 0
    ? `Auf dieser Anlage sind ${c.rounds} Runde(n) gespeichert. Die Bahnzahl ist deshalb fest.` : '';
  $('editNames').innerHTML = ''; nameInputs('editNames', c.holes, c.hole_names.map(n => n || ''));
  openDlg('editDlg', 'editName');
}
function openDeleteCourse(id) {
  const c = courses.find(c => c.id == id);
  if (!c) return;
  $('courseMsg').textContent = '';
  $('delDlg').dataset.id = c.id;
  $('delText').innerHTML = `Soll die Anlage <b>${esc(c.name)}</b>${c.location ? ' (' + esc(c.location) + ')' : ''} gelöscht werden?`;
  $('delWarn').textContent = c.rounds ? `Auf dieser Anlage sind ${c.rounds} Runde(n) gespeichert. Sie werden ebenfalls gelöscht und gehen in allen Statistiken verloren. Das kann nicht rückgängig gemacht werden.` : '';
  $('delWarn').classList.toggle('hidden', !c.rounds);
  $('delCheckRow').classList.toggle('hidden', !c.rounds);
  $('delCheck').checked = false; $('delBtn').disabled = c.rounds > 0;
  openDlg('delDlg', c.rounds ? 'delCheck' : 'delBtn');
}
$('courseSearch').addEventListener('input', renderCourseTable);
$('playerTable').addEventListener('click', e => {
  const b = e.target.closest('button');
  if (!b) { const r = e.target.closest('[data-pid]'); if (r) { $('playerMsg').textContent = ''; showPlayer(+r.dataset.pid); } return; }
  const p = allPlayers.find(p => p.id == (b.dataset.pedit || b.dataset.pdel)); if (!p) return;
  $('playerMsg').textContent = '';
  if (b.dataset.pedit) {
    $('pEditDlg').dataset.id = p.id; $('pEditName').value = p.name;
    return openDlg('pEditDlg', 'pEditName');
  }
  $('pDelDlg').dataset.id = p.id;
  $('pDelText').innerHTML = `Soll der Spieler <b>${esc(p.name)}</b> gelöscht werden?`;
  const extra = [p.tournaments ? `Der Spieler wird aus ${p.tournaments} Turnier(en) als Teilnehmer entfernt.` : '',
                ].filter(Boolean).join(' ');
  $('pDelWarn').innerHTML = (p.rounds ? `Für diesen Spieler sind ${p.rounds} Runde(n) gespeichert. Sie werden ebenfalls gelöscht und gehen in allen Statistiken und Turnierranglisten verloren. Das kann nicht rückgängig gemacht werden. ` : '') + extra;
  $('pDelWarn').classList.toggle('hidden', !p.rounds && !extra);
  $('pDelCheckRow').classList.toggle('hidden', !p.rounds);
  $('pDelCheck').checked = false; $('pDelBtn').disabled = p.rounds > 0;
  openDlg('pDelDlg', p.rounds ? 'pDelCheck' : 'pDelBtn');
});
$('pDelCheck').addEventListener('change', () => { $('pDelBtn').disabled = !$('pDelCheck').checked; });
$('pEditForm').addEventListener('submit', async e => {
  e.preventDefault();
  try { const p = await api('players/' + $('pEditDlg').dataset.id, { method: 'PUT', body: { name: $('pEditName').value } });
        $('pEditDlg').close(); await loadPlayers(); reload(); if (me.player_id === p.id) me.player = p.name;
        msg(`Spieler „${p.name}“ gespeichert.`, true, 'playerMsg'); } catch (err) { msg(err.message, false, 'pEditDlgMsg'); }
});
$('pDelForm').addEventListener('submit', async e => {
  e.preventDefault();
  const p = allPlayers.find(p => p.id == $('pDelDlg').dataset.id);
  if (!p) return $('pDelDlg').close();
  try {
    const r = await api(`players/${p.id}${p.rounds ? '?force=1' : ''}`, { method: 'DELETE' });
    $('pDelDlg').close();
    if ($('fPlayer').value == p.id) { $('fPlayer').value = ''; saveFilters(); }
    delete entry.scores[p.id];
    await loadPlayers(); reload();
    msg(`Spieler „${r.name}“ gelöscht${r.rounds ? ` (inkl. ${r.rounds} Runde(n))` : ''}.`, true, 'playerMsg');
  } catch (err) { msg(err.message, false, 'pDelDlgMsg'); }
});
$('courseTable').addEventListener('click', e => {
  const g = e.target.closest('[data-fold]');
  if (g) {
    const k = +g.dataset.fold; foldClosed.has(k) ? foldClosed.delete(k) : foldClosed.add(k);
    localStorage.setItem('minigolfFolds', JSON.stringify([...foldClosed])); return renderCourseTable();
  }
  const b = e.target.closest('button');
  if (!b) { const r = e.target.closest('[data-cid]'); if (r) { $('courseMsg').textContent = ''; showCourse(+r.dataset.cid); } return; }
  if (b.dataset.edit) openEditCourse(b.dataset.edit);
  if (b.dataset.delc) openDeleteCourse(b.dataset.delc);
});
$('delCheck').addEventListener('change', () => { $('delBtn').disabled = !$('delCheck').checked; });
$('delForm').addEventListener('submit', async e => {
  e.preventDefault();
  const c = courses.find(c => c.id == $('delDlg').dataset.id);
  if (!c) return $('delDlg').close();
  try {
    const r = await api(`courses/${c.id}${c.rounds ? '?force=1' : ''}`, { method: 'DELETE' });
    $('delDlg').close();
    setCourseSel(selCourses().filter(id => id !== c.id)); saveFilters();
    await loadCourses(); await loadData();
    msg(`Anlage „${r.name}“ gelöscht${r.rounds ? ` (inkl. ${r.rounds} Runde(n))` : ''}.`, true, 'courseMsg');
  } catch (err) { msg(err.message, false, 'delDlgMsg'); }
});
$('editHoles').addEventListener('input', () => nameInputs('editNames', Math.min(36, Math.max(0, +$('editHoles').value || 0))));
$('editForm').addEventListener('submit', async e => {
  e.preventDefault();
  const id = $('editDlg').dataset.id;
  try { const c = await api(`courses/${id}`, { method: 'PUT', body: {
          name: $('editName').value, location: $('editLocation').value, holes: +$('editHoles').value, hole_names: namesOf('editNames'), folder_id: $('editFolder').value || null } });
        $('editDlg').close(); await loadFolders(); await loadCourses($('course').value); await loadData();
        msg(`Anlage „${c.name}“ gespeichert.`, true, 'courseMsg'); } catch (e) { msg(e.message, false, 'editDlgMsg'); }
});
$('playerForm').addEventListener('submit', async e => {
  e.preventDefault();
  try { const p = await api('players', { method: 'POST', body: { name: $('newPlayer').value } });
        const fromEntry = $('playerDlg').dataset.from === 'entry';
        if (fromEntry) entry.players.push(p.id);
        $('newPlayer').value = ''; $('playerDlg').close(); await loadPlayers(); reload();
        msg(`Spieler „${p.name}“ angelegt${fromEntry ? ' und ausgewählt' : ''}.`, true, fromEntry ? 'msg' : 'playerMsg'); } catch (e) { msg(e.message, false, 'playerDlgMsg'); }
});
$('courseForm').addEventListener('submit', async e => {
  e.preventDefault();
  try { const c = await api('courses', { method: 'POST', body: { name: $('newCourse').value, location: $('newLocation').value, holes: +$('newHoles').value, hole_names: namesOf('newNames'), folder_id: $('newFolder').value || null } });
        $('newCourse').value = $('newLocation').value = ''; $('newHoles').value = 18; $('newNames').innerHTML = ''; $('courseDlg').close();
        await loadFolders(); await loadCourses(c.id); await loadData();
        msg(`Anlage „${c.name}“ angelegt.`, true, 'courseMsg'); } catch (e) { msg(e.message, false, 'courseDlgMsg'); }
});
