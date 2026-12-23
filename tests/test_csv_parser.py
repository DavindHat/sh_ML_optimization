# -*- coding: utf-8 -*-
"""Тесты csv_parser.CsvParser."""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from csv_parser import CsvParser
from tests.helpers import write_csv


class TestCsvParser(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _parse_text(self, text):
        p = self.root / "wf.csv"
        p.write_text(text, encoding="utf-8")
        return CsvParser.parse(str(p))

    def test_standard_csv_with_header(self):
        t = np.array([0.0, 1e-6, 2e-6])
        v = np.array([10.0, 20.0, 30.0])
        p = self.root / "wf.csv"
        write_csv(p, t, v)
        tp, vp = CsvParser.parse(str(p))
        np.testing.assert_allclose(tp, t)
        np.testing.assert_allclose(vp, v)

    def test_sorts_by_time(self):
        t = np.array([2e-6, 0.0, 1e-6])
        v = np.array([30.0, 10.0, 20.0])
        p = self.root / "wf.csv"
        write_csv(p, t, v, header=False)
        tp, vp = CsvParser.parse(str(p))
        np.testing.assert_allclose(tp, [0.0, 1e-6, 2e-6])
        np.testing.assert_allclose(vp, [10.0, 20.0, 30.0])

    def test_glued_format(self):
        # Отрицательные времена: знак '-' отделяет пары, склейка однозначна.
        t = np.array([-3e-6, -2e-6, -1e-6])
        v = np.array([1.0, 2.0, 3.0])
        p = self.root / "wf.csv"
        write_csv(p, t, v, glued=True)
        tp, vp = CsvParser.parse(str(p))
        np.testing.assert_allclose(tp, t)
        np.testing.assert_allclose(vp, v)

    def test_glued_positive_time_after_positive_value(self):
        # Регрессия: экспонента значения не должна поглощать первую цифру
        # следующего положительного времени ("3.4E+02" + "1.0E-06").
        t = np.array([-1e-6, 1e-6, 2e-6])
        v = np.array([340.0, 350.0, 360.0])
        p = self.root / "wf.csv"
        write_csv(p, t, v, glued=True)
        tp, vp = CsvParser.parse(str(p))
        np.testing.assert_allclose(tp, t)
        np.testing.assert_allclose(vp, v)

    def test_odd_count_drops_last(self):
        text = "1.0E-06,2.0E+00 3.0E-06,4.0E+00 5.0E-06"
        with self.assertLogs("csv_parser", level="WARNING"):
            tp, vp = self._parse_text(text)
        np.testing.assert_allclose(tp, [1e-6, 3e-6])
        np.testing.assert_allclose(vp, [2.0, 4.0])

    def test_no_numeric_data_raises(self):
        with self.assertRaises(ValueError):
            self._parse_text("TIME,CH1\nno numbers here\n")

    def test_plain_decimals_not_supported(self):
        # Парсер понимает только научную нотацию с заглавной E.
        with self.assertRaises(ValueError):
            self._parse_text("0.0,1.0\n0.001,2.0\n")

    def test_returns_numpy_arrays(self):
        tp, vp = self._parse_text("1.0E-06,2.0E+00\n")
        self.assertIsInstance(tp, np.ndarray)
        self.assertIsInstance(vp, np.ndarray)
        self.assertEqual(tp.shape, vp.shape)


if __name__ == "__main__":
    unittest.main()