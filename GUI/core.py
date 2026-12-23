# -*- coding: utf-8 -*-
"""Мост GUI к алгоритмам проекта: ядро импортируется как библиотека, без изменений."""
from __future__ import annotations
import os, sys, json, logging, sqlite3
from pathlib import Path
from collections import OrderedDict

os.environ.setdefault("MPLBACKEND", "Agg")
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

BACKEND_FILES = ("self_healing_analyzer.py", "csv_parser.py", "folder_parser.py")
BACKEND_ERROR = None
try:
    from self_healing_analyzer import SelfHealingAnalyzer, DatabaseManager
    from csv_parser import CsvParser
    from folder_parser import scan_experiments
except Exception as e:
    BACKEND_ERROR = f"{type(e).__name__}: {e}"
    SelfHealingAnalyzer = DatabaseManager = CsvParser = None
    scan_experiments = None

STATE_FILE = PROJECT_ROOT / "gui_state.json"
DEMO_DATA = PROJECT_ROOT / "gui_demo" / "data"
DEMO_RESULTS = PROJECT_ROOT / "gui_demo" / "results"
DEFAULT_RESULTS = PROJECT_ROOT / "gui_results"
log = logging.getLogger("gui.core")

DEFAULT_STATE = {
    "input_dir": "", "results_dir": "",
    "params": {"mode": "abs", "threshold": 2.0, "percent": 10.0, "rsq": 2.0},
    "options": {"png": True, "clear": False, "follow": True},
}

def load_state() -> dict:
    st = json.loads(json.dumps(DEFAULT_STATE))
    if STATE_FILE.exists():
        try:
            saved = json.loads(STATE_FILE.read_text("utf-8"))
            # params/options сливаются с defaults ниже, а не заменяются целиком.
            st.update({k: v for k, v in saved.items()
                       if k in st and k not in ("params", "options")})
            st["params"].update(saved.get("params", {}))
            st["options"].update(saved.get("options", {}))
        except Exception as e:
            log.warning("Состояние повреждено (%s) — значения по умолчанию", e)
    return st

def save_state(st: dict):
    STATE_FILE.write_text(json.dumps(st, ensure_ascii=False, indent=2), "utf-8")

def missing_files():
    return [f for f in BACKEND_FILES if not (PROJECT_ROOT / f).is_file()]

if BACKEND_ERROR is None:
    class LabDB(DatabaseManager):
        """DatabaseManager проекта + операции для интерфейса."""
        def insert_full(self, row: dict):
            conn = sqlite3.connect(self.db_path)
            cols = ["sample_name","path_I","path_U","I_max","U_breakdown","t_sh",
                    "action_integral","energy","Rsq","threshold_I",
                    "isolation_resistance","scan_path"]
            vals = [row.get(c) for c in cols]
            if row.get("timestamp"):
                cols.append("timestamp"); vals.append(row["timestamp"])
            conn.execute(f"INSERT OR REPLACE INTO experiments ({','.join(cols)}) "
                         f"VALUES ({','.join('?'*len(cols))})", vals)
            conn.commit(); conn.close()
        def update_riso(self, name, ohm):
            conn = sqlite3.connect(self.db_path)
            conn.execute("UPDATE experiments SET isolation_resistance=? WHERE sample_name=?", (ohm, name))
            conn.commit(); conn.close()
        def delete_samples(self, names):
            if not names: return []
            conn = sqlite3.connect(self.db_path); cur = conn.cursor()
            ph = ",".join("?"*len(names))
            cur.execute(f"SELECT * FROM experiments WHERE sample_name IN ({ph})", names)
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            cur.execute(f"DELETE FROM experiments WHERE sample_name IN ({ph})", names)
            conn.commit(); conn.close(); return rows
        def count(self):
            conn = sqlite3.connect(self.db_path)
            n = conn.execute("SELECT COUNT(*) FROM experiments").fetchone()[0]
            conn.close(); return n
else:
    LabDB = None

def resolve_threshold(mode, threshold, percent, current):
    if mode == "pct":
        imax = float(np.max(np.abs(current))) if len(current) else 0.0
        return imax * float(percent) / 100.0
    return float(threshold)

def metrics_for(t, u, i, thr, rsq):
    return SelfHealingAnalyzer(current_threshold=thr, rsq=rsq).calculate_metrics(t, u, i, thr)

def interval_for(t, i, thr):
    return SelfHealingAnalyzer(current_threshold=thr).find_tsh_interval(t, i, thr)

def cumtrapz(y, x):
    d = np.diff(x)
    a = (y[1:] + y[:-1]) * 0.5 * d
    return np.concatenate(([0.0], np.cumsum(a)))

def arr(a, nd=6):
    a = np.nan_to_num(np.asarray(a, dtype=float), nan=0.0, posinf=0.0, neginf=0.0)
    return np.round(a, nd).tolist()

def decimate(x, ys, target):
    """min/max-децимация по первому ряду: пики не теряются."""
    n = len(x)
    if n <= target or target < 4: return x, ys, n
    buckets = max(2, target // 2)
    edges = np.linspace(0, n, buckets + 1).astype(int)
    idx = []; prim = ys[0]
    for b in range(buckets):
        s, e = int(edges[b]), int(edges[b+1])
        if e - s <= 0: continue
        seg = prim[s:e]
        idx.append(s + int(np.argmin(seg))); idx.append(s + int(np.argmax(seg)))
    sel = np.unique(np.asarray(idx, dtype=int))
    return x[sel], [y[sel] for y in ys], n

_WAVES = OrderedDict()

def waveforms(row):
    key = (row["path_U"], row["path_I"])
    try:
        stamp = (os.path.getmtime(row["path_U"]), os.path.getmtime(row["path_I"]))
    except OSError:
        stamp = (0, 0)
    ck = key + stamp
    if ck in _WAVES:
        _WAVES.move_to_end(ck); return _WAVES[ck]
    tu, u = CsvParser.parse(row["path_U"])
    ti, i = CsvParser.parse(row["path_I"])
    if len(tu) != len(ti):
        m = min(len(tu), len(ti))
        log.warning("%s: разная длина U/I (%d/%d) — обрезано до %d", row["sample_name"], len(tu), len(ti), m)
        tu, u, ti, i = tu[:m], u[:m], ti[:m], i[:m]
    val = (ti, i, u); _WAVES[ck] = val
    while len(_WAVES) > 8: _WAVES.popitem(last=False)
    return val

def build_row(name, path_i, path_u, m, thr, rsq, riso=None, scan=None):
    return dict(sample_name=name, path_I=path_i, path_U=path_u,
                I_max=m["I_max"], U_breakdown=m["U_breakdown"], t_sh=m["t_sh"],
                action_integral=m["action_integral"], energy=m["energy"],
                Rsq=rsq, threshold_I=thr, isolation_resistance=riso, scan_path=scan)

def preview(row, mode, threshold, percent, rsq, points=4000):
    """Данные для осциллографа + энергетический баланс. Метрики считает ядро."""
    t, i, u = waveforms(row)
    thr = resolve_threshold(mode, threshold, percent, i)
    out = {"sample": row["sample_name"], "thr": thr, "rsq": float(rsq),
           "total": int(len(t)), "metrics": None, "error": None,
           "interval": None, "ledger": None,
           "stored_thr": row.get("threshold_I"), "stored_rsq": row.get("Rsq")}
    m = None
    try:
        m = metrics_for(t, u, i, thr, rsq)
        t0, t1 = interval_for(t, i, thr)
    except Exception as e:
        out["error"] = str(e); t0, t1 = float(t[0]), float(t[-1])
    tus = (t - t0) * 1e6
    end = (t1 - t0) * 1e6
    mask = ((tus >= 0) & (tus <= end)) if m else np.ones(len(t), dtype=bool)
    if mask.sum() < 2: mask = np.ones(len(t), dtype=bool)
    xs, iy, uy = tus[mask], np.abs(i[mask]), u[mask]
    dx, dy, _ = decimate(xs, [iy, uy], int(points))
    out["t"], out["i"], out["u"] = arr(dx, 6), arr(dy[0], 6), arr(dy[1], 3)
    out["shown"] = int(len(dx))
    if m:
        ts = xs * 1e-6
        cs, vs = i[mask], u[mask]
        p = cumtrapz(vs * cs, ts)
        loss = 4.0 * float(rsq) * cumtrapz(cs ** 2, ts)
        lx, ly, _ = decimate(xs, [p, loss, p - loss], 700)
        out["ledger"] = {"t": arr(lx, 6), "p": arr(ly[0]*1e3, 6),
                         "loss": arr(ly[1]*1e3, 6), "w": arr(ly[2]*1e3, 6)}
        out["interval"] = [0.0, float(end)]
        out["metrics"] = {k: float(v) for k, v in m.items()}
    return out

def render_png(path, t, i, u, thr, rsq, m, sample):
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    fig = Figure(figsize=(12, 7), dpi=150, constrained_layout=True)
    FigureCanvasAgg(fig)
    fig.patch.set_facecolor("#0D1424")
    ax = fig.add_subplot(111); ax.set_facecolor("#0A1120")
    t0, t1 = interval_for(t, i, thr)
    tus = (t - t0) * 1e6; end = (t1 - t0) * 1e6
    mask = (tus >= 0) & (tus <= end)
    ax.plot(tus[mask], np.abs(i[mask]), color="#FFB454", lw=1.3, label="|Ток|")
    ax.axvspan(0, end, color="#4CC9F0", alpha=0.07)
    ax.axvline(0, color="#A3E635", ls="--", lw=1.1, label="t = 0 (триггер)")
    ax.axvline(end, color="#8B5CF6", ls="--", lw=1.3, label=f"t_end = {end:.2f} мкс")
    ax.axhline(thr, color="#F72585", ls=(0,(4,3)), lw=1.5, label=f"Порог = {thr:.3g} А")
    ax.set_xscale("symlog", linthresh=0.1); ax.set_yscale("symlog", linthresh=0.1)
    ax.set_xlabel("Время (мкс)", color="#9FB0D8"); ax.set_ylabel("|Ток| (А)", color="#9FB0D8")
    ax.set_title(f"{sample} · осциллограмма тока самовосстановления", color="#E8EEFC", pad=10)
    ax.grid(True, which="both", color="#223052", alpha=0.6, lw=0.6)
    ax.tick_params(colors="#9FB0D8")
    for s in ax.spines.values(): s.set_color("#243252")
    ax.text(0.02, 0.97, f"I_max = {m['I_max']:.3f} А\nU_br  = {m['U_breakdown']:.1f} В\n"
                        f"t_sh  = {m['t_sh']*1e6:.3f} мкс\nW     = {m['energy']*1e3:.3f} мДж",
            transform=ax.transAxes, va="top", family="monospace", fontsize=9, color="#E8EEFC",
            bbox=dict(boxstyle="round,pad=0.5", fc="#18233C", ec="#38618C", alpha=0.95))
    leg = ax.legend(loc="upper right", fontsize=8, framealpha=0.92)
    leg.get_frame().set_facecolor("#121B30"); leg.get_frame().set_edgecolor("#243252")
    for tx in leg.get_texts(): tx.set_color("#E8EEFC")
    fig.savefig(path, facecolor=fig.get_facecolor())

DEMO_SPECS = [("01",340,2.4,0.9,4200),("02",420,3.1,1.2,3600),
              ("03",510,4.2,1.6,2900),("04",560,3.6,2.2,2600),
              ("05",640,5.5,1.4,2100),("06",720,6.2,2.8,1500),
              ("07",800,7.4,3.2,980),("08",880,8.1,2.0,620)]
DEMO_RISO = {n: r * 1e6 for n, _, _, _, r in DEMO_SPECS}

def generate_demo(root: Path = DEMO_DATA, force=False):
    rng = np.random.default_rng(7)
    root = Path(root); root.mkdir(parents=True, exist_ok=True)
    t = np.linspace(-12e-6, 48e-6, 6000)
    for name, u0, i0, tau_us, _ in DEMO_SPECS:
        f = root / name; f.mkdir(exist_ok=True)
        fu, fi = f / "usr_wf_C1_data.csv", f / "usr_wf_C2_data.csv"
        if fu.exists() and fi.exists() and not force: continue
        tau = tau_us * 1e-6
        tp = np.clip(t, 0, None)
        shape = np.exp(-tp/tau) - np.exp(-tp/60e-9); shape /= shape.max()
        ring = 0.06 * np.exp(-tp/(0.3*tau)) * np.sin(2*np.pi*4e6*tp)
        cur = i0 * (shape + ring) * (t >= 0)
        if name == "05":
            t2 = np.clip(t - 6e-6, 0, None)
            s2 = np.exp(-t2/0.8e-6) - np.exp(-t2/50e-9)
            cur += 0.35 * i0 * s2 / s2.max() * (t >= 6e-6)
        cur += rng.normal(0, 0.003, t.size)
        dip = 0.06*u0*np.exp(-tp/8e-6)*(1-np.exp(-tp/0.15e-6))*(t >= 0)
        vol = u0 - dip + rng.normal(0, 0.5, t.size)
        pu = [f"{a:.6E},{b:.6E}" for a, b in zip(t, vol)]
        pi = [f"{a:.6E},{b:.6E}" for a, b in zip(t, cur)]
        fu.write_text("TIME,CH1\n" + "\n".join(pu), "utf-8")
        fi.write_text("".join(pi) if name == "07" else "TIME,CH2\n" + "\n".join(pi), "utf-8")
    log.info("Демо-набор готов: %d экспериментов в %s", len(DEMO_SPECS), root)
