# -*- coding: utf-8 -*-
"""Тесты DatabaseManager (ядро) и LabDB (GUI-надстройка)."""
import csv
import sqlite3
import tempfile
import unittest
from pathlib import Path

from self_healing_analyzer import DatabaseManager
from gui import core


def sample_row(name="01", **over):
    row = dict(sample_name=name, path_I="i.csv", path_U="u.csv",
               I_max=5.0, U_breakdown=100.0, t_sh=1e-5,
               action_integral=2.375e-4, energy=2.85e-3,
               Rsq=2.0, threshold_I=2.0, isolation_resistance=None)
    row.update(over)
    return row


class TestDatabaseManager(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.db = DatabaseManager(str(self.root / "t.db"))

    def test_insert_and_get(self):
        self.db.insert_experiment(sample_row())
        rows = self.db.get_all_experiments()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["sample_name"], "01")
        self.assertAlmostEqual(rows[0]["energy"], 2.85e-3)

    def test_duplicate_sample_replaced(self):
        self.db.insert_experiment(sample_row())
        self.db.insert_experiment(sample_row(energy=9.9e-3))
        rows = self.db.get_all_experiments()
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["energy"], 9.9e-3)

    def test_get_all_sorted_by_name(self):
        for name in ("10", "2", "1"):
            self.db.insert_experiment(sample_row(name))
        self.assertEqual([r["sample_name"] for r in self.db.get_all_experiments()],
                         ["1", "10", "2"])  # сортировка TEXT, не числовая

    def test_export_csv_unit_scaling(self):
        self.db.insert_experiment(sample_row())
        out = self.root / "r.csv"
        self.db.export_to_csv(str(out))
        with open(out, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertAlmostEqual(float(r["t_sh"]), 10.0)            # с → мкс
        self.assertAlmostEqual(float(r["action_integral"]), 237.5)  # ×1e6
        self.assertAlmostEqual(float(r["energy"]), 2.85)          # Дж → мДж
        self.assertAlmostEqual(float(r["I_max"]), 5.0)
        self.assertEqual(r["isolation_resistance"], "")           # None → пусто

    def test_export_excel_values(self):
        import openpyxl
        self.db.insert_experiment(sample_row(isolation_resistance=1e6))
        out = self.root / "r.xlsx"
        self.db.export_to_excel(str(out))
        wb = openpyxl.load_workbook(out)
        ws = wb.active
        self.assertEqual(ws.cell(row=1, column=1).value, "№ образца")
        self.assertEqual(ws.cell(row=2, column=1).value, "01")
        self.assertAlmostEqual(ws.cell(row=2, column=4).value, 10.0)   # t_sh, мкс
        self.assertAlmostEqual(ws.cell(row=2, column=6).value, 2.85)   # W, мДж
        self.assertAlmostEqual(ws.cell(row=2, column=9).value, 1e6)    # R_iso
        wb.close()

    def test_export_empty_db_creates_no_file(self):
        csv_path = self.root / "empty.csv"
        xlsx_path = self.root / "empty.xlsx"
        self.db.export_to_csv(str(csv_path))
        self.db.export_to_excel(str(xlsx_path))
        self.assertFalse(csv_path.exists())
        self.assertFalse(xlsx_path.exists())


@unittest.skipIf(core.BACKEND_ERROR is not None, "ядро не импортируется")
class TestLabDB(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.db = core.LabDB(str(self.root / "lab.db"))

    def test_insert_full_and_count(self):
        self.db.insert_full(sample_row())
        self.db.insert_full(sample_row("02"))
        self.assertEqual(self.db.count(), 2)

    def test_insert_full_with_timestamp(self):
        self.db.insert_full(sample_row(timestamp="2026-01-01 00:00:00"))
        row = self.db.get_all_experiments()[0]
        self.assertEqual(row["timestamp"], "2026-01-01 00:00:00")

    def test_update_riso(self):
        self.db.insert_full(sample_row())
        self.db.update_riso("01", 5e6)
        self.assertAlmostEqual(self.db.get_all_experiments()[0]["isolation_resistance"], 5e6)
        self.db.update_riso("01", None)
        self.assertIsNone(self.db.get_all_experiments()[0]["isolation_resistance"])

    def test_delete_returns_rows_and_undo_restores(self):
        self.db.insert_full(sample_row())
        self.db.insert_full(sample_row("02"))
        removed = self.db.delete_samples(["01"])
        self.assertEqual(len(removed), 1)
        self.assertEqual(removed[0]["sample_name"], "01")
        self.assertEqual(self.db.count(), 1)
        self.db.insert_full(removed[0])
        self.assertEqual(self.db.count(), 2)

    def test_delete_empty_list(self):
        self.assertEqual(self.db.delete_samples([]), [])

    def test_scan_path_stored(self):
        self.db.insert_full(sample_row(scan_path="scan.csv"))
        self.assertEqual(self.db.get_all_experiments()[0]["scan_path"], "scan.csv")


if __name__ == "__main__":
    unittest.main()