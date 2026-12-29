# Limitations

- One analysis has been run with a live model, gpt-6-luna, on 2026-12-29 with the made-up file `frontend/assets/example.csv`. Three model calls led to an approved report in four agent messages. The script ran in the Docker sandbox, all six values worked out beforehand were correct, and running the saved analysis.py again gave the same 18 values. One easy question says nothing about how often a model succeeds.
- Self-correction with a live model has not been shown. That run had no error and no rejection. Repairs are tested with simulated agent replies and real Docker errors.
- All other tests use simulated agent replies. They check the application, not the quality of a model.
- Supported questions compare two periods or rank groups by revenue, sum, average or count. Forecasts, causes, profit without a profit column and free statistics are refused.
- The plan is compared with month names, column names and direction words in the question. A misunderstanding outside of these words depends on the Reviewer model.
- One CSV up to 10 MB, 200,000 rows and 60 columns. UTF-8 only. Dates such as 03/04/2026 are refused if day and month cannot be told apart.
- Without a currency sign in the price column or question, amounts are shown in the units of the file.
- Shares show where a change happened, not why.
- The suggested next question is made by rules from columns that this conversation has not used yet. It is a sensible next step, not a judgement about the business. If nothing is left to ask, there is no suggestion.
- Unfinished analyses fail when the server restarts. They are not repeated, because that could cost money twice.
- Orange text on the cream background has a contrast of 4.23 to 1 in the workspace and report. WCAG AA asks for 4.5. It comes from the approved design. No screen reader test has been done.
- Pillow, which matplotlib needs to write PNG files, has a known flaw, CVE-2026-137940. Every release up to the newest, 13.0.0, is affected. Integer division in its ImageMath module can crash the process. DataPilot and matplotlib do not use that module, and DataPilot opens no pictures from users. A generated script could still call it. That would end its own sandbox container, and the Coder would receive an error. Update Pillow when a fixed release appears.
