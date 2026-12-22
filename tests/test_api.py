#!/usr/bin/env python3
"""API-Tests gegen eine laufende Testumgebung mit mitgeliefertem SMTP-Testserver (nie gegen die echten Daten!).

    MINIGOLF_TEST_URL=http://127.0.0.1:18080 MINIGOLF_TEST_ADMIN=<E-Mail> MINIGOLF_TEST_PASSWORD=<Passwort> python3 tests/test_api.py

Je Stunde sind nur wenige Registrierungen erlaubt; vor einer Wiederholung die API der Testumgebung neu starten.
"""
import json
import os
import re
import secrets
import time
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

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


def new_name_user(name, password="geheim-123", **extra):
    """Konto ohne E-Mail-Adresse, vom Admin angelegt."""
    c, username = Client(), f"{re.sub('[^a-z]', '', name.lower())[:12]}{len(_seen)}-{RUN}"
    _seen.add(username)
    admin("POST", "users", {"username": username, "password": password, "name": name, "role": "member", **extra})
    c.user = c("POST", "login", {"email": username, "password": password})
    c.username, c.pid = username, c.user["player_id"]
    return c


def group_of(owner, *others):
    """Gruppe gründen und die anderen über den Einladungslink beitreten lassen."""
    gid = owner("POST", "groups", {"name": "Runde"})["id"]
    code = next(g["invite_code"] for g in owner("GET", "sharing")["groups"] if g["id"] == gid)
    for c in others:
        c("POST", "groups/join", {"code": code})
    return gid


def ids(rows):
    return {r["id"] for r in rows}


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        admin("PUT", "settings", {"public_url": URL, "registration_enabled": True, "members_add_courses": True})
        cls.anna, cls.ben, cls.cem = new_name_user("Anna"), new_name_user("Ben"), new_user("Cem")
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
            self.play(c, [self.anna.pid], [1, 1, 1], 403)
        self.assertEqual(self.anna("GET", f"rounds/{self.ra}")["record"]["total"], 6)       # Rekord nur aus sichtbaren Runden
        self.assertEqual(ids(self.anna("GET", "rounds")), {self.ra})

    def test_roles(self):
        for method, path in (("GET", "users"), ("GET", "settings"), ("PUT", "settings"), ("GET", "mail/inbox"), ("GET", "mail/log"),
                             ("GET", "registrations"), ("POST", "folders"), ("POST", "users"), ("GET", "players/unlinked"),
                             ("DELETE", "players/unlinked/1")):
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
        fay("POST", "shares", {"to": gil.email})
        fay("POST", "shares", {"to": gil.email}, 409)
        fay("POST", "shares", {"to": fay.email}, 400)
        fay("POST", "shares", {"to": ""}, 400)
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
        """Eine Gruppe beginnt leer; Mitglieder sehen voneinander nur, was dort eingetragen ist, und verlieren das mit dem Austritt."""
        hal, ida, jo = new_user("Hal"), new_user("Ida"), new_user("Jo")
        rh, ri = self.play(hal, [hal.pid], [3, 3, 3])[0], self.play(ida, [ida.pid], [2, 3, 3])[0]
        gid = hal("POST", "groups", {"name": "Montagsrunde"})["id"]
        hal("POST", f"groups/{gid}/invite", {"email": ida.email})
        hal("POST", f"groups/{gid}/invite", {"email": hal.email}, 409)
        code = mail_token(ida.email, "join")
        self.assertEqual(ida("GET", f"groups/preview?code={code}")["name"], "Montagsrunde")
        self.play(ida, [ida.pid], [1, 1, 3], 404, group_id=gid)                            # eingeladen, noch nicht beigetreten
        ida("POST", "groups/join", {"code": code})
        for c, other in ((hal, ida), (ida, hal)):
            self.assertEqual((c("GET", f"rounds?team={gid}"), c("GET", f"rounds?player={other.pid}")), ([], []))        # frühere Runden bleiben privat
            self.assertEqual(c("GET", f"stats?team={gid}")["summary"]["rounds"], 0)
            self.assertEqual({p["id"]: (p["access"], p["can_enter"], p["group_ids"]) for p in c("GET", "players")},
                             {c.pid: ("own", True, [gid]), other.pid: ("group", False, [gid])})
        ida("GET", f"rounds/{rh}", None, 404)
        ida("POST", f"groups/{gid}/invite", {"email": jo.email}, 403)                      # einladen und den Link sehen kann nur die Leitung
        self.assertEqual([(g["invite_code"], g["invites"]) for g in ida("GET", "sharing")["groups"]], [(None, [])])

        self.play(ida, [ida.pid, hal.pid], [1, 1, 2], 403)                                 # für andere nur in der Gruppe
        self.play(ida, [jo.pid], [1, 1, 2], 403, group_id=gid)
        self.play(jo, [jo.pid], [1, 1, 2], 404, group_id=gid)
        both = self.play(ida, [ida.pid, hal.pid], [1, 1, 2], group_id=gid)                  # Ida trägt für beide ein
        mine = self.play(hal, [hal.pid], [2, 2, 1])[0]                                    # privat, obwohl in der Gruppe
        for c in (hal, ida):
            self.assertEqual(ids(c("GET", f"rounds?team={gid}")), set(both))
            st = c("GET", f"stats?team={gid}")
            self.assertEqual((st["summary"]["rounds"], {p["player_id"] for p in st["players"]}), (2, {hal.pid, ida.pid}))
        self.assertEqual(ids(hal("GET", f"rounds?player={hal.pid}")), {rh, both[1], mine})      # zählt auch in der eigenen Statistik
        self.assertEqual(ids(ida("GET", f"rounds?player={hal.pid}")), {both[1]})
        self.assertEqual(ids(ida("GET", f"rounds?player={ida.pid}&team={gid}")), {both[0]})
        r = ida("GET", f"rounds/{both[1]}")
        self.assertEqual((r["group_name"], r["own"]["rounds"], r["own"]["best"], [m["player"] for m in r["mates"]]), ("Montagsrunde", 1, 4, ["Ida"]))
        self.assertEqual(hal("GET", f"rounds/{both[1]}")["own"]["rounds"], 3)               # Hals Rang kennt alle seine Runden, Idas Sicht nur eine
        self.assertEqual((jo("GET", f"rounds?team={gid}"), jo("GET", "rounds")), ([], []))
        ida("DELETE", f"rounds/{mine}", None, 404)
        ida("PUT", f"rounds/{both[1]}", {"kind": "turnier"})
        ida("DELETE", f"groups/{gid}", None, 403)
        ida("DELETE", f"groups/{gid}/members/{hal.user['id']}", None, 403)

        hal("DELETE", f"groups/{gid}/members/{ida.user['id']}")
        self.assertEqual(ids(hal("GET", "rounds")), {rh, both[1], mine})
        self.assertEqual((ids(ida("GET", "rounds")), ida("GET", f"rounds/{both[0]}")["group_name"]), ({ri, both[0]}, None))
        self.assertEqual(ids(hal("GET", f"rounds?team={gid}")), {both[1]})
        ida("DELETE", f"rounds/{both[1]}", None, 404)                                    # nach dem Austritt auch selbst Erfasstes nicht mehr
        self.play(ida, [hal.pid], [1, 1, 1], 404, group_id=gid)
        hal("POST", f"groups/{gid}/code")
        ida("POST", "groups/join", {"code": code}, 404)                                  # alter Link ungültig
        hal("DELETE", f"groups/{gid}")
        self.assertEqual(ids(hal("GET", "rounds")), {rh, both[1], mine})                    # Runden bleiben beim Spieler

    def test_duplicates(self):
        """Gleicher Spieler, Tag, Platz und gleiches Ergebnis: nur nach Rückfrage; Private Runden anderer werden dabei nicht verraten."""
        ole, pam = new_name_user("Ole"), new_name_user("Pam")
        first = self.play(ole, [ole.pid], [1, 2, 3])[0]
        ask = lambda strokes, c=ole, pids=None, **extra: c("POST", "rounds", {"course_id": self.course, "played_on": "2026-05-01", **extra,
                                                       "players": [{"player_id": p, "strokes": strokes} for p in pids or [c.pid]]}, 409)["duplicates"]
        self.assertEqual([(d["id"], d["player"], d["total"], d["same_holes"]) for d in ask([1, 2, 3])], [(first, "Ole", 6, True)])
        self.assertEqual([d["same_holes"] for d in ask([3, 2, 1])], [False])                 # gleiche Summe, andere Bahnen
        self.assertEqual(len(ask([1, 2, 3], allow_duplicate="ja")), 1)                     # nur ein echtes true zählt
        self.assertEqual(ids(ole("GET", "rounds")), {first})
        self.play(ole, [ole.pid], [1, 2, 3], played_on="2026-05-02")                       # anderer Tag, anderes Ergebnis, andere Anlage, andere Person
        self.play(ole, [ole.pid], [1, 2, 4])
        other = admin("POST", "courses", {"name": f"Zweitplatz {RUN}", "holes": 3})["id"]
        self.play(ole, [ole.pid], [1, 2, 3], course_id=other)
        self.play(pam, [pam.pid], [1, 2, 3])
        self.play(ole, [ole.pid], [1, 2, 3], allow_duplicate=True)
        self.assertEqual(len(ole("GET", "rounds")), 5)
        # In der Gruppe: Pams private gleiche Runde bleibt geheim, ihre Gruppenrunde nicht
        gid = group_of(ole, pam)
        self.play(ole, [pam.pid], [1, 2, 3], group_id=gid)
        self.assertEqual([d["player"] for d in ask([1, 2, 3], pids=[pam.pid], group_id=gid)], ["Pam"])
        self.assertEqual(len(ask([1, 2, 3], c=pam)), 2)                                   # sie selbst sieht beide
        # Im Turnier ist dieselbe Summe normal, dieselbe Runde Bahn für Bahn nicht
        tid = ole("POST", "tournaments", {"name": "Dopplung", "course_id": self.course, "played_on": "2026-07-01", "round_count": 4, "player_ids": [ole.pid]})["id"]
        tour = lambda n: dict(played_on="2026-07-01", tournament_id=tid, tournament_round=n)
        self.play(ole, [ole.pid], [1, 2, 3], **tour(1))
        self.play(ole, [ole.pid], [2, 2, 2], **tour(2))
        self.assertEqual([d["same_holes"] for d in ask([1, 2, 3], **tour(3))], [True])
        self.assertEqual(len(ask([2, 1, 3], played_on="2026-07-01")), 2)                   # außerhalb des Turniers zählt wieder die Summe
        # Auch beim Übernehmen eines Ergebnisses; ohne Zustimmung bleibt nichts zurück
        body = {"player_id": ole.pid, "rounds": [{"round": 1, "strokes": [3, 1, 2]}],
                "new_tournament": {"name": "Doppelt importiert", "course_id": self.course, "played_on": "2026-05-01", "round_count": 1}}
        self.assertEqual(len(ole("POST", "import/result", body, 409)["duplicates"]), 2)
        self.assertEqual(len(ole("GET", "tournaments")), 1)
        self.assertEqual(ole("POST", "import/result", {**body, "allow_duplicate": True})["rounds"], [1])
        # Doppelt abgeschickt: von gleichzeitigen Anfragen wird nur eine ohne Rückfrage gespeichert
        def send(_):
            try:
                return len(self.play(ole, [ole.pid], [4, 4, 4], played_on="2026-05-09"))
            except AssertionError:
                return 0
        with ThreadPoolExecutor(6) as ex:
            self.assertEqual(sum(ex.map(send, range(6))), 1)

    def test_group_invitation(self):
        """Vorhandene Spieler einladen: Namen suchen, zustimmen lassen; vorher sieht niemand etwas."""
        una, vic, twin, wim = (new_name_user(n) for n in ("Una", f"Viktor Groß{RUN}", f"Viktor Groß{RUN}", "Wim"))
        rv = self.play(vic, [vic.pid], [1, 2, 3])[0]
        gid = una("POST", "groups", {"name": f"Damen {RUN}"})["id"]
        find = lambda text: una("GET", f"groups/{gid}/candidates?q={quote(text)}")
        self.assertEqual((find("v"), find(f"xyz{RUN}"), find("%")), ([], [], []))
        hits = find(f"vik gross{RUN}")
        self.assertEqual({h["user_id"] for h in hits}, {vic.user["id"], twin.user["id"]})
        self.assertEqual({h["hint"] for h in hits}, {vic.username, twin.username})             # gleiche Namen unterscheidbar
        self.assertEqual({k for h in hits for k in h}, {"user_id", "name", "hint"})
        vic("GET", f"groups/{gid}/candidates?q=una", None, 404)
        vic("POST", f"groups/{gid}/invite", {"user_id": wim.user["id"]}, 404)
        una("POST", f"groups/{gid}/invite", {"user_id": 10 ** 8}, 404)
        una("POST", f"groups/{gid}/invite", {"user_id": una.user["id"]}, 409)
        for c in (vic, twin, wim):
            una("POST", f"groups/{gid}/invite", {"user_id": c.user["id"]})
        self.assertEqual(find("viktor"), [])                                             # schon eingeladen
        self.assertEqual(una("GET", f"rounds?team={gid}"), [])
        invite = {c: c("GET", "sharing")["invited"][0] for c in (vic, twin, wim)}
        self.assertEqual((invite[vic]["name"], invite[vic]["from"]), (f"Damen {RUN}", "Una"))
        self.ben("POST", f"groups/invites/{invite[vic]['id']}/accept", None, 404)
        self.ben("DELETE", f"groups/invites/{invite[vic]['id']}", None, 404)
        self.assertEqual(vic("POST", f"groups/invites/{invite[vic]['id']}/accept")["id"], gid)
        twin("DELETE", f"groups/invites/{invite[twin]['id']}")                            # abgelehnt
        una("DELETE", f"groups/invites/{invite[wim]['id']}")                              # zurückgezogen
        wim("POST", f"groups/invites/{invite[wim]['id']}/accept", None, 404)
        self.assertEqual(una("GET", f"rounds?team={gid}"), [])                            # auch nach dem Beitritt: Früheres bleibt privat
        una("GET", f"rounds/{rv}", None, 404)
        g = una("GET", "sharing")["groups"][0]
        self.assertEqual(({m["name"] for m in g["members"]}, g["invites"]), ({"Una", f"Viktor Groß{RUN}"}, []))
        for c in (twin, wim):
            self.assertEqual((c("GET", "sharing")["groups"], c("GET", "sharing")["invited"]), ([], []))
        # An eine E-Mail-Adresse: Wer dort ein Konto hat, findet die Einladung auch in der App
        una("POST", f"groups/{gid}/invite", {"email": self.cem.email})
        self.assertEqual(una("GET", "sharing")["groups"][0]["invites"][0]["to"], self.cem.email)
        self.cem("POST", "groups/join", {"code": mail_token(self.cem.email, "join")})
        self.assertEqual((una("GET", "sharing")["groups"][0]["invites"], self.cem("GET", "sharing")["invited"]), ([], []))

    def test_nothing_leaks(self):
        """Wer nicht in derselben Gruppe ist, findet in keiner Antwort der API eine Spur einer anderen Person,
        auch nicht nach dem Austritt, als Mitspieler im selben Turnier oder als Admin."""
        secret = f"Geheimnis{RUN}"
        xena, yuri, zoe = new_name_user(secret), new_name_user("Yuri"), new_name_user("Zoe")
        gid = group_of(xena, yuri)
        hit = xena("GET", "atlas?q=borkum")["hits"]
        course = xena("POST", "atlas", {"key": hit[0]["key"]})["id"] if hit else self.course          # diese Anlage nutzt nur Xena
        holes = 18 if hit else 3
        rid = self.play(xena, [xena.pid], [2] * holes, course_id=course, note=secret + "privat")[0]
        tid = xena("POST", "tournaments", {"name": "Offener Cup", "course_id": self.course, "played_on": "2026-06-01", "round_count": 1, "group_id": gid,
                                           "player_ids": [xena.pid, yuri.pid]})["id"]
        tour = dict(tournament_id=tid, tournament_round=1, played_on="2026-06-01")
        rx, ry = self.play(xena, [xena.pid], [1, 1, 1], **tour)[0], self.play(yuri, [yuri.pid], [2, 2, 2], **tour)[0]
        self.assertIn(secret, json.dumps(yuri("GET", f"tournaments/{tid}")))                  # in der Gruppe sichtbar
        # Ein Gruppenmitglied sieht die Turnierrunde, von der privaten aber keine Spur: weder Notiz noch Anlage noch Anzahl
        self.assertEqual(ids(yuri("GET", f"rounds?player={xena.pid}")), {rx})
        yuri("GET", f"rounds/{rid}", None, 404)
        for path in ("me", "sharing", "players", "courses", "rounds", "stats", "tournaments", f"rounds?team={gid}", f"stats?player={xena.pid}", f"rounds/{rx}", f"tournaments/{tid}"):
            self.assertNotIn(secret + "privat", json.dumps(yuri("GET", path)), path)
        self.assertEqual({k for p in yuri("GET", "players") for k in p}, {"id", "name", "access", "group_ids", "can_enter"})
        self.assertEqual({c["course_id"] for c in yuri("GET", "stats")["courses"]}, {self.course})
        self.assertNotIn(course if hit else 0, ids(yuri("GET", "courses")))
        yuri("DELETE", f"groups/{gid}/members/{yuri.user['id']}")

        paths = ["config", "manifest", "me", "sharing", "players", "atlas?q=borkum", "courses", "folders", "rounds", "stats", "tournaments",
                 *(f"{p}?{f}" for p in ("rounds", "stats") for f in (f"player={xena.pid}", f"team={gid}", f"course={course}", "kind=turnier"))]
        for c in (yuri, zoe, admin):
            for path in paths:
                self.assertNotIn(secret, json.dumps(c("GET", path)), path)
            for r in (rid, rx):
                c("GET", f"rounds/{r}", None, 404)
            self.assertEqual(c("GET", f"groups/preview?code={gid}", None, 404)["error"][:6], "Dieser")
            c("GET", f"groups/{gid}/candidates?q=ge", None, 404)
        for c in (yuri, zoe):
            self.assertNotIn(course if hit else 0, ids(c("GET", "courses")))
            self.assertFalse([h for h in c("GET", "atlas?q=borkum")["hits"] if h["course_id"]])
        for c in (zoe, admin):
            c("GET", f"tournaments/{tid}", None, 404)
        used = next(x for x in admin("GET", "courses") if x["id"] == self.course)
        self.assertEqual((used["rounds"], used["used"]), (0, True))                         # keine fremden Rundenzahlen
        self.assertNotIn("used", yuri("GET", "courses")[0])
        self.assertFalse([u for u in admin("GET", "users") if "rounds" in u])

        # Turnier: eigener Platz im ganzen Feld, vom anderen Teilnehmer nur, dass es ihn gibt
        t = yuri("GET", f"tournaments/{tid}")
        self.assertEqual([(x["player"], x["place"]) for x in t["standings"]], [("Yuri", 2)])
        self.assertEqual((t["hidden"], t["ranked"], t["player_ids"], t["done"], t["entered"], t["required"]), (1, 2, [yuri.pid], [f"{yuri.pid}:1"], 1, 1))
        self.assertEqual((next(x for x in yuri("GET", "tournaments") if x["id"] == tid)["leader"]), None)
        self.assertEqual((yuri("GET", f"rounds/{ry}")["mates"], yuri("GET", f"rounds/{ry}")["record"]["total"]), ([], 6))
        # Bearbeiten durch Xena lässt den unsichtbaren Teilnehmer samt Ergebnis bestehen
        xena("PUT", f"tournaments/{tid}", {"name": "Neuer Name", "course_id": self.course, "played_on": "2026-06-01", "round_count": 1, "player_ids": [xena.pid]})
        self.assertEqual(len(yuri("GET", f"tournaments/{tid}")["standings"]), 1)

        # Jede lesende Route der API ist oben oder in einem eigenen Test berücksichtigt
        routes = set(re.findall(r'"GET", r"([^"]+)"', (Path(__file__).parent.parent / "api/app.py").read_text(encoding="utf-8")))
        self.assertEqual(routes, {"config", "manifest", "me", "sharing", "players", "atlas", "courses", "folders", "rounds", "stats", "tournaments",
                                  r"rounds/(\d+)", r"tournaments/(\d+)", "groups/preview", r"groups/(\d+)/candidates",
                                  "players/unlinked", "users", "registrations", "settings", "mail/log", "mail/inbox"})

    def test_account_without_email(self):
        """Selbst registriert (wartet auf Freischaltung) oder vom Admin angelegt; Anmeldung mit Benutzername."""
        c, name = Client(), f"oma-{RUN}"
        reg = {"username": name.upper(), "name": "Oma", "password": "geheim-123"}
        c("POST", "register", {**reg, "username": "o"}, 400)
        c("POST", "register", {**reg, "username": "oma müller"}, 400)
        self.assertEqual(c("POST", "register", reg)["username"], name)
        c("POST", "register", reg, 409)
        c("POST", "login", {"email": name, "password": reg["password"]}, 401)
        waiting = next(r for r in admin("GET", "registrations") if r["username"] == name)
        admin("POST", f"registrations/{waiting['id']}/approve")
        user = c("POST", "login", {"email": name, "password": reg["password"]})
        self.assertEqual((user["email"], user["username"], user["role"], user["player"]), (None, name, "member", "Oma"))
        admin("POST", "users", {"username": name, "password": "geheim-123", "name": "X", "role": "member"}, 409)
        admin("POST", "users", {"username": f"chef-{RUN}", "password": "geheim-123", "name": "X", "role": "admin"}, 400)
        admin("POST", "users", {"username": f"kurz-{RUN}", "password": "kurz", "name": "X", "role": "member"}, 400)
        admin("PUT", f"users/{user['id']}", {"role": "admin"}, 409)
        admin("PUT", f"users/{user['id']}", {"password": "neues-passwort"})
        c("GET", "me", None, 401)
        c("POST", "login", {"email": name, "password": "neues-passwort"})
        # Freigabe an einen Benutzernamen
        self.anna("POST", "shares", {"to": f"niemand-{RUN}"}, 404)
        self.anna("POST", "shares", {"to": name})
        offer = c("GET", "sharing")["received"][0]
        c("POST", f"shares/{offer['id']}/accept")
        self.assertIn(self.ra, ids(c("GET", "rounds")))
        self.anna("DELETE", f"shares/{offer['id']}")
        self.assertEqual(c("GET", "rounds"), [])
        # Mit hinterlegter Adresse gilt der Benutzername nicht mehr, und das Passwort setzt nur noch die Person selbst
        new = f"oma-neu-{RUN}@example.org"
        c("PUT", "me/email", {"email": new, "password": "neues-passwort"})
        Client()("POST", "email/confirm", {"token": mail_token(new, "email")})
        Client()("POST", "login", {"email": name, "password": "neues-passwort"}, 401)
        Client()("POST", "login", {"email": new, "password": "neues-passwort"})
        admin("PUT", f"users/{user['id']}", {"password": "geheim-123"}, 409)

    def test_name_is_player_name(self):
        rita = new_name_user("Rita")
        rid = self.play(rita, [rita.pid], [1, 2, 3])[0]
        rita("PUT", "me", {"name": "Rita R."})
        self.assertEqual(rita("GET", f"rounds/{rid}")["player"], "Rita R.")
        admin("PUT", f"users/{rita.user['id']}", {"name": "Rita S."})
        self.assertEqual((rita("GET", "me")["name"], rita("GET", "players")[0]["name"]), ("Rita S.", "Rita S."))

    def test_tournament(self):
        """Jeder legt eigene Turniere an; Gruppenmitglieder können teilnehmen."""
        kim, lea, max_ = new_user("Kim"), new_user("Lea"), new_user("Max")
        t = {"name": "Testcup", "course_id": self.course, "played_on": "2026-06-01", "round_count": 2}
        solo = max_("POST", "tournaments", {**t, "player_ids": [max_.pid]})["id"]
        self.assertEqual([x["id"] for x in max_("GET", "tournaments")], [solo])
        gid = group_of(kim, lea)
        kim("POST", "tournaments", {**t, "player_ids": [kim.pid, lea.pid]}, 403)            # Mitglieder nehmen nur an Turnieren der Gruppe teil
        max_("POST", "tournaments", {**t, "player_ids": [max_.pid], "group_id": gid}, 404)
        kim("POST", "tournaments", {**t, "player_ids": [kim.pid, max_.pid], "group_id": gid}, 403)
        private = kim("POST", "tournaments", {**t, "player_ids": [kim.pid]})["id"]
        lea("GET", f"tournaments/{private}", None, 404)
        kim("DELETE", f"tournaments/{private}")
        solo_in_group = kim("POST", "tournaments", {**t, "player_ids": [kim.pid], "group_id": gid})["id"]
        self.assertEqual(lea("GET", f"tournaments/{solo_in_group}")["group_name"], "Runde")   # die Gruppe sieht es auch ohne Teilnahme
        kim("DELETE", f"tournaments/{solo_in_group}")
        tid = kim("POST", "tournaments", {**t, "player_ids": [kim.pid, lea.pid], "group_id": gid})["id"]
        play = lambda c, pids, s, n, e=200: self.play(c, pids, s, e, tournament_id=tid, tournament_round=n, played_on="2026-06-01")
        rk = play(kim, [kim.pid, lea.pid], [2, 2, 2], 1)
        play(kim, [kim.pid], [2, 2, 2], 1, 409)
        for c in (self.ben, max_):
            c("GET", f"tournaments/{tid}", None, 404)
            self.assertNotIn(tid, ids(c("GET", "tournaments")))
        full = lea("GET", f"tournaments/{tid}")
        self.assertEqual([(x["place"], x["total"]) for x in full["standings"]], [(1, 6)] * 2)
        lea("PUT", f"tournaments/{tid}", {**t, "player_ids": [lea.pid]}, 404)
        lea("DELETE", f"tournaments/{tid}", None, 404)
        play(lea, [kim.pid], [1, 2, 2], 2)                                              # auch Lea trägt für Kim ein
        self.assertEqual({(r["tournament_id"], r["group_id"]) for r in lea("GET", f"rounds?team={gid}")}, {(tid, gid)})
        lea("DELETE", f"groups/{gid}/members/{lea.user['id']}")
        lea("GET", f"rounds/{rk[0]}", None, 404)                                         # ohne gemeinsame Gruppe auch im Turnier getrennt
        self.assertEqual(ids(lea("GET", "rounds")), {rk[1]})
        play(lea, [kim.pid], [1, 2, 2], 2, 403)
        play(lea, [lea.pid], [1, 1, 2], 2)                                              # das eigene Ergebnis darf Lea weiter eintragen
        full = lea("GET", f"tournaments/{tid}")
        self.assertEqual((full["group_id"], full["group_name"], full["hidden"], full["enter_ids"]), (None, None, 1, [lea.pid]))
        kim("DELETE", f"tournaments/{tid}")
        self.assertEqual(len(kim("GET", "rounds")), 2)

    def test_import_only_registered(self):
        """Import legt keine Spieler mehr an."""
        nora = new_name_user("Nora")
        new = {"name": "Importcup", "course_id": self.course, "played_on": "2026-06-02", "round_count": 1}
        body = {"new_tournament": new, "rounds": [{"round": 1, "strokes": [1, 2, 3]}]}
        nora("POST", "import/result", {**body, "player_name": "Fremder"}, 400)
        nora("POST", "import/result", {**body, "player_id": self.anna.pid}, 403)
        self.assertEqual(nora("GET", "tournaments"), [])
        self.assertEqual(nora("POST", "import/result", {**body, "player_id": nora.pid})["rounds"], [1])
        self.assertEqual(ids(nora("GET", "players")), {nora.pid})
        for method, path in (("POST", "players"), ("PUT", f"players/{nora.pid}"), ("DELETE", f"players/{nora.pid}")):
            nora(method, path, {"name": "Neu"}, 404)

    def test_player_without_account(self):
        """Ergebnisse eines gelöschten Kontos bleiben auf Wunsch erhalten und gehen an ein neues oder vorhandenes Konto."""
        pia, quin = new_user("Pia"), new_user("Quin")
        rid, own = self.play(pia, [pia.pid], [1, 2, 2])[0], self.play(quin, [quin.pid], [3, 2, 2])[0]
        loose = lambda: ids(admin("GET", "players/unlinked"))
        admin("DELETE", f"players/unlinked/{pia.pid}?force=1", None, 404)                    # gehört zu einem Konto
        admin("PUT", f"users/{quin.user['id']}", {"player_id": pia.pid}, 409)
        admin("DELETE", f"users/{pia.user['id']}?keep=1")
        self.assertIn(pia.pid, loose())
        admin("GET", f"rounds/{rid}", None, 404)
        admin("PUT", f"users/{quin.user['id']}", {"player_id": pia.pid})                    # zusammenführen
        self.assertEqual(ids(quin("GET", "rounds")), {rid, own})
        self.assertEqual([(p["id"], p["name"]) for p in quin("GET", "players")], [(pia.pid, "Quin")])
        self.assertNotIn(pia.pid, loose())
        admin("DELETE", f"users/{quin.user['id']}?keep=1")
        gid = group_of(admin)
        tom = new_name_user("Tom", player_id=pia.pid, group_id=gid)                        # neues Konto übernimmt, gleich in der Gruppe
        self.assertEqual((tom.pid, ids(tom("GET", f"rounds?player={tom.pid}"))), (pia.pid, {rid, own}))
        self.assertEqual(admin("GET", f"rounds?team={gid}"), [])                           # übernommene Ergebnisse bleiben privat
        admin("DELETE", f"users/{tom.user['id']}?keep=1")
        admin("DELETE", f"players/unlinked/{pia.pid}", None, 409)
        admin("DELETE", f"players/unlinked/{pia.pid}?force=1")
        self.assertNotIn(pia.pid, loose())
        admin("DELETE", f"groups/{gid}")

    def test_atlas(self):
        r = self.anna("GET", "atlas?q=kerpen%20jahnplatz")
        if r["loading"]:
            self.skipTest("Atlas noch nicht geladen")
        self.assertEqual([(h["town"], h["address"], h["system"]) for h in r["hits"]], [("Kerpen", "Jahnplatz 1 a, 50171 Kerpen", "Miniaturgolf (Eternit)")])
        self.assertEqual((self.anna("GET", "atlas?q=")["hits"], self.anna("GET", "atlas?q=%25xyzxyz")["hits"]), ([], []))
        self.assertGreater(self.anna("GET", "atlas?q=Strasse")["total"], 100)
        key = r["hits"][0]["key"]
        admin("PUT", "settings", {"members_add_courses": False})                          # gilt nur für von Hand angelegte Anlagen
        self.anna("POST", "atlas", {"key": "gibt|es|nicht|ka"}, 404)
        self.anna("POST", "atlas", {"key": key, "holes": 99}, 400)
        c = self.anna("POST", "atlas", {"key": key})
        self.assertEqual((c["name"], c["location"], c["holes"]), ("Kerpen", "Jahnplatz 1 a, 50171 Kerpen", 18))
        self.assertEqual(self.ben("POST", "atlas", {"key": key})["id"], c["id"])            # keine Doppelten
        self.assertEqual([x("GET", "atlas?q=jahnplatz")["hits"][0]["course_id"] for x in (self.anna, self.ben, self.cem)], [c["id"], c["id"], None])
        self.assertEqual([c["id"] in ids(x("GET", "courses")) for x in (self.anna, self.ben, self.cem)], [True, True, False])
        self.anna("PUT", f"courses/{c['id']}", {"name": "X", "holes": 9}, 403)              # gemeinsam genutzt, ändern kann nur ein Admin
        admin("PUT", "settings", {"members_add_courses": True})
        admin("DELETE", f"courses/{c['id']}")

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
