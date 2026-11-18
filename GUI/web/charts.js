// SVG-графики зависимостей: 8 различимых оттенков, прямые подписи, клик по точке.
const NS = 'http://www.w3.org/2000/svg';
export const HUES = ['#4CC9F0','#FFB454','#A3E635','#F72585','#8B5CF6','#34D399','#FBBF24','#60A5FA'];
const C = { text:'#E8EEFC', text2:'#9FB0D8', muted:'#5F6F92', grid:'#223052', line:'#243252', bad:'#FB7185' };
const el = (n, a = {}) => { const e = document.createElementNS(NS, n);
  for(const k in a) e.setAttribute(k, a[k]); return e; };
const num = (v, d = 2) => Number(v).toFixed(d);

function scaleTicks(lo, hi, n = 5){
  const span = (hi - lo) || 1, raw = span / n, mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const norm = raw / mag, step = (norm >= 5 ? 5 : norm >= 2 ? 2 : 1) * mag;
  const out = []; for(let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
  return out;
}

export function scatter(host, opts){
  const { rows, xget, yget, xlabel, logx = false, unit = 'мДж', onPick, empty } = opts;
  host.innerHTML = '';
  const data = rows.filter(r => xget(r) != null && yget(r) != null && (!logx || xget(r) > 0));
  if(!data.length){
    const d = document.createElement('div');
    d.style.cssText = 'height:100%;display:grid;place-items:center;color:#5F6F92;font-size:12.5px;text-align:center;padding:20px';
    d.textContent = empty || 'Нет данных';
    host.appendChild(d); return null;
  }
  const W = host.clientWidth || 460, H = host.clientHeight || 260;
  const pad = { l:58, r:22, t:16, b:38 };
  const svg = el('svg', { viewBox:`0 0 ${W} ${H}`, xmlns:NS, preserveAspectRatio:'none' });
  const tx = v => logx ? Math.log10(v) : v;
  const xs = data.map(xget).map(tx), ys = data.map(r => yget(r) * 1e3);
  let x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(0, ...ys), y1 = Math.max(...ys);
  const mx = (x1 - x0) || Math.abs(x1) || 1, my = (y1 - y0) || 1;
  x0 -= mx * .12; x1 += mx * .12; y0 -= my * .12; y1 += my * .16;
  const PX = v => pad.l + (tx(v) - x0) / (x1 - x0) * (W - pad.l - pad.r);
  const PY = v => pad.t + (1 - (v - y0) / (y1 - y0)) * (H - pad.t - pad.b);

  svg.appendChild(el('rect', { x:pad.l, y:pad.t, width:W - pad.l - pad.r, height:H - pad.t - pad.b,
    fill:'#0A1120', stroke:C.line, rx:6 }));
  const yts = scaleTicks(y0, y1, 5);
  yts.forEach(v => {
    svg.appendChild(el('line', { x1:pad.l, x2:W - pad.r, y1:PY(v), y2:PY(v), stroke:C.grid, 'stroke-width':1 }));
    const t = el('text', { x:pad.l - 8, y:PY(v) + 4, fill:C.text2, 'font-size':10,
      'text-anchor':'end', 'font-family':'monospace' }); t.textContent = num(v, Math.abs(v) < 1 ? 3 : 1);
    svg.appendChild(t);
  });
  const xts = logx
    ? Array.from({ length:Math.floor(x1) - Math.ceil(x0) + 1 }, (_, k) => Math.pow(10, Math.ceil(x0) + k))
        .filter(v => tx(v) >= x0 && tx(v) <= x1)
    : scaleTicks(x0, x1, 5);
  xts.forEach(v => {
    svg.appendChild(el('line', { x1:PX(v), x2:PX(v), y1:pad.t, y2:H - pad.b, stroke:C.grid, 'stroke-width':1 }));
    const t = el('text', { x:PX(v), y:H - pad.b + 15, fill:C.text2, 'font-size':10,
      'text-anchor':'middle', 'font-family':'monospace' });
    t.textContent = Math.abs(v) >= 1000 ? v.toExponential(0) : num(v, Math.abs(v) < 1 ? 2 : 0);
    svg.appendChild(t);
  });
  const mean = ys.reduce((a, b) => a + b, 0) / ys.length;
  svg.appendChild(el('line', { x1:pad.l, x2:W - pad.r, y1:PY(mean), y2:PY(mean),
    stroke:C.muted, 'stroke-dasharray':'5 4', 'stroke-width':1 }));
  const ml = el('text', { x:W - pad.r - 4, y:PY(mean) - 5, fill:C.muted, 'font-size':9,
    'text-anchor':'end', 'font-family':'monospace' });
  ml.textContent = `⟨W⟩ ${num(mean)} ${unit}`; svg.appendChild(ml);

  const tip = document.createElement('div'); tip.className = 'ctip'; host.appendChild(tip);
  data.forEach((r, k) => {
    const cx = PX(xget(r)), cy = PY(ys[k]), neg = ys[k] <= 0;
    const col = neg ? C.bad : HUES[k % HUES.length];
    const c = el('circle', { cx, cy, r:6.5, fill:col, stroke:'#0A1120', 'stroke-width':1.6, class:'pt' });
    if(neg) c.setAttribute('stroke-dasharray', '2 2');
    c.addEventListener('mouseenter', () => {
      tip.innerHTML = `<b>${r.sample_name}</b><br>${xlabel}: ${num(xget(r), 2)}<br>W: ${num(ys[k], 3)} ${unit}`;
      const hr = host.getBoundingClientRect();
      tip.style.left = Math.min(hr.width - 150, cx + 12) + 'px';
      tip.style.top = Math.max(0, cy - 46) + 'px'; tip.style.opacity = 1;
    });
    c.addEventListener('mouseleave', () => { tip.style.opacity = 0; });
    c.addEventListener('click', () => onPick?.(r.sample_name));
    svg.appendChild(c);
    const lb = el('text', { x:cx + 9, y:cy - 7, fill:C.text2, 'font-size':9.5, 'font-family':'monospace' });
    lb.textContent = r.sample_name; svg.appendChild(lb);
  });
  const xl = el('text', { x:(W + pad.l) / 2, y:H - 4, fill:C.muted, 'font-size':10, 'text-anchor':'middle' });
  xl.textContent = xlabel + (logx ? ' (лог.)' : ''); svg.appendChild(xl);
  const yl = el('text', { x:14, y:H / 2, fill:C.muted, 'font-size':10, 'text-anchor':'middle',
    transform:`rotate(-90 14 ${H / 2})` }); yl.textContent = 'W, ' + unit; svg.appendChild(yl);
  host.appendChild(svg);
  return svg;
}

export function bars(host, rows, onPick){
  host.innerHTML = '';
  if(!rows.length){ host.innerHTML = '<div style="display:grid;place-items:center;height:100%;color:#5F6F92;font-size:12px">Нет данных</div>'; return; }
  const W = host.clientWidth || 600, H = host.clientHeight || 130, pad = { l:44, r:12, t:12, b:22 };
  const svg = el('svg', { viewBox:`0 0 ${W} ${H}`, xmlns:NS, preserveAspectRatio:'none' });
  const vals = rows.map(r => (r.energy || 0) * 1e3);
  const max = Math.max(...vals, 0.001), min = Math.min(0, ...vals);
  const bw = (W - pad.l - pad.r) / rows.length;
  const PY = v => pad.t + (1 - (v - min) / (max - min)) * (H - pad.t - pad.b);
  svg.appendChild(el('line', { x1:pad.l, x2:W - pad.r, y1:PY(0), y2:PY(0), stroke:C.line }));
  rows.forEach((r, k) => {
    const v = vals[k], x = pad.l + k * bw + bw * .18, y = Math.min(PY(v), PY(0));
    const h = Math.max(2, Math.abs(PY(v) - PY(0)));
    const rect = el('rect', { x, y, width:bw * .64, height:h, rx:3,
      fill:v <= 0 ? C.bad : HUES[k % HUES.length], opacity:.9, class:'pt' });
    rect.addEventListener('click', () => onPick?.(r.sample_name));
    svg.appendChild(rect);
    const t = el('text', { x:x + bw * .32, y:H - 6, fill:C.text2, 'font-size':9.5,
      'text-anchor':'middle', 'font-family':'monospace' }); t.textContent = r.sample_name;
    svg.appendChild(t);
    const vt = el('text', { x:x + bw * .32, y:y - 4, fill:C.muted, 'font-size':9,
      'text-anchor':'middle', 'font-family':'monospace' }); vt.textContent = num(v, 2);
    svg.appendChild(vt);
  });
  const yl = el('text', { x:8, y:pad.t + 8, fill:C.muted, 'font-size':9.5, 'font-family':'monospace' });
  yl.textContent = num(max, 1); svg.appendChild(yl);
  host.appendChild(svg);
}

export function spark(host, t, i, color = '#FFB454'){
  host.innerHTML = '';
  if(!t || !t.length) return;
  const W = host.clientWidth || 340, H = 64;
  const svg = el('svg', { viewBox:`0 0 ${W} ${H}`, xmlns:NS, preserveAspectRatio:'none' });
  const xmax = Math.max(...t, 1e-6), ymax = Math.max(...i, 1e-6);
  const ly = v => H - 4 - (Math.log10(1 + Math.abs(v) / .1) / Math.log10(1 + ymax / .1)) * (H - 10);
  let d = '';
  t.forEach((x, k) => { d += (k ? 'L' : 'M') + (x / xmax * (W - 8) + 4).toFixed(1) + ' ' + ly(i[k]).toFixed(1); });
  svg.appendChild(el('path', { d, fill:'none', stroke:color, 'stroke-width':1.4, 'stroke-linejoin':'round' }));
  host.appendChild(svg);
}

export function download(name, blob){
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}
export function svgBlob(svg){
  const clone = svg.cloneNode(true);
  clone.setAttribute('xmlns', NS);
  const bg = document.createElementNS(NS, 'rect');
  bg.setAttribute('width', '100%'); bg.setAttribute('height', '100%'); bg.setAttribute('fill', '#0A1120');
  clone.insertBefore(bg, clone.firstChild);
  return new Blob([new XMLSerializer().serializeToString(clone)], { type:'image/svg+xml' });
}
export function svgPng(svg, name){
  const blob = svgBlob(svg), url = URL.createObjectURL(blob), img = new Image();
  img.onload = () => {
    const vb = svg.viewBox.baseVal, cv = document.createElement('canvas');
    cv.width = vb.width * 2; cv.height = vb.height * 2;
    const c = cv.getContext('2d'); c.fillStyle = '#0A1120'; c.fillRect(0, 0, cv.width, cv.height);
    c.drawImage(img, 0, 0, cv.width, cv.height);
    cv.toBlob(b => { download(name, b); URL.revokeObjectURL(url); });
  };
  img.onerror = () => URL.revokeObjectURL(url);
  img.src = url;
}