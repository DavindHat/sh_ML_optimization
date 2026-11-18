FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends tini \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY self_healing_analyzer.py csv_parser.py folder_parser.py run_gui.py ./
COPY gui/ ./gui/

RUN mkdir -p /data /results

EXPOSE 8765

ENTRYPOINT ["tini", "--"]
CMD ["python", "run_gui.py", "--no-browser", "--port", "8765"]
