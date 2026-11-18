SH_automatization/
├── self_healing_analyzer.py   ← основной скрипт
├── csv_parser.py              ← парсер CSV (обычный + склеенный)
├── folder_parser.py           ← парсер структуры папок
├── self_healing_data.db       ← БД (создаётся автоматически)
├── data/                      ← входные данные (после конвертации bin→csv)
│   ├── 01/
│   │   ├── usr_wf_C1_data.csv
│   │   └── usr_wf_C2_data.csv
│   └── 02/
│       └── ...
└── output/                    ← результаты
    ├── 01_oscillogram.png
    ├── energy_vs_voltage.png
    └── energy_vs_resistance.png


GUI form

project_root/
├── self_healing_analyzer.py      ← не трогаем
├── csv_parser.py                 ← не трогаем
├── folder_parser.py              ← не трогаем
├── run_gui.py                    ← НОВЫЙ: запуск в один клик
├── requirements_gui.txt          ← НОВЫЙ
└── GUI/                          ← НОВЫЙ пакет
    ├── __init__.py
    ├── __main__.py
    ├── app.py
    ├── qt_compat.py
    ├── theme.py
    ├── backend.py                ← мост к вашим алгоритмам
    ├── rendering.py
    ├── demo.py
    ├── models.py
    ├── worker.py
    ├── settings.py
    ├── main_window.py
    ├── selftest.py               ← проверка связки GUI ↔ ядро
    └── widgets/
        ├── __init__.py
        ├── toast.py
        ├── log_panel.py
        ├── controls_panel.py
        ├── preview_tab.py
        ├── table_tab.py
        └── deps_tab.py


    python self_healing_analyzer.py --gui