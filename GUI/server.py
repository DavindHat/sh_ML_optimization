# -*- coding: utf-8 -*-
"""Локальный HTTP+SSE сервер: JSON-API поверх алгоритмов проекта и раздача фронтенда."""
from __future__ import annotations
import os, sys, json, time, queue, shutil, logging, tempfile, threading
import traceback, webbrowser, subprocess, mimetypes
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import numpy as np
from . import core

WEB = Path(__file__).resolve().parent / "web"
log = logging.getLogger("gui")

class Bus:
    def __init__(self):
        self._subs = []; self._lock = threading.Lock(); self.history = []
    def subscribe(self):
        q = queue.Queue(maxsize=2000)
        with self._lock: self._subs.append(q)
        return q
    def unsubscribe(self, q):
        with self._lock:
            if q in self._subs: self._subs.remove(q)
    def publish(self, event, data):
        if event == "log":
            self.history.append(data); del self.history[:-800]
        with self._lock: subs = list(self._subs)
        for q in subs:
            try: q.put_nowait((event, data))
            except queue.Full: pass

class BusHandler(logging.Handler):
    def __init__(self, bus):
        super().__init__(); self.bus = bus
    def emit(self, record):
        try:
            self.bus.publish("log", {"level": record.levelname, "msg": record.getMessage(),
                                     "ts": time.strftime("%H:%M:%S")})
        except Exception: pass

class Job:
    def __init__(self, api, params, options, demo=False):
        self.api, self.params, self.options, self.demo = api, params, options, demo
        self.cancel = False; self.running = True
        self.total = self.done = self.ok = self.err = 0
        self.current = ""; self.started = time.time()
        self.thread = threading.Thread(target=self._run, daemon=True)
    def snapshot(self):
        return {"running": self.running, "total": self.total, "done": self.done,
                "ok": self.ok, "err": self.err, "current": self.current,
                "elapsed": round(time.time() - self.started, 2)}
    def start(self): self.thread.start()
    def _run(self):
        api, bus = self.api, self.api.bus
        try:
            db = api.db
            exps = core.scan_experiments(api.state["input_dir"])
            self.total = len(exps)
            bus.publish("job/started", {"names": [e["sample_name"] for e in exps],
                                        "total": self.total, "params": self.params})
            if not exps:
                log.warning("Не найдено ни одного эксперимента (нужны подпапки с *C1*.csv и *C2*.csv)")
            graphs = Path(api.state["results_dir"]) / "graphs"
            if self.options.get("png"): graphs.mkdir(parents=True, exist_ok=True)
            log.info("Параметры запуска: режим=%s, порог=%s, Rsq=%.3f Ом/кв", self.params["mode"],
                     f"{self.params['percent']}% от I_max" if self.params["mode"] == "pct"
                     else f"{self.params['threshold']} А", self.params["rsq"])
            for exp in exps:
                if self.cancel: break
                name = exp["sample_name"]; self.current = name
                bus.publish("progress", self.snapshot())
                try:
                    t, i, u = core.waveforms({"sample_name": name,
                                              "path_U": exp["C1_path"], "path_I": exp["C2_path"]})
                    thr = core.resolve_threshold(self.params["mode"], self.params["threshold"],
                                                 self.params["percent"], i)
                    m = core.metrics_for(t, u, i, thr, self.params["rsq"])
                    row = core.build_row(name, exp["C2_path"], exp["C1_path"], m, thr,
                                         self.params["rsq"], exp.get("isolation_resistance"),
                                         exp.get("scan_path"))
                    db.insert_full(row)
                    if self.options.get("png"):
                        core.render_png(str(graphs / f"{name}_oscillogram.png"),
                                        t, i, u, thr, self.params["rsq"], m, name)
                    self.ok += 1
                    bus.publish("record", row)
                    log.info("OK %s: I_max=%.3f А, U_br=%.1f В, t_sh=%.3f мкс, W=%.4f мДж",
                             name, m["I_max"], m["U_breakdown"], m["t_sh"]*1e6, m["energy"]*1e3)
                except Exception as e:
                    self.err += 1
                    bus.publish("failed", {"sample": name, "error": str(e)})
                    log.error("ОШИБКА %s: %s", name, e)
                self.done += 1
                bus.publish("progress", self.snapshot())
            if self.demo and not self.cancel:
                for n, ohm in core.DEMO_RISO.items():
                    try: db.update_riso(n, ohm)
                    except Exception: pass
        except Exception:
            log.error("Сбой обработки:\n%s", traceback.format_exc())
        finally:
            self.running = False; self.current = ""
            bus.publish("job/finished", dict(self.snapshot(), cancelled=self.cancel))
            bus.publish("state", self.api.snapshot())

class API:
    def __init__(self):
        self.bus = Bus(); self.state = core.load_state()
        self.db = None; self.job = None; self.lock = threading.Lock()
        if core.BACKEND_ERROR is None: self._ensure_dirs()
    def _ensure_dirs(self):
        st = self.state
        if not st["input_dir"] or not Path(st["input_dir"]).is_dir():
            core.generate_demo()
            st["input_dir"] = str(core.DEMO_DATA); st["results_dir"] = str(core.DEMO_RESULTS)
        if not st["results_dir"]: st["results_dir"] = str(core.DEFAULT_RESULTS)
        Path(st["results_dir"]).mkdir(parents=True, exist_ok=True)
        self.db = core.LabDB(str(Path(st["results_dir"]) / "self_healing_data.db"))
        core.save_state(st)
    def is_demo(self):
        try: return Path(self.state["input_dir"]).resolve() == core.DEMO_DATA.resolve()
        except Exception: return False
    def scan_count(self):
        try: return len(core.scan_experiments(self.state["input_dir"]))
        except Exception: return 0
    def snapshot(self):
        import matplotlib
        recs = self.db.get_all_experiments() if self.db else []
        return {"backend": {"ok": core.BACKEND_ERROR is None, "error": core.BACKEND_ERROR,
                            "missing": core.missing_files()},
                "project_root": str(core.PROJECT_ROOT),
                "input_dir": self.state["input_dir"], "results_dir": self.state["results_dir"],
                "db_path": self.db.db_path if self.db else "",
                "is_demo": self.is_demo(), "scan_count": self.scan_count(),
                "params": self.state["params"], "options": self.state["options"],
                "records": recs,
                "job": self.job.snapshot() if self.job else
                       {"running": False, "total": 0, "done": 0, "ok": 0, "err": 0, "current": "", "elapsed": 0},
                "versions": {"python": sys.version.split()[0], "numpy": np.__version__,
                             "matplotlib": matplotlib.__version__},
                "demo_dir": str(core.DEMO_DATA)}
    def row(self, name):
        for r in self.db.get_all_experiments():
            if r["sample_name"] == name: return r
        raise KeyError(f"Образец не найден: {name}")
    def set_dirs(self, payload):
        inp = payload.get("input_dir") or self.state["input_dir"]
        res = payload.get("results_dir") or self.state["results_dir"]
        if not Path(inp).is_dir(): raise ValueError(f"Входная папка не существует: {inp}")
        Path(res).mkdir(parents=True, exist_ok=True)
        self.state["input_dir"] = str(Path(inp).resolve())
        self.state["results_dir"] = str(Path(res).resolve())
        self.db = core.LabDB(str(Path(self.state["results_dir"]) / "self_healing_data.db"))
        core.save_state(self.state)
        log.info("Папки: вход=%s · результаты=%s", self.state["input_dir"], self.state["results_dir"])
        self.bus.publish("state", self.snapshot())
        return self.snapshot()
    def set_params(self, payload):
        p = self.state["params"]
        for k in ("mode","threshold","percent","rsq"):
            if k in payload: p[k] = payload[k]
        p["mode"] = "pct" if p["mode"] == "pct" else "abs"
        p["threshold"] = max(0.001, float(p["threshold"]))
        p["percent"] = min(100.0, max(0.1, float(p["percent"])))
        p["rsq"] = max(0.0, float(p["rsq"]))
        for k in ("png","clear","follow"):
            if k in payload.get("options", {}): self.state["options"][k] = bool(payload["options"][k])
        core.save_state(self.state)
        return {"params": p, "options": self.state["options"]}
    def run(self, payload, demo=False):
        with self.lock:
            if self.job and self.job.running: raise RuntimeError("Обработка уже выполняется")
            params = dict(self.state["params"]); params.update(payload.get("params", {}))
            options = dict(self.state["options"]); options.update(payload.get("options", {}))
            self.state["params"], self.state["options"] = params, options
            core.save_state(self.state)
            db_path = Path(self.state["results_dir"]) / "self_healing_data.db"
            if options.get("clear") and db_path.exists():
                db_path.unlink(); self.db = core.LabDB(str(db_path))
                log.info("База данных очищена: %s", db_path)
            self.job = Job(self, params, options, demo); self.job.start()
        return self.job.snapshot()
    def cancel(self):
        if self.job and self.job.running:
            self.job.cancel = True; return {"cancelling": True}
        return {"cancelling": False}
    def demo(self):
        core.generate_demo(force=True)
        self.set_dirs({"input_dir": str(core.DEMO_DATA), "results_dir": str(core.DEMO_RESULTS)})
        return self.run({"options": {"clear": True}}, demo=True)
    def preview(self, payload):
        p = self.state["params"]
        return core.preview(self.row(payload["sample"]),
                            payload.get("mode", p["mode"]), payload.get("threshold", p["threshold"]),
                            payload.get("percent", p["percent"]), payload.get("rsq", p["rsq"]),
                            payload.get("points", 4000))
    def recompute(self, payload):
        name = payload["sample"]
        p = dict(self.state["params"]); p.update(payload.get("params", {}))
        row = self.row(name)
        t, i, u = core.waveforms(row)
        thr = core.resolve_threshold(p["mode"], p["threshold"], p["percent"], i)
        m = core.metrics_for(t, u, i, thr, p["rsq"])
        new = core.build_row(name, row["path_I"], row["path_U"], m, thr, p["rsq"],
                             row.get("isolation_resistance"), row.get("scan_path"))
        self.db.insert_full(new)
        log.info("Образец %s пересчитан: порог=%.3f А, Rsq=%.3f, W=%.4f мДж", name, thr, p["rsq"], m["energy"]*1e3)
        self.bus.publish("state", self.snapshot())
        return new
    def set_riso(self, payload):
        ohm = payload.get("value")
        ohm = float(ohm) if ohm not in (None, "", 0) else None
        self.db.update_riso(payload["sample"], ohm)
        log.info("R_iso %s = %s", payload["sample"], f"{ohm/1e6:.3f} МОм" if ohm else "очищено")
        self.bus.publish("state", self.snapshot())
        return {"ok": True}
    def delete(self, payload):
        rows = self.db.delete_samples(payload.get("names", []))
        log.info("Удалено записей: %d", len(rows))
        self.bus.publish("state", self.snapshot())
        return {"removed": rows}
    def restore(self, payload):
        rows = payload.get("rows", [])
        for r in rows: self.db.insert_full(r)
        log.info("Восстановлено записей: %d", len(rows))
        self.bus.publish("state", self.snapshot())
        return {"restored": len(rows)}
    def export(self, fmt):
        if not self.db.count(): raise ValueError("Таблица пуста — нечего экспортировать")
        tmp = Path(tempfile.mkdtemp(prefix="mpk_export_"))
        if fmt == "xlsx":
            try:
                import openpyxl  # noqa
            except ImportError:
                raise ValueError("Не установлен openpyxl. Выполните: pip install openpyxl")
            path = tmp / "results_table.xlsx"; self.db.export_to_excel(str(path))
        else:
            path = tmp / "results_table.csv"; self.db.export_to_csv(str(path))
        return path
    def fs_list(self, path):
        if not path:
            if os.name == "nt":
                import string
                roots = [f"{d}:\\" for d in string.ascii_uppercase if Path(f"{d}:\\").exists()]
            else:
                roots = ["/"]
            roots += [str(Path.home()), str(core.PROJECT_ROOT)]
            return {"path": "", "parent": None, "roots": list(dict.fromkeys(roots)), "dirs": []}
        p = Path(path)
        if not p.is_dir(): raise ValueError(f"Папка не найдена: {path}")
        dirs = []
        try:
            for d in sorted(p.iterdir(), key=lambda x: x.name.lower())[:400]:
                if not d.is_dir() or d.name.startswith("."): continue
                try:
                    n = sum(1 for s in d.iterdir() if s.is_dir()
                            and any(s.glob("*C1*.csv")) and any(s.glob("*C2*.csv")))
                except Exception: n = 0
                dirs.append({"name": d.name, "path": str(d), "experiments": n})
        except PermissionError:
            raise ValueError("Нет доступа к этой папке")
        return {"path": str(p.resolve()), "parent": str(p.parent) if p.parent != p else None,
                "roots": [str(Path.home()), str(core.PROJECT_ROOT)], "dirs": dirs}
    def fs_dialog(self):
        if sys.platform == "darwin":
            raise ValueError("Системный диалог недоступен на macOS — используйте браузер папок")
        try:
            from tkinter import Tk, filedialog
            root = Tk(); root.withdraw(); root.attributes("-topmost", True)
            path = filedialog.askdirectory(title="Выберите папку",
                                           initialdir=self.state["input_dir"] or str(Path.home()))
            root.destroy()
            return {"path": str(Path(path).resolve()) if path else None}
        except Exception as e:
            raise ValueError(f"Системный диалог недоступен ({e}) — используйте браузер папок")
    def reveal(self, payload):
        path = payload.get("path") or self.state["results_dir"]
        try:
            if os.name == "nt": os.startfile(path)
            elif sys.platform == "darwin": subprocess.Popen(["open", path])
            else: subprocess.Popen(["xdg-open", path])
            return {"ok": True}
        except Exception as e:
            raise ValueError(f"Не удалось открыть папку: {e}")

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "MPKLabGUI/2.0"
    api: API = None
    def log_message(self, fmt, *args): pass
    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers(); self.wfile.write(body)
    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n: return {}
        try: return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception: return {}
    def _static(self, path):
        rel = "index.html" if path in ("/", "") else unquote(path.lstrip("/"))
        target = (WEB / rel).resolve()
        if not str(target).startswith(str(WEB.resolve())) or not target.is_file():
            self._json({"error": "not found"}, 404); return
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers(); self.wfile.write(data)
    def _sse(self):
        q = self.api.bus.subscribe()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers(); self.close_connection = True
        def send(event, data):
            self.wfile.write(f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8"))
            self.wfile.flush()
        try:
            send("state", self.api.snapshot())
            for item in self.api.bus.history[-120:]: send("log", item)
            while True:
                try: ev, data = q.get(timeout=12)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n"); self.wfile.flush(); continue
                send(ev, data)
        except (BrokenPipeError, ConnectionResetError, OSError, ValueError):
            pass
        finally:
            self.api.bus.unsubscribe(q)
    def _download(self, path: Path):
        data = path.read_bytes()
        ctype = ("text/csv" if path.suffix == ".csv" else
                 "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers(); self.wfile.write(data)
        shutil.rmtree(path.parent, ignore_errors=True)
    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/api/events": return self._sse()
            if u.path == "/api/state": return self._json(self.api.snapshot())
            if u.path == "/api/fs/list": return self._json(self.api.fs_list(q.get("path", "")))
            if u.path == "/api/export": return self._download(self.api.export(q.get("fmt", "csv")))
            if u.path.startswith("/api/"): return self._json({"error": "unknown endpoint"}, 404)
            return self._static(u.path)
        except Exception as e:
            log.error("GET %s: %s", u.path, e)
            try: self._json({"error": str(e)}, 400)
            except Exception: pass
    def do_POST(self):
        u = urlparse(self.path); body = self._body()
        routes = {"/api/dirs": self.api.set_dirs, "/api/params": self.api.set_params,
                  "/api/run": lambda b: self.api.run(b), "/api/cancel": lambda b: self.api.cancel(),
                  "/api/demo": lambda b: self.api.demo(), "/api/preview": self.api.preview,
                  "/api/recompute": self.api.recompute, "/api/riso": self.api.set_riso,
                  "/api/delete": self.api.delete, "/api/restore": self.api.restore,
                  "/api/fs/dialog": lambda b: self.api.fs_dialog(), "/api/reveal": self.api.reveal}
        fn = routes.get(u.path)
        if fn is None: return self._json({"error": "unknown endpoint"}, 404)
        try: return self._json(fn(body))
        except Exception as e:
            log.error("%s: %s", u.path, e)
            return self._json({"error": str(e)}, 400)

def serve(port=8765, open_browser=True, window=False):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s · %(levelname)s · %(message)s")
    api = API()
    logging.getLogger().addHandler(BusHandler(api.bus))
    logging.captureWarnings(True)
    Handler.api = api
    httpd = None
    for p in range(port, port + 25):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", p), Handler); port = p; break
        except OSError: continue
    if httpd is None:
        print("Не удалось занять порт в диапазоне", port, port + 24); return 1
    httpd.daemon_threads = True
    url = f"http://127.0.0.1:{port}/"
    if core.BACKEND_ERROR:
        log.error("Ядро проекта не импортируется: %s", core.BACKEND_ERROR)
        log.error("Проверьте файлы рядом: %s", ", ".join(core.BACKEND_FILES))
    else:
        log.info("МПК·СВ рабочая станция запущена: %s", url)
        log.info("Корень проекта: %s", core.PROJECT_ROOT)
        if api.db.count() == 0 and api.is_demo():
            api.run({"options": {"clear": True}}, demo=True)
    if window:
        try:
            import webview
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            webview.create_window("МПК · СВ — рабочая станция", url, width=1560, height=940,
                                  background_color="#070B14")
            webview.start(); return 0
        except ImportError:
            log.info("pywebview не установлен — открываю браузер")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    print("\n  МПК · СВ  →  " + url + "\n  Остановка: Ctrl+C\n")
    try: httpd.serve_forever()
    except KeyboardInterrupt: print("\nОстановлено.")
    finally: httpd.server_close()
    return 0

def main():
    import argparse
    ap = argparse.ArgumentParser(description="Графическая станция МПК·СВ")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--window", action="store_true")
    a = ap.parse_args()
    return serve(a.port, not a.no_browser, a.window)
