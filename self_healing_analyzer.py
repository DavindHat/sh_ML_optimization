#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Автоматизированная обработка осциллограмм процесса самовосстановления в МПК.

Особенности:
- Парсинг "склеенных" CSV-файлов осциллографа
- Сортировка данных по времени
- Триггер по току (rising edge = t=0, falling edge = конец СВ)
- U_breakdown = максимум напряжения во всём интервале СВ
- Калибровка каналов (масштаб + смещение)
- Запись результатов в SQLite
- Визуализация осциллограмм и зависимостей
"""

import os
import re
import sqlite3
import argparse
import logging
import traceback
from pathlib import Path
from typing import Tuple, Optional, Dict, List

import numpy as np
import matplotlib.pyplot as plt

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def safe_trapezoid(y, x):
    """Совместимая функция интегрирования (np.trapezoid для numpy>=2.0, np.trapz для старых)."""
    if hasattr(np, 'trapezoid'):
        return np.trapezoid(y, x)
    else:
        return np.trapz(y, x)


class OscilloscopeParser:
    """Парсер CSV-файлов осциллографа со "склеенным" форматом данных."""
    
    @staticmethod
    def parse_csv(filepath: str) -> Tuple[np.ndarray, np.ndarray]:
        """
        Парсит CSV-файл с осциллограммой.
        Извлекает числа в научной нотации, сортирует по времени.
        
        Returns:
            (time_array, values_array) — отсортированные по времени
        """
        with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
        
        # Regex для извлечения чисел в научной нотации: ±X.XXXXXXXXXXE±XX
        pattern = r'[+-]?\d+\.\d+E[+-]\d+'
        matches = re.findall(pattern, content)
        
        if len(matches) == 0:
            raise ValueError(f"Не найдено числовых данных в файле {filepath}")
        
        if len(matches) % 2 != 0:
            logger.warning(f"Нечётное количество значений в {filepath}, последний элемент пропущен")
            matches = matches[:-1]
        
        # Преобразуем в numpy массивы
        data = np.array([float(m) for m in matches])
        
        # Разделяем на время (чётные индексы) и значения (нечётные)
        time = data[0::2]
        values = data[1::2]
        
        # Сортируем по времени (данные в файле могут идти не по порядку!)
        sort_idx = np.argsort(time)
        time = time[sort_idx]
        values = values[sort_idx]
        
        return time, values


class SelfHealingAnalyzer:
    """Анализатор процесса самовосстановления."""
    
    def __init__(self, current_threshold: float = 2.0, rsq: float = 2.0):
        """
        Args:
            current_threshold: порог тока для определения t_sh (А)
            rsq: сопротивление квадрата плёнки (Ом/кв)
        """
        self.current_threshold = current_threshold
        self.rsq = rsq
    
    def find_tsh_interval(
        self, 
        time: np.ndarray, 
        current: np.ndarray,
        threshold: Optional[float] = None
    ) -> Tuple[float, float]:
        """
        Находит интервал t_sh по пороговому уровню тока.
        
        Логика триггера:
        - t=0 (триггер): первое пересечение порога снизу вверх (rising edge)
        - t_end: первое пересечение порога сверху вниз после триггера (falling edge)
        
        Returns:
            (trigger_time, end_time) — абсолютные времена в секундах
        """
        if threshold is None:
            threshold = self.current_threshold
        
        above_threshold = current > threshold
        transitions_up = np.where(np.diff(above_threshold.astype(int)) == 1)[0]
        
        if len(transitions_up) == 0:
            raise ValueError("Ток ни разу не превысил пороговый уровень")
        
        trigger_idx = transitions_up[0]
        trigger_time = time[trigger_idx]
        
        # Ищем первое пересечение вниз после триггера
        transitions_down = np.where(np.diff(above_threshold.astype(int)) == -1)[0]
        transitions_down = transitions_down[transitions_down > trigger_idx]
        
        if len(transitions_down) == 0:
            # Если ток не падает ниже порога — берём до конца массива
            end_idx = len(current) - 1
        else:
            end_idx = transitions_down[0]
        
        end_time = time[end_idx]
        
        return trigger_time, end_time
    
    def calculate_metrics(
        self,
        time: np.ndarray,
        voltage: np.ndarray,
        current: np.ndarray,
        threshold: Optional[float] = None
    ) -> Dict[str, float]:
        """
        Рассчитывает все метрики процесса самовосстановления.
        
        Returns:
            Dictionary с метриками:
            - I_max: максимальный ток в интервале СВ (А)
            - U_breakdown: максимальное напряжение в интервале СВ (В)
            - t_sh: длительность процесса СВ (с)
            - action_integral: интеграл действия тока ∫I²dt (А²·с)
            - energy: энергия процесса СВ (Дж)
        """
        if threshold is None:
            threshold = self.current_threshold
        
        # Находим интервал СВ
        t_trigger, t_end = self.find_tsh_interval(time, current, threshold)
        
        # Сдвигаем время так, чтобы триггер стал t=0
        time_shifted = time - t_trigger
        t_sh = t_end - t_trigger
        
        # Берём данные строго в интервале [0, t_sh]
        mask = (time_shifted >= 0) & (time_shifted <= t_sh)
        time_slice = time_shifted[mask]
        voltage_slice = voltage[mask]
        current_slice = current[mask]
        
        if len(time_slice) < 2:
            raise ValueError("Недостаточно данных в интервале t_sh для интегрирования")
        
        # I_max — максимум тока в интервале СВ
        I_max = float(np.max(current_slice))
        
        # U_breakdown — МАКСИМУМ напряжения во всём интервале СВ
        U_breakdown = float(np.max(voltage_slice))
        
        # t_sh — длительность
        t_sh_val = float(t_sh)
        
        # Интеграл действия тока: ∫I²dt
        I_squared = current_slice ** 2
        action_integral = float(safe_trapezoid(I_squared, time_slice))
        
        # Интеграл мощности: ∫(I·U)dt
        power = current_slice * voltage_slice
        power_integral = float(safe_trapezoid(power, time_slice))
        
        # Энергия: W = ∫(I·U)dt - 4·Rsq·∫I²dt
        energy = power_integral - 4 * self.rsq * action_integral
        
        return {
            'I_max': I_max,
            'U_breakdown': U_breakdown,
            't_sh': t_sh_val,
            'action_integral': action_integral,
            'energy': energy,
            't_start': 0.0,
            't_end': t_sh_val
        }


class DatabaseManager:
    """Менеджер базы данных SQLite."""
    
    def __init__(self, db_path: str = 'self_healing_data.db'):
        self.db_path = db_path
        self._init_database()
    
    def _init_database(self):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS experiments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                sample_name TEXT NOT NULL UNIQUE,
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
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT OR REPLACE INTO experiments (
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
        Время отображается от 0 (триггер) до t_end.
        """
        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 8), sharex=True)
        
        # Находим время триггера для сдвига
        above_threshold = current > threshold
        transitions_up = np.where(np.diff(above_threshold.astype(int)) == 1)[0]
        if len(transitions_up) > 0:
            trigger_idx = transitions_up[0]
        else:
            trigger_idx = 0
        
        # Сдвигаем время: t=0 в точке триггера, переводим в мкс
        time_us = (time - time[trigger_idx]) * 1e6
        
        # Берём только данные в интервале [0, t_end]
        mask = (time_us >= 0) & (time_us <= metrics['t_end'] * 1e6)
        time_plot = time_us[mask]
        voltage_plot = voltage[mask]
        current_plot = current[mask]
        
        # График напряжения
        ax1.plot(time_plot, voltage_plot, 'b-', linewidth=1, label='Напряжение')
        ax1.axvline(0, color='r', linestyle='--', linewidth=1.5, label='t_start = 0 мкс (триггер)')
        ax1.axvline(metrics['t_end'] * 1e6, color='g', linestyle='--', linewidth=1.5,
                    label=f't_end = {metrics["t_end"]*1e6:.2f} мкс')
        ax1.set_ylabel('Напряжение (В)')
        ax1.set_title(f'Осциллограмма образца {sample_name}')
        ax1.legend(loc='upper right')
        ax1.grid(True, alpha=0.3)
        
        # График тока
        ax2.plot(time_plot, current_plot, 'r-', linewidth=1, label='Ток')
        ax2.axhline(threshold, color='orange', linestyle=':', linewidth=1.5,
                    label=f'Порог = {threshold:.2f} А')
        ax2.axvline(0, color='r', linestyle='--', linewidth=1.5)
        ax2.axvline(metrics['t_end'] * 1e6, color='g', linestyle='--', linewidth=1.5)
        ax2.set_xlabel('Время (мкс)')
        ax2.set_ylabel('Ток (А)')
        ax2.legend(loc='upper right')
        ax2.grid(True, alpha=0.3)
        
        # Текстовая информация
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
        """Строит зависимости W(U) и W(R_iso) по всем экспериментам."""
        if not experiments:
            logger.warning("Нет данных для построения графиков зависимостей")
            return
        
        valid_exp = [e for e in experiments 
                     if e['energy'] is not None and e['U_breakdown'] is not None]
        
        if not valid_exp:
            logger.warning("Нет валидных данных для построения графиков")
            return
        
        # Зависимость W(U)
        U_values = [e['U_breakdown'] for e in valid_exp]
        W_values = [e['energy'] for e in valid_exp]
        
        fig, ax = plt.subplots(figsize=(10, 6))
        ax.scatter(U_values, W_values, c='red', s=50, alpha=0.7, zorder=3)
        for e in valid_exp:
            ax.annotate(
            e['sample_name'],
            (e['U_breakdown'], e['energy']),
            textcoords="offset points",
            xytext=(8, 5),
            fontsize=9,
            color='black'
        )
        ax.set_xlabel('Напряжение пробоя (В)', fontsize=8)
        ax.set_ylabel('Энергия СВ (Дж)', fontsize=8)
        ax.set_title('Зависимость энергии самовосстановления от напряжения пробоя', fontsize=10)
        ax.grid(True, alpha=0.3)
        
        save_path = os.path.join(save_dir, 'energy_vs_voltage.png')
        plt.savefig(save_path, dpi=150, bbox_inches='tight')
        logger.info(f"График W(U) сохранён: {save_path}")
        plt.close()
        
        # Зависимость W(R_iso) — только для записей с заполненным R_iso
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
            ax.set_xscale('log')
            
            save_path = os.path.join(save_dir, 'energy_vs_resistance.png')
            plt.savefig(save_path, dpi=150, bbox_inches='tight')
            logger.info(f"График W(R_iso) сохранён: {save_path}")
            plt.close()
        else:
            logger.info("Нет данных с заполненным сопротивлением изоляции для построения графика W(R_iso)")


def find_file_pairs(input_dir: str) -> Dict[str, Dict[str, str]]:
    """
    Находит пары файлов C1 и C2 по префиксу (номеру образца).
    Формат имён: {prefix}_C1_data.csv и {prefix}_C2_data.csv
    """
    input_path = Path(input_dir)
    pairs = {}
    
    c1_files = list(input_path.glob('*_C1_data.csv'))
    c2_files = list(input_path.glob('*_C2_data.csv'))
    
    c1_prefixes = {f.stem.replace('_C1_data', ''): str(f) for f in c1_files}
    c2_prefixes = {f.stem.replace('_C2_data', ''): str(f) for f in c2_files}
    
    common_prefixes = set(c1_prefixes.keys()) & set(c2_prefixes.keys())
    
    for prefix in common_prefixes:
        pairs[prefix] = {
            'C1': c1_prefixes[prefix],
            'C2': c2_prefixes[prefix]
        }
    
    only_c1 = set(c1_prefixes.keys()) - common_prefixes
    only_c2 = set(c2_prefixes.keys()) - common_prefixes
    
    if only_c1:
        logger.warning(f"Найдены файлы только с C1 (нет пары C2): {only_c1}")
    if only_c2:
        logger.warning(f"Найдены файлы только с C2 (нет пары C1): {only_c2}")
    
    return pairs


def apply_calibration(values: np.ndarray, scale: float, offset: float) -> np.ndarray:
    """
    Применяет калибровку канала осциллографа.
    Формула: value_real = (value_raw - offset) * scale
    """
    return (values - offset) * scale


def process_experiments(
    input_dir: str,
    output_dir: str,
    current_threshold: float,
    threshold_percent: Optional[float],
    rsq: float,
    db_path: str,
    v_scale: float,
    v_offset: float,
    i_scale: float,
    i_offset: float
):
    """Основная функция обработки экспериментов."""
    os.makedirs(output_dir, exist_ok=True)
    
    parser = OscilloscopeParser()
    analyzer = SelfHealingAnalyzer(current_threshold=current_threshold, rsq=rsq)
    db = DatabaseManager(db_path)
    visualizer = Visualizer()
    
    file_pairs = find_file_pairs(input_dir)
    
    if not file_pairs:
        logger.error("Не найдено ни одной пары файлов C1/C2")
        return
    
    logger.info(f"Найдено {len(file_pairs)} пар файлов для обработки")
    logger.info(f"Калибровка: V_scale={v_scale}, V_offset={v_offset}, "
                f"I_scale={i_scale}, I_offset={i_offset}")
    
    for sample_name, paths in sorted(file_pairs.items()):
        logger.info(f"Обработка образца: {sample_name}")
        
        try:
            # Парсим файлы
            time_u, voltage_raw = parser.parse_csv(paths['C1'])
            time_i, current_raw = parser.parse_csv(paths['C2'])
            
            # Применяем калибровку
            voltage = apply_calibration(voltage_raw, v_scale, v_offset)
            current = apply_calibration(current_raw, i_scale, i_offset)
            
            # Проверяем длину массивов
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
            
            # Данные для БД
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
            traceback.print_exc()
            continue
    
    # Строим графики зависимостей
    logger.info("Построение графиков зависимостей...")
    all_experiments = db.get_all_experiments()
    visualizer.plot_dependencies(all_experiments, output_dir)
    
    logger.info(f"Обработка завершена. Результаты сохранены в {output_dir}")
    logger.info(f"База данных: {db_path}")


def main():
    arg_parser = argparse.ArgumentParser(
        description='Обработка осциллограмм процесса самовосстановления в МПК'
    )
    
    arg_parser.add_argument('--input', '-i', type=str, required=True,
                           help='Директория с входными CSV-файлами')
    arg_parser.add_argument('--output', '-o', type=str, default='./output',
                           help='Директория для сохранения результатов')
    arg_parser.add_argument('--threshold', '-t', type=float, default=2.0,
                           help='Абсолютный порог тока (А)')
    arg_parser.add_argument('--threshold-percent', '-tp', type=float, default=None,
                           help='Порог тока в %% от максимума')
    arg_parser.add_argument('--rsq', type=float, default=2.0,
                           help='Сопротивление квадрата плёнки (Ом/кв)')
    arg_parser.add_argument('--db', type=str, default='self_healing_data.db',
                           help='Путь к базе данных SQLite')
    
    # Калибровка каналов
    arg_parser.add_argument('--v-scale', type=float, default=1.0,
                           help='Коэффициент масштабирования напряжения')
    arg_parser.add_argument('--v-offset', type=float, default=0.0,
                           help='Смещение напряжения')
    arg_parser.add_argument('--i-scale', type=float, default=1.0,
                           help='Коэффициент масштабирования тока')
    arg_parser.add_argument('--i-offset', type=float, default=0.0,
                           help='Смещение тока')
    
    args = arg_parser.parse_args()
    
    if not os.path.isdir(args.input):
        logger.error(f"Входная директория не существует: {args.input}")
        return
    
    process_experiments(
        input_dir=args.input,
        output_dir=args.output,
        current_threshold=args.threshold,
        threshold_percent=args.threshold_percent,
        rsq=args.rsq,
        db_path=args.db,
        v_scale=args.v_scale,
        v_offset=args.v_offset,
        i_scale=args.i_scale,
        i_offset=args.i_offset
    )


if __name__ == '__main__':
    main()