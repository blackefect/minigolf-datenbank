// Start: gespeicherten Entwurf und Filter herstellen, dann Einstellungen und Sitzung laden
$('date').value = (entry.players.some(hasScores) && entry.date) || iso(new Date()); $('note').value = entry.note;
entry.date = $('date').value;
restoreFilters();
document.querySelectorAll('.tab').forEach(t => t.classList.add('hidden'));   // erst nach der Anmeldung anzeigen
if (cfg) applyConfig(cfg);
(async () => {
  try { applyConfig(await api('config')); } catch (e) { return authDone('Der Server ist nicht erreichbar', 'Bitte lade die Seite in einer Minute neu.'); }
  if (openLink()) return;
  try { await enter(await api('me')); } catch (e) { if (e.status !== 401) gmsg('Laden fehlgeschlagen: ' + e.message); }
})();
