"""Einzelergebnis von Turnier-Ergebnisseiten (z. B. ba.minigolfsport.de/turnierXXXX/140.htm) lesen.

Die Seiten enthalten für den Link „Herunterladen“ einen Datenblock:
    var csv="1;<Turnier>;<von>;<bis>;<Spieler>\nC;<Anlage>\n1;Bahn 1;1211\n..."
Je Bahn stehen die Schläge aller Runden als Ziffernfolge. Fehlt der Block, wird die Tabelle der Seite gelesen.
"""
import html
import ipaddress
import re
import socket
import urllib.parse
import urllib.request

MAX_BYTES = 3 * 1024 * 1024
UA = "Mozilla/5.0 (compatible; Minigolf-Ergebnisse)"


class LinkError(Exception):
    pass


def _check_host(url):
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise LinkError("Bitte einen http(s)-Link angeben")
    try:
        addrs = {a[4][0] for a in socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80))}
    except socket.gaierror:
        raise LinkError("Die Adresse ist nicht erreichbar")
    for a in addrs:
        ip = ipaddress.ip_address(a.split("%")[0])
        if not ip.is_global:
            raise LinkError("Nur öffentliche Internetadressen sind erlaubt")


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_host(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url):
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    _check_host(url)
    opener = urllib.request.build_opener(_SafeRedirect)
    try:
        with opener.open(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=15) as r:
            raw = r.read(MAX_BYTES + 1)
    except LinkError:
        raise
    except Exception as e:                                   # noqa: BLE001 – Netzwerkfehler aller Art
        raise LinkError(f"Seite konnte nicht geladen werden ({e.__class__.__name__})")
    if len(raw) > MAX_BYTES:
        raise LinkError("Die Seite ist zu groß")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return url, raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return url, raw.decode("latin-1")


def _date(s):
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s or "")
    if m:
        return f"{int(m[3]):04d}-{int(m[2]):02d}-{int(m[1]):02d}"
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s or "")
    return m[0] if m else None


def _rounds_from_holes(hole_digits):
    """hole_digits: je Bahn Liste der Werte aller Runden -> nur vollständig gespielte Runden."""
    n = max((len(v) for v in hole_digits), default=0)
    rounds, skipped = [], []
    for r in range(n):
        strokes = [v[r] if r < len(v) else None for v in hole_digits]
        if all(s is not None and 1 <= s <= 7 for s in strokes):
            rounds.append({"round": r + 1, "strokes": strokes})
        elif any(s for s in strokes):
            skipped.append(r + 1)
    return rounds, skipped


def parse_csv(text):
    m = re.search(r'var\s+csv\s*=\s*"((?:[^"\\]|\\.)*)"', text)
    if not m:
        return None
    data = m[1].encode().decode("unicode_escape").encode("latin-1").decode("utf-8", "replace")
    head, course, names, digits = None, None, [], []
    for line in data.splitlines():
        line = line.strip()
        bahn = re.fullmatch(r"(\d+);(.*);(\d+)", line)       # Name kann HTML-Umschreibungen mit ";" enthalten
        if head is None and len(line.split(";")) >= 5 and not bahn:
            head = line.split(";")
        elif bahn:
            names.append(html.unescape(bahn[2]).strip())
            digits.append([int(c) for c in bahn[3]])
        elif re.fullmatch(r"[A-Z];.+", line) and course is None:  # C = Beton, E = Eternit, F = Filz …
            course = re.sub(r"\s+", " ", html.unescape(line[2:])).strip()
    if not head or not digits:
        return None
    rounds, skipped = _rounds_from_holes(digits)
    return {"tournament": html.unescape(head[1]).strip(), "played_on": _date(head[2]), "player": html.unescape(head[4]).strip(),
            "course": course, "holes": len(digits), "hole_names": names, "rounds": rounds, "skipped": skipped,
            "round_count": max((len(d) for d in digits), default=0)}


def _cells(row):
    return [html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
            for c in re.findall(r"<td[^>]*>(.*?)(?=<td|</tr|<tr|$)", row, re.I | re.S)]


def parse_table(text):
    """Ersatz, falls der Datenblock fehlt: Tabelle „Bahn | R1 R2 …“ lesen."""
    names, digits = [], []
    for row in re.split(r"<tr", text, flags=re.I)[1:]:
        c = _cells(row)
        if len(c) >= 3 and c[0].isdigit() and not c[1].isdigit() and all(re.fullmatch(r"\d?", x) for x in c[2:]):
            names.append(c[1])
            digits.append([int(x) if x else 0 for x in c[2:]])
    if not digits:
        return None
    title = re.search(r"<title>(.*?)</title>", text, re.I | re.S)
    player = re.sub(r"^\s*Ergebnis f\S*r\s*", "", html.unescape(title[1])).strip() if title else ""
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", text, re.I | re.S)
    rounds, skipped = _rounds_from_holes(digits)
    return {"tournament": html.unescape(re.sub(r"<[^>]+>", "", h1[1])).strip() if h1 else "", "played_on": None,
            "player": player, "course": None, "holes": len(digits), "hole_names": names, "rounds": rounds,
            "skipped": skipped, "round_count": max(len(d) for d in digits)}


def read_link(url, overview=False):
    url, text = fetch(url)
    if overview and parse_csv(text) is None:
        ov = read_overview(url, text)
        if ov:
            # Anlage, Bahnen und Datum stehen auf den Einzelseiten: die erste mit gespielter Runde lesen
            first = next((p for p in ov["players"] if p["played"]), ov["players"][0])
            one = read_link(player_url(url, first["href"]))
            ov.update({k: one[k] for k in ("course", "holes", "hole_names", "played_on")})
            ov["tournament"] = ov["tournament"] or one["tournament"]
            return ov
    res, table = parse_csv(text), parse_table(text)
    if res and table and (res["holes"], res["rounds"]) != (table["holes"], table["rounds"]):
        # Datenblock und sichtbare Tabelle widersprechen sich: der Tabelle vertrauen, Namen/Datum vom Datenblock
        res = {**res, **{k: table[k] for k in ("holes", "hole_names", "rounds", "skipped", "round_count")}}
    res = res or table
    if not res:
        raise LinkError("Auf der Seite wurde kein Einzelergebnis gefunden. Bitte den Link zur Ergebnisseite "
                        "eines Spielers verwenden (Seite „Einzelergebnis für …“).")
    if not res["played_on"] or not res["course"]:
        # Datum und Anlage stehen auf der Turnierinfo-Seite im selben Ordner
        try:
            _, info = fetch(urllib.parse.urljoin(url, "tournamentinfo.htm"))
            plain = html.unescape(re.sub(r"<[^>]+>", " ", info))
            res["played_on"] = res["played_on"] or _date(plain)
            m = re.search(r"Anlage:\s*(.+?)\s+(?:Turnierart|Veranstalter|Ausrichter|\d+ Spieler)", plain)
            if m and not res["course"]:
                res["course"] = m[1].strip()
        except LinkError:
            pass
    res["url"] = url
    return res


# --- Gesamtergebnis (result.htm): alle Spieler mit Link auf ihre Einzelseite -------------------

def _text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def parse_overview(text):
    """Spielerlisten je Klasse lesen. Mannschaftstabellen werden übersprungen (Spieler stehen dort doppelt)."""
    players, seen, round_count = [], set(), 0
    for table in re.split(r"<table", text, flags=re.I)[1:]:
        head = re.search(r"class='class_header'[^>]*>(.*?)</td>", table, re.I | re.S)
        if not head or _text(head[1]).lower().startswith("teams"):
            continue
        cls = _text(head[1])
        heads = [_text(h) for h in re.findall(r"class='table_header'[^>]*>(.*?)</td>", table, re.I | re.S)]
        rcols = [h for h in heads if re.fullmatch(r"R\d+", h)]
        round_count = max(round_count, len(rcols))
        for row in re.split(r"<tr", table, flags=re.I)[1:]:
            m = re.search(r"class='namn'[^>]*>\s*<a href=['\"]?([\w./-]+?\.htm)['\"]?>(.*?)</a>", row, re.I | re.S)
            if not m or m[1] in seen:
                continue
            seen.add(m[1])
            place = re.search(r"<td align='right'\s*>(\d+)</td>\s*<td[^>]*class='namn'", row, re.I | re.S)
            club = re.search(r"class='klubb'[^>]*>(.*?)</td>", row, re.I | re.S)
            after = row[club.end():] if club else row[m.end():]
            cells = [_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", after, re.I | re.S)]
            totals = [int(c) if c.isdigit() else None for c in cells[:len(rcols)]]
            total = cells[-1] if cells else ""
            players.append({"href": m[1], "name": _text(m[2]), "club": _text(club[1]) if club else "", "class": cls,
                            "place": int(place[1]) if place else None, "totals": totals,
                            "played": sum(1 for x in totals if x), "total": int(total) if total.isdigit() else None})
    return players, round_count


def read_overview(url, text):
    players, round_count = parse_overview(text)
    if not players:
        return None
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", text, re.I | re.S)
    return {"overview": True, "url": url, "tournament": _text(h1[1]) if h1 else "",
            "players": players, "round_count": round_count}


def player_url(overview_url, href):
    """Link einer Einzelseite aus dem Gesamtergebnis bilden (nur im selben Ordner)."""
    if not re.fullmatch(r"[\w.-]+\.htm", href or ""):
        raise LinkError("Ungültiger Spielerlink")
    return urllib.parse.urljoin(overview_url, href)
