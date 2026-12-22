"""Handschriftlichen Spielzettel aus einem Foto lesen (OpenCV + kleines Ziffernmodell, alles lokal).

Ablauf: Foto entzerren, Tabellenlinien finden und entfernen, Striche den Feldern zuordnen, Ziffern lesen,
Bahnspalte (1, 2, 3 …) suchen und daraus die Schläge je Spieler ableiten. Zettel ohne Linien werden über
die Lage der Ziffern in Zeilen und Spalten zerlegt. Eine lesbare Summe dient als Gegenprobe.

Das Modell digits.onnx ist ein kleines Faltungsnetz, trainiert mit MNIST, Pendigits und erzeugten Ziffern in
deutscher Schreibweise (1 mit Aufstrich, 7 mit Querstrich). Das Ergebnis ist immer nur ein Vorschlag.
"""
import base64
import io
import threading
from itertools import combinations
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

LONG_SIDE = 2000
MAX_COLUMNS = 12
SURE = 0.90                      # darunter wird ein Feld in der Oberfläche zum Prüfen markiert
_net = None
_net_lock = threading.Lock()


# --- Ziffern -------------------------------------------------------------------

def normalize(a):
    """Tinte (hell auf dunkel) auf 28x28 bringen; muss zur Aufbereitung beim Training passen."""
    ys, xs = np.where(a > 60)
    if len(ys) < 4:
        return None
    a = a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    f = 22 / max(a.shape)
    h, w = max(1, round(a.shape[0] * f)), max(1, round(a.shape[1] * f))
    a = cv2.resize(a, (w, h), interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_LINEAR).astype(np.float32)
    out = np.zeros((28, 28), np.float32)
    y, x = (28 - h) // 2, (28 - w) // 2
    out[y:y + h, x:x + w] = a / max(a.max(), 1)
    return out


def classify(glyphs):
    """Wahrscheinlichkeiten 0..9 je Ziffernbild."""
    global _net
    if not glyphs:
        return np.zeros((0, 10))
    with _net_lock:
        if _net is None:
            _net = cv2.dnn.readNetFromONNX(str(Path(__file__).with_name("digits.onnx")))
        _net.setInput(np.stack(glyphs)[:, None])
        z = _net.forward()
    e = np.exp(z - z.max(axis=1, keepdims=True))
    return e / e.sum(axis=1, keepdims=True)


# --- Bild ------------------------------------------------------------------------

def load(raw):
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("L")
    img.thumbnail((LONG_SIDE, LONG_SIDE), Image.LANCZOS)
    a = np.asarray(img)
    if max(a.shape) < 1200:
        f = 1200 / max(a.shape)
        a = cv2.resize(a, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
    return a


def flatten(gray):
    """Schatten und ungleichmäßiges Licht herausrechnen; Ergebnis: Tinte hell auf dunkel."""
    small = cv2.resize(gray, None, fx=.25, fy=.25, interpolation=cv2.INTER_AREA)
    bg = cv2.medianBlur(cv2.dilate(small, np.ones((5, 5), np.uint8)), 31)
    bg = cv2.resize(bg, gray.shape[::-1], interpolation=cv2.INTER_LINEAR).astype(np.float32)
    ink = np.clip(255 - gray * 255.0 / np.maximum(bg, 1), 0, 255)
    top = max(60.0, float(np.percentile(ink, 99.3)))
    return np.clip(ink * 255 / top, 0, 255).astype(np.uint8)


def ink_mask(ink):
    t, _ = cv2.threshold(ink, 0, 255, cv2.THRESH_OTSU)
    return (ink > min(max(t * .8, 45), 130)).astype(np.uint8)


def pale_mask(ink):
    """Niedrigere Schwelle für Tabellenlinien, die oft blasser als die Schrift sind."""
    return (cv2.GaussianBlur(ink, (0, 0), 1) > 32).astype(np.uint8)


def line_masks(mask, frac=22, min_v=35):
    """Lange waagerechte und senkrechte Striche (leichte Neigung wird durch vorheriges Verdicken geduldet)."""
    h, w = mask.shape
    lh, lv = max(35, w // frac), max(int(min_v), h // frac)
    horiz = cv2.morphologyEx(cv2.dilate(mask, np.ones((3, 1), np.uint8)), cv2.MORPH_OPEN, np.ones((1, lh), np.uint8))
    vert = cv2.morphologyEx(cv2.dilate(mask, np.ones((1, 3), np.uint8)), cv2.MORPH_OPEN, np.ones((lv, 1), np.uint8))
    return horiz, vert


def deskew_angle(mask):
    """Neigung der vorherrschenden Linien in Grad (höchstens 20)."""
    segs = cv2.HoughLinesP(mask * 255, 1, np.pi / 720, 160, minLineLength=max(mask.shape) // 8, maxLineGap=12)
    if segs is None:
        return 0.0
    segs = segs.reshape(-1, 4).astype(float)
    d = segs[:, 2:] - segs[:, :2]
    ang = (np.degrees(np.arctan2(d[:, 1], d[:, 0])) + 45) % 90 - 45
    length = np.hypot(d[:, 0], d[:, 1])
    ok = np.abs(ang) < 20
    if not ok.any():
        return 0.0
    order = np.argsort(ang[ok])
    cum = np.cumsum(length[ok][order])
    return float(ang[ok][order][np.searchsorted(cum, cum[-1] / 2)])


def rotate(img, angle):
    h, w = img.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
    c, s = abs(m[0, 0]), abs(m[0, 1])
    nw, nh = int(h * s + w * c), int(h * c + w * s)
    m[0, 2] += (nw - w) / 2
    m[1, 2] += (nh - h) / 2
    return cv2.warpAffine(img, m, (nw, nh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def table_quad(horiz, vert):
    """Ecken der größten zusammenhängenden Tabelle oder None."""
    grid = cv2.dilate(horiz | vert, np.ones((9, 9), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(grid)
    if n < 2:
        return None
    k = 1 + int(np.argmax(st[1:, cv2.CC_STAT_WIDTH].astype(np.int64) * st[1:, cv2.CC_STAT_HEIGHT]))
    if st[k, cv2.CC_STAT_WIDTH] * st[k, cv2.CC_STAT_HEIGHT] < .06 * grid.size:
        return None
    if not ((lab == k) & (horiz > 0)).any() or not ((lab == k) & (vert > 0)).any():
        return None
    ys, xs = np.where(lab == k)
    s, d = xs + ys, xs - ys
    return np.float32([(xs[i], ys[i]) for i in (s.argmin(), d.argmax(), s.argmax(), d.argmin())])


def warp(gray, quad, long_side, pad):
    """Viereck (oben links, im Uhrzeigersinn) auf ein Rechteck ziehen."""
    side = lambda i, j: float(np.linalg.norm(quad[i] - quad[j]))
    w, h = max(side(0, 1), side(3, 2)), max(side(0, 3), side(1, 2))
    f = min(2.5, long_side / max(w, h))
    w, h = w * f, h * f
    dst = np.float32([(pad, pad), (pad + w, pad), (pad + w, pad + h), (pad, pad + h)])
    return cv2.warpPerspective(gray, cv2.getPerspectiveTransform(quad, dst), (int(w + 2 * pad), int(h + 2 * pad)),
                               flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def cut_paper(gray):
    """Zettel vom Untergrund trennen und entzerren, falls er sich als helles Viereck abhebt."""
    f = 500 / max(gray.shape)
    small = cv2.medianBlur(cv2.resize(gray, None, fx=f, fy=f, interpolation=cv2.INTER_AREA), 9)
    small = cv2.morphologyEx(small, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))       # Schrift und Linien überdecken
    otsu, _ = cv2.threshold(small, 0, 255, cv2.THRESH_OTSU)
    for step in (0, 14, 28, 42, 56, -14):                              # ungleichmäßiges Licht: mehrere Schwellen probieren
        quad = _paper_quad(small, otsu + step)
        if quad is None:
            continue
        paper = warp(gray, np.float32((quad + (quad.mean(0) - quad) * .02) / f), 1700, 0)   # Kante selbst abschneiden
        horiz, vert = line_masks(pale_mask(flatten(paper)))            # Tabelle ragt über den Schnitt: Ecken waren falsch
        runs = lambda edge: int(np.count_nonzero(np.diff(edge.any(axis=1).astype(np.int8)) == 1))
        if max(runs(horiz[:, -8:-3]), runs(horiz[:, 3:8]), runs(vert[-8:-3].T), runs(vert[3:8].T)) < 3:
            return paper
    return gray


def _paper_quad(small, threshold):
    """Vier Ecken der größten hellen Fläche, wenn sie wirklich annähernd ein Viereck ist."""
    mask = (small > threshold).astype(np.uint8)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours or mask.all() or small[mask > 0].mean() - small[mask == 0].mean() < 25:
        return None
    contour = max(contours, key=cv2.contourArea)
    hull = cv2.convexHull(contour)
    area = cv2.contourArea(hull)
    if not .12 * mask.size < area < .97 * mask.size or cv2.contourArea(contour) < .9 * area:
        return None
    for eps in (.02, .035, .05, .08):
        quad = cv2.approxPolyDP(hull, eps * cv2.arcLength(hull, True), True).reshape(-1, 2).astype(np.float32)
        if len(quad) == 4:
            total, diff = quad.sum(1), quad[:, 0] - quad[:, 1]
            order = [int(i) for i in (total.argmin(), diff.argmax(), total.argmax(), diff.argmin())]
            if len(set(order)) == 4 and cv2.contourArea(quad) > .93 * area:
                return quad[order]
    return None


def rectify(gray, cut=True):
    """Zettel ausschneiden, gerade drehen und Tabelle entzerren. Liefert (Graubild, Tabelle gefunden)."""
    if cut:
        gray = cut_paper(gray)
    angle = deskew_angle(ink_mask(flatten(gray)))
    if abs(angle) > .3:
        gray = rotate(gray, angle)
    quad = table_quad(*line_masks(pale_mask(flatten(gray))))
    if quad is None:
        return gray, False
    if min(np.ptp(quad[:, 0]), np.ptp(quad[:, 1])) < 120:
        return gray, False
    return warp(gray, quad, 1500, 40), True


# --- Zerlegung in Felder -----------------------------------------------------------

def _peaks(profile, threshold):
    idx = np.flatnonzero(profile >= threshold)
    if not len(idx):
        return []
    groups = np.split(idx, np.flatnonzero(np.diff(idx) > 6) + 1)
    return [float(np.average(g, weights=profile[g])) for g in groups]


def grid_lines(horiz, vert):
    """Lage der waagerechten und senkrechten Tabellenlinien. Maßgeblich ist, wie viel der Tabelle eine Linie
    abdeckt, nicht wie kräftig sie ist; zu blasse Linien werden bei sonst gleichmäßigem Abstand ergänzt."""
    out = []
    for mask, axis in ((horiz, 1), (vert, 0)):
        wide = cv2.dilate(mask, np.ones((7, 1) if axis else (1, 7), np.uint8))
        prof = wide.sum(axis=axis).astype(np.float32)
        pos = _peaks(prof, .5 * prof.max()) if prof.max() else []
        pos = [p for i, p in enumerate(pos) if i == 0 or p - pos[i - 1] > 14]
        gaps = np.diff(pos)
        if len(gaps) >= 5:
            med, full = float(np.median(gaps)), []
            regular = np.mean(np.abs(gaps / med - 1) < .08) >= .5
            if regular:                                       # Scheinlinie aus übereinander stehenden Ziffern
                drop = [i + 1 for i in range(len(gaps) - 1) if max(gaps[i:i + 2]) < .8 * med and abs(sum(gaps[i:i + 2]) / med - 1) < .08]
                pos = [p for i, p in enumerate(pos) if i not in drop]
                gaps = np.diff(pos)
            for i, (a, g) in enumerate(zip(pos, gaps)):
                n = round(g / med)
                split = regular and 2 <= n <= 4 and abs(g / med - n) < .1 * n and not (axis == 0 and i == 0)
                full += [a + g * k / n for k in range(n)] if split else [a]
            pos = full + [pos[-1]]
        out.append(pos)
    return out


def table_layout(ink):
    """Tabelle mit Linien zerlegen: (Striche, Labelbild, ys, xs) oder None."""
    mask = pale_mask(ink)
    ys, _ = grid_lines(*line_masks(mask, frac=9))
    if len(ys) < 3:
        return None
    # senkrechte Linien müssen länger sein als eine Zeile, sonst wären es Ziffern
    horiz, vert = line_masks(mask, frac=9, min_v=1.35 * np.median(np.diff(ys)))
    _, xs = grid_lines(horiz, vert)
    if len(xs) < 3:
        return None
    lines = np.zeros_like(mask)                               # nur dort Linien entfernen, wo die Tabelle welche hat
    for y in ys:
        lines[max(0, int(y) - 7):int(y) + 8] = horiz[max(0, int(y) - 7):int(y) + 8]
    for x in xs:
        band = slice(max(0, int(x) - 7), int(x) + 8)
        lines[:, band] |= vert[:, band]
    comps, lab = components(ink, cv2.dilate(lines, np.ones((3, 3), np.uint8)))
    return (comps, lab, ys, xs) if comps else None


def components(ink, lines=None):
    """Zusammenhängende Striche ohne Tabellenlinien: Liste (x0, y0, x1, y1, Fläche, Label) und Labelbild."""
    mask = ink_mask(ink)
    if lines is not None:
        kept = mask & ~lines
        # Lücken schließen, die das Entfernen einer Linie in kreuzende Striche gerissen hat
        for k in (np.ones((9, 1), np.uint8), np.ones((1, 9), np.uint8)):
            kept |= cv2.morphologyEx(kept, cv2.MORPH_CLOSE, k) & lines
        mask = kept
    n, lab, st, cen = cv2.connectedComponentsWithStats(mask, connectivity=8)
    comps = [(x, y, x + w, y + h, a, i, cen[i]) for i, (x, y, w, h, a) in enumerate(st) if i and a >= 12]
    return comps, lab


def between(centers):
    """Trennlinien zwischen Mittelpunkten."""
    c = [float(v) for v in centers]
    return [c[0] - 1e4] + [(a + b) / 2 for a, b in zip(c, c[1:])] + [c[-1] + 1e4]


def column_cuts(comps, size):
    """Trennlinien der Spalten; dicht nebeneinander stehende Ziffern (10, 11 …) zählen als ein Zeichen."""
    tokens = []
    for c in sorted(comps, key=lambda c: c[0]):
        for t in tokens:
            overlap = min(t[3], c[3]) - max(t[1], c[1])
            if c[0] - t[2] < .25 * size and overlap > .5 * min(t[3] - t[1], c[3] - c[1]) and c[2] - t[0] < 1.9 * size:
                t[2], t[1], t[3] = max(t[2], c[2]), min(t[1], c[1]), max(t[3], c[3])
                break
        else:
            tokens.append([c[0], c[1], c[2], c[3]])
    return clusters([(t[0] + t[2]) / 2 for t in tokens], .42 * size)


def free_layout(comps, holes, size):
    """Zettel ohne Linien: Spalten über Lücken trennen, Zeilen über die Reihenfolge in den Spalten bestimmen.
    So stören schief laufende oder ungleich hohe Zeilen nicht. Liefert (ys, xs) oder None."""
    xs = column_cuts(comps, size)
    columns = []
    for x0, x1 in zip(xs, xs[1:]):
        marks = []                                                 # Striche einer Spalte zu Zeichen zusammenfassen
        for c in sorted((c for c in comps if x0 <= c[6][0] < x1), key=lambda c: c[6][1]):
            if marks and (min(marks[-1][1], c[3]) - max(marks[-1][0], c[1])) > .4 * min(marks[-1][1] - marks[-1][0], c[3] - c[1]):
                marks[-1] = (min(marks[-1][0], c[1]), max(marks[-1][1], c[3]))
            else:
                marks.append((c[1], c[3]))
        columns.append([(a + b) / 2 for a, b in marks])
    counts = [len(c) for c in columns if holes <= len(c) <= holes + 2]
    if not counts:
        return None
    n = max(set(counts), key=counts.count)
    return between(np.median([c for c in columns if len(c) == n], axis=0)), xs


def clusters(values, gap):
    """Sortierte Mittelpunkte nach Abstand gruppieren; liefert Trennlinien."""
    v = np.sort(np.asarray(values, float))
    cut = np.flatnonzero(np.diff(v) > gap)
    return [v[0] - 1e4] + [(v[i] + v[i + 1]) / 2 for i in cut] + [v[-1] + 1e4]


class Cell:
    """Ein Feld: Striche, gelesene Ziffern und Lage im Bild."""

    __slots__ = ("box", "parts", "digits", "probs")

    def __init__(self, box):
        self.box, self.parts, self.digits, self.probs = box, [], [], []

    @property
    def number(self):
        return int("".join(map(str, self.digits))) if 0 < len(self.digits) <= 2 else None

    @property
    def sure(self):
        return float(np.prod([p.max() for p in self.probs])) if self.probs else 0.0


def split_groups(parts):
    """Striche eines Feldes zu Ziffern gruppieren: was sich waagerecht überlappt, gehört zusammen."""
    out = []
    for c in sorted(parts, key=lambda c: c[0]):
        if out:
            x1 = max(p[2] for p in out[-1])
            if c[0] < x1 - .25 * min(c[2] - c[0], x1 - min(p[0] for p in out[-1])):
                out[-1].append(c)
                continue
        out.append([c])
    return out


def glyph(ink, lab, parts):
    x0, y0 = min(p[0] for p in parts), min(p[1] for p in parts)
    x1, y1 = max(p[2] for p in parts), max(p[3] for p in parts)
    keep = np.isin(lab[y0:y1, x0:x1], [p[5] for p in parts]).astype(np.uint8)
    # weiche Kanten der Striche mitnehmen, Nachbarn und Linienreste nicht
    return normalize(np.where(cv2.dilate(keep, np.ones((3, 3), np.uint8)) > 0, ink[y0:y1, x0:x1], 0))


def read_cells(ink, comps, lab, ys, xs):
    """Striche nach ihrem Schwerpunkt auf Felder verteilen (überstehende Schrift bleibt so ganz) und lesen."""
    cells = [[Cell((xs[c], ys[r], xs[c + 1], ys[r + 1])) for c in range(len(xs) - 1)] for r in range(len(ys) - 1)]
    ch = float(np.median(np.diff(ys)[1:-1] if len(ys) > 4 else np.diff(ys)))
    if ch > 1e3:
        ch = float(np.median([c[3] - c[1] for c in comps])) * 1.6
    for comp in comps:
        cx, cy = comp[6]
        r, c = int(np.searchsorted(ys, cy)) - 1, int(np.searchsorted(xs, cx)) - 1
        if 0 <= r < len(cells) and 0 <= c < len(cells[0]) and comp[3] - comp[1] < 2.2 * ch and comp[2] - comp[0] < 4 * ch:
            cells[r][c].parts.append(comp)
    jobs = []
    for row in cells:
        for cell in row:
            if not cell.parts:
                continue
            tallest = max(p[3] - p[1] for p in cell.parts)
            groups = split_groups([p for p in cell.parts if max(p[2] - p[0], p[3] - p[1]) > .22 * tallest])
            for g in groups:
                h = max(p[3] for p in g) - min(p[1] for p in g)
                if h >= max(9, .24 * ch) and (img := glyph(ink, lab, g)) is not None:
                    jobs.append((cell, img))
    for (cell, _), p in zip(jobs, classify([j[1] for j in jobs])):
        cell.digits.append(int(p.argmax()))
        cell.probs.append(p)
    return cells


# --- Deutung der Tabelle --------------------------------------------------------------

def index_blocks(cells, holes):
    """Spalten mit fortlaufenden Bahnnummern finden: Liste (Spalte, erste Zeile, erste Bahn, Anzahl), Treffer."""
    R, C, found = len(cells), len(cells[0]), []
    for c in range(C):
        nums = [cells[r][c].number for r in range(R)]
        for shift in range(-R, holes):
            rows = [r for r in range(R) if 1 <= r + shift + 1 <= holes]
            if len(rows) < min(3, holes):
                continue
            hit = [r for r in rows if nums[r] == r + shift + 1]
            span = hit[-1] - hit[0] + 1 if hit else 0
            if len(hit) >= max(2, .5 * span):
                found.append((len(hit), c, hit[0], hit[0] + shift + 1, span))
    found.sort(key=lambda f: (-f[0], f[1]))
    blocks, covered, score = [], set(), 0
    for hits, c, r0, first, n in found:
        if not covered & set(range(first, first + n)) and (hits >= 3 or not blocks):
            blocks.append([c, r0, first, n])
            covered |= set(range(first, first + n))
            score += hits
    if score < max(2, .4 * holes):
        return [], 0
    grown = True
    while grown and len(covered) < holes:                      # falsch gelesene Nummern am Rand eines Blocks ergänzen
        grown = False
        for b in blocks:
            c, r0, first, n = b
            if first > 1 and first - 1 not in covered and r0 > 0:
                b[1:], grown = [r0 - 1, first - 1, n + 1], True
                covered.add(first - 1)
            elif first + n <= holes and first + n not in covered and r0 + n < R:
                b[3], grown = n + 1, True
                covered.add(first + n)
    blocks.sort(key=lambda b: b[2])
    return ([tuple(b) for b in blocks], score) if len(covered) == holes else ([], 0)


def score_columns(cells, blocks, holes):
    """Je Spieler die Felder der Bahnen 1..holes und mögliche Summenfelder."""
    C, cols = len(cells[0]), []
    starts = sorted({b[0] for b in blocks})
    for c, r0, first, n in blocks:
        same_col = [b for b in blocks if b[0] == c]
        end = min([s for s in starts if s > c], default=C)
        for k, col in enumerate(range(c + 1, end)):
            while len(cols) <= k:
                cols.append({"cells": [None] * holes, "sums": []})
            for i in range(n):
                cols[k]["cells"][first - 1 + i] = cells[r0 + i][col]
            if len(same_col) == 1 or (c, r0, first, n) == max(same_col, key=lambda b: b[1]):
                cols[k]["sums"] += [(first + n - 1 == holes, cells[r][col]) for r in range(r0 + n, min(len(cells), r0 + n + 2))]
    return cols


def guess_blocks(cells, holes):
    """Ohne lesbare Bahnnummern: genau so viele beschriebene Zeilen wie Bahnen (ggf. zuzüglich Kopf und Summe)."""
    used = [r for r in range(len(cells)) if sum(bool(c.digits) for c in cells[r]) >= max(1, .4 * sum(
        any(row[k].digits for row in cells) for k in range(len(cells[r]))))]
    if len(used) == holes:
        return [(-1, used[0], 1, holes)] if used[-1] - used[0] == holes - 1 else []
    if len(used) == holes + 1 and used[-1] - used[0] == holes:           # letzte Zeile mit zweistelligen Zahlen = Summe
        two = sum(len(c.digits) == 2 for c in cells[used[-1]])
        return [(-1, used[0] + (0 if two else 1), 1, holes)]
    return []


def solve(column, holes):
    """Aus einer Spalte Schläge ableiten; eine lesbare Summe bestätigt oder korrigiert unsichere Ziffern."""
    probs = []
    for cell in column["cells"]:
        if cell is None or not cell.probs:
            probs.append(None)
            continue
        p = max(cell.probs, key=lambda x: x[1:8].sum())[1:8] if len(cell.probs) > 1 else cell.probs[0][1:8]
        rest = 1 - p.sum() if len(cell.probs) == 1 else .5                # 0, 8, 9 oder mehrere Zeichen: unsicher
        probs.append(np.append(p / max(p.sum(), 1e-9), rest))
    if sum(p is not None for p in probs) < max(2, holes // 2):
        return None
    strokes = [int(p[:7].argmax()) + 1 if p is not None else None for p in probs]
    sure = [float(p[:7].max() * (1 - p[7])) if p is not None else 0.0 for p in probs]
    totals = [(c.number, c.sure) for full, c in column["sums"] if full and len(c.digits) == 2]
    totals = [t for t in totals if holes <= t[0] <= 7 * holes]
    total = None
    if totals and None not in strokes:
        number, p_total = max(totals, key=lambda t: t[1])
        diff = number - sum(strokes)
        if diff == 0:
            total, sure = number, [max(s, .97) if s > .5 else s for s in sure]
        elif p_total > .6:
            fix = _fix_by_sum(probs, strokes, diff)
            if fix:
                total = number
                for i, v in fix:
                    strokes[i], sure[i] = v, min(sure[i], .6)
            else:
                total = number if p_total > .95 else None                 # Abweichung in der Oberfläche zeigen
    return {"strokes": strokes, "sure": [s >= SURE for s in sure], "shown_total": total}


def _fix_by_sum(probs, strokes, diff):
    """Höchstens zwei unsichere Ziffern so ändern, dass die Summe aufgeht; nur wenn das Modell sie für möglich hält."""
    alt = [(i, v + 1, float(np.log(p[v] / p[strokes[i] - 1]))) for i, p in enumerate(probs) for v in range(7)
           if v + 1 != strokes[i] and p[v] > .02]
    options = [([a[:2]], a[2]) for a in alt if a[1] - strokes[a[0]] == diff]
    options += [([a[:2], b[:2]], a[2] + b[2]) for a, b in combinations(alt, 2)
                if a[0] != b[0] and a[1] - strokes[a[0]] + b[1] - strokes[b[0]] == diff]
    options = [o for o in options if o[1] > -4]
    return max(options, key=lambda o: o[1])[0] if options else None


# --- Gesamtablauf -------------------------------------------------------------------------

def crop_png(gray, cell):
    """Ausschnitt eines Feldes für den Vergleich in der Oberfläche."""
    x0, y0, x1, y1 = cell.box
    if cell.parts:                                             # überstehende Schrift mit zeigen
        x0, x1 = max(x0, min(p[0] for p in cell.parts) - 30), min(x1, max(p[2] for p in cell.parts) + 30)
        y0, y1 = min(y0 + 2, min(p[1] for p in cell.parts) - 4), max(y1 - 2, max(p[3] for p in cell.parts) + 4)
    h, w = gray.shape
    a = gray[max(0, int(y0)):min(h, int(y1)), max(0, int(x0)):min(w, int(x1))]
    if a.size == 0:
        return None
    f = min(44 / a.shape[0], 80 / a.shape[1])
    a = cv2.resize(a, None, fx=f, fy=f, interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_CUBIC)
    return "data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", a, [cv2.IMWRITE_JPEG_QUALITY, 72])[1]).decode()


def _candidates(gray, holes, cut):
    """Bild in einer Ausrichtung deuten: (Güte, Spalten, Graubild)."""
    flat, has_table = rectify(gray, cut)
    ink = flatten(flat)
    layouts = []
    if has_table and (layout := table_layout(ink)):
        layouts.append(layout)
    if not layouts:                                            # ohne Linien: Zeilen und Spalten aus der Lage der Schrift
        horiz, vert = line_masks(pale_mask(ink), frac=9)
        comps, lab = components(ink, cv2.dilate(horiz | vert, np.ones((3, 3), np.uint8)))
        big = [c for c in comps if c[3] - c[1] > 14 and c[3] - c[1] < flat.shape[0] / 6]
        if len(big) >= holes:
            size = float(np.median([c[3] - c[1] for c in big]))
            big = [c for c in big if c[3] - c[1] > .45 * size]
            swap = [(y0, x0, y1, x1, a, i, m[::-1]) for x0, y0, x1, y1, a, i, m in big]
            for free, turned in ((free_layout(big, holes, size), False), (free_layout(swap, holes, size), True)):
                if free:
                    layouts.append((big, lab, *(free[::-1] if turned else free)))
            layouts.append((big, lab, clusters([c[6][1] for c in big], .45 * size), column_cuts(big, size)))
    best = (0, [], flat)
    for comps, lab, ys, xs in layouts:
        if len(ys) > 60 or len(xs) > 60:
            continue
        cells = read_cells(ink, comps, lab, ys, xs)
        for grid in (cells, [list(col) for col in zip(*cells)]):               # Bahnen als Zeilen oder als Spalten
            blocks, score = index_blocks(grid, holes)
            if not blocks:
                blocks, score = guess_blocks(grid, holes), 1
            if not blocks:
                continue
            cols = [(c, s) for c in score_columns(grid, blocks, holes) if (s := solve(c, holes))]
            if cols and score * 10 + len(cols) > best[0]:
                best = (score * 10 + len(cols), cols, flat)
    return best


def read_sheet(raw, holes):
    """Schläge aller erkannten Spieler; sure markiert Felder, die ohne Zweifel gelesen wurden."""
    gray = load(raw)
    try:
        best = (0, [], gray)
        # erst aufrecht (mit und ohne Zuschnitt auf den Zettel), dann quer und auf dem Kopf
        for turns, cut in ((0, True), (0, False), (1, True), (3, True), (2, True)):
            cand = _candidates(np.ascontiguousarray(np.rot90(gray, turns)), holes, cut)
            if cand[0] > best[0]:
                best = cand
            if best[0] >= 10 * max(2, .6 * holes):
                break
    except cv2.error as e:
        raise ValueError(f"OpenCV: {e}") from e
    _, cols, flat = best
    return {"columns": [{**s, "images": [crop_png(flat, c) if c else None for c in col["cells"]]} for col, s in cols[:MAX_COLUMNS]]}
