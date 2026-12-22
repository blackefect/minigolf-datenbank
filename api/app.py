#!/usr/bin/env python3
"""HTTP-Server der Minigolf-API (läuft hinter nginx): Routen, Rechte, Sitzungen."""
import json
import os
import re
import sys
import traceback
from datetime import date
from decimal import Decimal
from getpass import getpass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import psycopg

import accounts
import atlas
import courses
import imports
import mail
import players
import rounds
import settings
import sharing
import stats
import tournaments
from core import ApiError, init_db, pool, request

HOST = os.environ.get("MINIGOLF_HOST", "127.0.0.1")
PORT = int(os.environ.get("MINIGOLF_PORT", "8081"))
MAX_BODY = 25 * 1024 * 1024
COOKIE = "mg_session"

# (Methode, Pfad unter /api/, Funktion, Mindestrolle); None = ohne Anmeldung.
# Die Rolle regelt nur, was jemand grundsätzlich darf. Auf welche Daten, prüfen die Funktionen selbst.
ROUTES = [(m, re.compile("/api/" + p), fn, role) for m, p, fn, role in [
    ("GET", r"config", settings.public, None),
    ("GET", r"manifest", settings.manifest, None),
    ("POST", r"login", accounts.login, None),
    ("POST", r"register", accounts.register, None),
    ("POST", r"register/confirm", accounts.confirm_registration, None),
    ("POST", r"password/forgot", accounts.forgot_password, None),
    ("POST", r"password/reset", accounts.reset_password, None),
    ("POST", r"email/confirm", accounts.confirm_email, None),

    ("POST", r"logout", accounts.logout, "guest"),
    ("GET", r"me", accounts.me, "guest"),
    ("PUT", r"me", accounts.update_me, "guest"),
    ("PUT", r"me/password", accounts.change_password, "guest"),
    ("PUT", r"me/email", accounts.change_email, "guest"),
    ("POST", r"me/delete", accounts.delete_me, "guest"),

    ("GET", r"sharing", sharing.overview, "guest"),
    ("POST", r"shares", sharing.add_share, "member"),
    ("PUT", r"shares/(\d+)", sharing.update_share, "member"),
    ("POST", r"shares/(\d+)/accept", sharing.accept_share, "guest"),
    ("DELETE", r"shares/(\d+)", sharing.delete_share, "guest"),
    ("POST", r"groups", sharing.add_group, "member"),
    ("GET", r"groups/preview", sharing.preview_group, "guest"),
    ("POST", r"groups/join", sharing.join_group, "guest"),
    ("PUT", r"groups/(\d+)", sharing.update_group, "member"),
    ("DELETE", r"groups/(\d+)", sharing.delete_group, "member"),
    ("POST", r"groups/(\d+)/code", sharing.renew_code, "member"),
    ("GET", r"groups/(\d+)/candidates", sharing.find_candidates, "member"),
    ("POST", r"groups/(\d+)/invite", sharing.invite_to_group, "member"),
    ("POST", r"groups/invites/(\d+)/accept", sharing.accept_invite, "guest"),
    ("DELETE", r"groups/invites/(\d+)", sharing.delete_invite, "guest"),
    ("DELETE", r"groups/(\d+)/members/(\d+)", sharing.remove_member, "guest"),

    ("GET", r"players", players.list_players, "guest"),
    ("GET", r"players/unlinked", players.list_unlinked, "admin"),
    ("DELETE", r"players/unlinked/(\d+)", players.delete_unlinked, "admin"),

    ("GET", r"atlas", atlas.search, "member"),
    ("POST", r"atlas", atlas.add, "member"),

    ("GET", r"courses", courses.list_courses, "guest"),
    ("POST", r"courses", courses.add_course, "member"),
    ("PUT", r"courses/(\d+)", courses.update_course, "member"),
    ("DELETE", r"courses/(\d+)", courses.delete_course, "member"),
    ("GET", r"folders", courses.list_folders, "guest"),
    ("POST", r"folders", courses.add_folder, "admin"),
    ("PUT", r"folders/(\d+)", courses.update_folder, "admin"),
    ("DELETE", r"folders/(\d+)", courses.delete_folder, "admin"),

    ("GET", r"rounds", rounds.list_rounds, "guest"),
    ("POST", r"rounds", rounds.add_round, "member"),
    ("GET", r"rounds/(\d+)", rounds.get_round, "guest"),
    ("PUT", r"rounds/(\d+)", rounds.update_round, "member"),
    ("DELETE", r"rounds/(\d+)", rounds.delete_round, "member"),
    ("GET", r"stats", stats.stats, "guest"),

    ("GET", r"tournaments", tournaments.list_tournaments, "guest"),
    ("POST", r"tournaments", tournaments.add_tournament, "member"),
    ("GET", r"tournaments/(\d+)", tournaments.get_tournament, "guest"),
    ("PUT", r"tournaments/(\d+)", tournaments.update_tournament, "member"),
    ("DELETE", r"tournaments/(\d+)", tournaments.delete_tournament, "member"),

    ("POST", r"import/link", imports.read_result_link, "member"),
    ("POST", r"import/screenshot", imports.read_screenshot, "member"),
    ("POST", r"import/handwriting", imports.read_handwriting, "member"),
    ("POST", r"import/result", imports.import_result, "member"),
    ("POST", r"import/bulk", imports.import_bulk, "member"),

    ("GET", r"users", accounts.list_users, "admin"),
    ("POST", r"users", accounts.add_user, "admin"),
    ("PUT", r"users/(\d+)", accounts.update_user, "admin"),
    ("DELETE", r"users/(\d+)", accounts.delete_user, "admin"),
    ("GET", r"registrations", accounts.list_registrations, "admin"),
    ("POST", r"registrations/(\d+)/approve", accounts.approve_registration, "admin"),
    ("DELETE", r"registrations/(\d+)", accounts.delete_registration, "admin"),
    ("GET", r"settings", settings.admin_view, "admin"),
    ("PUT", r"settings", settings.update, "admin"),
    ("POST", r"mail/test", mail.test_mail, "admin"),
    ("GET", r"mail/log", mail.log, "admin"),
    ("GET", r"mail/inbox", mail.inbox, "admin"),
]]


def to_json(o):
    if isinstance(o, Decimal):
        return float(o)
    if isinstance(o, date):                      # schließt datetime ein
        return o.isoformat()
    raise TypeError(type(o).__name__)


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "minigolf", ""

    def _cookie(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            key, _, value = part.strip().partition("=")
            if key == COOKIE and value:
                return value
        return None

    def _send(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False, default=to_json).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        token = request.set_cookie
        if token is not None:
            age = settings.get("session_days") * 86400 if token else 0
            secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
            self.send_header("Set-Cookie", f"{COOKIE}={token}; Path=/; Max-Age={age}; HttpOnly; SameSite=Lax{secure}")
        self.end_headers()
        self.wfile.write(data)

    def _authorize(self, role):
        token = self._cookie()
        user = token and accounts.session_user(token)
        if not user:
            raise ApiError(401, "Bitte anmelden")
        if accounts.ROLES[user["role"]] < accounts.ROLES[role]:
            raise ApiError(403, "Dafür fehlt die Berechtigung")
        request.user, request.token_hash = user, accounts.sha(token)

    def _params(self, query):
        """GET/DELETE: Query-Parameter, sonst JSON-Objekt."""
        if self.command in ("GET", "DELETE"):
            return {k: v[0] for k, v in parse_qs(query).items()}
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ApiError(413, "Anfrage zu groß")
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise ApiError(400, "Ungültige Anfrage")
        return body

    def _handle(self):
        path, _, query = self.path.partition("?")
        for method, pattern, fn, role in ROUTES:
            m = method == self.command and pattern.fullmatch(path.rstrip("/"))
            if m:
                if role:
                    self._authorize(role)
                return fn(self._params(query), *m.groups())
        raise ApiError(404, "Nicht gefunden")

    def _dispatch(self):
        request.user = request.token_hash = request.set_cookie = None
        request.ip = self.headers.get("X-Real-IP") or self.client_address[0]
        try:
            status, payload = 200, self._handle()
        except ApiError as e:
            status, payload = e.status, {"error": str(e), **e.data}
        except (psycopg.DataError, psycopg.IntegrityError) as e:
            print("Datenbank:", type(e).__name__, e, flush=True)
            status, payload = 400, {"error": "Die Eingabe konnte nicht gespeichert werden"}
        except Exception:
            traceback.print_exc()
            status, payload = 500, {"error": "Unerwarteter Fehler auf dem Server"}
        try:
            self._send(status, payload)
        except (BrokenPipeError, ConnectionResetError):
            pass                                 # Browser hat die Anfrage abgebrochen

    do_GET = do_POST = do_PUT = do_DELETE = _dispatch

    def log_message(self, fmt, *args):
        print(f"{getattr(request, 'ip', self.client_address[0])} {fmt % args}", flush=True)


def set_user(args):
    """Notzugang: python app.py set-user <E-Mail oder Benutzername> <admin|member|guest>; fragt nach dem Passwort (oder MINIGOLF_NEW_PASSWORD)."""
    if len(args) != 2:
        raise SystemExit("Aufruf: python app.py set-user <E-Mail oder Benutzername> <admin|member|guest>")
    password = os.environ.get("MINIGOLF_NEW_PASSWORD")
    if not password:
        if not sys.stdin.isatty():
            raise SystemExit("Kein Passwort angekommen. Bitte in einem Terminal starten oder MINIGOLF_NEW_PASSWORD setzen.")
        password = getpass("Neues Passwort (mindestens 8 Zeichen, Eingabe bleibt unsichtbar): ")
        if getpass("Passwort wiederholen: ") != password:
            raise SystemExit("Die Passwörter stimmen nicht überein. Es wurde nichts geändert.")
    try:
        accounts.cli_set_user(*args, password)
    except ApiError as e:
        raise SystemExit(f"{e}. Es wurde nichts geändert.") from None


def main():
    init_db()
    if sys.argv[1:2] == ["set-user"]:
        with pool:
            return set_user(sys.argv[2:])
    env = {k: os.environ.get(f"INITIAL_ADMIN_{k}", "") for k in ("USER", "PASSWORD", "NAME")}
    try:
        login = accounts.create_initial_admin(env["USER"], env["PASSWORD"], env["NAME"])
        if login:
            print(f"Erstes Admin-Konto {login} angelegt.", flush=True)
    except ApiError as e:
        print(f"Erstes Admin-Konto nicht angelegt, INITIAL_ADMIN_… in .env prüfen: {e}", flush=True)
    atlas.start()
    print(f"Minigolf-API auf http://{HOST}:{PORT}", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
