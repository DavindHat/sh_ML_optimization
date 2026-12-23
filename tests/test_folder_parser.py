# -*- coding: utf-8 -*-
"""Тесты folder_parser.scan_experiments."""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from folder_parser import scan_experiments, _natural_sort_key
from tests.helpers import make_pulse, make_experiment_folder


class TestNaturalSortKey(unittest.TestCase):
    def test_numeric_order(self):
        names = ["10", "2", "1", "02"]
        # "02" и "2" дают одинаковый ключ — стабильная сортировка сохраняет их порядок.
        self.assertEqual(sorted(names, key=_natural_sort_key), ["1", "2", "02", "10"])

    def test_mixed_names(self):
        names = ["sample10", "sample2", "sample1"]
        self.assertEqual(sorted(names, key=_natural_sort_key),
                         ["sample1", "sample2", "sample10"])


class TestScanExperiments(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.t, self.u, self.i = make_pulse()

    def test_finds_experiments_in_natural_order(self):
        for name in ("10", "2", "1"):
            make_experiment_folder(self.root, name, self.t, self.u, self.i)
        exps = scan_experiments(str(self.root))
        self.assertEqual([e["sample_name"] for e in exps], ["1", "2", "10"])

    def test_experiment_fields(self):
        folder = make_experiment_folder(self.root, "01", self.t, self.u, self.i)
        exps = scan_experiments(str(self.root))
        self.assertEqual(len(exps), 1)
        e = exps[0]
        self.assertEqual(e["sample_name"], "01")
        self.assertEqual(e["folder_path"], str(folder))
        self.assertEqual(e["C1_path"], str(folder / "usr_wf_C1_data.csv"))
        self.assertEqual(e["C2_path"], str(folder / "usr_wf_C2_data.csv"))
        self.assertIsNone(e["scan_path"])
        self.assertIsNone(e["isolation_resistance"])

    def test_folder_without_c1_skipped(self):
        f = self.root / "01"
        f.mkdir()
        (f / "usr_wf_C2_data.csv").write_text("1.0E-06,2.0E+00\n", encoding="utf-8")
        self.assertEqual(scan_experiments(str(self.root)), [])

    def test_folder_without_c2_skipped(self):
        f = self.root / "01"
        f.mkdir()
        (f / "usr_wf_C1_data.csv").write_text("1.0E-06,2.0E+00\n", encoding="utf-8")
        self.assertEqual(scan_experiments(str(self.root)), [])

    def test_multiple_c1_uses_first_alphabetically(self):
        folder = make_experiment_folder(self.root, "01", self.t, self.u, self.i)
        (folder / "aaa_C1_extra.csv").write_text("1.0E-06,9.0E+00\n", encoding="utf-8")
        e = scan_experiments(str(self.root))[0]
        self.assertEqual(e["C1_path"], str(folder / "aaa_C1_extra.csv"))

    def test_root_files_and_non_csv_ignored(self):
        make_experiment_folder(self.root, "01", self.t, self.u, self.i)
        (self.root / "usr_wf_C1_data.csv").write_text("1.0E-06,2.0E+00\n", encoding="utf-8")
        (self.root / "01" / "notes_C1.txt").write_text("text", encoding="utf-8")
        exps = scan_experiments(str(self.root))
        self.assertEqual(len(exps), 1)

    def test_missing_root_raises(self):
        with self.assertRaises(FileNotFoundError):
            scan_experiments(str(self.root / "nope"))

    def test_file_as_root_raises(self):
        p = self.root / "file.txt"
        p.write_text("x", encoding="utf-8")
        with self.assertRaises(NotADirectoryError):
            scan_experiments(str(p))

    def test_empty_root_returns_empty(self):
        self.assertEqual(scan_experiments(str(self.root)), [])


if __name__ == "__main__":
    unittest.main()