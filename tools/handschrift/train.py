import sys, time, numpy as np, torch, torch.nn as nn, torch.nn.functional as F
torch.manual_seed(0); torch.set_num_threads(2); EP = int(sys.argv[1])
L = lambda n: (lambda z: (z['x'], z['y'].astype(np.int64)))(np.load(f'/d/{n}.npz'))
tr = [L(n) for n in ('mn', 'pn', 'eu')]
X = torch.from_numpy(np.concatenate([a for a, _ in tr])); Y = torch.from_numpy(np.concatenate([b for _, b in tr])); print(len(X), flush=True)
test = {k: tuple(map(torch.from_numpy, L(n))) for k, n in (('MNIST', 'mt'), ('Pendigits', 'pt'), ('UJI', 'uj'))}
def block(i, o, s): return nn.Sequential(nn.Conv2d(i, o, 3, s, 1, bias=False), nn.BatchNorm2d(o), nn.ReLU(True))
net = nn.Sequential(block(1, 24, 1), block(24, 32, 2), block(32, 48, 1), block(48, 64, 2), block(64, 96, 1), nn.Dropout2d(.1),
                    nn.Flatten(), nn.Linear(96*49, 96), nn.ReLU(True), nn.Dropout(.3), nn.Linear(96, 10))
def aug(x):
    n = len(x); x = x.float().unsqueeze(1)/255; r = lambda a, b: torch.rand(n)*(b-a)+a
    k = torch.rand(n); d = F.max_pool2d(x, 3, 1, 1); e = -F.max_pool2d(-x, 2, 1)
    e = F.pad(e, (0, 1, 0, 1)); x = torch.where((k < .25)[:, None, None, None], d, x); x = torch.where((k > .9)[:, None, None, None], .5*e+.5*x, x)
    a, sh, sx, sy = r(-.26, .26), r(-.3, .3), r(.8, 1.3), r(.8, 1.2)
    th = torch.stack([torch.stack([a.cos()*sx, (-a.sin()+sh)*sy, r(-.12, .12)], 1), torch.stack([a.sin()*sx, a.cos()*sy, r(-.12, .12)], 1)], 1)
    g = F.affine_grid(th, x.shape, align_corners=False)
    g = g + F.interpolate(torch.randn(n, 2, 5, 5)*.055, 28, mode='bicubic', align_corners=True).permute(0, 2, 3, 1)   # krakelig
    x = F.grid_sample(x, g, align_corners=False)
    for i in range(0, n, 12):                       # Reste von Tabellenlinien am Rand
        p, w, v = int(torch.randint(0, 28, (1,))), int(torch.randint(1, 3, (1,))), float(torch.rand(1)*.6+.4)
        s = [x[i, 0, :w, p:p+12], x[i, 0, -w:, p:p+12], x[i, 0, p:p+12, :w], x[i, 0, p:p+12, -w:]][int(torch.randint(0, 4, (1,)))]
        s.fill_(v)
    return (x + torch.randn_like(x)*.05*r(0, 1)[:, None, None, None]).clamp(0, 1)
BS = 256; steps = EP*(len(X)//BS); opt = torch.optim.AdamW(net.parameters(), 1e-3, weight_decay=1e-3)
sch = torch.optim.lr_scheduler.OneCycleLR(opt, 4e-3, total_steps=steps); t0 = time.time()
def ev():
    net.eval(); out = []
    with torch.no_grad():
        for k, (x, y) in test.items():
            p = torch.cat([net(b.float().unsqueeze(1)/255) for b in x.split(1000)]); m = (y >= 1) & (y <= 7); q = p[m][:, 1:8].argmax(1)+1; t = y[m]
            c = {f'{a}>{b}': int(((t == a) & (q == b)).sum()) for a in range(1, 8) for b in range(1, 8) if a != b}
            out.append(f"{k} alle {(p.argmax(1)==y).float().mean()*100:.2f}% 1-7 {(q==t).float().mean()*100:.2f}% {sorted([(v, k) for k, v in c.items() if v], reverse=True)[:4]}")
    net.train(); return ' | '.join(out)
for ep in range(EP):
    for i in torch.randperm(len(X)).split(BS)[:len(X)//BS]:
        loss = F.cross_entropy(net(aug(X[i])), Y[i], label_smoothing=.03); opt.zero_grad(); loss.backward(); opt.step(); sch.step()
    print(ep+1, f'{time.time()-t0:.0f}s', f'{loss.item():.3f}', ev(), flush=True)
    net.eval(); torch.onnx.export(net, torch.zeros(1, 1, 28, 28), '/d/digits.onnx', input_names=['x'], output_names=['y'], dynamic_axes={'x': {0: 'n'}, 'y': {0: 'n'}}, opset_version=13, dynamo=False); net.train()
