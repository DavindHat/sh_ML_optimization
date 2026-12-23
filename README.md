## 🏷 Tags

#MFC #SelfHealing #GUI #Docker #Python #JavaScript #Oscillograms #DataAnalysis
# MFC Self-Healing — GUI for Oscillogram Processing

## 📌 Goal

Automate the processing of experimental data for the self-healing process in metallized film capacitors (MFC): current/voltage oscillograms → metrics → database → visualization.

## 🏗 Architecture

**Client-server web application** (local, offline):

- **Backend**: Python 3.11, stdlib HTTP server + SSE (Server-Sent Events)
- **Frontend**: Vanilla JS (ES modules), Canvas 2D + SVG
- **Project Core**: Imported as a library — formulas, DB schema and export logic preserved (`csv_parser.py` carries a glued-format parsing fix)
┌─────────────────┐     HTTP/SSE      ┌──────────────────┐
│  Browser        │ ◄──────────────►  │  Python Server   │
│  (JS + Canvas)  │                   │  (stdlib http)   │
└─────────────────┘                   └────────┬─────────┘
                                                │
                                       ┌────────▼─────────┐
                                       │  Project Core    │
                                       │  (Analyzer,      │
                                       │  Parsers, DB)    │
                                       └──────────────────┘
## 🧩 Tech Stack
|Layer|Technology|
|---|---|
|Server|Python `http.server` + SSE|
|Transport|JSON API + Server-Sent Events|
|Oscillogram|Canvas 2D, custom symlog engine|
|Charts|Inline SVG|
|Styles|Single CSS file, palette tokens|
|Containerization|Docker + Docker Compose|
|Dependencies|numpy, matplotlib, openpyxl|
## 📁 Project Structure
project_root/
├── self_healing_analyzer.py   ← Core
├── csv_parser.py              ← Core (glued-format fix)
├── folder_parser.py           ← Core
├── run_gui.py                 ← Launcher
├── docker-compose.yml
├── Dockerfile
├── requirements.txt
├── .dockerignore
├── gui_state.json             ← GUI settings
├── data/                      ← Input experiments
├── results/                   ← DB, PNG, CSV, Excel outputs
├── gui/
│   ├── __init__.py
│   ├── __main__.py
│   ├── core.py                ← Bridge to core, metrics, decimation
│   ├── server.py              ← HTTP+SSE, JSON-API, background job
│   ├── selftest.py            ← Integration test
│   └── web/
│       ├── index.html
│       ├── app.css            ← COMSOL style (dark theme)
│       ├── app.js             ← State, API, SSE, table logic
│       ├── scope.js           ← Oscillogram renderer (canvas)
│       └── charts.js          ← W(U), W(R_iso), sparklines
└── tests/                     ← Unit + HTTP-API tests (stdlib unittest)

## ⚙️ How It Works
### Data Flow

1. User selects the `/data` folder in the GUI.
2. Server scans subfolders via `folder_parser.scan_experiments()`.
3. For each sample: `CsvParser.parse()` → `SelfHealingAnalyzer.calculate_metrics()` → SQLite write.
4. Metrics are streamed via SSE to the browser in real-time.
5. Oscillogram is rendered on Canvas with min/max decimation, zoom, and draggable threshold.
6. Results are saved to `results/` (DB + PNG + CSV + Excel).

### Key Formulas (Calculated by Core)

- **t_sh**: Interval where current > threshold (rising edge → falling edge).
- **W** = ∫u·i·dt − 4·Rsq·∫i²·dt (Self-healing energy).
- **I_max**, **U_breakdown**: Maximums within the `t_sh` interval.

## 🎨 Interface

**Tabs:**

- **Oscillogram**: Symlog current plot, draggable threshold, energy balance (∫u·i dt, 4Rsq∫i²dt, W).
- **Table**: Search, filters, sorting, R_iso editing (double-click), deletion with undo.
- **Dependencies**: W(U_breakdown), W(R_iso), energy bar charts.
- **Log**: Core logging output in real-time.

**Hotkeys:** `Ctrl+R` run, `Esc` stop, `Ctrl+F` search, `Ctrl+Z` undo delete, `←/→` switch samples.

**Style:** COMSOL dark theme — calm gray tones, no neon, scientific fonts (Segoe UI, Consolas).

## 🚀 Launch

### Via Docker (Recommended)

docker compose up -d
# Open http://localhost:8765

### Locally (Without Docker)

python -m venv .venv
.venv\Scripts\activate
pip install numpy matplotlib openpyxl
python run_gui.py

### Working with Data

1. Place sample folders in `data/` (structure: `01/usr_wf_C1_data.csv`, `01/usr_wf_C2_data.csv`).
2. In GUI: "Data" → "Browse" → enter path `/data` → "Go".
3. Set threshold and Rsq → **▶ Run Processing**.
4. Results appear in `results/`.

## 🔧 Docker Packaging

- Base image: `python:3.11-slim` + `tini`
- Volumes: `./data:/data`, `./results:/results`, `./gui_state.json`
- Named volume `mpk_demo` for synthetic demo data (survives rebuilds)
- `restart: unless-stopped` — auto-starts after PC reboot
- Healthcheck on `/api/state`

## ✅ What Works

- Core project imported as a library (formulas, DB schema, export logic preserved).
- Glued CSV format parses correctly even when a positive time follows a positive value.
- Live processing progress via SSE.
- Draggable threshold on the oscillogram with real-time core metric recalculation.
- Energy balance visualization (clearly shows why W might be negative).
- R_iso editing via double-click → instant W(R_iso) graph update.
- Record deletion with undo (Ctrl+Z).
- CSV/Excel export via core `DatabaseManager` methods.
- Drag & drop folders directly into the window.
- System folder selection dialog (tkinter).
- Synthetic demo dataset (8 samples) generated on first launch.

## 📊 Artifacts

|File|Purpose|
|---|---|
|`results/self_healing_data.db`|SQLite database with `experiments` table|
|`results/graphs/*.png`|Sample oscillogram plots|
|`results/results_table.csv`|Results table in CLI format|
|`results/results_table.xlsx`|Formatted Excel export|
|`gui_state.json`|GUI settings (folders, parameters)|

