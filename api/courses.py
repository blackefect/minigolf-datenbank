"""Anlagen (gemeinsamer Katalog), Bahnnamen und Ordner."""
import psycopg

import settings
from core import ApiError, db, is_admin, opt_int, q, text, uid

DUPLICATE = "Eine Anlage mit diesem Namen und Ort gibt es bereits"
FOLDER_TAKEN = "Einen Ordner mit diesem Namen gibt es bereits"


def list_courses(_):
    return q("""
        SELECT c.id, c.name, c.location, c.holes, c.folder_id,
               (SELECT count(*) FROM rounds r WHERE r.course_id = c.id) AS rounds,
               (%(admin)s OR c.created_by = %(u)s) AS can_edit,
               ARRAY(SELECT ch.name FROM generate_series(1, c.holes) g
                     LEFT JOIN course_holes ch ON ch.course_id = c.id AND ch.hole = g
                     ORDER BY g) AS hole_names
        FROM courses c ORDER BY c.name""", {"admin": is_admin(), "u": uid()})


def may_add():
    return is_admin() or settings.get("members_add_courses")


def save_hole_names(conn, course_id, holes, names):
    """Bahnnamen ersetzen; leere Namen bedeuten: nur Nummer."""
    if names is None:
        return
    if not isinstance(names, list) or len(names) > holes:
        raise ApiError(400, f"Höchstens {holes} Bahnnamen erwartet")
    clean = [str(n or "").strip() for n in names]
    if any(len(n) > 60 for n in clean):
        raise ApiError(400, "Bahnnamen dürfen höchstens 60 Zeichen haben")
    conn.execute("DELETE FROM course_holes WHERE course_id=%s", (course_id,))
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO course_holes(course_id, hole, name) VALUES (%s,%s,%s)",
                        [(course_id, i, n) for i, n in enumerate(clean, 1) if n])


def _fields(body):
    holes = opt_int(body.get("holes"), "Die Bahnzahl") or 18
    if not 1 <= holes <= 36:
        raise ApiError(400, "Die Bahnzahl muss zwischen 1 und 36 liegen")
    return {"name": text(body, "name", 80, "Der Name"), "location": text(body, "location", 80, "Der Ort", required=False),
            "holes": holes, "folder_id": opt_int(body.get("folder_id"), "Der Ordner") if is_admin() else None}


def _editable(conn, cid):
    c = conn.execute("""SELECT c.*, (SELECT count(*) FROM rounds r WHERE r.course_id = c.id) AS rounds,
                               (SELECT count(*) FROM rounds r WHERE r.course_id = c.id AND r.created_by IS DISTINCT FROM %s) AS foreign_rounds
                        FROM courses c WHERE c.id=%s FOR UPDATE""", (uid(), int(cid))).fetchone()
    if not c:
        raise ApiError(404, "Anlage nicht gefunden")
    if not is_admin() and c["created_by"] != uid():
        raise ApiError(403, "Diese Anlage kann nur ändern, wer sie angelegt hat")
    return c


def add_course(body):
    if not may_add():
        raise ApiError(403, "Neue Anlagen legt ein Admin an")
    f = _fields(body)
    try:
        with db() as conn:
            course = conn.execute("INSERT INTO courses(name, location, holes, folder_id, created_by) VALUES (%s,%s,%s,%s,%s) "
                                  "RETURNING id, name, location, holes, folder_id", (*f.values(), uid())).fetchone()
            save_hole_names(conn, course["id"], f["holes"], body.get("hole_names"))
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, DUPLICATE)
    except psycopg.errors.ForeignKeyViolation:
        raise ApiError(400, "Ordner nicht gefunden")
    return course


def update_course(body, cid):
    f = _fields(body)
    try:
        with db() as conn:
            old = _editable(conn, cid)
            if f["holes"] != old["holes"] and old["rounds"]:
                raise ApiError(409, f"Die Bahnzahl kann nicht geändert werden, da bereits {old['rounds']} "
                                    "Runde(n) auf dieser Anlage gespeichert sind")
            if not is_admin():
                f["folder_id"] = old["folder_id"]
            course = conn.execute("UPDATE courses SET name=%s, location=%s, holes=%s, folder_id=%s WHERE id=%s "
                                  "RETURNING id, name, location, holes, folder_id", (*f.values(), old["id"])).fetchone()
            save_hole_names(conn, old["id"], f["holes"], body.get("hole_names") or [])
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, DUPLICATE)
    except psycopg.errors.ForeignKeyViolation:
        raise ApiError(400, "Ordner nicht gefunden")
    return course


def delete_course(params, cid):
    """Anlage löschen; hat sie Runden, nur mit force=1. Runden anderer Benutzer kann nur ein Admin mitlöschen."""
    with db() as conn:
        c = _editable(conn, cid)
        if c["foreign_rounds"] and not is_admin():
            raise ApiError(409, "Auf dieser Anlage haben auch andere gespielt. Löschen kann sie nur ein Admin.")
        if c["rounds"] and params.get("force") != "1":
            raise ApiError(409, f"Auf „{c['name']}“ sind {c['rounds']} Runde(n) gespeichert. Löschen nur mit ausdrücklicher Bestätigung.")
        conn.execute("DELETE FROM courses WHERE id=%s", (c["id"],))
    return {"deleted": c["id"], "name": c["name"], "rounds": c["rounds"]}


# --- Ordner -----------------------------------------------------------------

def list_folders(_):
    return q("SELECT f.id, f.name, (SELECT count(*) FROM courses c WHERE c.folder_id = f.id) AS courses FROM folders f ORDER BY f.name")


def _folder(sql, *args):
    try:
        f = q(sql, args, one=True)
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, FOLDER_TAKEN)
    if not f:
        raise ApiError(404, "Ordner nicht gefunden")
    return f


def add_folder(body):
    return _folder("INSERT INTO folders(name) VALUES (%s) RETURNING id, name", text(body, "name", 60, "Der Ordnername"))


def update_folder(body, fid):
    return _folder("UPDATE folders SET name=%s WHERE id=%s RETURNING id, name", text(body, "name", 60, "Der Ordnername"), int(fid))


def delete_folder(_, fid):
    """Ordner löschen; die Anlagen bleiben erhalten (ohne Ordner)."""
    return _folder("DELETE FROM folders WHERE id=%s RETURNING id, name", int(fid))
