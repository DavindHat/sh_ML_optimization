#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Модуль парсинга структуры папок с экспериментами.

Ожидаемая структура:
    data_root/
    ├── 01/
    │   ├── usr_wf_C1_data.csv   (напряжение)
    │   └── usr_wf_C2_data.csv   (ток)
    ├── 02/
    │   ├── usr_wf_C1_data.csv
    │   └── usr_wf_C2_data.csv
    └── ...
"""

import os
import re
import logging
from pathlib import Path
from typing import List, Dict, Optional

logger = logging.getLogger(__name__)


def _natural_sort_key(name: str):
    """
    Ключ для естественной сортировки: '02' < '10' (численно),
    а не '02' > '10' (лексикографически).
    """
    parts = re.split(r'(\d+)', name)
    result = []
    for part in parts:
        if part.isdigit():
            result.append((0, int(part)))
        else:
            result.append((1, part.lower()))
    return result


def scan_experiments(data_root: str) -> List[Dict]:
    """
    Сканирует корневую папку data_root и находит все эксперименты.
    
    Каждый эксперимент — это подпапка, содержащая файлы C1 и C2.
    Имена файлов ожидаются в формате: usr_wf_C1_data.csv, usr_wf_C2_data.csv
    
    Args:
        data_root: путь к корневой папке с экспериментами
        
    Returns:
        Список словарей с информацией об экспериментах:
        [
            {
                'sample_name': '01',
                'folder_path': 'data_root/01',
                'C1_path': 'data_root/01/usr_wf_C1_data.csv',
                'C2_path': 'data_root/01/usr_wf_C2_data.csv',
                'scan_path': None,  # зарезервировано на будущее
                'isolation_resistance': None  # зарезервировано на будущее
            },
            ...
        ]
    """
    root = Path(data_root)
    
    if not root.exists():
        raise FileNotFoundError(f"Корневая папка не существует: {data_root}")
    
    if not root.is_dir():
        raise NotADirectoryError(f"Путь не является папкой: {data_root}")
    
    experiments = []
    skipped_folders = []
    
    # Перебираем все подпапки в корневой директории
    subdirs = sorted(
        [d for d in root.iterdir() if d.is_dir()],
        key=lambda p: _natural_sort_key(p.name)
    )
    
    for folder in subdirs:
        # Ищем файлы C1 и C2 в папке
        c1_files = list(folder.glob('*C1*'))
        c2_files = list(folder.glob('*C2*'))
        
        # Фильтруем только CSV файлы
        c1_csv = [f for f in c1_files if f.suffix.lower() == '.csv']
        c2_csv = [f for f in c2_files if f.suffix.lower() == '.csv']
        
        # Проверки
        if len(c1_csv) == 0 and len(c2_csv) == 0:
            logger.debug(f"Папка {folder.name}: нет CSV-файлов с осциллограммами, пропуск")
            skipped_folders.append((folder.name, "нет CSV-файлов"))
            continue
        
        if len(c1_csv) == 0:
            logger.warning(f"Папка {folder.name}: найден C2, но отсутствует C1 — пропуск")
            skipped_folders.append((folder.name, "отсутствует C1"))
            continue
        
        if len(c2_csv) == 0:
            logger.warning(f"Папка {folder.name}: найден C1, но отсутствует C2 — пропуск")
            skipped_folders.append((folder.name, "отсутствует C2"))
            continue
        
        if len(c1_csv) > 1:
            logger.warning(f"Папка {folder.name}: найдено несколько C1 файлов ({len(c1_csv)}), "
                          f"используется первый: {c1_csv[0].name}")
        if len(c2_csv) > 1:
            logger.warning(f"Папка {folder.name}: найдено несколько C2 файлов ({len(c2_csv)}), "
                          f"используется первый: {c2_csv[0].name}")
        
        # Берём первый подходящий файл
        c1_path = c1_csv[0]
        c2_path = c2_csv[0]
        
        experiment = {
            'sample_name': folder.name,
            'folder_path': str(folder),
            'C1_path': str(c1_path),
            'C2_path': str(c2_path),
            'scan_path': None,
            'isolation_resistance': None
        }
        
        experiments.append(experiment)
        logger.debug(f"Папка {folder.name}: C1={c1_path.name}, C2={c2_path.name}")
    
    # Логируем итоги
    if skipped_folders:
        logger.info(f"Пропущено папок: {len(skipped_folders)}")
        for name, reason in skipped_folders:
            logger.info(f"  - {name}: {reason}")
    
    logger.info(f"Найдено экспериментов: {len(experiments)}")
    
    return experiments


def find_scan_files(folder_path: str) -> Optional[str]:
    """
    Ищет файл скана в папке эксперимента (на будущее).
    Поддерживаемые форматы: .png, .jpg, .jpeg, .bmp, .tiff
    """
    folder = Path(folder_path)
    image_extensions = {'.png', '.jpg', '.jpeg', '.bmp', '.tiff'}
    
    for f in folder.iterdir():
        if f.suffix.lower() in image_extensions:
            return str(f)
    
    return None


def find_isolation_data(folder_path: str) -> Optional[float]:
    """
    Ищет данные по конечному сопротивлению изоляции (на будущее).
    Пока заглушка — возвращает None.
    """
    # TODO: реализовать парсинг файла с данными по изоляции
    return None