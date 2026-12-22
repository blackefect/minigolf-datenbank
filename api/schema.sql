-- Minigolf-Ergebnisse: Schema
-- Wird bei jedem Start der API ausgeführt und muss deshalb wiederholbar sein.
CREATE TABLE IF NOT EXISTS players (
    id   serial PRIMARY KEY,
    name text NOT NULL
);

-- Ordner für Anlagen (eine Ebene)
CREATE TABLE IF NOT EXISTS folders (
    id   serial PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (btrim(name) <> '')
);

CREATE TABLE IF NOT EXISTS courses (
    id       serial PRIMARY KEY,
    name     text NOT NULL,
    location text,
    holes    smallint NOT NULL DEFAULT 18 CHECK (holes BETWEEN 1 AND 36),
    UNIQUE (name, location)
);

-- Optionale Namen der Bahnen je Anlage (ohne Eintrag: nur Nummer)
CREATE TABLE IF NOT EXISTS course_holes (
    course_id int      NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    hole      smallint NOT NULL CHECK (hole >= 1),
    name      text     NOT NULL CHECK (btrim(name) <> ''),
    PRIMARY KEY (course_id, hole)
);

CREATE TABLE IF NOT EXISTS rounds (
    id        serial PRIMARY KEY,
    player_id int  NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    course_id int  NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    played_on date NOT NULL DEFAULT current_date,
    note      text,
    created   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS hole_scores (
    round_id int      NOT NULL REFERENCES rounds(id) ON DELETE CASCADE,
    hole     smallint NOT NULL CHECK (hole >= 1),
    strokes  smallint NOT NULL CHECK (strokes BETWEEN 1 AND 7),
    PRIMARY KEY (round_id, hole)
);

-- Rundenart: Training oder Turnier
ALTER TABLE rounds ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'training' CHECK (kind IN ('training', 'turnier'));

-- Turniere: Veranstaltung auf einer Anlage mit fester Rundenzahl und Teilnehmern
CREATE TABLE IF NOT EXISTS tournaments (
    id          serial PRIMARY KEY,
    name        text NOT NULL CHECK (btrim(name) <> ''),
    played_on   date NOT NULL DEFAULT current_date,
    course_id   int  NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    round_count smallint NOT NULL DEFAULT 1 CHECK (round_count BETWEEN 1 AND 10),
    note        text,
    created     timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS tournament_players (
    tournament_id int NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE,
    player_id     int NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    PRIMARY KEY (tournament_id, player_id)
);
ALTER TABLE rounds ADD COLUMN IF NOT EXISTS tournament_id int REFERENCES tournaments(id) ON DELETE SET NULL;
ALTER TABLE rounds ADD COLUMN IF NOT EXISTS tournament_round smallint;
CREATE UNIQUE INDEX IF NOT EXISTS rounds_tournament_uniq ON rounds (tournament_id, player_id, tournament_round)
    WHERE tournament_id IS NOT NULL;

ALTER TABLE courses ADD COLUMN IF NOT EXISTS folder_id int REFERENCES folders(id) ON DELETE SET NULL;

-- Benutzer und Anmeldung
CREATE TABLE IF NOT EXISTS users (
    id        serial PRIMARY KEY,
    username  text NOT NULL UNIQUE CHECK (username = lower(username) AND username ~ '^[a-z0-9._-]{2,32}$'),
    pw_hash   text NOT NULL,
    role      text NOT NULL DEFAULT 'member' CHECK (role IN ('admin', 'member', 'guest')),
    player_id int UNIQUE REFERENCES players(id) ON DELETE SET NULL,
    created   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sessions (
    token   text PRIMARY KEY,
    user_id int NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires timestamptz NOT NULL
);

CREATE INDEX IF NOT EXISTS rounds_player_idx ON rounds (player_id, played_on);
CREATE INDEX IF NOT EXISTS rounds_course_idx ON rounds (course_id, played_on);

-- Mehrtägige Turniere: optionales Enddatum (ohne: eintägig am played_on)
ALTER TABLE tournaments ADD COLUMN IF NOT EXISTS end_on date;
DO $$ BEGIN
    ALTER TABLE tournaments ADD CONSTRAINT tournaments_end_check CHECK (end_on IS NULL OR end_on >= played_on);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- Abweichende Rundenzahl je Teilnehmer (NULL = Rundenzahl des Turniers), z. B. nach einem Cut
ALTER TABLE tournament_players ADD COLUMN IF NOT EXISTS round_count smallint CHECK (round_count BETWEEN 1 AND 10);

-- ---------------------------------------------------------------------------
-- Konten: Anmeldung per E-Mail, Registrierung, Besitz von Daten
-- ---------------------------------------------------------------------------
ALTER TABLE users ALTER COLUMN username DROP NOT NULL;      -- nur noch für Konten von vor der E-Mail-Umstellung
ALTER TABLE users ADD COLUMN IF NOT EXISTS email        text;
ALTER TABLE users ADD COLUMN IF NOT EXISTS display_name text;
ALTER TABLE users ADD COLUMN IF NOT EXISTS active       boolean NOT NULL DEFAULT true;
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login   timestamptz;
CREATE UNIQUE INDEX IF NOT EXISTS users_email_uniq ON users (email);
UPDATE users u SET display_name = coalesce((SELECT p.name FROM players p WHERE p.id = u.player_id), u.username, u.email)
 WHERE display_name IS NULL;

-- Sitzungen: nur noch der Hash des Tokens liegt in der Datenbank
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'sessions' AND column_name = 'token') THEN
        UPDATE sessions SET token = encode(sha256(token::bytea), 'hex');
        ALTER TABLE sessions RENAME COLUMN token TO token_hash;
    END IF;
END $$;

-- Besitz: players.owner_id = Konto, das den Spieler verwaltet; created_by = Konto, das den Eintrag angelegt hat.
-- Beim ersten Lauf gehört der gesamte Altbestand dem ersten Admin.
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'players' AND column_name = 'owner_id') THEN
        ALTER TABLE players     ADD COLUMN owner_id   int REFERENCES users(id) ON DELETE SET NULL;
        ALTER TABLE rounds      ADD COLUMN created_by int REFERENCES users(id) ON DELETE SET NULL;
        ALTER TABLE tournaments ADD COLUMN created_by int REFERENCES users(id) ON DELETE SET NULL;
        ALTER TABLE courses     ADD COLUMN created_by int REFERENCES users(id) ON DELETE SET NULL;
        UPDATE players p   SET owner_id   = coalesce((SELECT id FROM users u WHERE u.player_id = p.id),
                                                     (SELECT min(id) FROM users WHERE role = 'admin'));
        UPDATE rounds      SET created_by = (SELECT min(id) FROM users WHERE role = 'admin');
        UPDATE tournaments SET created_by = (SELECT min(id) FROM users WHERE role = 'admin');
        UPDATE courses     SET created_by = (SELECT min(id) FROM users WHERE role = 'admin');
    END IF;
END $$;
ALTER TABLE players DROP CONSTRAINT IF EXISTS players_name_key;     -- Namen sind nur noch je Konto eindeutig
CREATE UNIQUE INDEX IF NOT EXISTS players_owner_name_uniq ON players (owner_id, name);
CREATE INDEX IF NOT EXISTS rounds_created_by_idx ON rounds (created_by);
CREATE INDEX IF NOT EXISTS rounds_tournament_idx ON rounds (tournament_id) WHERE tournament_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS tournament_players_player_idx ON tournament_players (player_id);

-- Offene Registrierungen: das Konto entsteht erst nach Bestätigung der E-Mail-Adresse
CREATE TABLE IF NOT EXISTS registrations (
    id         serial PRIMARY KEY,
    email      text NOT NULL,
    name       text NOT NULL,
    pw_hash    text NOT NULL,
    token_hash text NOT NULL UNIQUE,
    created    timestamptz NOT NULL DEFAULT now(),
    expires    timestamptz NOT NULL
);

-- Einmal-Links: Passwort setzen ('password'), neue E-Mail-Adresse bestätigen ('email')
CREATE TABLE IF NOT EXISTS user_tokens (
    token_hash text PRIMARY KEY,
    user_id    int  NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind       text NOT NULL CHECK (kind IN ('password', 'email')),
    email      text,
    expires    timestamptz NOT NULL
);

-- ---------------------------------------------------------------------------
-- Teilen: Gruppen und Freigaben
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS groups (
    id          serial PRIMARY KEY,
    name        text NOT NULL CHECK (btrim(name) <> ''),
    owner_id    int  NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    invite_code text NOT NULL UNIQUE,
    created     timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS group_members (
    group_id int NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    user_id  int NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    joined   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (group_id, user_id)
);

-- Eine Freigabe zeigt die Ergebnisse eines Spielers einer Person (nach Annahme) oder einer Gruppe.
CREATE TABLE IF NOT EXISTS shares (
    id         serial PRIMARY KEY,
    player_id  int  NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    created_by int  NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    group_id   int  REFERENCES groups(id) ON DELETE CASCADE,
    email      text,                                               -- Einladung an eine Person
    user_id    int  REFERENCES users(id) ON DELETE CASCADE,        -- gesetzt, sobald angenommen
    can_enter  boolean NOT NULL DEFAULT false,                     -- darf Runden für den Spieler erfassen
    created    timestamptz NOT NULL DEFAULT now(),
    CHECK ((group_id IS NULL) <> (email IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS shares_group_uniq ON shares (player_id, group_id) WHERE group_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS shares_email_uniq ON shares (player_id, email) WHERE email IS NOT NULL;
CREATE INDEX IF NOT EXISTS shares_user_idx ON shares (user_id);

-- Zentrale Rechteregeln; alle Abfragen der API gehen hierüber.
-- Eigener Spieler und selbst verwaltete Spieler ohne fremdes Konto
CREATE OR REPLACE FUNCTION my_players(uid int) RETURNS SETOF int LANGUAGE sql STABLE AS $$
    SELECT player_id FROM users WHERE id = uid AND player_id IS NOT NULL
    UNION
    SELECT p.id FROM players p WHERE p.owner_id = uid
       AND NOT EXISTS (SELECT 1 FROM users u WHERE u.player_id = p.id AND u.id <> uid)
$$;
-- Für mich freigegebene Spieler (direkt oder über eine Gruppe)
CREATE OR REPLACE FUNCTION shared_players(uid int, need_enter boolean) RETURNS SETOF int LANGUAGE sql STABLE AS $$
    SELECT s.player_id FROM shares s
     WHERE (s.user_id = uid OR EXISTS (SELECT 1 FROM group_members m WHERE m.group_id = s.group_id AND m.user_id = uid))
       AND (s.can_enter OR NOT need_enter)
$$;
CREATE OR REPLACE FUNCTION visible_players(uid int) RETURNS SETOF int LANGUAGE sql STABLE AS $$
    SELECT my_players(uid) UNION SELECT shared_players(uid, false)
$$;
CREATE OR REPLACE FUNCTION enterable_players(uid int) RETURNS SETOF int LANGUAGE sql STABLE AS $$
    SELECT my_players(uid) UNION SELECT shared_players(uid, true)
$$;

-- ---------------------------------------------------------------------------
-- Einstellungen und Protokoll der versendeten E-Mails
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS settings (
    key   text PRIMARY KEY,
    value jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS mail_log (
    id        serial PRIMARY KEY,
    created   timestamptz NOT NULL DEFAULT now(),
    recipient text NOT NULL,
    subject   text NOT NULL,
    error     text                                                 -- NULL = vom Server angenommen
);

-- ---------------------------------------------------------------------------
-- Auswertungssichten (neue Spalten nur hinten anhängen)
-- ---------------------------------------------------------------------------
CREATE OR REPLACE VIEW round_totals AS
SELECT r.id, r.played_on, r.note,
       p.id AS player_id, p.name AS player,
       c.id AS course_id, c.name AS course, c.location, c.holes,
       sum(h.strokes)::int                       AS total,
       count(*) FILTER (WHERE h.strokes = 1)::int AS aces,
       array_agg(h.strokes ORDER BY h.hole)       AS strokes,
       r.kind,
       r.tournament_id, r.tournament_round,
       r.created_by
FROM rounds r
JOIN players p ON p.id = r.player_id
JOIN courses c ON c.id = r.course_id
JOIN hole_scores h ON h.round_id = r.id
GROUP BY r.id, p.id, c.id;

-- Einzelergebnisse pro Bahn mit Spieler/Anlage/Datum (für Bahn-Statistiken)
CREATE OR REPLACE VIEW hole_results AS
SELECT h.round_id, h.hole, h.strokes,
       r.played_on, r.player_id, p.name AS player,
       r.course_id, c.name AS course, c.location,
       ch.name AS hole_name,
       r.kind,
       r.created_by
FROM hole_scores h
JOIN rounds r  ON r.id = h.round_id
JOIN players p ON p.id = r.player_id
JOIN courses c ON c.id = r.course_id
LEFT JOIN course_holes ch ON ch.course_id = r.course_id AND ch.hole = h.hole;
