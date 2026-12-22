# Minigolf-Datenbank

Web-App zum Erfassen und Auswerten von Minigolf-Ergebnissen: Runden Bahn für Bahn, Turniere, Statistik und Diagramme.

- Anmeldung mit E-Mail-Adresse oder, ohne E-Mail, mit Benutzername; ein Konto ist ein Spieler, und jeder sieht zunächst nur die eigenen Ergebnisse
- Gruppen: vorhandene Spieler nach Namen oder per E-Mail einladen. Eine Gruppe beginnt leer; Runden und Turniere, die dort eingetragen werden, sehen alle Mitglieder, und alle dürfen füreinander eintragen. Jede Runde gehört dem Spieler und zählt auch in seiner eigenen Statistik; frühere und private Ergebnisse bleiben verborgen
- Strikte Trennung: Fremde Ergebnisse sieht nur, wer in der Gruppe ist, in der sie eingetragen wurden, oder eine persönliche Freigabe bekommen hat, auch in gemeinsamen Turnieren und als Admin
- Dopplungsschutz: Gibt es für einen Spieler am selben Tag auf derselben Anlage schon eine Runde mit demselben Ergebnis, fragt die App vor dem Speichern nach. Innerhalb eines Turniers zählt nur eine Bahn für Bahn gleiche Runde
- Turniere legt jeder für sich selbst oder mit Gruppenmitgliedern an
- Anlagen aus dem [Minigolf-Atlas](https://www.minigolfsport.de/anlagenfinder.php) des Deutschen Minigolfsport Verbandes sind ohne Anlegen direkt wählbar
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

Statt der Adresse geht auch ein Benutzername, zum Beispiel `admin`; dann hat das Konto keine E-Mail-Adresse. Bei Admins ist das
genau einmal erlaubt. Dieses Admin-Konto hat keinen eigenen Spieler.

Danach `http://localhost:8080` öffnen und unter „Einstellungen“ die Adresse der App und den SMTP-Server eintragen.
Voreingestellt ist ein Testserver (Mailpit): Er nimmt E-Mails an, stellt sie aber **nicht** zu.

## Konten ohne E-Mail-Adresse

Ein Admin legt sie unter „Benutzer“ mit Benutzername und Startpasswort an. Wer sich ohne E-Mail selbst registriert, wartet auf die
Freischaltung durch einen Admin. Ein vergessenes Passwort setzt ein Admin dort neu oder der Befehl `set-user`.

Ergebnisse von Spielern ohne Konto bleiben gespeichert. Unter „Benutzer“ legt ein Admin für sie ein Konto an und übergibt ihm die Runden.

## Minigolf-Atlas

Die API lädt das Verzeichnis beim ersten Start im Hintergrund und danach alle 30 Tage neu; dafür braucht sie Internetzugang.
In der Liste „Meine Anlagen“ erscheint eine Anlage erst, wenn man sie auswählt. Der Atlas nennt keine Bahnzahl, voreingestellt sind 18 Bahnen.

## Tests

`tests/test_api.py` nur gegen eine eigene Testumgebung laufen lassen, nie gegen echte Daten; der Aufruf steht am Anfang der Datei.

## Fremde Bestandteile

Schrift Archivo (SIL Open Font License, `web/www/fonts/archivo-LICENSE.txt`). Das Ziffernmodell `api/digits.onnx` wurde mit den
Skripten in `tools/handschrift` auf MNIST und Pendigits trainiert.
