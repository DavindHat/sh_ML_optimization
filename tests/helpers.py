# -*- coding: utf-8 -*-
"""Общие фикстуры: синтетическая осциллограмма и запись CSV в форматах парсера."""
import numpy as np


def make_pulse(dt=1e-6, n=40, k=10, m=19, i0=5.0, u0=100.0):
    """Прямоугольный импульс тока i0 на индексах k..m, постоянное напряжение u0.

    Возвращает (time, voltage, current).
    """
    t = np.arange(n) * dt
    i = np.zeros(n)
    i[k:m + 1] = i0
    u = np.full(n, u0)
    return t, u, i


def write_csv(path, t, v, glued=False, header=True):
    """Записывает CSV в научной нотации (формат, который понимает CsvParser).

    glued=True — «склеенный» формат без разделителей между парами.
    """
    lines = [f"{a:.6E},{b:.6E}" for a, b in zip(t, v)]
    if glued:
        text = "".join(lines)
    else:
        text = ("TIME,CH1\n" if header else "") + "\n".join(lines)
    path.write_text(text, encoding="utf-8")


def make_experiment_folder(root, name, t, u, i, glued=False):
    """Создаёт папку образца с файлами usr_wf_C1_data.csv / usr_wf_C2_data.csv."""
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    write_csv(folder / "usr_wf_C1_data.csv", t, u, glued=glued)
    write_csv(folder / "usr_wf_C2_data.csv", t, i, glued=glued)
    return folder