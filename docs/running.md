# Run DataPilot on Windows

You need Docker Desktop, Python 3.12 and Node.js 22 or newer. Use PowerShell in the project folder.

## Set up once

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r backend\requirements.txt
npm ci --prefix frontend
npm run build --prefix frontend
docker build -t datapilot-sandbox:1 infra\sandbox
Copy-Item .env.example .env
```

Open `.env` and pick a password for the local database in the line `POSTGRES_PASSWORD`. The other lines can stay empty.

The first setup downloads several hundred megabytes, mostly packages and Docker images.

## Start

```powershell
docker compose --env-file .env -f infra\compose.yaml up -d --wait
.\.venv\Scripts\python -m alembic -c backend\alembic.ini upgrade head
.\.venv\Scripts\python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Open http://localhost:8000. The sample works at once. An analysis of your own file needs a model, see [configuration](configuration.md). Stop the server with Ctrl+C, and the database with `docker compose --env-file .env -f infra\compose.yaml stop`.

Run one server process only. Analyses run inside it, and a restart marks unfinished ones as failed.

## Try the whole flow without a model

Start the database first. The simulated server uses scripted agent replies. The workflow, database, Docker sandbox, checks and charts are real. It says nothing about the quality of a language model.

```powershell
.\.venv\Scripts\python tests\product\simulated_server.py 8010
```

Open http://localhost:8010, choose `tests/product/fixtures/sales_example.csv` and ask: Which category dropped most in September vs August, and which region drove it?

## Run a saved analysis.py again

Put the downloaded `analysis.py` and your CSV, renamed to `data.csv`, in one empty folder. Open PowerShell there. The script runs in the sandbox image without a network and writes `result.json` and the charts into the folder.

```powershell
docker run --rm --network none --read-only --tmpfs /tmp -e MPLCONFIGDIR=/tmp -v "${PWD}:/work" --entrypoint python datapilot-sandbox:1 analysis.py data.csv .
```

The values in `result.json` are the same each time.

## Offline demonstration

This version shows the interface and the sample. It needs no server, database, Docker or key, only one build.

```powershell
npm run build:offline --prefix frontend
Start-Process frontend\offline\dist\index.html
```

`Run analysis` needs the server and reports that it cannot be reached.

## Tests

Tests with the retail file are skipped unless `DATAPILOT_RETAIL_CSV` names it. The file is not in the repository. The tests create databases with random names on the configured server and delete them again. They need Docker and the sandbox image.

```powershell
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python -m unittest discover -s tests/product
$env:PYTHON = "$PWD\.venv\Scripts\python.exe"
npx --prefix frontend playwright install chromium
npm test --prefix frontend
```

## Interface development

`npm run dev --prefix frontend` serves the interface on http://localhost:5173 and passes API calls to port 8000.
