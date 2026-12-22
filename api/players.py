"""Spieler: eigene, selbst verwaltete und freigegebene."""
import psycopg

from core import ApiError, db, q, text, uid

NAME_TAKEN = "Du hast bereits einen Spieler mit dem Namen „{}“"


def list_players(_):
    """Alle Spieler, von denen ich Ergebnisse sehen darf. access: own, managed, shared oder recorded
    (nur Runden, die ich selbst für diesen Spieler erfasst habe)."""
    return q("""
        WITH mine AS (SELECT my_players(%(u)s) AS id), vis AS (SELECT visible_players(%(u)s) AS id),
             r AS (SELECT player_id, count(*) AS n FROM rounds
                   WHERE created_by = %(u)s OR player_id IN (SELECT id FROM vis) GROUP BY player_id)
        SELECT p.id, p.name, coalesce(r.n, 0) AS rounds,
               (SELECT count(*) FROM tournament_players tp WHERE tp.player_id = p.id) AS tournaments,
               a.display_name AS account,
               CASE WHEN a.id = %(u)s THEN 'own' WHEN p.id IN (SELECT id FROM mine) THEN 'managed'
                    WHEN p.id IN (SELECT id FROM vis) THEN 'shared' ELSE 'recorded' END AS access,
               p.id IN (SELECT id FROM mine) AS can_edit,
               p.id IN (SELECT enterable_players(%(u)s)) AS can_enter,
               coalesce(a.display_name, o.display_name) AS owner
        FROM players p LEFT JOIN r ON r.player_id = p.id
             LEFT JOIN users a ON a.player_id = p.id LEFT JOIN users o ON o.id = p.owner_id
        WHERE p.id IN (SELECT id FROM vis) OR r.n > 0
        ORDER BY p.name, p.id""", {"u": uid()})


def add_player(body):
    """Spieler ohne eigenes Konto anlegen; vorhandener eigener Spieler gleichen Namens wird wiederverwendet."""
    with db() as conn:
        return find_or_add(conn, text(body, "name", 60, "Der Name"))


def find_or_add(conn, name):
    return conn.execute("INSERT INTO players(name, owner_id) VALUES (%s,%s) "
                        "ON CONFLICT (owner_id, name) DO UPDATE SET name = EXCLUDED.name RETURNING id, name", (name, uid())).fetchone()


def update_player(body, pid):
    name = text(body, "name", 60, "Der Name")
    try:
        p = q("UPDATE players SET name=%s WHERE id=%s AND id IN (SELECT my_players(%s)) RETURNING id, name", (name, int(pid), uid()), one=True)
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, NAME_TAKEN.format(name))
    if not p:
        raise ApiError(404, "Spieler nicht gefunden")
    return p


def delete_player(params, pid):
    """Selbst verwalteten Spieler löschen; hat er Runden, nur mit force=1 (Runden und Teilnahmen gehen mit)."""
    with db() as conn:
        p = conn.execute("""SELECT p.id, p.name, (SELECT count(*) FROM rounds r WHERE r.player_id = p.id) AS rounds,
                                   EXISTS (SELECT 1 FROM users u WHERE u.player_id = p.id) AS linked
                            FROM players p WHERE id=%s AND id IN (SELECT my_players(%s))""", (int(pid), uid())).fetchone()
        if not p:
            raise ApiError(404, "Spieler nicht gefunden")
        if p["linked"]:
            raise ApiError(409, "Das bist du selbst. Dein eigener Spieler wird nur zusammen mit deinem Konto gelöscht.")
        if p["rounds"] and params.get("force") != "1":
            raise ApiError(409, f"Für „{p['name']}“ sind {p['rounds']} Runde(n) gespeichert. Löschen nur mit ausdrücklicher Bestätigung.")
        conn.execute("DELETE FROM players WHERE id=%s", (p["id"],))
    return {"deleted": p["id"], "name": p["name"], "rounds": p["rounds"]}
