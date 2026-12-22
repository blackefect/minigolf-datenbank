"""Anlagen aus dem Minigolf-Atlas des Deutschen Minigolfsport Verbandes: laden, suchen, übernehmen."""
import html
import re
import threading
import time

import psycopg

import linkimport
from core import ApiError, db, opt_int, q, uid
from courses import DUPLICATE, listed
from ocr import norm

SOURCE = "https://www.minigolfsport.de/anlagenfinder.php"
PAGE = "https://www.minigolfsport.de/minigolfatlas.php?plz={}"       # eine Seite je erster Ziffer der Postleitzahl
MAX_AGE_DAYS, HITS = 30, 40
MIN_ENTRIES = 500                                                    # weniger: Seite umgebaut oder gestört, alten Stand behalten
# System: (Bezeichnung in der Suche, Kurzname zur Unterscheidung an derselben Adresse und passender Ordner)
SYSTEMS = {"beton": ("Minigolf (Beton)", "Minigolf"), "eternit": ("Miniaturgolf (Eternit)", "Miniaturgolf"),
           "filz": ("Filzgolf", "Filzgolf"), "sonstiges": ("MOS oder sonstige Anlage", "MOS"), "ka": ("System unbekannt", "")}
_loading = threading.Lock()


# --- Laden --------------------------------------------------------------------

def _words(text):
    return norm(text.replace("ß", "ss")).split()


def _plain(cell):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", cell)).split())


def parse(page):
    """Tabelle einer Atlasseite lesen; liefert je Anlage und System einen Eintrag."""
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S | re.I):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)
        place = len(cells) > 2 and re.fullmatch(r"(\d{5}) (.+)", _plain(cells[0]))
        if not place:
            continue
        street, icons = _plain(cells[1]), " ".join(cells[2:])
        systems = dict.fromkeys(re.findall(r"system-(beton|eternit|filz|sonstiges|ka)(1?)\.gif", icons)) or {("ka", ""): None}
        for system, approved in systems:
            out.append({"key": "|".join((place[1], place[2], street, system)).lower(), "zip": place[1], "town": place[2], "street": street,
                        "system": system, "several": len({s for s, _ in systems}) > 1, "approved": bool(approved), "club": "verein.gif" in icons,
                        "search": " ".join(_words(f"{place[1]} {place[2]} {street} {SYSTEMS[system][0]}"))})
    return out


def refresh():
    """Alle Seiten laden und den Bestand in einem Zug ersetzen."""
    with _loading:
        found = {}
        for digit in range(10):
            for e in parse(linkimport.fetch(PAGE.format(digit))[1]):
                found.setdefault(e["key"], e)
            time.sleep(1)                                            # den Server des Verbands schonen
        if len(found) < MIN_ENTRIES:
            raise linkimport.LinkError(f"Nur {len(found)} Anlagen gelesen, die Seite hat sich vermutlich geändert")
        with db() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM atlas")
            cur.executemany("INSERT INTO atlas(key, zip, town, street, system, several, approved, club, search) VALUES "
                            "(%(key)s,%(zip)s,%(town)s,%(street)s,%(system)s,%(several)s,%(approved)s,%(club)s,%(search)s)", list(found.values()))
        print(f"Minigolf-Atlas: {len(found)} Anlagen geladen", flush=True)


def _keep_fresh():
    while True:
        wait = 24 * 3600
        try:
            if q("SELECT coalesce(max(fetched) < now() - make_interval(days => %s), true) AS old FROM atlas", (MAX_AGE_DAYS,), one=True)["old"]:
                refresh()
        except (linkimport.LinkError, psycopg.Error) as e:
            print("Minigolf-Atlas nicht geladen:", e, flush=True)
            wait = 3600
        time.sleep(wait)


def start():
    """Im Hintergrund laden, wenn der Bestand fehlt oder älter als einen Monat ist."""
    threading.Thread(target=_keep_fresh, daemon=True).start()


# --- Suchen und übernehmen --------------------------------------------------------

def _address(e):
    return ", ".join(x for x in (e["street"], f"{e['zip']} {e['town']}") if x)


def search(params):
    """Anlagen, in denen alle Suchwörter vorkommen (PLZ, Ort, Straße, System)."""
    words = _words(str(params.get("q") or "")[:100])
    stand = q("SELECT max(fetched) AS fetched, count(*) AS n FROM atlas", one=True)
    out = {"source": SOURCE, "fetched": stand["fetched"], "loading": not stand["n"], "size": stand["n"], "total": 0, "hits": []}
    if words and stand["n"]:
        mine, args = listed()
        cond = " AND ".join(["a.search LIKE %s"] * len(words))
        rows = q(f"""SELECT a.*, c.id AS course_id, count(*) OVER () AS total FROM atlas a LEFT JOIN courses c ON c.atlas_key = a.key AND {mine}
                     WHERE {cond} ORDER BY a.search LIKE %s DESC, a.town, a.street, a.system LIMIT %s""",
                 [*args, *(f"%{w}%" for w in words), f"% {words[0]}%", HITS])
        out["total"] = rows[0]["total"] if rows else 0
        out["hits"] = [{"key": r["key"], "town": r["town"], "address": _address(r), "system": SYSTEMS[r["system"]][0], "approved": r["approved"],
                        "club": r["club"], "course_id": r["course_id"]} for r in rows]
    return out


def add(body):
    """Anlage auswählen. In der Datenbank entsteht sie erst jetzt, für alle dieselbe; ändern kann sie nur ein Admin."""
    holes = opt_int(body.get("holes"), "Die Bahnzahl") or 18
    if not 1 <= holes <= 36:
        raise ApiError(400, "Die Bahnzahl muss zwischen 1 und 36 liegen")
    e = q("SELECT * FROM atlas WHERE key=%s", (str(body.get("key") or ""),), one=True)
    if not e:
        raise ApiError(404, "Diese Anlage steht nicht mehr im Atlas")
    short = SYSTEMS[e["system"]][1]
    name = f"{e['town']} ({short})" if e["several"] and short else e["town"]
    try:
        with db() as conn:
            conn.execute("INSERT INTO courses(name, location, holes, atlas_key, folder_id) "
                         "VALUES (%s,%s,%s,%s, (SELECT id FROM folders WHERE lower(name) = lower(%s))) ON CONFLICT (atlas_key) DO NOTHING",
                         (name[:80], _address(e)[:80], holes, e["key"], short))
            c = conn.execute("SELECT id, name, location, holes, folder_id FROM courses WHERE atlas_key=%s", (e["key"],)).fetchone()
            conn.execute("INSERT INTO course_users(course_id, user_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (c["id"], uid()))
            return c
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, DUPLICATE)
