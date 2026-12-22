// Statistik: Übersicht, Verlauf und Anlagenliste
// Anlagen-Tabelle: alle Anlagen (auch ohne Runden im Zeitraum), durchsuchbar
let courseStats = [];
function renderCourseTable() {
  const words = norm($('courseSearch').value).split(/\s+/).filter(Boolean);
  const byId = Object.fromEntries(courseStats.map(c => [c.course_id, c]));
  const list = courses
    .filter(c => !selCourses().length || selCourses().includes(c.id))
    .filter(c => words.every(w => norm(c.name + ' ' + (c.location || '') + ' ' + (folders.find(f => f.id === c.folder_id)?.name || '')).includes(w)))
    .map(c => ({ c, s: byId[c.id] }))
    .sort((a, b) => (b.s?.rounds || 0) - (a.s?.rounds || 0) || a.c.name.localeCompare(b.c.name, 'de'));
  $('courseCount').textContent = words.length ? `${list.length} von ${courses.length}` : (courses.length ? courses.length + ' Anlagen' : '');
  const row = ({ c, s = {} }) =>
    `<tr data-cid="${c.id}" class="${c.id === courseSel ? 'sel' : ''}"><td>${courseName(c.name, c.location)}</td><td class="num">${c.holes}</td>
     <td class="num">${s.rounds ?? 0}</td><td>${fmtDate(s.last)}</td>
     <td class="act"><button type="button" class="need-member" data-play="${c.id}">Runde erfassen</button>${c.can_edit ? `<button type="button" data-edit="${c.id}">Bearbeiten</button><button type="button" class="danger" data-delc="${c.id}">Löschen</button>` : ''}</td></tr>`;
  const cols = 5;
  const groups = folderGroups(list.map(x => x.c));
  const rows = groups.length > 1 || groups[0]?.[0]
    ? groups.flatMap(([f, cs]) => {
        const key = f ? f.id : 0, open = words.length || cs.some(c => c.id === courseSel) || !foldClosed.has(key);
        return [`<tr class="grp fold${open ? ' open' : ''}" data-fold="${key}" aria-expanded="${!!open}"><td colspan="${cols}">${f ? esc(f.name) : 'Ohne Ordner'}<span class="muted">${cs.length} ${cs.length === 1 ? 'Anlage' : 'Anlagen'}</span></td></tr>`,
          ...(open ? cs.map(c => row(list.find(x => x.c === c))) : [])];
      })
    : list.map(row);
  $('courseTable').innerHTML = table(['Anlage', '#Bahnen', '#Runden', 'Zuletzt gespielt', ''], rows,
    words.length ? `Keine deiner Anlagen passt dazu. <button type="button" class="linkbtn need-member" data-atlas="" data-q="${esc($('courseSearch').value)}">In allen Anlagen suchen</button>`
      : 'Noch keine Anlage ausgewählt. Suche oben unter allen Anlagen.');
}
// eingeklappte Ordner (0 = ohne Ordner) bleiben gespeichert
const foldClosed = new Set(JSON.parse(localStorage.getItem('minigolfFolds') || '[]'));

// Wert je Rundenart mit Rundenzahl darunter
const kindCell = (v, n, cls = '', d = 2) => `<td class="num ${cls}">${n ? `<b>${num(v, d)}</b><span class="sub">${nRounds(n)}</span>` : '–'}</td>`;

// Übersicht: die jüngste Runde als Bahnenband, jede Säule eine Bahn, Asse in Gold
function renderLastRound() {
  const r = rounds[0], el = $('lastRound');
  if (!me.player_id) return void (el.innerHTML = `<div class="lr-empty"><h2>Konto ohne eigene Ergebnisse</h2><p>Mit diesem Konto ist kein Spieler verknüpft.${isAdmin() ? ' Es dient der Verwaltung. Möchtest du damit auch spielen, kannst du das jetzt einschalten.' : ' Freigegebene Ergebnisse findest du unter „Gruppen“.'}</p>${isAdmin() ? '<button type="button" class="accent" data-mkplayer>Mit diesem Konto spielen</button>' : ''}</div>`);
  if (!r) {
    el.innerHTML = `<div class="lr-empty"><h2>Noch keine Runde${filterActive() ? ' in dieser Auswahl' : ''}</h2><p>${filterActive() ? 'Mit den aktuellen Filtern gibt es keine Ergebnisse.' : 'Erfasse deine erste Runde, dann erscheint sie hier Bahn für Bahn.'}</p>
      ${filterActive() ? '' : '<button type="button" class="accent need-member" data-nav="entry">Runde erfassen</button>'}</div>`;
    return;
  }
  const max = Math.max(4, ...r.strokes);
  el.innerHTML = `<button type="button" class="lr" data-rid="${r.id}">
    <span class="lr-info"><span class="lr-total">${r.total}</span><span class="lr-text"><b>${esc(r.course)}</b><span>${fmtDate(r.played_on)}, ${KIND_LABEL[r.kind]}</span></span></span>
    <span class="lanes" role="img" aria-label="Schläge je Bahn: ${r.strokes.join(', ')}">${r.strokes.map((s, i) =>
      `<span class="lane${s === 1 ? ' ace' : ''}"><i style="height:${Math.round(100 * s / max)}%"><b>${s}</b></i><em>${i + 1}</em></span>`).join('')}</span></button>`;
}

function renderStats(st) {
  const s = st.summary;
  const [from, to] = periodRange($('fPeriod').value);
  $('range').textContent = s.rounds ? `${fmtDate(from || s.first)} bis ${fmtDate(to || s.last)}` : '';
  const kindDetail = sfx => s['rounds_' + sfx] ? `Ø ${num(s['avg_hole_' + sfx], 2)} je Bahn · ${num(s['aces_' + sfx])} Asse · ${rl(s['best_id_' + sfx], 'beste ' + s['best_' + sfx])}` : 'keine Runden';
  renderLastRound();
  $('tiles').innerHTML = tilesHtml([
    [num(s.rounds), 'Erfasste Runden', `${num(s.holes)} Bahnen gespielt`],
    [num(s.rounds_tr), 'Training', kindDetail('tr')],
    [num(s.rounds_tu), 'Turnier', kindDetail('tu')],
  ]);

  courseStats = st.courses; renderCourseTable();
  if (courseSel) showCourse(courseSel, true);
  if (groupSel) showGroup(groupSel, true);
  if (playerSel) showPlayer(playerSel, true);

  $('groupLabel').textContent = GROUP_LABEL[st.group];
  const tl = st.timeline.slice().reverse(), tn = tl.length, pl = i => periodLabel(tl[i].period, st.group);
  const nR = v => `${v} ${v === 1 ? 'Runde' : 'Runden'}`;
  $('ovGroup').textContent = GROUP_LABEL[st.group];
  const avgSpec = { title: 'Schnitt je Bahn', sub: 'weniger ist besser', n: tn, xLabel: pl, type: 'line', yFmt: (v, d) => num(v, d),
    series: [{ name: 'Training', cls: '--c-tr', mark: 'both', values: tl.map(t => t.rounds_tr ? +t.avg_hole_tr : null) },
             { name: 'Turnier', cls: '--c-tu', mark: 'both', values: tl.map(t => t.rounds_tu ? +t.avg_hole_tu : null) }],
    tip: i => { const t = tl[i]; return { head: pl(i), rows: [
      ...(t.rounds_tr ? [{ name: 'Training · ' + nR(t.rounds_tr), cls: '--c-tr', value: num(t.avg_hole_tr, 2) }] : []),
      ...(t.rounds_tu ? [{ name: 'Turnier · ' + nR(t.rounds_tu), cls: '--c-tu', value: num(t.avg_hole_tu, 2) }] : [])],
      foot: `Beste Runde: ${t.best_total} – klicken zeigt sie` }; },
    onClick: i => tl[i].best_rounds?.[0] && openRound(tl[i].best_rounds[0].id) };
  mountChart($('tlAvg'), avgSpec);
  mountChart($('ovAvg'), avgSpec);
  const roundsSpec = roundsChartSpec(st);
  mountChart($('tlRounds'), roundsSpec);
  mountChart($('ovRounds'), roundsSpec);
  mountChart($('tlAces'), { title: 'Ass-Quote', sub: 'Anteil der Bahnen mit einem Schlag', n: tn, xLabel: pl, type: 'line', zero: true, yFmt: v => num(v, 0) + ' %',
    series: [{ name: 'Ass-Quote', cls: '--c-tr', mark: 'both', values: tl.map(t => +t.ace_rate) }],
    tip: i => ({ head: pl(i), rows: [{ name: `${tl[i].aces} Asse`, cls: '--c-tr', value: pct(tl[i].ace_rate) }] }) });
  $('timelineT').innerHTML = table([GROUP_LABEL[st.group], '#Runden', '#Schnitt/Bahn', '#Training Ø/Bahn', '#Turnier Ø/Bahn', '#Asse', '#Ass-Quote', '#Beste Runde', 'Anlage'], st.timeline.map(t =>
    `<tr><td>${periodLabel(t.period, st.group)}</td><td class="num">${t.rounds}</td><td class="num">${num(t.avg_hole, 2)}</td>
     ${kindCell(t.avg_hole_tr, t.rounds_tr)}${kindCell(t.avg_hole_tu, t.rounds_tu, 'tu')}
     <td class="num">${t.aces}</td><td class="num">${pct(t.ace_rate)}</td><td class="num"><b>${rl(t.best_rounds?.[0]?.id, t.best_total)}</b></td><td>${esc(t.best_course)}</td></tr>`));
}

let loadSeq = 0;
async function loadData() {
  const seq = ++loadSeq, qs = filterQuery().toString();
  filterSummary();
  const [r, st] = await Promise.all([api('rounds?' + qs), api('stats?' + qs)]);
  if (seq !== loadSeq) return;  // veraltete Antwort verwerfen
  rounds = r; renderRounds(); renderStats(st); gmsg('');
}
const reload = () => Promise.all([loadData(), tournamentsLoaded && loadTournaments()]).catch(e => gmsg('Fehler: ' + e.message));
