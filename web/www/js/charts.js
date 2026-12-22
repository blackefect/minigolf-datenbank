// Diagramme (SVG ohne Bibliothek): Linien/Punkte über der Zeit oder gestapelte Säulen
// o = { title, sub, n, xLabel(i), type: 'line'|'stack', series: [{ name, cls, values, mark: 'line'|'dot'|'both' }],
//       yFmt, zero, tip(i) -> { head, rows: [{ name, cls, value, mark }], foot }, onClick(i) }
const charts = new Set();
function niceTicks(lo, hi, n = 4) {
  if (!(hi > lo)) { lo -= 1; hi += 1; }
  const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map(m => m * mag).find(x => x >= raw - 1e-9);
  const out = [];
  for (let v = Math.floor(lo / step) * step; v <= Math.ceil(hi / step) * step + step / 2; v += step) out.push(+v.toFixed(6));
  return out;
}
const vkey = (cls, mark) => `<i class="vkey vk-${mark === 'dot' ? 'dot' : mark === 'bar' ? 'bar' : 'line'}" style="background:var(${cls})"></i>`;
function mountChart(el, o) {
  el._chart = o; charts.add(el);
  const leg = o.series.filter(s => !s.noLegend).concat(o.legendExtra || []);
  const legend = leg.length > 1 ? `<div class="vlegend">${leg.map(s => `<span>${vkey(s.cls, o.type === 'stack' ? 'bar' : s.mark === 'line' ? 'line' : 'dot')}${esc(s.name)}</span>`).join('')}</div>` : '';
  el.innerHTML = `<div class="vhead"><b>${esc(o.title)}</b>${o.sub ? `<span>${esc(o.sub)}</span>` : ''}</div>${legend}<div class="vplot${o.onClick ? ' click' : ''}"></div>`;
  drawChart(el);
}
function drawChart(el) {
  const o = el._chart, box = el.querySelector('.vplot'), W = Math.round(box.clientWidth);
  if (!W) return;   // unsichtbar (anderer Tab) – wird beim Anzeigen gezeichnet
  box.dataset.w = W;
  const H = o.height || (W < 500 ? 190 : 220), m = { l: 40, r: 10, t: 10, b: 24 }, n = o.n, pw = W - m.l - m.r, ph = H - m.t - m.b;
  const stackTot = i => o.series.reduce((a, s) => a + (s.values[i] || 0), 0);
  const vals = o.type === 'stack' ? Array.from({ length: n }, (_, i) => stackTot(i)) : o.series.flatMap(s => s.values).filter(v => v != null);
  if (!n || !vals.length) { box.innerHTML = '<p class="empty" style="margin:8px 0">Keine Daten im gewählten Zeitraum.</p>'; return; }
  let lo = o.zero ? 0 : Math.min(...vals), hi = Math.max(...vals);
  if (o.min != null) { lo = o.min; hi = Math.max(hi, o.max ?? 0, lo + 1); }
  else if (!o.zero) { const pad = (hi - lo) * .1 || .5; lo -= pad; hi += pad; }
  let ticks = o.integer ? niceTicks(lo, hi).filter(t => Number.isInteger(t)) : niceTicks(lo, hi);
  if (o.min != null) { ticks = ticks.filter(t => t > o.min); ticks.unshift(o.min); }   // Achse beginnt genau bei min (z. B. Platz 1)
  lo = ticks[0]; hi = ticks[ticks.length - 1];
  const band = o.type === 'stack' ? pw / n : 0;
  const X = i => m.l + (band ? band * (i + .5) : n > 1 ? pw * i / (n - 1) : pw / 2);
  const Y = v => o.invert ? m.t + (v - lo) / (hi - lo) * ph : m.t + ph - (v - lo) / (hi - lo) * ph;
  const dec = Math.max(0, -Math.floor(Math.log10(ticks[1] - ticks[0] || 1) + 1e-9));   // Nachkommastellen passend zur Schrittweite
  let g = ticks.map(t => `<line class="grid" x1="${m.l}" x2="${W - m.r}" y1="${Y(t)}" y2="${Y(t)}"/><text class="ytick" x="${m.l - 6}" y="${Y(t) + 4}">${o.yFmt(t, dec)}</text>`).join('');
  const every = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(pw / 100))));
  for (let i = 0; i < n; i += every) {
    const lab = o.xLabel(i), half = lab.length * 3.2, x = X(i);
    const anchor = x + half > W ? ' style="text-anchor:end"' : x - half < 0 ? ' style="text-anchor:start"' : '';
    g += `<text class="xtick" x="${anchor.includes('end') ? W : anchor ? 0 : x}" y="${H - 6}"${anchor}>${esc(lab)}</text>`;
  }
  g += `<rect class="band" visibility="hidden" y="${m.t}" height="${ph}" width="${Math.max(band, 0)}"/><line class="xh" visibility="hidden" y1="${m.t}" y2="${m.t + ph}"/>`;
  if (o.type === 'stack') {
    const bw = Math.min(24, Math.max(3, band * .62)), r = 4;
    for (let i = 0; i < n; i++) {
      let base = 0; const segs = o.series.map(s => s.values[i] || 0), top = segs.findLastIndex(v => v > 0);
      segs.forEach((v, k) => {
        if (!v) return;
        const yb = Y(base), yt = Y(base + v), x = X(i) - bw / 2; base += v;
        const yb2 = k > 0 && segs.slice(0, k).some(Boolean) ? yb - 2 : yb;   // 2px Fuge zwischen Segmenten
        const h = yb2 - yt; if (h <= 0) return;
        const rr = k === top ? Math.min(r, h, bw / 2) : 0;
        g += `<path fill="var(${o.series[k].cls})" d="M${x},${yb2}V${yt + rr}Q${x},${yt} ${x + rr},${yt}H${x + bw - rr}Q${x + bw},${yt} ${x + bw},${yt + rr}V${yb2}Z"/>`;
      });
    }
  } else {
    o.series.forEach(s => {
      if (s.mark !== 'dot') {
        let d = '', pen = false;
        s.values.forEach((v, i) => { if (v == null) { pen = false; return; } d += `${pen ? 'L' : 'M'}${X(i).toFixed(1)},${Y(v).toFixed(1)}`; pen = true; });
        g += `<path class="ln" stroke="var(${s.cls})" d="${d}"${s.faint ? ' stroke-width="1.25" stroke-opacity=".35"' : ''}/>`;
      }
      if (!s.faint && (s.mark === 'dot' || (s.mark === 'both' && n <= 40)))
        s.values.forEach((v, i) => { if (v != null) g += `<circle class="dt" fill="var(${s.cls})" cx="${X(i)}" cy="${Y(v)}" r="${n > 120 ? 3.5 : 4.5}"/>`; });
    });
  }
  box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" tabindex="0" role="img" aria-label="${esc(o.title)}${o.sub ? ', ' + esc(o.sub) : ''}">${g}</svg>`;
  const svg = box.firstChild, xh = svg.querySelector('.xh'), bd = svg.querySelector('.band');
  let cur = -1;
  const show = (i, cx, cy) => {
    cur = i;
    if (band) { bd.setAttribute('x', X(i) - band / 2); bd.setAttribute('visibility', 'visible'); }
    else { xh.setAttribute('x1', X(i)); xh.setAttribute('x2', X(i)); xh.setAttribute('visibility', 'visible'); }
    showTip(o.tip(i), cx, cy);
  };
  const hide = () => { cur = -1; xh.setAttribute('visibility', 'hidden'); bd.setAttribute('visibility', 'hidden'); hideTip(); };
  const idxAt = px => { const rel = px - m.l; return Math.max(0, Math.min(n - 1, band ? Math.floor(rel / band) : n > 1 ? Math.round(rel / pw * (n - 1)) : 0)); };
  const scale = () => svg.getBoundingClientRect().width / W;
  svg.addEventListener('pointermove', e => { const r = svg.getBoundingClientRect(); show(idxAt((e.clientX - r.left) / scale()), e.clientX, e.clientY); });
  svg.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse') hide(); });
  svg.addEventListener('blur', hide);
  if (o.onClick) svg.addEventListener('click', e => { const r = svg.getBoundingClientRect(); const i = idxAt((e.clientX - r.left) / scale()); hide(); o.onClick(i); });
  svg.addEventListener('keydown', e => {   // Tastatur: Pfeile wählen den Punkt, Enter öffnet
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End', 'Enter'].includes(e.key)) return;
    e.preventDefault();
    if (e.key === 'Enter') return cur >= 0 && o.onClick && o.onClick(cur);
    const i = e.key === 'Home' ? 0 : e.key === 'End' ? n - 1 : Math.max(0, Math.min(n - 1, (cur < 0 ? n - 1 : cur) + (e.key === 'ArrowLeft' ? -1 : e.key === 'ArrowRight' ? 1 : 0)));
    const r = svg.getBoundingClientRect(); show(i, r.left + X(i) * scale(), r.top + m.t * scale() + 20);
  });
}
let tipEl = null;
function showTip(t, cx, cy) {
  if (!t) return hideTip();
  tipEl ||= document.body.appendChild(Object.assign(document.createElement('div'), { className: 'vtip' }));
  tipEl.replaceChildren();
  const add = (cls, text) => tipEl.appendChild(Object.assign(document.createElement('div'), { className: cls, textContent: text }));
  add('h', t.head);
  t.rows.forEach(r => {
    const row = add('r', '');
    row.insertAdjacentHTML('beforeend', vkey(r.cls, r.mark || 'line'));
    row.appendChild(Object.assign(document.createElement('b'), { textContent: r.value }));
    row.appendChild(Object.assign(document.createElement('span'), { textContent: r.name }));
  });
  if (t.foot) add('f', t.foot);
  tipEl.style.display = 'block';
  const w = tipEl.offsetWidth, h = tipEl.offsetHeight;
  tipEl.style.left = Math.max(6, Math.min(innerWidth - w - 6, cx + 14 + w > innerWidth ? cx - w - 14 : cx + 14)) + 'px';
  tipEl.style.top = Math.max(6, Math.min(innerHeight - h - 6, cy - h - 12)) + 'px';
}
function hideTip() { if (tipEl) tipEl.style.display = 'none'; }
function redrawCharts() {
  for (const el of charts) {
    if (!el.isConnected) { charts.delete(el); continue; }
    const box = el.querySelector('.vplot');
    if (box && box.clientWidth && +box.dataset.w !== Math.round(box.clientWidth)) drawChart(el);
  }
}
addEventListener('resize', () => { clearTimeout(redrawCharts.t); redrawCharts.t = setTimeout(redrawCharts, 120); });
addEventListener('scroll', hideTip, { passive: true });

// Gespielte Runden je Zeitraum (gestapelt nach Rundenart) aus stats.timeline
function roundsChartSpec(st, extra = {}) {
  const tl = st.timeline.slice().reverse(), pl = i => periodLabel(tl[i].period, st.group), nR = v => `${v} ${v == 1 ? 'Runde' : 'Runden'}`;
  return { title: 'Gespielte Runden', n: tl.length, xLabel: pl, type: 'stack', zero: true, integer: true, yFmt: v => num(v, 0),
    series: [{ name: 'Training', cls: '--c-tr', values: tl.map(t => +t.rounds_tr || 0) }, { name: 'Turnier', cls: '--c-tu', values: tl.map(t => +t.rounds_tu || 0) }],
    tip: i => ({ head: `${pl(i)} · ${nR(tl[i].rounds)}`, rows: [{ name: 'Training', cls: '--c-tr', mark: 'bar', value: tl[i].rounds_tr || 0 }, { name: 'Turnier', cls: '--c-tu', mark: 'bar', value: tl[i].rounds_tu || 0 }] }),
    ...extra };
}
// Entwicklung je Runde (Spieler- und Anlagenansicht): Punkte je Runde, dazu gleitender Schnitt bzw. Bestwert bis dahin
const dateTick = (rs) => {
  const span = rs.length ? (new Date(rs[rs.length - 1].played_on) - new Date(rs[0].played_on)) / 864e5 : 0;
  return d => span > 300 ? new Date(d + 'T00:00').toLocaleDateString('de-DE', { month: 'short', year: '2-digit' }) : fmtShort(d);
};
function roundChart(el, rsDesc, mode) {
  const rs = rsDesc.slice().reverse(), n = rs.length;
  if (n < 2) { el.innerHTML = ''; charts.delete(el); return; }
  const perHole = mode === 'player', val = r => perHole ? r.total / r.holes : r.total;
  const fmt = v => perHole ? num(v, 2) : num(v, 0);
  const ser = k => rs.map(r => r.kind === k ? val(r) : null);
  let extra;
  if (perHole) {   // gleitender Schnitt der letzten 5 Runden (alle Arten)
    const w = 5; extra = { name: `Ø der letzten ${w} Runden`, cls: '--muted', mark: 'line',
      values: rs.map((_, i) => i < 2 ? null : rs.slice(Math.max(0, i - w + 1), i + 1).reduce((a, r) => a + val(r), 0) / Math.min(w, i + 1)) };
  } else {
    let best = Infinity; extra = { name: 'Bestwert bis dahin', cls: '--muted', mark: 'line', values: rs.map(r => (best = Math.min(best, r.total))) };
  }
  const series = [{ name: 'Training', cls: '--c-tr', mark: 'dot', values: ser('training') }, { name: 'Turnier', cls: '--c-tu', mark: 'dot', values: ser('turnier') }]
    .filter(s => s.values.some(v => v != null)).concat(n >= 3 ? [extra] : []);
  const courses = new Set(rs.map(r => r.course_id)).size, xl = dateTick(rs);
  mountChart(el, {
    title: perHole ? 'Entwicklung je Runde' : 'Ergebnisse je Runde',
    sub: (perHole ? 'Schnitt je Bahn' : 'Schläge') + ' · weniger ist besser' + (perHole && courses > 1 ? ` · ${courses} Anlagen, unterschiedlich schwer` : ''),
    n, xLabel: i => xl(rs[i].played_on), type: 'line', series, yFmt: (v, d) => num(v, d),
    tip: i => { const r = rs[i];
      return { head: `${fmtDate(r.played_on)} · ${perHole ? r.course : r.player}`,
        rows: [{ name: `${KIND_LABEL[r.kind]} · ${perHole ? r.total + ' Schläge' : num(r.total / r.holes, 2) + ' je Bahn'}`, cls: r.kind === 'turnier' ? '--c-tu' : '--c-tr', mark: 'dot', value: fmt(val(r)) },
               ...(n >= 3 && extra.values[i] != null ? [{ name: extra.name, cls: '--muted', value: fmt(extra.values[i]) }] : [])],
        foot: 'Klicken zeigt die Runde' }; },
    onClick: i => openRound(rs[i].id),
  });
}
