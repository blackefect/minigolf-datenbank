"""Einstellungen der App (Tabelle settings) mit Vorgaben und Prüfung."""
import re
import threading
from urllib.parse import urlsplit

from psycopg.types.json import Jsonb

from core import ApiError, db, q

TEST_SMTP_HOST = "mailpit"            # mitgelieferter Testserver aus compose.yaml

DEFAULTS = {
    "title": "Minigolf Statistik",
    "short_title": "Minigolf",
    "subtitle": "Ergebnisse, Rekorde und Entwicklung",
    "welcome": "Runden erfassen, Entwicklung verfolgen und Ergebnisse mit Mitspielern teilen.",
    "color_primary": "#0f2f5f",
    "color_accent": "#c9982b",
    "imprint_url": "",
    "privacy_url": "",
    "public_url": "",
    "registration_enabled": False,
    "members_add_courses": False,
    "session_days": 60,
    "smtp_host": TEST_SMTP_HOST,
    "smtp_port": 1025,
    "smtp_security": "none",
    "smtp_user": "",
    "smtp_password": "",
    "mail_from": "minigolf@localhost",
    "mail_from_name": "",
}
PUBLIC = ("title", "short_title", "subtitle", "welcome", "color_primary", "color_accent", "imprint_url", "privacy_url",
          "registration_enabled", "members_add_courses")
MAX_LEN = {"title": 60, "short_title": 14, "subtitle": 100, "welcome": 300}
REQUIRED = {"title": "Der Titel", "short_title": "Der Kurztitel", "smtp_host": "Der SMTP-Server", "mail_from": "Die Absenderadresse"}
EMAIL_RE = re.compile(r"[^@\s<>\"',;:()\[\]\\]+@[a-z0-9-]+(\.[a-z0-9-]+)*", re.I)

_cache = None
_lock = threading.Lock()


def load():
    global _cache
    with _lock:
        if _cache is None:
            stored = {r["key"]: r["value"] for r in q("SELECT key, value FROM settings")}
            _cache = {**DEFAULTS, **{k: v for k, v in stored.items() if k in DEFAULTS}}
        return _cache


def get(key):
    return load()[key]


def public(_=None):
    return {k: get(k) for k in PUBLIC}


def admin_view(_=None):
    """Alle Einstellungen; das SMTP-Passwort verlässt den Server nie."""
    s = dict(load())
    s["smtp_password_set"] = bool(s.pop("smtp_password"))
    s["test_smtp"] = s["smtp_host"] == TEST_SMTP_HOST
    s["defaults"] = {k: DEFAULTS[k] for k in ("color_primary", "color_accent")}
    s["test_smtp_defaults"] = {k: DEFAULTS[k] for k in ("smtp_host", "smtp_port", "smtp_security", "smtp_user", "mail_from")}
    return s


def _clean(key, value):
    default = DEFAULTS[key]
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise ApiError(400, f"Ungültiger Wert für {key}")
        return value
    if isinstance(default, int):
        lo, hi, label = (1, 365, "Die Dauer der Anmeldung") if key == "session_days" else (1, 65535, "Der SMTP-Port")
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = 0
        if not lo <= value <= hi:
            raise ApiError(400, f"{label} muss zwischen {lo} und {hi} liegen")
        return value
    value = str(value or "")
    if key == "smtp_password":
        return value
    value = " ".join(value.split())
    if not value and key in REQUIRED:
        raise ApiError(400, f"{REQUIRED[key]} fehlt")
    if len(value) > MAX_LEN.get(key, 200):
        raise ApiError(400, f"Eingabe zu lang (max. {MAX_LEN.get(key, 200)} Zeichen): {value[:30]} …")
    if key.startswith("color_") and not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ApiError(400, "Farben bitte als sechsstelligen Hexwert angeben, z. B. #0f2f5f")
    if key.endswith("_url") and value:
        u = urlsplit(value)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise ApiError(400, f"Adresse bitte vollständig mit https:// angeben: {value}")
        if key == "public_url":
            value = f"{u.scheme}://{u.netloc}"
    if key == "smtp_security" and value not in ("none", "starttls", "ssl"):
        raise ApiError(400, "Ungültige Verschlüsselung")
    if key == "smtp_host" and not re.fullmatch(r"[A-Za-z0-9.:-]+", value):
        raise ApiError(400, "Der Name des SMTP-Servers ist ungültig")
    if key == "mail_from" and not EMAIL_RE.fullmatch(value):
        raise ApiError(400, "Die Absenderadresse ist keine gültige E-Mail-Adresse")
    return value


def update(body):
    """Nur übermittelte Werte ändern. Ein leeres SMTP-Passwort bedeutet: unverändert (Löschen mit null)."""
    global _cache
    changes = {}
    for key, value in body.items():
        if key not in DEFAULTS or (key == "smtp_password" and value == ""):
            continue
        changes[key] = _clean(key, value)
    new = {**load(), **changes}
    if new["registration_enabled"] and not new["public_url"]:
        raise ApiError(400, "Für die Registrierung wird die Adresse der App benötigt, damit die Links in E-Mails stimmen")
    with db() as conn:
        for key, value in changes.items():
            conn.execute("INSERT INTO settings(key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                         (key, Jsonb(value)))
    with _lock:
        _cache = None
    return admin_view()


def manifest(_=None):
    """Web-App-Manifest mit den eingestellten Namen und Farben."""
    s = load()
    return {"name": s["title"], "short_name": s["short_title"], "lang": "de", "start_url": "/#entry", "scope": "/",
            "display": "standalone", "orientation": "portrait", "background_color": s["color_primary"], "theme_color": s["color_primary"],
            "icons": [{"src": f"/icons/{n}", "sizes": z, "type": "image/png"} for n, z in
                      (("icon-192.png", "192x192"), ("icon-512.png", "512x512"), ("apple-touch-icon.png", "180x180"))]}
