// Turniere: Liste, Rangliste, Entwicklung, Anlegen
let tourSel = null, tournamentsLoaded = false;
// Entwicklung über alle Turniere: Schnitt je Bahn und Platzierung je Turnier für einen Spieler
const tourResults = () => Object.fromEntries(tournaments.filter(t => t.results.length).map(t =>
  [t.id, { n: t.ranked, list: t.results.map(x => ({ pid: x.player_id, played: x.played, total: x.total, place: x.place, holes: x.played * t.holes })) }]));
function renderTourDev() {
  const res = tourResults(), sel = $('tourDevPlayer');
  const counts = {}; Object.values(res).forEach(t => t.list.forEach(x => counts[x.pid] = (counts[x.pid] || 0) + 1));
  const ps = allPlayers.filter(p => counts[p.id]);
  if (!ps.length) return $('tourDev').classList.add('hidden');
  $('tourDev').classList.remove('hidden');
  const cur = +sel.value || (counts[me?.player_id] ? me.player_id : ps.slice().sort((a, b) => counts[b.id] - counts[a.id])[0].id);
  sel.innerHTML = ps.map(p => `<option value="${p.id}" ${p.id === cur ? 'selected' : ''}>${esc(p.name)} (${counts[p.id]} ${counts[p.id] === 1 ? 'Turnier' : 'Turniere'})</option>`).join('');
  sel.classList.toggle('hidden', ps.length < 2);
  const pid = +sel.value;
  const ts = tournaments.filter(t => res[t.id]?.list.some(x => x.pid === pid)).sort((a, b) => a.played_on.localeCompare(b.played_on) || a.id - b.id);
  const mine = ts.map(t => ({ t, x: res[t.id].list.find(x => x.pid === pid), n: res[t.id].n }));
  if (mine.length < 2) {
    ['tourDevAvg', 'tourDevPlace'].forEach(id => { charts.delete($(id)); $(id).innerHTML = ''; });
    $('tourDevAvg').innerHTML = '<p class="empty" style="margin:4px 0">Die Entwicklung erscheint ab zwei Turnieren dieses Spielers.</p>';
    return;
  }
  const xl = dateTick(mine.map(m => m.t)), lab = i => xl(mine[i].t.played_on);
  const head = i => `${mine[i].t.name} · ${tourSpan(mine[i].t)}`;
  const common = { n: mine.length, xLabel: lab, type: 'line', onClick: i => { showTournament(mine[i].t.id); $('tourDetail').scrollIntoView({ behavior: 'smooth', block: 'start' }); } };
  mountChart($('tourDevAvg'), { ...common, title: 'Schnitt je Bahn', sub: 'weniger ist besser', yFmt: (v, d) => num(v, d),
    series: [{ name: 'Schnitt je Bahn', cls: '--c-tu', mark: 'both', values: mine.map(m => m.x.total / m.x.holes) }],
    tip: i => { const m = mine[i]; return { head: head(i), rows: [{ name: `${m.x.total} Schläge in ${m.x.played} ${m.x.played === 1 ? 'Runde' : 'Runden'}`, cls: '--c-tu', value: num(m.x.total / m.x.holes, 2) }], foot: 'Klicken öffnet das Turnier' }; } });
  mountChart($('tourDevPlace'), { ...common, title: 'Platzierung', sub: 'Platz 1 oben, Achse bis zur Teilnehmerzahl', invert: true, min: 1, max: Math.max(...mine.map(m => m.n)), integer: true, yFmt: v => v + '.',
    series: [{ name: 'Platz', cls: '--c-tu', mark: 'both', values: mine.map(m => m.x.place) }],
    tip: i => { const m = mine[i]; return { head: head(i), rows: [{ name: `von ${m.n} Teilnehmern mit Ergebnis`, cls: '--c-tu', value: m.x.place + '.' }], foot: 'Klicken öffnet das Turnier' }; } });
}
$('tourDevPlayer').addEventListener('change', renderTourDev);
document.addEventListener('change', e => {
  if (e.target.id !== 'tourHl') return;
  tourHl = +e.target.value;
  const t = tourDetailData; if (t) tourRoundChart(t);
});
let tourDetailData = null;

async function loadTournaments() {
  tournaments = await api('tournaments'); tournamentsLoaded = true;
  renderTourTable(); renderTourDev();
  if (tourSel && tournaments.some(t => t.id === tourSel)) showTournament(tourSel); else closeTournament();
}
function renderTourTable() {
  $('tourCount').textContent = tournaments.length ? tournaments.length + ' Turniere' : '';
  $('tourTable').innerHTML = table(['Datum', 'Turnier', 'Anlage', '#Runden', '#Teilnehmer', 'Erfasst', 'Führung', 'Status'], tournaments.map(t => {
    const need = t.required;
    return `<tr data-tid="${t.id}" class="${t.id === tourSel ? 'sel' : ''}"><td style="white-space:nowrap">${tourSpan(t)}</td><td><b>${esc(t.name)}</b>${t.group_name ? `<span class="tag">${esc(t.group_name)}</span>` : ''}</td><td>${courseName(t.course, t.location)}</td>
      <td class="num">${t.round_count}</td><td class="num">${t.player_ids.length + t.hidden}</td><td>${t.entered} / ${need}</td>
      <td>${t.leader ? `${esc(t.leader)} <span class="muted">${t.leader_total}</span>` : '–'}</td>
      <td>${tourComplete(t) ? '<span class="status done">Abgeschlossen</span>' : t.entered ? '<span class="status run">Läuft</span>' : '<span class="status">Geplant</span>'}</td></tr>`;
  }), 'Noch keine Turniere angelegt.');
}
async function showTournament(id) {
  tourSel = id; renderTourTable();
  let t;
  try { t = await api('tournaments/' + id); } catch (e) { return msg(e.message, false, 'tourMsg'); }
  const n = t.round_count, rs = Array.from({ length: n }, (_, i) => i + 1);
  const best = r => Math.min(...t.standings.map(x => x.rounds[r]?.total ?? Infinity));
  const next = rs.find(r => !roundComplete(t, r));
  const roundDates = r => [...new Set(t.standings.map(x => x.rounds[r]?.played_on).filter(Boolean))].sort().map(fmtShort).join(', ');
  const rows = t.standings.map(x => `<tr class="${x.place === 1 ? 'first' : ''}"><td class="num">${x.place ?? '–'}</td><td>${esc(x.player)}</td>` +
    rs.map(r => { const v = x.rounds[r]; if (!v && r > x.required) return '<td class="r muted" title="Spielt diese Runde nicht"></td>'; return `<td class="r">${v ? rl(v.id, v.total === best(r) ? `<b>${v.total}</b>` : v.total) + (v.aces ? `<span class="sub">${v.aces} Asse</span>` : '') : '–'}</td>`; }).join('') +
    `<td class="num"><b>${x.played ? x.total : '–'}</b>${x.played && x.played < x.required ? `<span class="sub">${x.played} von ${x.required}</span>` : x.required < n ? `<span class="sub">${x.required} Runden</span>` : ''}</td><td class="num">${x.aces}</td>
     <td class="num">${x.played ? num(x.total / (x.played * t.holes), 2) : '–'}</td></tr>`).join('');
  $('tourDetail').innerHTML = `<h2>${esc(t.name)}</h2>
    <div class="meta">${tourSpan(t)}${t.end_on ? ` (${Math.round((new Date(t.end_on) - new Date(t.played_on)) / 864e5) + 1} Tage)` : ''} · ${esc(t.course)}${t.location ? ' (' + esc(t.location) + ')' : ''} · ${n} ${n === 1 ? 'Runde' : 'Runden'} · ${t.player_ids.length + t.hidden} Teilnehmer${t.group_name ? ` · Gruppe ${esc(t.group_name)}` : ''}${t.note ? ' · ' + esc(t.note) : ''}</div>
    <div class="tour-actions">
      ${next ? `${t.enter_ids.length ? `<button type="button" class="need-member" data-tact="enter" data-round="${next}">Runde ${next} erfassen</button>` : ''}` : '<span class="status done" style="align-self:center">Alle Runden erfasst</span>'}
      <button type="button" class="ghost need-member" data-tact="import">Ergebnis importieren</button>
      ${t.can_edit ? '<button type="button" class="ghost" data-tact="edit">Bearbeiten</button><button type="button" class="ghost" data-tact="delete">Löschen</button>' : ''}
      <button type="button" class="ghost" data-tact="close">Schließen</button>
    </div>
    <div class="scroll"><table class="stand"><tr><th class="num">Platz</th><th>Spieler</th>${rs.map(r => `<th class="r">R${r}${t.end_on && roundDates(r) ? `<span class="sub">${roundDates(r)}</span>` : ''}</th>`).join('')}<th class="num">Gesamt</th><th class="num">Asse</th><th class="num">Ø/Bahn</th></tr>${rows}</table></div>
    ${t.hidden ? `<p class="hint">${t.hidden === 1 ? 'Ein weiterer Teilnehmer ist' : `${t.hidden} weitere Teilnehmer sind`} hier nicht zu sehen. Ergebnisse anderer siehst du nur in Turnieren, die in einer deiner Gruppen angelegt sind. Der Platz gilt im ganzen Teilnehmerfeld.</p>` : ''}
    <div class="vhead hidden" id="tourHlWrap" style="margin-top:18px"><span>Hervorheben</span><select id="tourHl" aria-label="Spieler hervorheben" style="font-size:13px"></select></div>
    <div class="vchart" id="tourRoundChart"></div>`;
  $('tourDetail').classList.remove('hidden');
  $('tourDetail').dataset.id = t.id;
  tourDetailData = t; tourRoundChart(t);
}
// Turnierdetail: Schläge je Runde – gewählter Spieler hervorgehoben, Schnitt der sichtbaren Teilnehmer, übrige blass
let tourHl = null;
function tourRoundChart(t) {
  const el = $('tourRoundChart'), n = t.round_count, st = t.standings.filter(x => x.played);
  if (!el) return;
  if (n < 2 || !st.length) { el.innerHTML = ''; charts.delete(el); $('tourHlWrap')?.classList.add('hidden'); return; }
  if (!st.some(x => x.player_id === tourHl)) tourHl = st.some(x => x.player_id === me?.player_id) ? me.player_id : st[0].player_id;
  $('tourHl').innerHTML = st.map(x => `<option value="${x.player_id}" ${x.player_id === tourHl ? 'selected' : ''}>${esc(x.player)}</option>`).join('');
  const val = (x, r) => x.rounds[r + 1]?.total ?? null;
  const avg = Array.from({ length: n }, (_, r) => { const v = st.map(x => val(x, r)).filter(v => v != null); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null; });
  const hl = st.find(x => x.player_id === tourHl);
  const rankAfter = r => {   // Platz nach Runde r+1 unter allen, die die Runden 1..r+1 gespielt haben
    const sums = st.map(x => { let s = 0; for (let k = 0; k <= r; k++) { const v = val(x, k); if (v == null) return null; s += v; } return { pid: x.player_id, s }; }).filter(Boolean);
    const me_ = sums.find(z => z.pid === tourHl); if (!me_ || t.hidden) return null;
    return { place: 1 + sums.filter(z => z.s < me_.s).length, of: sums.length };
  };
  const avgName = t.hidden ? 'Schnitt der gezeigten Teilnehmer' : 'Schnitt aller Teilnehmer';
  const best = r => { const v = st.filter(x => val(x, r) != null); if (!v.length) return null; const b = Math.min(...v.map(x => val(x, r))); return { b, who: v.filter(x => val(x, r) === b).map(x => x.player) }; };
  const others = st.filter(x => x !== hl).map(x => ({ name: x.player, cls: '--muted', mark: 'line', faint: true, noLegend: true, values: Array.from({ length: n }, (_, r) => val(x, r)) }));
  mountChart(el, { title: 'Verlauf über die Runden', sub: 'Schläge je Runde · weniger ist besser', n, xLabel: i => 'R' + (i + 1), type: 'line', yFmt: (v, d) => num(v, d),
    series: [...others, ...(others.length ? [{ name: avgName, cls: '--c-tu', mark: 'both', values: avg }] : []), { name: hl.player, cls: '--c-tr', mark: 'both', values: Array.from({ length: n }, (_, r) => val(hl, r)) }],
    legendExtra: others.length ? [{ name: 'Übrige Teilnehmer', cls: '--muted', mark: 'line' }] : [],
    tip: i => { const v = val(hl, i), rk = v != null && rankAfter(i), b = best(i);
      return { head: `Runde ${i + 1}`, rows: [
        ...(v != null ? [{ name: hl.player + (rk ? ` · danach Platz ${rk.place} von ${rk.of}` : ''), cls: '--c-tr', value: v }] : [{ name: hl.player + ' · nicht gespielt', cls: '--c-tr', value: '–' }]),
        ...(others.length && avg[i] != null ? [{ name: avgName, cls: '--c-tu', value: num(avg[i], 1) }] : []),
        ...(b && !t.hidden ? [{ name: 'Rundenbestes Ergebnis · ' + b.who.join(', '), cls: '--muted', value: b.b }] : [])],
        foot: v != null ? 'Klicken zeigt die Runde' : '' }; },
    onClick: i => { const r = hl.rounds[i + 1]; if (r) openRound(r.id); } });
  $('tourHlWrap').classList.remove('hidden');
}
function closeTournament() { tourSel = null; $('tourDetail').classList.add('hidden'); renderTourTable(); }
$('tourTable').addEventListener('click', e => {
  const r = e.target.closest('[data-tid]'); if (!r) return;
  $('tourMsg').textContent = '';
  showTournament(+r.dataset.tid);
  $('tourDetail').scrollIntoView({ behavior: 'smooth', block: 'start' });
});
$('tourDetail').addEventListener('click', async e => {
  const b = e.target.closest('[data-tact]'); if (!b) return;
  const t = tournaments.find(x => x.id == $('tourDetail').dataset.id); if (!t) return;
  const a = b.dataset.tact;
  if (a === 'close') return closeTournament();
  if (a === 'edit') return openTour(t);
  if (a === 'import') return openImport(t.id);
  if (a === 'delete') {
    if (!confirm(`Turnier „${t.name}“ löschen?${t.entered ? ` Die ${t.entered} erfassten Runden bleiben als Turnierrunden (ohne Turnierzuordnung) erhalten.` : ''}`)) return;
    try { await api('tournaments/' + t.id, { method: 'DELETE' }); tourSel = null; await loadTournaments(); reload();
          msg(`Turnier „${t.name}“ gelöscht.`, true, 'tourMsg'); } catch (err) { msg(err.message, false, 'tourMsg'); }
  }
  if (a === 'enter') {
    if (entry.players.some(hasScores) && !confirm('Im Erfassen-Tab sind noch nicht gespeicherte Schläge. Verwerfen?')) return;
    entry.kind = 'turnier'; entry.scores = {}; delete entry.hole;
    selectTourRound(t, +b.dataset.round);
    renderEntry(); location.hash = 'entry'; showTab('entry');
  }
});
// Dialog Turnier anlegen/bearbeiten
let tPick = new Set(), tourChoice = [];
function renderTourPlayers() {
  const t = tournaments.find(t => t.id == $('tourDlg').dataset.id), inT = t?.player_ids || [];
  // auswählbar: ich selbst, Mitglieder der gewählten Gruppe und bisherige Teilnehmer
  const own = enterable(+$('tGroup').value || null);
  tourChoice = [...own, ...inT.filter(id => !own.some(p => p.id === id)).map(id => ({ id, name: t.names[id] }))];
  const used = new Set((t?.done || []).map(d => +d.split(':')[0]));
  $('tPlayers').innerHTML = tourChoice.map(p => `<button type="button" data-pid="${p.id}" class="${tPick.has(p.id) ? 'on' : ''}" ${used.has(p.id) ? 'disabled title="Hat bereits Ergebnisse"' : ''}>${esc(p.name)}</button>`).join('')
    || '<span class="muted">Mit diesem Konto ist kein Spieler verknüpft. Wähle oben eine Gruppe, um für ihre Mitglieder ein Turnier anzulegen.</span>';
  $('tPlayersBox').classList.toggle('hidden', tourChoice.length === 1 && tPick.has(tourChoice[0].id));   // nur ich selbst: nichts auszuwählen
  $('tCount').textContent = tPick.size ? `${tPick.size} ausgewählt` : '';
  renderTourRoundsBy();
}
let tRoundsBy = {};
function renderTourRoundsBy() {
  const n = Math.min(10, Math.max(1, +$('tRounds').value || 1)), ps = tourChoice.filter(p => tPick.has(p.id));
  $('tRoundsByWrap').classList.toggle('hidden', n < 2 || !ps.length);
  $('tRoundsBy').innerHTML = ps.map(p => `<label>${esc(p.name)}<input type="number" min="1" max="${n}" data-rp="${p.id}"
      value="${Math.min(n, tRoundsBy[p.id] || n)}" aria-label="Runden ${esc(p.name)}"></label>`).join('');
}
$('tRoundsBy').addEventListener('input', e => { const i = e.target.closest('[data-rp]'); if (i) tRoundsBy[i.dataset.rp] = +i.value || null; });
$('tRounds').addEventListener('input', renderTourRoundsBy);
function tourGroupHint() {
  $('tGroupHint').textContent = $('tourDlg').dataset.id ? 'Die Gruppe steht seit dem Anlegen fest.' : $('tGroup').value ? 'Alle Mitglieder sehen das Turnier und dürfen Runden eintragen.' : 'Nur du siehst das Turnier.';
}
$('tGroup').addEventListener('change', () => {
  const ids = enterable(+$('tGroup').value || null).map(p => p.id);
  tPick = new Set([...tPick].filter(id => ids.includes(id))); tourGroupHint(); renderTourPlayers();
});
function openTour(t, gid) {
  $('tourMsg').textContent = '';
  $('tourDlg').dataset.id = t ? t.id : '';
  $('tourDlgTitle').textContent = t ? 'Turnier bearbeiten' : 'Turnier anlegen';
  $('tCourse').innerHTML = $('course').innerHTML.replace(/ disabled/g, '');
  $('tName').value = t?.name || ''; $('tDate').value = t?.played_on || iso(new Date()); $('tEnd').value = t?.end_on || '';
  $('tCourse').value = t?.course_id || entry.course || courses[0]?.id || '';
  $('tCourse').disabled = !!t?.entered; $('tCourseMore').classList.toggle('hidden', !!t?.entered);
  $('tRounds').value = t?.round_count || 2; $('tNote').value = t?.note || '';
  $('tGroupRow').classList.toggle('hidden', t ? !t.group_id : !sharing.groups.length);
  $('tGroup').innerHTML = groupOptions(); $('tGroup').value = (t ? t.group_id : gid) || ''; $('tGroup').disabled = !!t; tourGroupHint();
  tPick = new Set(t ? t.player_ids : (me.player_id ? [me.player_id] : []));
  tRoundsBy = { ...(t?.player_rounds || {}) };
  renderTourPlayers();
  openDlg('tourDlg', 'tName');
}
$('openTour').addEventListener('click', () => openTour(null));
$('tPlayers').addEventListener('click', e => {
  const b = e.target.closest('[data-pid]'); if (!b || b.disabled) return;
  const id = +b.dataset.pid; tPick.has(id) ? tPick.delete(id) : tPick.add(id); renderTourPlayers();
});
$('tourForm').addEventListener('submit', async e => {
  e.preventDefault();
  const id = $('tourDlg').dataset.id;
  if ($('tEnd').value && $('tEnd').value < $('tDate').value) return msg('Das Enddatum liegt vor dem Startdatum.', false, 'tourDlgMsg');
  const body = { name: $('tName').value, played_on: $('tDate').value, end_on: $('tEnd').value || null, course_id: +$('tCourse').value, round_count: +$('tRounds').value,
                 group_id: +$('tGroup').value || null, note: $('tNote').value, player_ids: [...tPick],
                 player_rounds: Object.fromEntries([...tPick].map(pid => [pid, tRoundsBy[pid] || null])) };
  const bad = Object.values(body.player_rounds).some(v => v != null && (v < 1 || v > body.round_count));
  if (bad) return msg(`Die Runden je Teilnehmer müssen zwischen 1 und ${body.round_count} liegen.`, false, 'tourDlgMsg');
  try {
    const r = await api(id ? 'tournaments/' + id : 'tournaments', { method: id ? 'PUT' : 'POST', body });
    $('tourDlg').close(); tourSel = r.id; await loadTournaments(); renderEntry();
    msg(`Turnier „${r.name}“ ${id ? 'gespeichert' : 'angelegt'}.`, true, 'tourMsg');
  } catch (err) { msg(err.message, false, 'tourDlgMsg'); }
});
