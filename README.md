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
- Rankings with ties, monthly trends, comparisons of two periods, rates in percentage points and number filters ([limits](docs/limitations.md))
- Film Room that follows the stored agent messages ([frontend/src/app.jsx](frontend/src/app.jsx))
- Upload, acceptance and follow-up questions ([frontend/src/Workspace.jsx](frontend/src/Workspace.jsx))

![Report of a live analysis with a tie for first place](docs/images/report.png)

![Film Room, the Coder has the ball](docs/images/film-room.png)

## Technology

FastAPI, SQLAlchemy + Alembic, React + TypeScript + Vite, PostgreSQL

## Quick start

You need Docker Desktop, Python 3.12 and Node.js 22 or newer. These are PowerShell commands for the project folder. The [Windows guide](docs/running.md) explains each step.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r backend\requirements.txt
npm ci --prefix frontend
npm run build --prefix frontend
docker build -t datapilot-sandbox:1 infra\sandbox
Copy-Item .env.example .env
```

Open `.env` and write a password of your choice behind `POSTGRES_PASSWORD=`. Leave the other lines empty. Then start the database and the version with scripted agent replies. It needs no API key and costs nothing:

```powershell
docker compose --env-file .env -f infra\compose.yaml up -d --wait
.\.venv\Scripts\python tests\product\simulated_server.py 8010
```

Open http://localhost:8010, choose [sales_example.csv](tests/product/fixtures/sales_example.csv) and ask: Which category dropped most in September vs August, and which region drove it?

To analyse your own files with a real model, see [configuration](docs/configuration.md). Live model calls are off by default and cost money when you turn them on.

## Tests

See [Tests](docs/running.md#tests) in the Windows guide.

## Documentation

[docs/architecture.md](docs/architecture.md)

[docs/configuration.md](docs/configuration.md)

[docs/evidence.md](docs/evidence.md)

[docs/limitations.md](docs/limitations.md)

[docs/running.md](docs/running.md)

[docs/security.md](docs/security.md)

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

Answer from a run with scripted agent replies. The script, checks and charts are real:

> **Electronics fell 32.67%.** Electronics had the largest revenue decline: 7,500 in August 2026 to 5,050 in September 2026, down 2,450 (32.67%). By region, South accounted for 2,250 of the 2,450 decline (91.84%). By product, Earbuds X2 accounted for 1,250 of the 2,450 decline (51.02%). These shares show where the change happened, not why. Amounts use the units of the file. Suggested next question: Which product in Electronics had the biggest increase in average discount in September 2026 vs August 2026?

Files: two PNG charts and analysis.py. On the way, the Executor reported a KeyError and the Reviewer returned a result with values in the wrong category. The Coder fixed both.

A second made-up file, [shop_orders.csv](tests/product/fixtures/shop_orders.csv), has other columns, months and a currency. Its [expected answers](tests/product/fixtures/shop_orders_expected.json) are added up without application code.

## Live tests

A real model, gpt-6-luna, was used on made-up data only.

**Retail test, 2026-12-30.** Six questions about a synthetic file with 14,400 rows. All six ended in an approved report with correct values:

| Question | Answer | Recorded cost |
|---|---|---|
| City with the highest revenue | Patna, 11,667,181.90 (13.04%) | USD 0.002043 |
| Largest rise of the average discount | Earbuds X2, 10% to 30%, up 20 percentage points | USD 0.004864 |
| Best month and trend | November, 13,174,934.60 of 89,439,875.55 | USD 0.002740 |
| Best region in the fourth quarter | South, 7,261,364.05 (26.14%) | USD 0.002810 |
| Top products in South, fourth quarter | Smartwatch Lite, 1,230,503.85 (16.95%) | USD 0.002469 |
| Most returned units by category | Five categories tie with 16 each (20%) | USD 0.002916 |

Not every question worked at once. Three earlier attempts stopped without a report, and the application was improved before the same questions passed. So this is not a success rate.

**The agents corrected themselves** in the discount question: the script of the model had wrong period labels, the check found them, and the Coder fixed them without human help.

**Earlier tests.** Two runs with small files. In one of them the test placed a wrong column name in the first script on purpose. The Coder repaired it, and then also repaired a mistake that the model had made itself.

Details, costs and the assignment checklist: [evidence](docs/evidence.md). All other tests use scripted agent replies.

## Known limits

A few live runs with synthetic files do not show how reliable the answers are in general. See [limitations](docs/limitations.md).
<!-- /public-overview -->
