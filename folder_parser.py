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
    │   └── ...
    └── ...
"""

import re
import logging
from pathlib import Path
from typing import List, Dict

logger = logging.getLogger(__name__)


def _natural_sort_key(name: str):
    """Ключ для естественной сортировки: '02' < '10' (численно)."""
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
    Каждый эксперимент — это подпапка с файлами C1 и C2 (только CSV).
    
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
                'scan_path': None,
                'isolation_resistance': None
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
    
    subdirs = sorted(
        [d for d in root.iterdir() if d.is_dir()],
        key=lambda p: _natural_sort_key(p.name)
    )
    
    for folder in subdirs:
        # Ищем только CSV файлы с C1 и C2 в имени
        c1_files = sorted(
            [f for f in folder.glob('*C1*.csv')],
            key=lambda p: p.name
        )
        c2_files = sorted(
            [f for f in folder.glob('*C2*.csv')],
            key=lambda p: p.name
        )
        
        if not c1_files:
            logger.warning(f"Папка {folder.name}: отсутствует C1 CSV — пропуск")
            skipped_folders.append((folder.name, "отсутствует C1 CSV"))
            continue
        
        if not c2_files:
            logger.warning(f"Папка {folder.name}: отсутствует C2 CSV — пропуск")
            skipped_folders.append((folder.name, "отсутствует C2 CSV"))
            continue
        
        if len(c1_files) > 1:
            logger.warning(f"Папка {folder.name}: найдено {len(c1_files)} файлов C1, "
                          f"используется первый: {c1_files[0].name}")
        if len(c2_files) > 1:
            logger.warning(f"Папка {folder.name}: найдено {len(c2_files)} файлов C2, "
                          f"используется первый: {c2_files[0].name}")
        
        c1_path = c1_files[0]
        c2_path = c2_files[0]
        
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
    
    if skipped_folders:
        logger.info(f"Пропущено папок: {len(skipped_folders)}")
        for name, reason in skipped_folders:
            logger.info(f"  - {name}: {reason}")
    
    logger.info(f"Найдено экспериментов: {len(experiments)}")
    
    return experiments