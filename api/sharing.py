"""Ergebnisse teilen: Gruppen (Mitglieder sehen, was dort eingetragen ist, und erfassen füreinander) und Freigaben an einzelne Personen.
Einladungen und Freigaben wirken erst, wenn die eingeladene Person zustimmt."""
import secrets

import psycopg

import mail
import settings
from accounts import login_fields
from core import ApiError, current_user, db, hit, hits, limit, opt_int, q, text, uid
from ocr import norm

CANDIDATES = 8                # so viele Namen zeigt die Suche nach Spielern
CONSENT = ("In einer Gruppe sehen alle Mitglieder die Runden, die dort eingetragen werden, und dürfen füreinander eintragen. "
           "Deine bisherigen und privaten Ergebnisse sieht die Gruppe nicht.")


def _my_logins():
    """E-Mail-Adresse und Benutzername; an beide kann eine Freigabe oder Einladung gerichtet sein."""
    return [x for x in (current_user()["email"], current_user()["username"]) if x]


FOR_ME = "(i.user_id = %s OR i.email = ANY(%s))"        # Einladungen an mich; Parameter: uid(), _my_logins()


def overview(_):
    """Alles für die Seite „Gruppen“: Gruppen mit Mitgliedern, eigene und erhaltene Freigaben."""
    me = uid()
    given = q("""SELECT id, email AS "to", can_enter, user_id IS NOT NULL AS active FROM shares
                 WHERE player_id IN (SELECT my_players(%s)) ORDER BY id""", (me,))
    received = q("""SELECT s.id, u.display_name AS "from", coalesce(u.email, u.username) AS from_login, s.can_enter, s.user_id IS NOT NULL AS active,
                           CASE WHEN s.user_id IS NOT NULL THEN s.player_id END AS player_id
                    FROM shares s JOIN users u ON u.player_id = s.player_id
                    WHERE s.user_id = %s OR (s.user_id IS NULL AND s.email = ANY(%s)) ORDER BY active, u.display_name""", (me, _my_logins()))
    groups = q("""SELECT g.id, g.name, g.owner_id = %s AS is_owner, CASE WHEN g.owner_id = %s THEN g.invite_code END AS invite_code
                  FROM groups g JOIN group_members m ON m.group_id = g.id AND m.user_id = %s ORDER BY g.name""", (me, me, me))
    members = q("""SELECT m.group_id, m.user_id, u.display_name AS name, u.player_id, m.user_id = %s AS is_me, g.owner_id = m.user_id AS is_owner
                   FROM group_members m JOIN users u ON u.id = m.user_id JOIN groups g ON g.id = m.group_id
                   WHERE m.group_id = ANY(%s) ORDER BY u.display_name""", (me, [g["id"] for g in groups]))
    pending = q("""SELECT i.id, i.group_id, coalesce(i.email, u.display_name) AS "to" FROM group_invites i LEFT JOIN users u ON u.id = i.user_id
                   WHERE i.group_id = ANY(%s) ORDER BY i.id""", ([g["id"] for g in groups if g["is_owner"]],))
    for g in groups:
        g["members"] = [m for m in members if m["group_id"] == g["id"]]
        g["invites"] = [i for i in pending if i["group_id"] == g["id"]]
    invited = q(f"""SELECT i.id, g.name, o.display_name AS "from" FROM group_invites i JOIN groups g ON g.id = i.group_id JOIN users o ON o.id = g.owner_id
                    WHERE {FOR_ME} ORDER BY i.id""", (me, _my_logins()))
    return {"given": given, "received": received, "groups": groups, "invited": invited}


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


def _parts(name):
    return norm(name.replace("ß", "ss")).split()


def find_candidates(params, gid):
    """Vorhandene Spieler zum Einladen, gesucht nach Wortanfängen im Namen. Liefert nur Namen; bei gleichen Namen einen Hinweis zur Unterscheidung."""
    g, words = _owner(gid), _parts(str(params.get("q") or "")[:60])
    limit(("candidates", uid()), 300, 600)
    if len("".join(words)) < 2:
        return []
    found = [u for u in q("""SELECT u.id, u.display_name AS name, u.email, u.username FROM users u WHERE u.active AND u.player_id IS NOT NULL
                             AND NOT EXISTS (SELECT 1 FROM group_members m WHERE m.group_id = %s AND m.user_id = u.id)
                             AND NOT EXISTS (SELECT 1 FROM group_invites i WHERE i.group_id = %s AND i.user_id = u.id)
                             ORDER BY u.display_name, u.id""", (g["id"], g["id"]))
             if all(any(part.startswith(w) for part in _parts(u["name"])) for w in words)]
    names = [_parts(u["name"]) for u in found]
    return [{"user_id": u["id"], "name": u["name"], "hint": _hint(u) if names.count(_parts(u["name"])) > 1 else None} for u in found[:CANDIDATES]]


def _hint(u):
    """Zwei Personen gleichen Namens unterscheiden, ohne die E-Mail-Adresse zu verraten."""
    return f"{u['email'][0]}…@{u['email'].split('@')[1]}" if u["email"] else u["username"]


def invite_to_group(body, gid):
    """Einen vorhandenen Spieler (user_id) oder eine E-Mail-Adresse einladen; das kann nur die Gruppenleitung."""
    g, user_id = _owner(gid), opt_int(body.get("user_id"), "Spieler")
    limit(("share", uid()), 30, 3600)
    if user_id:
        u = q("SELECT id, display_name AS name, email FROM users WHERE id=%s AND active AND player_id IS NOT NULL", (user_id,), one=True)
        if not u:
            raise ApiError(404, "Diesen Spieler gibt es nicht mehr")
        to, email, button = u["name"], u["email"], ("Einladung ansehen", _app("#sharing"))
    else:
        to = email = login_fields({"email": body.get("email")})[0]
        button = ("Gruppe beitreten", mail.link("join", g["invite_code"]))
    if q("SELECT 1 FROM group_members m JOIN users u ON u.id = m.user_id WHERE m.group_id=%s AND (u.id=%s OR u.email=%s)",
         (g["id"], user_id, None if user_id else email), one=True):
        raise ApiError(409, f"{to} ist schon in der Gruppe")
    q("INSERT INTO group_invites(group_id, user_id, email) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING", (g["id"], user_id, None if user_id else email))
    if email:
        who = current_user()["display_name"]
        _invite(email, f"{who} lädt dich in die Gruppe {g['name']} ein",
                [f"{who} lädt dich ein, der Minigolf-Gruppe {g['name']} beizutreten.", CONSENT], button)
    return {"ok": True, "to": to}


def _join(conn, gid):
    conn.execute("INSERT INTO group_members(group_id, user_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (gid, uid()))
    conn.execute(f"DELETE FROM group_invites i WHERE i.group_id=%s AND {FOR_ME}", (gid, uid(), _my_logins()))


def accept_invite(_, iid):
    with db() as conn:
        g = conn.execute(f"SELECT g.id, g.name FROM group_invites i JOIN groups g ON g.id = i.group_id WHERE i.id=%s AND {FOR_ME}",
                         (int(iid), uid(), _my_logins())).fetchone()
        if not g:
            raise ApiError(404, "Diese Einladung gibt es nicht mehr")
        _join(conn, g["id"])
    return g


def delete_invite(_, iid):
    """Ablehnen (wer eingeladen ist) oder zurückziehen (Gruppenleitung)."""
    if not q(f"DELETE FROM group_invites i WHERE i.id=%s AND ({FOR_ME} OR i.group_id IN (SELECT id FROM groups WHERE owner_id=%s)) RETURNING i.id",
             (int(iid), uid(), _my_logins(), uid()), one=True):
        raise ApiError(404, "Diese Einladung gibt es nicht mehr")
    return {"ok": True}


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
    with db() as conn:
        _join(conn, g["id"])
    return g


def remove_member(_, gid, member):
    """Austreten oder (Gruppenleitung) ein Mitglied entfernen; damit endet auch der gegenseitige Einblick."""
    gid, member = int(gid), int(member)
    g = _member(gid) if member == uid() else _owner(gid)
    if member == g["owner_id"]:
        raise ApiError(409, "Wer die Gruppe leitet, kann sie nur löschen")
    q("DELETE FROM group_members WHERE group_id=%s AND user_id=%s", (gid, member))
    return {"ok": True}
