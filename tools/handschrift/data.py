"""Datensätze einheitlich auf 28x28 (Tinte=1, längste Seite 22 px, Box zentriert) bringen."""
import gzip, re, sys
import numpy as np, cv2
rng = np.random.default_rng(1)
cv2.setNumThreads(1)

def normalize(a):
    """a: uint8, Tinte hell. -> 28x28 uint8; identisch zur Laufzeit (handwriting.py)."""
    ys, xs = np.where(a > 60)
    if len(ys) < 4: return None
    a = a[ys.min():ys.max()+1, xs.min():xs.max()+1]
    f = 22 / max(a.shape)
    h, w = max(1, round(a.shape[0]*f)), max(1, round(a.shape[1]*f))
    a = cv2.resize(a, (w, h), interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_LINEAR)
    m = int(a.max());  a = (a.astype(np.float32) * 255 / max(m, 1)).astype(np.uint8)
    out = np.zeros((28, 28), np.uint8); y, x = (28-h)//2, (28-w)//2
    out[y:y+h, x:x+w] = a
    return out

def render(strokes, t=None):
    p = np.concatenate(strokes); lo, hi = p.min(0), p.max(0); s = 100 / max((hi-lo).max(), 1e-6)
    t = t or int(rng.integers(5, 17))
    c = np.zeros((140, 140), np.uint8)
    for st in strokes:
        q = ((st-lo)*s+20).round().astype(np.int32)
        if len(q) == 1: cv2.circle(c, tuple(int(v) for v in q[0]), t//2, 255, -1)
        else: cv2.polylines(c, [q.reshape(-1,1,2)], False, 255, t, cv2.LINE_AA)
    return normalize(c)

def mnist(kind):
    x = np.frombuffer(gzip.open(f'/d/{kind}-images-idx3-ubyte.gz').read(), np.uint8, offset=16).reshape(-1,28,28)
    y = np.frombuffer(gzip.open(f'/d/{kind}-labels-idx1-ubyte.gz').read(), np.uint8, offset=8)
    return np.stack([normalize(a) for a in x]), y

def pen(kind, reps):
    X, Y, st, cur, lab = [], [], [], None, None
    def flush():
        if st and lab is not None:
            for _ in range(reps): X.append(render(st)); Y.append(lab)
    for l in open(f'/d/pendigits-orig.{kind}', errors='replace'):
        if l.startswith('.SEGMENT'): flush(); st = []; lab = int(re.search(r'"(\d)"', l)[1])
        elif l.startswith('.PEN_DOWN'): cur = []
        elif l.startswith('.PEN_UP'): st += [np.array(cur, float)*[1,-1]] if cur else []; cur = None
        elif cur is not None and re.match(r'\s*-?\d+\s+-?\d+', l): cur.append([float(v) for v in l.split()[:2]])
    flush(); return np.stack(X), np.array(Y, np.uint8)

def uji():
    X, Y, lab, st = [], [], None, []
    for l in open('/d/uji2.txt', encoding='utf8'):
        if l.startswith('WORD'):
            if lab is not None: X.append(render(st, 9)); Y.append(lab)
            t = l.split()[1]; lab = int(t) if t in '0123456789' else None; st = []
        elif 'POINTS' in l and lab is not None:
            st.append(np.array(l.split('#')[1].split(), float).reshape(-1,2))
    if lab is not None: X.append(render(st, 9)); Y.append(lab)
    return np.stack(X), np.array(Y, np.uint8)

def curve(pts, wob):
    pts = np.array(pts, float); out = []
    for a, b in zip(pts[:-1], pts[1:]):
        n = np.array([-(b-a)[1], (b-a)[0]]); m = (a+b)/2 + n*rng.normal(0, wob)
        t = np.linspace(0, 1, 12)[:, None]; out.append((1-t)**2*a + 2*t*(1-t)*m + t*t*b)
    return np.concatenate(out)

def europe(n):
    """Ziffern in deutscher Schreibweise: 1 mit Aufstrich, 7 mit Querstrich."""
    X, Y = [], []; u, N = rng.uniform, rng.normal
    for _ in range(n):
        j = lambda x, y, s=.04: (x+N(0,s), y+N(0,s))
        k = rng.random()
        if k < .55:   # 1: Aufstrich flach bis steil, kurz bis fast halbe Höhe, manchmal mit Fuß
            w, d = u(.12, .55), u(.12, .55); foot = N(0, .06)
            s = [curve([(-w, d), (0, 0), (foot, 1)], .06)]
            if rng.random() < .12: s.append(curve([j(-.25, 1), j(.25, 1)], .04))
            X.append(render(s)); Y.append(1)
        else:         # 7: Dach waagerecht, optional Haken links, meist Querstrich
            w = u(.4, .75); s = []; end = u(-.05, .45)*w
            top = [j(0, 0), j(w, u(-.08, .08), .02), j(end, 1)]
            if rng.random() < .3: top = [j(.0, u(.08, .2), .02)] + top
            s.append(curve(top, .07))
            if rng.random() < .8:
                y = u(.38, .62); cx = w+(end-w)*y; l = u(.12, .3); s.append(curve([(cx-l, y+N(0,.05)), (cx+l, y+N(0,.05))], .06))
            X.append(render(s)); Y.append(7)
    return np.stack(X), np.array(Y, np.uint8)

job = sys.argv[1]
r = {'mn': lambda: mnist('train'), 'mt': lambda: mnist('t10k'), 'pn': lambda: pen('tra', 5), 'pt': lambda: pen('tes', 1),
     'uj': uji, 'eu': lambda: europe(24000)}[job]()
np.savez_compressed(f'/d/{job}.npz', x=r[0], y=r[1]); print(job, r[0].shape, np.bincount(r[1], minlength=10))
