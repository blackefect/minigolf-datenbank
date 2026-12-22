#!/usr/bin/env python3
"""API-Tests gegen eine laufende Testumgebung mit mitgeliefertem SMTP-Testserver (nie gegen die echten Daten!).

    MINIGOLF_TEST_URL=http://127.0.0.1:18080 MINIGOLF_TEST_ADMIN=<E-Mail> MINIGOLF_TEST_PASSWORD=<Passwort> python3 tests/test_api.py
"""
import json
import os
import re
import secrets
import time
import unittest
import urllib.error
import urllib.request

URL = os.environ["MINIGOLF_TEST_URL"]
ADMIN, PASSWORD = os.environ["MINIGOLF_TEST_ADMIN"], os.environ["MINIGOLF_TEST_PASSWORD"]
RUN = secrets.token_hex(3)


class Client:
    """Ein Browser mit eigener Sitzung."""

    def __init__(self):
        self.cookie = None

    def __call__(self, method, path, body=None, expect=200):
        req = urllib.request.Request(f"{URL}/api/{path}", method=method, data=json.dumps(body or {}).encode() if method in ("POST", "PUT") else None)
        if self.cookie:
            req.add_header("Cookie", self.cookie)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                status, data, header = r.status, json.load(r), r.headers.get("Set-Cookie")
        except urllib.error.HTTPError as e:
            with e:
                status, data, header = e.code, json.load(e), None
        if header:
            self.cookie = header.split(";")[0]
        assert status == expect, f"{method} {path}: {status} statt {expect}: {data}"
        return data


admin = Client()
admin("POST", "login", {"email": ADMIN, "password": PASSWORD})


_seen = set()


def mail_token(to, kind, tries=40):
    """Token aus der neuesten noch nicht verwendeten Nachricht an diese Adresse."""
    for _ in range(tries):
        for m in admin("GET", "mail/inbox"):
            found = m["to"] == to and re.search(rf"#{kind}=([\w-]+)", m["text"])
            if found and found[1] not in _seen:
                _seen.add(found[1])
                return found[1]
        time.sleep(.1)
    raise AssertionError(f"Keine Nachricht {kind} an {to}")


def new_user(name, password="geheim-123"):
    c, email = Client(), f"{name.lower()}-{RUN}@example.org"
    user_id = admin("POST", "users", {"email": email, "name": name, "role": "member"})["id"]
    c.user = c("POST", "password/reset", {"token": mail_token(email, "password"), "password": password})
    assert c.user["id"] == user_id
    c.email, c.pid = email, c.user["player_id"]
    return c


def ids(rows):
    return {r["id"] for r in rows}


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        admin("PUT", "settings", {"public_url": URL, "registration_enabled": True, "members_add_courses": True})
        cls.anna, cls.ben, cls.cem = new_user("Anna"), new_user("Ben"), new_user("Cem")
        cls.course = admin("POST", "courses", {"name": f"Testplatz {RUN}", "holes": 3})["id"]
        cls.ra = cls.play(cls.anna, [cls.anna.pid], [1, 2, 3])[0]
        cls.rb = cls.play(cls.ben, [cls.ben.pid], [2, 2, 2])[0]

    @classmethod
    def play(cls, c, pids, strokes, expect=200, **extra):
        r = c("POST", "rounds", {"course_id": cls.course, "played_on": "2026-05-01", "players": [{"player_id": p, "strokes": strokes} for p in pids], **extra}, expect)
        return r.get("ids")

    def test_registration(self):
        c, email = Client(), f"dora-{RUN}@example.org"
        reg = {"email": email.upper(), "name": "Dora", "password": "geheim-123"}
        c("POST", "register", {**reg, "email": "keine-adresse"}, 400)
        c("POST", "register", {**reg, "password": "kurz"}, 400)
        self.assertEqual(c("POST", "register", reg)["email"], email)
        c("POST", "login", reg, 401)                                                 # erst nach Bestätigung
        token = mail_token(email, "confirm")
        c("POST", "register/confirm", {"token": token, "password": "falsch-1234"}, 400)
        user = c("POST", "register/confirm", {"token": token, "password": reg["password"]})
        self.assertEqual((user["email"], user["role"], user["player"]), (email, "member", "Dora"))
        self.assertEqual(c("GET", "rounds"), [])
        self.assertEqual([p["name"] for p in c("GET", "players")], ["Dora"])
        Client()("POST", "register/confirm", {"token": token, "password": reg["password"]}, 400)   # nur einmal gültig
        self.assertEqual(Client()("POST", "register", reg), {"ok": True, "email": email})            # verrät kein vorhandenes Konto
        c("POST", "me/delete", {"password": "falsch-1234"}, 400)
        c("POST", "me/delete", {"password": reg["password"]})
        c("GET", "me", None, 401)

    def test_password_reset(self):
        email = self.cem.email
        self.assertEqual(Client()("POST", "password/forgot", {"email": f"niemand-{RUN}@example.org"}), {"ok": True})
        Client()("POST", "password/forgot", {"email": email})
        token = mail_token(email, "password")
        fresh = Client()
        fresh("POST", "password/reset", {"token": token, "password": "neues-passwort"})
        self.cem("GET", "me", None, 401)                                             # alte Sitzung beendet
        self.cem("POST", "login", {"email": email, "password": "geheim-123"}, 401)
        self.cem("POST", "login", {"email": email, "password": "neues-passwort"})

    def test_change_email(self):
        eva = new_user("Eva")
        new = f"eva-neu-{RUN}@example.org"
        eva("PUT", "me/email", {"email": new, "password": "falsch-1234"}, 400)
        eva("PUT", "me/email", {"email": new, "password": "geheim-123"})
        self.assertEqual(eva("GET", "me")["email"], eva.email)
        Client()("POST", "email/confirm", {"token": mail_token(new, "email")})
        self.assertEqual(eva("GET", "me")["email"], new)
        Client()("POST", "login", {"email": eva.email, "password": "geheim-123"}, 401)

    def test_isolation(self):
        """Fremde Daten sind weder lesbar noch änderbar, auch nicht für Admins."""
        for c in (self.ben, admin):
            self.assertNotIn(self.ra, ids(c("GET", "rounds")))
            self.assertEqual(c("GET", f"rounds?player={self.anna.pid}"), [])
            self.assertEqual(c("GET", f"stats?player={self.anna.pid}")["summary"]["rounds"], 0)
            self.assertNotIn(self.anna.pid, ids(c("GET", "players")))
            c("GET", f"rounds/{self.ra}", None, 404)
            c("PUT", f"rounds/{self.ra}", {"kind": "turnier"}, 404)
            c("DELETE", f"rounds/{self.ra}", None, 404)
            c("PUT", f"players/{self.anna.pid}", {"name": "X"}, 404)
            c("DELETE", f"players/{self.anna.pid}?force=1", None, 404)
            c("POST", "shares", {"player_id": self.anna.pid, "email": "x@example.org"}, 403)
            self.play(c, [self.anna.pid], [1, 1, 1], 403)
        self.assertEqual(self.anna("GET", f"rounds/{self.ra}")["record"]["total"], 6)       # Rekord nur aus sichtbaren Runden
        self.assertEqual(ids(self.anna("GET", "rounds")), {self.ra})

    def test_roles(self):
        for method, path in (("GET", "users"), ("GET", "settings"), ("PUT", "settings"), ("GET", "mail/inbox"), ("GET", "mail/log"),
                             ("GET", "registrations"), ("POST", "folders"), ("POST", "users")):
            self.anna(method, path, None, 403)
            Client()(method, path, None, 401)
        s = admin("PUT", "settings", {"smtp_password": "streng-geheim"})
        self.assertTrue(s["smtp_password_set"])
        self.assertNotIn("streng-geheim", json.dumps([s, admin("GET", "settings"), Client()("GET", "config")]))
        admin("PUT", "settings", {"smtp_password": None})
        for bad in ({"title": ""}, {"color_primary": "red;}"}, {"smtp_port": 0}, {"public_url": "javascript:alert(1)"}, {"mail_from": "a\nb@c.de"}):
            admin("PUT", "settings", bad, 400)

    def test_share_with_person(self):
        fay, gil = new_user("Fay"), new_user("Gil")
        rid = self.play(fay, [fay.pid], [1, 1, 2])[0]
        fay("POST", "shares", {"player_id": fay.pid, "email": gil.email})
        fay("POST", "shares", {"player_id": fay.pid, "email": gil.email}, 409)
        self.assertEqual(gil("GET", "rounds"), [])                                    # noch nicht angenommen
        offer = gil("GET", "sharing")["received"][0]
        self.ben("POST", f"shares/{offer['id']}/accept", None, 404)
        gil("POST", f"shares/{offer['id']}/accept")
        self.assertEqual(ids(gil("GET", "rounds")), {rid})
        self.assertEqual(gil("GET", f"rounds/{rid}")["total"], 4)
        gil("DELETE", f"rounds/{rid}", None, 404)
        self.play(gil, [fay.pid], [1, 1, 1], 403)
        fay("PUT", f"shares/{offer['id']}", {"can_enter": True})
        self.play(gil, [fay.pid, gil.pid], [1, 1, 1])
        self.assertEqual(len(fay("GET", "rounds")), 2)
        fay("DELETE", f"shares/{offer['id']}")
        self.assertNotIn(rid, ids(gil("GET", "rounds")))

    def test_groups(self):
        hal, ida, jo = new_user("Hal"), new_user("Ida"), new_user("Jo")
        rh, ri = self.play(hal, [hal.pid], [3, 3, 3])[0], self.play(ida, [ida.pid], [2, 3, 3])[0]
        gid = hal("POST", "groups", {"name": "Montagsrunde"})["id"]
        hal("POST", f"groups/{gid}/invite", {"email": ida.email})
        code = mail_token(ida.email, "join")
        self.assertEqual(ida("GET", f"groups/preview?code={code}")["name"], "Montagsrunde")
        ida("POST", "groups/join", {"code": code})
        jo("POST", "shares", {"player_id": jo.pid, "group_id": gid}, 404)                   # kein Mitglied
        hal("POST", "shares", {"player_id": hal.pid, "group_id": gid})
        self.assertEqual(ids(ida("GET", "rounds")), {ri, rh})
        self.assertEqual(ids(hal("GET", "rounds")), {rh})                                # Ida teilt (noch) nicht
        self.assertEqual(jo("GET", "rounds"), [])
        ida("DELETE", f"groups/{gid}", None, 403)
        ida("DELETE", f"groups/{gid}/members/{hal.user['id']}", None, 403)
        ida("POST", "shares", {"player_id": ida.pid, "group_id": gid})
        hal("DELETE", f"groups/{gid}/members/{ida.user['id']}")
        self.assertEqual(ids(hal("GET", "rounds")), {rh})
        self.assertEqual(ids(ida("GET", "rounds")), {ri})
        hal("POST", f"groups/{gid}/code")
        ida("POST", "groups/join", {"code": code}, 404)                                  # alter Link ungültig

    def test_tournament(self):
        kim, lea = new_user("Kim"), new_user("Lea")
        guest = kim("POST", "players", {"name": "Oma"})["id"]
        t = {"name": "Testcup", "course_id": self.course, "played_on": "2026-06-01", "round_count": 2}
        kim("POST", "tournaments", {**t, "player_ids": [kim.pid, lea.pid]}, 403)
        lea("POST", "shares", {"player_id": lea.pid, "email": kim.email, "can_enter": True})
        kim("POST", f"shares/{kim('GET', 'sharing')['received'][0]['id']}/accept")
        tid = kim("POST", "tournaments", {**t, "player_ids": [kim.pid, lea.pid, guest]})["id"]
        play = lambda c, pids, s, n, e=200: self.play(c, pids, s, e, tournament_id=tid, tournament_round=n, played_on="2026-06-01")
        rk = play(kim, [kim.pid, lea.pid, guest], [2, 2, 2], 1)
        play(kim, [kim.pid], [2, 2, 2], 1, 409)
        self.ben("GET", f"tournaments/{tid}", None, 404)
        full = lea("GET", f"tournaments/{tid}")
        self.assertEqual([(x["place"], x["total"]) for x in full["standings"]], [(1, 6)] * 3)
        self.assertEqual(lea("GET", f"rounds/{rk[0]}")["player"], "Kim")                   # Turnierrunde für Teilnehmer sichtbar …
        self.assertEqual(ids(lea("GET", "rounds")), {rk[1]})                             # … aber nicht in der eigenen Statistik
        lea("PUT", f"tournaments/{tid}", {**t, "player_ids": [lea.pid]}, 404)
        lea("DELETE", f"tournaments/{tid}", None, 404)
        self.assertEqual(len(lea("GET", "tournaments")[0]["results"]), 3)
        kim("DELETE", f"tournaments/{tid}")
        self.assertEqual(len(kim("GET", "rounds")), 3)

    def test_hand_over_player(self):
        """Admin übergibt einen verwalteten Spieler an ein Konto; Ergebnisse werden zusammengeführt."""
        pid = admin("POST", "players", {"name": f"Mia {RUN}"})["id"]
        rid = self.play(admin, [pid], [1, 2, 2])[0]
        mia = new_user(f"Mia {RUN}".replace(" ", ""))
        mia("PUT", f"players/{mia.pid}", {"name": f"Mia {RUN}"})
        own = self.play(mia, [mia.pid], [3, 2, 2])[0]
        admin("PUT", f"users/{mia.user['id']}", {"player_id": pid})
        self.assertEqual(ids(mia("GET", "rounds")), {rid, own})
        self.assertEqual(mia("GET", "me")["player_id"], pid)
        self.assertIn(rid, ids(admin("GET", "rounds")))                                   # selbst erfasst, bleibt sichtbar
        self.assertNotIn(own, ids(admin("GET", "rounds")))
        later = self.play(mia, [pid], [1, 1, 1])[0]
        self.assertNotIn(later, ids(admin("GET", "rounds")))
        admin("DELETE", f"users/{mia.user['id']}")
        self.assertNotIn(rid, ids(admin("GET", "rounds")))

    def test_courses(self):
        c = self.anna("POST", "courses", {"name": f"Annas Platz {RUN}", "holes": 2, "hole_names": ["Brücke", ""]})
        self.ben("PUT", f"courses/{c['id']}", {"name": "X", "holes": 2}, 403)
        self.ben("DELETE", f"courses/{c['id']}", None, 403)
        self.ben("POST", "rounds", {"course_id": c["id"], "player_id": self.ben.pid, "strokes": [1, 2]})
        self.anna("DELETE", f"courses/{c['id']}?force=1", None, 409)
        admin("PUT", "settings", {"members_add_courses": False})
        self.anna("POST", "courses", {"name": "Nein", "holes": 2}, 403)
        admin("PUT", "settings", {"members_add_courses": True})
        admin("DELETE", f"courses/{c['id']}?force=1")

    def test_bad_input(self):
        for body in ({"course_id": self.course, "player_id": self.anna.pid, "strokes": [1, 2]},
                     {"course_id": self.course, "player_id": self.anna.pid, "strokes": [1, 2, 8]},
                     {"course_id": "x"}, {"course_id": self.course, "player_id": self.anna.pid, "strokes": [1, 2, 3], "played_on": "gestern"}):
            self.anna("POST", "rounds", body, 400)
        self.anna("GET", "rounds?player=1%27", None, 400)
        self.anna("GET", "rounds?from=x", None, 400)
        self.anna("POST", "import/handwriting", {"image": "data:image/png;base64,AAAA", "holes": 18}, 400)
        self.anna("GET", "gibtsnicht", None, 404)


class LoginLimit(unittest.TestCase):
    def test_limit(self):
        c, body = Client(), {"email": f"zoe-{RUN}@example.org", "password": "falsch-1234"}
        for _ in range(6):
            c("POST", "login", body, 401)
        c("POST", "login", body, 429)


if __name__ == "__main__":
    unittest.main(verbosity=1)
