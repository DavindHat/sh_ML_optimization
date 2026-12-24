import { createScope } from './scope.js';
import { scatter, bars, spark, download, svgBlob, svgPng } from './charts.js';

const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const COLS = [
  ['sample_name','Образец', v => v],
  ['I_max','I_max, А', v => f(v,3)],
  ['U_breakdown','U_br, В', v => f(v,1)],
  ['t_sh','t_sh, мкс', v => f(v*1e6,3)],
  ['action_integral','∫i²dt, мА²·с', v => f(v*1e6,3)],
  ['energy','W, мДж', v => f(v*1e3,3)],
  ['Rsq','Rsq, Ом/кв', v => f(v,2)],
  ['threshold_I','Порог, А', v => f(v,3)],
  ['isolation_resistance','R_iso, МОм', v => f(v/1e6,3)],
];
function f(v, d){ return (v === null || v === undefined || Number.isNaN(v)) ? '' : Number(v).toFixed(d); }
const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;' }[c]));
function loadJSON(key, fallback){ try{ const v = JSON.parse(localStorage.getItem(key)); return v == null ? fallback : v; }catch(e){ return fallback; } }

const S = {
  st: null, records: [], sample: null, preview: null, job: null,
  filter: 'all', search: '', sort: { key:'sample_name', dir:1 },
  cols: COLS.map(c => c[0]), selected: new Set(), undo: [], logs: [], logFilter: 'all',
  views: loadJSON('mpk.views', []),
  sound: localStorage.getItem('mpk.sound') !== 'off',
  fs: { target:'input', path:'', selected:null }, dirty: false, previewTimer: 0, lastFollow: 0,
};

/* ---------- звук ---------- */
const Sound = {
  ctx: null,
  ready(){ if(!this.ctx){ try{ this.ctx = new (window.AudioContext || window.webkitAudioContext)(); }catch(e){} }
    if(this.ctx && this.ctx.state === 'suspended') this.ctx.resume(); },
  tone(freq, dur, type = 'sine', gain = .05, delay = 0){
    if(!S.sound) return; this.ready(); if(!this.ctx) return;
    const t0 = this.ctx.currentTime + delay;
    const o = this.ctx.createOscillator(), g = this.ctx.createGain();
    o.type = type; o.frequency.setValueAtTime(freq, t0);
    g.gain.setValueAtTime(0, t0); g.gain.linearRampToValueAtTime(gain, t0 + .012);
    g.gain.exponentialRampToValueAtTime(.0001, t0 + dur);
    o.connect(g); g.connect(this.ctx.destination); o.start(t0); o.stop(t0 + dur + .02);
  },
  tick(){ this.tone(880, .07, 'triangle', .035); },
  done(){ this.tone(660, .16, 'sine', .05); this.tone(990, .22, 'sine', .045, .11); },
  bad(){ this.tone(180, .28, 'sawtooth', .04); },
  snap(){ this.tone(1320, .04, 'square', .02); },
};
window.addEventListener('pointerdown', () => Sound.ready(), { once:true });

/* ---------- API ---------- */
async function api(path, body){
  const opt = body ? { method:'POST', headers:{ 'Content-Type':'application/json' }, body:JSON.stringify(body) } : {};
  const r = await fetch(path, opt);
  const data = await r.json().catch(() => ({ error:'некорректный ответ сервера' }));
  if(!r.ok || data.error){ const msg = data.error || r.statusText; toast(msg, 'bad'); throw new Error(msg); }
  return data;
}

/* ---------- тосты ---------- */
function toast(text, kind = 'info', action, ms = 6000){
  const el = document.createElement('div');
  el.className = 'toast ' + (kind === 'info' ? '' : kind);
  el.innerHTML = `<div class="bar"></div><p>${esc(text)}</p>`;
  if(action){
    const b = document.createElement('button'); b.className = 'btn ghost sm'; b.textContent = action.label;
    b.onclick = () => { action.fn(); close(); }; el.appendChild(b);
  }
  const x = document.createElement('button'); x.className = 'icon-btn'; x.textContent = '✕';
  x.onclick = close; el.appendChild(x);
  $('#toasts').appendChild(el);
  const timer = setTimeout(close, ms);
  function close(){ clearTimeout(timer); el.classList.add('out'); setTimeout(() => el.remove(), 220); }
  return close;
}

/* ---------- осциллограф ---------- */
const scope = createScope($('#scopeCanvas'), $('#ledgerCanvas'), {
  onThreshold(v, final){
    scope.setThreshold(v);
    if(S.st.params.mode === 'abs'){ setParam('threshold', +v.toFixed(3)); }
    else { const imax = S.preview?.metrics?.I_max || Math.max(...(S.preview?.i || [1]));
      setParam('percent', Math.min(100, Math.max(.1, +(v / (imax || 1) * 100).toFixed(1)))); }
    schedulePreview(final ? 0 : 110);
    if(final) Sound.snap();
  },
  onHover(t, i){ $('#scopeReadout').textContent = t == null ? 't = — · |I| = —'
    : `t = ${t.toFixed(3)} мкс · |I| = ${i.toPrecision(4)} А`; }
});

/* ---------- рендер ---------- */
function params(){ return S.st?.params || { mode:'abs', threshold:2, percent:10, rsq:2 }; }

function renderState(){
  const st = S.st; if(!st) return;
  $('#inputPath').value = st.input_dir; $('#inputPath').title = st.input_dir;
  $('#resultsPath').value = st.results_dir; $('#resultsPath').title = st.results_dir;
  $('#scanChip').textContent = st.scan_count + ' обр.';
  $('#demoChip').hidden = !st.is_demo; $('#demoNote').hidden = !st.is_demo;
  $('#dbChip').textContent = 'БД: ' + st.db_path; $('#dbChip').title = st.db_path;
  $('#countChip').textContent = st.records.length + ' записей';
  $('#verChip').textContent = `Python ${st.versions.python} · numpy ${st.versions.numpy} · mpl ${st.versions.matplotlib}`;
  const p = st.params;
  $('#modeAbs').classList.toggle('on', p.mode === 'abs');
  $('#modePct').classList.toggle('on', p.mode === 'pct');
  sync('#thrRange', '#thrNum', p.threshold); $('#thrVal').textContent = f(p.threshold,3) + ' А';
  sync('#pctRange', '#pctNum', p.percent); $('#pctVal').textContent = f(p.percent,1) + ' %';
  sync('#rsqRange', '#rsqNum', p.rsq); $('#rsqVal').textContent = f(p.rsq,3) + ' Ом/кв';
  $('#optPng').checked = st.options.png; $('#optClear').checked = st.options.clear;
  $('#optFollow').checked = st.options.follow;
  S.records = st.records;
  renderSamples(); renderTable(); renderDeps(); renderJob(st.job);
  if(!st.backend.ok){
    toast('Ядро проекта не импортируется: ' + st.backend.error, 'bad', null, 15000);
  }
}
function sync(range, num, v){ const r = $(range), n = $(num);
  if(document.activeElement !== r) r.value = v; if(document.activeElement !== n) n.value = v; }

function statusOf(name){
  if(S.job?.running && S.job.current === name) return 'run';
  return S.records.some(r => r.sample_name === name) ? 'ok' : 'idle';
}
function renderSamples(names){
  const list = names || S.records.map(r => r.sample_name);
  const box = $('#sampleList'), strip = $('#sampleStrip');
  box.innerHTML = ''; strip.innerHTML = '';
  list.forEach(name => {
    const rec = S.records.find(r => r.sample_name === name);
    const stt = statusOf(name);
    const it = document.createElement('div');
    it.className = 'sitem ' + stt + (name === S.sample ? ' on' : '');
    it.innerHTML = `<i></i><b>${esc(name)}</b><span>${rec ? f(rec.energy*1e3,2) + ' мДж' : '—'}</span>`;
    it.onclick = () => selectSample(name);
    box.appendChild(it);
    const ch = document.createElement('div');
    ch.className = 'schip ' + stt + (name === S.sample ? ' on' : '');
    ch.innerHTML = `<i></i>${esc(name)}`;
    ch.onclick = () => selectSample(name);
    strip.appendChild(ch);
  });
}
function renderJob(job){
  S.job = job;
  const pct = job && job.total ? Math.round(job.done / job.total * 100) : (job?.running ? 0 : 0);
  $('#progressFill').style.width = pct + '%';
  $('#progressPct').textContent = pct + '%';
  $('#statTotal').textContent = 'найдено ' + (job?.total || S.st?.scan_count || 0);
  $('#statOk').textContent = 'ок ' + (job?.ok || 0);
  $('#statErr').textContent = 'ошибок ' + (job?.err || 0);
  document.body.classList.toggle('busy', !!job?.running);
  scope.setBusy(!!job?.running);
  $('#runBtn').disabled = !!job?.running; $('#stopBtn').disabled = !job?.running;
  const pill = $('#statusPill');
  pill.className = 'pill' + (job?.running ? ' busy' : '');
  pill.querySelector('span').textContent = job?.running ? 'обработка' : 'готово';
  $('#progressText').textContent = job?.running
    ? `образец ${job.current} · ${job.done}/${job.total}`
    : (job?.done ? `готово · ${job.done} образцов за ${job.elapsed} с` : 'готово к запуску · Ctrl+R');
  $('#elapsedChip').textContent = job?.done ? `${job.elapsed} с` : '';
}

function visibleRows(){
  let rows = S.records.slice();
  if(S.search) rows = rows.filter(r => r.sample_name.toLowerCase().includes(S.search));
  if(S.filter === 'riso') rows = rows.filter(r => r.isolation_resistance > 0);
  if(S.filter === 'noriso') rows = rows.filter(r => !r.isolation_resistance);
  if(S.filter === 'neg') rows = rows.filter(r => r.energy != null && r.energy <= 0);
  const { key, dir } = S.sort;
  rows.sort((a, b) => {
    if(key === 'sample_name') return dir * a.sample_name.localeCompare(b.sample_name, undefined, { numeric:true });
    const x = a[key], y = b[key];
    return dir * (((x ?? -Infinity) > (y ?? -Infinity)) ? 1 : ((x ?? -Infinity) < (y ?? -Infinity)) ? -1 : 0);
  });
  return rows;
}
function renderTable(){
  const cols = S.cols.map(k => COLS.find(c => c[0] === k)).filter(Boolean);
  const head = $('#tableHead'), body = $('#tableBody');
  head.innerHTML = '';
  const tr = document.createElement('tr');
  const th0 = document.createElement('th'); th0.style.width = '34px';
  const all = document.createElement('span');
  all.className = 'tcheck' + (S.selected.size && S.selected.size === visibleRows().length ? ' on' : '');
  all.onclick = () => { const rows = visibleRows();
    if(S.selected.size === rows.length) S.selected.clear(); else rows.forEach(r => S.selected.add(r.sample_name));
    renderTable(); };
  th0.appendChild(all); tr.appendChild(th0);
  cols.forEach(([key, label]) => {
    const th = document.createElement('th');
    th.draggable = true; th.dataset.key = key;
    th.innerHTML = esc(label) + (S.sort.key === key ? ` <span class="arrow">${S.sort.dir > 0 ? '▲' : '▼'}</span>` : '');
    th.onclick = () => { S.sort = { key, dir:S.sort.key === key ? -S.sort.dir : 1 }; renderTable(); };
    th.ondragstart = e => { e.dataTransfer.setData('text/plain', key); th.classList.add('drag'); };
    th.ondragend = () => th.classList.remove('drag');
    th.ondragover = e => { e.preventDefault(); th.classList.add('over'); };
    th.ondragleave = () => th.classList.remove('over');
    th.ondrop = e => { e.preventDefault(); th.classList.remove('over');
      const from = e.dataTransfer.getData('text/plain'), to = key;
      const a = S.cols.indexOf(from), b = S.cols.indexOf(to);
      if(a < 0 || b < 0 || a === b) return;
      S.cols.splice(b, 0, S.cols.splice(a, 1)[0]);
      localStorage.setItem('mpk.cols', JSON.stringify(S.cols)); renderTable(); };
    tr.appendChild(th);
  });
  head.appendChild(tr);
  body.innerHTML = '';
  const rows = visibleRows();
  rows.forEach(r => {
    const row = document.createElement('tr');
    row.className = (S.selected.has(r.sample_name) ? 'sel ' : '') + (r.sample_name === S.sample ? 'active' : '');
    const td0 = document.createElement('td');
    const cb = document.createElement('span');
    cb.className = 'tcheck' + (S.selected.has(r.sample_name) ? ' on' : '');
    cb.onclick = e => { e.stopPropagation();
      S.selected.has(r.sample_name) ? S.selected.delete(r.sample_name) : S.selected.add(r.sample_name);
      renderTable(); };
    td0.appendChild(cb); row.appendChild(td0);
    cols.forEach(([key, , fmtv]) => {
      const td = document.createElement('td');
      const v = r[key];
      td.textContent = key === 'sample_name' ? v : (v == null ? '—' : fmtv(v));
      if(v == null && key !== 'sample_name') td.classList.add('empty');
      if(key === 'energy' && v != null && v <= 0) td.classList.add('neg');
      if(key === 'isolation_resistance'){
        td.title = 'Двойной клик — задать R_iso, МОм';
        td.onclick = e => e.stopPropagation();
        td.ondblclick = e => { e.stopPropagation(); editRiso(td, r); };
      }
      row.appendChild(td);
    });
    row.onclick = () => openDrawer(r.sample_name);
    row.ondblclick = () => { selectSample(r.sample_name); switchView('scope'); };
    body.appendChild(row);
  });
  const ws = rows.map(r => r.energy).filter(v => v != null).map(v => v * 1e3);
  $('#tableFoot').textContent = ws.length
    ? `${rows.length}/${S.records.length} записей · ⟨W⟩ ${(ws.reduce((a,b)=>a+b,0)/ws.length).toFixed(3)} мДж · ΣW ${ws.reduce((a,b)=>a+b,0).toFixed(3)} мДж`
    : `${rows.length}/${S.records.length} записей`;
  $('#bulkBar').hidden = S.selected.size === 0;
  $('#bulkCount').textContent = S.selected.size + ' выбрано';
}
function editRiso(td, r){
  td.classList.add('edit'); td.innerHTML = '';
  const inp = document.createElement('input');
  inp.type = 'number'; inp.step = '0.001'; inp.min = '0';
  inp.value = r.isolation_resistance ? (r.isolation_resistance / 1e6).toFixed(3) : '';
  td.appendChild(inp); inp.focus(); inp.select();
  const commit = async () => {
    const val = inp.value === '' ? null : parseFloat(inp.value) * 1e6;
    td.classList.remove('edit');
    try{ await api('/api/riso', { sample:r.sample_name, value:val });
      r.isolation_resistance = val; renderTable(); renderDeps();
      toast(`R_iso ${r.sample_name}: ${val ? (val/1e6).toFixed(3) + ' МОм' : 'очищено'}`, 'ok', null, 3000);
    }catch(e){ renderTable(); }
  };
  inp.onblur = commit;
  inp.onkeydown = e => { if(e.key === 'Enter'){ inp.blur(); } if(e.key === 'Escape'){ inp.onblur = null; renderTable(); } };
}
function renderDeps(){
  scatter($('#wuChart'), { rows:S.records, xget:r => r.U_breakdown, yget:r => r.energy,
    xlabel:'U_breakdown, В', onPick:pick, empty:'Нет данных. Запустите обработку — график построится автоматически.' });
  scatter($('#wrChart'), { rows:S.records, xget:r => r.isolation_resistance ? r.isolation_resistance / 1e6 : null,
    yget:r => r.energy, xlabel:'R_iso, МОм', logx:true, onPick:pick,
    empty:'Нет записей с R_iso. Двойной клик по ячейке «R_iso, МОм» в таблице — график построится сразу.' });
  bars($('#barsChart'), S.records, pick);
  const n = S.records.filter(r => r.energy != null && r.energy <= 0).length;
  $('#wuMeta').textContent = n ? `⚠ ${n} записей с W ≤ 0 — проверьте Rsq и порог` : `${S.records.length} точек`;
}
function pick(name){ selectSample(name); switchView('scope'); }

/* ---------- превью ---------- */
function selectSample(name){
  S.sample = name; localStorage.setItem('mpk.sample', name);
  renderSamples(); renderTable(); schedulePreview(0);
}
function schedulePreview(delay = 140){
  clearTimeout(S.previewTimer);
  S.previewTimer = setTimeout(loadPreview, delay);
}
async function loadPreview(){
  if(!S.sample){ scope.clear(); $('#scopeEmpty').hidden = false; return; }
  const p = params();
  try{
    const d = await api('/api/preview', { sample:S.sample, ...p, points:+$('#qualitySel').value });
    S.preview = d; $('#scopeEmpty').hidden = true;
    scope.setData(d);
    const m = d.metrics;
    $('#hudSample').textContent = 'образец ' + d.sample;
    $('#hudI').textContent = m ? `I ${f(m.I_max,3)} А` : 'I —';
    $('#hudU').textContent = m ? `U ${f(m.U_breakdown,1)} В` : 'U —';
    $('#hudT').textContent = m ? `t ${f(m.t_sh*1e6,2)} мкс` : 't —';
    $('#hudW').textContent = m ? `W ${f(m.energy*1e3,3)} мДж` : 'W —';
    $('#pctHint').textContent = `≈ ${f(d.thr,3)} А при I_max ${f(Math.max(...d.i),3)} А`;
    const rec = S.records.find(r => r.sample_name === S.sample);
    S.dirty = !!rec && (Math.abs(d.thr - (rec.threshold_I || 0)) > 1e-6 || Math.abs(d.rsq - (rec.Rsq || 0)) > 1e-9);
    $('#dirtyChip').hidden = !S.dirty; $('#applyBtn').disabled = !S.dirty;
  }catch(e){ scope.clear(); $('#scopeEmpty').hidden = false; }
}
function setParam(key, value){
  if(!S.st) return;
  S.st.params[key] = value;
  if(key === 'threshold'){ sync('#thrRange', '#thrNum', value); $('#thrVal').textContent = f(value,3) + ' А'; }
  if(key === 'percent'){ sync('#pctRange', '#pctNum', value); $('#pctVal').textContent = f(value,1) + ' %'; }
  if(key === 'rsq'){ sync('#rsqRange', '#rsqNum', value); $('#rsqVal').textContent = f(value,3) + ' Ом/кв'; }
  clearTimeout(setParam._t);
  setParam._t = setTimeout(() => api('/api/params', S.st.params).catch(() => {}), 260);
}

/* ---------- журнал ---------- */
function addLog(item){
  S.logs.push(item); if(S.logs.length > 1500) S.logs.shift();
  if(S.logFilter !== 'all' && item.level !== S.logFilter) return;
  const box = $('#logStream');
  const line = document.createElement('div');
  line.className = 'logline ' + item.level;
  line.innerHTML = `<span class="ts">${esc(item.ts)}</span><span class="lv">${esc(item.level.slice(0,4))}</span><span class="msg">${esc(item.msg)}</span>`;
  box.appendChild(line);
  while(box.childElementCount > 1500) box.firstChild.remove();
  if($('#logAuto').checked) box.scrollTop = box.scrollHeight;
}
function repaintLog(){
  $('#logStream').innerHTML = '';
  S.logs.filter(l => S.logFilter === 'all' || l.level === S.logFilter).forEach(l => {
    const line = document.createElement('div');
    line.className = 'logline ' + l.level;
    line.innerHTML = `<span class="ts">${esc(l.ts)}</span><span class="lv">${esc(l.level.slice(0,4))}</span><span class="msg">${esc(l.msg)}</span>`;
    $('#logStream').appendChild(line);
  });
  $('#logStream').scrollTop = $('#logStream').scrollHeight;
}

/* ---------- drawer ---------- */
async function openDrawer(name){
  const r = S.records.find(x => x.sample_name === name); if(!r) return;
  $('#drawerTitle').textContent = 'Образец ' + name;
  const w = r.energy != null ? r.energy * 1e3 : null;
  $('#drawerBody').innerHTML = `
    <div><div class="bigval">${w == null ? '—' : f(w,3)}<small>мДж · энергия СВ</small></div>
    ${w != null && w <= 0 ? '<p class="hint" style="color:var(--bad)">W ≤ 0: 4·Rsq·∫i²dt превысило ∫u·i·dt — уточните Rsq и порог.</p>' : ''}</div>
    <div class="kv">
      <span>I_max</span><b>${f(r.I_max,3)} А</b>
      <span>U_breakdown</span><b>${f(r.U_breakdown,1)} В</b>
      <span>t_sh</span><b>${f(r.t_sh*1e6,3)} мкс</b>
      <span>∫i²dt</span><b>${f(r.action_integral*1e6,3)} мА²·с</b>
      <span>Rsq</span><b>${f(r.Rsq,3)} Ом/кв</b>
      <span>Порог тока</span><b>${f(r.threshold_I,3)} А</b>
      <span>R_iso</span><b>${r.isolation_resistance ? f(r.isolation_resistance/1e6,3) + ' МОм' : '—'}</b>
      <span>Записан</span><b>${esc(r.timestamp || '')}</b>
    </div>
    <div><div class="hint">Осциллограмма тока (лог)</div><div id="drawerSpark"></div></div>
    <div><div class="hint">C1 · напряжение</div><div class="pathbox">${esc(r.path_U || '')}</div></div>
    <div><div class="hint">C2 · ток</div><div class="pathbox">${esc(r.path_I || '')}</div></div>
    <div class="actions">
      <button class="btn sm" id="dOpen">Открыть осциллограмму</button>
      <button class="btn ghost sm" id="dRecalc">Пересчитать</button>
      <button class="btn danger sm" id="dDelete">Удалить</button>
    </div>`;
  $('#drawer').hidden = false; $('#scrim').hidden = false;
  $('#dOpen').onclick = () => { closeDrawer(); pick(name); };
  $('#dRecalc').onclick = async () => { await api('/api/recompute', { sample:name, params:params() });
    toast('Образец пересчитан с текущими параметрами', 'ok'); closeDrawer(); };
  $('#dDelete').onclick = () => { closeDrawer(); removeSamples([name]); };
  try{
    const d = await api('/api/preview', { sample:name, ...params(), points:900 });
    spark($('#drawerSpark'), d.t, d.i);
  }catch(e){}
}
function closeDrawer(){ $('#drawer').hidden = true; if($('#fsModal').hidden) $('#scrim').hidden = true; }

/* ---------- диалог подтверждения ---------- */
function confirmDialog(text, { title = 'Подтверждение', yes = 'Удалить' } = {}){
  return new Promise(resolve => {
    $('#confirmText').textContent = text;
    $('#confirmTitle').textContent = title;
    $('#confirmYes').textContent = yes;
    $('#confirmModal').hidden = false; $('#scrim').hidden = false;
    const done = v => {
      $('#confirmModal').hidden = true;
      if($('#drawer').hidden && $('#fsModal').hidden) $('#scrim').hidden = true;
      $('#confirmYes').onclick = $('#confirmNo').onclick = $('#confirmCancel').onclick = null;
      resolve(v);
    };
    $('#confirmYes').onclick = () => done(true);
    $('#confirmNo').onclick = $('#confirmCancel').onclick = () => done(false);
    $('#confirmYes').focus();
  });
}

/* ---------- удаление / undo ---------- */
async function removeSamples(names){
  if(!names.length) return;
  const ok = await confirmDialog(`Удалить ${names.length} записей из БД?\n${names.slice(0,8).join(', ')}${names.length>8?'…':''}\nУдаление можно отменить · Ctrl+Z`);
  if(!ok) return;
  const res = await api('/api/delete', { names });
  S.undo = res.removed; S.selected.clear();
  toast(`Удалено записей: ${res.removed.length}`, 'bad', { label:'Отменить', fn:undoDelete }, 9000);
}
async function undoDelete(){
  if(!S.undo.length){ toast('Нечего отменять', 'warn', null, 2500); return; }
  const n = S.undo.length;
  await api('/api/restore', { rows:S.undo }); S.undo = [];
  toast(`Восстановлено записей: ${n}`, 'ok');
}

/* ---------- браузер папок ---------- */
async function openFs(target){
  S.fs.target = target; S.fs.selected = null;
  $('#fsTitle').textContent = target === 'input' ? 'Входная папка с экспериментами' : 'Папка результатов';
  $('#fsModal').hidden = false; $('#scrim').hidden = false;
  await fsGo(target === 'input' ? S.st.input_dir : S.st.results_dir);
}
async function fsGo(path){
  try{
    const d = await api('/api/fs/list?path=' + encodeURIComponent(path || ''));
    S.fs.path = d.path; $('#fsPath').value = d.path;
    $('#fsUp').disabled = !d.parent;
    $('#fsRoots').innerHTML = '';
    (d.roots || []).forEach(r => { const b = document.createElement('button');
      b.className = 'btn ghost sm'; b.textContent = r; b.onclick = () => fsGo(r); $('#fsRoots').appendChild(b); });
    const list = $('#fsList'); list.innerHTML = '';
    if(!d.dirs.length && d.path){ list.innerHTML = '<div class="hint" style="padding:12px">Подпапок нет — можно выбрать эту папку.</div>'; }
    d.dirs.forEach(x => {
      const it = document.createElement('div');
      it.className = 'fsdir'; it.innerHTML = `<span>📁</span><b>${esc(x.name)}</b>${x.experiments ? `<span class="n">${x.experiments} обр.</span>` : ''}`;
      it.onclick = () => { $$('.fsdir').forEach(n => n.classList.remove('on')); it.classList.add('on'); S.fs.selected = x.path; };
      it.ondblclick = () => fsGo(x.path);
      list.appendChild(it);
    });
    $('#fsInfo').textContent = d.path ? 'Двойной клик — войти · одинарный — выбрать' : 'Выберите диск или корень';
  }catch(e){}
}
function closeFs(){ $('#fsModal').hidden = true; if($('#drawer').hidden) $('#scrim').hidden = true; }

/* ---------- вкладки ---------- */
function switchView(v){
  $$('.tab').forEach(t => t.classList.toggle('on', t.dataset.view === v));
  $$('.view').forEach(s => s.classList.toggle('on', s.id === 'view-' + v));
  if(v === 'deps') renderDeps();
  if(v === 'scope') scope.fit();
  localStorage.setItem('mpk.view', v);
}

/* ---------- настройки вида осциллографа ---------- */
function applyScopeView(){
  $('#glowVal').textContent = $('#glowRange').value + '%';
  $('#lwVal').textContent = (+$('#lwRange').value).toFixed(1);
  $('#linVal').textContent = (+$('#linRange').value).toFixed(2);
  scope.setView({ glow:+$('#glowRange').value/100, lw:+$('#lwRange').value,
    L:+$('#linRange').value, grid:$('#tglGrid').checked, grat:$('#tglGrat').checked,
    voltage:$('#tglU').checked, logx:$('#tglLogX').checked, logy:$('#tglLogY').checked,
    persist:$('#tglPersist').checked, palette:$('#paletteSel').value });
}
function saveScopeSettings(){
  localStorage.setItem('mpk.scope', JSON.stringify({
    glow:$('#glowRange').value, lw:$('#lwRange').value, L:$('#linRange').value,
    grid:$('#tglGrid').checked, grat:$('#tglGrat').checked, voltage:$('#tglU').checked,
    logx:$('#tglLogX').checked, logy:$('#tglLogY').checked, persist:$('#tglPersist').checked,
    palette:$('#paletteSel').value, quality:$('#qualitySel').value }));
}
function restoreScopeSettings(){
  const s = loadJSON('mpk.scope', null); if(!s) return;
  $('#glowRange').value = s.glow ?? 60; $('#lwRange').value = s.lw ?? 1.6; $('#linRange').value = s.L ?? 0.1;
  $('#tglGrid').checked = s.grid ?? true; $('#tglGrat').checked = s.grat ?? true;
  $('#tglU').checked = s.voltage ?? false; $('#tglLogX').checked = s.logx ?? true;
  $('#tglLogY').checked = s.logy ?? true; $('#tglPersist').checked = s.persist ?? false;
  if(s.palette) $('#paletteSel').value = s.palette;
  if(s.quality) $('#qualitySel').value = s.quality;
  applyScopeView();
}

/* ---------- события ---------- */
function bind(){
  $('#runBtn').onclick = () => run();
  $('#stopBtn').onclick = () => api('/api/cancel', {});
  $('#demoBtn').onclick = async () => { await api('/api/demo', {}); toast('Демо-набор пересоздан', 'ok'); };
  $('#soundBtn').onclick = () => { S.sound = !S.sound;
    localStorage.setItem('mpk.sound', S.sound ? 'on' : 'off'); paintSound(); if(S.sound) Sound.tick(); };
  $('#railToggle').onclick = () => $('#rail').classList.toggle('open');
  $('#inputBrowse').onclick = () => openFs('input');
  $('#resultsBrowse').onclick = () => openFs('results');
  $('#revealBtn').onclick = () => api('/api/reveal', {});
  $('#modeAbs').onclick = () => { S.st.params.mode = 'abs'; api('/api/params', S.st.params); renderState(); schedulePreview(0); };
  $('#modePct').onclick = () => { S.st.params.mode = 'pct'; api('/api/params', S.st.params); renderState(); schedulePreview(0); };
  const link = (range, num, key, scale = 1) => {
    $(range).oninput = e => { setParam(key, +e.target.value); schedulePreview(); };
    $(num).oninput = e => { const v = parseFloat(e.target.value); if(!Number.isNaN(v)){ setParam(key, v); schedulePreview(); } };
  };
  link('#thrRange', '#thrNum', 'threshold'); link('#pctRange', '#pctNum', 'percent'); link('#rsqRange', '#rsqNum', 'rsq');
  $('#resetParams').onclick = async () => {
    await api('/api/params', { mode:'abs', threshold:2, percent:10, rsq:2 });
    S.st.params = { mode:'abs', threshold:2, percent:10, rsq:2 }; renderState(); schedulePreview(0);
    toast('Параметры сброшены к значениям CLI', 'ok', null, 3000);
  };
  ['#optPng','#optFollow','#optClear'].forEach(sel => $(sel).onchange = () =>
    api('/api/params', { options:{ png:$('#optPng').checked, follow:$('#optFollow').checked, clear:$('#optClear').checked } }));
  $$('.tab').forEach(t => t.onclick = () => switchView(t.dataset.view));
  ['#glowRange','#lwRange','#linRange'].forEach(s => $(s).oninput = () => { applyScopeView(); saveScopeSettings(); });
  ['#tglGrid','#tglGrat','#tglU','#tglLogX','#tglLogY','#tglPersist'].forEach(s => $(s).onchange = () => { applyScopeView(); saveScopeSettings(); });
  $('#paletteSel').onchange = () => { applyScopeView(); saveScopeSettings(); };
  $('#qualitySel').onchange = () => { saveScopeSettings(); schedulePreview(0); };
  $('#resetView').onclick = () => scope.resetView();
  $('#pngBtn').onclick = () => {
    if(!scope.hasData()) return toast('Сначала выберите образец', 'warn');
    fetch(scope.png()).then(r => r.blob()).then(b => download(`${S.sample}_oscillogram.png`, b));
  };
  $('#applyBtn').onclick = async () => { await api('/api/recompute', { sample:S.sample, params:params() });
    toast(`Образец ${S.sample} записан в БД`, 'ok'); schedulePreview(0); };
  $('#searchInput').oninput = e => { S.search = e.target.value.trim().toLowerCase(); renderTable(); };
  $$('#filterChips button').forEach(b => b.onclick = () => {
    $$('#filterChips button').forEach(x => x.classList.remove('on')); b.classList.add('on');
    S.filter = b.dataset.f; renderTable(); });
  $('#refreshBtn').onclick = async () => { S.st = await api('/api/state'); renderState(); toast('База перечитана', 'ok', null, 2500); };
  $('#csvBtn').onclick = () => location.href = '/api/export?fmt=csv';
  $('#xlsxBtn').onclick = async () => {
    const r = await fetch('/api/export?fmt=xlsx');
    if(!r.ok){ const d = await r.json(); toast(d.error || 'Ошибка экспорта', 'bad',
      { label:'CSV вместо Excel', fn:() => location.href = '/api/export?fmt=csv' }, 12000); return; }
    download('results_table.xlsx', await r.blob());
  };
  $('#bulkDelete').onclick = () => removeSamples([...S.selected]);
  $('#bulkClear').onclick = () => { S.selected.clear(); renderTable(); };
  $('#saveViewBtn').onclick = () => { $('#viewSavePop').hidden = false; $('#viewNameInput').focus(); };
  $('#viewSaveCancel').onclick = () => { $('#viewSavePop').hidden = true; };
  $('#viewSaveConfirm').onclick = () => {
    const name = $('#viewNameInput').value.trim(); if(!name) return;
    S.views = S.views.filter(v => v.name !== name);
    S.views.push({ name, filter:S.filter, search:S.search, sort:S.sort, cols:S.cols });
    localStorage.setItem('mpk.views', JSON.stringify(S.views));
    $('#viewSavePop').hidden = true; $('#viewNameInput').value = ''; paintViews();
    toast('Вид сохранён: ' + name, 'ok', null, 3000);
  };
  $('#viewSel').onchange = e => {
    const v = S.views.find(x => x.name === e.target.value); if(!v) return;
    S.filter = v.filter; S.search = v.search; S.sort = v.sort; S.cols = v.cols || S.cols;
    $('#searchInput').value = S.search;
    $$('#filterChips button').forEach(b => b.classList.toggle('on', b.dataset.f === S.filter));
    renderTable(); toast('Вид применён: ' + v.name, 'ok', null, 2500);
  };
  $('#deleteViewBtn').onclick = async () => {
    const name = $('#viewSel').value;
    if(!name) return toast('Сначала выберите вид из списка', 'warn', null, 3000);
    const ok = await confirmDialog(`Удалить сохранённый вид «${name}»?`, { title:'Сохранённые виды' });
    if(!ok) return;
    S.views = S.views.filter(v => v.name !== name);
    localStorage.setItem('mpk.views', JSON.stringify(S.views)); paintViews();
    toast('Вид удалён: ' + name, 'ok', null, 3000);
  };
  $$('#logFilters button').forEach(b => b.onclick = () => {
    $$('#logFilters button').forEach(x => x.classList.remove('on')); b.classList.add('on');
    S.logFilter = b.dataset.l; repaintLog(); });
  $('#logCopy').onclick = async () => {
    try{ await navigator.clipboard.writeText(S.logs.map(l => `${l.ts} [${l.level}] ${l.msg}`).join('\n'));
      toast('Журнал скопирован', 'ok', null, 2500);
    }catch(e){ toast('Не удалось скопировать журнал', 'bad'); } };
  $('#logClear').onclick = () => { S.logs = []; $('#logStream').innerHTML = ''; };
  $('#drawerClose').onclick = closeDrawer;
  $('#scrim').onclick = () => { if(!$('#confirmModal').hidden) $('#confirmNo').click(); closeDrawer(); closeFs(); };
  $('#fsCancel').onclick = closeFs;
  $('#fsUp').onclick = () => fsGo(S.fs.path ? S.fs.path.replace(/[\\/][^\\/]+[\\/]?$/, '') || '' : '');
  $('#fsGo').onclick = () => fsGo($('#fsPath').value.trim());
  $('#fsPath').onkeydown = e => { if(e.key === 'Enter') fsGo($('#fsPath').value.trim()); };
  $('#fsNative').onclick = async () => { try{ const d = await api('/api/fs/dialog', {});
    if(d.path){ await chooseFs(d.path); } }catch(e){} };
  $('#fsChoose').onclick = () => chooseFs(S.fs.selected || S.fs.path);
  $$('[data-svg]').forEach(b => b.onclick = () => {
    const svg = $(b.dataset.svg === 'wu' ? '#wuChart svg' : '#wrChart svg');
    if(!svg) return toast('График пуст', 'warn');
    download(b.dataset.svg === 'wu' ? 'energy_vs_voltage.svg' : 'energy_vs_resistance.svg', svgBlob(svg)); });
  $$('[data-png]').forEach(b => b.onclick = () => {
    const svg = $(b.dataset.png === 'wu' ? '#wuChart svg' : '#wrChart svg');
    if(!svg) return toast('График пуст', 'warn');
    svgPng(svg, b.dataset.png === 'wu' ? 'energy_vs_voltage.png' : 'energy_vs_resistance.png'); });
  window.addEventListener('keydown', e => {
    const mod = e.ctrlKey || e.metaKey;
    if(mod && e.key.toLowerCase() === 'r'){ e.preventDefault(); run(); }
    else if(mod && e.key.toLowerCase() === 'f'){ e.preventDefault(); switchView('table'); $('#searchInput').focus(); }
    else if(mod && e.key.toLowerCase() === 'z'){ e.preventDefault(); undoDelete(); }
    else if(e.key === 'Escape'){ if(!$('#confirmModal').hidden) $('#confirmNo').click();
      else if(!$('#fsModal').hidden) closeFs(); else if(!$('#drawer').hidden) closeDrawer(); else api('/api/cancel', {}); }
    else if((e.key === 'ArrowRight' || e.key === 'ArrowLeft') && !/INPUT|SELECT/.test(document.activeElement.tagName)){
      const names = S.records.map(r => r.sample_name); if(!names.length) return;
      const k = names.indexOf(S.sample), n = (k + (e.key === 'ArrowRight' ? 1 : -1) + names.length) % names.length;
      selectSample(names[n]);
    }
  });
  let dragDepth = 0;
  window.addEventListener('dragenter', e => { e.preventDefault();
    if(dragDepth++ === 0){ const h = document.createElement('div'); h.className = 'drop-hint'; h.id = 'dropHint';
      h.textContent = 'Отпустите папку с экспериментами'; document.body.appendChild(h); } });
  window.addEventListener('dragover', e => e.preventDefault());
  window.addEventListener('dragleave', () => { if(--dragDepth <= 0){ dragDepth = 0; $('#dropHint')?.remove(); } });
  window.addEventListener('drop', async e => {
    e.preventDefault(); dragDepth = 0; $('#dropHint')?.remove();
    const txt = e.dataTransfer.getData('text/plain') || e.dataTransfer.getData('text/uri-list');
    if(txt){ const path = txt.replace(/^file:\/\//, '').split('\n')[0].trim();
      try{ await api('/api/dirs', { input_dir:decodeURIComponent(path) }); toast('Входная папка обновлена', 'ok'); }catch(err){} }
  });
  window.addEventListener('resize', () => { if($('#view-deps').classList.contains('on')) renderDeps(); });
}
async function chooseFs(path){
  if(!path) return toast('Папка не выбрана', 'warn');
  const body = S.fs.target === 'input' ? { input_dir:path } : { results_dir:path };
  await api('/api/dirs', body); closeFs();
  toast((S.fs.target === 'input' ? 'Входная папка: ' : 'Папка результатов: ') + path, 'ok');
}
async function run(){
  try{ await api('/api/run', { params:S.st.params,
    options:{ png:$('#optPng').checked, clear:$('#optClear').checked, follow:$('#optFollow').checked } });
  }catch(e){}
}
function paintSound(){
  const b = $('#soundBtn');
  b.classList.toggle('off', !S.sound);
  b.innerHTML = (S.sound ? '🔊' : '🔇') + `<span>${S.sound ? 'звук' : 'тихо'}</span>`;
}
function paintViews(){
  const sel = $('#viewSel');
  sel.innerHTML = '<option value="">Сохранённые виды…</option>' +
    S.views.map(v => `<option>${esc(v.name)}</option>`).join('');
}

/* ---------- SSE ---------- */
function connect(){
  const es = new EventSource('/api/events');
  const chip = $('#connChip');
  es.onopen = () => { chip.className = 'conn on'; chip.innerHTML = '<i></i>соединение активно'; };
  es.onerror = () => { chip.className = 'conn off'; chip.innerHTML = '<i></i>переподключение…'; };
  es.addEventListener('state', e => { S.st = JSON.parse(e.data); renderState();
    if(!S.sample && S.st.records.length) selectSample(S.st.records[0].sample_name); else schedulePreview(200); });
  es.addEventListener('log', e => addLog(JSON.parse(e.data)));
  es.addEventListener('job/started', e => { const d = JSON.parse(e.data);
    renderJob({ running:true, total:d.total, done:0, ok:0, err:0, current:'', elapsed:0 });
    renderSamples(d.names); });
  es.addEventListener('progress', e => renderJob(JSON.parse(e.data)));
  es.addEventListener('record', e => {
    const row = JSON.parse(e.data);
    const k = S.records.findIndex(r => r.sample_name === row.sample_name);
    if(k >= 0) S.records[k] = row; else S.records.push(row);
    Sound.tick(); renderSamples(); renderTable();
    if($('#optFollow').checked && performance.now() - S.lastFollow > 260){
      S.lastFollow = performance.now(); S.sample = row.sample_name; renderSamples(); schedulePreview(0);
    }
  });
  es.addEventListener('failed', e => { const d = JSON.parse(e.data); Sound.bad(); renderSamples(); });
  es.addEventListener('job/finished', e => {
    const d = JSON.parse(e.data); renderJob(d);
    if(d.cancelled) toast(`Остановлено · обработано ${d.ok}`, 'warn');
    else if(d.total === 0) toast('Эксперименты не найдены: нужны подпапки с *C1*.csv и *C2*.csv', 'warn', null, 12000);
    else { toast(`Обработано ${d.ok} · ошибок ${d.err} · ${d.elapsed} с`, d.err ? 'warn' : 'ok'); d.err ? Sound.bad() : Sound.done(); }
    renderDeps();
  });
}

/* ---------- старт ---------- */
(async function init(){
  const savedCols = loadJSON('mpk.cols', null);
  if(savedCols && savedCols.length === COLS.length) S.cols = savedCols;
  paintSound(); paintViews(); bind(); restoreScopeSettings();
  try{ S.st = await api('/api/state'); }catch(e){
    $('#statusPill').querySelector('span').textContent = 'нет соединения';
    $('#scopeEmpty').textContent = 'Сервер недоступен — обновите страницу';
    return;
  }
  renderState();
  switchView(localStorage.getItem('mpk.view') || 'scope');
  const saved = localStorage.getItem('mpk.sample');
  const first = S.st.records.find(r => r.sample_name === saved) || S.st.records[0];
  if(first) selectSample(first.sample_name);
  connect();
  window.__mpk = { S, scope };
})();