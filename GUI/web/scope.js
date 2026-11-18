// Осциллограф: symlog-канвас с фосфорным свечением, зумом, панорамой и живым порогом.
const PAL = { amber:'#FFB454', cyan:'#4CC9F0', lime:'#A3E635', magenta:'#F72585',
              violet:'#8B5CF6', text:'#E8EEFC', text2:'#9FB0D8', muted:'#5F6F92',
              grid:'#223052', line:'#243252', field:'#0A1120' };

const sgn = Math.sign;
function fwd(v, L, on){ if(!on) return v; const a = Math.abs(v);
  return sgn(v) * (a <= L ? a / L : 1 + Math.log10(a / L)); }
function inv(y, L, on){ if(!on) return y; const a = Math.abs(y);
  return sgn(y) * (a <= 1 ? a * L : L * Math.pow(10, a - 1)); }
function nice(lo, hi, n){ const span = hi - lo || 1, raw = span / n;
  const mag = Math.pow(10, Math.floor(Math.log10(raw))), norm = raw / mag;
  const step = (norm >= 5 ? 5 : norm >= 2 ? 2 : 1) * mag;
  const out = []; for(let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
  return out; }
function ticks(lo, hi, L, on){
  if(!on) return nice(lo, hi, 6);
  const max = Math.max(Math.abs(lo), Math.abs(hi)), vals = [0];
  for(let k = 0; k < 9; k++){ const b = L * Math.pow(10, k);
    for(const m of [1, 2, 5]){ const v = m * b; if(v <= max * 1.0001) vals.push(v); } }
  const all = lo < 0 ? vals.concat(vals.filter(v => v > 0).map(v => -v)) : vals;
  return all.filter(v => v >= lo - 1e-9 && v <= hi + 1e-9).sort((a, b) => a - b);
}
const fmt = (v) => { const a = Math.abs(v);
  if(a === 0) return '0'; if(a >= 1000) return v.toFixed(0);
  if(a >= 1) return v.toFixed(a >= 10 ? 1 : 2); return v.toFixed(a >= 0.1 ? 2 : 3); };

export function createScope(canvas, ledger, hooks = {}){
  const ctx = canvas.getContext('2d'), lctx = ledger.getContext('2d');
  const view = { glow:.6, lw:1.6, L:.1, grid:true, grat:true, voltage:false,
                 logx:true, logy:true, persist:false, palette:'amber' };
  let D = null, W = 0, H = 0, LW = 0, LH = 0, win = null, ghosts = [];
  let dirty = true, running = false, reveal = 1, busy = false, pulse = 0;
  let drag = null, cross = null, lastEmit = 0, thrLive = null;
  const pad = { l:64, r:58, t:26, b:34 };

  function fit(){
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const r = canvas.getBoundingClientRect();
    W = Math.max(320, r.width); H = Math.max(200, r.height);
    canvas.width = Math.floor(W * dpr); canvas.height = Math.floor(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const lr = ledger.getBoundingClientRect();
    LW = Math.max(320, lr.width); LH = Math.max(60, lr.height);
    ledger.width = Math.floor(LW * dpr); ledger.height = Math.floor(LH * dpr);
    lctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    requestDraw();
  }
  const plot = () => ({ x:pad.l, y:pad.t, w:Math.max(10, W - pad.l - pad.r), h:Math.max(10, H - pad.t - pad.b) });
  function bounds(){
    if(!D || !D.t.length) return { x0:0, x1:1, y0:0, y1:1 };
    const xs = D.t, ys = D.i;
    const xmax = Math.max(...xs, 1e-3), ymax = Math.max(...ys, 1e-3);
    return { x0:fwd(Math.min(0, Math.min(...xs)), view.L, view.logx),
             x1:fwd(xmax * 1.04, view.L, view.logx),
             y0:0, y1:fwd(ymax * 1.35, view.L, view.logy) };
  }
  function resetView(){ win = bounds(); requestDraw(); }
  const X = v => { const p = plot(); return p.x + (fwd(v, view.L, view.logx) - win.x0) / (win.x1 - win.x0) * p.w; };
  const Y = v => { const p = plot(); return p.y + (1 - (fwd(v, view.L, view.logy) - win.y0) / (win.y1 - win.y0)) * p.h; };
  const invX = px => { const p = plot(); return inv(win.x0 + (px - p.x) / p.w * (win.x1 - win.x0), view.L, view.logx); };
  const invY = py => { const p = plot(); return inv(win.y0 + (1 - (py - p.y) / p.h) * (win.y1 - win.y0), view.L, view.logy); };
  const thr = () => thrLive != null ? thrLive : (D ? D.thr : 0);

  function requestDraw(){ dirty = true; if(!running){ running = true; requestAnimationFrame(frame); } }
  function frame(ts){
    running = false;
    let more = false;
    if(reveal < 1){ reveal = Math.min(1, reveal + .045); more = true; }
    if(busy){ pulse = (ts % 1400) / 1400; more = true; }
    dirty = false; draw(); drawLedger();
    if(more || dirty) requestDraw();
  }

  function trace(xs, ys, color, alpha, width, glow){
    const p = plot();
    ctx.save(); ctx.beginPath(); ctx.rect(p.x, p.y, p.w * reveal, p.h); ctx.clip();
    ctx.beginPath();
    let started = false;
    for(let k = 0; k < xs.length; k++){
      const px = X(xs[k]), py = Y(ys[k]);
      if(!isFinite(px) || !isFinite(py)) continue;
      if(!started){ ctx.moveTo(px, py); started = true; } else ctx.lineTo(px, py);
    }
    ctx.globalAlpha = alpha; ctx.strokeStyle = color; ctx.lineWidth = width;
    ctx.lineJoin = 'round'; ctx.lineCap = 'round';
    if(glow > 0){ ctx.shadowColor = color; ctx.shadowBlur = glow; }
    ctx.stroke(); ctx.restore();
  }

  function draw(){
    const p = plot();
    ctx.clearRect(0, 0, W, H);
    const g = ctx.createLinearGradient(0, p.y, 0, p.y + p.h);
    g.addColorStop(0, '#0C1526'); g.addColorStop(1, '#070C16');
    ctx.fillStyle = g; ctx.fillRect(p.x, p.y, p.w, p.h);
    ctx.font = '11px ui-monospace, monospace'; ctx.textBaseline = 'middle';
    if(!D || !D.t.length || !win){
      ctx.strokeStyle = PAL.line; ctx.lineWidth = 1; ctx.strokeRect(p.x + .5, p.y + .5, p.w, p.h);
      return;
    }
    const xlo = inv(win.x0, view.L, view.logx), xhi = inv(win.x1, view.L, view.logx);
    const ylo = inv(win.y0, view.L, view.logy), yhi = inv(win.y1, view.L, view.logy);
    const tx = ticks(xlo, xhi, view.L, view.logx), ty = ticks(ylo, yhi, view.L, view.logy);

    if(view.grat){
      ctx.save(); ctx.setLineDash([1, 4]); ctx.strokeStyle = 'rgba(76,201,240,.18)'; ctx.lineWidth = 1;
      for(let k = 1; k < 10; k++){
        const gx = p.x + p.w * k / 10, gy = p.y + p.h * k / 10;
        ctx.beginPath(); ctx.moveTo(gx, p.y); ctx.lineTo(gx, p.y + p.h); ctx.stroke();
        ctx.beginPath(); ctx.moveTo(p.x, gy); ctx.lineTo(p.x + p.w, gy); ctx.stroke();
      }
      ctx.restore();
    }
    if(view.grid){
      ctx.strokeStyle = 'rgba(34,48,82,.85)'; ctx.lineWidth = 1;
      tx.forEach(v => { const px = Math.round(X(v)) + .5; ctx.beginPath(); ctx.moveTo(px, p.y); ctx.lineTo(px, p.y + p.h); ctx.stroke(); });
      ty.forEach(v => { const py = Math.round(Y(v)) + .5; ctx.beginPath(); ctx.moveTo(p.x, py); ctx.lineTo(p.x + p.w, py); ctx.stroke(); });
    }
    if(D.interval){
      const a = X(0), b = X(D.interval[1]);
      ctx.fillStyle = 'rgba(76,201,240,.07)';
      ctx.fillRect(Math.max(p.x, a), p.y, Math.min(p.x + p.w, b) - Math.max(p.x, a), p.h);
    }
    ghosts.forEach((gh, k) => trace(gh.t, gh.i, PAL.cyan, .10 - k * .025, 1, 0));

    if(view.voltage && D.u && D.u.length){
      const umin = Math.min(...D.u), umax = Math.max(...D.u), sp = (umax - umin) || 1;
      ctx.save(); ctx.beginPath(); ctx.rect(p.x, p.y, p.w * reveal, p.h); ctx.clip();
      ctx.beginPath();
      D.t.forEach((t, k) => { const px = X(t), py = p.y + (1 - (D.u[k] - umin) / sp * .82 - .09) * p.h;
        k ? ctx.lineTo(px, py) : ctx.moveTo(px, py); });
      ctx.strokeStyle = PAL.cyan; ctx.globalAlpha = .85; ctx.lineWidth = 1.1;
      ctx.shadowColor = PAL.cyan; ctx.shadowBlur = view.glow * 8; ctx.stroke(); ctx.restore();
      ctx.fillStyle = PAL.cyan; ctx.textAlign = 'left';
      ctx.fillText(fmt(umax) + ' В', p.x + p.w + 6, p.y + 10);
      ctx.fillText(fmt(umin) + ' В', p.x + p.w + 6, p.y + p.h - 10);
    }
    const color = PAL[view.palette] || PAL.amber;
    trace(D.t, D.i, color, .22, view.lw * 3.2, view.glow * 26);
    trace(D.t, D.i, color, 1, view.lw, view.glow * 14);

    const vline = (v, c, label) => {
      const px = X(v); if(px < p.x - 2 || px > p.x + p.w + 2) return;
      ctx.save(); ctx.setLineDash([5, 4]); ctx.strokeStyle = c; ctx.lineWidth = 1.2; ctx.globalAlpha = .95;
      ctx.beginPath(); ctx.moveTo(px, p.y); ctx.lineTo(px, p.y + p.h); ctx.stroke(); ctx.restore();
      if(label){ ctx.fillStyle = c; ctx.textAlign = 'left'; ctx.fillText(label, px + 5, p.y + p.h - 9); }
    };
    if(D.interval){ vline(0, PAL.lime, 't=0'); vline(D.interval[1], PAL.violet, 't_end ' + fmt(D.interval[1]) + ' мкс'); }

    const ty2 = Y(thr());
    if(ty2 > p.y - 4 && ty2 < p.y + p.h + 4){
      ctx.save(); ctx.setLineDash([6, 4]); ctx.strokeStyle = PAL.magenta; ctx.lineWidth = 1.7;
      ctx.shadowColor = PAL.magenta; ctx.shadowBlur = 8 + (busy ? 8 * Math.sin(pulse * 6.28) : 0);
      ctx.beginPath(); ctx.moveTo(p.x, ty2); ctx.lineTo(p.x + p.w, ty2); ctx.stroke(); ctx.restore();
      ctx.fillStyle = PAL.magenta; ctx.fillRect(p.x + p.w - 20, ty2 - 8, 20, 16);
      ctx.fillStyle = '#0A1120'; ctx.textAlign = 'center'; ctx.fillText('⇕', p.x + p.w - 10, ty2 + 1);
      ctx.fillStyle = PAL.magenta; ctx.textAlign = 'left';
      ctx.fillText('порог ' + fmt(thr()) + ' А', p.x + 6, ty2 - 10);
    }
    ctx.strokeStyle = PAL.line; ctx.lineWidth = 1; ctx.strokeRect(p.x + .5, p.y + .5, p.w, p.h);
    ctx.fillStyle = PAL.text2; ctx.textAlign = 'center';
    tx.forEach(v => ctx.fillText(fmt(v), X(v), p.y + p.h + 14));
    ctx.textAlign = 'right';
    ty.forEach(v => ctx.fillText(fmt(v), p.x - 8, Y(v)));
    ctx.textAlign = 'center'; ctx.fillStyle = PAL.muted;
    ctx.fillText('Время, мкс', p.x + p.w / 2, H - 8);
    ctx.save(); ctx.translate(14, p.y + p.h / 2); ctx.rotate(-Math.PI / 2);
    ctx.fillText('|Ток|, А', 0, 0); ctx.restore();
    ctx.textAlign = 'left'; ctx.fillStyle = PAL.text;
    ctx.font = '600 11px ui-monospace, monospace';
    ctx.fillText(`${D.sample} · ${D.shown}/${D.total} точек · Rsq ${D.rsq} Ом/кв`, p.x + 2, 12);
    if(D.error){
      ctx.fillStyle = PAL.warn || '#FBBF24'; ctx.textAlign = 'center';
      ctx.fillText('Порог не достигнут — интервал t_sh не найден', p.x + p.w / 2, p.y + p.h / 2);
    }
    if(cross && !drag){
      ctx.save(); ctx.setLineDash([2, 3]); ctx.strokeStyle = 'rgba(232,238,252,.35)'; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(cross.x, p.y); ctx.lineTo(cross.x, p.y + p.h);
      ctx.moveTo(p.x, cross.y); ctx.lineTo(p.x + p.w, cross.y); ctx.stroke(); ctx.restore();
    }
  }

  function drawLedger(){
    lctx.clearRect(0, 0, LW, LH);
    const L = D && D.ledger;
    const p = { x:52, y:10, w:Math.max(10, LW - 108), h:Math.max(10, LH - 26) };
    lctx.font = '10px ui-monospace, monospace'; lctx.textBaseline = 'middle';
    if(!L){ lctx.fillStyle = PAL.muted; lctx.textAlign = 'center';
      lctx.fillText('энергетический баланс появится после расчёта интервала', LW / 2, LH / 2); return; }
    const max = Math.max(...L.p, ...L.loss, ...L.w, 1e-6), min = Math.min(0, ...L.w);
    const tmax = Math.max(...L.t, 1e-6);
    const px = t => p.x + t / tmax * p.w, py = v => p.y + (1 - (v - min) / (max - min)) * p.h;
    lctx.strokeStyle = 'rgba(34,48,82,.9)'; lctx.lineWidth = 1;
    [0, .5, 1].forEach(f => { const y = Math.round(py(min + (max - min) * f)) + .5;
      lctx.beginPath(); lctx.moveTo(p.x, y); lctx.lineTo(p.x + p.w, y); lctx.stroke();
      lctx.fillStyle = PAL.muted; lctx.textAlign = 'right';
      lctx.fillText(fmt(min + (max - min) * f), p.x - 6, y); });
    const area = (vals, color, alpha) => {
      lctx.beginPath(); lctx.moveTo(px(L.t[0]), py(0));
      L.t.forEach((t, k) => lctx.lineTo(px(t), py(vals[k])));
      lctx.lineTo(px(L.t[L.t.length - 1]), py(0)); lctx.closePath();
      lctx.fillStyle = color; lctx.globalAlpha = alpha; lctx.fill(); lctx.globalAlpha = 1;
      lctx.beginPath(); L.t.forEach((t, k) => k ? lctx.lineTo(px(t), py(vals[k])) : lctx.moveTo(px(t), py(vals[k])));
      lctx.strokeStyle = color; lctx.lineWidth = 1.4; lctx.stroke();
    };
    area(L.p, PAL.cyan, .16); area(L.loss, PAL.magenta, .14);
    lctx.beginPath(); L.t.forEach((t, k) => k ? lctx.lineTo(px(t), py(L.w[k])) : lctx.moveTo(px(t), py(L.w[k])));
    lctx.strokeStyle = PAL.lime; lctx.lineWidth = 2; lctx.shadowColor = PAL.lime; lctx.shadowBlur = 10;
    lctx.stroke(); lctx.shadowBlur = 0;
    const end = L.w[L.w.length - 1];
    lctx.textAlign = 'left';
    lctx.fillStyle = PAL.cyan; lctx.fillText('∫u·i dt', p.x + p.w + 8, p.y + 6);
    lctx.fillStyle = PAL.magenta; lctx.fillText('4Rsq∫i²dt', p.x + p.w + 8, p.y + 20);
    lctx.fillStyle = PAL.lime; lctx.fillText('W = ' + fmt(end) + ' мДж', p.x + p.w + 8, p.y + 34);
    lctx.fillStyle = PAL.muted; lctx.textAlign = 'center';
    lctx.fillText('t, мкс → ' + fmt(tmax), p.x + p.w / 2, LH - 6);
  }

  // --- ввод ---
  const pos = e => { const r = canvas.getBoundingClientRect(); return { x:e.clientX - r.left, y:e.clientY - r.top }; };
  canvas.addEventListener('pointerdown', e => {
    if(!D) return;
    const q = pos(e), ty2 = Y(thr());
    canvas.setPointerCapture(e.pointerId);
    if(Math.abs(q.y - ty2) < 9){ drag = { mode:'thr' }; }
    else drag = { mode:'pan', x:q.x, y:q.y, win:{ ...win } };
    requestDraw();
  });
  canvas.addEventListener('pointermove', e => {
    if(!D || !win) return;
    const q = pos(e); cross = q;
    if(drag && drag.mode === 'thr'){
      thrLive = Math.max(0.001, invY(q.y));
      const now = performance.now();
      if(now - lastEmit > 90){ lastEmit = now; hooks.onThreshold?.(thrLive, false); }
    } else if(drag && drag.mode === 'pan'){
      const p = plot(), dx = (q.x - drag.x) / p.w * (drag.win.x1 - drag.win.x0);
      const dy = (q.y - drag.y) / p.h * (drag.win.y1 - drag.win.y0);
      win = { x0:drag.win.x0 - dx, x1:drag.win.x1 - dx, y0:drag.win.y0 + dy, y1:drag.win.y1 + dy };
    }
    hooks.onHover?.(invX(q.x), Math.abs(invY(q.y)));
    requestDraw();
  });
  const endDrag = () => {
    if(drag && drag.mode === 'thr' && thrLive != null) hooks.onThreshold?.(thrLive, true);
    drag = null; requestDraw();
  };
  canvas.addEventListener('pointerup', endDrag);
  canvas.addEventListener('pointercancel', endDrag);
  canvas.addEventListener('pointerleave', () => { cross = null; hooks.onHover?.(null); requestDraw(); });
  canvas.addEventListener('dblclick', resetView);
  canvas.addEventListener('wheel', e => {
    if(!D || !win) return;
    e.preventDefault();
    const q = pos(e), p = plot(), k = Math.exp(e.deltaY * 0.0016);
    const fx = (q.x - p.x) / p.w, fy = 1 - (q.y - p.y) / p.h;
    const cx = win.x0 + fx * (win.x1 - win.x0), cy = win.y0 + fy * (win.y1 - win.y0);
    const sx = (win.x1 - win.x0) * k, sy = (win.y1 - win.y0) * k;
    if(sx < 1e-4 || sx > 1e5) return;
    win = { x0:cx - fx * sx, x1:cx + (1 - fx) * sx, y0:cy - fy * sy, y1:cy + (1 - fy) * sy };
    requestDraw();
  }, { passive:false });

  new ResizeObserver(fit).observe(canvas.parentElement);
  new ResizeObserver(fit).observe(ledger.parentElement);
  fit();

  return {
    setData(payload, keepGhost = true){
      if(D && keepGhost && view.persist && D.sample !== payload.sample){
        ghosts.unshift({ t:D.t, i:D.i }); ghosts = ghosts.slice(0, 3);
      }
      if(!view.persist) ghosts = [];
      D = payload; thrLive = null; reveal = 0; resetView();
    },
    setThreshold(v){ thrLive = v; requestDraw(); },
    clear(){ D = null; ghosts = []; win = null; requestDraw(); },
    setView(v){ Object.assign(view, v); if(!view.persist) ghosts = [];
      if(D){ win = bounds(); } requestDraw(); },
    setBusy(b){ busy = b; requestDraw(); },
    resetView, fit,
    hasData: () => !!D,
    png(){ return canvas.toDataURL('image/png'); }
  };
}