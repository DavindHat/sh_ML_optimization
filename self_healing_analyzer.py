#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Автоматизированная обработка осциллограмм процесса самовосстановления в МПК.

Модульная архитектура:
- csv_parser.py — парсер CSV файлов
- folder_parser.py — парсер структуры папок

Особенности:
- Триггер по току: rising edge = t=0, falling edge = конец СВ
- U_breakdown = максимум напряжения во всём интервале СВ
- Запись результатов в SQLite (с защитой от дубликатов)
- Визуализация осциллограмм и зависимостей W(U), W(R_iso)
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
    """Совместимая функция интегрирования."""
    if hasattr(np, 'trapezoid'):
        return np.trapezoid(y, x)
    else:
        return np.trapz(y, x)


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
        
        # Ищем первое пересечение вниз после триггера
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
        
        symlog используется вместо log, потому что:
        - ток может быть отрицательным (шум до триггера)
        - время начинается с 0 (log(0) = -∞)
        symlog автоматически переключается на линейный масштаб вблизи нуля.
        """
        fig, ax = plt.subplots(figsize=(12, 7))
        
        # Находим индекс триггера для сдвига времени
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
        current_plot = current[mask]
        
        # Строим модуль тока (логарифм отрицательных чисел не определён)
        ax.plot(time_plot, np.abs(current_plot), 'r-', linewidth=1.2, label='|Ток|')
        
        # ПОЛНЫЙ ЛОГАРИФМИЧЕСКИЙ МАСШТАБ (symlog по обеим осям)
        # linthresh — размер линейной области вокруг нуля
        ax.set_yscale('symlog', linthresh=0.1)   # ±0.1 А линейно, дальше — логарифм
        ax.set_xscale('symlog', linthresh=0.1)   # ±0.1 мкс линейно, дальше — логарифм
        
        # Вертикальные линии
        ax.axvline(0, color='gray', linestyle='--', linewidth=1, alpha=0.7, 
                label='t = 0 (триггер)')
        ax.axvline(metrics['t_end'] * 1e6, color='g', linestyle='--', linewidth=1.5,
                label=f't_end = {metrics["t_end"]*1e6:.2f} мкс')
        
        # Порог тока
        ax.axhline(threshold, color='orange', linestyle=':', linewidth=1.5,
                label=f'Порог = {threshold:.2f} А')
        
        ax.set_xlabel('Время (мкс)', fontsize=12)
        ax.set_ylabel('|Ток| (А)', fontsize=12)
        ax.set_title(f'Осциллограмма тока образца {sample_name} (log-log масштаб)', fontsize=14)
        ax.legend(loc='upper right', fontsize=10)
        ax.grid(True, alpha=0.3, which='both')  # сетка для обоих масштабов
        
        # Текстовая информация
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
        
        # Зависимость W(U)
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
        
        # Зависимость W(R_iso)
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
    
    # Получаем список экспериментов
    experiments = scan_experiments(input_dir)
    
    if not experiments:
        logger.error("Не найдено ни одного эксперимента для обработки")
        return
    
    logger.info(f"Найдено {len(experiments)} экспериментов для обработки")
    
    for experiment in experiments:
        sample_name = experiment['sample_name']
        logger.info(f"Обработка образца: {sample_name} (папка: {experiment['folder_path']})")
        
        try:
            # Парсим CSV файлы
            time_u, voltage = CsvParser.parse(experiment['C1_path'])
            time_i, current = CsvParser.parse(experiment['C2_path'])
            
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


# ============================================================================
# ТОЧКА ВХОДА
# ============================================================================

def choose_folder_gui() -> Optional[str]:
    """Открывает диалог выбора папки через tkinter."""
    try:
        from tkinter import Tk, filedialog
        root = Tk()
        root.withdraw()  # Скрываем главное окно
        root.attributes('-topmost', True)  # Поверх всех окон
        
        folder = filedialog.askdirectory(
            title='Выберите папку с экспериментами',
            initialdir=os.path.expanduser('~')
        )
        
        root.destroy()
        return folder if folder else None
    except ImportError:
        logger.error("tkinter не установлен. Используйте аргумент --input")
        return None

def main():
    arg_parser = argparse.ArgumentParser(
        description='Обработка осциллограмм процесса самовосстановления в МПК'
    )
    
    arg_parser.add_argument('--input', '-i', type=str, default=None,
                           help='Абсолютный или относительный путь к папке с экспериментами. '
                                'Пример: "C:\\Users\\pechn\\Desktop\\data" или "./data". '
                                'Если не указан — откроется диалог выбора папки.')
    arg_parser.add_argument('--output', '-o', type=str, default='./output',
                           help='Директория для сохранения результатов (по умолчанию: ./output)')
    arg_parser.add_argument('--threshold', '-t', type=float, default=2.0,
                           help='Абсолютный порог тока (А)')
    arg_parser.add_argument('--threshold-percent', '-tp', type=float, default=None,
                           help='Порог тока в %% от максимума (переопределяет --threshold)')
    arg_parser.add_argument('--rsq', type=float, default=2.0,
                           help='Сопротивление квадрата плёнки (Ом/кв)')
    arg_parser.add_argument('--db', type=str, default='self_healing_data.db',
                           help='Путь к базе данных SQLite')
    arg_parser.add_argument('--clear', action='store_true',
                           help='Очистить базу данных перед запуском')
    arg_parser.add_argument('--gui', action='store_true',
                           help='Открыть диалог выбора папки (если --input не указан)')
    
    args = arg_parser.parse_args()
    
    # Определяем входную папку
    input_dir = args.input
    
    if input_dir is None:
        if args.gui:
            input_dir = choose_folder_gui()
            if input_dir is None:
                logger.error("Папка не выбрана. Завершение работы.")
                return
            logger.info(f"Выбрана папка: {input_dir}")
        else:
            # Интерактивный запрос пути
            print("\n" + "="*70)
            print("Путь к папке не указан. Введите путь вручную или нажмите Enter")
            print("для открытия диалога выбора папки.")
            print("="*70)
            print("Примеры путей:")
            print("  Windows: C:\\Users\\pechn\\Desktop\\data")
            print("  Windows: D:\\Experiments\\2026\\sample_set")
            print("  Linux:   /home/user/data")
            print("  Относительный: ./data  или  ../experiments")
            print("="*70)
            
            input_dir = input("\nВведите путь к папке: ").strip().strip('"').strip("'")
            
            if not input_dir:
                input_dir = choose_folder_gui()
                if input_dir is None:
                    logger.error("Папка не выбрана. Завершение работы.")
                    return
            logger.info(f"Введена папка: {input_dir}")
    
    # Нормализуем путь (преобразуем в абсолютный, убираем лишние слеши)
    input_dir = os.path.normpath(input_dir)
    
    if not os.path.isdir(input_dir):
        logger.error(f"Входная директория не существует: {input_dir}")
        logger.error(f"Текущая рабочая папка: {os.getcwd()}")
        logger.error("Проверьте путь и попробуйте снова.")
        return
    
    # Нормализуем путь к БД (чтобы она создавалась в текущей папке)
    if not os.path.isabs(args.db):
        args.db = os.path.join(os.getcwd(), args.db)
    
    # Нормализуем путь к output
    if not os.path.isabs(args.output):
        args.output = os.path.join(os.getcwd(), args.output)
    
    # Очистка БД если запрошено
    if args.clear and os.path.exists(args.db):
        os.remove(args.db)
        logger.info(f"База данных удалена: {args.db}")
    
    # Выводим сводку параметров
    print("\n" + "="*70)
    print("ПАРАМЕТРЫ ЗАПУСКА")
    print("="*70)
    print(f"  Входная папка:    {input_dir}")
    print(f"  Папка результатов: {args.output}")
    print(f"  База данных:      {args.db}")
    print(f"  Порог тока:       {args.threshold} А")
    print(f"  Rsq:              {args.rsq} Ом/кв")
    print("="*70 + "\n")
    
    process_experiments(
        input_dir=input_dir,
        output_dir=args.output,
        current_threshold=args.threshold,
        threshold_percent=args.threshold_percent,
        rsq=args.rsq,
        db_path=args.db
    )


if __name__ == '__main__':
    main()