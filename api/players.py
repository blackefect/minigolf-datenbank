"""Spieler: der eigene, die der Gruppenmitglieder und freigegebene. Einen Spieler gibt es nur zusammen mit einem Konto."""
from core import ApiError, db, q, uid

NO_ACCOUNT = "NOT EXISTS (SELECT 1 FROM users u WHERE u.player_id = p.id)"


def list_players(_):
    """Spieler, die mir begegnen: ich, persönliche Freigaben (access own/shared, alle Runden sichtbar) und Mitglieder meiner Gruppen (group).
    can_enter: privat für sie erfassen; in den Gruppen group_ids darf ich das immer."""
    return q("""
        SELECT p.id, p.name,
               CASE WHEN p.id IN (SELECT my_players(%(u)s)) THEN 'own' WHEN p.id IN (SELECT visible_players(%(u)s)) THEN 'shared' ELSE 'group' END AS access,
               ARRAY(SELECT gp.group_id FROM group_players(%(u)s) gp WHERE gp.player_id = p.id ORDER BY 1) AS group_ids,
               p.id IN (SELECT enterable_players(%(u)s, NULL)) AS can_enter
        FROM players p WHERE p.id IN (SELECT visible_players(%(u)s) UNION SELECT player_id FROM group_players(%(u)s))
        ORDER BY p.name, p.id""", {"u": uid()})


# --- Spieler ohne Konto (Admin) ---------------------------------------------------

def list_unlinked(_):
    return q(f"""SELECT p.id, p.name, (SELECT count(*) FROM rounds r WHERE r.player_id = p.id) AS rounds,
                        (SELECT count(*) FROM tournament_players tp WHERE tp.player_id = p.id) AS tournaments
                 FROM players p WHERE {NO_ACCOUNT} ORDER BY p.name, p.id""")


def delete_unlinked(params, pid):
    """Spieler ohne Konto löschen; hat er Runden, nur mit force=1 (Runden und Teilnahmen gehen mit)."""
    with db() as conn:
        p = conn.execute(f"SELECT p.id, p.name, (SELECT count(*) FROM rounds r WHERE r.player_id = p.id) AS rounds "
                         f"FROM players p WHERE p.id=%s AND {NO_ACCOUNT}", (int(pid),)).fetchone()
        if not p:
            raise ApiError(404, "Spieler nicht gefunden oder mit einem Konto verknüpft")
        if p["rounds"] and params.get("force") != "1":
            raise ApiError(409, f"Für „{p['name']}“ sind {p['rounds']} Runde(n) gespeichert. Löschen nur mit ausdrücklicher Bestätigung.")
        conn.execute("DELETE FROM players WHERE id=%s", (p["id"],))
    return {"deleted": p["id"], "name": p["name"], "rounds": p["rounds"]}
