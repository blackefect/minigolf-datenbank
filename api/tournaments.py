"""Turniere: Teilnehmer, Rangliste, Verwaltung."""
from datetime import date

import psycopg

from core import ApiError, db, q, text, uid
from rounds import TOUR_VISIBLE, check_enterable, me, name_groups, own_group

TOURNAMENT_SQL = """
    SELECT t.id, t.name, t.played_on, t.end_on, t.course_id, c.name AS course, c.location, c.holes, t.round_count, t.note, t.group_id,
           ARRAY(SELECT tp.player_id FROM tournament_players tp JOIN players p ON p.id = tp.player_id
                 WHERE tp.tournament_id = t.id ORDER BY p.name) AS player_ids,
           (SELECT json_object_agg(tp.player_id, tp.round_count) FROM tournament_players tp
             WHERE tp.tournament_id = t.id AND tp.round_count IS NOT NULL) AS player_rounds,
           (SELECT json_object_agg(p.id, p.name) FROM tournament_players tp JOIN players p ON p.id = tp.player_id
             WHERE tp.tournament_id = t.id) AS names,
           ARRAY(SELECT tp.player_id FROM tournament_players tp WHERE tp.tournament_id = t.id
                 AND tp.player_id IN (SELECT enterable_players(%s, t.group_id))) AS enter_ids,
           t.created_by = %s AS can_edit
    FROM tournaments t JOIN courses c ON c.id = t.course_id"""


def visible(gid, conn=None):
    """Spieler, deren Ergebnisse ich in einem Turnier der Gruppe gid (oder ohne Gruppe) sehen darf."""
    sql = "SELECT visible_players(%s) AS id UNION SELECT player_id FROM group_players(%s) WHERE group_id = %s"
    return {r["id"] for r in (conn.execute if conn else q)(sql, (uid(), uid(), gid))}


def _tournaments(cond="", args=()):
    """Turniere, an denen ich beteiligt bin, samt Rangliste. Gemeinsam teilzunehmen gibt keinen Einblick: Außerhalb
    einer gemeinsamen Gruppe bleibt von anderen Teilnehmern nur ihre Anzahl (hidden). Plätze gelten im ganzen Teilnehmerfeld."""
    ts = q(f"{TOURNAMENT_SQL} WHERE {TOUR_VISIBLE}{cond} ORDER BY t.played_on DESC, t.id DESC", (*me(TOURNAMENT_SQL, TOUR_VISIBLE), *args))
    rows = q("""SELECT id, tournament_id, player_id, tournament_round AS round, total, aces, strokes, played_on, holes
                FROM round_totals WHERE tournament_id = ANY(%s) ORDER BY tournament_round""", ([t["id"] for t in ts],))
    seen = {gid: visible(gid) for gid in {t["group_id"] for t in ts}}
    for t in ts:
        vis = seen[t["group_id"]]
        mine = [r for r in rows if r["tournament_id"] == t["id"]]
        table, everyone = standings(t, mine), len(t["player_ids"])
        shown = [r for r in mine if r["player_id"] in vis]
        t["standings"] = [x for x in table if x["player_id"] in vis]
        t["ranked"] = sum(x["played"] > 0 for x in table)
        t["player_ids"] = [p for p in t["player_ids"] if p in vis]
        t["hidden"] = everyone - len(t["player_ids"])
        t["names"], t["player_rounds"] = ({k: v for k, v in (t[f] or {}).items() if int(k) in vis} for f in ("names", "player_rounds"))
        t["entered"], t["required"] = len(shown), sum(x["required"] for x in t["standings"])
        t["done"] = [f"{r['player_id']}:{r['round']}" for r in shown]
        t["round_dates"] = {}
        for r in shown:
            t["round_dates"][r["round"]] = min(r["played_on"], t["round_dates"].get(r["round"], r["played_on"]))
    return name_groups(ts)


def list_tournaments(_):
    ts = _tournaments()
    for t in ts:                       # Liste: nur Führung und Endstände, keine Einzelrunden
        st = t.pop("standings")
        lead = [x for x in st if x["place"] == 1]
        t["leader"] = ", ".join(x["player"] for x in lead) or None
        t["leader_total"] = lead[0]["total"] if lead else None
        t["results"] = [{k: x[k] for k in ("player_id", "place", "played", "total")} for x in st if x["played"]]
    return ts


def get_tournament(_, tid):
    ts = _tournaments(" AND t.id = %s", (int(tid),))
    if not ts:
        raise ApiError(404, "Turnier nicht gefunden")
    return ts[0]


def standings(t, rows):
    table = []
    for pid in t["player_ids"]:
        mine = [r for r in rows if r["player_id"] == pid]
        table.append({"player_id": pid, "player": (t["names"] or {}).get(str(pid)),
                      "rounds": {str(r["round"]): {"id": r["id"], "total": r["total"], "aces": r["aces"], "strokes": r["strokes"],
                                                  "played_on": r["played_on"]}
                                 for r in mine},
                      "required": (t.get("player_rounds") or {}).get(str(pid)) or t["round_count"],
                      "played": len(mine), "total": sum(r["total"] for r in mine), "aces": sum(r["aces"] for r in mine)})
    # Rangfolge: mehr gespielte Runden vor weniger, dann weniger Schläge, dann mehr Asse
    table.sort(key=lambda x: (-x["played"], x["total"], -x["aces"], x["player"] or ""))
    place, prev = 0, None
    for i, x in enumerate(table):
        key = (x["played"], x["total"], x["aces"])
        if key != prev:
            place, prev = i + 1, key
        x["place"] = place if x["played"] else None
    return table


def tournament_fields(body):
    name = text(body, "name", 80, "Der Turniername")
    try:
        course_id, round_count = int(body.get("course_id")), int(body.get("round_count") or 1)
        player_ids = sorted({int(p) for p in body.get("player_ids") or []})
        played_on = date.fromisoformat(body.get("played_on") or date.today().isoformat())
        end_on = date.fromisoformat(body["end_on"]) if body.get("end_on") else None
    except (TypeError, ValueError):
        raise ApiError(400, "Anlage, Datum, Rundenzahl oder Teilnehmer ungültig")
    if end_on is not None and end_on < played_on:
        raise ApiError(400, "Das Enddatum liegt vor dem Startdatum")
    if end_on == played_on:
        end_on = None
    if not 1 <= round_count <= 10:
        raise ApiError(400, "Die Rundenzahl muss zwischen 1 und 10 liegen")
    if not player_ids:
        raise ApiError(400, "Bitte mindestens einen Teilnehmer auswählen")
    # abweichende Rundenzahl je Teilnehmer ({player_id: n}); fehlt sie oder ist sie gleich, gilt die des Turniers
    try:
        pr = {int(k): int(v) for k, v in (body.get("player_rounds") or {}).items() if v not in (None, "")}
    except (TypeError, ValueError, AttributeError):
        raise ApiError(400, "Rundenzahl je Teilnehmer ungültig")
    if any(not 1 <= v <= round_count for v in pr.values()):
        raise ApiError(400, f"Die Rundenzahl je Teilnehmer muss zwischen 1 und {round_count} liegen")
    player_ids = {pid: (pr[pid] if pr.get(pid, round_count) != round_count else None) for pid in player_ids}
    note = (body.get("note") or "").strip()[:500] or None
    return name, played_on, end_on, course_id, round_count, player_ids, note


def set_tournament_players(conn, tid, players):
    """players: {player_id: abweichende Rundenzahl oder None}"""
    conn.execute("DELETE FROM tournament_players WHERE tournament_id=%s", (tid,))
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO tournament_players(tournament_id, player_id, round_count) VALUES (%s,%s,%s)",
                        [(tid, p, n) for p, n in players.items()])


def player_round_limit(conn, t, player_id):
    r = conn.execute("SELECT round_count FROM tournament_players WHERE tournament_id=%s AND player_id=%s",
                     (t["id"], player_id)).fetchone()
    return (r and r["round_count"]) or t["round_count"]


def fk_errors(fn):
    try:
        return fn()
    except psycopg.errors.ForeignKeyViolation:
        raise ApiError(400, "Anlage oder Spieler nicht gefunden")


def add_tournament(body):
    name, played_on, end_on, course_id, round_count, player_ids, note = tournament_fields(body)

    def run():
        with db() as conn:
            gid = own_group(conn, body.get("group_id"))
            check_enterable(conn, player_ids, gid)
            tid = conn.execute("INSERT INTO tournaments(name, played_on, end_on, course_id, round_count, note, group_id, created_by) "
                               "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                               (name, played_on, end_on, course_id, round_count, note, gid, uid())).fetchone()["id"]
            set_tournament_players(conn, tid, player_ids)
        return {"id": tid, "name": name}
    return fk_errors(run)


def update_tournament(body, tid):
    """Turnier ändern. Die Gruppe steht seit dem Anlegen fest, damit frühere Ergebnisse nicht nachträglich sichtbar werden."""
    tid = int(tid)
    name, played_on, end_on, course_id, round_count, player_ids, note = tournament_fields(body)

    def run():
        with db() as conn:
            old = conn.execute("SELECT * FROM tournaments WHERE id=%s AND created_by=%s FOR UPDATE", (tid, uid())).fetchone()
            if not old:
                raise ApiError(404, "Turnier nicht gefunden oder nicht von dir")
            before = {r["player_id"]: r["round_count"] for r in conn.execute(
                "SELECT player_id, round_count FROM tournament_players WHERE tournament_id=%s", (tid,))}
            check_enterable(conn, set(player_ids) - set(before), old["group_id"])
            vis = visible(old["group_id"], conn)                        # Teilnehmer, die ich nicht (mehr) sehen darf, bleiben unverändert dabei
            player_ids.update({p: n if n and n < round_count else None for p, n in before.items() if p not in vis})
            used = conn.execute("SELECT player_id, tournament_round, played_on FROM rounds WHERE tournament_id=%s", (tid,)).fetchall()
            if used and course_id != old["course_id"]:
                raise ApiError(409, "Die Anlage kann nicht geändert werden, da bereits Ergebnisse erfasst sind")
            if used and round_count < max(r["tournament_round"] for r in used):
                raise ApiError(409, "Es sind bereits Ergebnisse für spätere Runden erfasst")
            if {r["player_id"] for r in used} - set(player_ids):
                raise ApiError(409, "Teilnehmer mit erfassten Ergebnissen können nicht entfernt werden")
            over = sorted({r["player_id"] for r in used
                           if r["tournament_round"] > (player_ids[r["player_id"]] or round_count)})
            if over:
                names = [x["name"] for x in conn.execute("SELECT name FROM players WHERE id = ANY(%s) ORDER BY name", (sorted(vis & set(over)),))]
                raise ApiError(409, f"Für {', '.join(names) or 'andere Teilnehmer'} sind bereits mehr Runden erfasst als die neue Rundenzahl")
            if not old["end_on"] and not end_on:
                # eintägig bleibt eintägig: erfasste Runden ziehen mit dem Datum um
                conn.execute("UPDATE rounds SET played_on=%s WHERE tournament_id=%s", (played_on, tid))
            elif any(not played_on <= r["played_on"] <= (end_on or played_on) for r in used):
                days = ", ".join(f"{d:%d.%m.%Y}" for d in sorted({r["played_on"] for r in used if r["player_id"] in vis}))
                raise ApiError(409, "Es sind bereits Runden außerhalb des neuen Zeitraums erfasst" + (f" (gespielt {days})" if days else ""))
            conn.execute("UPDATE tournaments SET name=%s, played_on=%s, end_on=%s, course_id=%s, round_count=%s, note=%s WHERE id=%s",
                         (name, played_on, end_on, course_id, round_count, note, tid))
            set_tournament_players(conn, tid, player_ids)
        return {"id": tid, "name": name}
    return fk_errors(run)


def delete_tournament(_, tid):
    """Turnier löschen; erfasste Runden bleiben als Turnierrunden ohne Turnierzuordnung erhalten."""
    with db() as conn:
        t = conn.execute("SELECT id, name FROM tournaments WHERE id=%s AND created_by=%s FOR UPDATE", (int(tid), uid())).fetchone()
        if not t:
            raise ApiError(404, "Turnier nicht gefunden oder nicht von dir")
        conn.execute("UPDATE rounds SET tournament_id=NULL, tournament_round=NULL WHERE tournament_id=%s", (t["id"],))
        conn.execute("DELETE FROM tournaments WHERE id=%s", (t["id"],))
    return t
