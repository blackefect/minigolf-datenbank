"""Runden: Liste, Einzelansicht, Erfassen, Ändern."""
from datetime import date

import psycopg

from core import ApiError, db, opt_int, q, uid

KINDS = ("training", "turnier")
MIN_STROKES, MAX_STROKES = 1, 7

# Bedingungen für Runden und die Views round_totals/hole_results; die Parameter dazu liefert me()
# VISIBLE: eigene und freigegebene Runden, von Gruppenmitgliedern nur die in dieser Gruppe eingetragenen
IN_GROUP = "(group_id, player_id) IN (SELECT group_id, player_id FROM group_players(%s))"
VISIBLE = f"(player_id IN (SELECT visible_players(%s)) OR {IN_GROUP})"
# EDITABLE: eigene Runden und solche, die ich für jemanden erfasst habe, für den ich noch erfassen darf
EDITABLE = "(player_id IN (SELECT my_players(%s)) OR (created_by = %s AND player_id IN (SELECT enterable_players(%s, group_id)))) IS TRUE"
# TOUR_VISIBLE: Turniere sieht, wer sie angelegt hat, selbst teilnimmt oder in der Gruppe ist; für die Runden darin gilt trotzdem VISIBLE
TOUR_VISIBLE = ("(t.created_by = %s OR t.group_id IN (SELECT my_groups(%s)) OR EXISTS (SELECT 1 FROM tournament_players vp "
                "WHERE vp.tournament_id = t.id AND vp.player_id IN (SELECT my_players(%s))))")


def me(*conditions):
    """Parameter für die obigen Bedingungen: jeder Platzhalter darin ist die Nummer meines Kontos."""
    return (uid(),) * sum(c.count("%s") for c in conditions)


def name_groups(rows):
    """Gruppe von Runden oder Turnieren benennen; fremde Gruppen (etwa nach dem Austritt) bleiben unerwähnt."""
    mine = {g["id"]: g["name"] for g in q("SELECT id, name FROM groups WHERE id IN (SELECT my_groups(%s))", (uid(),))}
    for r in rows:
        r["group_name"] = mine.get(r["group_id"])
        if not r["group_name"]:
            r["group_id"] = None
    return rows


def valid_kind(kind):
    if kind not in KINDS:
        raise ApiError(400, "Rundenart muss Training oder Turnier sein")
    return kind


def where(params):
    """WHERE-Bedingung aus Sichtbarkeit und Filtern: player, course (kommagetrennt), team (eine meiner Gruppen), kind, from, to."""
    cond, args = [VISIBLE], list(me(VISIBLE))
    if params.get("team"):
        cond += [IN_GROUP, "group_id = %s"]
        args += [*me(IN_GROUP), opt_int(params["team"], "Gruppe")]
    if params.get("kind"):
        args.append(valid_kind(params["kind"]))
        cond.append("kind = %s")
    for key, col in (("player", "player_id"), ("course", "course_id")):
        if params.get(key):
            try:
                ids = [int(v) for v in params[key].split(",") if v.strip()]
            except ValueError:
                raise ApiError(400, f"Ungültiger Wert für {key}")
            args.append(ids)
            cond.append(f"{col} = ANY(%s)")
    for key, op in (("from", ">="), ("to", "<=")):
        if params.get(key):
            try:
                args.append(date.fromisoformat(params[key]))
            except ValueError:
                raise ApiError(400, f"Ungültiges Datum für {key}")
            cond.append(f"played_on {op} %s")
    return " WHERE " + " AND ".join(cond), args


def tour_end(t):
    return t["end_on"] or t["played_on"]


def check_tour_date(t, played_on):
    if not t["played_on"] <= played_on <= tour_end(t):
        span = (f"vom {t['played_on']:%d.%m.%Y} bis {tour_end(t):%d.%m.%Y}" if t["end_on"]
                else f"am {t['played_on']:%d.%m.%Y}")
        raise ApiError(400, f"Das Turnier findet {span} statt. Bitte ein Datum in diesem Zeitraum wählen"
                            + ("" if t["end_on"] else " oder beim Turnier ein Enddatum eintragen") + ".")


def list_rounds(params):
    w, args = where(params)
    return name_groups(q(f"""SELECT x.*, {EDITABLE} AS can_edit,
                                    (SELECT name FROM tournaments t WHERE t.id = x.tournament_id) AS tournament
                             FROM round_totals x{w} ORDER BY played_on DESC, id DESC""", [*me(EDITABLE), *args]))


def get_round(_, rid):
    """Eine Runde mit Bahnnamen und Einordnung unter den Runden, die ich sehen darf: Schnitt je Bahn und Rang des Spielers,
    Platzrekord der Rundenart und Mitspieler (gleiche Anlage, gleicher Tag, gleiches Turnier/gleiche Runde)."""
    r = q(f"""SELECT x.*, {EDITABLE} AS can_edit, t.name AS tournament
              FROM round_totals x LEFT JOIN (SELECT id AS tour_id, name, created_by AS tour_by FROM tournaments) t ON t.tour_id = x.tournament_id
              WHERE x.id=%s AND {VISIBLE}""", (*me(EDITABLE), int(rid), *me(VISIBLE)), one=True)
    if not r:
        raise ApiError(404, "Runde nicht gefunden")
    name_groups([r])
    names = {h["hole"]: h["name"] for h in q("SELECT hole, name FROM course_holes WHERE course_id=%s", (r["course_id"],))}
    r["hole_names"] = [names.get(i + 1) for i in range(r["holes"])]
    same = (r["player_id"], r["course_id"], r["kind"], *me(VISIBLE))
    r["own"] = q(f"""SELECT count(*) AS rounds,
                           count(*) FILTER (WHERE total < %s) + 1 AS place,
                           min(total) AS best, round(avg(total), 1) AS average
                    FROM round_totals WHERE player_id=%s AND course_id=%s AND kind=%s AND {VISIBLE}""", (r["total"], *same), one=True)
    r["own_holes"] = [x["avg"] for x in q(f"""SELECT hole, round(avg(strokes), 2) AS avg FROM hole_results
                                              WHERE player_id=%s AND course_id=%s AND kind=%s AND {VISIBLE} GROUP BY hole ORDER BY hole""", same)]
    r["record"] = q(f"SELECT min(total) AS total, count(*) AS rounds FROM round_totals WHERE course_id=%s AND kind=%s AND {VISIBLE}",
                    (r["course_id"], r["kind"], *me(VISIBLE)), one=True)
    # Mitspieler: je anderem Spieler die Runde mit der nächstgelegenen Nummer (zusammen gespeicherte Runden liegen nebeneinander)
    r["mates"] = q(f"""SELECT * FROM (
                        SELECT DISTINCT ON (player_id) id, player, total, aces FROM round_totals
                        WHERE course_id=%s AND played_on=%s AND kind=%s AND player_id<>%s
                          AND tournament_id IS NOT DISTINCT FROM %s AND tournament_round IS NOT DISTINCT FROM %s
                          AND {VISIBLE}
                        ORDER BY player_id, abs(id - %s)) m ORDER BY total, player""",
                   (r["course_id"], r["played_on"], r["kind"], r["player_id"], r["tournament_id"], r["tournament_round"], *me(VISIBLE), r["id"]))
    return r


def add_round(body):
    try:
        return _add_round(body)
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, "Für mindestens einen Spieler ist diese Turnierrunde bereits erfasst")


def check_strokes(strokes, holes, label=""):
    if len(strokes) != holes:
        raise ApiError(400, f"{label}Es werden {holes} Bahnen erwartet")
    if any(not MIN_STROKES <= s <= MAX_STROKES for s in strokes):
        raise ApiError(400, f"{label}Schläge pro Bahn müssen zwischen {MIN_STROKES} und {MAX_STROKES} liegen")


def check_enterable(conn, player_ids, gid=None):
    """Runden darf ich für mich erfassen, in einer Gruppe für ihre Mitglieder, sonst für Personen, die mir das erlaubt haben."""
    allowed = {r["id"] for r in conn.execute("SELECT enterable_players(%s, %s) AS id", (uid(), gid))}
    if not set(player_ids) <= allowed:
        raise ApiError(403, "Nicht alle Spieler sind in dieser Gruppe" if gid else "Für mindestens einen Spieler darfst du keine Ergebnisse erfassen")


def own_group(conn, value):
    """Gruppe aus einer Anfrage; eintragen kann nur, wer Mitglied ist. Ohne Angabe None (privat)."""
    gid = opt_int(value, "Gruppe")
    if gid and not conn.execute("SELECT 1 FROM group_members WHERE group_id=%s AND user_id=%s", (gid, uid())).fetchone():
        raise ApiError(404, "Gruppe nicht gefunden")
    return gid or None


def find_duplicates(conn, entries, course_id, played_on, tid=None):
    """Gespeicherte Runden desselben Spielers am selben Tag auf derselben Anlage mit demselben Ergebnis; entries: [(Spieler, Schläge)].
    Verschiedene Runden eines Turniers enden oft gleich, dort zählt erst Bahn für Bahn dasselbe. Private Runden anderer bleiben unerwähnt."""
    pids = sorted({pid for pid, _ in entries})
    # doppelt abgeschickt: die zweite Anfrage wartet hier, bis die erste gespeichert ist
    conn.execute("SELECT 1 FROM players WHERE id = ANY(%s) ORDER BY id FOR NO KEY UPDATE", (pids,))
    rows = conn.execute(f"""SELECT id, player_id, player, course, played_on, kind, total, strokes, tournament_id FROM round_totals
                            WHERE player_id = ANY(%s) AND course_id=%s AND played_on=%s AND {VISIBLE} ORDER BY id""",
                        (pids, course_id, played_on, *me(VISIBLE))).fetchall()
    found = []
    for pid, strokes in entries:
        for r in rows:
            same = r["strokes"] == strokes
            if r["player_id"] == pid and (same or r["total"] == sum(strokes) and not (tid and r["tournament_id"] == tid)):
                found.append({**{k: r[k] for k in ("id", "player", "course", "played_on", "kind", "total")}, "same_holes": same})
    return found


def ask_duplicates(found, body):
    """Doppelte Runden nur speichern, wenn die Anfrage das ausdrücklich bestätigt (allow_duplicate)."""
    if found and body.get("allow_duplicate") is not True:
        names = ", ".join(dict.fromkeys(f"{r['player']} ({r['total']})" for r in found))
        raise ApiError(409, f"Für diesen Tag und diese Anlage ist das gleiche Ergebnis schon gespeichert: {names}", duplicates=found)


def insert_round(conn, player_id, course_id, played_on, strokes, kind="training", note=None, tour=None, tour_round=None, group=None):
    rid = conn.execute(
        "INSERT INTO rounds(player_id, course_id, played_on, note, kind, tournament_id, tournament_round, group_id, created_by) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (player_id, course_id, played_on, note, kind, tour, tour_round, group, uid())).fetchone()["id"]
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO hole_scores(round_id, hole, strokes) VALUES (%s,%s,%s)",
                        [(rid, i, s) for i, s in enumerate(strokes, 1)])
    return rid


def _add_round(body):
    """Eine Runde (player_id + strokes) oder mehrere Spieler auf einmal
    (players: [{player_id, strokes}, ...]) – gemeinsame Anlage, Datum, Notiz, eine Transaktion.
    group_id: Die Runde wird in dieser Gruppe eingetragen und ist für ihre Mitglieder sichtbar; im Turnier gilt dessen Gruppe."""
    try:
        course_id = int(body["course_id"])
        entries = body.get("players") or [{"player_id": body.get("player_id"), "strokes": body.get("strokes")}]
        entries = [(int(e["player_id"]), [int(s) for s in e["strokes"]]) for e in entries]
    except (KeyError, TypeError, ValueError):
        raise ApiError(400, "Spieler, Anlage und Schläge sind Pflicht")
    if len({pid for pid, _ in entries}) != len(entries):
        raise ApiError(400, "Jeder Spieler darf nur einmal erfasst werden")
    try:
        played_on = date.fromisoformat(body.get("played_on") or date.today().isoformat())
    except (TypeError, ValueError):
        raise ApiError(400, "Datum ungültig")
    kind = valid_kind(body.get("kind") or "training")
    note = (body.get("note") or "").strip()[:500] or None
    tid = opt_int(body.get("tournament_id"), "Turnier")
    with db() as conn:
        course = conn.execute("SELECT holes FROM courses WHERE id=%s", (course_id,)).fetchone()
        if not course:
            raise ApiError(404, "Anlage nicht gefunden")
        for _, strokes in entries:
            check_strokes(strokes, course["holes"])
        tround = None
        if not tid:
            gid = own_group(conn, body.get("group_id"))
            check_enterable(conn, [pid for pid, _ in entries], gid)
        else:
            try:
                tid, tround = int(tid), int(body.get("tournament_round"))
            except (TypeError, ValueError):
                raise ApiError(400, "Turnierrunde fehlt")
            t = conn.execute(f"SELECT t.* FROM tournaments t WHERE t.id=%s AND {TOUR_VISIBLE}", (tid, *me(TOUR_VISIBLE))).fetchone()
            if not t:
                raise ApiError(404, "Turnier nicht gefunden")
            gid = t["group_id"]
            check_enterable(conn, [pid for pid, _ in entries], gid)
            if t["course_id"] != course_id:
                raise ApiError(400, "Das Turnier wird auf einer anderen Anlage gespielt")
            if not 1 <= tround <= t["round_count"]:
                raise ApiError(400, f"Das Turnier hat {t['round_count']} Runde(n)")
            check_tour_date(t, played_on)
            members = {r["player_id"]: r["round_count"] or t["round_count"] for r in conn.execute(
                "SELECT tp.player_id, tp.round_count FROM tournament_players tp WHERE tp.tournament_id=%s", (tid,))}
            if any(pid not in members for pid, _ in entries):
                raise ApiError(400, "Nicht alle Spieler nehmen an diesem Turnier teil")
            short = [pid for pid, _ in entries if tround > members[pid]]
            if short:
                names = [x["name"] for x in conn.execute("SELECT name FROM players WHERE id = ANY(%s) ORDER BY name", (short,))]
                raise ApiError(400, f"{', '.join(names)} {'spielt' if len(names) == 1 else 'spielen'} in diesem Turnier keine Runde {tround}")
            kind = "turnier"
        ask_duplicates(find_duplicates(conn, entries, course_id, played_on, tid), body)
        ids = [insert_round(conn, pid, course_id, played_on, strokes, kind, note, tid, tround, gid) for pid, strokes in entries]
    return {"id": ids[0], "ids": ids}


def _editable(rid):
    r = q(f"SELECT id, tournament_id FROM rounds WHERE id=%s AND {EDITABLE}", (int(rid), *me(EDITABLE)), one=True)
    if not r:
        raise ApiError(404, "Runde nicht gefunden oder nicht von dir")
    return r


def update_round(body, rid):
    """Rundenart einer gespeicherten Runde ändern."""
    kind = valid_kind(body.get("kind"))
    if _editable(rid)["tournament_id"] and kind == "training":
        raise ApiError(409, "Diese Runde gehört zu einem Turnier und bleibt eine Turnierrunde")
    return q("UPDATE rounds SET kind=%s WHERE id=%s RETURNING id, kind", (kind, int(rid)), one=True)


def delete_round(_, rid):
    q("DELETE FROM rounds WHERE id=%s", (_editable(rid)["id"],))
    return {"deleted": int(rid)}
