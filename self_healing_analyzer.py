#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Автоматизированная обработка осциллограмм процесса самовосстановления в МПК.
Сбор данных в БД, расчёт метрик, визуализация.
"""

import os
import re
import sqlite3
import argparse
import logging
from pathlib import Path
from typing import Tuple, Optional, Dict, List

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.backends.backend_agg import FigureCanvasAgg as FigureCanvas

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class OscilloscopeParser:
    """Улучшенный парсер CSV-файлов осциллографа."""
    
    @staticmethod
    def parse_csv(filepath: str, debug: bool = False) -> Tuple[np.ndarray, np.ndarray]:
        """
        Парсит CSV-файл с осциллограммой.
        Извлекает только числа в научной нотации, фильтрует по диапазону времени.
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
        
        if debug:
            print(f"\n{'='*60}")
            print(f"Файл: {filepath}")
            print(f"Всего пар: {len(time)}")
            print(f"Диапазон времени: от {np.min(time)*1e6:.3f} до {np.max(time)*1e6:.3f} мкс")
            print(f"Диапазон значений: от {np.min(values):.4f} до {np.max(values):.4f}")
            print(f"{'='*60}\n")
        
        # Фильтруем по разумному диапазону времени (от -100 мкс до 100 мкс)
        time_min = -100e-6  # -100 мкс в секундах
        time_max = 100e-6   # 100 мкс в секундах
        
        valid_mask = (time >= time_min) & (time <= time_max)
        time = time[valid_mask]
        values = values[valid_mask]
        
        if debug:
            print(f"После фильтрации: {len(time)} пар")
            print(f"Диапазон времени: от {np.min(time)*1e6:.3f} до {np.max(time)*1e6:.3f} мкс")
        
        # Сортируем по времени
        sort_idx = np.argsort(time)
        time = time[sort_idx]
        values = values[sort_idx]
        
        return time, values


class SelfHealingAnalyzer:
    """Анализатор процесса самовосстановления."""
    
    def __init__(self, current_threshold: float = 2.0, rsq: float = 2.0):
        self.current_threshold = current_threshold
        self.rsq = rsq
    
    def find_tsh_interval(
        self, 
        time: np.ndarray, 
        current: np.ndarray,
        threshold: Optional[float] = None
    ) -> Tuple[float, float]:
        """Находит интервал t_sh по пороговому уровню тока."""
        if threshold is None:
            threshold = self.current_threshold
        
        # Находим первое пересечение вверх
        above_threshold = current > threshold
        transitions_up = np.where(np.diff(above_threshold.astype(int)) == 1)[0]
        
        if len(transitions_up) == 0:
            raise ValueError("Ток ни разу не превысил пороговый уровень")
        
        t_start_idx = transitions_up[0]
        
        # Находим первое пересечение вниз после t_start
        transitions_down = np.where(np.diff(above_threshold.astype(int)) == -1)[0]
        transitions_down = transitions_down[transitions_down > t_start_idx]
        
        if len(transitions_down) == 0:
            t_end_idx = len(current) - 1
        else:
            t_end_idx = transitions_down[0]
        
        return time[t_start_idx], time[t_end_idx]
    
    def calculate_metrics(
        self,
        time: np.ndarray,
        voltage: np.ndarray,
        current: np.ndarray,
        threshold: Optional[float] = None
    ) -> Dict[str, float]:
        """Рассчитывает все метрики процесса самовосстановления."""
        if threshold is None:
            threshold = self.current_threshold
        
        # Находим интервал t_sh
        t_start, t_end = self.find_tsh_interval(time, current, threshold)
        
        # Находим индексы для среза
        mask = (time >= t_start) & (time <= t_end)
        time_slice = time[mask]
        voltage_slice = voltage[mask]
        current_slice = current[mask]
        
        if len(time_slice) < 2:
            raise ValueError("Недостаточно данных в интервале t_sh для интегрирования")
        
        # I_max
        I_max = np.max(current_slice)
        
        # U_breakdown - МАКСИМУМ напряжения во всём интервале t_sh
        U_breakdown = np.max(voltage_slice)
        
        # t_sh
        t_sh = t_end - t_start
        
        # Интеграл действия тока: ∫I²dt
        I_squared = current_slice ** 2
        action_integral = np.trapezoid(I_squared, time_slice)
        
        # Интеграл мощности: ∫(I·U)dt
        power = current_slice * voltage_slice
        power_integral = np.trapezoid(power, time_slice)
        
        # Энергия: W = ∫(I·U)dt - 4·Rsq·∫I²dt
        energy = power_integral - 4 * self.rsq * action_integral
        
        return {
            'I_max': I_max,
            'U_breakdown': U_breakdown,
            't_sh': t_sh,
            'action_integral': action_integral,
            'energy': energy,
            't_start': t_start,
            't_end': t_end
        }


class DatabaseManager:
    """Менеджер базы данных SQLite."""
    
    def __init__(self, db_path: str = 'self_healing_data.db'):
        self.db_path = db_path
        self._init_database()
    
    def _init_database(self):
        """Инициализирует базу данных и создаёт таблицу."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS experiments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                sample_name TEXT NOT NULL,
                path_I TEXT,
                path_U TEXT,
                I_max REAL,
                U_breakdown REAL,
                t_sh REAL,
                action_integral REAL,
                energy REAL,
                Rsq REAL,
                threshold_I REAL,
                isolation_resistance REAL,
                scan_path TEXT
            )
        ''')
        
        conn.commit()
        conn.close()
    
    def insert_experiment(self, data: Dict):
        """Вставляет запись об эксперименте в БД."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO experiments (
                sample_name, path_I, path_U, I_max, U_breakdown, t_sh,
                action_integral, energy, Rsq, threshold_I, isolation_resistance
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            data['sample_name'],
            data['path_I'],
            data['path_U'],
            data['I_max'],
            data['U_breakdown'],
            data['t_sh'],
            data['action_integral'],
            data['energy'],
            data['Rsq'],
            data['threshold_I'],
            data.get('isolation_resistance')
        ))
        
        conn.commit()
        conn.close()
    
    def get_all_experiments(self) -> List[Dict]:
        """Возвращает все записи из БД."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('SELECT * FROM experiments')
        columns = [description[0] for description in cursor.description]
        rows = cursor.fetchall()
        
        conn.close()
        
        return [dict(zip(columns, row)) for row in rows]


class Visualizer:
    """Визуализатор данных."""
    
    @staticmethod
    def plot_oscillogram(
        time: np.ndarray,
        voltage: np.ndarray,
        current: np.ndarray,
        metrics: Dict[str, float],
        sample_name: str,
        threshold: float,
        save_path: Optional[str] = None
    ):
        """
        Строит график осциллограммы с отмеченными границами t_sh.
        
        Args:
            time, voltage, current: данные осциллограммы
            metrics: рассчитанные метрики
            sample_name: имя образца
            threshold: пороговый уровень тока
            save_path: путь для сохранения графика (если None, показывается на экране)
        """
        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 8), sharex=True)
        
        # График напряжения
        ax1.plot(time * 1e6, voltage, 'b-', linewidth=1, label='Напряжение')
        ax1.axvline(metrics['t_start'] * 1e6, color='r', linestyle='--', 
                    label=f't_start = {metrics["t_start"]*1e6:.2f} мкс')
        ax1.axvline(metrics['t_end'] * 1e6, color='g', linestyle='--',
                    label=f't_end = {metrics["t_end"]*1e6:.2f} мкс')
        ax1.set_ylabel('Напряжение (В)')
        ax1.set_title(f'Осциллограмма образца {sample_name}')
        ax1.legend(loc='upper right')
        ax1.grid(True, alpha=0.3)
        
        # График тока
        ax2.plot(time * 1e6, current, 'r-', linewidth=1, label='Ток')
        ax2.axhline(threshold, color='orange', linestyle=':', 
                    label=f'Порог = {threshold:.2f} А')
        ax2.axvline(metrics['t_start'] * 1e6, color='r', linestyle='--')
        ax2.axvline(metrics['t_end'] * 1e6, color='g', linestyle='--')
        ax2.set_xlabel('Время (мкс)')
        ax2.set_ylabel('Ток (А)')
        ax2.legend(loc='upper right')
        ax2.grid(True, alpha=0.3)
        
        # Добавляем текстовую информацию
        textstr = (
            f'I_max = {metrics["I_max"]:.3f} А\n'
            f'U_breakdown = {metrics["U_breakdown"]:.1f} В\n'
            f't_sh = {metrics["t_sh"]*1e6:.3f} мкс\n'
            f'W = {metrics["energy"]:.4f} Дж'
        )
        props = dict(boxstyle='round', facecolor='wheat', alpha=0.5)
        ax2.text(0.02, 0.98, textstr, transform=ax2.transAxes, 
                fontsize=10, verticalalignment='top', bbox=props)
        
        plt.tight_layout()
        
        if save_path:
            plt.savefig(save_path, dpi=150, bbox_inches='tight')
            logger.info(f"График сохранён: {save_path}")
        else:
            plt.show()
        
        plt.close()
    
    @staticmethod
    def plot_dependencies(experiments: List[Dict], save_dir: str = '.'):
        """
        Строит зависимости энергии от напряжения и сопротивления изоляции.
        
        Args:
            experiments: список записей из БД
            save_dir: директория для сохранения графиков
        """
        if not experiments:
            logger.warning("Нет данных для построения графиков зависимостей")
            return
        
        # Фильтруем записи с валидными данными
        valid_exp = [e for e in experiments if e['energy'] is not None and e['U_breakdown'] is not None]
        
        if not valid_exp:
            logger.warning("Нет валидных данных для построения графиков")
            return
        
        # Зависимость W(U)
        U_values = [e['U_breakdown'] for e in valid_exp]
        W_values = [e['energy'] for e in valid_exp]
        
        fig, ax = plt.subplots(figsize=(10, 6))
        ax.scatter(U_values, W_values, c='blue', s=50, alpha=0.7, edgecolors='black')
        ax.set_xlabel('Напряжение пробоя (В)', fontsize=12)
        ax.set_ylabel('Энергия СВ (Дж)', fontsize=12)
        ax.set_title('Зависимость энергии самовосстановления от напряжения пробоя', fontsize=14)
        ax.grid(True, alpha=0.3)
        
        save_path = os.path.join(save_dir, 'energy_vs_voltage.png')
        plt.savefig(save_path, dpi=150, bbox_inches='tight')
        logger.info(f"График W(U) сохранён: {save_path}")
        plt.close()
        
        # Зависимость W(R_iso) - только для записей с заполненным R_iso
        exp_with_riso = [e for e in valid_exp if e.get('isolation_resistance') is not None]
        
        if exp_with_riso:
            R_values = [e['isolation_resistance'] for e in exp_with_riso]
            W_riso_values = [e['energy'] for e in exp_with_riso]
            
            fig, ax = plt.subplots(figsize=(10, 6))
            ax.scatter(R_values, W_riso_values, c='green', s=50, alpha=0.7, edgecolors='black')
            ax.set_xlabel('Сопротивление изоляции (Ом)', fontsize=12)
            ax.set_ylabel('Энергия СВ (Дж)', fontsize=12)
            ax.set_title('Зависимость энергии самовосстановления от сопротивления изоляции', fontsize=14)
            ax.grid(True, alpha=0.3)
            ax.set_xscale('log')  # Логарифмическая шкала для сопротивления
            
            save_path = os.path.join(save_dir, 'energy_vs_resistance.png')
            plt.savefig(save_path, dpi=150, bbox_inches='tight')
            logger.info(f"График W(R_iso) сохранён: {save_path}")
            plt.close()
        else:
            logger.info("Нет данных с заполненным сопротивлением изоляции для построения графика W(R_iso)")


def find_file_pairs(input_dir: str) -> Dict[str, Dict[str, str]]:
    """
    Находит пары файлов C1 и C2 по префиксу (номеру образца).
    
    Returns:
        Dictionary: {sample_name: {'C1': path, 'C2': path}}
    """
    input_path = Path(input_dir)
    pairs = {}
    
    # Ищем все файлы с паттерном *_C1_data.csv и *_C2_data.csv
    c1_files = list(input_path.glob('*_C1_data.csv'))
    c2_files = list(input_path.glob('*_C2_data.csv'))
    
    # Извлекаем префиксы (номера образцов)
    c1_prefixes = {f.stem.replace('_C1_data', ''): str(f) for f in c1_files}
    c2_prefixes = {f.stem.replace('_C2_data', ''): str(f) for f in c2_files}
    
    # Находим общие префиксы
    common_prefixes = set(c1_prefixes.keys()) & set(c2_prefixes.keys())
    
    for prefix in common_prefixes:
        pairs[prefix] = {
            'C1': c1_prefixes[prefix],
            'C2': c2_prefixes[prefix]
        }
    
    # Логируем неполные пары
    only_c1 = set(c1_prefixes.keys()) - common_prefixes
    only_c2 = set(c2_prefixes.keys()) - common_prefixes
    
    if only_c1:
        logger.warning(f"Найдены файлы только с C1 (нет пары C2): {only_c1}")
    if only_c2:
        logger.warning(f"Найдены файлы только с C2 (нет пары C1): {only_c2}")
    
    return pairs


def process_experiments(
    input_dir: str,
    output_dir: str,
    current_threshold: float,
    threshold_percent: Optional[float],
    rsq: float,
    db_path: str
):
    """
    Основная функция обработки экспериментов.
    
    Args:
        input_dir: директория с входными CSV-файлами
        output_dir: директория для сохранения графиков
        current_threshold: абсолютный порог тока (А)
        threshold_percent: порог тока в % от максимума (если задан, переопределяет current_threshold)
        rsq: сопротивление квадрата плёнки (Ом/кв)
        db_path: путь к базе данных
    """
    # Создаём выходную директорию
    os.makedirs(output_dir, exist_ok=True)
    
    # Инициализируем компоненты
    parser = OscilloscopeParser()
    analyzer = SelfHealingAnalyzer(current_threshold=current_threshold, rsq=rsq)
    db = DatabaseManager(db_path)
    visualizer = Visualizer()
    
    # Находим пары файлов
    file_pairs = find_file_pairs(input_dir)
    
    if not file_pairs:
        logger.error("Не найдено ни одной пары файлов C1/C2")
        return
    
    logger.info(f"Найдено {len(file_pairs)} пар файлов для обработки")
    
    # Обрабатываем каждую пару
    for sample_name, paths in sorted(file_pairs.items()):
        logger.info(f"Обработка образца: {sample_name}")
        
        try:
            # Парсим файлы
            time_u, voltage = parser.parse_csv(paths['C1'])
            time_i, current = parser.parse_csv(paths['C2'])
            
            # Проверяем, что временные массивы совпадают
            if len(time_u) != len(time_i):
                logger.warning(
                    f"Образец {sample_name}: разная длина массивов времени "
                    f"(U: {len(time_u)}, I: {len(time_i)}). "
                    f"Используется минимум."
                )
                min_len = min(len(time_u), len(time_i))
                time_u = time_u[:min_len]
                voltage = voltage[:min_len]
                time_i = time_i[:min_len]
                current = current[:min_len]
            
            # Определяем порог
            if threshold_percent is not None:
                I_max_raw = np.max(np.abs(current))
                threshold = I_max_raw * (threshold_percent / 100.0)
                logger.info(
                    f"Порог тока: {threshold:.3f} А "
                    f"({threshold_percent}% от I_max = {I_max_raw:.3f} А)"
                )
            else:
                threshold = current_threshold
                logger.info(f"Порог тока: {threshold:.3f} А (абсолютный)")
            
            # Рассчитываем метрики
            metrics = analyzer.calculate_metrics(time_i, voltage, current, threshold)
            
            # Подготавливаем данные для БД
            db_data = {
                'sample_name': sample_name,
                'path_I': paths['C2'],
                'path_U': paths['C1'],
                'I_max': metrics['I_max'],
                'U_breakdown': metrics['U_breakdown'],
                't_sh': metrics['t_sh'],
                'action_integral': metrics['action_integral'],
                'energy': metrics['energy'],
                'Rsq': rsq,
                'threshold_I': threshold
            }
            
            # Записываем в БД
            db.insert_experiment(db_data)
            
            # Строим график осциллограммы
            plot_path = os.path.join(output_dir, f'{sample_name}_oscillogram.png')
            visualizer.plot_oscillogram(
                time_i, voltage, current, metrics, sample_name, threshold, plot_path
            )
            
            logger.info(
                f"✓ Образец {sample_name}: "
                f"I_max={metrics['I_max']:.3f} А, "
                f"U_break={metrics['U_breakdown']:.1f} В, "
                f"t_sh={metrics['t_sh']*1e6:.3f} мкс, "
                f"W={metrics['energy']:.4f} Дж"
            )
            
        except Exception as e:
            logger.error(f"Ошибка при обработке образца {sample_name}: {e}")
            continue
    
    # Строим графики зависимостей
    logger.info("Построение графиков зависимостей...")
    all_experiments = db.get_all_experiments()
    visualizer.plot_dependencies(all_experiments, output_dir)
    
    logger.info(f"Обработка завершена. Результаты сохранены в {output_dir}")
    logger.info(f"База данных: {db_path}")


def main():
    """Точка входа в скрипт."""
    arg_parser = argparse.ArgumentParser(
        description='Обработка осциллограмм процесса самовосстановления в МПК'
    )
    
    arg_parser.add_argument(
        '--input', '-i',
        type=str,
        required=True,
        help='Директория с входными CSV-файлами'
    )
    
    arg_parser.add_argument(
        '--output', '-o',
        type=str,
        default='./output',
        help='Директория для сохранения результатов (по умолчанию: ./output)'
    )
    
    arg_parser.add_argument(
        '--threshold', '-t',
        type=float,
        default=2.0,
        help='Абсолютный порог тока для определения t_sh (в Амперах, по умолчанию: 2.0 А)'
    )
    
    arg_parser.add_argument(
        '--threshold-percent', '-tp',
        type=float,
        default=None,
        help='Порог тока в %% от максимума (переопределяет --threshold, если задан)'
    )
    
    arg_parser.add_argument(
        '--rsq',
        type=float,
        default=2.0,
        help='Сопротивление квадрата плёнки (в Ом/кв, по умолчанию: 2.0)'
    )
    
    arg_parser.add_argument(
        '--db',
        type=str,
        default='self_healing_data.db',
        help='Путь к базе данных SQLite (по умолчанию: self_healing_data.db)'
    )
    
    args = arg_parser.parse_args()
    
    # Проверяем входную директорию
    if not os.path.isdir(args.input):
        logger.error(f"Входная директория не существует: {args.input}")
        return
    
    # Запускаем обработку
    process_experiments(
        input_dir=args.input,
        output_dir=args.output,
        current_threshold=args.threshold,
        threshold_percent=args.threshold_percent,
        rsq=args.rsq,
        db_path=args.db
    )

def debug_parse_files(input_dir: str):
    """Отладочная функция для проверки парсинга файлов."""
    input_path = Path(input_dir)
    
    # Находим первый файл C1 и C2
    c1_files = list(input_path.glob('*_C1_data.csv'))
    c2_files = list(input_path.glob('*_C2_data.csv'))
    
    if not c1_files or not c2_files:
        print("Не найдены файлы C1 или C2")
        return
    
    c1_file = c1_files[0]
    c2_file = c2_files[0]
    
    print(f"\nОтладка парсинга файла C1: {c1_file}")
    time_u, voltage = OscilloscopeParser.parse_csv(str(c1_file), debug=True)
    
    print(f"\nПервые 10 точек C1:")
    for i in range(min(10, len(time_u))):
        print(f"  t={time_u[i]*1e6:.3f} мкс, U={voltage[i]:.2f} В")
    
    print(f"\nОтладка парсинга файла C2: {c2_file}")
    time_i, current = OscilloscopeParser.parse_csv(str(c2_file), debug=True)
    
    print(f"\nПервые 10 точек C2:")
    for i in range(min(10, len(time_i))):
        print(f"  t={time_i[i]*1e6:.3f} мкс, I={current[i]:.4f} А")
    
    print(f"\nМаксимум тока: {np.max(current):.3f} А")
    print(f"Минимум тока: {np.min(current):.3f} А")

# В функции main() добавьте вызов отладки:
if __name__ == '__main__':
    args = arg_parser.parse_args()
    
    # Отладка - раскомментируйте для проверки
    debug_parse_files(args.input)
    return  # Выход после отладки
    
    # Основная обработка
    if not os.path.isdir(args.input):
        logger.error(f"Входная директория не существует: {args.input}")
        return
    
    process_experiments(...)

if __name__ == '__main__':
    main()
    