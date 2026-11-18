#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Парсер CSV-файлов осциллографа.

Поддерживает два формата:
1. Обычный CSV: "time,value\nt1,v1\nt2,v2..." (с заголовком или без)
2. "Склеенный" формат осциллографа: "t1,v1t2,v2t3,v3..." (без переносов)
"""

import re
import logging
import numpy as np
from typing import Tuple, List

logger = logging.getLogger(__name__)


class CsvParser:
    """Парсер CSV-файлов осциллографа."""
    
    @staticmethod
    def _try_parse_normal_csv(content: str) -> Tuple[np.ndarray, np.ndarray]:
        """
        Пытается распарсить файл как обычный CSV.
        Возвращает (time, values) или (None, None) если не получилось.
        """
        lines = content.strip().splitlines()
        if not lines:
            return None, None
        
        # Определяем разделитель (запятая или точка с запятой)
        first_line = lines[0]
        if ',' in first_line:
            delimiter = ','
        elif ';' in first_line:
            delimiter = ';'
        else:
            return None, None
        
        # Проверяем, является ли первая строка заголовком
        data_start_idx = 0
        if not re.match(r'^[+-]?\d', first_line.split(delimiter)[0].strip()):
            data_start_idx = 1
            logger.debug("Обнаружен заголовок в CSV, пропускаем первую строку")
        
        time_list = []
        values_list = []
        
        for line in lines[data_start_idx:]:
            line = line.strip()
            if not line:
                continue
            parts = line.split(delimiter)
            if len(parts) >= 2:
                try:
                    t = float(parts[0].strip())
                    v = float(parts[1].strip())
                    time_list.append(t)
                    values_list.append(v)
                except ValueError:
                    # Если не получилось — значит это не обычный CSV
                    return None, None
        
        if len(time_list) < 2:
            return None, None
        
        return np.array(time_list), np.array(values_list)
    
    @staticmethod
    def _parse_glued_csv(content: str) -> Tuple[np.ndarray, np.ndarray]:
        """
        Парсит "склеенный" CSV-формат осциллографа через regex.
        Извлекает только числа в научной нотации.
        """
        # Regex для извлечения чисел в научной нотации
        pattern = r'[+-]?\d+\.\d+E[+-]\d+'
        matches = re.findall(pattern, content)
        
        if len(matches) == 0:
            raise ValueError("Не найдено числовых данных в файле")
        
        if len(matches) % 2 != 0:
            logger.warning("Нечётное количество значений, последний элемент пропущен")
            matches = matches[:-1]
        
        data = np.array([float(m) for m in matches])
        time = data[0::2]
        values = data[1::2]
        
        return time, values
    
    @staticmethod
    def parse(filepath: str) -> Tuple[np.ndarray, np.ndarray]:
        """
        Парсит CSV-файл с осциллограммой.
        Автоматически определяет формат и сортирует по времени.
        
        Args:
            filepath: путь к CSV-файлу
            
        Returns:
            (time_array, values_array) — отсортированные по времени
        """
        with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
        
        # Сначала пробуем обычный CSV
        time, values = CsvParser._try_parse_normal_csv(content)
        
        if time is None:
            # Если не получилось — используем "склеенный" формат
            logger.debug(f"Файл {filepath}: используется парсер склеенного формата")
            time, values = CsvParser._parse_glued_csv(content)
        
        # Сортируем по времени (данные могут идти не по порядку)
        sort_idx = np.argsort(time)
        time = time[sort_idx]
        values = values[sort_idx]
        
        logger.debug(f"Прочитано {len(time)} точек из {filepath}")
        
        return time, values