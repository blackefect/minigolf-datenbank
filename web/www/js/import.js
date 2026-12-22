// Turnierergebnis importieren (Link zur Ergebnisseite oder Bild)
const imp = { mode: 'link', src: null, image: null, detail: null, rows: [], suggest: [] };
const impPid = () => { const v = $('impPlayer').value; return v ? +v : null; };
const impIsNew = () => $('impTour').value === 'new';
function impTarget() {   // Zielturnier: Bahnzahl, Runden, Teilnehmer
  if (impIsNew()) {
    const cv = $('impTCourse').value;
    return { holes: cv === 'new' ? imp.src?.holes : courses.find(c => c.id == cv)?.holes,
             round_count: Math.min(10, Math.max(1, +$('impTRounds').value || 1)), player_ids: [], group_id: +$('impTGroup').value || null };
  }
  const t = tournaments.find(t => t.id == $('impTour').value);
  const src = imp.detail || t, pid = impPid();
  return t ? { holes: t.holes, round_count: pid ? tourNeed(src, pid) : t.round_count, player_ids: src.player_ids, group_id: t.group_id } : null;
}
const impPlayers = () => enterable(impTarget()?.group_id);          // für diese Spieler darf ich in das Zielturnier übernehmen
const impDone = () => {   // bereits erfasste Runden des gewählten Spielers im Zielturnier: {runde: schläge}
  if (impIsNew()) return {};
  const x = imp.detail?.standings.find(x => x.player_id === impPid());
  return x ? Object.fromEntries(Object.entries(x.rounds).map(([r, v]) => [r, v.strokes])) : {};
};
const impStatus = (text, ok) => msg(text, ok, 'impStatus');
const sumOf = a => a.reduce((s, v) => s + (v || 0), 0);

async function openImport(tid) {
  $('tourMsg').textContent = '';
  Object.assign(imp, { src: null, image: null, detail: null, rows: [], suggest: [] });
  impBulkOff();
  $('impUrl').value = ''; $('impSource').classList.add('hidden');
  $('impPreview').classList.add('hidden'); $('impPreview').classList.remove('big'); $('impPreview').removeAttribute('src');
  $('impResult').classList.add('hidden'); $('impSave').disabled = true;
  $('impStatus').textContent = ''; $('importDlgMsg').textContent = '';
  $('impPlayer').value = '';
  const pick = tournaments.find(t => t.id === tid) || tournaments.find(t => t.id === tourSel) || tournaments.find(t => !tourComplete(t));
  impFillTours(pick ? pick.id : 'new');
  impFillCourses('');
  $('impTGroup').innerHTML = groupOptions(); $('impTGroupRow').classList.toggle('hidden', !sharing.groups.length);
  $('impTName').value = $('impTEnd').value = ''; $('impTDate').value = iso(new Date()); $('impTRounds').value = 1;
  impSetMode(imp.mode);
  $('importDlg').showModal(); (imp.mode === 'link' ? $('impUrl') : $('impDrop')).focus();
  await impTourChanged();
}
function impFillTours(sel) {
  $('impTour').innerHTML = tournaments.map(t => `<option value="${t.id}">${esc(t.name)} · ${tourSpan(t)} · ${esc(t.course)}</option>`).join('') +
    '<option value="new">Neues Turnier anlegen …</option>';
  $('impTour').value = sel;
}
function impFillCourses(sel) {
  const opt = c => `<option value="${c.id}">${esc(c.name)}${c.location ? ' (' + esc(c.location) + ')' : ''} · ${c.holes} Bahnen</option>`;
  $('impTCourse').innerHTML = '<option value="">Anlage wählen …</option>' + courses.map(opt).join('') +
    (imp.src?.course && mayAddCourse() ? `<option value="new">Neue Anlage: ${esc(imp.src.course)} · ${imp.src.holes} Bahnen</option>` : '');
  $('impTCourse').value = sel ?? '';
}
function impSetMode(mode) {
  imp.mode = mode;
  document.querySelectorAll('#impMode button').forEach(b => { b.classList.toggle('on', b.dataset.mode === mode); b.setAttribute('aria-checked', b.dataset.mode === mode); });
  $('impLinkBox').classList.toggle('hidden', mode !== 'link');
  $('impShotBox').classList.toggle('hidden', mode !== 'shot');
}
$('impMode').addEventListener('click', e => {
  const b = e.target.closest('[data-mode]'); if (!b || b.dataset.mode === imp.mode) return;
  impSetMode(b.dataset.mode);
  Object.assign(imp, { src: null, image: null, rows: [] });
  impBulkOff();
  $('impSource').classList.add('hidden'); $('impPreview').classList.add('hidden'); $('impStatus').textContent = '';
  impFillCourses($('impTCourse').value === 'new' ? '' : $('impTCourse').value);
  impAssign(); impRender();
  (imp.mode === 'link' ? $('impUrl') : $('impDrop')).focus();
});
async function impTourChanged() {
  $('impNewTour').classList.toggle('hidden', !impIsNew());
  imp.detail = null;
  if (!impIsNew()) {
    try { imp.detail = await api('tournaments/' + $('impTour').value); } catch (e) { return msg(e.message, false, 'importDlgMsg'); }
  }
  impFillPlayers();
}
function impFillPlayers() {
  const keep = $('impPlayer').value, inT = new Set(impTarget()?.player_ids || []);
  const opt = p => `<option value="${p.id}">${esc(p.name)}</option>`;
  const own = impPlayers(), others = own.filter(p => !inT.has(p.id));
  $('impPlayer').innerHTML = '<option value="">Spieler wählen …</option>' +
    (inT.size ? `<optgroup label="Teilnehmer">${own.filter(p => inT.has(p.id)).map(opt).join('')}</optgroup>` : '') +
    (others.length ? `<optgroup label="${inT.size ? 'Weitere Spieler (werden als Teilnehmer ergänzt)' : 'Spieler'}">${others.map(opt).join('')}</optgroup>` : '');
  const has = v => v && [...$('impPlayer').options].some(o => o.value === v);
  $('impPlayer').value = [keep, String(imp.src?.match?.player_id || '')].find(has) || '';
  impMatch(); impPlayerChanged();
}
const impPlayerChanged = () => { impAssign(); impRender(); };
$('impTGroup').addEventListener('change', impFillPlayers);
$('impTour').addEventListener('change', async () => {
  const before = impTarget()?.holes;
  await impTourChanged();
  if (imp.mode === 'shot' && imp.image && impTarget()?.holes && impTarget().holes !== before) impRunOcr();
});
$('impTCourse').addEventListener('change', () => {
  if (imp.mode === 'shot' && imp.image && impTarget()?.holes && imp.rows[0]?.strokes.length !== impTarget().holes) impRunOcr();
  else { impAssign(); impRender(); }
});
$('impTRounds').addEventListener('input', () => { impAssign(); impRender(); });
$('impPlayer').addEventListener('change', impPlayerChanged);

// Link einlesen
async function impFetchLink() {
  const url = $('impUrl').value.trim();
  if (!url) return impStatus('Bitte den Link zur Ergebnisseite einfügen.', false);
  impStatus('Seite wird geladen …', true); $('impFetch').disabled = true;
  let r;
  try { r = await api('import/link', { method: 'POST', body: { url } }); }
  catch (e) { return impStatus(e.message, false); }
  finally { $('impFetch').disabled = false; }
  impBulkOff();
  imp.src = r;
  if (r.overview) return impBulkStart(r);
  const totals = r.rounds.map(x => sumOf(x.strokes));
  $('impSource').innerHTML = `<b>${esc(r.player)}</b> · ${esc(r.tournament)} · ${fmtDate(r.played_on)}` +
    `<div class="muted">Anlage: ${esc(r.course || 'unbekannt')} · ${r.holes} Bahnen · ${r.rounds.length} von ${r.round_count} Runden gespielt (${totals.join(' / ')}, gesamt ${sumOf(totals)})` +
    `${r.skipped.length ? ` · Runde ${r.skipped.join(', ')} unvollständig, nicht übernommen` : ''}</div>`;
  $('impSource').classList.remove('hidden');
  // Vorschläge: Turnier, Anlage, Spieler
  const m = r.match;
  impFillCourses(m.course_id || (mayAddCourse() && r.course ? 'new' : ''));
  $('impTName').value = r.tournament; $('impTDate').value = r.played_on || iso(new Date()); $('impTEnd').value = ''; $('impTRounds').value = Math.min(10, r.round_count || 1);
  impFillTours(m.tournament_id || 'new');
  await impTourChanged();
  $('impPlayer').value = m.player_id || '';
  imp.rows = r.rounds.map(x => ({ label: 'R' + x.round, strokes: x.strokes.slice(), shown: sumOf(x.strokes), pref: x.round, round: '', exact: true }));
  $('impTextBox').classList.add('hidden');
  $('impResult').classList.remove('hidden');
  impStatus(`Eingelesen. ${m.tournament_id ? 'Das Turnier ist ein Vorschlag, bitte prüfen.' : 'Kein passendes Turnier gefunden: Es wird neu angelegt, oder du wählst oben eines.'}${
    $('impPlayer').value ? '' : m.player_id ? ` Für ${r.player} wähle zuerst eure Gruppe.` : ` Wähle bitte, zu wem die Ergebnisse von ${r.player} gehören.`}`, true);
  impPlayerChanged();
}
$('impFetch').addEventListener('click', impFetchLink);

// --- Gesamtergebnis: mehrere Spieler auswählen ---
function impBulkOff() {
  imp.bulk = null;
  $('impBulk').classList.add('hidden');
  $('impSave').textContent = 'Übernehmen';
  $('impPlayer').closest('label').classList.remove('hidden');
}
async function impBulkStart(r) {
  const playedMax = Math.max(0, ...r.players.map(p => p.played));
  imp.bulk = { players: r.players.map(p => ({ ...p, on: false, target: '' })) };
  $('impSource').innerHTML = `<b>${esc(r.tournament)}</b> · ${fmtDate(r.played_on)} · Gesamtergebnis` +
    `<div class="muted">Anlage: ${esc(r.course || 'unbekannt')} · ${r.holes} Bahnen · ${r.round_count} Runden · ${r.players.length} Spieler</div>`;
  $('impSource').classList.remove('hidden');
  const m = r.match;
  impFillCourses(m.course_id || (mayAddCourse() && r.course ? 'new' : ''));
  $('impTName').value = r.tournament; $('impTDate').value = r.played_on || iso(new Date()); $('impTEnd').value = '';
  $('impTRounds').value = Math.min(10, r.round_count || playedMax || 1);
  impFillTours(m.tournament_id || 'new');
  await impTourChanged();
  $('impPlayer').closest('label').classList.add('hidden');
  $('impResult').classList.add('hidden');
  const classes = [...new Set(r.players.map(p => p.class))];
  $('impBulkClass').innerHTML = '<option value="">Alle Klassen</option>' + classes.map(c => `<option>${esc(c)}</option>`).join('');
  $('impBulkSearch').value = '';
  $('impBulk').classList.remove('hidden');
  impBulkRender();
  const n = imp.bulk.players.filter(p => p.on).length;
  impStatus(`Gesamtergebnis eingelesen. ${n ? `${n} ${n === 1 ? 'bekannter Spieler ist' : 'bekannte Spieler sind'} vorausgewählt.` : 'Hake die Zeilen an, die du übernehmen möchtest.'}${sharing.groups.length ? ' Für Mitspieler wähle beim neuen Turnier eure Gruppe.' : ''} Turnier und Zuordnung bitte prüfen.`, true);
}
// erkannte Spieler vorauswählen, soweit sie im Zielturnier erfasst werden dürfen (hängt von dessen Gruppe ab)
function impMatch() {
  const ok = new Set(impPlayers().map(p => p.id));
  imp.bulk?.players.forEach(p => {
    if (p.target && !ok.has(+p.target)) { p.target = ''; p.on = false; }
    if (!p.target && ok.has(p.player_id)) { p.target = String(p.player_id); p.on = true; }
  });
}
const impBulkVisible = () => {
  const q = $('impBulkSearch').value.trim().toLowerCase(), c = $('impBulkClass').value;
  return imp.bulk.players.filter(p => (!c || p.class === c) && (!q || (p.name + ' ' + p.club).toLowerCase().includes(q)));
};
function impBulkRender() {
  const all = imp.bulk.players, vis = impBulkVisible(), n = impTarget()?.round_count;
  const opts = p => '<option value="">Spieler wählen …</option>' +
    impPlayers().map(x => `<option value="${x.id}" ${p.target === String(x.id) ? 'selected' : ''}>${esc(x.name)}</option>`).join('');
  $('impBulkTable').innerHTML = `<thead><tr><th></th><th>Klasse</th><th class="num">Platz</th><th>Spieler</th><th>Verein</th><th class="num">Runden</th><th class="num">Gesamt</th><th>Gehört zu</th></tr></thead><tbody>` +
    vis.map(p => `<tr class="${p.on ? 'on' : ''}" data-href="${esc(p.href)}">
      <td><input type="checkbox" data-f="on" ${p.on ? 'checked' : ''} aria-label="${esc(p.name)} übernehmen" ${p.played ? '' : 'disabled'}></td>
      <td>${esc(p.class)}</td><td class="num">${p.place ?? '–'}</td><td><b>${esc(p.name)}</b></td><td class="muted club" title="${esc(p.club)}">${esc(p.club)}</td>
      <td class="num">${p.played}${n && p.played < n ? ` <span class="muted">von ${n}</span>` : ''}</td><td class="num">${p.total ?? '–'}</td>
      <td>${p.on ? `<select data-f="target">${opts(p)}</select>` : ''}</td></tr>`).join('') +
    (vis.length ? '' : '<tr><td colspan="8" class="muted">Keine Spieler gefunden.</td></tr>') + '</tbody>';
  const sel = all.filter(p => p.on).length;
  $('impBulkCount').textContent = `${sel} von ${all.length} ausgewählt`;
  $('impSave').disabled = !sel;
  $('impSave').textContent = sel ? `${sel} Spieler übernehmen` : 'Übernehmen';
}
function impBulkPick(p, on) {
  p.on = on;
  const own = impPlayers();
  if (on && !p.target && own.length === 1) p.target = String(own[0].id);
}
$('impBulkTable').addEventListener('change', e => {
  const tr = e.target.closest('[data-href]'); if (!tr) return;
  const p = imp.bulk.players.find(x => x.href === tr.dataset.href);
  if (e.target.dataset.f === 'on') impBulkPick(p, e.target.checked);
  if (e.target.dataset.f === 'target') p.target = e.target.value;
  impBulkRender();
});
$('impBulkTable').addEventListener('click', e => {   // Klick in die Zeile = an-/abwählen
  const tr = e.target.closest('[data-href]'); if (!tr || e.target.closest('input, select')) return;
  const p = imp.bulk.players.find(x => x.href === tr.dataset.href);
  if (p.played) { impBulkPick(p, !p.on); impBulkRender(); }
});
$('impBulkSearch').addEventListener('input', () => impBulkRender());
$('impBulkClass').addEventListener('change', () => impBulkRender());
$('impBulkNone').addEventListener('click', () => { imp.bulk.players.forEach(p => { p.on = false; }); impBulkRender(); });
async function impBulkSave() {
  const t = impTarget(), isNew = impIsNew(), err = m => msg(m, false, 'importDlgMsg');
  if (isNew && !$('impTName').value.trim()) return err('Bitte einen Turniernamen eingeben.');
  if (isNew && !$('impTCourse').value) return err('Bitte die Anlage des neuen Turniers wählen.');
  if (!t?.holes) return err('Bitte ein Turnier wählen.');
  if (t.holes !== imp.src.holes) return err(`Das gewählte Turnier hat ${t.holes} Bahnen, die Ergebnisseite ${imp.src.holes}.`);
  const sel = imp.bulk.players.filter(p => p.on);
  const open = sel.find(p => !p.target);
  if (open) return err(`Bitte wählen, zu wem die Ergebnisse von ${open.name} gehören.`);
  const twice = sel.map(p => p.target).filter((v, i, a) => a.indexOf(v) !== i);
  if (twice.length) return err('Ein Spieler ist mehreren Einträgen zugeordnet: ' + impPlayers().find(x => x.id == twice[0])?.name);
  const body = { url: imp.src.url, cut: $('impCut').checked,
    players: sel.map(p => ({ href: p.href, name: p.name, player_id: +p.target })) };
  if (isNew) {
    const cv = $('impTCourse').value;
    body.new_tournament = { name: $('impTName').value.trim(), played_on: $('impTDate').value, end_on: $('impTEnd').value || null, group_id: t.group_id,
      round_count: Math.min(10, Math.max(1, +$('impTRounds').value || 1)), note: 'Quelle: ' + imp.src.url,
      ...(cv === 'new' ? { new_course: { name: imp.src.course, holes: imp.src.holes, hole_names: imp.src.hole_names } } : { course_id: +cv }) };
  } else body.tournament_id = +$('impTour').value;
  $('impSave').disabled = true;
  msg(`Einzelergebnisse von ${sel.length} Spielern werden geladen und gespeichert …`, true, 'importDlgMsg');
  try {
    const r = await saveRounds('import/bulk', body);
    if (!r) { err('Nicht übernommen, das Ergebnis gab es schon.'); return void ($('impSave').disabled = false); }
    $('importDlg').close();
    await Promise.all([loadPlayers(), isNew ? loadCourses() : null]);
    tourSel = r.tournament_id; await loadTournaments(); reload();
    const rn = r.imported.reduce((a, x) => a + x.rounds.length, 0);
    msg(`${r.imported.length} Spieler mit zusammen ${rn} Runden in „${r.tournament}“ übernommen.` +
        (r.skipped.length ? ` Bereits vollständig erfasst: ${r.skipped.join(', ')}.` : ''), true, 'tourMsg');
    if (location.hash !== '#tournaments') showTab('tournaments');
  } catch (ex) { err(ex.message); $('impSave').disabled = false; }
}
$('impUrl').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); impFetchLink(); } });

// Screenshot: Einfügen, Ziehen oder Auswählen
function impLoadBlob(blob) {
  if (!blob || !/^image\//.test(blob.type || 'image/')) return impStatus('Das ist kein Bild.', false);
  const url = URL.createObjectURL(blob), im = new Image();
  im.onload = () => {
    const f = Math.min(1, 3000 / Math.max(im.naturalWidth, im.naturalHeight));
    const c = document.createElement('canvas');
    c.width = Math.round(im.naturalWidth * f); c.height = Math.round(im.naturalHeight * f);
    const g = c.getContext('2d'); g.fillStyle = '#fff'; g.fillRect(0, 0, c.width, c.height); g.drawImage(im, 0, 0, c.width, c.height);
    URL.revokeObjectURL(url);
    imp.image = c.toDataURL('image/png');
    $('impPreview').src = imp.image; $('impPreview').classList.remove('hidden');
    impRunOcr();
  };
  im.onerror = () => { URL.revokeObjectURL(url); impStatus('Das Bild konnte nicht geladen werden.', false); };
  im.src = url;
}
window.addEventListener('paste', e => {
  if (!$('importDlg').open) return;
  const item = [...(e.clipboardData?.items || [])].find(i => i.type.startsWith('image/'));
  if (item) { e.preventDefault(); if (imp.mode !== 'shot') impSetMode('shot'); impLoadBlob(item.getAsFile()); return; }
  // eingefügter Link außerhalb des Linkfelds: direkt einlesen
  const text = e.clipboardData?.getData('text') || '';
  if (/^\s*https?:\/\/\S+\s*$/.test(text) && e.target !== $('impUrl') && !e.target.closest?.('input')) {
    e.preventDefault(); impSetMode('link'); $('impUrl').value = text.trim(); impFetchLink();
  }
});
$('impPick').addEventListener('click', () => $('impFile').click());
$('impFile').addEventListener('change', () => { impLoadBlob($('impFile').files[0]); $('impFile').value = ''; });
['dragenter', 'dragover'].forEach(ev => $('impDrop').addEventListener(ev, e => { e.preventDefault(); $('impDrop').classList.add('over'); }));
['dragleave', 'drop'].forEach(ev => $('impDrop').addEventListener(ev, () => $('impDrop').classList.remove('over')));
$('impDrop').addEventListener('drop', e => { e.preventDefault(); impLoadBlob(e.dataTransfer.files[0]); });
$('impPreview').addEventListener('click', () => $('impPreview').classList.toggle('big'));

async function impRunOcr() {
  const holes = impTarget()?.holes;
  if (!imp.image) return;
  if (!holes) return impStatus('Bitte zuerst Turnier bzw. Anlage wählen, damit die Bahnzahl feststeht.', false);
  impStatus('Screenshot wird ausgelesen …', true);
  $('impSave').disabled = true;
  let r;
  const image = imp.image, hand = $('impKind').value === 'hand';
  try { r = await post(hand ? 'import/handwriting' : 'import/screenshot', { image, holes }); }
  catch (e) { return impStatus('Auslesen fehlgeschlagen: ' + e.message, false); }
  if (imp.image !== image || impTarget()?.holes !== holes) return;    // inzwischen geändert
  imp.suggest = r.player_ids || [];
  imp.rows = hand ? r.columns.map((c, i) => ({ label: 'Spalte ' + (i + 1), strokes: c.strokes, shown: c.shown_total, round: '', images: c.images, sure: c.sure })) : r.candidates.map(c => ({ label: c.label || '', strokes: c.strokes.slice(0, holes), shown: c.shown_total, round: '' }));
  const n = imp.rows.length, full = imp.rows.filter(x => !x.strokes.includes(null)).length;
  if (!n) { imp.rows = [impEmptyRow()]; impStatus('Keine Runde erkannt. Prüfe, ob bei „Schrift“ das Richtige gewählt ist, oder trage die Schläge von Hand ein.', false); }
  else impStatus(`${n} ${n === 1 ? 'Runde' : 'Runden'} erkannt${full < n ? ', davon ' + (n - full) + ' unvollständig' : ''}. Bitte mit dem Screenshot vergleichen.`, true);
  if (!$('impPlayer').value && imp.suggest.length) {
    const inT = impTarget()?.player_ids || [];
    $('impPlayer').value = imp.suggest.find(id => inT.includes(id)) ?? imp.suggest[0];
  }
  $('impText').textContent = r.text || '(kein Text erkannt)';
  $('impTextBox').classList.toggle('hidden', hand);
  $('impResult').classList.remove('hidden');
  impPlayerChanged();
}
const impEmptyRow = () => ({ label: 'manuell', strokes: Array(impTarget()?.holes || 18).fill(null), shown: null, round: '' });
$('impKind').addEventListener('change', impRunOcr);
$('impAddRow').addEventListener('click', () => { imp.rows.push(impEmptyRow()); impAssign(true); impRender(); });

// Runden den Turnierrunden zuordnen; identische, schon erfasste Runden werden nicht erneut übernommen
function impAssign(onlyNew) {
  const n = impTarget()?.round_count || 1, done = impDone();
  const same = (a, b) => a && b && a.length === b.length && a.every((v, i) => v === b[i]);
  const used = new Set(Object.keys(done).map(Number));
  if (onlyNew) imp.rows.forEach(x => x.round && used.add(+x.round));
  const todo = imp.rows.filter(x => !(onlyNew && (x.round || x.dup)));
  for (const x of todo) {
    x.dup = Object.keys(done).find(r => same(done[r], x.strokes)) || null;
    x.round = '';
    if (!x.dup && x.pref && x.pref <= n && !used.has(x.pref)) { x.round = x.pref; used.add(x.pref); }
  }
  for (const x of todo) {
    if (x.round || x.dup) continue;
    for (let r = 1; r <= n; r++) if (!used.has(r)) { x.round = r; used.add(r); break; }
  }
}
function impCheck(x) {
  const holes = impTarget()?.holes, sum = sumOf(x.strokes);
  const miss = x.strokes.map((v, i) => v ? null : i + 1).filter(Boolean);
  let st;
  if (holes && x.strokes.length !== holes) st = ['err', `Das Turnier hat ${holes} Bahnen, hier sind es ${x.strokes.length}`];
  else if (x.dup && !x.round) st = ['mut', `Bereits als Runde ${x.dup} erfasst`];
  else if (miss.length) st = ['err', miss.length > 3 ? `${miss.length} Bahnen fehlen` : `Bahn ${miss.join(', ')} fehlt`];
  else if (x.shown != null && x.shown !== sum) st = ['err', `Summe laut Quelle ${x.shown}, eingetragen ${sum}`];
  else if (x.exact) st = ['ok', 'Laut Seite'];
  else if (x.shown != null) st = ['ok', 'Summe stimmt mit Bild überein'];
  else st = ['mut', 'Keine Summe im Bild gefunden, bitte prüfen'];
  return { sum, ok: !miss.length && (!holes || x.strokes.length === holes), st };
}
// Tabelle wie bei „Runde erfassen“: Bahnen als Zeilen, Runden als Spalten (passt auch aufs Handy)
function impRender() {
  if (imp.bulk) return impBulkRender();
  const t = impTarget();
  if (!imp.rows.length) { $('impTable').innerHTML = ''; $('impSave').disabled = true; return; }
  const done = impDone(), width = Math.max(...imp.rows.map(x => x.strokes.length)), n = t?.round_count || 1;
  const off = x => x.round ? '' : ' off';
  const head = '<thead><tr><th>Bahn</th>' + imp.rows.map((x, k) => {
    const opts = '<option value="">–</option>' + Array.from({ length: n }, (_, i) => i + 1)
      .map(r => `<option value="${r}" ${done[r] ? 'disabled' : ''} ${+x.round === r ? 'selected' : ''}>R${r}${done[r] ? ' (erfasst)' : ''}</option>`).join('');
    return `<th><select data-f="round" data-k="${k}" aria-label="Turnierrunde">${opts}</select><span class="src">${esc(x.label || '–')}</span></th>`;
  }).join('') + '</tr></thead>';
  const body = '<tbody>' + Array.from({ length: width }, (_, h) => `<tr><td><b>${h + 1}</b></td>` + imp.rows.map((x, k) =>
    h < x.strokes.length
      ? `<td>${x.images?.[h] ? `<img class="crop" src="${x.images[h]}" alt="">` : ''}<input data-k="${k}" data-h="${h}" inputmode="numeric" maxlength="1" value="${x.strokes[h] ?? ''}" class="${(x.strokes[h] ? x.sure && !x.sure[h] ? 'unsure' : '' : 'bad') + off(x)}" aria-label="Runde ${x.label} Bahn ${h + 1}"></td>`
      : '<td></td>').join('') + '</tr>').join('') + '</tbody>';
  const foot = '<tfoot><tr><td>Summe</td>' + imp.rows.map((x, k) => `<td class="sum${off(x)}" data-sum="${k}"></td>`).join('') + '</tr>' +
    '<tr><td>Prüfung</td>' + imp.rows.map((x, k) => `<td><span class="st" data-st="${k}"></span></td>`).join('') + '</tr></tfoot>';
  $('impTable').innerHTML = head + body + foot;
  imp.rows.forEach((x, k) => impUpdateRow(k));
  $('impSave').disabled = false;
}
function impUpdateRow(k) {
  const x = imp.rows[k], c = impCheck(x), tb = $('impTable');
  tb.querySelectorAll(`input[data-k="${k}"]`).forEach(i => i.classList.toggle('off', !x.round));
  const sum = tb.querySelector(`[data-sum="${k}"]`); sum.textContent = c.sum || '–'; sum.classList.toggle('off', !x.round);
  const st = tb.querySelector(`[data-st="${k}"]`); st.className = 'st ' + c.st[0]; st.textContent = c.st[1];
}
$('impTable').addEventListener('input', e => {
  if (e.target.dataset.h == null) return;
  const k = +e.target.dataset.k, h = +e.target.dataset.h, x = imp.rows[k];
  const v = e.target.value.replace(/\D/g, '').slice(-1); e.target.value = v;
  x.strokes[h] = +v >= 1 && +v <= 7 ? +v : null;
  x.exact = false;
  e.target.classList.toggle('bad', !x.strokes[h]); e.target.classList.remove('unsure');
  if (x.strokes[h]) $('impTable').querySelector(`input[data-k="${k}"][data-h="${h + 1}"]`)?.select();   // weiter zur nächsten Bahn
  impUpdateRow(k);
});
$('impTable').addEventListener('change', e => {
  if (e.target.dataset.f !== 'round') return;
  const k = +e.target.dataset.k;
  imp.rows[k].round = e.target.value ? +e.target.value : '';
  impUpdateRow(k);
});
$('impTable').addEventListener('focusin', e => { if (e.target.dataset.h != null) e.target.select(); });

$('importForm').addEventListener('submit', async e => {
  e.preventDefault();
  if (imp.bulk) return impBulkSave();
  const t = impTarget(), pid = impPid(), isNew = impIsNew();
  const err = m => msg(m, false, 'importDlgMsg');
  if (isNew && !$('impTName').value.trim()) return err('Bitte einen Turniernamen eingeben.');
  if (isNew && !$('impTCourse').value) return err('Bitte die Anlage des neuen Turniers wählen.');
  if (!t?.holes) return err('Bitte ein Turnier wählen.');
  if (!pid) return err('Bitte den Spieler wählen.');
  const sel = imp.rows.filter(x => x.round);
  if (!sel.length) return err('Bitte mindestens einer Runde eine Turnierrunde zuordnen.');
  if (new Set(sel.map(x => x.round)).size !== sel.length) return err('Jede Turnierrunde darf nur einmal vorkommen.');
  const bad = sel.find(x => !impCheck(x).ok);
  if (bad) return err(`Runde ${bad.round}: ${impCheck(bad).st[1]}.`);
  const mism = sel.filter(x => x.shown != null && sumOf(x.strokes) !== x.shown);
  if (mism.length && !confirm(`Bei Runde ${mism.map(x => x.round).join(', ')} weicht die Summe von der Quelle ab. Trotzdem übernehmen?`)) return;
  const body = { player_id: pid, rounds: sel.map(x => ({ round: +x.round, strokes: x.strokes })) };
  if (isNew) {
    const cv = $('impTCourse').value;
    body.new_tournament = { name: $('impTName').value.trim(), played_on: $('impTDate').value, end_on: $('impTEnd').value || null, round_count: t.round_count, group_id: t.group_id,
      note: imp.src ? 'Quelle: ' + imp.src.url : '',
      ...(cv === 'new' ? { new_course: { name: imp.src.course, holes: imp.src.holes, hole_names: imp.src.hole_names } } : { course_id: +cv }) };
  } else body.tournament_id = +$('impTour').value;
  $('impSave').disabled = true;
  try {
    const r = await saveRounds('import/result', body);
    if (!r) { err('Nicht übernommen, das Ergebnis gab es schon.'); return void ($('impSave').disabled = false); }
    $('importDlg').close();
    await Promise.all([loadPlayers(), isNew ? loadCourses() : null]);
    tourSel = r.tournament_id; await loadTournaments(); reload();
    msg(`${r.player}: ${r.rounds.length === 1 ? 'Runde' : 'Runden'} ${r.rounds.join(', ')} in „${r.tournament}“ übernommen.`, true, 'tourMsg');
    if (location.hash !== '#tournaments') showTab('tournaments');
  } catch (ex) { err(ex.message); $('impSave').disabled = false; }
});
$('openImport').addEventListener('click', () => openImport(tourSel));
