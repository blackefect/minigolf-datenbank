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
ALTER TABLE users ALTER COLUMN username DROP NOT NULL;      -- Anmeldename für Konten ohne E-Mail-Adresse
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

-- created_by = Konto, das den Eintrag angelegt hat; beim ersten Lauf gehört der gesamte Altbestand dem ersten Admin.
-- Zu jedem Konto gehört höchstens ein Spieler (users.player_id). Spieler ohne Konto stammen aus der Zeit davor oder aus
-- gelöschten Konten; ein Admin kann sie einem Konto übergeben. players.owner_id wird nicht mehr ausgewertet.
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
ALTER TABLE players DROP CONSTRAINT IF EXISTS players_name_key;     -- Namen dürfen mehrfach vorkommen
DROP INDEX IF EXISTS players_owner_name_uniq;
CREATE INDEX IF NOT EXISTS rounds_created_by_idx ON rounds (created_by);
CREATE INDEX IF NOT EXISTS rounds_tournament_idx ON rounds (tournament_id) WHERE tournament_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS tournament_players_player_idx ON tournament_players (player_id);

-- Offene Registrierungen: das Konto entsteht erst, wenn die E-Mail-Adresse bestätigt ist oder (ohne Adresse) ein Admin zustimmt
CREATE TABLE IF NOT EXISTS registrations (
    id         serial PRIMARY KEY,
    email      text NOT NULL,
    name       text NOT NULL,
    pw_hash    text NOT NULL,
    token_hash text NOT NULL UNIQUE,
    created    timestamptz NOT NULL DEFAULT now(),
    expires    timestamptz NOT NULL
);
ALTER TABLE registrations ALTER COLUMN email DROP NOT NULL;
ALTER TABLE registrations ADD COLUMN IF NOT EXISTS username text;
CREATE UNIQUE INDEX IF NOT EXISTS registrations_username_uniq ON registrations (username);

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

-- Eine Freigabe zeigt die eigenen Ergebnisse einer einzelnen Person, sobald sie annimmt.
CREATE TABLE IF NOT EXISTS shares (
    id         serial PRIMARY KEY,
    player_id  int  NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    created_by int  NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    email      text,                                               -- E-Mail-Adresse oder Benutzername der eingeladenen Person
    user_id    int  REFERENCES users(id) ON DELETE CASCADE,        -- gesetzt, sobald angenommen
    can_enter  boolean NOT NULL DEFAULT false,                     -- darf Runden für den Spieler erfassen
    created    timestamptz NOT NULL DEFAULT now()
);
-- Freigaben an Gruppen gibt es nicht mehr: Mitglieder sehen die Runden, die in der Gruppe eingetragen sind (rounds.group_id).
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'shares' AND column_name = 'group_id') THEN
        DELETE FROM shares WHERE group_id IS NOT NULL;
        ALTER TABLE shares DROP COLUMN group_id;
    END IF;
END $$;
CREATE UNIQUE INDEX IF NOT EXISTS shares_email_uniq ON shares (player_id, email) WHERE email IS NOT NULL;
CREATE INDEX IF NOT EXISTS shares_user_idx ON shares (user_id);
CREATE INDEX IF NOT EXISTS group_members_user_idx ON group_members (user_id);

-- Einladungen in eine Gruppe: an einen vorhandenen Spieler (user_id) oder an eine E-Mail-Adresse; Mitglied wird, wer annimmt
CREATE TABLE IF NOT EXISTS group_invites (
    id       serial PRIMARY KEY,
    group_id int  NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    user_id  int  REFERENCES users(id) ON DELETE CASCADE,
    email    text,
    created  timestamptz NOT NULL DEFAULT now(),
    CHECK ((user_id IS NULL) <> (email IS NULL)),
    UNIQUE (group_id, user_id),
    UNIQUE (group_id, email)
);

-- Gruppe, in der eine Runde oder ein Turnier eingetragen wurde (NULL = privat). Die Runde gehört weiterhin dem Spieler;
-- Runden eines Turniers haben immer dieselbe Gruppe wie das Turnier.
ALTER TABLE rounds      ADD COLUMN IF NOT EXISTS group_id int REFERENCES groups(id) ON DELETE SET NULL;
ALTER TABLE tournaments ADD COLUMN IF NOT EXISTS group_id int REFERENCES groups(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS rounds_group_idx ON rounds (group_id) WHERE group_id IS NOT NULL;

-- Zentrale Rechteregeln; alle Abfragen der API gehen hierüber.
CREATE OR REPLACE FUNCTION my_players(uid int) RETURNS SETOF int LANGUAGE sql STABLE AS $$
    SELECT player_id FROM users WHERE id = uid AND player_id IS NOT NULL
$$;
CREATE OR REPLACE FUNCTION my_groups(uid int) RETURNS SETOF int LANGUAGE sql STABLE AS $$
    SELECT group_id FROM group_members WHERE user_id = uid
$$;
-- Spieler, die mir ihre Ergebnisse persönlich freigegeben haben
CREATE OR REPLACE FUNCTION shared_players(uid int, need_enter boolean) RETURNS SETOF int LANGUAGE sql STABLE AS $$
    SELECT s.player_id FROM shares s JOIN users u ON u.player_id = s.player_id
     WHERE s.user_id = uid AND (s.can_enter OR NOT need_enter)
$$;
-- Spieler, von denen ich alles sehe: ich selbst und persönliche Freigaben
CREATE OR REPLACE FUNCTION visible_players(uid int) RETURNS SETOF int LANGUAGE sql STABLE AS $$
    SELECT my_players(uid) UNION SELECT shared_players(uid, false)
$$;
-- Mitglieder meiner Gruppen; voneinander sehen sie nur die Runden, die in der jeweiligen Gruppe eingetragen sind
CREATE OR REPLACE FUNCTION group_players(uid int) RETURNS TABLE (group_id int, player_id int) LANGUAGE sql STABLE AS $$
    SELECT m.group_id, u.player_id FROM group_members m JOIN users u ON u.id = m.user_id
     WHERE m.group_id IN (SELECT my_groups(uid)) AND u.player_id IS NOT NULL
$$;
-- Spieler, für die ich Runden erfassen darf: privat (gid NULL) oder in der Gruppe gid
DROP FUNCTION IF EXISTS enterable_players(int);
CREATE OR REPLACE FUNCTION enterable_players(uid int, gid int) RETURNS SETOF int LANGUAGE sql STABLE AS $$
    SELECT my_players(uid)
    UNION SELECT shared_players(uid, true) WHERE gid IS NULL
    UNION SELECT gp.player_id FROM group_players(uid) gp WHERE gp.group_id = gid
$$;

-- ---------------------------------------------------------------------------
-- Minigolf-Atlas des Deutschen Minigolfsport Verbandes (api/atlas.py lädt ihn regelmäßig neu)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS atlas (
    key      text PRIMARY KEY,                                     -- PLZ, Ort, Straße und System
    zip      text NOT NULL,
    town     text NOT NULL,
    street   text NOT NULL,
    system   text NOT NULL,                                        -- beton, eternit, filz, sonstiges, ka
    several  boolean NOT NULL,                                     -- mehrere Systeme an dieser Adresse
    approved boolean NOT NULL,                                     -- abgenommene Turnieranlage
    club     boolean NOT NULL,
    search   text NOT NULL,
    fetched  timestamptz NOT NULL DEFAULT now()
);
-- Aus dem Atlas übernommene Anlagen; kein Fremdschlüssel, weil Einträge dort verschwinden können
ALTER TABLE courses ADD COLUMN IF NOT EXISTS atlas_key text;
CREATE UNIQUE INDEX IF NOT EXISTS courses_atlas_uniq ON courses (atlas_key);
-- Wer welche Atlas-Anlage ausgewählt hat; andere erfahren davon nichts
CREATE TABLE IF NOT EXISTS course_users (
    course_id int NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    user_id   int NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (course_id, user_id)
);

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
       r.created_by,
       r.group_id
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
       r.created_by,
       r.group_id
FROM hole_scores h
JOIN rounds r  ON r.id = h.round_id
JOIN players p ON p.id = r.player_id
JOIN courses c ON c.id = r.course_id
LEFT JOIN course_holes ch ON ch.course_id = r.course_id AND ch.hole = h.hole;
