#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Автоматизированная обработка осциллограмм процесса самовосстановления в МПК.

Модульная архитектура:
- csv_parser.py — парсер CSV файлов (обычный и "склеенный" форматы)
- folder_parser.py — парсер структуры папок

Особенности:
- Триггер по току: rising edge = t=0, falling edge = конец СВ
- U_breakdown = максимум напряжения во всём интервале СВ
- График тока в полном логарифмическом масштабе (symlog)
- Запись результатов в SQLite (с защитой от дубликатов)
- Экспорт таблицы результатов в CSV и Excel
- Поддержка сохранения всего output в стороннюю директорию
- GUI-выбор папок
"""

import os
import sqlite3
import argparse
import logging
import traceback
from typing import Optional, Dict, List

import numpy as np
import matplotlib.pyplot as plt

# Импорт модулей парсинга
from csv_parser import CsvParser
from folder_parser import scan_experiments

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


# ============================================================================
# УТИЛИТЫ
# ============================================================================

def safe_trapezoid(y, x):
    """Совместимая функция интегрирования (np.trapezoid для numpy>=2.0, np.trapz для старых)."""
    if hasattr(np, 'trapezoid'):
        return np.trapezoid(y, x)
    else:
        return np.trapz(y, x)


def choose_folder_gui(title: str = 'Выберите папку') -> Optional[str]:
    """Открывает диалог выбора папки через tkinter."""
    try:
        from tkinter import Tk, filedialog
        root = Tk()
        root.withdraw()
        root.attributes('-topmost', True)
        
        folder = filedialog.askdirectory(
            title=title,
            initialdir=os.path.expanduser('~')
        )
        
        root.destroy()
        return folder if folder else None
    except ImportError:
        logger.error("tkinter не установлен. Используйте аргумент командной строки.")
        return None


# ============================================================================
# АНАЛИЗАТОР
# ============================================================================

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
    ) -> tuple:
        """
        Находит интервал t_sh по пороговому уровню тока.
        
        Логика триггера:
        - t=0 (триггер): первое пересечение порога снизу вверх
        - t_end: первое пересечение порога сверху вниз после триггера
        """
        if threshold is None:
            threshold = self.current_threshold
        
        above_threshold = current > threshold
        transitions_up = np.where(np.diff(above_threshold.astype(int)) == 1)[0]
        
        if len(transitions_up) == 0:
            raise ValueError("Ток ни разу не превысил пороговый уровень")
        
        trigger_idx = transitions_up[0]
        trigger_time = time[trigger_idx]
        
        transitions_down = np.where(np.diff(above_threshold.astype(int)) == -1)[0]
        transitions_down = transitions_down[transitions_down > trigger_idx]
        
        if len(transitions_down) == 0:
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
        """Рассчитывает все метрики процесса самовосстановления."""
        if threshold is None:
            threshold = self.current_threshold
        
        t_trigger, t_end = self.find_tsh_interval(time, current, threshold)
        
        time_shifted = time - t_trigger
        t_sh = t_end - t_trigger
        
        mask = (time_shifted >= 0) & (time_shifted <= t_sh)
        time_slice = time_shifted[mask]
        voltage_slice = voltage[mask]
        current_slice = current[mask]
        
        if len(time_slice) < 2:
            raise ValueError("Недостаточно данных в интервале t_sh для интегрирования")
        
        I_max = float(np.max(current_slice))
        U_breakdown = float(np.max(voltage_slice))
        t_sh_val = float(t_sh)
        
        I_squared = current_slice ** 2
        action_integral = float(safe_trapezoid(I_squared, time_slice))
        
        power = current_slice * voltage_slice
        power_integral = float(safe_trapezoid(power, time_slice))
        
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


# ============================================================================
# БАЗА ДАННЫХ
# ============================================================================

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
        """Вставляет или заменяет запись об эксперименте."""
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
        
        cursor.execute('SELECT * FROM experiments ORDER BY sample_name')
        columns = [description[0] for description in cursor.description]
        rows = cursor.fetchall()
        
        conn.close()
        
        return [dict(zip(columns, row)) for row in rows]
    
    def export_to_csv(self, output_path: str):
        """Экспортирует все записи из БД в CSV-файл."""
        experiments = self.get_all_experiments()
        
        if not experiments:
            logger.warning("Нет данных для экспорта в CSV")
            return
        
        columns = [
            'sample_name',
            'I_max',
            'U_breakdown',
            't_sh',
            'action_integral',
            'energy',
            'Rsq',
            'threshold_I',
            'isolation_resistance',
            'path_I',
            'path_U'
        ]
        
        with open(output_path, 'w', newline='', encoding='utf-8-sig') as f:
            f.write(','.join(columns) + '\n')
            
            for exp in experiments:
                row = []
                for col in columns:
                    value = exp.get(col, '')
                    if isinstance(value, float):
                        if col == 't_sh':
                            row.append(f'{value * 1e6:.6f}')
                        elif col == 'action_integral':
                            row.append(f'{value * 1e6:.6f}')
                        elif col == 'energy':
                            row.append(f'{value * 1e3:.6f}')
                        else:
                            row.append(f'{value:.6f}')
                    elif value is None:
                        row.append('')
                    else:
                        row.append(str(value))
                f.write(','.join(row) + '\n')
        
        logger.info(f"Таблица результатов экспортирована: {output_path}")
    
    def export_to_excel(self, output_path: str):
        """Экспортирует все записи из БД в Excel-файл (.xlsx)."""
        try:
            import openpyxl
            from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
        except ImportError:
            logger.warning("Библиотека openpyxl не установлена. Excel-экспорт недоступен. "
                          "Установите: pip install openpyxl")
            return
        
        experiments = self.get_all_experiments()
        
        if not experiments:
            logger.warning("Нет данных для экспорта в Excel")
            return
        
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Результаты СВ"
        
        headers = [
            '№ образца',
            'I_max (А)',
            'U_breakdown (В)',
            't_sh (мкс)',
            'Действие тока (мА²·с)',
            'Энергия СВ (мДж)',
            'Rsq (Ом/кв)',
            'Порог тока (А)',
            'R изоляции (Ом)',
            'Путь к току',
            'Путь к напряжению'
        ]
        
        header_font_white = Font(bold=True, size=11, color='FFFFFF')
        header_fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
        thin_border = Border(
            left=Side(style='thin'),
            right=Side(style='thin'),
            top=Side(style='thin'),
            bottom=Side(style='thin')
        )
        
        for col_idx, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col_idx, value=header)
            cell.font = header_font_white
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal='center')
            cell.border = thin_border
        
        for row_idx, exp in enumerate(experiments, 2):
            values = [
                exp.get('sample_name', ''),
                exp.get('I_max'),
                exp.get('U_breakdown'),
                exp.get('t_sh', 0) * 1e6 if exp.get('t_sh') else None,
                exp.get('action_integral', 0) * 1e6 if exp.get('action_integral') else None,
                exp.get('energy', 0) * 1e3 if exp.get('energy') else None,
                exp.get('Rsq'),
                exp.get('threshold_I'),
                exp.get('isolation_resistance'),
                exp.get('path_I', ''),
                exp.get('path_U', '')
            ]
            
            for col_idx, value in enumerate(values, 1):
                cell = ws.cell(row=row_idx, column=col_idx, value=value)
                cell.border = thin_border
                
                if isinstance(value, (int, float)):
                    cell.number_format = '0.000'
                    cell.alignment = Alignment(horizontal='center')
        
        for col in ws.columns:
            max_length = 0
            column = col[0].column_letter
            for cell in col:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = min(max_length + 2, 50)
            ws.column_dimensions[column].width = adjusted_width
        
        ws.freeze_panes = 'A2'
        
        wb.save(output_path)
        logger.info(f"Таблица результатов экспортирована в Excel: {output_path}")


# ============================================================================
# ВИЗУАЛИЗАЦИЯ
# ============================================================================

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
        Строит график ТОЛЬКО ТОКА в полном логарифмическом масштабе (symlog по обеим осям).
        """
        fig, ax = plt.subplots(figsize=(12, 7))
        
        above_threshold = current > threshold
        transitions_up = np.where(np.diff(above_threshold.astype(int)) == 1)[0]
        if len(transitions_up) > 0:
            trigger_idx = transitions_up[0]
        else:
            trigger_idx = 0
        
        time_us = (time - time[trigger_idx]) * 1e6
        
        mask = (time_us >= 0) & (time_us <= metrics['t_end'] * 1e6)
        time_plot = time_us[mask]
        current_plot = current[mask]
        
        ax.plot(time_plot, np.abs(current_plot), 'r-', linewidth=1.2, label='|Ток|')
        
        ax.set_yscale('symlog', linthresh=0.1)
        ax.set_xscale('symlog', linthresh=0.1)
        
        ax.axvline(0, color='gray', linestyle='--', linewidth=1, alpha=0.7, 
                   label='t = 0 (триггер)')
        ax.axvline(metrics['t_end'] * 1e6, color='g', linestyle='--', linewidth=1.5,
                   label=f't_end = {metrics["t_end"]*1e6:.2f} мкс')
        
        ax.axhline(threshold, color='orange', linestyle=':', linewidth=1.5,
                   label=f'Порог = {threshold:.2f} А')
        
        ax.set_xlabel('Время (мкс)', fontsize=12)
        ax.set_ylabel('|Ток| (А)', fontsize=12)
        ax.set_title(f'Осциллограмма тока образца {sample_name} (log-log масштаб)', fontsize=14)
        ax.legend(loc='upper right', fontsize=10)
        ax.grid(True, alpha=0.3, which='both')
        
        textstr = (
            f'I_max = {metrics["I_max"]:.3f} А\n'
            f't_sh = {metrics["t_sh"]*1e6:.3f} мкс\n'
            f'W = {metrics["energy"]:.4f} Дж'
        )
        props = dict(boxstyle='round', facecolor='wheat', alpha=0.5)
        ax.text(0.02, 0.98, textstr, transform=ax.transAxes, 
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
        
        U_values = [e['U_breakdown'] for e in valid_exp]
        W_values = [e['energy'] for e in valid_exp]
        
        fig, ax = plt.subplots(figsize=(10, 6))
        ax.scatter(U_values, W_values, c='blue', s=80, alpha=0.8, edgecolors='black', zorder=3)
        
        for e in valid_exp:
            ax.annotate(
                e['sample_name'],
                (e['U_breakdown'], e['energy']),
                textcoords="offset points",
                xytext=(8, 5),
                fontsize=9,
                color='darkred'
            )
        
        ax.set_xlabel('Напряжение пробоя (В)', fontsize=12)
        ax.set_ylabel('Энергия СВ (Дж)', fontsize=12)
        ax.set_title('Зависимость энергии самовосстановления от напряжения пробоя', fontsize=14)
        ax.grid(True, alpha=0.3)
        
        save_path = os.path.join(save_dir, 'energy_vs_voltage.png')
        plt.savefig(save_path, dpi=150, bbox_inches='tight')
        logger.info(f"График W(U) сохранён: {save_path}")
        plt.close()
        
        exp_with_riso = [e for e in valid_exp if e.get('isolation_resistance') is not None]
        
        if exp_with_riso:
            R_values = [e['isolation_resistance'] for e in exp_with_riso]
            W_riso_values = [e['energy'] for e in exp_with_riso]
            
            fig, ax = plt.subplots(figsize=(10, 6))
            ax.scatter(R_values, W_riso_values, c='green', s=80, alpha=0.8, edgecolors='black', zorder=3)
            
            for e in exp_with_riso:
                ax.annotate(
                    e['sample_name'],
                    (e['isolation_resistance'], e['energy']),
                    textcoords="offset points",
                    xytext=(8, 5),
                    fontsize=9,
                    color='darkred'
                )
            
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


# ============================================================================
# ОСНОВНАЯ ОБРАБОТКА
# ============================================================================

def process_experiments(
    input_dir: str,
    output_dir: str,
    current_threshold: float,
    threshold_percent: Optional[float],
    rsq: float,
    db_path: str
):
    """Основная функция обработки экспериментов."""
    os.makedirs(output_dir, exist_ok=True)
    
    analyzer = SelfHealingAnalyzer(current_threshold=current_threshold, rsq=rsq)
    db = DatabaseManager(db_path)
    visualizer = Visualizer()
    
    experiments = scan_experiments(input_dir)
    
    if not experiments:
        logger.error("Не найдено ни одного эксперимента для обработки")
        return
    
    logger.info(f"Найдено {len(experiments)} экспериментов для обработки")
    
    for experiment in experiments:
        sample_name = experiment['sample_name']
        logger.info(f"Обработка образца: {sample_name} (папка: {experiment['folder_path']})")
        
        try:
            time_u, voltage = CsvParser.parse(experiment['C1_path'])
            time_i, current = CsvParser.parse(experiment['C2_path'])
            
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
            
            metrics = analyzer.calculate_metrics(time_i, voltage, current, threshold)
            
            db_data = {
                'sample_name': sample_name,
                'path_I': experiment['C2_path'],
                'path_U': experiment['C1_path'],
                'I_max': metrics['I_max'],
                'U_breakdown': metrics['U_breakdown'],
                't_sh': metrics['t_sh'],
                'action_integral': metrics['action_integral'],
                'energy': metrics['energy'],
                'Rsq': rsq,
                'threshold_I': threshold,
                'isolation_resistance': experiment.get('isolation_resistance')
            }
            
            db.insert_experiment(db_data)
            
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
    
    logger.info("Построение графиков зависимостей...")
    all_experiments = db.get_all_experiments()
    visualizer.plot_dependencies(all_experiments, output_dir)
    
    logger.info("Экспорт таблицы результатов...")
    csv_path = os.path.join(output_dir, 'results_table.csv')
    db.export_to_csv(csv_path)
    
    excel_path = os.path.join(output_dir, 'results_table.xlsx')
    db.export_to_excel(excel_path)
    
    logger.info(f"Обработка завершена. Результаты сохранены в {output_dir}")
    logger.info(f"База данных: {db_path}")


# ============================================================================
# ТОЧКА ВХОДА
# ============================================================================

def main():
    arg_parser = argparse.ArgumentParser(
        description='Обработка осциллограмм процесса самовосстановления в МПК'
    )
    
    arg_parser.add_argument('--input', '-i', type=str, default=None,
                           help='Путь к папке с экспериментами. Если не указан — диалог выбора.')
    arg_parser.add_argument('--results-dir', '-r', type=str, default=None,
                           help='Корневая папка для ВСЕХ результатов (БД + графики + таблицы). '
                                'Если указан — переопределяет --output и --db.')
    arg_parser.add_argument('--output', '-o', type=str, default=None,
                           help='Папка для графиков/таблиц (используется, если --results-dir не указан)')
    arg_parser.add_argument('--db', type=str, default=None,
                           help='Путь к БД (используется, если --results-dir не указан)')
    arg_parser.add_argument('--threshold', '-t', type=float, default=2.0,
                           help='Абсолютный порог тока (А)')
    arg_parser.add_argument('--threshold-percent', '-tp', type=float, default=None,
                           help='Порог тока в %% от максимума (переопределяет --threshold)')
    arg_parser.add_argument('--rsq', type=float, default=2.0,
                           help='Сопротивление квадрата плёнки (Ом/кв)')
    arg_parser.add_argument('--clear', action='store_true',
                           help='Очистить БД перед запуском')
    arg_parser.add_argument('--gui', action='store_true',
                           help='Открыть диалог выбора входной папки')
    arg_parser.add_argument('--gui-results', action='store_true',
                           help='Открыть диалог выбора папки результатов')
    
    args = arg_parser.parse_args()
    
    # ---------- Входная папка ----------
    input_dir = args.input
    if input_dir is None:
        if args.gui:
            input_dir = choose_folder_gui('Выберите папку с экспериментами')
            if input_dir is None:
                logger.error("Папка не выбрана.")
                return
        else:
            print("\nВведите путь к папке с экспериментами (или Enter для GUI-выбора):")
            input_dir = input().strip().strip('"').strip("'")
            if not input_dir:
                input_dir = choose_folder_gui('Выберите папку с экспериментами')
                if input_dir is None:
                    logger.error("Папка не выбрана.")
                    return
    
    input_dir = os.path.abspath(os.path.normpath(input_dir))
    if not os.path.isdir(input_dir):
        logger.error(f"Входная директория не существует: {input_dir}")
        return
    
    # ---------- Папка результатов ----------
    script_dir = os.path.dirname(os.path.abspath(__file__))
    
    if args.results_dir is not None:
        results_root = os.path.abspath(os.path.normpath(args.results_dir))
        output_dir = os.path.join(results_root, 'graphs')
        db_path = os.path.join(results_root, 'self_healing_data.db')
        logger.info(f"Корневая папка результатов: {results_root}")
    elif args.gui_results:
        results_root = choose_folder_gui('Выберите папку для сохранения результатов')
        if results_root is None:
            logger.error("Папка результатов не выбрана.")
            return
        results_root = os.path.abspath(os.path.normpath(results_root))
        output_dir = os.path.join(results_root, 'graphs')
        db_path = os.path.join(results_root, 'self_healing_data.db')
        logger.info(f"Выбрана папка результатов: {results_root}")
    else:
        if args.output is None:
            output_dir = os.path.join(script_dir, 'output')
        else:
            output_dir = os.path.abspath(os.path.normpath(args.output))
        
        if args.db is None:
            db_path = os.path.join(script_dir, 'self_healing_data.db')
        else:
            db_path = os.path.abspath(os.path.normpath(args.db))
    
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    
    if args.clear and os.path.exists(db_path):
        os.remove(db_path)
        logger.info(f"База данных удалена: {db_path}")
    
    print("\n" + "="*70)
    print("ПАРАМЕТРЫ ЗАПУСКА")
    print("="*70)
    print(f"  Входная папка:     {input_dir}")
    print(f"  Папка результатов: {output_dir}")
    print(f"  База данных:       {db_path}")
    print(f"  Порог тока:        {args.threshold} А")
    print(f"  Rsq:               {args.rsq} Ом/кв")
    print("="*70 + "\n")
    
    process_experiments(
        input_dir=input_dir,
        output_dir=output_dir,
        current_threshold=args.threshold,
        threshold_percent=args.threshold_percent,
        rsq=args.rsq,
        db_path=db_path
    )


if __name__ == '__main__':
    main()