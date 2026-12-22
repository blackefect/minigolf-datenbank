"""Statistik über alle sichtbaren Runden (mit den Filtern der Oberfläche)."""
from core import q
from rounds import where


def by_kind(expr_rounds=True, avg_hole=True, aces=False, best=False, average=False):
    """SQL-Spalten getrennt nach Rundenart: <name>_tr (Training) und <name>_tu (Turnier)."""
    cols = []
    for k, sfx in (("training", "tr"), ("turnier", "tu")):
        f = f"FILTER (WHERE kind = '{k}')"
        if expr_rounds:
            cols.append(f"count(*) {f} AS rounds_{sfx}")
        if avg_hole:
            cols.append(f"round(sum(total) {f}::numeric / nullif(sum(holes) {f}, 0), 2) AS avg_hole_{sfx}")
        if aces:
            cols.append(f"coalesce(sum(aces) {f}, 0) AS aces_{sfx}")
        if best:
            cols.append(f"min(total) {f} AS best_{sfx}")
        if average:
            cols.append(f"round(avg(total) {f}, 1) AS average_{sfx}")
    return ", " + ", ".join(cols)


def stats(params):
    w, args = where(params)
    group = params.get("group") if params.get("group") in ("month", "quarter", "year") else "month"
    out = {}

    out["summary"] = q(f"""
        SELECT count(*) AS rounds,
               count(DISTINCT player_id) AS players,
               count(DISTINCT course_id) AS courses,
               coalesce(sum(holes), 0) AS holes,
               round(sum(total)::numeric / nullif(sum(holes), 0), 2) AS avg_hole,
               coalesce(sum(aces), 0) AS aces,
               round(100.0 * sum(aces) / nullif(sum(holes), 0), 1) AS ace_rate,
               min(played_on) AS first, max(played_on) AS last
               {by_kind(aces=True, best=True)},
               (array_agg(id ORDER BY total, played_on, id) FILTER (WHERE kind = 'training'))[1] AS best_id_tr,
               (array_agg(id ORDER BY total, played_on, id) FILTER (WHERE kind = 'turnier'))[1] AS best_id_tu
        FROM round_totals{w}""", args, one=True)

    # Platzrekord je Anlage und Rundenart; bei Gleichstand alle Spieler (je Spieler die erste Rekordrunde)
    tied = q(f"""
        WITH f AS (SELECT * FROM round_totals{w}),
             m AS (SELECT course_id, kind, min(total) AS best FROM f GROUP BY course_id, kind)
        SELECT DISTINCT ON (f.course_id, f.kind, f.player_id)
               f.course_id, f.course, f.location, f.holes, f.kind, f.total, f.aces, f.player, f.played_on, f.strokes, f.id
        FROM f JOIN m ON m.course_id = f.course_id AND m.kind = f.kind AND f.total = m.best
        ORDER BY f.course_id, f.kind, f.player_id, f.played_on, f.id""", args)
    recs = {}
    for r in sorted(tied, key=lambda r: (r["played_on"], r["id"])):
        rec = recs.setdefault((r["course_id"], r["kind"]), {
            **{k: r[k] for k in ("course_id", "course", "location", "holes", "kind", "total", "aces", "player", "played_on", "strokes")},
            "holders": []})
        rec["holders"].append({k: r[k] for k in ("id", "player", "played_on", "aces", "strokes")})
    out["course_records"] = sorted(recs.values(), key=lambda r: (r["course"], r["course_id"], r["kind"] != "turnier"))

    out["player_course"] = q(f"""
        SELECT player, course, location, holes,
               count(*) AS rounds, min(total) AS best, max(total) AS worst,
               (array_agg(id ORDER BY total, played_on, id))[1] AS best_id,
               (array_agg(id ORDER BY total DESC, played_on, id))[1] AS worst_id,
               round(avg(total), 1) AS average, sum(aces) AS aces,
               max(played_on) AS last
        FROM round_totals{w}
        GROUP BY player_id, player, course_id, course, location, holes
        ORDER BY course, best, player""", args)

    out["courses"] = q(f"""
        SELECT course_id, course, location, holes, count(*) AS rounds,
               count(DISTINCT player_id) AS players,
               min(total) AS best, round(avg(total), 1) AS average,
               round(sum(total)::numeric / sum(holes), 2) AS avg_hole,
               sum(aces) AS aces,
               round(100.0 * sum(aces) / sum(holes), 1) AS ace_rate,
               max(played_on) AS last
               {by_kind(avg_hole=False, best=True, average=True)}
        FROM round_totals{w}
        GROUP BY course_id, course, location, holes
        ORDER BY rounds DESC, course""", args)

    out["players"] = q(f"""
        SELECT player_id, player, count(*) AS rounds, sum(holes) AS holes, max(played_on) AS last,
               round(sum(total)::numeric / sum(holes), 2) AS avg_hole,
               sum(aces) AS aces,
               round(100.0 * sum(aces) / sum(holes), 1) AS ace_rate,
               max(aces) AS max_aces_round
               {by_kind(best=False)}
        FROM round_totals{w}
        GROUP BY player_id, player
        ORDER BY aces DESC, avg_hole""", args)

    out["most_aces_rounds"] = q(f"""
        SELECT id, player, course, total, aces, played_on
        FROM round_totals{w} AND aces > 0
        ORDER BY aces DESC, total, played_on LIMIT 10""", args)

    out["holes"] = q(f"""
        SELECT course_id, course, hole, hole_name, count(*) AS plays,
               round(avg(strokes), 2) AS avg, min(strokes) AS best, max(strokes) AS worst,
               count(*) FILTER (WHERE strokes = 1) AS aces,
               round(100.0 * count(*) FILTER (WHERE strokes = 1) / count(*), 1) AS ace_rate
        FROM hole_results{w}
        GROUP BY course_id, course, hole, hole_name
        ORDER BY course, hole""", args)

    # Beste Bahn je Spieler und Anlage: niedrigster Schnitt, dann meiste Asse; bei Gleichstand alle Bahnen
    out["best_holes"] = q(f"""
        WITH g AS (SELECT player_id, player, course_id, course, hole, hole_name,
                          avg(strokes) AS a, round(avg(strokes), 2) AS avg, count(*) AS plays,
                          count(*) FILTER (WHERE strokes = 1) AS aces
                   FROM hole_results{w}
                   GROUP BY player_id, player, course_id, course, hole, hole_name),
             r AS (SELECT *, rank() OVER (PARTITION BY player_id, course_id ORDER BY a, aces DESC) AS rk FROM g)
        SELECT player, course_id, course, hole, hole_name, avg, plays, aces
        FROM r WHERE rk = 1 ORDER BY player, course, hole""", args)

    # Verlauf nach Zeitraum; beste Runde = niedrigster Schnitt pro Bahn
    out["timeline"] = q(f"""
        WITH f AS (SELECT *, date_trunc(%s, played_on)::date AS period FROM round_totals{w}),
             bn AS (SELECT period, min(total::numeric / holes) AS n FROM f GROUP BY period),
             b AS (SELECT f.period, min(f.total) AS best_total,
                          string_agg(DISTINCT f.course, ', ') AS best_course,
                          string_agg(DISTINCT f.player, ', ') AS best_player,
                          json_agg(json_build_object('id', f.id, 'player', f.player, 'course', f.course)
                                   ORDER BY f.played_on, f.id) AS best_rounds
                   FROM f JOIN bn ON bn.period = f.period AND f.total::numeric / f.holes = bn.n
                   GROUP BY f.period)
        SELECT f.period, count(*) AS rounds, count(DISTINCT f.player_id) AS players,
               round(sum(f.total)::numeric / sum(f.holes), 2) AS avg_hole,
               sum(f.aces) AS aces,
               round(100.0 * sum(f.aces) / sum(f.holes), 1) AS ace_rate,
               b.best_total, b.best_course, b.best_player, b.best_rounds::jsonb AS best_rounds
               {by_kind()}
        FROM f JOIN b USING (period)
        GROUP BY f.period, b.best_total, b.best_course, b.best_player, b.best_rounds::jsonb
        ORDER BY f.period DESC""", [group] + args)
    out["group"] = group
    return out
