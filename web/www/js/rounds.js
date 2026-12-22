// --- Runden (sortierbar) ---
let rounds = [], sortKey = 'played_on', sortAsc = false;
const ROUND_COLS = [['played_on', 'Datum'], ['course', 'Anlage'], ['total', 'Gesamt', 1], ['aces', 'Asse', 1]];
function renderRounds() {
  const dir = sortAsc ? 1 : -1;
  const sorted = [...rounds].sort((a, b) => {
    const x = a[sortKey], y = b[sortKey];
    return (typeof x === 'number' ? x - y : String(x).localeCompare(String(y), 'de')) * dir || b.id - a.id;
  });
  $('roundCount').textContent = rounds.length ? rounds.length + ' Einträge' : '';
  $('rounds').innerHTML = rounds.length
    ? '<tr>' + ROUND_COLS.map(([k, l, n]) => `<th class="sort${n ? ' num' : ''}${k === sortKey ? ' on' + (sortAsc ? ' asc' : '') : ''}" data-sort="${k}">${l}</th>`).join('') + '<th></th></tr>' +
      sorted.map(r => `<tr class="rrow" data-rid="${r.id}"><td style="white-space:nowrap">${fmtDate(r.played_on)}${r.can_edit
          ? `<button type="button" class="kind ${r.kind}" data-kindid="${r.id}" title="Rundenart umschalten">${KIND_LABEL[r.kind]}</button>`
          : `<span class="kind ${r.kind}">${KIND_LABEL[r.kind]}</span>`}</td>
        <td>${courseName(r.course, r.location)}${r.tournament_id ? `<div class="strokes">${esc(r.tournament || 'Turnier')} · Runde ${r.tournament_round}</div>` : ''}<div class="strokes">${strokeLine(r.strokes)}</div>${r.group_name ? `<div class="strokes">Gruppe ${esc(r.group_name)}</div>` : ''}${r.note ? `<div class="strokes">${esc(r.note)}</div>` : ''}</td>
        <td class="num"><b>${r.total}</b></td><td class="num">${r.aces}</td>
        <td class="num">${r.can_edit ? `<button class="del" data-id="${r.id}">Löschen</button>` : ''}</td></tr>`).join('')
    : '<tr><td class="empty">Keine Runden im gewählten Zeitraum.</td></tr>';
  $('ovRecent').innerHTML = table(['Datum', 'Anlage', '#Gesamt', '#Asse'], rounds.slice(0, 5).map(r =>
    `<tr class="rrow" data-rid="${r.id}"><td style="white-space:nowrap">${fmtDate(r.played_on)}<span class="kind ${r.kind}">${KIND_LABEL[r.kind]}</span></td><td>${esc(r.course)}</td><td class="num"><b>${r.total}</b></td><td class="num">${r.aces}</td></tr>`));
}

$('rounds').addEventListener('click', async e => {
  const id = e.target.dataset.id, k = e.target.dataset.sort, kid = e.target.dataset.kindid;
  if (kid) {
    const r = rounds.find(r => r.id == kid), kind = r.kind === 'turnier' ? 'training' : 'turnier';
    if (r.tournament_id) return gmsg('Diese Runde gehört zu einem Turnier und bleibt eine Turnierrunde.');
    try { await api('rounds/' + kid, { method: 'PUT', body: { kind } }); reload(); } catch (err) { gmsg(err.message); }
    return;
  }
  if (id && confirm('Diese Runde löschen?')) {
    try { await api('rounds/' + id, { method: 'DELETE' }); reload(); } catch (err) { gmsg(err.message); }
  }
  if (k) {
    if (k === sortKey) sortAsc = !sortAsc; else { sortKey = k; sortAsc = !['played_on', 'aces'].includes(k); }
    renderRounds();
  }
});

// --- Einzelne Runde anzeigen (alle Bestwerte, Rekorde und Rundenlisten verlinken hierher) ---
const rl = (id, html) => id ? `<a href="#" class="rl" data-rid="${id}" title="Runde anzeigen">${html}</a>` : html;
const roundStack = [];
async function openRound(id, back = false) {
  let r;
  try { r = await api('rounds/' + id); } catch (e) { return gmsg(e.message); }
  if (!back) { if (!$('roundDlg').open) roundStack.length = 0; roundStack.push(id); }
  const n = r.holes, parts = [];
  const chunk = innerWidth < 640 ? (n > 6 ? Math.ceil(n / Math.ceil(n / 6)) : n) : n > 12 ? Math.ceil(n / 2) : n;   // Handy: Blöcke à ~6 Bahnen
  const avg = r.own.rounds > 1 ? r.own_holes : null;
  for (let a = 0; a < n; a += chunk) {
    const hs = Array.from({ length: Math.min(chunk, n - a) }, (_, i) => a + i), sum = f => hs.reduce((x, h) => x + f(h), 0);
    const diff = h => r.strokes[h] - avg[h];
    parts.push(`<div class="scroll"><table class="holes-t card"><tr><th>Bahn</th>${hs.map(h => `<th${r.hole_names[h] ? ` title="${esc(r.hole_names[h])}"` : ''}>${h + 1}${r.hole_names[h] ? `<span class="hn">${esc(r.hole_names[h])}</span>` : ''}</th>`).join('')}<th class="sum">${n > chunk ? `${a + 1}–${a + hs.length}` : 'Summe'}</th></tr>
      <tr><td>Schläge</td>${hs.map(h => `<td class="${r.strokes[h] === 1 ? 'ace' : ''}"><b>${r.strokes[h]}</b></td>`).join('')}<td class="sum">${sum(h => r.strokes[h])}</td></tr>
      ${avg ? `<tr><td>Eigener Ø</td>${hs.map(h => `<td>${num(avg[h], 1)}</td>`).join('')}<td class="sum">${num(sum(h => +avg[h]), 1)}</td></tr>
      <tr><td>Differenz</td>${hs.map(h => { const d = diff(h); return `<td class="${d < -0.05 ? 'better' : d > 0.05 ? 'worse' : ''}">${d > 0 ? '+' : ''}${num(d, 1)}</td>`; }).join('')}<td class="sum">${(d => (d > 0 ? '+' : '') + num(d, 1))(sum(diff))}</td></tr>` : ''}
    </table></div>`);
  }
  const rec = r.record, toRec = r.total - rec.total;
  $('roundBody').innerHTML = `<h2>${esc(r.player)} · ${r.total} Schläge</h2>
    <div class="meta">${fmtDate(r.played_on)} ${kindTag(r.kind)} · ${courseName(r.course, r.location)}${r.tournament_id ? ` · ${esc(r.tournament || 'Turnier')}, Runde ${r.tournament_round}` : ''}${r.group_name ? ` · Gruppe ${esc(r.group_name)}` : ''}${r.note ? ' · ' + esc(r.note) : ''}</div>` +
    tilesHtml([[r.total, 'Gesamt', `${n} Bahnen`], [r.aces, 'Asse', `Ass-Quote ${pct(100 * r.aces / n)}`], [num(r.total / n, 2), 'Schnitt je Bahn', ''],
      [`${r.own.place}.`, r.player_id === me.player_id ? 'Persönlicher Rang' : 'Rang der sichtbaren Runden', `von ${r.own.rounds} ${KIND_LABEL[r.kind]}srunden auf dieser Anlage${r.own.rounds > 1 ? ` · Ø ${num(r.own.average, 1)}` : ''}`],
      [rec.total, 'Platzrekord ' + KIND_LABEL[r.kind], toRec ? `${toRec} Schläge darüber` : 'Rekordrunde']]) +
    `<h3>Scorekarte</h3>${parts.join('')}` +
    (avg ? '' : '<p class="muted" style="margin:0">Eigener Bahnschnitt erscheint ab zwei Runden auf dieser Anlage.</p>') +
    (r.mates.length ? `<h3>Mitspieler</h3><div class="mates">${r.mates.map(m => `${rl(m.id, esc(m.player))} <b>${m.total}</b>${m.aces ? ` <span class="muted">· ${m.aces} ${m.aces === 1 ? 'Ass' : 'Asse'}</span>` : ''}`).map(x => `<span>${x}</span>`).join('')}</div>` : '') +
    `<div class="actions" style="margin-top:16px">${roundStack.length > 1 ? '<button type="button" class="ghost" data-rback>Zurück</button>' : ''}${r.can_edit ? `<button type="button" class="ghost" data-rdel="${r.id}">Löschen</button>` : ''}<button type="button" data-rclose>Schließen</button></div>`;
  if (!$('roundDlg').open) $('roundDlg').showModal();
  $('roundDlg').querySelector('[data-rclose]').focus({ preventScroll: true });
  $('roundDlg').scrollTop = 0;
}
$('roundDlg').addEventListener('click', async e => {
  const { rdel } = e.target.dataset;
  if (rdel) {
    if (!confirm('Diese Runde endgültig löschen?')) return;
    try { await del('rounds/' + rdel); } catch (err) { return alert(err.message); }
    $('roundDlg').close(); return reload();
  }
  if (e.target === $('roundDlg') || e.target.closest('[data-rclose]')) return $('roundDlg').close();   // Klick daneben schließt
  if (e.target.closest('[data-rback]')) { roundStack.pop(); openRound(roundStack[roundStack.length - 1], true); }
});
document.addEventListener('click', e => {
  const el = e.target.closest('[data-rid]'); if (!el) return;
  const inner = e.target.closest('button, a, input, select, label');
  if (inner && !inner.matches('[data-rid]')) return;   // Knöpfe in der Zeile (Löschen, Rundenart) behalten ihre Funktion
  e.preventDefault(); openRound(+el.dataset.rid);
});
