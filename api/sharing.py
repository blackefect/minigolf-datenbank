"""Ergebnisse teilen: Freigaben an einzelne Personen und Gruppen."""
import secrets

import psycopg

import mail
import settings
from accounts import valid_email
from core import ApiError, current_user, db, hit, hits, limit, opt_int, q, text, uid


def overview(_):
    """Alles für die Seite „Teilen“: eigene Freigaben, erhaltene Freigaben und Gruppen."""
    me, email = uid(), current_user()["email"]
    given = q("""SELECT s.id, s.player_id, p.name AS player, s.email, s.group_id, g.name AS "group", s.can_enter,
                        (s.user_id IS NOT NULL OR s.group_id IS NOT NULL) AS active
                 FROM shares s JOIN players p ON p.id = s.player_id LEFT JOIN groups g ON g.id = s.group_id
                 WHERE s.player_id IN (SELECT my_players(%s)) ORDER BY p.name, s.id""", (me,))
    received = q("""SELECT s.id, p.name AS player, u.display_name AS "from", u.email AS from_email, s.can_enter, s.user_id IS NOT NULL AS active
                    FROM shares s JOIN players p ON p.id = s.player_id JOIN users u ON u.id = s.created_by
                    WHERE s.group_id IS NULL AND (s.user_id = %s OR (s.user_id IS NULL AND s.email = %s)) ORDER BY active, p.name""", (me, email))
    groups = q("""SELECT g.id, g.name, g.owner_id = %s AS is_owner, g.invite_code FROM groups g
                  JOIN group_members m ON m.group_id = g.id AND m.user_id = %s ORDER BY g.name""", (me, me))
    ids = [g["id"] for g in groups]
    members = q("""SELECT m.group_id, m.user_id, u.display_name AS name, m.user_id = %s AS is_me,
                          ARRAY(SELECT p.name FROM shares s JOIN players p ON p.id = s.player_id
                                WHERE s.group_id = m.group_id AND s.created_by = m.user_id ORDER BY p.name) AS players
                   FROM group_members m JOIN users u ON u.id = m.user_id WHERE m.group_id = ANY(%s) ORDER BY u.display_name""", (me, ids))
    for g in groups:
        g["members"] = [m for m in members if m["group_id"] == g["id"]]
    return {"given": given, "received": received, "groups": groups}


# --- Freigaben ------------------------------------------------------------------

def add_share(body):
    pid, gid = opt_int(body.get("player_id"), "Spieler"), opt_int(body.get("group_id"), "Gruppe")
    p = q("SELECT id, name FROM players WHERE id=%s AND id IN (SELECT my_players(%s))", (pid, uid()), one=True)
    if not p:
        raise ApiError(403, "Du kannst nur eigene Ergebnisse teilen")
    can_enter = bool(body.get("can_enter"))
    if gid:
        _member(gid)
        q("INSERT INTO shares(player_id, created_by, group_id, can_enter) VALUES (%s,%s,%s,%s) "
          "ON CONFLICT (player_id, group_id) WHERE group_id IS NOT NULL DO UPDATE SET can_enter = EXCLUDED.can_enter",
          (pid, uid(), gid, can_enter))
        return {"ok": True}
    email = valid_email(body.get("email"))
    if email == current_user()["email"]:
        raise ApiError(400, "Das ist deine eigene E-Mail-Adresse")
    limit(("share", uid()), 20, 3600)
    try:
        q("INSERT INTO shares(player_id, created_by, email, can_enter) VALUES (%s,%s,%s,%s)", (pid, uid(), email, can_enter))
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, f"„{p['name']}“ ist für {email} bereits freigegeben")
    who = current_user()["display_name"]
    _invite(email, f"{who} teilt Minigolf-Ergebnisse mit dir",
            [f"{who} möchte dir die Ergebnisse von {p['name']} zeigen.",
             f"Melde dich mit der Adresse {email} an und nimm die Freigabe unter „Teilen“ an."], ("Freigabe ansehen", _app("#sharing")))
    return {"ok": True}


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
    if not q("UPDATE shares SET user_id=%s WHERE id=%s AND user_id IS NULL AND group_id IS NULL AND email=%s RETURNING id",
             (uid(), int(sid), current_user()["email"]), one=True):
        raise ApiError(404, "Freigabe nicht gefunden")
    return {"ok": True}


def delete_share(_, sid):
    """Zurückziehen (wer teilt) oder ablehnen/beenden (wer sie erhalten hat)."""
    if not q("DELETE FROM shares WHERE id=%s AND (player_id IN (SELECT my_players(%s)) OR user_id=%s "
             "OR (user_id IS NULL AND email=%s)) RETURNING id", (int(sid), uid(), uid(), current_user()["email"]), one=True):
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
    g, email = _member(gid), valid_email(body.get("email"))
    limit(("share", uid()), 20, 3600)
    who = current_user()["display_name"]
    mail.link("join", "")
    _invite(email, f"{who} lädt dich in die Gruppe {g['name']} ein",
            [f"{who} lädt dich ein, der Minigolf-Gruppe {g['name']} beizutreten.",
             "In einer Gruppe siehst du die Ergebnisse der anderen. Deine eigenen sehen sie nur, wenn du sie freigibst."],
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
    """Austreten oder (Gruppenleitung) ein Mitglied entfernen; dessen Freigaben an die Gruppe enden damit."""
    gid, member = int(gid), int(member)
    g = _member(gid) if member == uid() else _owner(gid)
    if member == g["owner_id"]:
        raise ApiError(409, "Wer die Gruppe leitet, kann sie nur löschen")
    with db() as conn:
        conn.execute("DELETE FROM shares WHERE group_id=%s AND (created_by=%s OR player_id IN (SELECT my_players(%s)))", (gid, member, member))
        conn.execute("DELETE FROM group_members WHERE group_id=%s AND user_id=%s", (gid, member))
    return {"ok": True}
