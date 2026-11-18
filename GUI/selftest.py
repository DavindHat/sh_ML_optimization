# -*- coding: utf-8 -*-
"""Проверка связки GUI с ядром и HTTP-API. Запуск: python -m gui.selftest"""
import json, threading, tempfile, urllib.request
from pathlib import Path
from http.server import ThreadingHTTPServer
from . import core
from .server import API, Handler

def main():
    print("=" * 70)
    print("ПРОВЕРКА МПК·СВ GUI")
    print("=" * 70)
    print("Корень проекта:", core.PROJECT_ROOT)
    if core.BACKEND_ERROR:
        print("ОШИБКА ядра:", core.BACKEND_ERROR, "| нет файлов:", core.missing_files())
        return 1
    print("Ядро импортировано:", ", ".join(core.BACKEND_FILES), "[OK]")
    core.generate_demo()
    exps = core.scan_experiments(str(core.DEMO_DATA))
    print(f"scan_experiments: {len(exps)} экспериментов [OK]")
    with tempfile.TemporaryDirectory() as tmp:
        db = core.LabDB(str(Path(tmp) / "t.db"))
        print(f"{'обр.':<7}{'I_max,А':>10}{'U_br,В':>10}{'t_sh,мкс':>12}{'W,мДж':>12}{'точек':>10}")
        for e in exps:
            row = {"sample_name": e["sample_name"], "path_U": e["C1_path"], "path_I": e["C2_path"]}
            t, i, u = core.waveforms(row)
            thr = core.resolve_threshold("abs", 2.0, 10.0, i)
            m = core.metrics_for(t, u, i, thr, 2.0)
            db.insert_full(core.build_row(e["sample_name"], e["C2_path"], e["C1_path"], m, thr, 2.0,
                                          core.DEMO_RISO.get(e["sample_name"])))
            pv = core.preview(row, "abs", 2.0, 10.0, 2.0, 4000)
            assert pv["metrics"] and pv["ledger"] and len(pv["t"]) == len(pv["i"]) == len(pv["u"])
            core.render_png(str(Path(tmp) / f"{e['sample_name']}.png"), t, i, u, thr, 2.0, m, e["sample_name"])
            print(f"{e['sample_name']:<7}{m['I_max']:>10.3f}{m['U_breakdown']:>10.1f}"
                  f"{m['t_sh']*1e6:>12.3f}{m['energy']*1e3:>12.3f}{pv['shown']:>10}")
        assert db.count() == len(exps)
        db.update_riso(exps[0]["sample_name"], 1e9)
        removed = db.delete_samples([exps[0]["sample_name"]])
        db.insert_full(removed[0])
        assert db.count() == len(exps)
        db.export_to_csv(str(Path(tmp) / "t.csv"))
        print("БД и PNG-рендер [OK]")
    api = API(); Handler.api = api
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    try:
        for ep in ("/", "/app.js", "/app.css", "/scope.js", "/charts.js", "/api/state"):
            with urllib.request.urlopen(base + ep, timeout=5) as r:
                assert r.status == 200 and r.read()
        st = json.loads(urllib.request.urlopen(base + "/api/state").read())
        assert st["backend"]["ok"]
        req = urllib.request.Request(base + "/api/preview",
                                     data=json.dumps({"sample": st["records"][0]["sample_name"],
                                                      "points": 2000}).encode(),
                                     headers={"Content-Type": "application/json"})
        pv = json.loads(urllib.request.urlopen(req).read())
        assert pv["metrics"] and len(pv["t"]) > 10
        print(f"HTTP: статика и API ({pv['shown']} точек) [OK]")
    finally:
        httpd.shutdown(); httpd.server_close()
    print("=" * 70)
    print("ГОТОВО. Запуск интерфейса:  python run_gui.py")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
