import sys, io, time, numpy as np, cv2
sys.path.insert(0, '/api'); cv2.setNumThreads(1)
from PIL import Image, ImageDraw, ImageFont
import handwriting as H
pt, uj = np.load('/d/pt.npz'), np.load('/d/uj.npz')
X = np.concatenate([pt['x'], uj['x']]); Y = np.concatenate([pt['y'], uj['y']]); BY = [np.flatnonzero(Y == d) for d in range(10)]
BYU = [np.flatnonzero(uj['y'] == d) + len(pt['y']) for d in range(10)]
def put(img, d, cx, cy, h, rng, messy, ink):
    g = X[rng.choice(BYU[d] if rng.random() < .6 else BY[d])].astype(np.float32)
    s = h/22; a = rng.normal(0, .12*messy); sh = rng.normal(.1, .14*messy)
    n = int(28*s*1.5); M = np.float32([[np.cos(a)*s, (-np.sin(a)+sh)*s, 0], [np.sin(a)*s, np.cos(a)*s*rng.uniform(.85, 1.1), 0]])
    M[:, 2] = n/2 - M[:, :2] @ [14, 14]
    g = cv2.warpAffine(g, M, (n, n), flags=cv2.INTER_CUBIC); g = np.clip((g-90)*2.2, 0, 255)/255*ink
    y, x = int(cy-n/2), int(cx-n/2); H_, W_ = img.shape; y0, x0 = max(0, y), max(0, x); y1, x1 = min(H_, y+n), min(W_, x+n)
    if y1 > y0 and x1 > x0: r = img[y0:y1, x0:x1]; r[:] = r*(1-g[y0-y:y1-y, x0-x:x1-x])
def number(img, v, cx, cy, h, rng, messy, ink):
    ds = str(v); w = h*.62
    for i, d in enumerate(ds): put(img, int(d), cx+(i-(len(ds)-1)/2)*w*1.15, cy, h, rng, messy, ink)
def printed(img, t, cx, cy, size):
    p = Image.fromarray(img.astype(np.uint8)); ImageDraw.Draw(p).text((cx, cy), str(t), fill=40, font=ImageFont.load_default(size), anchor='mm'); img[:] = np.asarray(p)
def card(kind, rng, messy=1.):
    P = int(rng.integers(2, 6)); N = 18; T = rng.choice(np.arange(1, 8), (P, N), p=[.22, .4, .2, .08, .05, .03, .02])
    ch, cw, ic, m = 46, int(rng.integers(62, 100)), 62, 60; ink = rng.uniform(.6, .92)
    dig = lambda im, v, x, y, k=1: number(im, v, x+rng.normal(0, 6*messy), y+rng.normal(0, 4.5*messy), ch*k*np.clip(rng.normal(.72, .1*messy), .45, 1.02), rng, messy, ink)
    if kind in ('A', 'E', 'D'): R, C = N+2, P+1
    if kind == 'B': R, C = P+1, N+2; cw = 56
    if kind == 'C': R, C = 11, 2*(P+1)
    wide = [ic if (kind != 'C' and c == 0) or (kind == 'C' and c % (P+1) == 0) else cw for c in range(C)]
    if kind == 'B': wide[0] = 150
    xs = m + np.concatenate([[0], np.cumsum(wide)]); ys = m + np.arange(R+1)*ch
    img = np.full((int(ys[-1])+m, int(xs[-1])+m), 238., np.float32); mid = lambda v, i: (v[i]+v[i+1])/2
    if kind in 'ABC':
        for y in ys: cv2.line(img, (int(xs[0]), int(y)), (int(xs[-1]), int(y)), 70, int(rng.integers(1, 4)))
        for x in xs: cv2.line(img, (int(x), int(ys[0])), (int(x), int(ys[-1])), 70, int(rng.integers(1, 4)))
    names = ['Anna', 'Bernd', 'Clara', 'Dora', 'Emil']
    if kind in 'AD':
        for h in range(N): (printed(img, h+1, mid(xs, 0), mid(ys, h+1), 24) if kind == 'A' else dig(img, h+1, mid(xs, 0), mid(ys, h+1), .9))
    if kind == 'A': printed(img, 'Bahn', mid(xs, 0), mid(ys, 0), 18); [printed(img, names[p], mid(xs, p+1), mid(ys, 0), 20) for p in range(P)]
    for p in range(P):
        for h in range(N):
            if kind in 'ADE': dig(img, T[p, h], mid(xs, p+1), mid(ys, h+1))
            if kind == 'B': dig(img, T[p, h], mid(xs, h+1), mid(ys, p+1))
            if kind == 'C': dig(img, T[p, h], mid(xs, (h//9)*(P+1)+p+1), mid(ys, h % 9+1))
        if kind == 'A' and rng.random() < .7: dig(img, T[p].sum(), mid(xs, p+1), mid(ys, N+1))
        if kind == 'B': printed(img, names[p], mid(xs, 0), mid(ys, p+1), 20); dig(img, T[p].sum(), mid(xs, N+1), mid(ys, p+1))
    if kind == 'B': [printed(img, h+1, mid(xs, h+1), mid(ys, 0), 22) for h in range(N)]
    if kind == 'C': [printed(img, h+1, mid(xs, (h//9)*(P+1)), mid(ys, h % 9+1), 24) for h in range(N)]
    # Foto: Perspektive, Licht, Rauschen
    h, w = img.shape; f = 1500/max(h, w); W, Hh = int(w*f)+260, int(h*f)+260; j = lambda: rng.normal(0, .018*messy, 2)*[W, Hh]
    base = np.float32([(130, 130), (W-130, 130), (W-130, Hh-130), (130, Hh-130)]); q = np.float32([b+j() for b in base])
    M = cv2.getPerspectiveTransform(np.float32([(0, 0), (w, 0), (w, h), (0, h)]), q)
    if rng.random() < .6: M = np.vstack([cv2.getRotationMatrix2D((W/2, Hh/2), rng.normal(0, 3), 1), [0, 0, 1]]) @ M
    o = cv2.warpPerspective(img, M, (W, Hh), borderValue=135)
    gx, gy = np.meshgrid(np.linspace(-1, 1, W), np.linspace(-1, 1, Hh)); o = o*(.82+.16*(gx*rng.uniform(-1, 1)+gy*rng.uniform(-1, 1)))
    o = cv2.GaussianBlur(o, (0, 0), rng.uniform(.6, 1.5)) + rng.normal(0, rng.uniform(2, 7), o.shape)
    return np.clip(o, 0, 255).astype(np.uint8), T
if __name__ == '__main__':
    n, messy = int(sys.argv[2]), float(sys.argv[3])
    for kind in sys.argv[1]:
        rng = np.random.default_rng(5); ok = tot = lost = cols = unsure = wrong_sure = 0; t0 = time.time(); bad = []
        for k in range(n):
            im, T = card(kind, rng, messy); b = cv2.imencode('.jpg', im, [1, 85])[1].tobytes(); r = H.read_sheet(b, 18)['columns']
            cols += len(T)
            if len(r) != len(T): lost += 1; bad.append((k, len(r), len(T)))
            for i, t in enumerate(T):
                if i >= len(r): tot += 18; continue
                s = np.array([v or 0 for v in r[i]['strokes']]); u = np.array(r[i]['sure']); ok += (s == t).sum(); tot += 18; unsure += (~u).sum(); wrong_sure += ((s != t) & u).sum()
        print(f"{kind} messy={messy}: Felder richtig {ok/tot*100:.1f}%  zum Prüfen markiert {unsure/tot*100:.1f}%  falsch & nicht markiert {wrong_sure/tot*100:.2f}%  Spaltenzahl falsch {lost}/{n} {bad[:6]} {(time.time()-t0)/n:.2f}s/Bild", flush=True)
