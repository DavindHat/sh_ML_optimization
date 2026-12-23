# -*- coding: utf-8 -*-
"""Тесты self_healing_analyzer: триггер, метрики, интегрирование."""
import unittest

import numpy as np

from self_healing_analyzer import SelfHealingAnalyzer, safe_trapezoid
from tests.helpers import make_pulse


class TestSafeTrapezoid(unittest.TestCase):
    def test_matches_numpy_on_nonuniform_grid(self):
        x = np.array([0.0, 1.0, 1.5, 4.0])
        y = x ** 2
        self.assertAlmostEqual(safe_trapezoid(y, x), float(np.trapezoid(y, x)))

    def test_constant(self):
        x = np.linspace(0, 2, 11)
        self.assertAlmostEqual(safe_trapezoid(np.full(11, 3.0), x), 6.0)


class TestFindTshInterval(unittest.TestCase):
    def setUp(self):
        self.analyzer = SelfHealingAnalyzer(current_threshold=2.0, rsq=2.0)

    def test_rectangular_pulse(self):
        t, u, i = make_pulse()  # ток выше порога на индексах 10..19
        t0, t1 = self.analyzer.find_tsh_interval(t, i)
        # Триггер — последний отсчёт ниже порога перед фронтом (индекс 9),
        # конец — последний отсчёт выше порога (индекс 19).
        self.assertAlmostEqual(t0, 9e-6)
        self.assertAlmostEqual(t1, 19e-6)

    def test_no_falling_edge_ends_at_last_sample(self):
        t = np.arange(10) * 1e-6
        i = np.zeros(10)
        i[3:] = 5.0
        t0, t1 = self.analyzer.find_tsh_interval(t, i)
        self.assertAlmostEqual(t0, 2e-6)
        self.assertAlmostEqual(t1, t[-1])

    def test_never_above_threshold_raises(self):
        t, u, i = make_pulse(i0=1.0)
        with self.assertRaises(ValueError):
            self.analyzer.find_tsh_interval(t, i)

    def test_threshold_is_strict(self):
        t, u, i = make_pulse(i0=2.0)  # ровно порог — не считается превышением
        with self.assertRaises(ValueError):
            self.analyzer.find_tsh_interval(t, i)

    def test_threshold_override(self):
        t, u, i = make_pulse(i0=1.0)
        t0, t1 = self.analyzer.find_tsh_interval(t, i, threshold=0.5)
        self.assertAlmostEqual(t0, 9e-6)
        self.assertAlmostEqual(t1, 19e-6)

    def test_first_pulse_used(self):
        t = np.arange(40) * 1e-6
        i = np.zeros(40)
        i[10:15] = 5.0
        i[20:26] = 7.0
        t0, t1 = self.analyzer.find_tsh_interval(t, i)
        self.assertAlmostEqual(t0, 9e-6)
        self.assertAlmostEqual(t1, 14e-6)


class TestCalculateMetrics(unittest.TestCase):
    def test_rectangular_pulse_analytic(self):
        # Интервал захватывает индекс 9 (ток 0) и 10..19 (ток 5):
        # трапеции дают «пол-отсчёта» на фронте → эффективная длительность 9.5*dt.
        t, u, i = make_pulse(dt=1e-6, k=10, m=19, i0=5.0, u0=100.0)
        a = SelfHealingAnalyzer(current_threshold=2.0, rsq=2.0)
        m = a.calculate_metrics(t, u, i)
        self.assertAlmostEqual(m["I_max"], 5.0)
        self.assertAlmostEqual(m["U_breakdown"], 100.0)
        self.assertAlmostEqual(m["t_sh"], 10e-6)
        self.assertAlmostEqual(m["t_start"], 0.0)
        self.assertAlmostEqual(m["t_end"], m["t_sh"])
        self.assertAlmostEqual(m["action_integral"], 25.0 * 9.5e-6)
        self.assertAlmostEqual(m["energy"], 500.0 * 9.5e-6 - 8.0 * 25.0 * 9.5e-6)

    def test_energy_formula_with_rsq(self):
        t, u, i = make_pulse()
        m1 = SelfHealingAnalyzer(2.0, rsq=1.0).calculate_metrics(t, u, i)
        m2 = SelfHealingAnalyzer(2.0, rsq=3.0).calculate_metrics(t, u, i)
        self.assertAlmostEqual(m1["energy"] - m2["energy"],
                               4.0 * 2.0 * m1["action_integral"])

    def test_voltage_max_inside_interval_only(self):
        t, u, i = make_pulse()
        u[0] = 999.0  # вне интервала СВ — не должно попасть в U_breakdown
        m = SelfHealingAnalyzer(2.0, 2.0).calculate_metrics(t, u, i)
        self.assertAlmostEqual(m["U_breakdown"], 100.0)

    def test_minimal_two_point_interval(self):
        t = np.array([0.0, 1e-6])
        i = np.array([0.0, 5.0])
        u = np.array([1.0, 1.0])
        m = SelfHealingAnalyzer(2.0, 2.0).calculate_metrics(t, u, i)
        self.assertAlmostEqual(m["t_sh"], 1e-6)
        self.assertAlmostEqual(m["I_max"], 5.0)


if __name__ == "__main__":
    unittest.main()