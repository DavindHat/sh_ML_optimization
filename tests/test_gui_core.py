# -*- coding: utf-8 -*-
"""Тесты gui.core: мост к ядру, децимация, состояние, превью, демо-набор."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from gui import core
from tests.helpers import make_pulse, make_experiment_folder, write_csv


class TestResolveThreshold(unittest.TestCase):
    def test_abs_mode(self):
        self.assertEqual(core.resolve_threshold("abs", 3.5, 10.0, np.array([100.0])), 3.5)

    def test_pct_mode(self):
        i = np.array([-8.0, 2.0, 4.0])
        self.assertAlmostEqual(core.resolve_threshold("pct", 2.0, 25.0, i), 2.0)

    def test_pct_empty_current(self):
        self.assertEqual(core.resolve_threshold("pct", 2.0, 25.0, np.array([])), 0.0)


class TestCumtrapz(unittest.TestCase):
    def test_integral_of_identity(self):
        x = np.linspace(0, 2, 101)
        got = core.cumtrapz(x, x)
        self.assertEqual(len(got), len(x))
        self.assertEqual(got[0], 0.0)
        np.testing.assert_allclose(got, x ** 2 / 2, atol=1e-4)

    def test_constant(self):
        x = np.linspace(0, 1, 51)
        np.testing.assert_allclose(core.cumtrapz(np.full(51, 2.0), x), 2 * x, atol=1e-12)


class TestDecimate(unittest.TestCase):
    def test_short_series_unchanged(self):
        x = np.arange(10, dtype=float)
        ys = [x * 2]
        dx, dy, n = core.decimate(x, ys, 100)
        self.assertEqual(n, 10)
        np.testing.assert_array_equal(dx, x)
        np.testing.assert_array_equal(dy[0], ys[0])

    def test_peaks_preserved(self):
        x = np.arange(1000, dtype=float)
        sig = np.zeros(1000)
        sig[500] = 100.0
        sig[200] = -50.0
        dx, dy, n = core.decimate(x, [sig], 100)
        self.assertEqual(n, 1000)
        self.assertLessEqual(len(dx), 100)
        self.assertIn(100.0, dy[0])
        self.assertIn(-50.0, dy[0])
        self.assertTrue(np.all(np.diff(dx) > 0))  # порядок сохранён

    def test_all_series_decimated_together(self):
        x = np.arange(500, dtype=float)
        dx, dy, _ = core.decimate(x, [x, x * 2], 50)
        self.assertEqual(len(dx), len(dy[0]), len(dy[1]))
        np.testing.assert_allclose(dy[1], dy[0] * 2)


class TestArr(unittest.TestCase):
    def test_sanitizes_and_rounds(self):
        got = core.arr(np.array([np.nan, np.inf, -np.inf, 1.23456789]), nd=3)
        self.assertEqual(got, [0.0, 0.0, 0.0, 1.235])


class TestState(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.state_file = Path(self._tmp.name) / "gui_state.json"
        self._patch = patch.object(core, "STATE_FILE", self.state_file)
        self._patch.start()
        self.addCleanup(self._patch.stop)

    def test_defaults_when_no_file(self):
        self.assertEqual(core.load_state(), core.DEFAULT_STATE)

    def test_save_load_roundtrip(self):
        st = core.load_state()
        st["params"]["rsq"] = 7.5
        st["input_dir"] = "some/dir"
        core.save_state(st)
        self.assertEqual(core.load_state(), st)

    def test_corrupted_file_falls_back_to_defaults(self):
        self.state_file.write_text("{broken json", encoding="utf-8")
        self.assertEqual(core.load_state(), core.DEFAULT_STATE)

    def test_partial_file_merged_with_defaults(self):
        # Регрессия: частичный params не должен затирать остальные defaults.
        self.state_file.write_text(json.dumps({"params": {"rsq": 5.0}, "unknown": 1}),
                                   encoding="utf-8")
        st = core.load_state()
        self.assertEqual(st["params"]["rsq"], 5.0)
        self.assertEqual(st["params"]["threshold"], 2.0)
        self.assertEqual(st["params"]["mode"], "abs")
        self.assertEqual(st["options"], core.DEFAULT_STATE["options"])
        self.assertNotIn("unknown", st)


@unittest.skipIf(core.BACKEND_ERROR is not None, "ядро не импортируется")
class TestWaveformsAndPreview(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.t, self.u, self.i = make_pulse()
        self.folder = make_experiment_folder(self.root, "01", self.t, self.u, self.i)
        self.row = {"sample_name": "01",
                    "path_U": str(self.folder / "usr_wf_C1_data.csv"),
                    "path_I": str(self.folder / "usr_wf_C2_data.csv")}

    def test_waveforms_returns_t_i_u(self):
        t, i, u = core.waveforms(self.row)
        np.testing.assert_allclose(t, self.t)
        np.testing.assert_allclose(i, self.i)
        np.testing.assert_allclose(u, self.u)

    def test_waveforms_truncates_to_min_length(self):
        write_csv(self.folder / "usr_wf_C2_data.csv", self.t[:30], self.i[:30])
        t, i, u = core.waveforms(self.row)
        self.assertEqual(len(t), 30)
        self.assertEqual(len(i), 30)
        self.assertEqual(len(u), 30)

    def test_preview_metrics_match_core(self):
        pv = core.preview(self.row, "abs", 2.0, 10.0, 2.0)
        self.assertIsNone(pv["error"])
        m = core.metrics_for(self.t, self.u, self.i, 2.0, 2.0)
        for k, v in m.items():
            self.assertAlmostEqual(pv["metrics"][k], v)
        self.assertEqual(len(pv["t"]), len(pv["i"]), len(pv["u"]))
        self.assertEqual(pv["total"], len(self.t))
        self.assertIsNotNone(pv["ledger"])
        self.assertEqual(pv["interval"][0], 0.0)
        self.assertAlmostEqual(pv["interval"][1], m["t_sh"] * 1e6)
        # Энергетический баланс: последняя точка W = p − loss.
        np.testing.assert_allclose(pv["ledger"]["w"][-1],
                                   pv["ledger"]["p"][-1] - pv["ledger"]["loss"][-1],
                                   atol=1e-3)

    def test_preview_pct_mode(self):
        pv = core.preview(self.row, "pct", 2.0, 50.0, 2.0)
        self.assertAlmostEqual(pv["thr"], 2.5)  # 50% от I_max=5
        self.assertIsNotNone(pv["metrics"])

    def test_preview_unreachable_threshold_reports_error(self):
        pv = core.preview(self.row, "abs", 100.0, 10.0, 2.0)
        self.assertIsNotNone(pv["error"])
        self.assertIsNone(pv["metrics"])
        self.assertIsNone(pv["ledger"])
        self.assertGreater(len(pv["t"]), 0)  # осциллограмма всё равно отдаётся

    def test_build_row_fields(self):
        m = core.metrics_for(self.t, self.u, self.i, 2.0, 2.0)
        row = core.build_row("01", "i.csv", "u.csv", m, 2.0, 2.0, riso=1e6)
        self.assertEqual(row["sample_name"], "01")
        self.assertEqual(row["threshold_I"], 2.0)
        self.assertEqual(row["isolation_resistance"], 1e6)
        self.assertAlmostEqual(row["energy"], m["energy"])


@unittest.skipIf(core.BACKEND_ERROR is not None, "ядро не импортируется")
class TestGenerateDemo(unittest.TestCase):
    def test_demo_dataset_processes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "demo"
            core.generate_demo(root)
            exps = core.scan_experiments(str(root))
            self.assertEqual(len(exps), len(core.DEMO_SPECS))
            self.assertEqual([e["sample_name"] for e in exps],
                             [s[0] for s in core.DEMO_SPECS])
            for e in exps:
                t, i, u = core.waveforms({"sample_name": e["sample_name"],
                                          "path_U": e["C1_path"], "path_I": e["C2_path"]})
                # Все каналы, включая склеенный файл образца 07, — полной длины.
                self.assertEqual(len(t), 6000)
                self.assertEqual(len(i), 6000)
                self.assertEqual(len(u), 6000)
                m = core.metrics_for(t, u, i, 2.0, 2.0)
                self.assertGreater(m["I_max"], 2.0)
                self.assertGreater(m["t_sh"], 0.0)

    def test_demo_idempotent_without_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "demo"
            core.generate_demo(root)
            marker = root / "01" / "usr_wf_C1_data.csv"
            before = marker.read_bytes()
            core.generate_demo(root)
            self.assertEqual(marker.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()