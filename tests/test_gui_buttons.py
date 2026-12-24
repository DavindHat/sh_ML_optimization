# -*- coding: utf-8 -*-
"""Сквозные тесты всех кнопок GUI в реальном браузере (Playwright + системный MS Edge).

Запуск:  .venv\\Scripts\\python.exe -m unittest tests.test_gui_buttons -v
Требует: pip install -r requirements-dev.txt (браузер не скачивается — используется Edge).

Сервер и демо-данные изолированы во временной папке; файлы проекта не затрагиваются.
Системные действия (проводник, tkinter-диалог) подменяются in-process заглушками.
"""
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from gui import core
from gui.server import API, Handler

try:
    from playwright.sync_api import sync_playwright
    HAVE_PLAYWRIGHT = True
except ImportError:
    HAVE_PLAYWRIGHT = False

EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def _get_json(base, path):
    with urllib.request.urlopen(base + path, timeout=10) as r:
        return json.loads(r.read())


def _post_json(base, path, payload):
    req = urllib.request.Request(base + path, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


@unittest.skipUnless(HAVE_PLAYWRIGHT, "playwright не установлен (requirements-dev.txt)")
@unittest.skipUnless(any(Path(p).exists() for p in EDGE_PATHS), "MS Edge не найден")
@unittest.skipIf(core.BACKEND_ERROR is not None, "ядро не импортируется")
class TestGuiButtons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        root = Path(cls._tmp.name)
        cls.root = root
        cls.demo_data = root / "demo_data"
        orig_generate = core.generate_demo

        def generate_tmp(root=None, force=False):
            return orig_generate(cls.demo_data if root is None else root, force)

        cls._patches = [
            patch.object(core, "STATE_FILE", root / "gui_state.json"),
            patch.object(core, "DEMO_DATA", cls.demo_data),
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
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.api.run({"options": {"png": False, "clear": True}})
        cls._wait_server_job()

        cls._pw = sync_playwright().start()
        cls.browser = cls._pw.chromium.launch(channel="msedge", headless=True)
        cls.context = cls.browser.new_context(accept_downloads=True)
        cls.context.grant_permissions(["clipboard-read", "clipboard-write"])
        cls.page = cls.context.new_page()
        cls.page.set_default_timeout(15000)
        cls.page_errors = []
        cls.page.on("pageerror", lambda e: cls.page_errors.append(str(e)))
        cls.page.goto(cls.base)
        cls.page.wait_for_function("window.__mpk && __mpk.S.records.length === 8", timeout=30000)

    @classmethod
    def _wait_server_job(cls, timeout=90):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if cls.api.job is None or not cls.api.job.running:
                return
            time.sleep(0.1)
        raise AssertionError("Фоновая обработка не завершилась")

    @classmethod
    def tearDownClass(cls):
        cls.context.close()
        cls.browser.close()
        cls._pw.stop()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        Handler.api = cls._old_handler_api
        for p in cls._patches:
            p.stop()
        cls._tmp.cleanup()

    # ---------- helpers ----------
    def server_state(self):
        return _get_json(self.base, "/api/state")

    def wait_server_params(self, key, value, timeout=8):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.server_state()["params"][key] == value:
                return
            time.sleep(0.15)
        self.fail(f"Параметр {key}={value} не сохранён на сервере (баг персистентности?)")

    def wait_records(self, n):
        self.page.wait_for_function(f"__mpk.S.records.length === {n}", timeout=30000)

    def wait_job_idle(self):
        self.page.wait_for_function("!__mpk.S.job || !__mpk.S.job.running", timeout=90000)

    def set_range(self, sel, value):
        self.page.eval_on_selector(sel, "(el, v) => { el.value = v; el.dispatchEvent(new Event('input')); }", value)

    def wait_toast(self, text, timeout=10000):
        loc = self.page.locator("#toasts .toast p", has_text=text).last
        loc.wait_for(state="visible", timeout=timeout)
        return loc.text_content()

    def select_sample(self, name):
        self.page.locator(f"#sampleList .sitem:has(b:text-is('{name}'))").click()
        self.page.wait_for_function(f"__mpk.S.sample === '{name}' && __mpk.S.preview")

    def switch_tab(self, view):
        self.page.locator(f".tab[data-view='{view}']").click()

    # ---------- 01: загрузка ----------
    def test_01_page_loads(self):
        self.assertIn("МПК", self.page.title())
        self.assertEqual(self.page.locator("#statusPill span").text_content(), "готово")
        self.assertEqual(self.page.locator("#sampleList .sitem").count(), 8)
        self.assertIn("соединение активно", self.page.locator("#connChip").text_content())
        self.assertTrue(self.page.locator("#runBtn").is_enabled())
        self.assertTrue(self.page.locator("#stopBtn").is_disabled())

    # ---------- 02: вкладки ----------
    def test_02_tabs(self):
        for view in ("table", "deps", "log", "scope"):
            self.switch_tab(view)
            self.assertTrue(self.page.locator(f"#view-{view}").evaluate("el => el.classList.contains('on')"))
        self.switch_tab("deps")
        self.assertGreater(self.page.locator("#wuChart svg").count(), 0)
        self.switch_tab("scope")

    # ---------- 03: Запустить / Стоп / Демо ----------
    def test_03_run_stop_demo(self):
        self.wait_job_idle()
        self.page.click("#runBtn")
        self.page.wait_for_function("__mpk.S.job && __mpk.S.job.running")
        self.assertTrue(self.page.locator("#runBtn").is_disabled())
        self.assertTrue(self.page.locator("#stopBtn").is_enabled())
        self.wait_job_idle()
        self.wait_records(8)
        self.wait_toast("Обработано 8")
        # Стоп: замедляем обработку in-process, чтобы гарантированно успеть нажать
        orig_metrics = core.metrics_for

        def slow_metrics(*a, **k):
            time.sleep(0.6)
            return orig_metrics(*a, **k)

        with patch.object(core, "metrics_for", slow_metrics):
            self.page.click("#runBtn")
            self.page.wait_for_function("__mpk.S.job && __mpk.S.job.running")
            self.assertTrue(self.page.locator("#stopBtn").is_enabled())
            self.page.click("#stopBtn")
            self.wait_job_idle()
        self.wait_toast("Остановлено")
        # Демо: пересоздание набора и полный прогон
        self.page.click("#demoBtn")
        self.wait_job_idle()
        self.wait_records(8)
        self.wait_toast("Демо-набор пересоздан")

    # ---------- 04: звук и панель ----------
    def test_04_sound_and_rail(self):
        self.page.click("#soundBtn")
        self.assertEqual(self.page.evaluate("localStorage.getItem('mpk.sound')"), "off")
        self.assertIn("тихо", self.page.locator("#soundBtn").text_content())
        self.page.click("#soundBtn")
        self.assertEqual(self.page.evaluate("localStorage.getItem('mpk.sound')"), "on")
        # Кнопка панели видна только на узком экране (<=1000px)
        self.page.set_viewport_size({"width": 900, "height": 700})
        self.page.click("#railToggle")
        self.assertTrue(self.page.locator("#rail").evaluate("el => el.classList.contains('open')"))
        self.page.click("#railToggle")
        self.assertFalse(self.page.locator("#rail").evaluate("el => el.classList.contains('open')"))
        self.page.set_viewport_size({"width": 1280, "height": 720})

    # ---------- 05: параметры сохраняются на сервере (регрессия бага) ----------
    def test_05_params_persist(self):
        self.page.fill("#thrNum", "3.5")
        self.wait_server_params("threshold", 3.5)
        self.set_range("#thrRange", 5)
        self.wait_server_params("threshold", 5.0)
        self.page.click("#modePct")
        self.wait_server_params("mode", "pct")
        self.page.fill("#pctNum", "25")
        self.wait_server_params("percent", 25.0)
        self.page.click("#modeAbs")
        self.wait_server_params("mode", "abs")
        self.page.fill("#rsqNum", "4")
        self.wait_server_params("rsq", 4.0)
        self.page.click("#resetParams")
        self.wait_server_params("threshold", 2.0)
        self.wait_server_params("rsq", 2.0)
        self.wait_server_params("percent", 10.0)
        self.wait_toast("Параметры сброшены")

    # ---------- 06: элементы управления осциллографом ----------
    def test_06_scope_controls(self):
        self.switch_tab("scope")
        self.select_sample("01")
        self.assertIn("01", self.page.locator("#hudSample").text_content())
        self.set_range("#glowRange", 30)
        self.assertEqual(self.page.locator("#glowVal").text_content(), "30%")
        self.set_range("#lwRange", 2.5)
        self.assertEqual(self.page.locator("#lwVal").text_content(), "2.5")
        self.set_range("#linRange", 0.5)
        self.assertEqual(self.page.locator("#linVal").text_content(), "0.50")
        self.page.select_option("#paletteSel", "cyan")
        # Кастомные чекбоксы: реальный input скрыт, кликаем по label
        self.page.locator("label.check:has(#tglU)").click()
        self.assertTrue(self.page.locator("#tglU").is_checked())
        self.page.locator("label.check.sm:has(#tglGrid)").click()
        self.assertFalse(self.page.locator("#tglGrid").is_checked())
        self.page.locator("label.check.sm:has(#tglGrid)").click()
        self.assertTrue(self.page.locator("#tglGrid").is_checked())
        self.page.select_option("#qualitySel", "2000")
        self.page.wait_for_function("__mpk.S.preview && __mpk.S.preview.shown <= 2000")
        self.page.click("#resetView")
        with self.page.expect_download() as dl:
            self.page.click("#pngBtn")
        self.assertEqual(dl.value.suggested_filename, "01_oscillogram.png")
        box = self.page.locator("#scopeCanvas").bounding_box()
        self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        self.page.mouse.wheel(0, -120)
        self.page.mouse.dblclick(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        self.page.select_option("#qualitySel", "4000")
        self.page.select_option("#paletteSel", "amber")

    # ---------- 07: перетаскивание порога + «Записать порог в БД» ----------
    def test_07_threshold_drag_and_apply(self):
        self.page.click("#resetParams")
        self.wait_server_params("threshold", 2.0)
        self.switch_tab("scope")
        self.select_sample("01")
        self.page.wait_for_function("__mpk.S.preview && __mpk.S.preview.metrics")
        y = self.page.evaluate("__mpk.scope.yOf(__mpk.S.preview.thr)")
        box = self.page.locator("#scopeCanvas").bounding_box()
        x = box["x"] + box["width"] * 0.6
        y0 = box["y"] + y
        self.page.mouse.move(x, y0)
        self.page.mouse.down()
        self.page.mouse.move(x, y0 - 40, steps=6)
        self.page.mouse.up()
        deadline = time.time() + 8
        while time.time() < deadline and self.server_state()["params"]["threshold"] <= 2.0:
            time.sleep(0.15)
        self.assertGreater(self.server_state()["params"]["threshold"], 2.0)
        self.page.wait_for_function("__mpk.S.dirty === true", timeout=10000)
        self.assertTrue(self.page.locator("#applyBtn").is_enabled())
        self.page.click("#applyBtn")
        self.page.wait_for_function(
            "__mpk.S.records.find(r => r.sample_name === '01').threshold_I > 2.0", timeout=10000)
        self.wait_toast("записан в БД")
        # Возврат образца к эталонным параметрам
        _post_json(self.base, "/api/recompute",
                   {"sample": "01", "params": {"mode": "abs", "threshold": 2.0, "rsq": 2.0}})
        self.page.click("#resetParams")
        self.wait_server_params("threshold", 2.0)

    # ---------- 08: браузер папок, системный диалог, проводник ----------
    def test_08_folder_browser(self):
        self.page.click("#inputBrowse")
        self.assertTrue(self.page.locator("#fsModal").is_visible())
        self.page.wait_for_function("document.querySelectorAll('#fsList .fsdir').length === 8")
        # Вверх к корню tmp, затем переход по пути и обратно вверх
        self.page.click("#fsUp")
        self.page.wait_for_function(f"document.querySelector('#fsPath').value === {json.dumps(str(self.root))}")
        self.page.fill("#fsPath", str(self.demo_data))
        self.page.click("#fsGo")
        self.page.wait_for_function("document.querySelectorAll('#fsList .fsdir').length === 8")
        self.page.click("#fsUp")
        self.page.wait_for_function(f"document.querySelector('#fsPath').value === {json.dumps(str(self.root))}")
        # Выбор папки demo_data и подтверждение
        self.page.locator("#fsList .fsdir", has_text="demo_data").click()
        self.page.click("#fsChoose")
        self.page.wait_for_function("document.querySelector('#fsModal').hidden")
        self.assertEqual(self.page.input_value("#inputPath"), str(self.demo_data))
        self.wait_toast("Входная папка")
        # Отмена и Esc
        self.page.click("#resultsBrowse")
        self.assertTrue(self.page.locator("#fsModal").is_visible())
        self.page.click("#fsCancel")
        self.assertTrue(self.page.locator("#fsModal").is_hidden())
        self.page.click("#resultsBrowse")
        self.page.keyboard.press("Escape")
        self.assertTrue(self.page.locator("#fsModal").is_hidden())
        # Системный диалог — заглушка in-process
        with patch.object(API, "fs_dialog", lambda self_: {"path": str(self.demo_data)}):
            self.page.click("#inputBrowse")
            self.page.click("#fsNative")
            self.page.wait_for_function("document.querySelector('#fsModal').hidden")
        self.assertEqual(self.page.input_value("#inputPath"), str(self.demo_data))
        # Открыть в проводнике — заглушка os.startfile
        opened = []
        with patch.object(os, "startfile", lambda p: opened.append(p)):
            self.page.click("#revealBtn")
            deadline = time.time() + 5
            while time.time() < deadline and not opened:
                time.sleep(0.1)
        self.assertEqual(len(opened), 1)
        self.assertIn("demo_results", opened[0])

    # ---------- 09: таблица — поиск, фильтры, сортировка, обновление ----------
    def test_09_table_search_filter_sort(self):
        self.switch_tab("table")
        self.page.fill("#searchInput", "01")
        self.assertEqual(self.page.locator("#tableBody tr").count(), 1)
        self.page.fill("#searchInput", "")
        self.assertEqual(self.page.locator("#tableBody tr").count(), 8)
        self.page.click("#filterChips button[data-f='noriso']")
        self.assertEqual(self.page.locator("#tableBody tr").count(), 8)
        self.page.click("#filterChips button[data-f='riso']")
        self.assertEqual(self.page.locator("#tableBody tr").count(), 0)
        self.page.click("#filterChips button[data-f='neg']")
        self.assertEqual(self.page.locator("#tableBody tr").count(), 0)
        self.page.click("#filterChips button[data-f='all']")
        self.page.click("#tableHead th[data-key='energy']")
        self.assertEqual(self.page.locator("#tableBody tr").first.locator("td").nth(1).text_content(), "01")
        self.page.click("#tableHead th[data-key='energy']")
        self.assertEqual(self.page.locator("#tableBody tr").first.locator("td").nth(1).text_content(), "07")
        self.page.click("#tableHead th[data-key='sample_name']")
        self.page.click("#refreshBtn")
        self.wait_toast("База перечитана")

    # ---------- 10: редактирование R_iso двойным кликом ----------
    def test_10_riso_edit(self):
        self.switch_tab("table")
        cell = self.page.locator("#tableBody tr:has(td:text-is('01'))").locator("td").nth(9)
        cell.dblclick()
        inp = self.page.locator("#tableBody input")
        inp.fill("5")
        inp.press("Enter")
        deadline = time.time() + 8
        while time.time() < deadline:
            rec = next(r for r in self.server_state()["records"] if r["sample_name"] == "01")
            if rec["isolation_resistance"] == 5e6:
                break
            time.sleep(0.15)
        self.assertEqual(rec["isolation_resistance"], 5e6)
        self.wait_toast("R_iso 01")
        cell = self.page.locator("#tableBody tr:has(td:text-is('01'))").locator("td").nth(9)
        cell.dblclick()
        inp = self.page.locator("#tableBody input")
        inp.fill("")
        inp.press("Enter")
        deadline = time.time() + 8
        while time.time() < deadline:
            rec = next(r for r in self.server_state()["records"] if r["sample_name"] == "01")
            if rec["isolation_resistance"] is None:
                break
            time.sleep(0.15)
        self.assertIsNone(rec["isolation_resistance"])

    # ---------- 11: массовое удаление, диалог подтверждения, undo ----------
    def test_11_bulk_delete_confirm_undo(self):
        self.switch_tab("table")
        self.page.locator("#tableHead .tcheck").click()
        self.assertTrue(self.page.locator("#bulkBar").is_visible())
        self.assertEqual(self.page.locator("#bulkCount").text_content(), "8 выбрано")
        # Отмена в диалоге — ничего не удалено
        self.page.click("#bulkDelete")
        self.assertTrue(self.page.locator("#confirmModal").is_visible())
        self.page.click("#confirmNo")
        self.assertTrue(self.page.locator("#confirmModal").is_hidden())
        self.wait_records(8)
        # Подтверждение — удаление и отмена через тост
        self.page.click("#bulkDelete")
        self.page.click("#confirmYes")
        self.wait_records(0)
        self.page.locator("#toasts .toast button", has_text="Отменить").last.click()
        self.wait_records(8)
        self.wait_toast("Восстановлено записей: 8")
        # Снятие выделения
        self.page.locator("#tableBody tr").first.locator(".tcheck").click()
        self.assertTrue(self.page.locator("#bulkBar").is_visible())
        self.page.click("#bulkClear")
        self.assertTrue(self.page.locator("#bulkBar").is_hidden())

    # ---------- 12: сохранённые виды ----------
    def test_12_saved_views(self):
        self.switch_tab("table")
        self.page.click("#deleteViewBtn")
        self.wait_toast("Сначала выберите вид")
        self.page.click("#saveViewBtn")
        self.assertTrue(self.page.locator("#viewSavePop").is_visible())
        self.page.fill("#viewNameInput", "Тестовый вид")
        self.page.click("#viewSaveConfirm")
        self.assertTrue(self.page.locator("#viewSavePop").is_hidden())
        self.page.select_option("#viewSel", "Тестовый вид")
        self.wait_toast("Вид применён")
        self.page.click("#deleteViewBtn")
        self.assertTrue(self.page.locator("#confirmModal").is_visible())
        self.page.click("#confirmYes")
        self.assertEqual(self.page.locator("#viewSel option").count(), 1)
        self.wait_toast("Вид удалён")

    # ---------- 13: экспорт CSV / Excel ----------
    def test_13_exports(self):
        self.switch_tab("table")
        with self.page.expect_download() as dl:
            self.page.click("#csvBtn")
        self.assertEqual(dl.value.suggested_filename, "results_table.csv")
        with self.page.expect_download(timeout=30000) as dl:
            self.page.click("#xlsxBtn")
        self.assertEqual(dl.value.suggested_filename, "results_table.xlsx")

    # ---------- 14: drawer образца ----------
    def test_14_drawer(self):
        self.switch_tab("table")
        self.page.locator("#tableBody tr").first.click()
        self.assertTrue(self.page.locator("#drawer").is_visible())
        self.page.click("#dOpen")
        self.assertTrue(self.page.locator("#drawer").is_hidden())
        self.assertTrue(self.page.locator("#view-scope").evaluate("el => el.classList.contains('on')"))
        self.switch_tab("table")
        self.page.locator("#tableBody tr").first.click()
        self.page.click("#dRecalc")
        self.page.wait_for_function("document.querySelector('#drawer').hidden")
        self.wait_toast("пересчитан")
        self.page.locator("#tableBody tr").first.click()
        name = self.page.locator("#drawerTitle").text_content().split()[-1]
        self.page.click("#dDelete")
        self.assertTrue(self.page.locator("#confirmModal").is_visible())
        self.page.click("#confirmYes")
        self.wait_records(7)
        self.page.locator("#toasts .toast button", has_text="Отменить").last.click()
        self.wait_records(8)
        self.page.locator(f"#tableBody tr:has(td:text-is('{name}'))").first.click()
        self.page.click("#drawerClose")
        self.assertTrue(self.page.locator("#drawer").is_hidden())
        self.page.locator("#tableBody tr").first.click()
        self.page.keyboard.press("Escape")
        self.assertTrue(self.page.locator("#drawer").is_hidden())

    # ---------- 15: зависимости — SVG/PNG и клик по столбцу ----------
    def test_15_deps_buttons(self):
        self.switch_tab("deps")
        with self.page.expect_download() as dl:
            self.page.click("[data-svg='wu']")
        self.assertEqual(dl.value.suggested_filename, "energy_vs_voltage.svg")
        with self.page.expect_download(timeout=30000) as dl:
            self.page.click("[data-png='wu']")
        self.assertEqual(dl.value.suggested_filename, "energy_vs_voltage.png")
        self.page.click("[data-svg='wr']")
        self.wait_toast("График пуст")
        self.page.locator("#barsChart rect.pt").first.click()
        self.assertTrue(self.page.locator("#view-scope").evaluate("el => el.classList.contains('on')"))

    # ---------- 16: журнал ----------
    def test_16_log(self):
        self.switch_tab("log")
        self.assertGreater(self.page.locator("#logStream .logline").count(), 0)
        self.page.click("#logFilters button[data-l='ERROR']")
        levels = self.page.locator("#logStream .logline").evaluate_all(
            "els => els.map(e => e.classList.contains('ERROR'))")
        self.assertTrue(all(levels))
        self.page.click("#logFilters button[data-l='all']")
        self.page.click("#logCopy")
        self.wait_toast("Журнал скопирован")
        self.page.click("#logClear")
        self.assertEqual(self.page.locator("#logStream .logline").count(), 0)

    # ---------- 17: горячие клавиши ----------
    def test_17_hotkeys(self):
        self.page.keyboard.press("Control+f")
        self.assertTrue(self.page.locator("#view-table").evaluate("el => el.classList.contains('on')"))
        self.assertTrue(self.page.locator("#searchInput").evaluate("el => el === document.activeElement"))
        self.page.locator("h1").click()
        before = self.page.evaluate("__mpk.S.sample")
        self.page.keyboard.press("ArrowRight")
        self.page.wait_for_function(f"__mpk.S.sample !== '{before}'")
        self.page.keyboard.press("ArrowLeft")
        self.page.wait_for_function(f"__mpk.S.sample === '{before}'")
        self.page.evaluate("__mpk.S.undo = []")
        self.page.keyboard.press("Control+z")
        self.wait_toast("Нечего отменять")

    # ---------- 18: персистентность настроек и последнего образца ----------
    def test_18_persistence_reload(self):
        self.switch_tab("scope")
        self.page.select_option("#paletteSel", "cyan")
        self.set_range("#glowRange", 25)
        self.select_sample("03")
        self.page.reload()
        self.page.wait_for_function("window.__mpk && __mpk.S.records.length === 8", timeout=30000)
        self.assertEqual(self.page.input_value("#paletteSel"), "cyan")
        self.assertEqual(self.page.input_value("#glowRange"), "25")
        self.page.wait_for_function("__mpk.S.sample === '03'")
        self.assertIn("03", self.page.locator("#hudSample").text_content())
        self.page.select_option("#paletteSel", "amber")
        self.set_range("#glowRange", 60)

    # ---------- 19: отсутствие JS-ошибок за весь прогон ----------
    def test_19_no_page_errors(self):
        self.assertEqual(self.page_errors, [])


if __name__ == "__main__":
    unittest.main()