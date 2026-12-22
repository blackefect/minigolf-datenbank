"""Gemeinsame Grundlagen: Datenbank, Fehler, aktuelle Anfrage, Begrenzung von Versuchen."""
import hashlib
import os
import threading
import time
from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

DSN = os.environ.get("MINIGOLF_DSN", "dbname=minigolf")
pool = ConnectionPool(DSN, min_size=1, max_size=10, open=False, kwargs={"row_factory": dict_row},
                      check=ConnectionPool.check_connection)


class ApiError(Exception):
    """Fehler mit HTTP-Status; der Text wird dem Benutzer angezeigt, weitere Angaben gehen mit in die Antwort."""

    def __init__(self, status, msg, **data):
        super().__init__(msg)
        self.status, self.data = status, data


# --- Datenbank ------------------------------------------------------------

def db():
    """Verbindung aus dem Pool; der with-Block ist eine Transaktion."""
    return pool.connection()


def q(sql, args=(), one=False):
    with db() as conn:
        cur = conn.execute(sql, args)
        rows = cur.fetchall() if cur.description else []
    return (rows[0] if rows else None) if one else rows


def init_db():
    """Verbinden und Schema auf den aktuellen Stand bringen (schema.sql ist wiederholbar)."""
    pool.open(wait=True, timeout=60)
    with db() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(4711)")
        conn.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))


# --- Aktuelle Anfrage -----------------------------------------------------

request = threading.local()          # user, token_hash, set_cookie, ip


def current_user():
    return getattr(request, "user", None)


def uid():
    return current_user()["id"]


def is_admin():
    return current_user()["role"] == "admin"


def sha(token):
    return hashlib.sha256(token.encode()).hexdigest()


# --- Eingaben -------------------------------------------------------------

def text(body, key, max_len, label, required=True):
    """Einzeiliges Textfeld prüfen; liefert None, wenn optional und leer."""
    value = " ".join(str(body.get(key) or "").split())
    if not value and required:
        raise ApiError(400, f"{label} fehlt")
    if len(value) > max_len:
        raise ApiError(400, f"{label} ist zu lang (max. {max_len} Zeichen)")
    return value or None


def opt_int(value, label):
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        raise ApiError(400, f"{label} ungültig")


# --- Begrenzung (im Speicher, je Prozess) -----------------------------------

_hits = {}
_hits_lock = threading.Lock()


def hits(key, seconds):
    """Anzahl der Treffer im Zeitfenster."""
    now = time.time()
    with _hits_lock:
        recent = [t for t in _hits.get(key, []) if now - t < seconds]
        if recent:
            _hits[key] = recent
        else:
            _hits.pop(key, None)
        return len(recent)


def hit(key):
    with _hits_lock:
        if len(_hits) > 20_000:
            _hits.clear()
        _hits.setdefault(key, []).append(time.time())


def limit(key, count, seconds, msg="Zu viele Anfragen. Bitte später erneut versuchen."):
    if hits(key, seconds) >= count:
        raise ApiError(429, msg)
    hit(key)
