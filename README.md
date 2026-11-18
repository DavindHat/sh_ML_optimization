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

    python self_healing_analyzer.py --gui