# -*- coding: utf-8 -*-
"""Интеграционные тесты HTTP-API (gui.server) на временном демо-наборе.

Состояние и демо-данные изолированы во временной папке — файлы проекта
(gui_state.json, gui_demo/) не затрагиваются.
"""
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from gui import core
from gui.server import API, Handler


def _get(base, path):
    with urllib.request.urlopen(base + path, timeout=10) as r:
        return r.status, r.read(), dict(r.headers)


def _post(base, path, payload):
    req = urllib.request.Request(base + path, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


@unittest.skipIf(core.BACKEND_ERROR is not None, "ядро не импортируется")
class TestHttpApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        root = Path(cls._tmp.name)
        demo_data = root / "demo_data"
        # generate_demo связывает DEMO_DATA в default-аргументе при определении,
        # поэтому подменяем функцию обёрткой, направляющей генерацию во tmp.
        orig_generate = core.generate_demo

        def generate_tmp(root=None, force=False):
            return orig_generate(demo_data if root is None else root, force)

        cls._patches = [
            patch.object(core, "STATE_FILE", root / "gui_state.json"),
            patch.object(core, "DEMO_DATA", demo_data),
            patch.object(core, "DEMO_RESULTS", root / "demo_results"),
            patch.object(core, "DEFAULT_RESULTS", root / "results"),
            patch.object(core, "generate_demo", generate_tmp),
        ]
        for p in cls._patches:
            p.start()
        cls.api = API()
        cls._old_handler_api = Handler.api
        Handler.api = cls.api
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.httpd.daemon_threads = True
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls._thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls._thread.start()
        # Один прогон обработки без PNG — записи появляются в БД.
        cls.api.run({"options": {"png": False, "clear": True}})
        cls._wait_job()

    @classmethod
    def _wait_job(cls, timeout=90):
        deadline = time.time() + timeout
        while time.time() < deadline:
            _, body, _ = _get(cls.base, "/api/state")
            st = json.loads(body)
            if not st["job"]["running"]:
                return st
            time.sleep(0.2)
        raise AssertionError("Обработка не завершилась за отведённое время")

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        Handler.api = cls._old_handler_api
        for p in cls._patches:
            p.stop()
        cls._tmp.cleanup()

    def _state(self):
        _, body, _ = _get(self.base, "/api/state")
        return json.loads(body)

    def test_state_backend_and_scan(self):
        st = self._state()
        self.assertTrue(st["backend"]["ok"])
        self.assertEqual(st["scan_count"], len(core.DEMO_SPECS))
        self.assertTrue(st["is_demo"])
        self.assertIn("python", st["versions"])

    def test_job_processed_all_samples(self):
        st = self._state()
        self.assertEqual(st["job"]["ok"], len(core.DEMO_SPECS))
        self.assertEqual(st["job"]["err"], 0)
        self.assertEqual(len(st["records"]), len(core.DEMO_SPECS))

    def test_static_files(self):
        for path, needle in (("/", b"<html"), ("/app.js", b""), ("/app.css", b""),
                             ("/scope.js", b""), ("/charts.js", b"")):
            status, body, headers = _get(self.base, path)
            self.assertEqual(status, 200, path)
            self.assertTrue(body, path)
        self.assertIn(b"<html", _get(self.base, "/")[1].lower())

    def test_path_traversal_blocked(self):
        try:
            status, _, _ = _get(self.base, "/%2e%2e/self_healing_analyzer.py")
        except urllib.error.HTTPError as e:
            status = e.code
        self.assertEqual(status, 404)

    def test_unknown_endpoints(self):
        try:
            _get(self.base, "/api/nope")
            self.fail("ожидался 404")
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 404)
        status, body = _post(self.base, "/api/nope", {})
        self.assertEqual(status, 404)
        self.assertIn("error", body)

    def test_preview(self):
        status, pv = _post(self.base, "/api/preview",
                           {"sample": "01", "points": 2000, "mode": "abs",
                            "threshold": 2.0, "rsq": 2.0})
        self.assertEqual(status, 200)
        self.assertIsNotNone(pv["metrics"])
        self.assertIsNotNone(pv["ledger"])
        self.assertEqual(len(pv["t"]), len(pv["i"]), len(pv["u"]))
        self.assertGreater(len(pv["t"]), 2)

    def test_preview_unknown_sample_400(self):
        status, body = _post(self.base, "/api/preview", {"sample": "no_such"})
        self.assertEqual(status, 400)
        self.assertIn("error", body)

    def test_params_clamped(self):
        status, res = _post(self.base, "/api/params",
                            {"threshold": -5, "percent": 500, "rsq": -1, "mode": "weird"})
        self.assertEqual(status, 200)
        self.assertGreaterEqual(res["params"]["threshold"], 0.001)
        self.assertLessEqual(res["params"]["percent"], 100.0)
        self.assertGreaterEqual(res["params"]["rsq"], 0.0)
        self.assertEqual(res["params"]["mode"], "abs")
        # Возврат к значениям по умолчанию, чтобы не влиять на другие тесты.
        _post(self.base, "/api/params",
              {"mode": "abs", "threshold": 2.0, "percent": 10.0, "rsq": 2.0})

    def test_riso_set_and_clear(self):
        status, _ = _post(self.base, "/api/riso", {"sample": "02", "value": 3e6})
        self.assertEqual(status, 200)
        rec = next(r for r in self._state()["records"] if r["sample_name"] == "02")
        self.assertAlmostEqual(rec["isolation_resistance"], 3e6)
        _post(self.base, "/api/riso", {"sample": "02", "value": None})
        rec = next(r for r in self._state()["records"] if r["sample_name"] == "02")
        self.assertIsNone(rec["isolation_resistance"])

    def test_delete_and_restore(self):
        status, res = _post(self.base, "/api/delete", {"names": ["08"]})
        self.assertEqual(status, 200)
        self.assertEqual(len(res["removed"]), 1)
        self.assertEqual(len(self._state()["records"]), len(core.DEMO_SPECS) - 1)
        status, res = _post(self.base, "/api/restore", {"rows": res["removed"]})
        self.assertEqual(status, 200)
        self.assertEqual(res["restored"], 1)
        self.assertEqual(len(self._state()["records"]), len(core.DEMO_SPECS))

    def test_recompute_changes_energy(self):
        before = next(r for r in self._state()["records"] if r["sample_name"] == "03")
        status, new = _post(self.base, "/api/recompute",
                            {"sample": "03", "params": {"rsq": 4.0, "mode": "abs",
                                                        "threshold": 2.0}})
        self.assertEqual(status, 200)
        self.assertAlmostEqual(new["energy"],
                               before["energy"] - 4.0 * 2.0 * before["action_integral"])
        _post(self.base, "/api/recompute",
              {"sample": "03", "params": {"rsq": 2.0, "mode": "abs", "threshold": 2.0}})

    def test_export_csv_download(self):
        status, body, headers = _get(self.base, "/api/export?fmt=csv")
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers.get("Content-Disposition", ""))
        text = body.decode("utf-8-sig")
        self.assertIn("sample_name", text.splitlines()[0])
        self.assertIn("01", text)

    def test_export_xlsx_download(self):
        status, body, headers = _get(self.base, "/api/export?fmt=xlsx")
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"PK"))  # сигнатура zip/xlsx

    def test_dirs_invalid_input_400(self):
        status, body = _post(self.base, "/api/dirs",
                             {"input_dir": str(Path(self._tmp.name) / "missing")})
        self.assertEqual(status, 400)
        self.assertIn("error", body)


if __name__ == "__main__":
    unittest.main()