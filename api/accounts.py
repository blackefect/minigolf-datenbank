"""Anmeldung mit E-Mail-Adresse oder Benutzername, Registrierung, Passwort-Links und Benutzerverwaltung."""
import hashlib
import hmac
import re
import secrets
import time

import psycopg

import mail
import settings
from core import ApiError, current_user, db, hit, hits, limit, opt_int, q, request, sha, text, uid
from players import NO_ACCOUNT

ROLES = {"guest": 0, "member": 1, "admin": 2}
ROLE_NAMES = {"admin": "Admin", "member": "Mitglied", "guest": "Gast"}
REGISTER_HOURS, WAITING_HOURS, PASSWORD_HOURS, INVITE_HOURS, EMAIL_HOURS = 48, 24 * 14, 2, 24 * 7, 24
WINDOW = 600
ADMIN_NEEDS_EMAIL = "Ein Admin-Konto braucht eine E-Mail-Adresse"
EMAIL_TAKEN, USERNAME_TAKEN = "Für diese E-Mail-Adresse gibt es bereits ein Konto", "Dieser Benutzername ist schon vergeben"


# --- Passwörter -----------------------------------------------------------

def hash_pw(pw):
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 600_000)
    return f"pbkdf2_sha256$600000${salt.hex()}${dk.hex()}"


def check_pw(pw, stored):
    try:
        _, it, salt, dk = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", str(pw or "").encode(), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(calc.hex(), dk)
    except (ValueError, AttributeError):
        return False


DUMMY_HASH = hash_pw(secrets.token_hex(16))      # gleiche Rechenzeit, wenn es das Konto nicht gibt


def valid_pw(pw):
    if not isinstance(pw, str) or len(pw) < 8:
        raise ApiError(400, "Das Passwort muss mindestens 8 Zeichen haben")
    if len(pw) > 200:
        raise ApiError(400, "Das Passwort ist zu lang")
    return pw


def valid_email(value):
    value = str(value or "").strip().lower()
    if len(value) > 200 or not settings.EMAIL_RE.fullmatch(value) or "." not in value.split("@")[1]:
        raise ApiError(400, "Bitte eine gültige E-Mail-Adresse eingeben")
    return value


def valid_username(value):
    value = str(value or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9._-]{2,32}", value):
        raise ApiError(400, "Benutzername: 2 bis 32 Zeichen, nur Buchstaben a bis z, Ziffern, Punkt, Binde- und Unterstrich")
    return value


def login_fields(body):
    """Womit sich ein neues Konto anmeldet: (E-Mail-Adresse, None) oder (None, Benutzername)."""
    if body.get("username") and not body.get("email"):
        return None, valid_username(body["username"])
    return valid_email(body.get("email")), None


# --- Sitzung ----------------------------------------------------------------

USER_SQL = """SELECT u.id, u.email, u.username, u.display_name, u.role, u.player_id, u.active, u.pw_hash, u.created, u.last_login,
                     p.name AS player
              FROM users u LEFT JOIN players p ON p.id = u.player_id"""


def public_user(u):
    return {"id": u["id"], "name": u["display_name"], "email": u["email"], "username": u["username"], "role": u["role"],
            "role_name": ROLE_NAMES[u["role"]], "player_id": u["player_id"], "player": u["player"]}


def session_user(token):
    """Benutzer zum Sitzungs-Cookie oder None."""
    return q(USER_SQL + " JOIN sessions s ON s.user_id = u.id WHERE s.token_hash=%s AND s.expires > now() AND u.active",
             (sha(token),), one=True)


def open_session(user_id):
    token = secrets.token_urlsafe(32)
    with db() as conn:
        conn.execute("DELETE FROM sessions WHERE expires < now()")
        conn.execute("INSERT INTO sessions(token_hash, user_id, expires) VALUES (%s,%s, now() + make_interval(days => %s))",
                     (sha(token), user_id, settings.get("session_days")))
        conn.execute("UPDATE users SET last_login = now() WHERE id=%s", (user_id,))
    request.set_cookie = token
    return public_user(q(USER_SQL + " WHERE u.id=%s", (user_id,), one=True))


def login(body):
    name = str(body.get("email") or "").strip().lower()
    keys = [(("login-ip", request.ip), 20), (("login-konto", name), 6)]
    if any(hits(k, WINDOW) >= n for k, n in keys):
        raise ApiError(429, "Zu viele Fehlversuche. Bitte in 10 Minuten erneut versuchen.")
    # Ein Benutzername gilt nur, solange für das Konto keine E-Mail-Adresse hinterlegt ist.
    u = q(USER_SQL + " WHERE u.email=%s OR (u.email IS NULL AND u.username=%s)", (name, name), one=True)
    if not check_pw(body.get("password"), u["pw_hash"] if u else DUMMY_HASH) or not u:
        for k, _ in keys:
            hit(k)
        time.sleep(0.5)
        raise ApiError(401, "Die Anmeldedaten sind falsch")
    if not u["active"]:
        raise ApiError(403, "Dieses Konto ist gesperrt")
    return open_session(u["id"])


def logout(_):
    q("DELETE FROM sessions WHERE token_hash=%s", (request.token_hash,))
    request.set_cookie = ""
    return {"ok": True}


def me(_):
    return public_user(current_user())


# --- Registrierung ----------------------------------------------------------

def register(body):
    """Registrierung vormerken. Bei E-Mail-Adressen ist die Antwort immer gleich, damit sie nicht verrät, ob es ein Konto gibt."""
    if not settings.get("registration_enabled"):
        raise ApiError(403, "Die Registrierung ist derzeit nicht freigeschaltet")
    (email, username), name, password = login_fields(body), text(body, "name", 60, "Der Name"), valid_pw(body.get("password"))
    limit(("register", request.ip), 5, 3600)                 # erst nach der Prüfung, damit Tippfehler nicht zählen
    pw_hash, token = hash_pw(password), secrets.token_urlsafe(32)
    if username:
        return _register_username(username, name, pw_hash)
    url = mail.link("confirm", token)
    answer = {"ok": True, "email": email}
    if hits(("mail", email), 3600) >= 4:
        return answer
    hit(("mail", email))
    title = settings.get("title")
    if q("SELECT 1 FROM users WHERE email=%s", (email,), one=True):
        mail.send(email, f"Du hast bereits ein Konto bei {title}",
                  ["Mit dieser E-Mail-Adresse wurde gerade eine Registrierung versucht. Es gibt dafür aber schon ein Konto.",
                   "Falls du dein Passwort vergessen hast, kannst du auf der Anmeldeseite ein neues setzen. "
                   "Warst du das nicht, brauchst du nichts zu tun."], ("Zur Anmeldung", settings.get("public_url")))
        return answer
    with db() as conn:
        conn.execute("DELETE FROM registrations WHERE expires < now()")
        conn.execute("INSERT INTO registrations(email, name, pw_hash, token_hash, expires) "
                     "VALUES (%s,%s,%s,%s, now() + make_interval(hours => %s))", (email, name, pw_hash, sha(token), REGISTER_HOURS))
    mail.send(email, f"Bestätige deine Registrierung bei {title}",
              [f"Hallo {name}, bitte bestätige deine E-Mail-Adresse, um die Registrierung abzuschließen.",
               f"Du gibst dabei noch einmal das Passwort ein, das du bei der Registrierung gewählt hast. Der Link gilt {REGISTER_HOURS} Stunden.",
               "Hast du dich nicht registriert, ignoriere diese Nachricht. Es wird dann kein Konto angelegt."],
              ("E-Mail-Adresse bestätigen", url))
    return answer


def _register_username(username, name, pw_hash):
    """Ohne E-Mail-Adresse gibt es nichts zu bestätigen; stattdessen schaltet ein Admin das Konto frei."""
    try:
        with db() as conn:
            conn.execute("DELETE FROM registrations WHERE expires < now()")
            if conn.execute("SELECT 1 FROM users WHERE username=%s", (username,)).fetchone():
                raise ApiError(409, USERNAME_TAKEN)
            conn.execute("INSERT INTO registrations(username, name, pw_hash, token_hash, expires) "
                         "VALUES (%s,%s,%s,%s, now() + make_interval(hours => %s))",
                         (username, name, pw_hash, sha(secrets.token_urlsafe(32)), WAITING_HOURS))
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, USERNAME_TAKEN)
    if hits("mail-admins", 3600) < 4:
        hit("mail-admins")
        for a in q("SELECT email FROM users WHERE role='admin' AND active AND email IS NOT NULL"):
            mail.send(a["email"], f"Neue Registrierung bei {settings.get('title')}",
                      [f"{name} möchte ein Konto ohne E-Mail-Adresse, der Benutzername ist {username}.",
                       "Schalte das Konto unter „Benutzer“ frei oder verwirf die Registrierung."],
                      ("Registrierung ansehen", f"{settings.get('public_url')}/#users"))
    return {"ok": True, "username": username}


def _ensure_player(conn, user_id):
    """Eigenen Spieler anlegen, falls das Konto noch keinen hat."""
    u = conn.execute("SELECT display_name, player_id FROM users WHERE id=%s", (user_id,)).fetchone()
    if not u["player_id"]:
        pid = conn.execute("INSERT INTO players(name) VALUES (%s) RETURNING id", (u["display_name"],)).fetchone()["id"]
        conn.execute("UPDATE users SET player_id=%s WHERE id=%s", (pid, user_id))


def _create_account(conn, email, username, name, pw_hash, role="member", with_player=True):
    try:
        user_id = conn.execute("INSERT INTO users(email, username, display_name, pw_hash, role) VALUES (%s,%s,%s,%s,%s) RETURNING id",
                               (email, username, name, pw_hash, role)).fetchone()["id"]
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, USERNAME_TAKEN if username else EMAIL_TAKEN)
    conn.execute("DELETE FROM registrations WHERE email=%s OR username=%s", (email, username))
    if with_player:
        _ensure_player(conn, user_id)
    return user_id


def confirm_registration(body):
    """Konto anlegen. Das Passwort wird mit abgefragt: Wer eine fremde Adresse registriert,
    kann so nicht darauf hoffen, dass deren Besitzer das Konto für ihn freischaltet."""
    limit(("confirm", request.ip), 20, WINDOW)
    r = q("SELECT * FROM registrations WHERE token_hash=%s AND email IS NOT NULL AND expires > now()", (sha(str(body.get("token") or "")),), one=True)
    if not r:
        raise ApiError(400, "Der Link ist abgelaufen oder wurde schon verwendet. Bitte erneut registrieren.")
    if not check_pw(body.get("password"), r["pw_hash"]):
        raise ApiError(400, "Das Passwort stimmt nicht mit dem aus der Registrierung überein")
    with db() as conn:
        user_id = _create_account(conn, r["email"], None, r["name"], r["pw_hash"])
    return open_session(user_id)


def list_registrations(_):
    return q("SELECT id, email, username, name, created, expires FROM registrations WHERE expires > now() ORDER BY created DESC")


def approve_registration(_, rid):
    """Konto freischalten: Registrierungen ohne E-Mail-Adresse, oder wenn die Bestätigung per E-Mail nicht möglich ist."""
    r = q("SELECT * FROM registrations WHERE id=%s", (int(rid),), one=True)
    if not r:
        raise ApiError(404, "Registrierung nicht gefunden")
    with db() as conn:
        _create_account(conn, r["email"], r["username"], r["name"], r["pw_hash"])
    return {"name": r["name"]}


def delete_registration(_, rid):
    q("DELETE FROM registrations WHERE id=%s", (int(rid),))
    return {"deleted": int(rid)}


# --- Einmal-Links -------------------------------------------------------------

def _new_token(conn, user_id, kind, hours, email=None):
    token = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM user_tokens WHERE (user_id=%s AND kind=%s) OR expires < now()", (user_id, kind))
    conn.execute("INSERT INTO user_tokens(token_hash, user_id, kind, email, expires) VALUES (%s,%s,%s,%s, now() + make_interval(hours => %s))",
                 (sha(token), user_id, kind, email, hours))
    return token


def _token(conn, token, kind):
    t = conn.execute("DELETE FROM user_tokens WHERE token_hash=%s AND kind=%s AND expires > now() RETURNING user_id, email",
                     (sha(str(token or "")), kind)).fetchone()
    if not t:
        raise ApiError(400, "Der Link ist abgelaufen oder wurde schon verwendet")
    return t


def forgot_password(body):
    limit(("forgot", request.ip), 8, 3600)
    email = valid_email(body.get("email"))
    u = q("SELECT id, display_name FROM users WHERE email=%s AND active", (email,), one=True)
    if u and hits(("mail", email), 3600) < 4:
        hit(("mail", email))
        with db() as conn:
            url = mail.link("password", _new_token(conn, u["id"], "password", PASSWORD_HOURS))
        mail.send(email, f"Neues Passwort für {settings.get('title')}",
                  [f"Hallo {u['display_name']}, über diesen Link kannst du ein neues Passwort setzen.",
                   f"Der Link gilt {PASSWORD_HOURS} Stunden und nur einmal. Hast du ihn nicht angefordert, bleibt dein Passwort unverändert."],
                  ("Neues Passwort setzen", url))
    return {"ok": True}


def reset_password(body):
    limit(("reset", request.ip), 20, WINDOW)
    pw_hash = hash_pw(valid_pw(body.get("password")))
    with db() as conn:
        user_id = _token(conn, body.get("token"), "password")["user_id"]
        if not conn.execute("UPDATE users SET pw_hash=%s WHERE id=%s AND active RETURNING id", (pw_hash, user_id)).fetchone():
            raise ApiError(403, "Dieses Konto ist gesperrt")
        conn.execute("DELETE FROM sessions WHERE user_id=%s", (user_id,))
    return open_session(user_id)


# --- Eigenes Konto --------------------------------------------------------------

def _require_password(body, key="password"):
    limit(("pw", uid()), 10, WINDOW)
    if not check_pw(body.get(key), current_user()["pw_hash"]):
        raise ApiError(400, "Das Passwort ist falsch")


def _rename(conn, user_id, name):
    """Der Name des Kontos ist auch der Name des Spielers."""
    conn.execute("UPDATE users SET display_name=%s WHERE id=%s", (name, user_id))
    conn.execute("UPDATE players SET name=%s WHERE id=(SELECT player_id FROM users WHERE id=%s)", (name, user_id))


def update_me(body):
    with db() as conn:
        _rename(conn, uid(), text(body, "name", 60, "Der Name"))
    return public_user(q(USER_SQL + " WHERE u.id=%s", (uid(),), one=True))


def change_password(body):
    _require_password(body, "old_password")
    q("UPDATE users SET pw_hash=%s WHERE id=%s", (hash_pw(valid_pw(body.get("new_password"))), uid()))
    q("DELETE FROM sessions WHERE user_id=%s AND token_hash<>%s", (uid(), request.token_hash))   # andere Geräte abmelden
    return {"ok": True}


def change_email(body):
    """Neue Adresse wird erst nach Klick auf den Link in der E-Mail übernommen."""
    _require_password(body)
    email = valid_email(body.get("email"))
    limit(("email", uid()), 5, 3600)
    with db() as conn:
        url = mail.link("email", _new_token(conn, uid(), "email", EMAIL_HOURS, email))
    if not q("SELECT 1 FROM users WHERE email=%s", (email,), one=True):
        mail.send(email, f"Neue E-Mail-Adresse für {settings.get('title')}",
                  [f"Hallo {current_user()['display_name']}, bitte bestätige, dass du dich künftig mit dieser Adresse anmelden möchtest.",
                   f"Der Link gilt {EMAIL_HOURS} Stunden. Bis dahin ändert sich nichts."], ("Adresse bestätigen", url))
    return {"ok": True, "email": email}


def confirm_email(body):
    limit(("confirm", request.ip), 20, WINDOW)
    try:
        with db() as conn:
            t = _token(conn, body.get("token"), "email")
            conn.execute("UPDATE users SET email=%s WHERE id=%s", (t["email"], t["user_id"]))
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, "Diese E-Mail-Adresse wird bereits von einem anderen Konto verwendet")
    return {"email": t["email"]}


def delete_me(body):
    _require_password(body)
    result = _delete_account(uid())
    request.set_cookie = ""
    return result


# --- Benutzerverwaltung (Admin) ----------------------------------------------------

def list_users(_):
    rows = q("SELECT x.*, (SELECT count(*) FROM rounds r WHERE r.player_id = x.player_id) AS rounds "
             f"FROM ({USER_SQL}) x ORDER BY lower(x.display_name)")
    return [{**public_user(u), "active": u["active"], "created": u["created"], "last_login": u["last_login"], "rounds": u["rounds"]}
            for u in rows]


def _role(body):
    if body.get("role") not in ROLES:
        raise ApiError(400, "Ungültige Rolle")
    return body["role"]


def _link_player(conn, user_id, pid):
    """Spieler ohne Konto an ein Konto übergeben. Hat das Konto schon eigene Ergebnisse, werden beide zusammengeführt."""
    u = conn.execute("SELECT player_id, display_name FROM users WHERE id=%s FOR UPDATE", (user_id,)).fetchone()
    p = conn.execute(f"SELECT id, name FROM players p WHERE id=%s AND {NO_ACCOUNT} FOR UPDATE", (pid,)).fetchone()
    if not p:
        raise ApiError(409, "Dieser Spieler gehört bereits zu einem Konto")
    conn.execute("DELETE FROM shares WHERE player_id=%s", (pid,))
    conn.execute("UPDATE users SET player_id=%s WHERE id=%s", (pid, user_id))
    conn.execute("UPDATE players SET name=%s WHERE id=%s", (u["display_name"], pid))
    if not u["player_id"]:
        return
    try:
        conn.execute("UPDATE rounds SET player_id=%s WHERE player_id=%s", (pid, u["player_id"]))
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, f"Für „{p['name']}“ und das Konto gibt es Ergebnisse in derselben Turnierrunde. Bitte zuerst eines davon löschen.")
    conn.execute("INSERT INTO tournament_players(tournament_id, player_id, round_count) "
                 "SELECT tournament_id, %s, round_count FROM tournament_players WHERE player_id=%s ON CONFLICT DO NOTHING", (pid, u["player_id"]))
    conn.execute("UPDATE shares SET player_id=%s WHERE player_id=%s", (pid, u["player_id"]))
    conn.execute("DELETE FROM players WHERE id=%s", (u["player_id"],))


def add_user(body):
    """Konto anlegen: mit E-Mail-Adresse kommt eine Einladung, das Passwort setzt die Person selbst;
    ohne Adresse gelten Benutzername und Startpasswort. Auf Wunsch gleich mit Ergebnissen eines Spielers ohne Konto und in einer Gruppe."""
    (email, username), name, role = login_fields(body), text(body, "name", 60, "Der Name"), _role(body)
    pid, gid = opt_int(body.get("player_id"), "Spieler"), opt_int(body.get("group_id"), "Gruppe")
    if username and role == "admin":
        raise ApiError(400, ADMIN_NEEDS_EMAIL)
    if email:
        mail.link("password", "")                      # früh prüfen, ob Links möglich sind
    pw_hash = hash_pw(valid_pw(body.get("password")) if username else secrets.token_urlsafe(32))
    with db() as conn:
        user_id = _create_account(conn, email, username, name, pw_hash, role, with_player=role != "guest" and not pid)
        if pid:
            _link_player(conn, user_id, pid)
        if gid and not conn.execute("INSERT INTO group_members(group_id, user_id) SELECT group_id, %s FROM group_members "
                                    "WHERE group_id=%s AND user_id=%s RETURNING 1", (user_id, gid, uid())).fetchone():
            raise ApiError(404, "Gruppe nicht gefunden")
        url = email and mail.link("password", _new_token(conn, user_id, "password", INVITE_HOURS))
    title = settings.get("title")
    error = email and mail.send_now(email, f"Einladung zu {title}",
                                    [f"Hallo {name}, für dich wurde ein Konto bei {title} angelegt. Lege jetzt dein Passwort fest.",
                                     "Der Link gilt sieben Tage."], ("Passwort festlegen", url))
    return {"id": user_id, "name": name, "mail_error": error or None}


def _admins_left(conn, exclude_id):
    return conn.execute("SELECT count(*) AS n FROM users WHERE role='admin' AND active AND id<>%s", (exclude_id,)).fetchone()["n"]


def update_user(body, user_id):
    user_id, sets = int(user_id), {}
    if "role" in body:
        sets["role"] = _role(body)
    if body.get("email"):
        sets["email"] = valid_email(body["email"])
    if body.get("username"):
        sets["username"] = valid_username(body["username"])
    if "active" in body:
        sets["active"] = bool(body["active"])
        if user_id == uid() and not sets["active"]:
            raise ApiError(409, "Das eigene Konto kann nicht gesperrt werden")
    if body.get("password"):
        sets["pw_hash"] = hash_pw(valid_pw(body["password"]))
        if user_id == uid():
            raise ApiError(409, "Dein eigenes Passwort änderst du unter „Mein Konto“")
    try:
        with db() as conn:
            old = conn.execute("SELECT email, username, role FROM users WHERE id=%s FOR UPDATE", (user_id,)).fetchone()
            if not old:
                raise ApiError(404, "Benutzer nicht gefunden")
            email = sets.get("email") or old["email"]
            if email and ("pw_hash" in sets or "username" in sets):
                raise ApiError(409, "Wer eine E-Mail-Adresse hat, meldet sich damit an und setzt sein Passwort selbst über „Passwort vergessen“")
            if not email and old["role"] != "admin" and sets.get("role") == "admin":
                raise ApiError(409, ADMIN_NEEDS_EMAIL)
            if (sets.get("role", "admin") != "admin" or not sets.get("active", True)) and not _admins_left(conn, user_id):
                raise ApiError(409, "Es muss mindestens ein Admin bestehen bleiben")
            if sets:
                conn.execute(f"UPDATE users SET {', '.join(f'{k}=%s' for k in sets)} WHERE id=%s", (*sets.values(), user_id))
            if "name" in body:
                _rename(conn, user_id, text(body, "name", 60, "Der Name"))
            if body.get("player_id") not in (None, "", "new"):
                _link_player(conn, user_id, opt_int(body["player_id"], "Spieler"))
            elif body.get("player_id") == "new" or sets.get("role") == "member":
                _ensure_player(conn, user_id)
            if sets.get("active") is False or "pw_hash" in sets:
                conn.execute("DELETE FROM sessions WHERE user_id=%s", (user_id,))
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, USERNAME_TAKEN if "username" in sets else EMAIL_TAKEN)
    return {"id": user_id}


def _delete_account(user_id, keep=False):
    """Konto löschen. keep: Der Spieler bleibt mit seinen Ergebnissen ohne Konto bestehen und kann später übergeben werden."""
    with db() as conn:
        u = conn.execute("SELECT id, username, display_name, role, player_id FROM users WHERE id=%s FOR UPDATE", (user_id,)).fetchone()
        if not u:
            raise ApiError(404, "Benutzer nicht gefunden")
        if u["role"] == "admin" and not _admins_left(conn, user_id):
            raise ApiError(409, "Es muss mindestens ein Admin bestehen bleiben")
        # Gruppen an das dienstälteste Mitglied weitergeben
        conn.execute("""UPDATE groups g SET owner_id = m.user_id
                        FROM (SELECT DISTINCT ON (group_id) group_id, user_id FROM group_members WHERE user_id<>%s ORDER BY group_id, joined) m
                        WHERE g.owner_id=%s AND m.group_id = g.id""", (user_id, user_id))
        if keep:
            conn.execute("UPDATE tournaments SET created_by=%s WHERE created_by=%s", (uid(), user_id))
        else:
            conn.execute("DELETE FROM players WHERE id=%s", (u["player_id"],))
            conn.execute("DELETE FROM tournaments t WHERE t.created_by=%s AND NOT EXISTS "
                         "(SELECT 1 FROM tournament_players tp WHERE tp.tournament_id = t.id)", (user_id,))
        conn.execute("DELETE FROM shares WHERE user_id IS NULL AND email=%s", (u["username"],))     # der Benutzername wird wieder frei
        conn.execute("DELETE FROM users WHERE id=%s", (user_id,))
    return {"deleted": user_id, "name": u["display_name"]}


def delete_user(params, user_id):
    user_id = int(user_id)
    if user_id == uid():
        raise ApiError(409, "Das eigene Konto löschst du unter „Mein Konto“")
    return _delete_account(user_id, keep=params.get("keep") == "1")


# --- Kommandozeile ------------------------------------------------------------------

def _save_account(conn, login, password, role, name=""):
    """Konto anlegen oder Passwort, Rolle und Sperre zurücksetzen. Mit @ gilt login als E-Mail-Adresse, sonst als Benutzername.
    Admin ohne E-Mail-Adresse kann nur ein Konto sein; es bekommt keinen eigenen Spieler."""
    login, name = str(login or "").strip().lower(), name.strip()[:60]
    email, username = (valid_email(login), None) if "@" in login else (None, valid_username(login))
    pw_hash = hash_pw(valid_pw(password))
    conn.execute("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE")
    found = conn.execute("SELECT id, email FROM users WHERE email=%s OR username=%s", (email, username)).fetchone()
    if username:
        if found and found["email"]:
            raise ApiError(409, "Dieser Benutzername gehört zu einem Konto, das sich mit seiner E-Mail-Adresse anmeldet")
        other = conn.execute("SELECT username FROM users WHERE email IS NULL AND role='admin' AND username<>%s", (username,)).fetchone()
        if other and role == "admin":
            raise ApiError(409, f"Es gibt schon ein Admin-Konto ohne E-Mail-Adresse, der Benutzername ist „{other['username']}“")
    if found:
        conn.execute("UPDATE users SET pw_hash=%s, role=%s, active=true WHERE id=%s", (pw_hash, role, found["id"]))
        if role == "member":
            _ensure_player(conn, found["id"])
    else:
        _create_account(conn, email, username, name or login.split("@")[0], pw_hash, role, with_player=role != "guest" and not (username and role == "admin"))
    return login


def create_initial_admin(login, password, name=""):
    """Erstes Admin-Konto aus der .env, nur solange es noch gar kein Konto gibt. Liefert den Anmeldenamen oder None."""
    if not login and not password:
        return None
    with db() as conn:
        if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return None
        return _save_account(conn, login, password, "admin", name)


def cli_set_user(login, role, password):
    """Notzugang über die Kommandozeile."""
    if role not in ROLES:
        raise SystemExit("Rolle: admin, member oder guest")
    with db() as conn:
        login = _save_account(conn, login, password, role)
    print(f"Konto {login} ({role}) gespeichert.")
