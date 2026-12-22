"""Ergebnisse teilen: Gruppen (alle sehen alles und erfassen füreinander) und Freigaben an einzelne Personen."""
import secrets

import psycopg

import mail
import settings
from accounts import login_fields
from core import ApiError, current_user, db, hit, hits, limit, q, text, uid


def _my_logins():
    """E-Mail-Adresse und Benutzername; an beide kann eine Freigabe gerichtet sein."""
    return [x for x in (current_user()["email"], current_user()["username"]) if x]


def overview(_):
    """Alles für die Seite „Gruppen“: Gruppen mit Mitgliedern, eigene und erhaltene Freigaben."""
    me = uid()
    given = q("""SELECT id, email AS "to", can_enter, user_id IS NOT NULL AS active FROM shares
                 WHERE player_id IN (SELECT my_players(%s)) ORDER BY id""", (me,))
    received = q("""SELECT s.id, u.display_name AS "from", coalesce(u.email, u.username) AS from_login, s.can_enter, s.user_id IS NOT NULL AS active
                    FROM shares s JOIN users u ON u.player_id = s.player_id
                    WHERE s.user_id = %s OR (s.user_id IS NULL AND s.email = ANY(%s)) ORDER BY active, u.display_name""", (me, _my_logins()))
    groups = q("""SELECT g.id, g.name, g.owner_id = %s AS is_owner, g.invite_code FROM groups g
                  JOIN group_members m ON m.group_id = g.id AND m.user_id = %s ORDER BY g.name""", (me, me))
    members = q("""SELECT m.group_id, m.user_id, u.display_name AS name, u.player_id, m.user_id = %s AS is_me, g.owner_id = m.user_id AS is_owner
                   FROM group_members m JOIN users u ON u.id = m.user_id JOIN groups g ON g.id = m.group_id
                   WHERE m.group_id = ANY(%s) ORDER BY u.display_name""", (me, [g["id"] for g in groups]))
    for g in groups:
        g["members"] = [m for m in members if m["group_id"] == g["id"]]
    return {"given": given, "received": received, "groups": groups}


# --- Freigaben an einzelne Personen -------------------------------------------------

def add_share(body):
    """Eigene Ergebnisse einer Person zeigen; to ist ihre E-Mail-Adresse oder ihr Benutzername."""
    pid, to = current_user()["player_id"], str(body.get("to") or "").strip()
    if not pid:
        raise ApiError(409, "Mit deinem Konto ist kein Spieler verknüpft")
    if not to:
        raise ApiError(400, "Bitte eine E-Mail-Adresse oder einen Benutzernamen eingeben")
    email, username = login_fields({"email": to} if "@" in to else {"username": to})
    if (email or username) in _my_logins():
        raise ApiError(400, "Das bist du selbst")
    limit(("share", uid()), 20, 3600)
    if username and not q("SELECT 1 FROM users WHERE username=%s", (username,), one=True):
        raise ApiError(404, f"Den Benutzernamen {username} gibt es nicht")
    try:
        q("INSERT INTO shares(player_id, created_by, email, can_enter) VALUES (%s,%s,%s,%s)", (pid, uid(), email or username, bool(body.get("can_enter"))))
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, f"Du teilst deine Ergebnisse bereits mit {email or username}")
    who = current_user()["display_name"]
    if email:
        _invite(email, f"{who} teilt Minigolf-Ergebnisse mit dir",
                [f"{who} möchte dir die eigenen Minigolf-Ergebnisse zeigen.",
                 f"Melde dich mit der Adresse {email} an und nimm die Freigabe unter „Gruppen“ an."], ("Freigabe ansehen", _app("#sharing")))
    return {"ok": True, "to": email or username}


def _app(anchor):
    return (settings.get("public_url") or "") + "/" + anchor


def _invite(email, subject, lines, button):
    """Einladung senden, höchstens vier Nachrichten je Stunde an dieselbe Adresse."""
    if settings.get("public_url") and hits(("mail", email), 3600) < 4:
        hit(("mail", email))
        mail.send(email, subject, lines, button)


def update_share(body, sid):
    if not q("UPDATE shares SET can_enter=%s WHERE id=%s AND player_id IN (SELECT my_players(%s)) RETURNING id",
             (bool(body.get("can_enter")), int(sid), uid()), one=True):
        raise ApiError(404, "Freigabe nicht gefunden")
    return {"ok": True}


def accept_share(_, sid):
    if not q("UPDATE shares SET user_id=%s WHERE id=%s AND user_id IS NULL AND email = ANY(%s) RETURNING id",
             (uid(), int(sid), _my_logins()), one=True):
        raise ApiError(404, "Freigabe nicht gefunden")
    return {"ok": True}


def delete_share(_, sid):
    """Zurückziehen (wer teilt) oder ablehnen/beenden (wer sie erhalten hat)."""
    if not q("DELETE FROM shares WHERE id=%s AND (player_id IN (SELECT my_players(%s)) OR user_id=%s "
             "OR (user_id IS NULL AND email = ANY(%s))) RETURNING id", (int(sid), uid(), uid(), _my_logins()), one=True):
        raise ApiError(404, "Freigabe nicht gefunden")
    return {"ok": True}


# --- Gruppen ----------------------------------------------------------------------

def _code():
    return secrets.token_urlsafe(12)


def _member(gid):
    g = q("SELECT g.* FROM groups g JOIN group_members m ON m.group_id = g.id AND m.user_id=%s WHERE g.id=%s", (uid(), int(gid)), one=True)
    if not g:
        raise ApiError(404, "Gruppe nicht gefunden")
    return g


def _owner(gid):
    g = _member(gid)
    if g["owner_id"] != uid():
        raise ApiError(403, "Das kann nur, wer die Gruppe leitet")
    return g


def add_group(body):
    name = text(body, "name", 60, "Der Gruppenname")
    limit(("group", uid()), 20, 3600)
    with db() as conn:
        g = conn.execute("INSERT INTO groups(name, owner_id, invite_code) VALUES (%s,%s,%s) RETURNING id, name", (name, uid(), _code())).fetchone()
        conn.execute("INSERT INTO group_members(group_id, user_id) VALUES (%s,%s)", (g["id"], uid()))
    return g


def update_group(body, gid):
    _owner(gid)
    return q("UPDATE groups SET name=%s WHERE id=%s RETURNING id, name", (text(body, "name", 60, "Der Gruppenname"), int(gid)), one=True)


def delete_group(_, gid):
    q("DELETE FROM groups WHERE id=%s", (_owner(gid)["id"],))
    return {"deleted": int(gid)}


def renew_code(_, gid):
    """Neuer Einladungslink; der bisherige verliert seine Gültigkeit."""
    return q("UPDATE groups SET invite_code=%s WHERE id=%s RETURNING invite_code", (_code(), _owner(gid)["id"]), one=True)


def invite_to_group(body, gid):
    g, email = _member(gid), login_fields({"email": body.get("email")})[0]
    limit(("share", uid()), 20, 3600)
    who = current_user()["display_name"]
    mail.link("join", "")
    _invite(email, f"{who} lädt dich in die Gruppe {g['name']} ein",
            [f"{who} lädt dich ein, der Minigolf-Gruppe {g['name']} beizutreten.",
             "In einer Gruppe sehen alle Mitglieder die Ergebnisse der anderen und dürfen füreinander Runden eintragen."],
            ("Gruppe beitreten", mail.link("join", g["invite_code"])))
    return {"ok": True, "email": email}


def _by_code(params):
    limit(("join", uid()), 30, 600)
    g = q("SELECT id, name FROM groups WHERE invite_code=%s", (str(params.get("code") or ""),), one=True)
    if not g:
        raise ApiError(404, "Dieser Einladungslink ist nicht mehr gültig")
    return g


def preview_group(params):
    return _by_code(params)


def join_group(body):
    g = _by_code(body)
    q("INSERT INTO group_members(group_id, user_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (g["id"], uid()))
    return g


def remove_member(_, gid, member):
    """Austreten oder (Gruppenleitung) ein Mitglied entfernen; damit endet auch der gegenseitige Einblick."""
    gid, member = int(gid), int(member)
    g = _member(gid) if member == uid() else _owner(gid)
    if member == g["owner_id"]:
        raise ApiError(409, "Wer die Gruppe leitet, kann sie nur löschen")
    q("DELETE FROM group_members WHERE group_id=%s AND user_id=%s", (gid, member))
    return {"ok": True}
