# Evidence

Two kinds of tests are kept apart here:

- **Live:** a real model, gpt-6-luna, wrote the plans, scripts and reviews.
- **Scripted:** the agent replies were written in advance. The workflow, database, Docker sandbox, checks, charts and interface are real. These tests say nothing about the quality of a model.

All data is made up.

## Live retail test, 2026-12-30

The file DataPilot-Retail-2026.csv holds 14,400 synthetic transactions of the year 2026. It is not part of this repository.

| Test | Question | Verified result | Messages | Model calls | Recorded cost |
|---|---|---|---|---|---|
| 1 | City with the highest revenue | Patna, 11,667,181.90, 13.04% of the total | 4 | 3 | USD 0.002043 |
| 2 | Electronics product with the largest rise of the average discount, September against August | Earbuds X2, 10% to 30%, up 20 percentage points, a relative rise of 200% | 7 | 5 | USD 0.004864 |
| 3 | Best month, ranking of all months and trend | November 13,174,934.60, lowest June 6,591,484.70, year 89,439,875.55 | 4 | 3 | USD 0.002740 |
| 4A | Best region in the fourth quarter | South, 7,261,364.05 of 27,781,022.70, 26.14% | 4 | 3 | USD 0.002810 |
| 4B | Top five products in South, fourth quarter | Smartwatch Lite, 1,230,503.85, 16.95% | 4 | 3 | USD 0.002469 |
| 5 | Returned units by category | Five categories tie for first place with 16 each, 20% each, 80 in total | 4 | 3 | USD 0.002916 |

Each saved analysis.py was run again twice in the sandbox. Both runs gave the same values, and all of them match a separate calculation from the CSV.

The user accepted all six reports in the application. Tests 2, 3, 4A and 4B were sent as follow-ups to test 1 in the same session. Each question was complete on its own, and 4B was run before 4A. So these runs show that a session continues, but not that a follow-up takes over the context of an earlier question. That is covered by scripted tests.

### The agents corrected themselves in test 2

Nobody placed this mistake. The first script of the model put the wrong period on its values. The independent check found it, and the Reviewer step sent the work back. The Coder corrected the labels, the Executor ran the new script, and the Reviewer approved it. All 20 values were right after seven messages, without human help.

### Three attempts stopped, and the software was changed

Tests 2, 3 and 5 did not pass at the first attempt. No wrong report was shown. The causes were in the application, and a developer fixed them:

| Question | How it stopped | Cause | Change |
|---|---|---|---|
| Discounts | Limit of 12 messages | Rates were not clearly defined as fractions or percentages | One fixed rule for rates. Repeated corrections now end a run earlier |
| Months | Same correction again and again | Rankings were cut to ten groups, also for twelve months | Months are complete and in calendar order |
| Returns | Declined by the Planner | Plans had no number filters, absolute sums or shared ranks | All three were added |

These are software fixes during development. They are not corrections by the agents. The six questions passed in different versions of the application, so the result is not a success rate.

### Cost

| | Model calls | Recorded cost |
|---|---|---|
| Six approved analyses | 20 | USD 0.017842 |
| Three stopped attempts | 16 | USD 0.017179 |
| Retail test in total | 36 | USD 0.035021 |

The application records the tokens of each call and multiplies them with the configured list prices. These figures were not compared with an invoice of the provider.

## Earlier live tests with small files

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

### How the second small run corrected itself

The first error was placed on purpose. The [test](../tests/product/fault_injection.py) changed one column name in the Coder's first script. The application and the model were not told.

1. The Planner wrote the plan and the Coder wrote the script.
2. The script failed in the Docker sandbox: `ValueError in line 120: CSV is missing required columns: Unit Cost`. The Coder received this message.
3. The Coder put the right column name back. The script ran and returned 37 values.
4. The Reviewer rejected the result. April and May values had the wrong period label. **Nobody placed this mistake.** The model had made it in its original script.
5. The Coder corrected the labels. The result had no findings, and the Reviewer approved it.

Result: Garden fell 36.40%, from €2,030 to €1,291. Coast lost €889 of the €739 net decline (120.30%), because another territory grew.

## What this does not show

The live tests are few, and all files are synthetic. They do not show how often the model makes mistakes, or how often it repairs them. Real business data has not been tested with a live model.

## Pictures

The Film Room pictures replay the saved agent events of the second small live run in the current interface. The report shows live test 5. The picture of the workspace is from a scripted run.

| | |
|---|---|
| ![Landing page](images/evidence/landing.jpg) Landing page | ![Workspace with a file and a question](images/evidence/workspace.jpg) CSV workspace |
| ![Film Room, the Coder has the ball](images/evidence/film-room.jpg) Film Room | ![Missed shot and Retry 1 with the error message](images/evidence/retry-1.jpg) Execution error and Retry 1 |
| ![The Reviewer returns the work](images/evidence/review-rejected.jpg) Reviewer rejection | ![The Reviewer dunks after approval](images/evidence/approval-dunk.jpg) Approval dunk |

![Final report of live test 5](images/evidence/report.jpg)

## Assignment checklist

| Item | State | Shown with |
|---|---|---|
| The agents fix a code error on their own | Done | Live. A script error placed by the test, and two mistakes the model made itself |
| Code runs only in the Docker container | Done | Live and [tests](../tests/product/test_sandbox.py) |
| A run stops on approval or after 12 messages | Done | Approval live, limit with [scripted replies](../tests/product/test_workflow.py) |
| Running analysis.py again gives the same numbers | Done | Live, all eight approved runs |
| Charts have a title, axis labels and units | Done | Live and [tests](../tests/product/test_verification.py) |
| Human approval and a follow-up in the same session | Done | Live, six reports accepted and four follow-ups. Also a [browser test](../frontend/e2e/journey.spec.js) with scripted replies |

The assignment suggests AutoGen and Streamlit. DataPilot uses Microsoft Agent Framework and React with the same roles, loop, limits and human approval. Agents stop on a typed decision and a separate calculation, not on the word APPROVED. Whether these replacements are accepted is a decision of the assessor.
