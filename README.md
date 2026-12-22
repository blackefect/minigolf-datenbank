# Minigolf-Datenbank

Web-App zum Erfassen und Auswerten von Minigolf-Ergebnissen: Runden Bahn für Bahn, Turniere, Statistik und Diagramme.

- Anmeldung mit E-Mail und Passwort; jeder sieht nur eigene Ergebnisse und was mit ihm geteilt wurde (Personen, Gruppen)
- Spielzettel fotografieren: Handschrifterkennung läuft lokal auf dem Server
- Import von Ergebnisseiten des Verbands (Link) und von Screenshots
- Einstellungen in der App: Titel, Farben, Registrierung, SMTP

Technik: PostgreSQL, Python-API, nginx, Docker Compose. Die Oberfläche kommt ohne Build-Schritt aus.

## Starten

```sh
cp .env.example .env && chmod 600 .env     # DB_PASSWORD, INITIAL_ADMIN_USER und INITIAL_ADMIN_PASSWORD eintragen
docker compose up -d --build --wait
```

Das erste Admin-Konto entsteht nur, solange es noch kein Konto gibt. Danach das Passwort aus der `.env` entfernen.
Weitere Konten anlegen oder ein Passwort zurücksetzen (fragt nach dem Passwort):

```sh
docker compose exec api python app.py set-user name@example.org admin
```

Genau ein Admin-Konto kommt ohne E-Mail-Adresse aus: Gib statt der Adresse einen Benutzernamen an, zum Beispiel `admin`.
Es hat keinen eigenen Spieler, und sein Passwort lässt sich nur mit diesem Befehl zurücksetzen, nicht per E-Mail.

Danach `http://localhost:8080` öffnen und unter „Einstellungen“ die Adresse der App und den SMTP-Server eintragen.
Voreingestellt ist ein Testserver (Mailpit): Er nimmt E-Mails an, stellt sie aber **nicht** zu.

## Tests

`tests/test_api.py` nur gegen eine eigene Testumgebung laufen lassen, nie gegen echte Daten; der Aufruf steht am Anfang der Datei.

## Fremde Bestandteile

Schrift Archivo (SIL Open Font License, `web/www/fonts/archivo-LICENSE.txt`). Das Ziffernmodell `api/digits.onnx` wurde mit den
Skripten in `tools/handschrift` auf MNIST und Pendigits trainiert.
