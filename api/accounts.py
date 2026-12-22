"""Anmeldung per E-Mail, Registrierung, Passwort-Links und Benutzerverwaltung."""
import hashlib
import hmac
import re
import secrets
import time

import psycopg

import mail
import settings
from core import ApiError, current_user, db, hit, hits, limit, opt_int, q, request, sha, text, uid

ROLES = {"guest": 0, "member": 1, "admin": 2}
ROLE_NAMES = {"admin": "Admin", "member": "Mitglied", "guest": "Gast"}
REGISTER_HOURS, PASSWORD_HOURS, INVITE_HOURS, EMAIL_HOURS = 48, 2, 24 * 7, 24
WINDOW = 600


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
    """Registrierung vormerken. Die Antwort ist immer gleich, damit sie nicht verrät, ob es ein Konto gibt."""
    if not settings.get("registration_enabled"):
        raise ApiError(403, "Die Registrierung ist derzeit nicht freigeschaltet")
    limit(("register", request.ip), 5, 3600)
    email, name = valid_email(body.get("email")), text(body, "name", 60, "Der Name")
    pw_hash, token = hash_pw(valid_pw(body.get("password"))), secrets.token_urlsafe(32)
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


def _create_account(conn, email, name, pw_hash, role="member", with_player=True):
    try:
        user_id = conn.execute("INSERT INTO users(email, display_name, pw_hash, role) VALUES (%s,%s,%s,%s) RETURNING id",
                               (email, name, pw_hash, role)).fetchone()["id"]
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, "Für diese E-Mail-Adresse gibt es bereits ein Konto")
    conn.execute("DELETE FROM registrations WHERE email=%s", (email,))
    if with_player:
        pid = conn.execute("INSERT INTO players(name, owner_id) VALUES (%s,%s) RETURNING id", (name, user_id)).fetchone()["id"]
        conn.execute("UPDATE users SET player_id=%s WHERE id=%s", (pid, user_id))
    return user_id


def confirm_registration(body):
    """Konto anlegen. Das Passwort wird mit abgefragt: Wer eine fremde Adresse registriert,
    kann so nicht darauf hoffen, dass deren Besitzer das Konto für ihn freischaltet."""
    limit(("confirm", request.ip), 20, WINDOW)
    r = q("SELECT * FROM registrations WHERE token_hash=%s AND expires > now()", (sha(str(body.get("token") or "")),), one=True)
    if not r:
        raise ApiError(400, "Der Link ist abgelaufen oder wurde schon verwendet. Bitte erneut registrieren.")
    if not check_pw(body.get("password"), r["pw_hash"]):
        raise ApiError(400, "Das Passwort stimmt nicht mit dem aus der Registrierung überein")
    with db() as conn:
        user_id = _create_account(conn, r["email"], r["name"], r["pw_hash"])
    return open_session(user_id)


def list_registrations(_):
    return q("SELECT id, email, name, created, expires FROM registrations WHERE expires > now() ORDER BY created DESC")


def approve_registration(_, rid):
    """Registrierung ohne E-Mail-Bestätigung freigeben (z. B. solange nur der Testserver aktiv ist)."""
    r = q("SELECT * FROM registrations WHERE id=%s", (int(rid),), one=True)
    if not r:
        raise ApiError(404, "Registrierung nicht gefunden")
    with db() as conn:
        _create_account(conn, r["email"], r["name"], r["pw_hash"])
    return {"email": r["email"]}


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


def update_me(body):
    q("UPDATE users SET display_name=%s WHERE id=%s", (text(body, "name", 60, "Der Name"), uid()))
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
    result = _delete_account(uid(), keep_for=None)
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
    """Spieler an ein Konto übergeben. Hat das Konto schon einen eigenen Spieler gleichen Namens
    (bei der Registrierung angelegt), werden dessen Ergebnisse zusammengeführt."""
    u = conn.execute("SELECT player_id FROM users WHERE id=%s FOR UPDATE", (user_id,)).fetchone()
    if pid == u["player_id"]:
        return
    if pid is None:
        conn.execute("UPDATE users SET player_id=NULL WHERE id=%s", (user_id,))
        return
    p = conn.execute("SELECT id, name FROM players WHERE id=%s AND id IN (SELECT my_players(%s) UNION SELECT my_players(%s))",
                     (pid, uid(), user_id)).fetchone()
    if not p:
        raise ApiError(400, "Dieser Spieler gehört bereits zu einem anderen Konto")
    if conn.execute("SELECT 1 FROM users WHERE player_id=%s AND id<>%s", (pid, user_id)).fetchone():
        raise ApiError(409, "Dieser Spieler ist bereits mit einem anderen Konto verknüpft")
    old = conn.execute("SELECT id FROM players WHERE owner_id=%s AND name=%s AND id<>%s", (user_id, p["name"], pid)).fetchone()
    try:
        if old:
            conn.execute("UPDATE rounds SET player_id=%s WHERE player_id=%s", (pid, old["id"]))
            conn.execute("INSERT INTO tournament_players(tournament_id, player_id, round_count) "
                         "SELECT tournament_id, %s, round_count FROM tournament_players WHERE player_id=%s ON CONFLICT DO NOTHING",
                         (pid, old["id"]))
            conn.execute("DELETE FROM players WHERE id=%s", (old["id"],))
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, f"„{p['name']}“ hat in beiden Konten Ergebnisse für dieselbe Turnierrunde. Bitte zuerst eine davon löschen.")
    conn.execute("DELETE FROM shares WHERE player_id=%s AND created_by<>%s", (pid, user_id))
    conn.execute("UPDATE players SET owner_id=%s WHERE id=%s", (user_id, pid))
    conn.execute("UPDATE users SET player_id=%s WHERE id=%s", (pid, user_id))


def add_user(body):
    """Konto anlegen und per E-Mail einladen; das Passwort setzt die Person selbst."""
    email, name, role = valid_email(body.get("email")), text(body, "name", 60, "Der Name"), _role(body)
    pid = opt_int(body.get("player_id"), "Spieler")
    mail.link("password", "")                          # früh prüfen, ob Links möglich sind
    with db() as conn:
        user_id = _create_account(conn, email, name, hash_pw(secrets.token_urlsafe(32)), role, with_player=not pid and role != "guest")
        if pid:
            _link_player(conn, user_id, pid)
        url = mail.link("password", _new_token(conn, user_id, "password", INVITE_HOURS))
    title = settings.get("title")
    error = mail.send_now(email, f"Einladung zu {title}",
                          [f"Hallo {name}, für dich wurde ein Konto bei {title} angelegt. Lege jetzt dein Passwort fest.",
                           "Der Link gilt sieben Tage."], ("Passwort festlegen", url))
    return {"id": user_id, "name": name, "mail_error": error}


def _admins_left(conn, exclude_id):
    return conn.execute("SELECT count(*) AS n FROM users WHERE role='admin' AND active AND id<>%s", (exclude_id,)).fetchone()["n"]


def update_user(body, user_id):
    user_id, sets = int(user_id), {}
    if "role" in body:
        sets["role"] = _role(body)
    if "name" in body:
        sets["display_name"] = text(body, "name", 60, "Der Name")
    if body.get("email"):
        sets["email"] = valid_email(body["email"])
    if "active" in body:
        sets["active"] = bool(body["active"])
        if user_id == uid() and not sets["active"]:
            raise ApiError(409, "Das eigene Konto kann nicht gesperrt werden")
    try:
        with db() as conn:
            old = conn.execute("SELECT email, role FROM users WHERE id=%s FOR UPDATE", (user_id,)).fetchone()
            if not old:
                raise ApiError(404, "Benutzer nicht gefunden")
            if old["role"] == "admin" and sets.get("role", "admin") != "admin" and not (old["email"] or "email" in sets):
                raise ApiError(409, "Ohne E-Mail-Adresse bleibt das Konto Admin. Hinterlege zuerst eine Adresse")
            if (sets.get("role", "admin") != "admin" or not sets.get("active", True)) and not _admins_left(conn, user_id):
                raise ApiError(409, "Es muss mindestens ein Admin bestehen bleiben")
            if sets:
                conn.execute(f"UPDATE users SET {', '.join(f'{k}=%s' for k in sets)} WHERE id=%s", (*sets.values(), user_id))
            if "player_id" in body:
                _link_player(conn, user_id, opt_int(body["player_id"], "Spieler"))
            if sets.get("active") is False:
                conn.execute("DELETE FROM sessions WHERE user_id=%s", (user_id,))
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, "Für diese E-Mail-Adresse gibt es bereits ein Konto")
    return {"id": user_id}


def _delete_account(user_id, keep_for):
    """Konto löschen. keep_for: Konto, das Spieler und Ergebnisse übernimmt; None löscht sie mit."""
    with db() as conn:
        u = conn.execute("SELECT id, display_name, role, player_id FROM users WHERE id=%s FOR UPDATE", (user_id,)).fetchone()
        if not u:
            raise ApiError(404, "Benutzer nicht gefunden")
        if u["role"] == "admin" and not _admins_left(conn, user_id):
            raise ApiError(409, "Es muss mindestens ein Admin bestehen bleiben")
        # Gruppen an das dienstälteste Mitglied weitergeben
        conn.execute("""UPDATE groups g SET owner_id = m.user_id
                        FROM (SELECT DISTINCT ON (group_id) group_id, user_id FROM group_members WHERE user_id<>%s ORDER BY group_id, joined) m
                        WHERE g.owner_id=%s AND m.group_id = g.id""", (user_id, user_id))
        if keep_for:
            for p in conn.execute("SELECT id, name FROM players WHERE owner_id=%s OR id=%s", (user_id, u["player_id"])).fetchall():
                name, n = p["name"], 2
                while conn.execute("SELECT 1 FROM players WHERE owner_id=%s AND name=%s", (keep_for, name)).fetchone():
                    name, n = f"{p['name']} ({n})", n + 1
                conn.execute("UPDATE players SET owner_id=%s, name=%s WHERE id=%s", (keep_for, name, p["id"]))
            for table in ("rounds", "tournaments"):
                conn.execute(f"UPDATE {table} SET created_by=%s WHERE created_by=%s", (keep_for, user_id))
        else:
            conn.execute("DELETE FROM players p WHERE p.id=%s OR (p.owner_id=%s AND NOT EXISTS "
                         "(SELECT 1 FROM users x WHERE x.player_id = p.id AND x.id<>%s))", (u["player_id"], user_id, user_id))
            conn.execute("DELETE FROM tournaments t WHERE t.created_by=%s AND NOT EXISTS "
                         "(SELECT 1 FROM tournament_players tp WHERE tp.tournament_id = t.id)", (user_id,))
        conn.execute("DELETE FROM users WHERE id=%s", (user_id,))
    return {"deleted": user_id, "name": u["display_name"]}


def delete_user(params, user_id):
    user_id = int(user_id)
    if user_id == uid():
        raise ApiError(409, "Das eigene Konto löschst du unter „Mein Konto“")
    return _delete_account(user_id, keep_for=uid() if params.get("keep") == "1" else None)


# --- Kommandozeile ------------------------------------------------------------------

def _save_account(conn, login, password, role, name=""):
    """Konto anlegen oder Passwort, Rolle und Sperre zurücksetzen. Mit @ gilt login als E-Mail-Adresse, sonst als
    Benutzername: So gibt es höchstens ein Konto, immer Admin und ohne eigenen Spieler."""
    login, name = str(login or "").strip().lower(), name.strip()[:60]
    if "@" in login:
        email, pw_hash = valid_email(login), hash_pw(valid_pw(password))
        if not conn.execute("UPDATE users SET pw_hash=%s, role=%s, active=true WHERE email=%s RETURNING id", (pw_hash, role, email)).fetchone():
            _create_account(conn, email, name or email.split("@")[0], pw_hash, role)
        return login
    if not re.fullmatch(r"[a-z0-9._-]{2,32}", login):
        raise ApiError(400, "Benutzername: 2 bis 32 Zeichen, nur Buchstaben a bis z, Ziffern, Punkt, Binde- und Unterstrich")
    if role != "admin":
        raise ApiError(400, "Nur ein Admin kann ein Konto ohne E-Mail-Adresse haben")
    pw_hash = hash_pw(valid_pw(password))
    conn.execute("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE")
    found = conn.execute("SELECT id, username, email FROM users WHERE email IS NULL OR username=%s ORDER BY username<>%s", (login, login)).fetchone()
    if not found:
        conn.execute("INSERT INTO users(username, display_name, pw_hash, role) VALUES (%s,%s,%s,'admin')", (login, name or login, pw_hash))
    elif found["username"] != login:
        raise ApiError(409, f"Es gibt schon ein Konto ohne E-Mail-Adresse, der Benutzername ist „{found['username']}“")
    elif found["email"]:
        raise ApiError(409, "Dieser Benutzername gehört zu einem Konto, das sich mit seiner E-Mail-Adresse anmeldet")
    else:
        conn.execute("UPDATE users SET pw_hash=%s, role='admin', active=true WHERE id=%s", (pw_hash, found["id"]))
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
