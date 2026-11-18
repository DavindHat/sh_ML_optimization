#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Парсер CSV-файлов осциллографа.
Поддерживает "склеенный" формат: time1,value1time2,value2...
"""

import re
import logging
import numpy as np
from typing import Tuple

logger = logging.getLogger(__name__)


class CsvParser:
    """Парсер CSV-файлов осциллографа."""
    
    @staticmethod
    def parse(filepath: str) -> Tuple[np.ndarray, np.ndarray]:
        """
        Парсит CSV-файл с осциллограммой.
        Извлекает числа в научной нотации, сортирует по времени.
        
        Args:
            filepath: путь к CSV-файлу
            
        Returns:
            (time_array, values_array) — отсортированные по времени
        """
        with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
        
        # Regex для извлечения чисел в научной нотации
        pattern = r'[+-]?\d+\.\d+E[+-]\d+'
        matches = re.findall(pattern, content)
        
        if len(matches) == 0:
            raise ValueError(f"Не найдено числовых данных в файле {filepath}")
        
        if len(matches) % 2 != 0:
            logger.warning(f"Нечётное количество значений в {filepath}, последний элемент пропущен")
            matches = matches[:-1]
        
        # Преобразуем в numpy массивы
        data = np.array([float(m) for m in matches])
        
        # Разделяем на время и значения
        time = data[0::2]
        values = data[1::2]
        
        # Сортируем по времени
        sort_idx = np.argsort(time)
        time = time[sort_idx]
        values = values[sort_idx]
        
        return time, values