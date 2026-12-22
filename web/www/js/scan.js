// Spielzettel fotografieren: Handschrift einlesen, prüfen und in die Rundenerfassung übernehmen
const scan = { columns: [], busy: false };

// Foto verkleinern und als JPEG senden; große Handyfotos wären sonst unnötig langsam
function photoToJpeg(blob, size = 2200) {
  return new Promise((ok, fail) => {
    const url = URL.createObjectURL(blob), im = new Image();
    im.onload = () => {
      const f = Math.min(1, size / Math.max(im.naturalWidth, im.naturalHeight)), c = document.createElement('canvas');
      c.width = Math.round(im.naturalWidth * f); c.height = Math.round(im.naturalHeight * f);
      const g = c.getContext('2d'); g.fillStyle = '#fff'; g.fillRect(0, 0, c.width, c.height); g.drawImage(im, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url); ok(c.toDataURL('image/jpeg', .9));
    };
    im.onerror = () => { URL.revokeObjectURL(url); fail(new Error('Das Bild konnte nicht geladen werden.')); };
    im.src = url;
  });
}
// Spieler, denen eine Spalte zugeordnet werden kann (bei Turnieren nur Teilnehmer mit offener Runde)
function scanPlayers() {
  const t = entryTour(), n = t && entry.tournament.round;
  return t ? entryChoice().filter(p => t.enter_ids.includes(p.id) && tourNeed(t, p.id) >= n && !tourDone(t, p.id, n)) : entryChoice();
}
$('scanOpen').addEventListener('click', () => {
  if (!entryCourse()) return msg('Bitte zuerst die Anlage wählen.');
  scan.columns = []; $('scanResult').classList.add('hidden'); $('scanSave').disabled = true;
  $('scanTitle').textContent = `Foto vom ganzen Zettel aufnehmen (${entryCourse().holes} Bahnen)`;
  openDlg('scanDlg', 'scanPick');
});
$('scanPick').addEventListener('click', () => $('scanFile').click());
$('scanFile').addEventListener('change', () => { scanRead($('scanFile').files[0]); $('scanFile').value = ''; });
['dragenter', 'dragover'].forEach(ev => $('scanDrop').addEventListener(ev, e => { e.preventDefault(); $('scanDrop').classList.add('over'); }));
['dragleave', 'drop'].forEach(ev => $('scanDrop').addEventListener(ev, () => $('scanDrop').classList.remove('over')));
$('scanDrop').addEventListener('drop', e => { e.preventDefault(); scanRead(e.dataTransfer.files[0]); });
window.addEventListener('paste', e => {
  if (!$('scanDlg').open) return;
  const item = [...(e.clipboardData?.items || [])].find(i => i.type.startsWith('image/'));
  if (item) { e.preventDefault(); scanRead(item.getAsFile()); }
});

async function scanRead(blob) {
  if (!blob || scan.busy) return;
  scan.busy = true; $('scanPick').disabled = true; msg('Der Zettel wird gelesen. Das dauert ein paar Sekunden.', true, 'scanMsg');
  try {
    const r = await post('import/handwriting', { image: await photoToJpeg(blob), holes: entryCourse().holes });
    if (!r.columns.length) { $('scanResult').classList.add('hidden'); $('scanSave').disabled = true;
      return msg('Auf dem Foto wurde keine Runde gefunden. Fotografiere den ganzen Zettel möglichst gerade und bei gutem Licht. Prüfe auch, ob die richtige Anlage gewählt ist.', false, 'scanMsg'); }
    // Vorschlag: ausgewählte Spieler der Reihe nach, wenn die Anzahl passt, sonst nur der erste
    const ps = scanPlayers(), picked = ps.filter(p => entry.players.includes(p.id));
    scan.columns = r.columns.map((c, i) => ({ ...c, pid: (r.columns.length === picked.length || i === 0 ? picked[i]?.id : null) || '' }));
    const open = scan.columns.reduce((a, c) => a + c.sure.filter(s => !s).length, 0);
    msg(`${r.columns.length} Spieler gefunden. ${open ? `Bitte ${open} ${open === 1 ? 'markiertes Feld' : 'markierte Felder'} prüfen.` : 'Alle Felder waren gut lesbar, ein Blick lohnt sich trotzdem.'}`, true, 'scanMsg');
    $('scanResult').classList.remove('hidden'); scanRender();
  } catch (e) { msg(e.message, false, 'scanMsg'); }
  finally { scan.busy = false; $('scanPick').disabled = false; $('scanPick').textContent = 'Anderes Foto wählen'; }
}
function scanRender() {
  const c = entryCourse(), cols = scan.columns, ps = scanPlayers();
  $('scanTable').innerHTML = `<thead><tr><th>Bahn</th>${cols.map((x, k) => `<th><select data-k="${k}" aria-label="Spieler für Spalte ${k + 1}"><option value="">Nicht übernehmen</option>${ps.map(p =>
      `<option value="${p.id}" ${p.id === x.pid ? 'selected' : ''}>${esc(p.name)}</option>`).join('')}</select></th>`).join('')}</tr></thead>
    <tbody>${Array.from({ length: c.holes }, (_, h) => `<tr><td><b>${h + 1}</b></td>${cols.map((x, k) => `<td>${x.images[h] ? `<img class="crop" src="${x.images[h]}" alt="">` : ''}<input data-k="${k}" data-h="${h}" inputmode="numeric" maxlength="1"
      value="${x.strokes[h] ?? ''}" class="${!x.strokes[h] ? 'bad' : x.sure[h] ? '' : 'unsure'}" aria-label="Spalte ${k + 1}, Bahn ${h + 1}"></td>`).join('')}</tr>`).join('')}</tbody>
    <tfoot><tr><td>Summe</td>${cols.map((_, k) => `<td class="sum" data-sum="${k}"></td>`).join('')}</tr></tfoot>`;
  scanCheck();
}
function scanCheck() {
  scan.columns.forEach((x, k) => {
    const sum = x.strokes.reduce((a, b) => a + (b || 0), 0), miss = x.strokes.filter(v => !v).length;
    const st = miss ? ['err', `${miss} ${miss === 1 ? 'Bahn fehlt' : 'Bahnen fehlen'}`] : x.shown_total == null ? ['mut', ''] : x.shown_total === sum ? ['ok', 'wie auf dem Zettel'] : ['err', `Zettel: ${x.shown_total}`];
    $('scanTable').querySelector(`[data-sum="${k}"]`).innerHTML = `${sum}<span class="st ${st[0]}">${st[1]}</span>`;
  });
  $('scanSave').disabled = !scan.columns.some(x => x.pid);
}
$('scanTable').addEventListener('change', e => {
  if (!e.target.matches('select')) return;
  const k = +e.target.dataset.k, pid = +e.target.value || '';
  scan.columns.forEach((x, i) => { if (i !== k && x.pid === pid) { x.pid = ''; $('scanTable').querySelector(`select[data-k="${i}"]`).value = ''; } });
  scan.columns[k].pid = pid; scanCheck();
});
$('scanTable').addEventListener('input', e => {
  const { k, h } = e.target.dataset; if (h == null) return;
  const v = +e.target.value.replace(/\D/g, '').slice(-1), x = scan.columns[k];
  x.strokes[h] = v >= 1 && v <= 7 ? v : null; x.sure[h] = true;
  e.target.value = x.strokes[h] ?? ''; e.target.className = x.strokes[h] ? '' : 'bad';
  if (x.strokes[h]) $('scanTable').querySelector(`input[data-k="${k}"][data-h="${+h + 1}"]`)?.select();
  scanCheck();
});
$('scanTable').addEventListener('focusin', e => { if (e.target.dataset.h != null) e.target.select(); });
$('scanSave').addEventListener('click', () => {
  const cols = scan.columns.filter(x => x.pid);
  if (cols.some(x => hasScores(x.pid)) && !confirm('Bereits eingetragene Schläge dieser Spieler werden ersetzt. Fortfahren?')) return;
  for (const x of cols) { if (!entry.players.includes(x.pid)) entry.players.push(x.pid); entry.scores[x.pid] = x.strokes.map(v => v || 0); }
  delete entry.hole; $('scanDlg').close(); renderEntry();
  msg('Vom Zettel übernommen. Prüfe Datum und Anlage und speichere die Runde.', true); focusEntry();
});
