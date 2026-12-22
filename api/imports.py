"""Ergebnisse übernehmen: Verbandsseite (Link), Screenshot und fotografierter Spielzettel."""
import base64
import binascii
import re
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import courses
import handwriting
import linkimport
import ocr
from core import ApiError, db, limit, q, text, uid
from rounds import TOUR_VISIBLE, ask_duplicates, check_enterable, check_strokes, find_duplicates, insert_round, me, own_group
from tournaments import player_round_limit, tournament_fields

MAX_IMAGE = 15 * 1024 * 1024
MAX_BULK = 150
_ocr_slot = threading.Semaphore(1)           # Bilderkennung lastet einen Kern aus; Anfragen nacheinander abarbeiten


# --- Bilder -----------------------------------------------------------------

def _image(body):
    data = body.get("image")
    if not isinstance(data, str) or not data:
        raise ApiError(400, "Kein Bild übermittelt")
    try:
        raw = base64.b64decode(data.split(",", 1)[-1], validate=True)
    except (binascii.Error, ValueError):
        raise ApiError(400, "Bild konnte nicht gelesen werden")
    if len(raw) > MAX_IMAGE:
        raise ApiError(413, "Das Bild ist zu groß (max. 15 MB)")
    return raw


def _holes(body):
    try:
        holes = int(body.get("holes"))
    except (TypeError, ValueError):
        holes = 0
    if not 1 <= holes <= 36:
        raise ApiError(400, "Bahnzahl fehlt")
    return holes


def _recognize(fn, *args):
    limit(("ocr", uid()), 40, 3600)
    if not _ocr_slot.acquire(timeout=60):
        raise ApiError(503, "Die Bilderkennung ist gerade ausgelastet. Bitte gleich noch einmal versuchen.")
    try:
        return fn(*args)
    except subprocess.TimeoutExpired:
        raise ApiError(504, "Die Texterkennung hat zu lange gedauert")
    except (OSError, ValueError, RuntimeError) as e:
        print("Bilderkennung:", type(e).__name__, e, flush=True)
        raise ApiError(400, "Das Bild konnte nicht ausgewertet werden")
    finally:
        _ocr_slot.release()


def _known_players():
    """Spieler, für die ich privat oder in einer meiner Gruppen erfassen darf."""
    return q("SELECT id, name FROM players WHERE id IN (SELECT enterable_players(%s, NULL) UNION SELECT player_id FROM group_players(%s)) ORDER BY id",
             (uid(), uid()))


def read_screenshot(body):
    """Gedrucktes Ergebnis (Screenshot) auslesen; nur ein Vorschlag, speichert nichts."""
    return _recognize(ocr.read_scorecard, _image(body), _holes(body), _known_players())


def read_handwriting(body):
    """Handschriftlichen Spielzettel auslesen; nur ein Vorschlag, speichert nichts."""
    return _recognize(handwriting.read_sheet, _image(body), _holes(body))


# --- Übernehmen ---------------------------------------------------------------

def parse_rounds(body):
    try:
        rounds = [(int(r["round"]), [int(x) for x in r["strokes"]]) for r in body.get("rounds") or []]
    except (KeyError, TypeError, ValueError):
        raise ApiError(400, "Runden oder Schläge ungültig")
    if not rounds:
        raise ApiError(400, "Bitte mindestens eine Runde übernehmen")
    if len({n for n, _ in rounds}) != len(rounds):
        raise ApiError(400, "Jede Turnierrunde darf nur einmal vorkommen")
    return rounds


def _import_player(conn, body, gid):
    try:
        pid = int(body.get("player_id"))
    except (TypeError, ValueError):
        raise ApiError(400, "Bitte einen Spieler auswählen")
    check_enterable(conn, [pid], gid)
    return conn.execute("SELECT id, name FROM players WHERE id=%s", (pid,)).fetchone()


def import_rounds(conn, tid, body, rounds):
    """Runden eines Spielers in ein Turnier schreiben (innerhalb der Transaktion conn); bei Bedarf wird er Teilnehmer.
    Schon vorhandene gleiche Runden stehen in duplicates; ob gespeichert wird, entscheidet der Aufrufer mit ask_duplicates()."""
    t = conn.execute(f"SELECT t.*, c.holes FROM tournaments t JOIN courses c ON c.id = t.course_id "
                     f"WHERE t.id=%s AND {TOUR_VISIBLE} FOR UPDATE OF t", (tid, *me(TOUR_VISIBLE))).fetchone()
    if not t:
        raise ApiError(404, "Turnier nicht gefunden")
    p = _import_player(conn, body, t["group_id"])
    for n, strokes in rounds:
        if not 1 <= n <= t["round_count"]:
            raise ApiError(400, f"Das Turnier hat {t['round_count']} Runde(n)")
        check_strokes(strokes, t["holes"], f"Runde {n}: ")
    done = {r["tournament_round"] for r in conn.execute(
        "SELECT tournament_round FROM rounds WHERE tournament_id=%s AND player_id=%s", (tid, p["id"]))}
    limit = player_round_limit(conn, t, p["id"])
    if any(n > limit for n, _ in rounds):
        raise ApiError(400, f"{p['name']} spielt in diesem Turnier nur {limit} Runde(n). "
                            "Die Rundenzahl lässt sich beim Turnier unter „Bearbeiten“ ändern.")
    dup = sorted(n for n, _ in rounds if n in done)
    if dup:
        raise ApiError(409, f"Für {p['name']} ist Runde {', '.join(map(str, dup))} bereits erfasst")
    if t["created_by"] != uid() and p["id"] not in {r["player_id"] for r in conn.execute(
            "SELECT player_id FROM tournament_players WHERE tournament_id=%s", (tid,))}:
        raise ApiError(403, f"{p['name']} nimmt nicht teil. Neue Teilnehmer trägt ein, wer das Turnier angelegt hat.")
    conn.execute("INSERT INTO tournament_players(tournament_id, player_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                 (tid, p["id"]))
    duplicates = find_duplicates(conn, [(p["id"], strokes) for _, strokes in rounds], t["course_id"], t["played_on"], tid)
    for n, strokes in sorted(rounds):
        insert_round(conn, p["id"], t["course_id"], t["played_on"], strokes, "turnier", None, tid, n, t["group_id"])
    return {"tournament_id": tid, "tournament": t["name"], "player_id": p["id"], "player": p["name"],
            "rounds": [n for n, _ in sorted(rounds)], "duplicates": duplicates}


def import_result(body):
    """Ergebnis übernehmen – in ein bestehendes Turnier (tournament_id) oder in ein neues (new_tournament),
    bei Bedarf samt neuer Anlage (nur Admin)."""
    rounds = parse_rounds(body)
    with db() as conn:
        r = import_rounds(conn, import_target(conn, body), body, rounds)
        ask_duplicates(r.pop("duplicates"), body)
    return r


def import_target(conn, body):
    """Zielturnier eines Imports: bestehendes (tournament_id) oder neues (new_tournament, ggf. mit neuer Anlage)."""
    nt = body.get("new_tournament")
    if not nt:
        try:
            return int(body.get("tournament_id"))
        except (TypeError, ValueError):
            raise ApiError(400, "Bitte ein Turnier wählen")
    nc = nt.get("new_course")
    if nc:
        if not courses.may_add():
            raise ApiError(403, "Neue Anlagen legt ein Admin an. Bitte eine vorhandene Anlage wählen.")
        name, location, holes = text(nc, "name", 80, "Der Name der Anlage"), text(nc, "location", 80, "Der Ort", required=False), _holes(nc)
        c = conn.execute("SELECT id, holes FROM courses WHERE name=%s AND location IS NOT DISTINCT FROM %s",
                         (name, location)).fetchone()
        if not c:
            c = conn.execute("INSERT INTO courses(name, location, holes, created_by) VALUES (%s,%s,%s,%s) RETURNING id, holes",
                             (name, location, holes, uid())).fetchone()
            names = list(nc.get("hole_names") or [])[:holes]
            if not all(re.fullmatch(r"(?i)bahn\s*\d+", str(n or "").strip()) for n in names):
                courses.save_hole_names(conn, c["id"], holes, names)      # nur echte Bahnnamen speichern
        nt = {**nt, "course_id": c["id"]}
    name, played_on, end_on, course_id, round_count, _, note = tournament_fields({**nt, "player_ids": [0]})
    if not conn.execute("SELECT 1 FROM courses WHERE id=%s", (course_id,)).fetchone():
        raise ApiError(400, "Anlage nicht gefunden")
    return conn.execute("INSERT INTO tournaments(name, played_on, end_on, course_id, round_count, note, group_id, created_by) "
                       "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                       (name, played_on, end_on, course_id, round_count, note, own_group(conn, nt.get("group_id")), uid())).fetchone()["id"]


def name_tokens(s):
    return set(ocr.norm(s or "").split())


def read_result_link(body):
    """Ergebnisseite laden und Vorschläge für Turnier, Anlage und Spieler machen (speichert nichts)."""
    try:
        res = linkimport.read_link(str(body.get("url") or ""), overview=True)
    except linkimport.LinkError as e:
        raise ApiError(400, str(e))
    if res.get("overview"):
        course_id = match_course(res)
        tournament_id = match_tournament(res, course_id)
        players = _known_players()
        for p in res["players"]:
            p["player_id"] = match_player(players, p["name"])
        # Teilnamen („Jan“) nur übernehmen, wenn sie auf der Seite genau einen Spieler treffen
        hits = {}
        for p in res["players"]:
            if p["player_id"]:
                hits.setdefault(p["player_id"], []).append(p)
        names = {x["id"]: tuple(ocr.norm(x["name"]).split()) for x in players}
        for pid, ps in hits.items():
            if len(ps) > 1:
                for p in ps:
                    if tuple(ocr.norm(p["name"]).split()) != names[pid]:
                        p["player_id"] = None
        return {**res, "match": {"tournament_id": tournament_id, "course_id": course_id}}
    if not res["rounds"]:
        raise ApiError(400, "Auf der Seite ist noch keine vollständig gespielte Runde eingetragen")
    course_id = match_course(res)
    tournament_id = match_tournament(res, course_id)
    player_id = match_player(_known_players(), res["player"])
    return {**res, "match": {"tournament_id": tournament_id, "course_id": course_id, "player_id": player_id}}


def match_course(res):
    # Anlage: alle Wörter des Anlagennamens kommen in Anlage oder Turniername der Seite vor
    page = name_tokens(f"{res['course']} {res['tournament']}")
    cond, args = courses.listed()
    scored = sorted(((len(name_tokens(c["name"])) + len(name_tokens(c["location"]) & page), c["id"])
                     for c in q(f"SELECT c.id, c.name, c.location, c.holes FROM courses c WHERE {cond}", args)
                     if name_tokens(c["name"]) and name_tokens(c["name"]) <= page and c["holes"] == res["holes"]),
                    reverse=True)
    return scored[0][1] if scored and (len(scored) == 1 or scored[0][0] > scored[1][0]) else None


def match_tournament(res, course_id):
    # Turnier: gleicher Name, sonst gleiche Anlage mit nächstem Datum (höchstens 45 Tage Abstand)
    tournament_id = None
    ts = q("SELECT t.id, t.name, t.played_on, t.course_id, c.holes FROM tournaments t JOIN courses c ON c.id=t.course_id "
           f"WHERE {TOUR_VISIBLE}", me(TOUR_VISIBLE))
    exact = [t for t in ts if ocr.norm(t["name"]).split() == ocr.norm(res["tournament"]).split()]
    if exact:
        tournament_id = exact[0]["id"]
    elif course_id and res["played_on"]:
        d0 = date.fromisoformat(res["played_on"])
        near = sorted((abs((t["played_on"] - d0).days), t["id"]) for t in ts if t["course_id"] == course_id)
        if near and near[0][0] <= 45:
            tournament_id = near[0][1]
    return tournament_id


def match_player(players, name):
    """Gleicher Name, sonst eindeutiger Spieler, dessen Name im Namen der Seite steckt ("Max" in "Max Mustermann")."""
    full = ocr.norm(name).split()
    player_id = next((p["id"] for p in players if ocr.norm(p["name"]).split() == full), None)
    if not player_id:
        part = [p["id"] for p in players if name_tokens(p["name"]) and name_tokens(p["name"]) <= set(full)]
        player_id = part[0] if len(part) == 1 else None
    return player_id


def import_bulk(body):
    """Mehrere Spieler aus einem Gesamtergebnis übernehmen. Die Einzelseiten werden hier geladen;
    bereits erfasste Runden werden übersprungen. Alles oder nichts (eine Transaktion)."""
    url, picks = str(body.get("url") or ""), body.get("players") or []
    if not isinstance(picks, list) or not picks:
        raise ApiError(400, "Bitte mindestens einen Spieler auswählen")
    if len(picks) > MAX_BULK:
        raise ApiError(400, f"Höchstens {MAX_BULK} Spieler auf einmal")
    try:
        urls = [linkimport.player_url(url, p.get("href")) for p in picks]
    except (linkimport.LinkError, AttributeError) as e:
        raise ApiError(400, str(e) or "Ungültige Spielerauswahl")

    def load(u):
        try:
            return linkimport.read_link(u)
        except linkimport.LinkError as e:
            return e
    with ThreadPoolExecutor(max_workers=6) as ex:
        pages = list(ex.map(load, urls))
    bad = [p.get("name") or p.get("href") for p, r in zip(picks, pages) if isinstance(r, Exception)]
    if bad:
        raise ApiError(502, f"Einzelergebnis nicht lesbar für: {', '.join(bad[:5])}{' …' if len(bad) > 5 else ''}")
    cut = bool(body.get("cut"))
    out, skipped, duplicates = [], [], []
    with db() as conn:
        tid = import_target(conn, body)
        t = conn.execute(f"SELECT t.* FROM tournaments t WHERE t.id=%s AND {TOUR_VISIBLE}", (tid, *me(TOUR_VISIBLE))).fetchone()
        if not t:
            raise ApiError(404, "Turnier nicht gefunden")
        for pick, page in zip(picks, pages):
            label, who = page["player"], _import_player(conn, pick, t["group_id"])
            done = {r["tournament_round"] for r in conn.execute(
                "SELECT tournament_round FROM rounds WHERE tournament_id=%s AND player_id=%s", (tid, who["id"]))}
            rounds = [(r["round"], r["strokes"]) for r in page["rounds"] if r["round"] not in done]
            if not rounds:
                skipped.append(label)
                continue
            try:
                r = import_rounds(conn, tid, pick, rounds)
            except ApiError as e:
                raise ApiError(e.status, f"{label}: {e}")
            # Weniger Runden gespielt (z. B. nach einem Cut): Rundenzahl des Spielers festhalten
            played = sorted({n for n, _ in rounds} | done)
            if cut and played == list(range(1, len(played) + 1)) and len(played) < t["round_count"]:
                conn.execute("UPDATE tournament_players SET round_count=%s WHERE tournament_id=%s AND player_id=%s",
                             (len(played), tid, r["player_id"]))
            out.append({"player": r["player"], "rounds": r["rounds"]})
            duplicates += r["duplicates"]
        ask_duplicates(duplicates, body)
    return {"tournament_id": tid, "tournament": t["name"], "imported": out, "skipped": skipped}
