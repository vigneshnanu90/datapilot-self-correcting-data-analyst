# Evidence

Two analyses were run with a real model, gpt-6-luna. Everything else was tested with simulated agent replies. All data is made up.

## Live tests

| | First run, 2026-12-29 | Second run, 2026-12-30 |
|---|---|---|
| File | [example.csv](../frontend/assets/example.csv) | [shop_orders.csv](../tests/product/fixtures/shop_orders.csv) |
| Model calls | 3 | 6 |
| Agent messages, limit 12 | 4 | 9 |
| Script runs in Docker | 1 | 3 |
| Errors repaired | None occurred | 2 |
| Reviewer | Approved | Rejected once, then approved |
| Values equal to a separate calculation | 18 of 18 | 37 of 37 |
| Running the saved analysis.py again | Same values | Same values |
| Time, from Run analysis to the report | 48 s | 91 s |
| Cost at list price | About USD 0.003 | About USD 0.008 |

The separate calculation reads the CSV with exact fractions and uses no application code. For the first run it was compared with a new run of the saved script. For the second run it was compared with the live result and with a new run.

## How the second run corrected itself

The first error was placed on purpose. The [test](../tests/product/fault_injection.py) changed one column name in the Coder's first script. The application and the model were not told.

1. The Planner wrote the plan and the Coder wrote the script.
2. The script failed in the Docker sandbox: `ValueError in line 120: CSV is missing required columns: Unit Cost`. The Coder received this message.
3. The Coder put the right column name back. The script ran and returned 37 values.
4. The Reviewer rejected the result. April and May values had the wrong period label. **Nobody placed this mistake.** The model had made it in its original script.
5. The Coder corrected the labels. The result had no findings, and the Reviewer approved it.

Result: Garden fell 36.40%, from €2,030 to €1,291. Coast lost €889 of the €739 net decline (120.30%), because another territory grew.

## What this does not show

Two runs with small, made-up files do not show how often the model makes mistakes, or how often it repairs them. One of the two errors was placed. Larger files and real business data have not been tested with a live model.

## Pictures

The first two pictures show the interface before a run. The others show the second live run. They were taken from a replay of its saved agent events in the real interface, because the pictures taken during the run were caught in the middle of animations.

| | |
|---|---|
| ![Landing page](images/evidence/landing.jpg) Landing page | ![Workspace with a file and a question](images/evidence/workspace.jpg) CSV workspace |
| ![Film Room, the Coder passes to the Executor](images/evidence/film-room.jpg) Film Room | ![Retry 1 with the error message](images/evidence/retry-1.jpg) Execution error and Retry 1 |
| ![The Reviewer returns the work](images/evidence/review-rejected.jpg) Reviewer rejection | ![The Reviewer dunks after approval](images/evidence/approval-dunk.jpg) Approval dunk |

![Final report](images/evidence/report.jpg)

## Assignment checklist

| Item | State | Shown with |
|---|---|---|
| The agents fix a code error on their own | Done | Live, one placed error and one mistake of the model |
| Code runs only in the Docker container | Done | Live and [tests](../tests/product/test_sandbox.py) |
| A run stops on approval or after 12 messages | Done | Approval live, limit with [simulated replies](../tests/product/test_workflow.py) |
| Running analysis.py again gives the same numbers | Done | Live, both runs |
| Charts have a title, axis labels and units | Done | Live and [tests](../tests/product/test_verification.py) |
| Human approval and a follow-up in the same session | Done | [Browser test](../frontend/e2e/journey.spec.js) with simulated replies |

The assignment suggests AutoGen and Streamlit. DataPilot uses Microsoft Agent Framework and React with the same roles, loop, limits and human approval. Agents stop on a typed decision and a separate calculation, not on the word APPROVED.
