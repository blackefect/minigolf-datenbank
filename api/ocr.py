"""Turnierergebnis aus einem Screenshot lesen (Tesseract, lokal).

Liefert Kandidaten-Runden (Schläge je Bahn) und den erkannten Text. Erkannt werden
  - Zeilen-Layout: eine Runde je Zeile (z. B. "R1  2 3 1 2 ... 38"), Zwischensummen werden übersprungen
  - Spalten-Layout: eine Bahn je Zeile, Runden als Spalten ("1  2 3 2", "2  3 2 2", ...)
Das Ergebnis ist ein Vorschlag; die Oberfläche lässt es vor dem Speichern prüfen.
"""
import io
import re
import subprocess
import unicodedata

import numpy as np
from PIL import Image, ImageOps

MIN_S, MAX_S = 1, 7
# typische Verwechslungen in Ziffernfeldern
DIGIT_FIX = str.maketrans({"O": "0", "o": "0", "D": "0", "Q": "0", "l": "1", "I": "1", "|": "1", "i": "1", "!": "1",
                           "Z": "2", "z": "2", "S": "5", "s": "5", "G": "6", "b": "6", "B": "8", "g": "9", "q": "9"})


def prepare(raw):
    """Bild laden, Graustufen, ggf. invertieren (Dark Mode), hochskalieren, Kontrast strecken."""
    img = Image.open(io.BytesIO(raw))
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGBA", img.size, "white")
        img = Image.alpha_composite(bg, img)
    img = img.convert("L")
    hist = img.histogram()
    mean = sum(i * n for i, n in enumerate(hist)) / max(1, sum(hist))
    if mean < 110:
        img = ImageOps.invert(img)
    scale = 1
    if img.width < 1600:
        scale = min(3, 2400 / img.width)
    elif img.width > 4000:
        scale = 4000 / img.width
    if scale != 1:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    return ImageOps.autocontrast(img, cutoff=1)


def png_bytes(img):
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def tesseract(png, psm):
    r = subprocess.run(["tesseract", "stdin", "stdout", "-l", "deu+eng", "--psm", str(psm), "tsv"],
                       input=png, capture_output=True, timeout=90)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="replace").strip() or "Tesseract-Fehler")
    lines = {}
    for row in r.stdout.decode(errors="replace").splitlines()[1:]:
        f = row.split("\t")
        if len(f) < 12 or not f[11].strip():
            continue
        key = (int(f[2]), int(f[3]), int(f[4]))      # Block, Absatz, Zeile
        lines.setdefault(key, []).append((int(f[6]), f[11].strip()))
    return [[w for _, w in sorted(ws)] for _, ws in sorted(lines.items(), key=lambda kv: kv[0])]


# --- eigene Zerlegung in Zeilen und Wörter -----------------------------------
# Tesseract verschluckt in Zahlenrastern oft die Abstände ("2 5" -> "25"). Daher werden Zeilen
# und Wörter hier über Weißraum getrennt und jedes Wort einzeln erkannt.

def _long_runs(mask, length, axis):
    """Pixel, die zu einer durchgehenden Linie (>= length) entlang axis gehören."""
    m = mask if axis == 0 else mask.T
    h = m.shape[0]
    if h < length:
        return np.zeros_like(mask)
    c = np.vstack([np.zeros((1, m.shape[1]), np.int32), np.cumsum(m, axis=0, dtype=np.int32)])
    start = (c[length:] - c[:-length]) == length            # Fenster [i, i+length) komplett Tinte
    out = np.zeros(m.shape, bool)
    cs = np.vstack([np.zeros((1, m.shape[1]), np.int32), np.cumsum(start, axis=0, dtype=np.int32)])
    for i in range(h):                                      # Pixel i gehört zu einem Fenster, das in [i-length+1, i] startet
        lo, hi = max(0, i - length + 1), min(i + 1, start.shape[0])
        if hi > lo:
            out[i] = (cs[hi] - cs[lo]) > 0
    return out if axis == 0 else out.T


def _segments(profile, min_gap):
    """Zusammenhängende Bereiche mit Tinte; Lücken < min_gap werden überbrückt."""
    idx = np.flatnonzero(profile)
    if not len(idx):
        return []
    out, start, prev = [], idx[0], idx[0]
    for i in idx[1:]:
        if i - prev > min_gap:
            out.append((start, prev + 1))
            start = i
        prev = i
    out.append((start, prev + 1))
    return out


def segment_words(gray):
    """Liefert Zeilen als Listen von Wortausschnitten (PIL-Bilder) in Lesereihenfolge."""
    a = np.asarray(gray)
    ink = a < 150
    H, W = ink.shape
    # Tabellenlinien entfernen (lange waagerechte/senkrechte Striche)
    horiz = _long_runs(ink, max(60, W // 5), 1)
    # Schrifthöhe schätzen, damit senkrechte Striche von Ziffern nicht als Gitterlinie gelten
    vmin = max(60, H // 12)
    rough = ink & ~horiz & ~_long_runs(ink, vmin, 0)
    hs = [b - a for a, b in _segments(rough.sum(axis=1) > 0, 2) if 8 <= b - a <= H // 4]
    if hs:
        vmin = max(vmin, int(2.2 * float(np.median(hs))))
    rules = horiz | _long_runs(ink, vmin, 0)
    grown = rules.copy()                                   # 1 px Rand (Kantenglättung) mitnehmen
    grown[1:] |= rules[:-1]; grown[:-1] |= rules[1:]
    grown[:, 1:] |= rules[:, :-1]; grown[:, :-1] |= rules[:, 1:]
    ink &= ~grown
    lines = []
    for y0, y1 in _segments(ink.sum(axis=1) > 0, 2):
        h = y1 - y0
        if h < 10 or h > H // 4:
            continue
        cols = ink[y0:y1].sum(axis=0) > 0
        words = []
        for x0, x1 in _segments(cols, max(3, int(h * 0.4))):
            if x1 - x0 < 3:
                continue
            sub = ink[y0:y1, x0:x1]
            rows = np.flatnonzero(sub.any(axis=1))
            if sub.sum() < 8 or not len(rows):
                continue
            words.append(gray.crop((x0, y0 + rows[0], x1, y0 + rows[-1] + 1)))
        if words:
            lines.append(words)
    return lines


def sheet_ocr(images, args=()):
    """Bilder untereinander in ein Blatt setzen und mit einem Tesseract-Aufruf lesen (ein Text je Bild)."""
    if not images:
        return []
    TH, PAD = 44, 30
    # Kontrast je Ausschnitt strecken, damit der Hintergrund rein weiß ist (sonst sichtbare Kästchenkanten)
    scaled = [ImageOps.autocontrast(w, cutoff=2).resize((max(1, round(w.width * TH / max(1, w.height))), TH), Image.LANCZOS)
              for w in images]
    width = min(4000, max(s.width for s in scaled) + 2 * PAD)
    step = TH + PAD
    sheet = Image.new("L", (width, step * len(scaled) + PAD), 255)
    for i, s in enumerate(scaled):
        sheet.paste(s.crop((0, 0, min(s.width, width - 2 * PAD), TH)), (PAD, PAD + i * step))
    r = subprocess.run(["tesseract", "stdin", "stdout", "-l", "deu+eng", "--psm", "6", *args, "tsv"],
                       input=png_bytes(sheet), capture_output=True, timeout=90)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="replace").strip() or "Tesseract-Fehler")
    texts = [""] * len(images)
    for row in r.stdout.decode(errors="replace").splitlines()[1:]:
        f = row.split("\t")
        if len(f) < 12 or not f[11].strip():
            continue
        i = int((int(f[7]) + int(f[9]) / 2 - PAD) // step)
        if 0 <= i < len(images):
            texts[i] += f[11].strip()
    return texts


def single_digit(img):
    """Ein einzelnes Zeichen nur als Ziffer lesen (für Felder, bei denen der Sammeldurchlauf unsicher ist).
    Tesseract reagiert bei Einzelzeichen empfindlich auf Skalierung; daher mehrere Varianten mit Mehrheitsentscheid."""
    g = ImageOps.autocontrast(img, cutoff=2)
    votes = {}
    for reps, height, psm in ((1, 60, "13"), (3, 60, "8"), (1, 60, "8"), (3, 44, "13"), (1, 44, "8")):
        gg = g.resize((max(1, round(g.width * height / max(1, g.height))), height), Image.BICUBIC)
        sheet = Image.new("L", (reps * (gg.width + 30) + 60, height + 60), 255)
        for k in range(reps):
            sheet.paste(gg, (30 + k * (gg.width + 30), 30))
        r = subprocess.run(["tesseract", "stdin", "stdout", "--psm", psm, "-c", "tessedit_char_whitelist=0123456789"],
                           input=png_bytes(sheet), capture_output=True, timeout=20)
        t = r.stdout.decode(errors="replace").strip()
        if t and t.isdigit() and len(set(t)) == 1 and len(t) == reps:
            votes[t[0]] = votes.get(t[0], 0) + 1
            if votes[t[0]] >= 2:
                return t[0]
    return max(votes, key=votes.get) if len(votes) == 1 else None


ONE_LIKE = re.compile(r"^[il|I!1]{1,3}$")
NUMLIKE = re.compile(r"^[0-9OoDQlIi|!ZzSsGbBgq.,:;()*-]{1,4}$")      # Ziffern oder typische Verwechslungen


def ocr_words(lines):
    """Wortausschnitte lesen; zahlähnliche Felder zusätzlich mit reiner Ziffernerkennung."""
    flat = [w for ws in lines for w in ws]
    if not flat or len(flat) > 1500:
        return []
    texts = sheet_ocr(flat)
    digits = sheet_ocr(flat, ["-c", "tessedit_char_whitelist=0123456789"])
    retries = 0
    for i, (t, d) in enumerate(zip(texts, digits)):
        numlike = bool(NUMLIKE.match(t)) or not t
        if flat[i].width < 0.9 * flat[i].height and len(t) <= 3 and not (t == d and d.isdigit()) and retries < 80:
            # einzelnes Zeichen, Durchläufe uneinig oder keine Ziffer: gezielt als Einzelziffer lesen
            retries += 1
            sd = single_digit(flat[i])
            if sd:
                texts[i] = sd
                continue
            if ONE_LIKE.match(t):
                texts[i] = "1"
                continue
        if numlike and d.isdigit():
            texts[i] = d
    out, k = [], 0
    for ws in lines:
        out.append([t for t in texts[k:k + len(ws)] if t])
        k += len(ws)
    return [ws for ws in out if ws]


def numeric(tok):
    """Token in Zahl wandeln, wenn es (nach Korrektur typischer OCR-Fehler) eine ist."""
    t = tok.strip(".,:;()[]{}'\"*-–_/\\")
    if not t:
        return None
    digits = sum(c.isdigit() for c in t)
    if digits == 0 and len(t) > 1:
        return None                                   # normales Wort
    fixed = t.translate(DIGIT_FIX)
    return int(fixed) if fixed.isdigit() and len(fixed) <= 3 else None


def is_stroke(v):
    return v is not None and MIN_S <= v <= MAX_S


def runs_in_line(nums, holes, split=False):
    """Runden (je `holes` Schläge 1..7) in einer Zeile finden.
    Zwischensummen (z. B. nach Bahn 9) werden übersprungen. Steht hinter den Schlägen ihre Summe,
    gilt die Runde als bestätigt; so fallen auch Zahlen in Beschriftungen ("Runde 1") heraus."""
    vals = []
    for n in nums:
        if split and n is not None and n > MAX_S and all(MIN_S <= int(c) <= MAX_S for c in str(n)):
            vals.extend(int(c) for c in str(n))      # zusammengeklebte Ziffern "2312"
        else:
            vals.append(n)
    wins = []                                         # (start, ende, schläge, bestätigt)
    for i in range(len(vals)):
        if not is_stroke(vals[i]):
            continue
        strokes, seg, subs, j = [], 0, 0, i
        while j < len(vals) and len(strokes) < holes:
            v = vals[j]
            if is_stroke(v):
                strokes.append(v)
                seg += v
            elif v is not None and strokes and subs < 2 and v in (seg, sum(strokes)) and v > MAX_S:
                seg, subs = 0, subs + 1
            else:
                break
            j += 1
        if len(strokes) == holes:
            wins.append((i, j, strokes, j < len(vals) and vals[j] == sum(strokes),
                         vals[j] if j < len(vals) and vals[j] is not None and vals[j] > MAX_S else None))
    out, end = [], -1
    for i, j, strokes, ok, _ in wins:                 # bestätigte Runden, ohne Überlappung
        if ok and i >= end:
            out.append({"strokes": strokes, "total": sum(strokes), "shown_total": sum(strokes)})
            end = j
    if out:
        return out
    # ohne Summe: zusammenhängende Folgen; überzählige Werte am Anfang gelten als Beschriftung
    chains, cur = [], None
    for w in wins:
        if cur and w[0] == cur[-1][0] + 1:
            cur.append(w)
        else:
            cur = [w]
            chains.append(cur)
    for ch in chains:
        extra = len(ch) - 1                           # Anzahl Werte über `holes` hinaus
        if extra and extra % holes == 0:
            k = 0                                     # mehrere Runden direkt hintereinander
            while k < len(ch):
                out.append({"strokes": ch[k][2], "total": None, "shown_total": None})
                k += holes
        else:
            out.append({"strokes": ch[-1][2], "total": None, "shown_total": ch[-1][4]})
    return out


def row_layout(lines, holes):
    cands = []
    for words in lines:
        nums = [numeric(w) for w in words]
        found = runs_in_line(nums, holes)
        if not found:
            found = runs_in_line(nums, holes, split=True)
        if not found:
            continue
        label = " ".join(w for w, n in zip(words, nums) if n is None)[:40]
        if re.search(r"\b(par|bahn|loch|hole|nr)\b", label, re.I):
            continue                                  # Par- oder Bahnnummern-Zeile, keine Runde
        # Summe kann auch an anderer Stelle der Zeile stehen
        for c in found:
            if c["total"] is None and sum(c["strokes"]) in [n for n in nums if n and n > MAX_S]:
                c["total"] = c["shown_total"] = sum(c["strokes"])
            c["label"] = label
        cands += found
    return cands


def column_layout(lines, holes):
    """Eine Bahn je Zeile: erste Zahl = Bahnnummer, danach je Runde ein Wert."""
    table = {}
    for words in lines:
        nums = [n for n in (numeric(w) for w in words) if n is not None]
        if len(nums) < 2 or not 1 <= nums[0] <= holes or nums[0] in table:
            continue
        vals = nums[1:]
        if all(MIN_S <= v <= MAX_S for v in vals[:1]):
            table[nums[0]] = vals
    if len(table) < max(3, holes * 0.7):
        return []
    width = max(len(v) for v in table.values())
    cands = []
    for col in range(width):
        strokes = []
        for h in range(1, holes + 1):
            v = table.get(h, [])
            s = v[col] if col < len(v) else None
            strokes.append(s if s is not None and MIN_S <= s <= MAX_S else None)
        if sum(s is not None for s in strokes) >= holes * 0.7:
            cands.append({"strokes": strokes, "total": None, "shown_total": None, "label": f"Spalte {col + 1}"})
    return cands


def partial_rows(lines, holes):
    """Fallback: längste Schlagfolge, mit Lücken auf die Bahnzahl aufgefüllt."""
    best = []
    for words in lines:
        run = []
        for n in (numeric(w) for w in words):
            if n is not None and MIN_S <= n <= MAX_S:
                run.append(n)
            else:
                if len(run) > len(best):
                    best = run
                run = []
        if len(run) > len(best):
            best = run
    if len(best) >= max(3, holes // 2):
        best = best[:holes]
        return [{"strokes": best + [None] * (holes - len(best)), "total": None, "shown_total": None, "label": "unvollständig"}]
    return []


def norm(s):
    s = unicodedata.normalize("NFKD", s.lower())
    return re.sub(r"[^a-z0-9 ]", " ", "".join(c for c in s if not unicodedata.combining(c)))


def find_players(text, players):
    t = " " + re.sub(r"\s+", " ", norm(text)) + " "
    hits = []
    for p in players:
        n = re.sub(r"\s+", " ", norm(p["name"])).strip()
        if n and (" " + n + " ") in t:
            hits.append(p["id"])
    return hits


def find_dates(text):
    out = []
    for d, m, y in re.findall(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})\b", text):
        y = int(y) + (2000 if len(y) == 2 else 0)
        if 1 <= int(m) <= 12 and 1 <= int(d) <= 31 and 2000 <= y <= 2100:
            out.append(f"{y:04d}-{int(m):02d}-{int(d):02d}")
    return out


def close(a, b, diff=0):
    return len(a) == len(b) and sum(x != y for x, y in zip(a, b)) <= diff


def read_scorecard(raw, holes, players=()):
    img = prepare(raw)
    png = png_bytes(img)
    passes = [ocr_words(segment_words(img)), tesseract(png, 6), tesseract(png, 4)]
    # eigene Zerlegung: alle Funde; ganze Bildpässe: nur durch Summe bestätigte Runden
    cands = []
    for k, lines in enumerate(passes):
        for c in row_layout(lines, holes) + column_layout(lines, holes):
            if k and c["total"] is None:
                continue
            if any(close(c["strokes"], o["strokes"]) for o in cands):
                continue
            cands.append(c)
    # unbestätigte Variante einer bestätigten Runde (z. B. eine Ziffer falsch gelesen) entfernen
    cands = [c for c in cands if c["total"] is not None
             or not any(o["total"] is not None and close(c["strokes"], o["strokes"], 2) for o in cands)]
    if not cands:
        for lines in passes:
            cands += partial_rows(lines, holes)
            if cands:
                break
    text = "\n".join(" ".join(w) for w in passes[0] or passes[1])
    both = text + "\n" + "\n".join(" ".join(w) for w in passes[1])
    return {"candidates": cands[:10], "text": text,
            "player_ids": find_players(both, players), "dates": find_dates(both)}
