<!-- public-overview -->
# DataPilot

Ask a question about a sales CSV. Four agents plan the analysis, write a Python script, run it in a sandbox and check it. Failed or rejected work goes back to the Coder. You get a verified answer, charts and a script that gives the same values again.

For business owners, sales managers and operations heads who work with sales spreadsheets.

## Features

- Agent workflow on Microsoft Agent Framework with a limit of 12 messages ([backend/app/ai/workflow.py](backend/app/ai/workflow.py))
- Independent check of every value, period, percentage and chart ([backend/app/ai/verification.py](backend/app/ai/verification.py))
- Generated code runs only in a locked-down Docker container ([backend/app/ai/sandbox.py](backend/app/ai/sandbox.py))
- Personal columns are withheld from the model ([backend/app/services/privacy.py](backend/app/services/privacy.py))
- Hard spending limits per analysis and in total ([backend/app/ai/budget.py](backend/app/ai/budget.py))
- Film Room that follows the stored agent messages ([frontend/src/app.jsx](frontend/src/app.jsx))
- Upload, acceptance and follow-up questions ([frontend/src/Workspace.jsx](frontend/src/Workspace.jsx))

![docs/images/report.png](docs/images/report.png)

![docs/images/film-room.png](docs/images/film-room.png)

## Technology

FastAPI, SQLAlchemy + Alembic, React + TypeScript + Vite, PostgreSQL

## Installation

Use Python 3.12 in a virtual environment. See [backend/requirements.txt](backend/requirements.txt).

    python -m pip install -r backend/requirements.txt

## Configuration

See [.env.example](.env.example) for required settings.

## Local development

API entry point [backend/app/main.py](backend/app/main.py)

    python -m uvicorn app.main:app --app-dir backend

## Browser client

Use Node.js 22 with [frontend/package.json](frontend/package.json).

    cd frontend
    npm ci
    npm run build
    npm run dev

## Tests

Set PYTHONPATH to backend from the repository root.

    python -m unittest discover -s tests/product -v

## Documentation

[docs/architecture.md](docs/architecture.md)

[docs/configuration.md](docs/configuration.md)

[docs/evidence.md](docs/evidence.md)

[docs/limitations.md](docs/limitations.md)

[docs/running.md](docs/running.md)

[docs/security.md](docs/security.md)

## Start here

The [Windows guide](docs/running.md) has all commands, including a complete run with simulated agent replies. Live model calls are off by default and cost money when you turn them on.

## How it works

DataPilot uses Microsoft Agent Framework with four roles and at most 12 messages:

1. **Planner** turns the question into a typed plan.
2. **Coder** writes a Python script with pandas and matplotlib.
3. **Executor** runs the script in a new Docker container without network or credentials. An error goes back to the Coder.
4. **Reviewer** checks the result. The server also calculates every value again from the CSV. A difference overrules the model and the work goes back to the Coder.

The user accepts the answer or asks a follow-up question. See [architecture](docs/architecture.md).

## Example

Input: [sales_example.csv](tests/product/fixtures/sales_example.csv), made-up data.

Question: Which category dropped most in September vs August, and which region drove it?

Answer from a run with simulated agent replies. The script, checks and charts are real:

> **Electronics fell 32.67%.** Electronics had the largest revenue decline: 7,500 in August 2026 to 5,050 in September 2026, down 2,450 (32.67%). By region, South accounted for 2,250 of the 2,450 decline (91.84%). By product, Earbuds X2 accounted for 1,250 of the 2,450 decline (51.02%). These shares show where the change happened, not why. Amounts use the units of the file. Suggested next question: Which product in Electronics had the biggest increase in average discount in September 2026 vs August 2026?

Files: two PNG charts and analysis.py. On the way, the Executor reported a KeyError and the Reviewer returned a result with values in the wrong category. The Coder fixed both.

A second made-up file, [shop_orders.csv](tests/product/fixtures/shop_orders.csv), has other columns, months and a currency. Its [expected answers](tests/product/fixtures/shop_orders_expected.json) are added up without application code.

## Live tests

Two analyses were run with a real model, gpt-6-luna, on made-up data:

| | First run | Second run |
|---|---|---|
| Agent messages | 4 of 12 | 9 of 12 |
| Errors repaired | None occurred | 2 |
| Correct values | 18 of 18 | 37 of 37 |
| Time | 48 s | 91 s |
| Cost | About USD 0.003 | About USD 0.008 |

In the second run the test placed one wrong column name in the first script. The script failed in Docker and the Coder repaired it. Then the Reviewer rejected wrong period labels, a mistake the model had made itself. The Coder corrected that too, and the Reviewer approved. Running the saved analysis.py again gave the same values in both cases.

![Retry after the error in Docker](docs/images/evidence/retry-1.jpg)

Pictures, details and the assignment checklist: [evidence](docs/evidence.md). All other tests use simulated agent replies.

## Known limits

Two live runs with small files do not show how reliable the answers are in general. See [limitations](docs/limitations.md).
<!-- /public-overview -->
